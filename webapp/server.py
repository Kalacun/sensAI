#!/usr/bin/env python3
"""sensAI inference server — PySerial edition.

Reads a continuous IMU stream from an STM32 over a serial port, maintains a
rolling 100-sample buffer, detects punch peaks via gyro magnitude, extracts
windows, runs the trained move-classifier, and broadcasts results to the
browser over a WebSocket (Socket.IO).

STM32 serial format: binary packets framed by 0xFF 0xFF sync markers,
byte-stuffed payload with CRC16.  Decoded by decode_logger_data.decode_packet().
  Gyro  → int16 LE × 8.75e-3  → °/s   @ 100 Hz
  Accel → int16 LE × 9.8e-4   → m/s²  @  25 Hz

Run:
    python server.py --port COM3 --baud 115200                    # Windows
    python server.py --port /dev/ttyUSB0 --baud 115200            # Linux
    python server.py --port /dev/cu.usbmodem14201 --baud 115200   # macOS
    python server.py --list-ports                        # discover ports

Dependencies:
    pip install -r requirements.txt
"""
from __future__ import annotations

import argparse
import logging
import struct
import threading
import time
from collections import deque
from pathlib import Path

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("sensai")

import numpy as np
import serial
import serial.tools.list_ports
import torch
from flask import Flask, jsonify, request, send_from_directory
from flask_socketio import SocketIO

#  resolve training/ so imports and default paths work from any cwd
import sys as _sys
_TRAINING_DIR = Path(__file__).resolve().parent.parent / "training"
_sys.path.insert(0, str(_TRAINING_DIR))

#  local project modules
from decode_logger_data import ARRAY_LAYOUT, ACC_ID, GYRO_ID, decode_packet, decode_stream
from models import MOVE_MODELS
from prepare_dataset import (
    TARGET_HZ,
    WINDOW_LEN,
    preprocess_arrays,
    preprocess_signals,
    resample_to_grid,
    detect_peaks,
    extract_window,
)

#  constants
MOVE_CLASSES = ["JAB", "CROSS", "HOOK", "UPPERCUT"]

# Minimum samples between two detected punches (avoids double-triggering).
# 0.5 s × 100 Hz = 50 samples.
PEAK_MIN_DIST = int(0.5 * TARGET_HZ)

# Peak threshold: gyro_magnitude must exceed mean + N × std of the buffer.
PEAK_THRESHOLD_SD = 1.5

# Accel gate: peak accel magnitude in the recent window must exceed this
# (m/s²) before the gyro peak search and model inference even run.
# ~15 m/s² ≈ 1.5 g, well above resting noise (~9.8 m/s² gravity + small drift).
ACCEL_GATE_MS2 = 20.0

# How many samples to keep in the rolling buffer (3 s @ 100 Hz).
BUFFER_LEN = int(3.0 * TARGET_HZ)

#  Flask / Socket.IO app
_FRONTEND_DIR = Path(__file__).resolve().parent

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
socketio = SocketIO(app, async_mode="threading")

# shared state (protected by a threading.Lock where mutated)
_lock = threading.Lock()
_serial_control_lock = threading.Lock()

model:      torch.nn.Module | None = None
scaler_std: np.ndarray       | None = None
device = torch.device("cpu")

# Rolling buffer: deque of (ax, ay, az, gx, gy, gz) float tuples.
_buffer: deque[tuple] = deque(maxlen=BUFFER_LEN)

# Absolute sample index of the last emitted peak.
_last_punch_sample: int = -WINDOW_LEN

# Current expected punch type (set by the browser via /set_punch).
_expected_punch: str = "JAB"

# Serial port handle.
_serial_port: serial.Serial | None = None
_serial_thread: threading.Thread | None = None
_serial_running = threading.Event()

# Connected WebSocket clients.
_connected_sids: set = set()
_connected_sids_lock = threading.Lock()

# Rate-limit sensor_data emits to ~20 Hz.
_SENSOR_EMIT_INTERVAL = 0.05
_last_sensor_emit_t: float = 0.0

# Live binary-stream decoder state (serial reader thread only — no lock needed).
_stream_buf: bytearray = bytearray()
_last_accel: list[float] = [0.0, 0.0, 0.0]   # ax ay az, physical units
_samples_ok: int = 0


# model loading

