window.FeedbackPanel = function FeedbackPanel({ result, analyzing }) {

  if (analyzing) {
    return (
      <div className="card">
        <div className="card-header">
          <span className="card-title"><span className="dot" />Coach Feedback</span>
        </div>
        <div className="feedback-body">
          <div className="feedback-badge">sensAI Coach</div>
          <div className="feedback-text loading">Processing sensor data…</div>
        </div>
      </div>
    );
  }

  const statusColor  = result
    ? (result.verdict === 'CORRECT' ? 'var(--green)' : 'var(--red)')
    : null;
  const statusLabel  = result
    ? (result.verdict === 'CORRECT' ? '● CLEAN' : '● NEEDS WORK')
    : null;

  return (
    <div className="card">
      <div className="card-header">
        <span className="card-title"><span className="dot" />Coach Feedback</span>
        {result && (
          <span style={{
            fontFamily: 'var(--font-mono)',
            fontSize: '0.58rem',
            color: statusColor,
            letterSpacing: '0.15em',
          }}>
            {statusLabel}
          </span>
        )}
      </div>
      <div className="feedback-body">
        <div className="feedback-badge">sensAI Coach</div>

        {result ? (
          <>
            <div className="feedback-text">{result.feedback}</div>
            {result.issues && result.issues.length > 0 && (
              <div className="issues-list">
                {result.issues.map((issue, i) => (
                  <span className="issue-tag" key={i}>{issue}</span>
                ))}
              </div>
            )}
          </>
        ) : (
          <div className="feedback-text placeholder">
            Connect your STM32 and throw a punch — sensAI will analyse your technique in real time.
          </div>
        )}
      </div>
    </div>
  );
};
