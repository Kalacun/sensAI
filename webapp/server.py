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
    pip install flask flask-socketio flask-cors pyserial numpy torch scipy eventlet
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
from flask_cors import CORS
from flask_socketio import SocketIO

#  resolve training/ so imports and default paths work from any cwd
import sys as _sys
_TRAINING_DIR = Path(__file__).resolve().parent.parent / "training"
_sys.path.insert(0, str(_TRAINING_DIR))

#  local project modules
from decode_logger_data import ARRAY_LAYOUT, ACC_ID, GYRO_ID, decode_packet, decode_stream
from models import MOVE_MODELS
from prepare_dataset import (
    HPF_HZ,
    TARGET_HZ,
    WINDOW_LEN,
    estimate_gravity_direction,
    highpass,
    rotation_to_canonical_down,
)

#  constants
MOVE_CLASSES = ["JAB", "CROSS", "HOOK", "UPPERCUT"]

# Minimum samples between two detected punches (avoids double-triggering).
# 0.4 s × 100 Hz = 40 samples.
PEAK_MIN_DIST = int(0.5 * TARGET_HZ)

# Peak threshold: gyro_magnitude must exceed mean + N × std of the buffer.
PEAK_THRESHOLD_SD = 1.5

# Gate in the original dataset scale, before display-only calibration.
ACCEL_GATE_MS2 = 20.0

# How many samples to keep in the rolling buffer (3 s @ 100 Hz).
BUFFER_LEN = int(3.0 * TARGET_HZ)

FEEDBACK = {
    ("JAB",      True):  "Clean jab — good snap and retraction.",
    ("JAB",      False): "Jab needs work — watch your retraction speed and wrist alignment.",
    ("CROSS",    True):  "Solid cross — good hip rotation and extension.",
    ("CROSS",    False): "Cross needs work — drive from the hip, don't arm-punch.",
    ("HOOK",     True):  "Nice hook — elbow stayed level, torso led the arc.",
    ("HOOK",     False): "Hook needs work — keep the elbow at 90° and lead with the hip.",
    ("UPPERCUT", True):  "Strong uppercut — good leg drive and compact elbow.",
    ("UPPERCUT", False): "Uppercut needs work — use your legs and keep the elbow tight.",
}
ISSUES = {
    ("JAB",      False): ["slow retraction", "wrist misalignment"],
    ("CROSS",    False): ["arm-only punch", "insufficient hip rotation"],
    ("HOOK",     False): ["dropped elbow", "shoulder-led arc"],
    ("UPPERCUT", False): ["no leg drive", "elbow flaring"],
}

#  Flask / Socket.IO app
_FRONTEND_DIR = Path(__file__).resolve().parent

app = Flask(__name__, static_folder=str(_FRONTEND_DIR), static_url_path="")
app.config["SECRET_KEY"] = "sensai-secret"
CORS(app, resources={r"/*": {"origins": "*"}})
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

# shared state (protected by a threading.Lock where mutated)
_lock = threading.Lock()

model:      torch.nn.Module | None = None
scaler_std: np.ndarray       | None = None
device = torch.device("cpu")

# Rolling buffer: deque of (ax, ay, az, gx, gy, gz) float tuples.
_buffer: deque[tuple] = deque(maxlen=BUFFER_LEN)

# Sample index of the last accepted peak, independent of USB batching.
_last_peak_sample = -PEAK_MIN_DIST

# Current expected punch type (set by the browser via /set_punch).
_expected_punch: str = "JAB"

# Serial port handle.
_serial_port: serial.Serial | None = None
_display_accel_ratio = 1.0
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

    if torch.cuda.is_available():
        device = torch.device("cuda")
    elif torch.backends.mps.is_available():
        device = torch.device("mps")

    model = MOVE_MODELS[model_name](n_classes=len(MOVE_CLASSES))
    state = torch.load(weights_path, map_location=device, weights_only=True)
    model.load_state_dict(state)
    model.to(device)
    model.eval()
    log.info("Loaded %s from %s", model_name, weights_path)

    data = np.load(dataset_path, allow_pickle=True)
    scaler_std = data["scaler_std"].astype(np.float32)
    log.info("scaler_std: %s", np.round(scaler_std, 3).tolist())


