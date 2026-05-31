window.StatsBar = function StatsBar({ stats }) {
  const { total, correct, wrong } = stats;
  const accuracy = total > 0 ? Math.round((correct / total) * 100) : null;

  return (
    <div className="stats-row">
      <div className="stat-cell highlight">
        <div className="stat-number cyan">{total}</div>
        <div className="stat-label">Total</div>
      </div>
      <div className="stat-cell good">
        <div className="stat-number green">{correct}</div>
        <div className="stat-label">Correct</div>
      </div>
      <div className="stat-cell bad">
        <div className="stat-number red">{wrong}</div>
        <div className="stat-label">Wrong</div>
      </div>
      <div className="stat-cell">
        <div className="stat-number amber">
          {accuracy !== null ? `${accuracy}%` : '—'}
        </div>
        <div className="stat-label">Accuracy</div>
      </div>
    </div>
  );
};
