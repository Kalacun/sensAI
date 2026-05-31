window.VerdictDisplay = function VerdictDisplay({ result, analyzing }) {

  if (analyzing) {
    return (
      <div className="card verdict-card">
        <div className="card-header">
          <span className="card-title"><span className="dot" />Verdict</span>
        </div>
        <div className="verdict-inner">
          <div className="analyzing-ring" />
          <div style={{
            fontFamily: 'var(--font-mono)',
            fontSize: '0.7rem',
            color: 'var(--cyan)',
            letterSpacing: '0.2em',
          }}>
            ANALYSING…
          </div>
        </div>
      </div>
    );
  }

  if (!result) {
    return (
      <div className="card verdict-card">
        <div className="card-header">
          <span className="card-title"><span className="dot" />Verdict</span>
        </div>
        <div className="verdict-inner">
          <div className="verdict-word idle">Awaiting punch data</div>
        </div>
      </div>
    );
  }

  const isCorrect = result.verdict === 'CORRECT';
  const cls       = isCorrect ? 'correct' : 'wrong';

  return (
    <div className="card verdict-card">
      <div className="card-header">
        <span className="card-title"><span className="dot" />Verdict</span>
        <span style={{
          fontFamily: 'var(--font-mono)',
          fontSize: '0.6rem',
          color: 'var(--text3)',
          letterSpacing: '0.15em',
        }}>
          {result.punch_detected}
        </span>
      </div>
      <div className="verdict-inner">
        <div className={`verdict-glow ${cls}`} />

        <div className="verdict-punch-tag">
          {result.punch_detected} &nbsp;·&nbsp; {result.confidence}% confidence
        </div>

        <div className={`verdict-icon ${cls}`}>
          {isCorrect ? '✓' : '✗'}
        </div>

        <div className={`verdict-word ${cls}`}>
          {result.verdict}
        </div>

        <div className="verdict-confidence">
          <div className="conf-row">
            <span>Confidence</span>
            <span>{result.confidence}%</span>
          </div>
          <div className="conf-track">
            <div
              className={`conf-fill ${cls}`}
              style={{ width: `${result.confidence}%` }}
            />
          </div>
        </div>
      </div>
    </div>
  );
};