# preprocessing

def _preprocess_window(raw_window: np.ndarray) -> np.ndarray:
    """(WINDOW_LEN, 6) raw float64 → (WINDOW_LEN, 6) preprocessed float32.

    Mirrors prepare_dataset.preprocess() but operates on an already-uniform
    100 Hz buffer (no resampling needed — serial samples arrive at ~100 Hz).
    """
    gyro = raw_window[:, 3:6].copy()   # gx gy gz  (°/s)
    acc  = raw_window[:, 0:3].copy()   # ax ay az  (m/s²)

    # Frame alignment: rotate so static gravity → (0, 0, 1).
    gravity = estimate_gravity_direction(acc, gyro, TARGET_HZ)
    R = rotation_to_canonical_down(gravity)
    gyro = gyro @ R.T
    acc  = acc  @ R.T

    # Gyro bias removal.
    gyro -= gyro.mean(axis=0, keepdims=True)

    # High-pass filter on accel to remove residual gravity / slow drift.
    if len(acc) > 30:
        acc = highpass(acc, HPF_HZ, TARGET_HZ)
    else:
        acc -= acc.mean(axis=0, keepdims=True)

    signal = np.concatenate([gyro, acc], axis=1).astype(np.float32)

    # Scale by training-set std.
    if scaler_std is not None:
        signal = signal / scaler_std

    return signal


def _run_inference(window: np.ndarray) -> dict:
    """Preprocess window and run the classifier. Returns a result dict."""
    processed = _preprocess_window(window)
    x = torch.from_numpy(processed).unsqueeze(0).to(device)   # (1, 100, 6)

    with torch.no_grad():
        logits = model(x)
        probs  = torch.softmax(logits, dim=1)[0].cpu().numpy()

    pred_idx       = int(probs.argmax())
    punch_detected = MOVE_CLASSES[pred_idx]
    confidence     = int(round(float(probs[pred_idx]) * 100))

    with _lock:
        expected = _expected_punch

    is_correct = (punch_detected == expected) and (confidence >= 50)
    verdict    = "CORRECT" if is_correct else "WRONG"

    feedback = FEEDBACK.get((expected, is_correct), "")
    issues   = ISSUES.get((expected, is_correct), [])

    return {
        "verdict":        verdict,
        "confidence":     confidence,
        "punch_detected": punch_detected,
        "feedback":       feedback,
        "issues":         issues,
        "all_probs":      {cls: float(f"{p:.3f}") for cls, p in zip(MOVE_CLASSES, probs)},
        # send raw window back so the browser can render the spectrogram
        "window_data":    window.tolist(),
    }


# peak detection on rolling buffer

def _maybe_detect_and_infer() -> None:
    """Called after every new sample. Detects a punch peak in the buffer and,
    if one is found and enough time has elapsed, runs inference and broadcasts."""
    global _last_peak_sample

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

    # Search the middle half, then wait until the entire centered window exists.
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

    # A sliding window may rediscover the same peak or its quick retraction.
    # Measure separation between the actual peak samples, not inference calls.
    peak_sample = _samples_ok - len(arr) + abs_peak
    if peak_sample - _last_peak_sample < PEAK_MIN_DIST:
        return
    window = arr[start:end]
    _last_peak_sample = peak_sample

    # Run inference in the same thread (fast on CPU for small models).
    try:
        result = _run_inference(window)
        socketio.emit("punch_result", result)
        log.info("Punch: %s (%d%%) → %s", result['punch_detected'], result['confidence'], result['verdict'])
    except Exception as exc:
        log.error("Inference error: %s", exc, exc_info=True)
        socketio.emit("infer_error", {"error": str(exc)})


#  serial reader thread

