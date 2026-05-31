window.SerialManager = (() => {
  let port     = null;
  let reader   = null;
  let active   = false;
  let buffer   = '';
  let onData   = null;
  let onStatus = null;

  
  async function connect(baudRate, dataCb, statusCb) {
    if (!('serial' in navigator)) {
      throw new Error('Web Serial API not supported. Use Chrome or Edge 89+.');
    }
    onData   = dataCb;
    onStatus = statusCb;

    port = await navigator.serial.requestPort();
    await port.open({ baudRate: parseInt(baudRate, 10) });
    active = true;
    statusCb('connected');
    _readLoop();
  }

  
  async function disconnect() {
    active = false;
    try { if (reader) { await reader.cancel(); reader = null; } } catch (_) {}
    try { if (port)   { await port.close();    port   = null; } } catch (_) {}
    if (onStatus) onStatus('disconnected');
  }

  
  async function _readLoop() {
    const decoder = new TextDecoderStream();
    port.readable.pipeTo(decoder.writable);
    reader = decoder.readable.getReader();

    while (active) {
      try {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += value;
        const lines = buffer.split('\n');
        buffer = lines.pop();
        for (const line of lines) {
          const trimmed = line.trim();
          if (trimmed && onData) onData(trimmed);
        }
      } catch (e) {
        if (active && onStatus) onStatus('error', e.message);
        break;
      }
    }
  }

  
  function parseFrame(line) {
    const parts = line.split(',').map(s => parseFloat(s.trim()));
    if (parts.length >= 6 && parts.every(n => !isNaN(n))) {
      const [ax, ay, az, gx, gy, gz] = parts;
      return { ax, ay, az, gx, gy, gz };
    }
    return null;
  }

  return { connect, disconnect, parseFrame };
})();
