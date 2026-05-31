window.SerialPanel = function SerialPanel({
  connected,
  rxCount,
  onConnect,
  onDisconnect,
}) {
  const [baud, setBaud] = React.useState('115200');

  return (
    <div className="card">
      <div className="card-header">
        <span className="card-title"><span className="dot" />Serial Connection</span>
      </div>
      <div className="card-body">

        {}
        <select
          className="serial-select"
          value={baud}
          onChange={e => setBaud(e.target.value)}
          disabled={connected}
        >
          <option value="9600">9600 baud</option>
          <option value="57600">57600 baud</option>
          <option value="115200">115200 baud</option>
          <option value="230400">230400 baud</option>
        </select>

        {}
        {!connected ? (
          <button className="btn btn-primary" onClick={() => onConnect(baud)}>
            Connect STM32
          </button>
        ) : (
          <button className="btn btn-ghost" onClick={onDisconnect}>
            Disconnect
          </button>
        )}

        {}
        <div className="port-meta">
          <div>STATUS&nbsp;&nbsp;
            <span className={`val ${connected ? 'ok' : ''}`}>
              {connected ? 'CONNECTED' : 'WAITING'}
            </span>
          </div>
          <div>DEVICE&nbsp;&nbsp;
            <span className="val">{connected ? 'STM32 USB' : '—'}</span>
          </div>
          <div>RX FRAMES&nbsp;
            <span className="val">{rxCount}</span>
          </div>
        </div>

        {}
        <div className="serial-hint">
          ⚠ Requires Chrome / Edge 89+<br />
          STM32 format:&nbsp; ax,ay,az,gx,gy,gz\n<br />
          Units:&nbsp; m/s² (accel) &nbsp;·&nbsp; °/s (gyro)
        </div>

      </div>
    </div>
  );
};
