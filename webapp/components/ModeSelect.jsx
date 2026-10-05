window.ModeSelect = function ModeSelect({ onSelect }) {
  const modes = [
    {
      id: 'training', cls: 'cyan-card', icon: '🥊', badge: 'Guided',
      title: 'Training Mode',
      desc: 'Structured session with a fixed punch sequence. sensAI compares each detected punch with the requested type.',
      features: ['Preset sequences (Jab → Cross → Hook)', 'Rep counter & session accuracy', 'Punch type confidence', 'Auto-advances punch type'],
      btnLabel: 'Start Training',
    },
    {
      id: 'custom', cls: 'green-card', icon: '⚙️', badge: 'Freestyle',
      title: 'Custom Mode',
      desc: 'Full manual control. Select any punch type, connect your STM32, and analyse individual movements as you throw them.',
      features: ['Free punch type selection', 'File upload or live serial input', 'Detailed per-punch breakdown', 'Configurable baud rate'],
      btnLabel: 'Open Custom',
    },
  ];

  return (
    <div className="mode-screen">
      <div className="mode-logo-block">
        <div className="mode-logo-wordmark">sens<span className="accent">AI</span></div>
        <div className="mode-logo-sub">Boxing coach · STM32 · Real-time</div>
      </div>

      <div className="mode-prompt">Choose a mode to get started</div>

      <div className="mode-cards">
        {modes.map(m => (
          <div key={m.id} className={`mode-card ${m.cls}`} onClick={() => onSelect(m.id)}>
            <div className="mode-card-top">
              <div className="mode-card-icon">{m.icon}</div>
              <div className="mode-card-badge">{m.badge}</div>
            </div>
            <div className="mode-card-title">{m.title}</div>
            <div className="mode-card-desc">{m.desc}</div>
            <div className="mode-card-features">
              {m.features.map((f, i) => (
                <div className="mode-feature" key={i}>
                  <div className="mode-feature-dot" />{f}
                </div>
              ))}
            </div>
            <button className="mode-card-btn">{m.btnLabel} →</button>
          </div>
        ))}
      </div>

      <div className="mode-footer">v2.0 · sensAI Boxing Intelligence</div>
    </div>
  );
};
