window.Header = function Header({ connected, mode, onBack, soundEnabled, onToggleSound }) {
  const modeLabel = mode === 'training' ? 'Training' : 'Custom';
  return (
    <header className="header">
      <div className="header-logo">
        <div className="logo-wordmark">sens<span className="accent">AI</span></div>
        <div className="logo-tag">{modeLabel} Mode</div>
        <button className="btn-back" onClick={onBack}>← Modes</button>
      </div>
      <div className="header-right">
        <button
          className={`btn-sound ${soundEnabled ? 'sound-on' : 'sound-off'}`}
          onClick={onToggleSound}
          title={soundEnabled ? 'Mute sound feedback' : 'Unmute sound feedback'}
        >
          {soundEnabled ? '🔔' : '🔕'}
        </button>
        <div className="header-status">
          <div className={`status-indicator ${connected ? 'live' : ''}`} />
          <span>{connected ? 'STM32 connected' : 'No device'}</span>
        </div>
      </div>
    </header>
  );
};