def _serial_reader(port_name: str, baud: int) -> None:
    global _serial_port, _display_accel_ratio
    # Keep the original dataset scaling for classifier inputs. This board
    # transmits left-aligned ±2 g samples (16384 raw counts per g).
    board = next((p for p in serial.tools.list_ports.comports() if p.device == port_name), None)
    is_sensai = board and 'sensAI IMUstream' in (board.description or '')
    _display_accel_ratio = (9.80665 / 16384 / ARRAY_LAYOUT[ACC_ID]["scale"]) if is_sensai else 1.0
    log.info("Opening %s @ %d baud …", port_name, baud)
    try:
        ser = serial.Serial(port_name, baud, timeout=1)
        _serial_port = ser
    except serial.SerialException as exc:
        _serial_running.clear()
        log.error("FAILED to open port: %s", exc)
        socketio.emit("serial_status", {"status": "error", "message": str(exc)})
        return

    log.info("Serial port open. Emitting connected status…")
    socketio.emit("serial_status", {"status": "connected", "port": port_name})
    log.info("Connected to %s", port_name)

    bytes_received = 0
    packets_decoded = 0
    last_log_t = time.monotonic()

    while _serial_running.is_set():
        try:
            chunk = ser.read(ser.in_waiting or 1)
        except serial.SerialException as exc:
            log.error("Read error: %s", exc)
            socketio.emit("serial_status", {"status": "error", "message": str(exc)})
            break

        if not chunk:
            continue

        bytes_received += len(chunk)
        packets_decoded += _handle_stream_bytes(chunk)

        now = time.monotonic()
        if now - last_log_t >= 5.0:
            log.debug(
                "Serial throughput: %d bytes, %d packets in last 5 s  |  buffer=%d  samples=%d",
                bytes_received, packets_decoded, len(_buffer), _samples_ok,
            )
            bytes_received = 0
            packets_decoded = 0
            last_log_t = now

    try:
        ser.close()
    except Exception:
        pass
    _serial_port = None
    _serial_running.clear()
    socketio.emit("serial_status", {"status": "disconnected"})
    log.info("Port closed.")


_SYNC = b"\xff\xff"
_MAX_STREAM_BUF = 8192   # discard if we can't find a second sync within this many bytes

def _handle_stream_bytes(chunk: bytes) -> int:
    """Append raw bytes to the stream buffer and decode any complete packets.
    Returns the number of packets successfully decoded."""
    global _stream_buf
    _stream_buf.extend(chunk)

    # Trim runaway buffer (sync marker never found in a long window → corrupt data).
    if len(_stream_buf) > _MAX_STREAM_BUF:
        idx = _stream_buf.find(_SYNC, 1)
        _stream_buf = _stream_buf[idx:] if idx != -1 else bytearray()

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

    if not gyro_samples:
        return False

    gyro_scale = ARRAY_LAYOUT[GYRO_ID]["scale"]
    acc_scale  = ARRAY_LAYOUT[ACC_ID]["scale"]

    if acc_samples:
        last_raw = acc_samples[-1]
        _last_accel = [v * acc_scale for v in last_raw]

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
        k = _display_accel_ratio
        socketio.emit("sensor_data", {"ax": ax*k, "ay": ay*k, "az": az*k,
                                       "gx": gx, "gy": gy, "gz": gz})
        _last_sensor_emit_t = now

    if model is not None:
        _maybe_detect_and_infer()

    return True


#  REST endpoints

@app.route("/")
def index():
    return send_from_directory(_FRONTEND_DIR, "index.html")


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status":       "ok",
        "model_loaded": model is not None,
        "serial_open":  _serial_port is not None and _serial_port.is_open,
        "buffer_size":  len(_buffer),
        "samples_received": _samples_ok,
        "port": _serial_port.port if _serial_port else None,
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
    global _serial_thread
    body = request.get_json(force=True)
    port_name = body.get("port", "")
    baud      = int(body.get("baud", 115200))

    if not port_name:
        return jsonify({"error": "port is required"}), 400

    if _serial_running.is_set() or (_serial_thread and _serial_thread.is_alive()):
        return jsonify({"error": "already connected — disconnect first"}), 400

    _buffer.clear()
    global _stream_buf, _last_accel, _samples_ok, _last_peak_sample
    _last_peak_sample = -PEAK_MIN_DIST
    _stream_buf = bytearray()
    _last_accel = [0.0, 0.0, 0.0]
    _samples_ok = 0
    _serial_running.set()
    _serial_thread = threading.Thread(
        target=_serial_reader, args=(port_name, baud), daemon=True
    )
    _serial_thread.start()
    return jsonify({"status": "connecting", "port": port_name, "baud": baud})


