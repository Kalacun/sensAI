window.LogConsole = function LogConsole({ entries, onClear }) {
  const listRef = React.useRef(null);

  React.useEffect(() => {
    listRef.current.scrollTo({ top: listRef.current.scrollHeight, behavior: 'smooth' });
  }, [entries]);

  return (
    <div className="card log-console">
      <div className="card-header">
        <span className="card-title"><span className="dot" />System Log</span>
        <button className="btn-tiny" onClick={onClear}>Clear</button>
      </div>
      <div className="log-entries" ref={listRef}>
        {entries.map((e, i) => (
          <div className="log-entry" key={i}>
            <span className="log-ts">{e.time}</span>
            <span className={`log-content ${e.type}`}>{e.msg}</span>
          </div>
        ))}
      </div>
    </div>
  );
};
