window.SensorDisplay = function SensorDisplay({ data }) {
  const fmt      = v => (v === null || v === undefined) ? '—' : v.toFixed(3);
  const isActive = !!data;

  const accelAxes = ['ax', 'ay', 'az'];
  const gyroAxes  = ['gx', 'gy', 'gz'];
  const labels    = { ax: 'AX', ay: 'AY', az: 'AZ', gx: 'GX', gy: 'GY', gz: 'GZ' };

  return (
    <div className="card">
      <div className="card-header">
        <span className="card-title"><span className="dot" />Sensor Feed</span>
        {isActive && (
          <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.6rem', color: 'var(--green)' }}>
            ● LIVE
          </span>
        )}
      </div>
      <div className="card-body">

        <div className="sensor-section-label">Accelerometer (m/s²)</div>
        <div className="sensor-grid">
          {accelAxes.map(axis => (
            <div className="sensor-cell" key={axis}>
              <div className="sensor-axis">{labels[axis]}</div>
              <div className={`sensor-value ${isActive ? 'active' : ''}`}>
                {fmt(data?.[axis])}
              </div>
            </div>
          ))}
        </div>

        <div className="sensor-section-label">Gyroscope (°/s)</div>
        <div className="sensor-grid">
          {gyroAxes.map(axis => (
            <div className="sensor-cell" key={axis}>
              <div className="sensor-axis">{labels[axis]}</div>
              <div className={`sensor-value ${isActive ? 'active' : ''}`}>
                {fmt(data?.[axis])}
              </div>
            </div>
          ))}
        </div>

      </div>
    </div>
  );
};
