window.StatsBar = function StatsBar({ stats }) {
  const { total, correct, wrong } = stats;
  const accuracy = total > 0 ? Math.round((correct / total) * 100) : null;

  const accColor = accuracy === null ? '' :
    accuracy >= 70 ? 'green' : accuracy >= 40 ? 'amber' : 'red';

  return (
    <div className="stats-strip">
      <div className="stat-block">
        <div className="stat-number cyan">{total}</div>
        <div className="stat-label">Total</div>
      </div>
      <div className="stat-divider" />
      <div className="stat-block">
        <div className="stat-number green">{correct}</div>
        <div className="stat-label">Correct</div>
      </div>
      <div className="stat-divider" />
      <div className="stat-block">
        <div className="stat-number red">{wrong}</div>
        <div className="stat-label">Wrong</div>
      </div>
      <div className="stat-divider" />
      <div className="stat-block">
        <div className={`stat-number ${accColor}`}>
          {accuracy !== null ? `${accuracy}%` : '—'}
        </div>
        <div className="stat-label">Accuracy</div>
      </div>
    </div>
  );
};