def load_model(model_name: str, weights_path: Path, dataset_path: Path) -> None:
    global model, scaler_std, device

    next_device = torch.device("cpu")
    if torch.cuda.is_available():
        next_device = torch.device("cuda")
    elif torch.backends.mps.is_available():
        next_device = torch.device("mps")

    # Load only numeric metadata; the bundled dataset also has legacy object arrays.
    with np.load(dataset_path, allow_pickle=False) as data:
        next_scaler = data["scaler_std"].astype(np.float32)
        if int(data["window_len"]) != WINDOW_LEN or float(data["target_hz"]) != TARGET_HZ:
            raise ValueError("Dataset sampling rate/window length does not match the model")
    if next_scaler.shape != (6,) or not np.isfinite(next_scaler).all() or np.any(next_scaler <= 0):
        raise ValueError("scaler_std must contain six positive finite values")

    next_model = MOVE_MODELS[model_name](n_classes=len(MOVE_CLASSES))
    state = torch.load(weights_path, map_location="cpu", weights_only=True)
    next_model.load_state_dict(state)
    next_model.to(next_device).eval()
    model, scaler_std, device = next_model, next_scaler, next_device
    log.info("Loaded %s from %s", model_name, weights_path)
    log.info("scaler_std: %s", np.round(scaler_std, 3).tolist())


# preprocessing

def _preprocess_window(raw_window: np.ndarray) -> np.ndarray:
    """Live window [ax,ay,az,gx,gy,gz] -> model channels [gx,gy,gz,ax,ay,az].

    Uses the same transforms as training, but estimates them on a live window
    rather than a full recording. Live accuracy needs separate validation.
    """
    signal = preprocess_signals(raw_window[:, 3:6], raw_window[:, :3])
    return (signal.astype(np.float32) / scaler_std).astype(np.float32)


def _run_inference(window: np.ndarray, expected: str | None = None,
                   processed: np.ndarray | None = None) -> dict:
    """Classify a window; CORRECT means it matches the requested punch type."""
    if processed is None:
        processed = _preprocess_window(window)
    x = torch.from_numpy(np.asarray(processed, dtype=np.float32)).unsqueeze(0).to(device)
    with torch.no_grad():
        probs = torch.softmax(model(x), dim=1)[0].cpu().numpy()
    pred_idx = int(probs.argmax())
    punch_detected = MOVE_CLASSES[pred_idx]
    confidence = int(round(float(probs[pred_idx]) * 100))
    if expected is None:
        with _lock:
            expected = _expected_punch
    is_correct = punch_detected == expected and float(probs[pred_idx]) >= 0.5
    if is_correct:
        feedback = f"Detected {punch_detected}, matching the requested punch."
    else:
        feedback = f"Expected {expected}; detected {punch_detected} ({confidence}% confidence)."
    return {
        "verdict": "CORRECT" if is_correct else "WRONG",
        "confidence": confidence,
        "punch_detected": punch_detected,
        "expected_punch": expected,
        "feedback": feedback + " This model does not assess technique quality.",
        "issues": [],
        "all_probs": {cls: float(p) for cls, p in zip(MOVE_CLASSES, probs)},
        "window_data": window.tolist(),  # rows of [ax,ay,az,gx,gy,gz]
    }


# peak detection on rolling buffer

