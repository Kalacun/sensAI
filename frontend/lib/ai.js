window.SenseAI = (() => {

  const ENDPOINT = 'http:

  
  async function analyze(sensorData, punchType) {
    const response = await fetch(ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        expected: punchType,
        ax: sensorData.ax,
        ay: sensorData.ay,
        az: sensorData.az,
        gx: sensorData.gx,
        gy: sensorData.gy,
        gz: sensorData.gz,
      }),
    });

    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      throw new Error(err.error || `HTTP ${response.status}`);
    }

    return await response.json();
  }

  return { analyze };
})();
