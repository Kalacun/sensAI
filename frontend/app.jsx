const { useState, useRef, useCallback, useEffect } = React;

function App() {
  const [mode, setMode] = useState(null);

  const [wsConnected,    setWsConnected]    = useState(false);
  const [serialStatus,   setSerialStatus]   = useState('disconnected');
  const [availablePorts, setAvailablePorts] = useState([]);
  const [selectedPort,   setSelectedPort]   = useState('');
  const [baud,           setBaud]           = useState('115200');
  const [rxCount,        setRxCount]        = useState(0);
  const [sensorData,     setSensorData]     = useState(null);
  const [selectedPunch,  setSelectedPunch]  = useState('JAB');
  const [result,         setResult]         = useState(null);
  const [windowData,     setWindowData]     = useState(null);   // FIX 1: store raw window
  const [analyzing,      setAnalyzing]      = useState(false);
  const [stats,          setStats]          = useState({ total: 0, correct: 0, wrong: 0 });
  const [logEntries,     setLogEntries]     = useState([]);
  const [flashClass,     setFlashClass]     = useState('');

  // FIX 2: debounce timer ref so the analyzing spinner auto-clears on silence
  const analyzingTimer = useRef(null);

  const selectedPunchRef = useRef(selectedPunch);
  useEffect(() => {
    selectedPunchRef.current = selectedPunch;
    window.SenseAI.setExpectedPunch(selectedPunch);
  }, [selectedPunch]);

  const log = useCallback((msg, type = 'sys') => {
    const time = new Date().toTimeString().slice(0, 8);
    setLogEntries(prev => [...prev.slice(-150), { time, msg, type }]);
  }, []);

  const triggerFlash = (color) => {
    setFlashClass(`go-${color}`);
    setTimeout(() => setFlashClass(''), 800);
  };

  // FIX 5: reset session state when returning to mode screen
  const handleBack = () => {
    setMode(null);
    setResult(null);
    setWindowData(null);
    setStats({ total: 0, correct: 0, wrong: 0 });
    setAnalyzing(false);
    setRxCount(0);
    setSensorData(null);
  };

  /* ── Socket.IO bootstrap ──────────────────────────────────────────────── */
  useEffect(() => {
    window.SenseAI.connect(

      // onResult — the backend detected a punch and ran inference
      (res) => {
        clearTimeout(analyzingTimer.current);  // FIX 2: cancel the silence timeout
        setAnalyzing(false);
        const isOk = res.verdict === 'CORRECT';
        setResult(res);
        setWindowData(res.window_data ?? null);  // FIX 1: unpack window from result
        triggerFlash(isOk ? 'green' : 'red');
        setStats(prev => ({
          total:   prev.total + 1,
          correct: prev.correct + (isOk ? 1 : 0),
          wrong:   prev.wrong   + (isOk ? 0 : 1),
        }));
        log(`${res.punch_detected} → ${res.verdict} (${res.confidence}%)`,
            isOk ? 'ok' : 'fail');
      },

      // onStatus — WebSocket or serial status changes
      (status, detail) => {
        if (status === 'ws_connected') {
          setWsConnected(true);
          log('WebSocket connected to sensAI server', 'ok');
        } else if (status === 'ws_disconnected') {
          setWsConnected(false);
          log('WebSocket disconnected', 'sys');
        } else if (status === 'connected') {
          setSerialStatus('connected');
          log(`STM32 connected${detail ? ` (${detail})` : ''}`, 'ok');
        } else if (status === 'disconnected') {
          setSerialStatus('disconnected');
          log('Serial port closed', 'sys');
        } else if (status === 'error') {
          setSerialStatus('error');
          log('Serial error: ' + detail, 'fail');
        } else if (status === 'infer_error') {
          log('AI error: ' + detail, 'fail');
        }
      },

      // onSensorData — live stream of individual IMU samples
      (frame) => {
        setSensorData(frame);
        setRxCount(n => n + 1);
        setAnalyzing(true);
        // FIX 2: auto-clear the spinner 1.5 s after the last sensor frame
        clearTimeout(analyzingTimer.current);
        analyzingTimer.current = setTimeout(() => setAnalyzing(false), 1500);
      },
    );

    log('sensAI ready — connecting to local inference server…', 'info');
    return () => {
      clearTimeout(analyzingTimer.current);
      window.SenseAI.disconnect();
    };
  }, []);

  /* ── Port discovery ───────────────────────────────────────────────────── */
  const refreshPorts = async () => {
    try {
      const ports = await window.SenseAI.listPorts();
      setAvailablePorts(ports);
      if (ports.length > 0 && !selectedPort) {
        setSelectedPort(ports[0].device);
      }
      log(`Found ${ports.length} serial port(s)`, 'sys');
    } catch (e) {
      log('Could not list ports — is the server running? ' + e.message, 'fail');
    }
  };

  /* ── Serial connect / disconnect ──────────────────────────────────────── */
  const handleConnect = async () => {
    if (!selectedPort) {
      log('Select a serial port first', 'warn');
      return;
    }
    setSerialStatus('connecting');
    log(`Connecting to ${selectedPort} @ ${baud} baud…`, 'info');
    try {
      await window.SenseAI.connectSerial(selectedPort, parseInt(baud));
    } catch (e) {
      setSerialStatus('error');
      log(e.message, 'fail');
    }
  };

  const handleDisconnect = async () => {
    await window.SenseAI.disconnectSerial();
    setSerialStatus('disconnected');
    setRxCount(0);
  };

  const serialConnected = serialStatus === 'connected';

  /* ── Training mode: fixed punch sequence ─────────────────────────────── */
  // FIX 4: training mode auto-advances through the standard combo
  const TRAINING_SEQUENCE = ['JAB', 'JAB', 'CROSS', 'JAB', 'CROSS', 'HOOK', 'UPPERCUT'];
  const trainingIdxRef = useRef(0);

  useEffect(() => {
    if (mode !== 'training') return;
    // Whenever a result arrives in training mode, advance to the next punch
    if (result) {
      const nextIdx = (trainingIdxRef.current + 1) % TRAINING_SEQUENCE.length;
      trainingIdxRef.current = nextIdx;
      setSelectedPunch(TRAINING_SEQUENCE[nextIdx]);
    }
  }, [result, mode]);

  // Set first punch when entering training mode
  useEffect(() => {
    if (mode === 'training') {
      trainingIdxRef.current = 0;
      setSelectedPunch(TRAINING_SEQUENCE[0]);
    }
  }, [mode]);

  return (
    <>
      {!mode && <ModeSelect onSelect={setMode} />}

      {mode && (
        <>
          <div className={`flash ${flashClass}`} />

          <div className="app">
            <Header
              connected={serialConnected}
              mode={mode}
              onBack={handleBack}  // FIX 5: use reset handler
            />

            <div className="main-grid">
              {/* ── left column ── */}
              <div className="left-col">
                <SerialPanel
                  connected={serialConnected}
                  serialStatus={serialStatus}
                  wsConnected={wsConnected}
                  rxCount={rxCount}
                  availablePorts={availablePorts}
                  selectedPort={selectedPort}
                  baud={baud}
                  onSelectPort={setSelectedPort}
                  onSelectBaud={setBaud}
                  onConnect={handleConnect}
                  onDisconnect={handleDisconnect}
                  onRefreshPorts={refreshPorts}
                  selectedPunch={selectedPunch}
                />
                <PunchSelector
                  selected={selectedPunch}
                  onSelect={setSelectedPunch}
                  // FIX 4: lock selector in training mode so auto-advance drives it
                  disabled={mode === 'training'}
                />
                <SensorDisplay data={sensorData} />
              </div>

              {/* ── right column ── */}
              <div className="right-col">
                {/* FIX 1: pass real windowData instead of null */}
                <SpectrogramDisplay result={result} analyzing={analyzing} windowData={windowData} />
                <StatsBar stats={stats} />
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
