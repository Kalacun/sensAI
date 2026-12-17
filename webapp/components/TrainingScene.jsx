window.TrainingScene = function TrainingScene({ getFrame, onStatus, onBagClick }) {
  const viewportRef = React.useRef(null);
  const callbacksRef = React.useRef({ getFrame, onStatus, onBagClick });
  const [status, setStatus] = React.useState({
    state: 'loading', gym: null, message: 'Loading 3D scene…',
  });

  React.useLayoutEffect(() => {
    callbacksRef.current = { getFrame, onStatus, onBagClick };
  }, [getFrame, onStatus, onBagClick]);

  React.useEffect(() => {
    const viewport = viewportRef.current;
    const sceneModule = import('/graphics/scene.js');
    const idleFrame = { source: 'idle', time_s: 0, events: [], sample: null, reset: false };
    let mount;
    let scene;
    let frameId;

    function report(state, gym, message) {
      const nextStatus = { state, gym, message };
      setStatus(nextStatus);
      callbacksRef.current.onStatus?.(nextStatus);
    }

    function stop() {
      cancelAnimationFrame(frameId);
      // Detaching this mount lets scene.js abort a load even during React effect cleanup.
      mount?.remove();
      mount = null;
      scene?.dispose();
      scene = null;
    }

    function fail(error) {
      stop();
      const detail = error?.message;
      report('error', null, detail ? `3D scene unavailable. ${detail}` : '3D scene unavailable.');
    }

    function render(nowMs) {
      const currentScene = scene;
      if (!currentScene) return;
      try {
        const frame = callbacksRef.current.getFrame?.(nowMs) ?? idleFrame;
        if (scene !== currentScene) return;
        currentScene.update(frame);
        frameId = requestAnimationFrame(render);
      } catch (error) {
        if (scene === currentScene) fail(error);
      }
    }

    async function start() {
      const container = viewport.ownerDocument.createElement('div');
      container.className = 'training-scene__mount';
      container.addEventListener('sensai:bag-click', () => callbacksRef.current.onBagClick?.());
      viewport.append(container);
      mount = container;
      report('loading', null, 'Loading 3D scene…');

      let loaded;
      try {
        const { createScene } = await sceneModule;
        if (mount !== container) return;
        loaded = await createScene(container);
      } catch (error) {
        if (mount === container) fail(error);
        return;
      }

      if (mount !== container) {
        loaded.dispose();
        return;
      }
      scene = loaded;
      const message = scene.gym === 'fallback' ? 'Fallback gym · Temporary floor and bag' : 'Gym loaded';
      report('ready', scene.gym, message);
      if (mount === container) frameId = requestAnimationFrame(render);
    }

    function restore(event) {
      if (event.persisted) start();
    }

    window.addEventListener('pagehide', stop);
    window.addEventListener('pageshow', restore);
    start();
    return () => {
      window.removeEventListener('pagehide', stop);
      window.removeEventListener('pageshow', restore);
      stop();
    };
  }, []);

  return (
    <section className="card training-scene" aria-label="3D training scene">
      <div className="card-header">
        <h2 className="card-title">3D Training Scene</h2>
      </div>
      <div
        className="training-scene__viewport"
        ref={viewportRef}
        aria-busy={status.state === 'loading'}
        hidden={status.state === 'error'}
      />
      <p className="training-scene__status" data-state={status.state} role="status">
        {status.message}
        {status.state === 'ready' && (
          <span className="training-scene__hint">Click the bag to throw the selected punch. Drag to orbit. Scroll or pinch to zoom.</span>
        )}
      </p>
    </section>
  );
};