def _maybe_detect_and_infer() -> None:
    """Called after each packet; classify complete windows with sample-based deduplication."""
    global _last_punch_sample

    with _lock:
        buf_snap = list(_buffer)   # snapshot so we don't hold the lock during inference

    if len(buf_snap) < WINDOW_LEN:
        return   # not enough data yet

    arr = np.array(buf_snap, dtype=np.float64)   # (N, 6)  ax ay az gx gy gz

    # Accel gate: skip model entirely if peak accel in the recent window is
    # below threshold — avoids false triggers from slow/stationary movement.
    accel_mag = np.linalg.norm(arr[-WINDOW_LEN:, 0:3], axis=1)
    if accel_mag.max() < ACCEL_GATE_MS2:
        return

    gyro_mag = np.linalg.norm(arr[:, 3:6], axis=1)

    mu = gyro_mag.mean()
    sd = gyro_mag.std() + 1e-9
    threshold = mu + PEAK_THRESHOLD_SD * sd

    # Simple argmax-based peak search in the most recent WINDOW_LEN samples.
    # We look at the last half-window so there are enough samples on both sides.
    recent = gyro_mag[-WINDOW_LEN:]
    half   = WINDOW_LEN // 2
    search_region = recent[half // 2 : half + half // 2]   # centred search

    if search_region.max() < threshold:
        return   # no punch activity

    # Extract the window centred on the peak.
    rel_peak = int(search_region.argmax()) + half // 2   # index in `recent`
    abs_peak = len(arr) - WINDOW_LEN + rel_peak
    start = abs_peak - half
    end   = start + WINDOW_LEN

    if start < 0 or end > len(arr):
        return   # peak too close to buffer edge

    peak_sample = _samples_ok - len(arr) + abs_peak
    if peak_sample - _last_punch_sample < PEAK_MIN_DIST:
        return
    window = arr[start:end]

    # Run inference in the same thread (fast on CPU for small models).
    try:
        result = _run_inference(window)
        _last_punch_sample = peak_sample
        socketio.emit("punch_result", result)
        log.info("Punch: %s (%d%%) → %s", result['punch_detected'], result['confidence'], result['verdict'])
    except Exception as exc:
        log.error("Inference error: %s", exc, exc_info=True)
        socketio.emit("infer_error", {"error": str(exc)})


#  serial reader thread

def _serial_reader(port_name: str, baud: int) -> None:
    global _serial_port
    ser = None
    try:
        log.info("Opening %s @ %d baud …", port_name, baud)
        ser = serial.Serial(port_name, baud, timeout=0.1)
        _serial_port = ser
        if not _serial_running.is_set():
            return
        socketio.emit("serial_status", {"status": "connected", "port": port_name})
        while _serial_running.is_set():
            chunk = ser.read(ser.in_waiting or 1)
            if chunk:
                _handle_stream_bytes(chunk)
    except (serial.SerialException, OSError, ValueError) as exc:
        log.error("Serial error: %s", exc)
        socketio.emit("serial_status", {"status": "error", "message": str(exc)})
    finally:
        if ser is not None:
            try:
                ser.close()
            except (serial.SerialException, OSError):
                log.exception("Could not close serial port")
        _serial_port = None
        _serial_running.clear()
        socketio.emit("serial_status", {"status": "disconnected"})


def _start_serial(port_name: str, baud: int) -> bool:
    global _serial_thread, _stream_buf, _last_accel, _samples_ok, _last_punch_sample
    with _serial_control_lock:
        if _serial_thread is not None and _serial_thread.is_alive():
            return False
        _buffer.clear()
        _stream_buf = bytearray()
        _last_accel = [0.0, 0.0, 0.0]
        _samples_ok = 0
        _last_punch_sample = -WINDOW_LEN
        _serial_running.set()
        _serial_thread = threading.Thread(target=_serial_reader, args=(port_name, baud), daemon=True)
        _serial_thread.start()
        return True


_SYNC = b"\xff\xff"
_MAX_STREAM_BUF = 8192   # discard if we can't find a second sync within this many bytes

def _handle_stream_bytes(chunk: bytes) -> int:
    """Append raw bytes to the stream buffer and decode any complete packets.
    Returns the number of packets successfully decoded."""
    global _stream_buf
    _stream_buf.extend(chunk)

    decoded = 0
    while True:
        # Ensure buffer starts at a sync marker.
        idx = _stream_buf.find(_SYNC)
        if idx == -1:
            # Keep last byte in case it is the first 0xFF of an upcoming marker.
            _stream_buf = _stream_buf[-1:] if _stream_buf else bytearray()
            break
        if idx > 0:
            _stream_buf = _stream_buf[idx:]

        # Find the next sync marker to know where this packet ends.
        next_idx = _stream_buf.find(_SYNC, 2)
        if next_idx == -1:
            if len(_stream_buf) > _MAX_STREAM_BUF:
                _stream_buf = _stream_buf[-1:]
            break   # packet not yet complete

        raw_packet = bytes(_stream_buf[:next_idx])
        _stream_buf = _stream_buf[next_idx:]

        if _handle_binary_packet(raw_packet):
            decoded += 1

    return decoded


def _handle_binary_packet(raw_packet: bytes) -> bool:
    """Decode one binary packet and push its gyro+accel samples into the buffer.
    Returns True on success."""
    global _last_accel, _samples_ok, _last_sensor_emit_t

    try:
        _, chunks = decode_packet(raw_packet)
    except (ValueError, struct.error):
        return False

    gyro_samples = chunks.get(GYRO_ID, [])
    acc_samples  = chunks.get(ACC_ID,  [])

    gyro_scale = ARRAY_LAYOUT[GYRO_ID]["scale"]
    acc_scale  = ARRAY_LAYOUT[ACC_ID]["scale"]

    if acc_samples:
        last_raw = acc_samples[-1]
        _last_accel = [v * acc_scale for v in last_raw]

    if not gyro_samples:
        return bool(acc_samples)

    ax, ay, az = _last_accel

    for i, gyro_raw in enumerate(gyro_samples):
        # Interpolate accel linearly across the gyro samples in this packet.
        if acc_samples and len(acc_samples) > 1:
            t = i / max(len(gyro_samples) - 1, 1)
            idx = min(int(t * (len(acc_samples) - 1)), len(acc_samples) - 2)
            frac = t * (len(acc_samples) - 1) - idx
            r0, r1 = acc_samples[idx], acc_samples[idx + 1]
            ax = (r0[0] + frac * (r1[0] - r0[0])) * acc_scale
            ay = (r0[1] + frac * (r1[1] - r0[1])) * acc_scale
            az = (r0[2] + frac * (r1[2] - r0[2])) * acc_scale

        gx = gyro_raw[0] * gyro_scale
        gy = gyro_raw[1] * gyro_scale
        gz = gyro_raw[2] * gyro_scale

        _buffer.append((ax, ay, az, gx, gy, gz))
        _samples_ok += 1

        if _samples_ok == 1:
            log.info("First valid sample — ax=%.3f ay=%.3f az=%.3f gx=%.3f gy=%.3f gz=%.3f",
                     ax, ay, az, gx, gy, gz)

    now = time.monotonic()
    if now - _last_sensor_emit_t >= _SENSOR_EMIT_INTERVAL:
        socketio.emit("sensor_data", {"ax": ax, "ay": ay, "az": az,
                                       "gx": gx, "gy": gy, "gz": gz})
        _last_sensor_emit_t = now

    if model is not None:
        _maybe_detect_and_infer()

    return True


#  REST endpoints

@app.before_request
def check_origin():
    # The browser is served by this app; external sites must not control its serial port.
    origin = request.headers.get("Origin")
    if request.method == "POST" and origin and origin.rstrip("/") != request.host_url.rstrip("/"):
        return jsonify({"error": "Cross-origin requests are not allowed"}), 403


@app.route("/<path:filename>")
def frontend_asset(filename):
    from flask import abort
    path = (_FRONTEND_DIR / filename).resolve()
    if not path.is_relative_to(_FRONTEND_DIR):
        abort(404)
    allowed = {"index.html", "app.jsx", "styles.css", "lib/ai.js"}
    if filename not in allowed and not (
        path.parent == _FRONTEND_DIR / "components" and path.suffix == ".jsx"
    ) and not (path.parent == _FRONTEND_DIR / "assets/gifs" and path.suffix == ".gif"):
        abort(404)
    return send_from_directory(_FRONTEND_DIR, filename)


@app.route("/")
def index():
    return send_from_directory(_FRONTEND_DIR, "index.html")


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status":       "ok",
        "model_loaded": model is not None and scaler_std is not None,
        "serial_open":  _serial_port is not None and _serial_port.is_open,
        "buffer_size":  len(_buffer),
    })


