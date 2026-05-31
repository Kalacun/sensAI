const { useState, useRef, useCallback, useEffect } = React;

function App() {
  const [mode, setMode] = useState(null);

  const [connected,     setConnected]     = useState(false);
  const [rxCount,       setRxCount]       = useState(0);
  const [sensorData,    setSensorData]    = useState(null);
  const [selectedPunch, setSelectedPunch] = useState('JAB');
  const [result,        setResult]        = useState(null);
  const [analyzing,     setAnalyzing]     = useState(false);
  const [stats,         setStats]         = useState({ total: 0, correct: 0, wrong: 0 });
  const [logEntries,    setLogEntries]    = useState([]);
  const [flashClass,    setFlashClass]    = useState('');

  const debounceRef      = useRef(null);
  const selectedPunchRef = useRef(selectedPunch);

  useEffect(() => { selectedPunchRef.current = selectedPunch; }, [selectedPunch]);

  const log = useCallback((msg, type = 'sys') => {
    const time = new Date().toTimeString().slice(0, 8);
    setLogEntries(prev => [...prev.slice(-150), { time, msg, type }]);
  }, []);

  const triggerFlash = (color) => {
    setFlashClass(`go-${color}`);
    setTimeout(() => setFlashClass(''), 800);
  };

  const handleConnect = async (baud) => {
    try {
      await window.SerialManager.connect(
        baud,

        (line) => {
          const frame = window.SerialManager.parseFrame(line);
          if (!frame) return;
          setSensorData(frame);
          setRxCount(n => n + 1);

          clearTimeout(debounceRef.current);
          debounceRef.current = setTimeout(() => {
            runAnalysis(frame, selectedPunchRef.current);
          }, 150);
        },

        (status, errMsg) => {
          if (status === 'connected') {
            setConnected(true);
            log('STM32 connected', 'ok');
          } else if (status === 'disconnected') {
            setConnected(false);
            log('Device disconnected', 'sys');
          } else if (status === 'error') {
            log('Serial error: ' + errMsg, 'fail');
          }
        }
      );
    } catch (e) {
      log(e.message, 'fail');
    }
  };

  const handleDisconnect = async () => {
    await window.SerialManager.disconnect();
    setConnected(false);
    setRxCount(0);
  };

  const runAnalysis = async (frame, punchType) => {
    if (analyzing) return;
    setAnalyzing(true);
    log(`Analysing ${punchType}…`, 'info');
    try {
      const res   = await window.SenseAI.analyze(frame, punchType);
      const isOk  = res.verdict === 'CORRECT';
      setResult(res);
      triggerFlash(isOk ? 'green' : 'red');
      setStats(prev => ({
        total:   prev.total + 1,
        correct: prev.correct + (isOk ? 1 : 0),
        wrong:   prev.wrong   + (isOk ? 0 : 1),
      }));
      log(`${res.punch_detected} → ${res.verdict} (${res.confidence}%)`, isOk ? 'ok' : 'fail');
    } catch (e) {
      log('AI error: ' + e.message, 'fail');
    }
    setAnalyzing(false);
  };

  useEffect(() => {
    log('sensAI ready', 'info');
    const serialOk = 'serial' in navigator;
    log(
      'Web Serial API: ' + (serialOk ? 'available ✓' : 'NOT available — use Chrome / Edge 89+'),
      serialOk ? 'sys' : 'warn'
    );
  }, []);

  return (
    <>
      {}
      {!mode && <ModeSelect onSelect={setMode} />}

      {}
      {mode && (
        <>
          <div className={`flash ${flashClass}`} />

          <div className="app">
            <Header
              connected={connected}
              mode={mode}
              onBack={() => setMode(null)}
            />

            <div className="main-grid">
              {}
              <div className="left-col">
                <SerialPanel
                  connected={connected}
                  rxCount={rxCount}
                  onConnect={handleConnect}
                  onDisconnect={handleDisconnect}
                />
                <PunchSelector
                  selected={selectedPunch}
                  onSelect={setSelectedPunch}
                />
                <SensorDisplay data={sensorData} />
              </div>

              {}
              <div className="right-col">
                <VerdictDisplay result={result} analyzing={analyzing} />
                <FeedbackPanel  result={result} analyzing={analyzing} />
                <StatsBar       stats={stats} />
                <LogConsole
                  entries={logEntries}
                  onClear={() => setLogEntries([])}
                />
              </div>
            </div>
          </div>
        </>
      )}
    </>
  );
}

ReactDOM.createRoot(document.getElementById('root')).render(<App />);
