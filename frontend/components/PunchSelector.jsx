const PUNCH_TYPES = [
  { key: 'JAB',      label: 'Jab',      desc: 'Lead hand — quick linear snap' },
  { key: 'CROSS',    label: 'Cross',    desc: 'Rear hand — power with rotation' },
  { key: 'HOOK',     label: 'Hook',     desc: 'Lateral arc — hip-led' },
  { key: 'UPPERCUT', label: 'Uppercut', desc: 'Upward drive — leg power' },
];

window.PunchSelector = function PunchSelector({ selected, onSelect }) {
  return (
    <div className="card">
      <div className="card-header">
        <span className="card-title"><span className="dot" />Punch Type</span>
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.65rem', color: 'var(--cyan)' }}>
          {selected}
        </span>
      </div>
      <div className="card-body">
        <div className="punch-grid">
          {PUNCH_TYPES.map(p => (
            <button
              key={p.key}
              className={`punch-chip ${selected === p.key ? 'selected' : ''}`}
              onClick={() => onSelect(p.key)}
              title={p.desc}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
};