@app.route("/list_ports", methods=["GET"])
def list_ports():
    ports = [
        {"device": p.device, "description": p.description, "hwid": p.hwid}
        for p in serial.tools.list_ports.comports()
    ]
    return jsonify({"ports": ports})


@app.route("/connect", methods=["POST"])
def connect_serial():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Expected a JSON object"}), 400
    port_name = body.get("port")
    baud = body.get("baud", 115200)
    if not isinstance(port_name, str) or not port_name.strip():
        return jsonify({"error": "port is required"}), 400
    try:
        if isinstance(baud, bool) or isinstance(baud, float):
            raise ValueError
        baud = int(baud)
        if baud <= 0:
            raise ValueError
    except (ValueError, TypeError):
        return jsonify({"error": "baud must be a positive integer"}), 400
    if not _start_serial(port_name, baud):
        return jsonify({"error": "already connected or stopping — disconnect first"}), 409
    return jsonify({"status": "connecting", "port": port_name, "baud": baud})


@app.route("/disconnect", methods=["POST"])
def disconnect_serial():
    with _serial_control_lock:
        _serial_running.clear()
        if _serial_thread is not None:
            _serial_thread.join(timeout=2)
            if _serial_thread.is_alive():
                return jsonify({"error": "Serial reader is still stopping; retry shortly"}), 503
    return jsonify({"status": "disconnected"})


