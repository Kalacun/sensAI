#!/usr/bin/env python3
"""
simulate_board.py — continuous STM32 board simulator for sensAI.

Creates a virtual serial port pair (no socat needed) and streams real IMU
data at 100 Hz so the sensor display always shows a live signal. Punch
recordings from training/data/ are injected on demand via keyboard commands.

Usage
-----
Terminal A (this script):
    python3 simulate_board.py

Terminal B (server — use the port printed above):
    cd webapp && python server.py --port /dev/ttys005   # port from Terminal A

Browser:
    http://127.0.0.1:5000  → pick mode (server is already connected via --port)

Controls (type in Terminal A, then press Enter):
    Enter       random punch from any move
    j           JAB
    c           CROSS
    h           HOOK
    u           UPPERCUT
    q           quit
"""
from __future__ import annotations

import os, pty, random, struct, sys, termios, threading, time, tty
from pathlib import Path

import numpy as np

# ── paths ─────────────────────────────────────────────────────────────────────
REPO_ROOT = Path(__file__).resolve().parent
TRAINING  = REPO_ROOT / "training"
DATA_DIR  = TRAINING / "data"
sys.path.insert(0, str(TRAINING))

from decode_logger_data import GYRO_ID, ACC_ID, ARRAY_LAYOUT, crc16_ansi, decode_stream

GYRO_SCALE = ARRAY_LAYOUT[GYRO_ID]["scale"]   # 8.75e-3  deg/s per LSB
ACC_SCALE  = ARRAY_LAYOUT[ACC_ID ]["scale"]   # 9.8e-4   m/s² per LSB
TARGET_HZ  = 100.0
DT         = 1.0 / TARGET_HZ                  # 10 ms

# ── packet builder ────────────────────────────────────────────────────────────

def _stuff(data: bytes) -> bytes:
    out = bytearray()
    for b in data:
        if b in (0xFF, 0xFE):
            out += bytes([0xFE, b ^ 0xFE])
        else:
            out.append(b)
    return bytes(out)


def _chunk(sensor_id: int, samples: list[tuple], fmt: str) -> bytes:
    raw    = b"".join(struct.pack(fmt, *s) for s in samples)
    header = struct.pack("<BHB", sensor_id, len(raw) - 1, 0)
    return header + raw


def build_packet(ts: int,
                 gyro: list[tuple],
                 acc:  list[tuple]) -> bytes:
    # Only include acc chunk when there are samples (every 4th packet).
    # Empty acc chunk would produce len(raw)-1 = -1 which overflows uint16.
    chunks = _chunk(GYRO_ID, gyro, "<hhh")
    if acc:
        chunks += _chunk(ACC_ID, acc, "<hhh")
    payload_no_crc  = struct.pack("<IH", ts, len(chunks) - 1) + chunks
    crc             = crc16_ansi(payload_no_crc)
    stuffed         = _stuff(payload_no_crc + struct.pack("<H", crc))
    return b"\xFF\xFF\x00" + stuffed

# ── recording loader ──────────────────────────────────────────────────────────

def load_recordings() -> dict[str, list[Path]]:
    result: dict[str, list[Path]] = {}
    if not DATA_DIR.exists():
        return result
    for move_dir in sorted(DATA_DIR.iterdir()):
        if move_dir.is_dir():
            bins = sorted(move_dir.rglob("*.bin"))
            if bins:
                result[move_dir.name] = bins
    return result


def load_bin(path: Path) -> tuple[np.ndarray, np.ndarray]:
    arrays, _ = decode_stream(path.read_bytes(), strict=False)
    gyro_i = np.round(arrays["y_gyro"] / GYRO_SCALE).astype(np.int16)
    acc_i  = np.round(arrays["y_acc"]  / ACC_SCALE ).astype(np.int16)
    return gyro_i, acc_i

# ── idle signal ───────────────────────────────────────────────────────────────
# Slow sinusoidal drift on all axes so the sensor display always shows motion.

_rng = np.random.default_rng(0)

def idle_gyro(t: float) -> tuple[int, int, int]:
    """Slow wrist micro-motion: sine waves on each axis + small noise."""
    gx = 8  * np.sin(2 * np.pi * 0.3 * t) + _rng.normal(0, 1.5)
    gy = 5  * np.sin(2 * np.pi * 0.17 * t + 1.1) + _rng.normal(0, 1.5)
    gz = 3  * np.cos(2 * np.pi * 0.23 * t + 0.5) + _rng.normal(0, 1.0)
    # convert °/s → LSB
    return (int(round(gx / GYRO_SCALE)),
            int(round(gy / GYRO_SCALE)),
            int(round(gz / GYRO_SCALE)))


def idle_acc(t: float) -> tuple[int, int, int]:
    """Gravity (~9.8 m/s²) on z-axis with slow tilt variation."""
    ax = 0.4  * np.sin(2 * np.pi * 0.11 * t) + _rng.normal(0, 0.05)
    ay = 0.3  * np.cos(2 * np.pi * 0.13 * t) + _rng.normal(0, 0.05)
    az = 9.8  + 0.2 * np.sin(2 * np.pi * 0.07 * t) + _rng.normal(0, 0.05)
    return (int(round(ax / ACC_SCALE)),
            int(round(ay / ACC_SCALE)),
            int(round(az / ACC_SCALE)))

