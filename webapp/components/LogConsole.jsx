window.LogConsole = function LogConsole({ entries, onClear }) {
  const endRef = React.useRef(null);

  React.useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [entries]);

  return (
    <div className="card log-console">
      <div className="card-header">
        <span className="card-title"><span className="dot" />System Log</span>
        <button className="btn-tiny" onClick={onClear}>Clear</button>
      </div>
      <div className="log-entries">
        {entries.map((e, i) => (
          <div className="log-entry" key={i}>
            <span className="log-ts">{e.time}</span>
            <span className={`log-content ${e.type}`}>{e.msg}</span>
          </div>
        ))}
        <div ref={endRef} />
      </div>
    </div>
  );
};