@app.route("/disconnect", methods=["POST"])
def disconnect_serial():
    _serial_running.clear()
    # Let the reader close its own port once the bounded read returns.
    if _serial_thread and _serial_thread.is_alive():
        _serial_thread.join(timeout=1.5)
    return jsonify({"status": "disconnected"})


@app.route("/set_punch", methods=["POST"])
def set_punch():
    global _expected_punch
    body = request.get_json(force=True)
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

    # resample accel onto gyro time grid
    from prepare_dataset import resample_to_grid, detect_peaks, extract_window
    acc_on_gyro = resample_to_grid(t_acc, y_acc, t_gyro)   # (N, 3)

    # Build the (N, 6)  [ax ay az gx gy gz] signal that _preprocess_window expects.
    signal_raw = np.concatenate([acc_on_gyro, y_gyro], axis=1)  # (N, 6)

    # detect all punch peaks
    signal_gyro_first = np.concatenate([y_gyro, acc_on_gyro], axis=1)  # (N,6) gyro cols 0:3
    peaks = detect_peaks(signal_gyro_first)

    if not peaks:
        return jsonify({
            "error": "No punch peaks detected in the file.",
            "meta": meta,
        }), 422

    #  run inference for each peak
    with _lock:
        global _expected_punch
        _expected_punch = expected

    results = []
    for peak_idx, peak in enumerate(peaks):
        window_gyro_first = extract_window(signal_gyro_first, peak)
        if window_gyro_first is None:
            continue

        # Re-arrange back to [ax ay az gx gy gz] for _preprocess_window
        window_raw = np.concatenate(
            [window_gyro_first[:, 3:6], window_gyro_first[:, 0:3]], axis=1
        )

        try:
            res = _run_inference(window_raw)
            peak_time = float(t_gyro[peak]) if peak < len(t_gyro) else None
            res["peak_index"] = peak_idx
            res["peak_time_s"] = round(peak_time, 3) if peak_time is not None else None
            results.append(res)
        except Exception as exc:
            results.append({
                "peak_index": peak_idx,
                "error": str(exc),
            })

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

    body = request.get_json(force=True)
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

    with _lock:
        global _expected_punch
        _expected_punch = expected

    result = _run_inference(window)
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
        "status": "connected" if (_serial_port and _serial_port.is_open) else "disconnected",
        "port": _serial_port.port if _serial_port else None,
    }, to=_req.sid)


@socketio.on("disconnect")
def on_ws_disconnect():
    from flask import request as _req
    with _connected_sids_lock:
        _connected_sids.discard(_req.sid)
        count = len(_connected_sids)
    log.info("Browser disconnected  sid=%s  remaining=%d", _req.sid, count)


@socketio.on("set_punch")
def on_ws_set_punch(data):
    global _expected_punch
    punch = str(data.get("punch", "JAB")).upper()
    if punch in MOVE_CLASSES:
        with _lock:
            _expected_punch = punch


#  CLI

def main() -> None:
    parser = argparse.ArgumentParser(description="sensAI PySerial inference server")
    parser.add_argument("--model",   default="DilatedCNN", choices=list(MOVE_MODELS))
    parser.add_argument("--weights", type=Path,
                        default=_TRAINING_DIR / "runs/move_classifier/weights/DilatedCNN_best.pt")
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

    if not args.weights.exists():
        raise FileNotFoundError(f"Weights not found: {args.weights}")
    if not args.dataset.exists():
        raise FileNotFoundError(f"dataset.npz not found: {args.dataset}")

    load_model(args.model, args.weights, args.dataset)

    # Auto-connect to the serial port if given on the command line.
    if args.port:
        _serial_running.set()
        _serial_thread = threading.Thread(
            target=_serial_reader, args=(args.port, args.baud), daemon=True
        )
        _serial_thread.start()

    log.info("sensAI server running on http://%s:%d", args.host, args.http_port)
    log.info("WebSocket: ws://%s:%d/socket.io/", args.host, args.http_port)
    socketio.run(app, host=args.host, port=args.http_port, debug=False,
                 allow_unsafe_werkzeug=True)


if __name__ == "__main__":
    main()