# ── streamer thread ───────────────────────────────────────────────────────────

class Streamer:
    def __init__(self, master_fd: int, recordings: dict[str, list[Path]]):
        self._fd          = master_fd
        self._recordings  = recordings
        self._queue: list[tuple[np.ndarray, np.ndarray]] = []
        self._lock        = threading.Lock()
        self._running     = True

    def queue_punch(self, move: str | None = None) -> str:
        if not self._recordings:
            return "No recordings found."
        if move and move.upper() in self._recordings:
            bins = self._recordings[move.upper()]
            label = move.upper()
        else:
            label, bins = random.choice(list(self._recordings.items()))
        path = random.choice(bins)
        gyro_i, acc_i = load_bin(path)
        with self._lock:
            self._queue.append((gyro_i, acc_i))
        return f"→ queued {label}  ({path.name})"

    def stop(self):
        self._running = False

    def run(self):
        ts          = 0
        acc_tick    = 0          # accel fires at 25 Hz (every 4th gyro sample)
        t           = 0.0        # elapsed time for idle waveform phase

        playback: tuple[np.ndarray, np.ndarray] | None = None
        play_idx = 0

        while self._running:
            t0 = time.monotonic()

            # pick up next recording when idle
            if playback is None:
                with self._lock:
                    if self._queue:
                        playback  = self._queue.pop(0)
                        play_idx  = 0

            # choose sample values
            if playback is not None:
                gyro_arr, acc_arr = playback
                if play_idx < len(gyro_arr):
                    g = tuple(int(v) for v in gyro_arr[play_idx])
                    a_idx = min(play_idx // 4, len(acc_arr) - 1)
                    a = tuple(int(v) for v in acc_arr[a_idx])
                    play_idx += 1
                else:
                    playback = None          # recording finished
                    g = idle_gyro(t)
                    a = idle_acc(t)
            else:
                g = idle_gyro(t)
                a = idle_acc(t)

            # accel only on every 4th packet (25 Hz)
            acc_samples = [a] if acc_tick % 4 == 0 else []
            pkt = build_packet(ts, [g], acc_samples)

            try:
                os.write(self._fd, pkt)
            except OSError:
                break   # server closed the port

            ts = (ts + int(DT * 1000)) % (2 ** 32)
            acc_tick += 1
            t        += DT

            sleep = DT - (time.monotonic() - t0)
            if sleep > 0:
                time.sleep(sleep)

# ── main ──────────────────────────────────────────────────────────────────────

MOVE_KEYS = {"j": "JAB", "c": "CROSS", "h": "HOOK", "u": "UPPERCUT"}

def main():
    recordings = load_recordings()

    master_fd, slave_fd = pty.openpty()
    slave_name = os.ttyname(slave_fd)

    # raw mode so binary packets pass through unchanged
    attrs = termios.tcgetattr(master_fd)
    tty.setraw(master_fd)

    streamer = Streamer(master_fd, recordings)
    threading.Thread(target=streamer.run, daemon=True).start()

    moves_found = ", ".join(recordings.keys()) if recordings else "none"

    col = 41
    line_port   = f"python server.py --port {slave_name}"
    line_padded = f"║  {line_port:<54}║"
    print(f"""
╔════════════════════════════════════════════════════════════╗
║              sensAI board simulator                       ║
╠════════════════════════════════════════════════════════════╣
║  Virtual port : {slave_name}
║                                                           ║
║  IMPORTANT: macOS hides virtual ports from the dropdown.  ║
║  Pass the port directly to the server — do NOT use the   ║
║  Connect button in the browser UI.                        ║
╠════════════════════════════════════════════════════════════╣
║  Step 1 — open a second terminal and run:                 ║
║    cd webapp                                              ║
║    python server.py --port {slave_name:<33}║
║  Step 2 — open http://127.0.0.1:5000 in Chrome           ║
║  Step 3 — pick mode; STM32 will show as connected        ║
╠════════════════════════════════════════════════════════════╣
║  Controls (type here + Enter):                            ║
║    Enter  random punch    j  JAB    c  CROSS              ║
║    h      HOOK            u  UPPERCUT   q  quit           ║
╠════════════════════════════════════════════════════════════╣
║  Moves found: {moves_found:<46}║
╚════════════════════════════════════════════════════════════╝
""")

    try:
        while True:
            line = input("cmd> ").strip().lower()
            if line == "q":
                break
            move = MOVE_KEYS.get(line)           # None = random
            msg  = streamer.queue_punch(move)
            print(f"  {msg}")
    except (KeyboardInterrupt, EOFError):
        pass

    print("\n[sim] stopped.")
    streamer.stop()


if __name__ == "__main__":
    main()