@app.route("/set_punch", methods=["POST"])
def set_punch():
    global _expected_punch
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Expected a JSON object"}), 400
    punch = str(body.get("punch", "JAB")).upper()
    if punch not in MOVE_CLASSES:
        return jsonify({"error": f"Unknown punch: {punch}"}), 400
    with _lock:
        _expected_punch = punch
    return jsonify({"expected_punch": punch})


@app.route("/upload_bin", methods=["POST"])
def upload_bin():
    """Decode an uploaded .bin file, run inference on every detected punch,
    and return all results as a JSON array.

    The browser sends a multipart/form-data POST with:
        file     — the .bin binary
        punch    — expected punch type (e.g. 'JAB')
    """
    # guard against requests arriving before the model is ready
    if model is None:
        return jsonify({"error": "Model not loaded yet — try again in a moment"}), 503

    if "file" not in request.files:
        return jsonify({"error": "No file part in request"}), 400

    f = request.files["file"]
    if not f.filename:
        return jsonify({"error": "Empty filename"}), 400

    expected = request.form.get("punch", "JAB").upper()
    if expected not in MOVE_CLASSES:
        return jsonify({"error": f"Unknown punch type: {expected}"}), 400

    raw_bytes = f.read()
    if len(raw_bytes) == 0:
        return jsonify({"error": "Uploaded file is empty"}), 400

    # decode binary stream
    try:
        arrays, meta = decode_stream(raw_bytes, strict=False)
    except ValueError as exc:
        return jsonify({"error": f"Decode failed: {exc}"}), 422

    t_gyro = arrays["t_gyro"]   # (N,)   seconds
    y_gyro = arrays["y_gyro"]   # (N, 3) °/s
    t_acc  = arrays["t_acc"]    # (M,)   seconds
    y_acc  = arrays["y_acc"]    # (M, 3) m/s²-equivalent

    if y_gyro.shape[0] < WINDOW_LEN:
        return jsonify({
            "error": f"Not enough gyro samples after decode "
                     f"({y_gyro.shape[0]} < {WINDOW_LEN} needed)"
        }), 422

    try:
        processed_signal = preprocess_arrays(arrays)
        acc_on_gyro = resample_to_grid(t_acc, y_acc, t_gyro)
    except ValueError as exc:
        return jsonify({"error": f"Invalid sensor data: {exc}"}), 422
    signal_raw = np.concatenate([acc_on_gyro, y_gyro], axis=1)
    peaks = detect_peaks(processed_signal)

    results = []
    for peak_idx, peak in enumerate(peaks):
        window = extract_window(processed_signal, peak)
        if window is None:
            continue
        window_raw = extract_window(signal_raw, peak)
        try:
            # Match dataset construction: float32 window, then training-set scaling.
            scaled = window.astype(np.float32) / scaler_std
            res = _run_inference(window_raw, expected=expected, processed=scaled)
            peak_time = float(t_gyro[peak]) if peak < len(t_gyro) else None
            res["peak_index"] = peak_idx
            res["peak_time_s"] = round(peak_time, 3) if peak_time is not None else None
            results.append(res)
        except Exception as exc:
            results.append({
                "peak_index": peak_idx,
                "error": str(exc),
            })

    if not results:
        return jsonify({"error": "No complete punch windows found", "decode_meta": meta}), 422

    return jsonify({
        "filename": f.filename,
        "expected_punch": expected,
        "decode_meta": meta,
        "total_gyro_samples": int(y_gyro.shape[0]),
        "duration_s": round(float(t_gyro[-1]), 2) if len(t_gyro) else 0,
        "peaks_found": len(peaks),
        "results": results,
    })


