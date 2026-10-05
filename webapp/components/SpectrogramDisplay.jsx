/* SpectrogramDisplay.jsx
   Drop into components/SpectrogramDisplay.jsx
*/

(function () {
  // STFT display of raw samples; model training uses preprocessed windows.
  const FS      = 100;
  const NPERSEG = 32;
  const NOVERLAP= 28;   // hop = 4
  const NFFT    = 64;   // 33 usable bins
  const HOP     = NPERSEG - NOVERLAP;

  function hann(n) {
    const w = new Float32Array(n);
    for (let i = 0; i < n; i++)
      w[i] = 0.5 * (1 - Math.cos((2 * Math.PI * i) / (n - 1)));
    return w;
  }
  const HANN_WIN = hann(NPERSEG);

  /** Magnitude spectrogram for one channel signal (Float32Array length T) */
  function stftMag(signal) {
    const nFrames = Math.floor((signal.length - NPERSEG) / HOP) + 1;
    const nFreq   = Math.floor(NFFT / 2) + 1;
    const out     = new Float32Array(nFreq * nFrames);
    for (let f = 0; f < nFrames; f++) {
      const start = f * HOP;
      const frame = new Float32Array(NFFT);
      for (let i = 0; i < NPERSEG; i++)
        frame[i] = signal[start + i] * HANN_WIN[i];
      for (let k = 0; k < nFreq; k++) {
        let re = 0, im = 0;
        for (let n = 0; n < NFFT; n++) {
          const angle = (2 * Math.PI * k * n) / NFFT;
          re += frame[n] * Math.cos(angle);
          im -= frame[n] * Math.sin(angle);
        }
        out[k * nFrames + f] = Math.sqrt(re * re + im * im);
      }
    }
    return { data: out, nFreq, nFrames };
  }

  function logNorm(mag, vmin = -40, vmax = 20) {
    const out = new Uint8Array(mag.length);
    for (let i = 0; i < mag.length; i++) {
      const db = 20 * Math.log10(mag[i] + 1e-8);
      out[i] = Math.max(0, Math.min(255,
        Math.round(((db - vmin) / (vmax - vmin)) * 255)));
    }
    return out;
  }

  /** Paint an RGB spectrogram onto a canvas.*/
  function renderSpec(canvas, windowData, channelIndices) {
    if (!canvas || !windowData || windowData.length !== 100
        || !windowData.every(row => Array.isArray(row) && row.length === 6
          && row.every(Number.isFinite))) return false;
    const signals = channelIndices.map(c => {
      const s = new Float32Array(100);
      for (let t = 0; t < 100; t++) s[t] = windowData[t][c];
      return s;
    });
    const specs  = signals.map(stftMag);
    const { nFreq, nFrames } = specs[0];
    const norms  = specs.map(s => logNorm(s.data));
    canvas.width  = nFrames;
    canvas.height = nFreq;
    const ctx = canvas.getContext('2d');
    const img = ctx.createImageData(nFrames, nFreq);
    for (let row = 0; row < nFreq; row++) {
      const dstRow = nFreq - 1 - row; // flip: low freq at bottom
      for (let col = 0; col < nFrames; col++) {
        const src = row * nFrames + col;
        const dst = (dstRow * nFrames + col) * 4;
        img.data[dst]     = norms[0][src];
        img.data[dst + 1] = norms[1][src];
        img.data[dst + 2] = norms[2][src];
        img.data[dst + 3] = 255;
      }
    }
    ctx.putImageData(img, 0, 0);
    return true;
  }

  // Component 
  const { useRef, useEffect, useState } = React;

  window.SpectrogramDisplay = function SpectrogramDisplay({ result, analyzing, windowData }) {
    const gyroRef  = useRef(null);
    const accelRef = useRef(null);
    const [hasSpec,    setHasSpec]    = useState(false);
    const [animClass,  setAnimClass]  = useState('');

    useEffect(() => {
      if (!result || !windowData) { setHasSpec(false); return; }
      const isOk = result.verdict === 'CORRECT';
      const gyroDrawn = renderSpec(gyroRef.current, windowData, [3, 4, 5]);
      const accDrawn = renderSpec(accelRef.current, windowData, [0, 1, 2]);
      setHasSpec(gyroDrawn && accDrawn);
      setAnimClass(isOk ? 'spec-anim-correct' : 'spec-anim-wrong');
      const timer = setTimeout(() => setAnimClass(''), 900);
      return () => clearTimeout(timer);
    }, [result, windowData]);

    const MOVES = ['JAB', 'CROSS', 'HOOK', 'UPPERCUT'];
    const probs  = result?.all_probs ?? {};
    const isOk   = result?.verdict === 'CORRECT';

    return (
      <div className={`card spec-card ${animClass}`}>
        <div className="card-header">
          <span className="card-title">
            <span className="dot" />
            Spectrogram
          </span>
          {result ? (
            <span className={`verdict-pill ${isOk ? 'verdict-correct' : 'verdict-wrong'}`}>
              {isOk ? '✓ CORRECT' : '✗ WRONG'}
            </span>
          ) : analyzing ? (
            <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.6rem', color: 'var(--cyan)', letterSpacing: '0.15em' }}>
              ANALYSING…
            </span>
          ) : null}
        </div>

        <div className="spec-body">
          {/* Canvas pair */}
          <div className="spec-canvases">
            {[
              { ref: gyroRef,  label: 'Gyroscope',     rgb: 'R=ωx  G=ωy  B=ωz' },
              { ref: accelRef, label: 'Accelerometer', rgb: 'R=ax  G=ay  B=az' },
            ].map(({ ref, label, rgb }) => (
              <div className="spec-canvas-wrap" key={label}>
                <div className="spec-canvas-label">
                  {label}&ensp;<span className="spec-rgb">{rgb}</span>
                </div>
                <div className="spec-canvas-container">
                  <canvas
                    ref={ref}
                    className={`spec-canvas ${hasSpec ? 'visible' : ''}`}
                    style={{ imageRendering: 'pixelated' }}
                  />
                  {!hasSpec && (
                    <div className="spec-placeholder">
                      {analyzing
                        ? label === 'Gyroscope'
                          ? <><div className="analyzing-ring" /><span>Detecting punch…</span></>
                          : null
                        : <span>Waiting for punch</span>
                      }
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>

          {/* Punch detected info + probability bars */}
          {result && (
            <div className="spec-punch-info">
              <span className="spec-detected-label">
                Detected: <strong>{result.punch_detected}</strong>
              </span>
              <span className="spec-conf-label">{result.confidence}% confidence</span>
            </div>
          )}

          <div className="prob-section">
            <div className="prob-title">Model confidence · CORRECT = requested type matched (≥50%); technique is not assessed.</div>
            {MOVES.map(move => {
              const p          = probs[move] ?? 0;
              const pct        = Math.round(p * 100);
              const isDetected = result?.punch_detected === move;
              return (
                <div key={move} className={`prob-row ${isDetected ? 'prob-row-detected' : ''}`}>
                  <div className="prob-move-label">
                    {move}
                    {isDetected && (
                      <span className="prob-badge">
                        {isOk ? '✓' : '✗'}
                      </span>
                    )}
                  </div>
                  <div className="prob-bar-track">
                    <div
                      className={`prob-bar-fill ${
                        isDetected ? (isOk ? 'fill-green' : 'fill-red') : 'fill-blue'
                      }`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                  <div className="prob-pct">{pct}%</div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    );
  };
})();
