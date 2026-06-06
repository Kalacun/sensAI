window.SerialPanel = function SerialPanel({
  connected,
  serialStatus,
  wsConnected,
  rxCount,
  availablePorts,
  selectedPort,
  baud,
  onSelectPort,
  onSelectBaud,
  onConnect,
  onDisconnect,
  onRefreshPorts,
  selectedPunch,
}) {
  const [tab, setTab]               = React.useState('serial'); // 'serial' | 'file'
  const [binFile, setBinFile]       = React.useState(null);
  const [uploading, setUploading]   = React.useState(false);
  const [fileResults, setFileResults] = React.useState(null);
  const [fileError, setFileError]   = React.useState('');
  const fileInputRef                = React.useRef(null);

  const statusColors = {
    connected:    'var(--green)',
    disconnected: 'var(--text3)',
    connecting:   'var(--amber)',
    error:        'var(--red)',
  };
  const statusColor = statusColors[serialStatus] || 'var(--text3)';

  /* ── file upload ──────────────────────────────────────────────────────── */
  const handleFileChange = (e) => {
    const f = e.target.files[0];
    if (!f) return;
    setBinFile(f);
    setFileResults(null);
    setFileError('');
  };

  const handleUpload = async () => {
    if (!binFile) return;
    setUploading(true);
    setFileResults(null);
    setFileError('');

    const form = new FormData();
    form.append('file', binFile);
    form.append('punch', selectedPunch || 'JAB');

    try {
      const res = await fetch('http://127.0.0.1:5000/upload_bin', {
        method: 'POST',
        body: form,
      });
      const data = await res.json();
      if (!res.ok) {
        setFileError(data.error || `HTTP ${res.status}`);
      } else {
        setFileResults(data);
      }
    } catch (e) {
      setFileError('Upload failed — is server.py running? ' + e.message);
    }
    setUploading(false);
  };

  const verdictColor = (v) =>
    v === 'CORRECT' ? 'var(--green)' : 'var(--red)';

  /* ── render ───────────────────────────────────────────────────────────── */
  return (
    <div className="card">
      <div className="card-header">
        <span className="card-title"><span className="dot" />Input Source</span>
        <span style={{
          fontFamily: 'var(--font-mono)',
          fontSize: '0.58rem',
          color: wsConnected ? 'var(--green)' : 'var(--red)',
          letterSpacing: '0.1em',
        }}>
          {wsConnected ? '● SERVER OK' : '○ NO SERVER'}
        </span>
      </div>

      {/* Tab switcher */}
      <div style={{ display: 'flex', borderBottom: '1px solid var(--border)', marginBottom: '0.75rem' }}>
        {['serial', 'file'].map(t => (
          <button
            key={t}
            onClick={() => setTab(t)}
            style={{
              flex: 1,
              background: 'none',
              border: 'none',
              borderBottom: tab === t ? '2px solid var(--cyan)' : '2px solid transparent',
              color: tab === t ? 'var(--cyan)' : 'var(--text3)',
              fontFamily: 'var(--font-mono)',
              fontSize: '0.65rem',
              letterSpacing: '0.12em',
              padding: '0.4rem 0',
              cursor: 'pointer',
              textTransform: 'uppercase',
            }}
          >
            {t === 'serial' ? '⚡ Live Serial' : '📂 Upload .bin'}
          </button>
        ))}
      </div>

      <div className="card-body" style={{ paddingTop: 0 }}>

        {/* ── SERIAL TAB ── */}
        {tab === 'serial' && (<>
          <div style={{ display: 'flex', gap: '0.4rem', marginBottom: '0.5rem' }}>
            <select
              className="serial-select"
              style={{ flex: 1 }}
              value={selectedPort}
              onChange={e => onSelectPort(e.target.value)}
              disabled={connected}
            >
              {availablePorts.length === 0
                ? <option value="">— refresh to list ports —</option>
                : availablePorts.map(p => (
                    <option key={p.device} value={p.device}>
                      {p.device}{p.description && p.description !== p.device
                        ? `  · ${p.description.slice(0, 26)}`
                        : ''}
                    </option>
                  ))
              }
            </select>
            <button
              className="btn btn-ghost"
              style={{ whiteSpace: 'nowrap', padding: '0 0.7rem', fontSize: '0.7rem' }}
              onClick={onRefreshPorts}
              disabled={connected}
              title="Refresh port list"
            >↺ Scan</button>
          </div>

          <select
            className="serial-select"
            value={baud}
            onChange={e => onSelectBaud(e.target.value)}
            disabled={connected}
          >
            <option value="9600">9600 baud</option>
            <option value="57600">57600 baud</option>
            <option value="115200">115200 baud</option>
            <option value="230400">230400 baud</option>
          </select>

          {!connected ? (
            <button
              className="btn btn-primary"
              onClick={onConnect}
              disabled={!wsConnected || !selectedPort || serialStatus === 'connecting'}
            >
              {serialStatus === 'connecting' ? 'Connecting…' : 'Connect STM32'}
            </button>
          ) : (
            <button className="btn btn-ghost" onClick={onDisconnect}>Disconnect</button>
          )}

          <div className="port-meta">
            <div>STATUS&nbsp;&nbsp;
              <span className="val" style={{ color: statusColor }}>
                {serialStatus.toUpperCase()}
              </span>
            </div>
            <div>DEVICE&nbsp;&nbsp;
              <span className="val">{connected ? (selectedPort || 'STM32') : '—'}</span>
            </div>
            <div>RX FRAMES&nbsp;
              <span className="val">{rxCount}</span>
            </div>
          </div>

          <div className="serial-hint">
            ⚠ Requires <strong>server.py</strong> running locally<br />
            STM32 format:&nbsp; ax,ay,az,gx,gy,gz\n<br />
            Units:&nbsp; m/s² (accel) &nbsp;·&nbsp; °/s (gyro)
          </div>
        </>)}

        {/* ── FILE TAB ── */}
        {tab === 'file' && (<>
          {/* Drop zone */}
          <div
            onClick={() => fileInputRef.current?.click()}
            onDragOver={e => e.preventDefault()}
            onDrop={e => {
              e.preventDefault();
              const f = e.dataTransfer.files[0];
              if (f) { setBinFile(f); setFileResults(null); setFileError(''); }
            }}
            style={{
              border: `2px dashed ${binFile ? 'var(--cyan)' : 'var(--border)'}`,
              borderRadius: '6px',
              padding: '1.1rem 0.75rem',
              textAlign: 'center',
              cursor: 'pointer',
              color: binFile ? 'var(--cyan)' : 'var(--text3)',
              fontFamily: 'var(--font-mono)',
              fontSize: '0.68rem',
              marginBottom: '0.6rem',
              transition: 'border-color 0.15s',
            }}
          >
            {binFile
              ? `📄 ${binFile.name}  (${(binFile.size / 1024).toFixed(1)} KB)`
              : 'Click or drag a .bin file here'}
          </div>
          <input
            ref={fileInputRef}
            type="file"
            accept=".bin"
            style={{ display: 'none' }}
            onChange={handleFileChange}
          />

          <button
            className="btn btn-primary"
            onClick={handleUpload}
            disabled={!binFile || uploading || !wsConnected}
            style={{ marginBottom: '0.5rem' }}
          >
            {uploading ? 'Decoding & analysing…' : 'Decode + Analyse'}
          </button>

          {fileError && (
            <div style={{
              color: 'var(--red)',
              fontFamily: 'var(--font-mono)',
              fontSize: '0.65rem',
              background: 'rgba(255,80,80,0.07)',
              borderRadius: '4px',
              padding: '0.5rem 0.6rem',
              marginBottom: '0.5rem',
            }}>
              ✗ {fileError}
            </div>
          )}

          {fileResults && (<>
            {/* Summary */}
            <div style={{
              fontFamily: 'var(--font-mono)',
              fontSize: '0.63rem',
              color: 'var(--text2)',
              lineHeight: 1.7,
              background: 'var(--surface2)',
              borderRadius: '5px',
              padding: '0.55rem 0.7rem',
              marginBottom: '0.5rem',
            }}>
              <div>File &nbsp;&nbsp;&nbsp; <span style={{color:'var(--cyan)'}}>{fileResults.filename}</span></div>
              <div>Duration &nbsp;<span style={{color:'var(--cyan)'}}>{fileResults.duration_s} s</span></div>
              <div>Samples &nbsp;&nbsp;<span style={{color:'var(--cyan)'}}>{fileResults.total_gyro_samples} gyro</span></div>
              <div>Punches &nbsp;&nbsp;<span style={{color:'var(--cyan)'}}>{fileResults.peaks_found} detected</span></div>
              <div>Packets &nbsp;&nbsp;
                <span style={{color:'var(--cyan)'}}>
                  {fileResults.decode_meta.decoded_packets}/{fileResults.decode_meta.total_packets}
                  {fileResults.decode_meta.skipped_packets > 0
                    ? ` (${fileResults.decode_meta.skipped_packets} skipped)`
                    : ''}
                </span>
              </div>
            </div>

            {/* Per-punch results */}
            {fileResults.results.map((r, i) => (
              <div key={i} style={{
                border: `1px solid ${r.error ? 'var(--border)' : verdictColor(r.verdict)}`,
                borderRadius: '5px',
                padding: '0.5rem 0.65rem',
                marginBottom: '0.4rem',
                fontFamily: 'var(--font-mono)',
                fontSize: '0.62rem',
              }}>
                {r.error ? (
                  <span style={{color:'var(--red)'}}>Punch {i+1}: {r.error}</span>
                ) : (<>
                  <div style={{ display:'flex', justifyContent:'space-between', marginBottom:'0.25rem' }}>
                    <span style={{color:'var(--text2)'}}>
                      Punch {i+1}
                      {r.peak_time_s != null ? ` · t=${r.peak_time_s}s` : ''}
                    </span>
                    <span style={{color: verdictColor(r.verdict), letterSpacing:'0.1em'}}>
                      {r.verdict}
                    </span>
                  </div>
                  <div style={{ display:'flex', gap:'0.8rem', color:'var(--text3)' }}>
                    <span>Detected: <span style={{color:'var(--cyan)'}}>{r.punch_detected}</span></span>
                    <span>Conf: <span style={{color:'var(--cyan)'}}>{r.confidence}%</span></span>
                  </div>
                  {r.issues && r.issues.length > 0 && (
                    <div style={{marginTop:'0.25rem', color:'var(--amber)'}}>
                      ⚠ {r.issues.join(' · ')}
                    </div>
                  )}
                </>)}
              </div>
            ))}
          </>)}

          <div className="serial-hint" style={{marginTop:'0.5rem'}}>
            Decodes STM32 logger .bin files using the<br />
            same pipeline as <strong>decode_logger_data.py</strong><br />
            Expected punch type is taken from the selector above.
          </div>
        </>)}

      </div>
    </div>
  );
};
