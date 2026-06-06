/**
 * sensAI — client-side AI bridge (Socket.IO edition)
 *
 * Instead of polling a REST endpoint with a single frame, this module opens a
 * persistent Socket.IO connection to the Python backend.  The backend reads
 * the full IMU stream via PySerial, detects punch peaks in a rolling buffer,
 * runs the trained CNN, and emits `punch_result` events in real time.
 *
 * Public API (mirrors the old fetch-based version so app.jsx needs no changes):
 *
 *   window.SenseAI.connect(onResult, onStatus, onSensorData)
 *   window.SenseAI.disconnect()
 *   window.SenseAI.setExpectedPunch(punchType)
 *   window.SenseAI.connectSerial(port, baud)   → Promise
 *   window.SenseAI.disconnectSerial()           → Promise
 *   window.SenseAI.listPorts()                  → Promise<port[]>
 *   window.SenseAI.analyze(sensorData, punchType) → Promise  (REST fallback)
 */
window.SenseAI = (() => {
  const BASE = 'http://127.0.0.1:5000';

  let _socket = null;
  let _onResult     = null;
  let _onStatus     = null;
  let _onSensorData = null;

  /* ── Socket.IO connection ─────────────────────────────────────────────── */

  function connect(onResult, onStatus, onSensorData) {
    _onResult     = onResult;
    _onStatus     = onStatus;
    _onSensorData = onSensorData;

    if (_socket) { _socket.disconnect(); }

    // Requires socket.io client loaded in index.html:
    // <script src="https://cdn.socket.io/4.7.5/socket.io.min.js"></script>
    _socket = io(BASE, { transports: ['websocket', 'polling'] });

    _socket.on('connect', () => {
      console.log('[sensAI] WebSocket connected');
      if (_onStatus) _onStatus('ws_connected');
    });

    _socket.on('disconnect', () => {
      console.log('[sensAI] WebSocket disconnected');
      if (_onStatus) _onStatus('ws_disconnected');
    });

    _socket.on('punch_result', (data) => {
      if (_onResult) _onResult(data);
    });

    _socket.on('sensor_data', (data) => {
      if (_onSensorData) _onSensorData(data);
    });

    _socket.on('serial_status', (data) => {
      if (_onStatus) _onStatus(data.status, data.message || data.port);
    });

    _socket.on('infer_error', (data) => {
      console.error('[sensAI] Inference error:', data.error);
      if (_onStatus) _onStatus('infer_error', data.error);
    });
  }

  function disconnect() {
    if (_socket) { _socket.disconnect(); _socket = null; }
  }

  function setExpectedPunch(punchType) {
    if (_socket && _socket.connected) {
      _socket.emit('set_punch', { punch: punchType });
    }
    // Also hit REST so the backend is in sync even if WS is slow.
    fetch(`${BASE}/set_punch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ punch: punchType }),
    }).catch(() => {});
  }

  /* ── Serial control (REST) ────────────────────────────────────────────── */

  async function listPorts() {
    const res = await fetch(`${BASE}/list_ports`);
    const data = await res.json();
    return data.ports;
  }

  async function connectSerial(port, baud = 115200) {
    const res = await fetch(`${BASE}/connect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ port, baud }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error || `HTTP ${res.status}`);
    }
    return res.json();
  }

  async function disconnectSerial() {
    const res = await fetch(`${BASE}/disconnect`, { method: 'POST' });
    return res.json();
  }

  /* ── REST fallback (single-frame, kept for compatibility) ─────────────── */

  async function analyze(sensorData, punchType) {
    const res = await fetch(`${BASE}/predict`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        expected: punchType,
        ax: sensorData.ax, ay: sensorData.ay, az: sensorData.az,
        gx: sensorData.gx, gy: sensorData.gy, gz: sensorData.gz,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error || `HTTP ${res.status}`);
    }
    return res.json();
  }

  return { connect, disconnect, setExpectedPunch,
           connectSerial, disconnectSerial, listPorts,
           analyze };
})();