@app.route("/predict", methods=["POST"])
def predict_single():
    """One-shot REST endpoint — useful for testing without a serial port.

    Body: { gx, gy, gz, ax, ay, az, expected }
    The server pads a single sample into a centred window, runs inference,
    and returns the result synchronously.
    """
    # guard against model-not-loaded here too
    if model is None:
        return jsonify({"error": "Model not loaded yet — try again in a moment"}), 503

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Expected a JSON object"}), 400
    required = {"gx", "gy", "gz", "ax", "ay", "az", "expected"}
    missing = required - body.keys()
    if missing:
        return jsonify({"error": f"Missing fields: {missing}"}), 400

    try:
        gx = float(body["gx"]); gy = float(body["gy"]); gz = float(body["gz"])
        ax = float(body["ax"]); ay = float(body["ay"]); az = float(body["az"])
        expected = str(body["expected"]).upper()
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400

    if expected not in MOVE_CLASSES:
        return jsonify({"error": f"Unknown punch type: {expected}"}), 400

    # Build a window: the single sample placed at the centre, rest zeroed.
    window = np.zeros((WINDOW_LEN, 6), dtype=np.float64)
    window[WINDOW_LEN // 2] = [ax, ay, az, gx, gy, gz]

    if not np.isfinite(window).all():
        return jsonify({"error": "Sensor values must be finite"}), 400
    result = _run_inference(window, expected=expected)
    return jsonify(result)


#  Socket.IO events

@socketio.on("connect")
def on_ws_connect():
    from flask import request as _req
    with _connected_sids_lock:
        _connected_sids.add(_req.sid)
        count = len(_connected_sids)
    log.info("Browser connected  sid=%s  total=%d", _req.sid, count)
    socketio.emit("serial_status", {
        "status": "connected" if (_serial_port and _serial_port.is_open) else "disconnected"
    }, to=_req.sid)


@socketio.on("disconnect")
def on_ws_disconnect(reason=None):
    from flask import request as _req
    with _connected_sids_lock:
        _connected_sids.discard(_req.sid)
        count = len(_connected_sids)
    log.info("Browser disconnected  sid=%s  remaining=%d", _req.sid, count)


@socketio.on("set_punch")
def on_ws_set_punch(data):
    global _expected_punch
    if not isinstance(data, dict):
        return
    punch = str(data.get("punch", "JAB")).upper()
    if punch in MOVE_CLASSES:
        with _lock:
            _expected_punch = punch


#  CLI

def main() -> None:
    parser = argparse.ArgumentParser(description="sensAI PySerial inference server")
    parser.add_argument("--model",   default="DilatedCNN", choices=list(MOVE_MODELS))
    parser.add_argument("--weights", type=Path,
                        default=None)
    parser.add_argument("--dataset", type=Path, default=_TRAINING_DIR / "dataset.npz")
    parser.add_argument("--port",    default=None,
                        help="Serial port (e.g. COM3, /dev/ttyUSB0, /dev/cu.usbmodem*). "
                             "Omit to start without auto-connecting.")
    parser.add_argument("--baud",    type=int, default=115200)
    parser.add_argument("--host",    default="127.0.0.1")
    parser.add_argument("--http-port", type=int, default=5000)
    parser.add_argument("--list-ports", action="store_true",
                        help="Print available serial ports and exit.")
    args = parser.parse_args()

    if args.list_ports:
        for p in serial.tools.list_ports.comports():
            print(f"  {p.device:20s}  {p.description}")
        return

    if args.weights is None:
        args.weights = _TRAINING_DIR / f"runs/move_classifier/weights/{args.model}_best.pt"
    if args.baud <= 0 or not 1 <= args.http_port <= 65535:
        parser.error("--baud must be positive and --http-port must be in 1..65535")

    if not args.weights.exists():
        raise FileNotFoundError(f"Weights not found: {args.weights}")
    if not args.dataset.exists():
        raise FileNotFoundError(f"dataset.npz not found: {args.dataset}")

    load_model(args.model, args.weights, args.dataset)

    # Auto-connect to the serial port if given on the command line.
    if args.port:
        _start_serial(args.port, args.baud)

    log.info("sensAI server running on http://%s:%d", args.host, args.http_port)
    log.info("WebSocket: ws://%s:%d/socket.io/", args.host, args.http_port)
    socketio.run(app, host=args.host, port=args.http_port, debug=False,
                 allow_unsafe_werkzeug=True)


if __name__ == "__main__":
    main()
