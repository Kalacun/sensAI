const PUNCH_TYPES = [
  { key: 'JAB',      label: 'Jab',      desc: 'Lead hand — quick linear snap' },
  { key: 'CROSS',    label: 'Cross',    desc: 'Rear hand — power with rotation' },
  { key: 'HOOK',     label: 'Hook',     desc: 'Lateral arc — hip-led' },
  { key: 'UPPERCUT', label: 'Uppercut', desc: 'Upward drive — leg power' },
];

window.PunchSelector = function PunchSelector({ selected, onSelect, disabled }) {
  return (
    <div className="card">
      <div className="card-header">
        <span className="card-title"><span className="dot" />Punch Type</span>
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.65rem', color: 'var(--cyan)' }}>
          {selected}
          {disabled && (
            <span style={{ marginLeft: '0.5rem', color: 'var(--amber)', fontSize: '0.58rem' }}>
              AUTO
            </span>
          )}
        </span>
      </div>
      <div className="card-body">
        <PunchAnimation selected={selected} disabled={disabled} />
        <div className="punch-grid" style={{ marginTop: '12px' }}>
          {PUNCH_TYPES.map(p => (
            <button
              key={p.key}
              className={`punch-chip ${selected === p.key ? 'selected' : ''}`}
              onClick={() => !disabled && onSelect(p.key)}
              title={disabled ? 'Auto-advancing in training mode' : p.desc}
              style={{ opacity: disabled ? 0.6 : 1, cursor: disabled ? 'default' : 'pointer' }}
            >
              {p.label}
            </button>
          ))}
        </div>
        {disabled && (
          <div style={{
            marginTop: '0.5rem',
            fontFamily: 'var(--font-mono)',
            fontSize: '0.6rem',
            color: 'var(--amber)',
            textAlign: 'center',
          }}>
            ⚡ Training mode — punch type advances automatically
          </div>
        )}
      </div>
    </div>
  );
};
