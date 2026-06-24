// PunchAnimation — renders the looping GIF for the currently-selected punch.
// Keeps the animation state in sync with `selected` via a key remount so the GIF
// restarts cleanly when the user (or training-mode auto-advance) switches punch.
window.PunchAnimation = function PunchAnimation({ selected, disabled }) {
  const gifMap = {
    JAB:      'assets/gifs/jab.gif',
    CROSS:    'assets/gifs/cross.gif',
    HOOK:     'assets/gifs/hook.gif',
    UPPERCUT: 'assets/gifs/uppercut.gif',
  };
  const src = gifMap[selected] || gifMap.JAB;

  return (
    <div className="punch-anim">
      <img
        key={selected}              // remount on switch → GIF restarts from frame 0
        src={src}
        alt={`${selected} animation`}
        className="punch-anim-gif"
      />
      <div className="punch-anim-label">
        <span className="punch-anim-name">{selected}</span>
        {disabled && <span className="punch-anim-badge">AUTO</span>}
      </div>
    </div>
  );
};