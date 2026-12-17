"""Regression tests for the live serial path. No hardware needed."""
from collections import deque

import pytest

# The lightweight CI jobs only install NumPy and pytest.
for module in ("serial", "flask_socketio", "torch", "scipy", "flask_cors", "pty"):
    pytest.importorskip(module)

from webapp import server
from simulate_board import build_packet


def test_split_packets_crc_and_latest_acceleration(monkeypatch):
    samples = deque()
    monkeypatch.setattr(server, "_buffer", samples)
    monkeypatch.setattr(server, "_stream_buf", bytearray())
    monkeypatch.setattr(server, "_last_accel", [0.0] * 3)
    monkeypatch.setattr(server, "_samples_ok", 0)
    monkeypatch.setattr(server, "_last_sensor_emit_t", 0)
    monkeypatch.setattr(server, "model", None)
    monkeypatch.setattr(server.socketio, "emit", lambda *_: None)
    good = build_packet(100, [(255, -2, 1)], [(0, 0, 16384)])
    bad = bytearray(good)
    bad[4] ^= 1
    second = build_packet(110, [(4, 5, 6)], [])
    for byte in b"noise" + bad + good + second + good[:3]:
        server._handle_stream_bytes(bytes([byte]))
    assert len(samples) == 2
    assert samples[1][:3] == samples[0][:3]
    assert samples[1][2] > 0
    assert samples[0][3] != samples[1][3]


def test_wait_for_full_window_before_consuming_cooldown(monkeypatch):
    idle = (0, 0, 10, 0, 0, 0)
    peak = (0, 0, 26, 160, 0, 0)
    samples = deque([idle] * 80 + [peak] + [idle] * 30)
    calls = []
    monkeypatch.setattr(server, "_buffer", samples)
    monkeypatch.setattr(server, "_last_peak_sample", -server.PEAK_MIN_DIST)
    monkeypatch.setattr(server, "_samples_ok", len(samples))
    monkeypatch.setattr(server, "_run_inference", lambda window: {
        "punch_detected": "JAB", "confidence": 80, "verdict": "CORRECT"
    })
    monkeypatch.setattr(server.socketio, "emit", lambda name, data: calls.append(name))
    server._maybe_detect_and_infer()
    assert server._last_peak_sample == -server.PEAK_MIN_DIST
    samples.extend([idle] * 20)
    server._samples_ok = len(samples)
    server._maybe_detect_and_infer()
    server._maybe_detect_and_infer()
    assert calls == ["punch_result"]

    # A retraction 37 samples later must not count as a second punch.
    samples[117] = peak
    samples.extend([idle] * 37)
    server._samples_ok = len(samples)
    server._maybe_detect_and_infer()
    assert calls == ["punch_result"]
    samples.extend([peak] + [idle] * 50)
    server._samples_ok = len(samples)
    server._maybe_detect_and_infer()
    assert calls == ["punch_result", "punch_result"]
