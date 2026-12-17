import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const BOXER_URL = '/assets/models/boxer.glb';
const GYM_URL = '/assets/models/gym.glb';
const FIELD_OF_VIEW = 36;
const MAX_PIXEL_RATIO = 1.75;
const CLICK_TOLERANCE = 6;
const PULSE_DURATION_S = 0.25;
const IMPACT_DELAY_S = 0.25;
const SWING_ANGLE = 0.2;
const SWING_SPEED = 4;
const SWING_DAMPING = 1.2;
const SWING_DURATION_S = 5;
// Without BoxerAnchor, the boxer's feet sit at this position in meters and face this yaw from +Z.
const BOXER_POSITION = new THREE.Vector3(0.77, 0, 0.32);
const BOXER_HEADING = -1.78;

function addFallbackGym(scene) {
  const floor = new THREE.Mesh(
    new THREE.BoxGeometry(4.4, 0.08, 4.4),
    new THREE.MeshStandardMaterial({ color: 0x303743, roughness: 0.94 }),
  );
  floor.position.y = -0.04;
  floor.receiveShadow = true;
  scene.add(floor);

  const seams = new THREE.GridHelper(4.4, 8, 0x3c4653, 0x3c4653);
  seams.position.y = 0.001;
  scene.add(seams);

  const bagRadius = 0.31;
  const bag = new THREE.Mesh(
    new THREE.CapsuleGeometry(bagRadius, 1.24, 8, 32),
    new THREE.MeshStandardMaterial({ color: 0x242b33, roughness: 0.68 }),
  );
  bag.name = 'Bag';
  bag.position.set(-1.06, 1.23, -0.24);
  bag.rotation.y = Math.PI / 3;
  bag.castShadow = true;
  scene.add(bag);

  const target = new THREE.Mesh(
    new THREE.CircleGeometry(0.15, 40),
    new THREE.MeshStandardMaterial({ color: 0xf2a552, roughness: 0.76 }),
  );
  target.name = 'Target';
  target.position.set(0, 0.16, bagRadius + 0.003);
  bag.add(target);

  const ring = new THREE.Mesh(
    new THREE.RingGeometry(0.068, 0.085, 40),
    new THREE.MeshStandardMaterial({ color: 0x583620, roughness: 0.76 }),
  );
  ring.position.z = 0.002;
  target.add(ring);

  const steel = new THREE.MeshStandardMaterial({ color: 0x656e79, roughness: 0.6 });
  const stand = new THREE.Mesh(new THREE.BoxGeometry(0.075, 2.48, 0.075), steel);
  stand.position.set(bag.position.x, 1.24, -0.99);
  const foot = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.07, 0.75), steel);
  foot.position.set(stand.position.x, 0.035, stand.position.z);
  const arm = new THREE.Mesh(new THREE.BoxGeometry(0.075, 0.075, 0.8), steel);
  arm.position.set(bag.position.x, 2.44, -0.615);
  const hanger = new THREE.Mesh(new THREE.CylinderGeometry(0.017, 0.017, 0.25, 12), steel);
  hanger.position.set(bag.position.x, 2.28, bag.position.z);
  scene.add(stand, foot, arm, hanger);
  return { bag, target, chain: hanger };
}

function disposeObjects(root) {
  const geometries = new Set();
  const materials = new Set();
  const textures = new Set();
  const skeletons = new Set();

  root.traverse(object => {
    if (object.geometry) geometries.add(object.geometry);
    if (object.skeleton) skeletons.add(object.skeleton);
    if (object.shadow) object.shadow.dispose();
    for (const material of [].concat(object.material || [])) materials.add(material);
  });
  for (const material of materials) {
    for (const value of Object.values(material)) {
      if (value?.isTexture) textures.add(value);
    }
    material.dispose();
  }
  const images = new Set();
  for (const texture of textures) {
    images.add(texture.source.data);
    texture.dispose();
  }
  for (const image of images) image?.close?.();
  for (const skeleton of skeletons) skeleton.dispose();
  for (const geometry of geometries) geometry.dispose();
  root.clear();
}

async function loadModel(url, signal) {
  try {
    // Own the transfer so detaching the mount can abort either GLB request.
    const response = await fetch(url, { signal });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const buffer = await response.arrayBuffer();
    const { scene, animations } = await new GLTFLoader().parseAsync(buffer, '/assets/models/');
    if (signal.aborted) {
      disposeObjects(scene);
      throw signal.reason;
    }
    scene.animations = animations;
    return scene;
  } catch (error) {
    if (signal.aborted) throw signal.reason;
    throw new Error(`Could not load ${url.split('/').pop()} (${error.message}).`, { cause: error });
  }
}

function visibleMeshes(root) {
  const meshes = [];
  root?.traverseVisible(object => {
    if (object.isMesh && object.geometry.getAttribute('position')?.count) meshes.push(object);
  });
  return meshes;
}

async function loadGym(signal) {
  let room;
  try {
    room = await loadModel(GYM_URL, signal);
    const bag = room.getObjectByName('Bag');
    const target = room.getObjectByName('Target');
    if (!visibleMeshes(bag).length || !visibleMeshes(target).length || room.getObjectByName('Boxer_Body')) {
      disposeObjects(room);
      return null;
    }
    return { room, bag, target, chain: room.getObjectByName('Torus'), anchor: room.getObjectByName('BoxerAnchor') };
  } catch (error) {
    if (room) disposeObjects(room);
    if (signal.aborted) throw error;
    return null;
  }
}

function placeBoxer(boxer, anchor) {
  boxer.updateMatrixWorld(true);
  const bounds = new THREE.Box3().setFromObject(boxer, true);
  if (bounds.isEmpty()) throw new Error('boxer.glb contains no visible geometry.');
  boxer.position.y -= bounds.min.y;
  boxer.traverse(object => {
    if (object.isMesh) object.castShadow = true;
  });

  const placement = new THREE.Group();
  placement.position.copy(BOXER_POSITION);
  placement.rotation.y = BOXER_HEADING;
  if (anchor) {
    anchor.getWorldPosition(placement.position);
    // Use the anchor's heading while keeping the boxer upright and at its authored scale.
    const forward = new THREE.Vector3(0, 0, 1).applyQuaternion(anchor.getWorldQuaternion(new THREE.Quaternion()));
    if (Math.hypot(forward.x, forward.z) > 1e-6) placement.rotation.y = Math.atan2(forward.x, forward.z);
  }
  placement.add(boxer);
  return placement;
}

// Sample the newest detection on the replay timeline, even after a delayed frame.
function createMotion(boxer) {
  const mixer = new THREE.AnimationMixer(boxer);
  const clips = new Map(boxer.animations.map(clip => [clip.name, clip]));
  const guard = clips.get('JAB');
  let active;
  let start;

  function select(clip, time) {
    active?.stop();
    active = null;
    start = time;
    if (!clip) return;
    active = mixer.clipAction(clip).reset().setLoop(THREE.LoopOnce, 1);
    active.clampWhenFinished = true;
    active.paused = true;
    active.play();
  }

  // Every authored clip opens and closes in the same guard.
  select(guard, null);
  mixer.update(0);
  return {
    update(frame) {
      if (frame.reset) select(guard, null);
      for (const event of frame.events) {
        if (!event.punch_detected || !Number.isFinite(event.time_s)) continue;
        const clip = clips.get(event.punch_detected);
        select(clip ?? guard, clip ? event.time_s : null);
      }
      if (!active) return;
      const elapsed = start === null ? 0 : frame.time_s - start;
      if (elapsed >= active.getClip().duration) select(guard, null);
      if (!active) return;
      active.time = start === null ? 0 : Math.max(0, elapsed);
      mixer.update(0);
    },
    dispose() {
      mixer.stopAllAction();
      mixer.uncacheRoot(boxer);
    },
  };
}

function addTargetPulse(targetMeshes) {
  const material = new THREE.MeshBasicMaterial({
    color: 0xff4c83, transparent: true, opacity: 0, depthWrite: false, toneMapped: false,
    polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3,
    side: THREE.DoubleSide,
  });
  const layers = targetMeshes.map(mesh => {
    const layer = new THREE.Mesh(mesh.geometry, material);
    layer.visible = false;
    mesh.add(layer);
    return layer;
  });
  let startedAt = null;

  return frame => {
    if (frame.reset) startedAt = null;
    for (const event of frame.events) {
      if (event.punch_detected && Number.isFinite(event.time_s)) startedAt = event.time_s;
    }

    const age = startedAt === null ? Infinity : frame.time_s - startedAt;
    const active = age >= 0 && age < PULSE_DURATION_S;
    material.opacity = active ? 0.95 * (1 - age / PULSE_DURATION_S) : 0;
    for (const layer of layers) layer.visible = active;
  };
}

function createBagSwing(scene, bag, target, chain, boxerPosition) {
  const bounds = new THREE.Box3().setFromObject(chain ?? bag);
  const pivot = new THREE.Group();
  bounds.getCenter(pivot.position);
  pivot.position.y = bounds.max.y;
  scene.add(pivot);
  for (const part of [bag, target, chain]) if (part) pivot.attach(part);

  const direction = pivot.position.clone().sub(boxerPosition).setY(0).normalize();
  const axis = direction.cross(new THREE.Vector3(0, 1, 0));
  let hits = [];

  return frame => {
    if (frame.reset) hits = [];
    for (const event of frame.events) {
      if (event.punch_detected && Number.isFinite(event.time_s)) hits.push(event.time_s + IMPACT_DELAY_S);
    }
    hits = hits.filter(hit => frame.time_s - hit < SWING_DURATION_S);

    let angle = 0;
    for (const hit of hits) {
      const age = Math.max(0, frame.time_s - hit);
      angle += SWING_ANGLE * Math.sin(SWING_SPEED * age) * Math.exp(-SWING_DAMPING * age);
    }
    pivot.quaternion.setFromAxisAngle(axis, angle);
  };
}

function enablePicking(canvas, camera, meshes, selectable, onPick) {
  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  const listeners = new AbortController();
  let press;

  const distanceFromPress = event => Math.hypot(event.clientX - press.x, event.clientY - press.y);

  function down(event) {
    if (!event.isPrimary || event.button !== 0) {
      press = null;
      return;
    }
    press = { id: event.pointerId, x: event.clientX, y: event.clientY, dragged: false };
  }

  function move(event) {
    if (press?.id === event.pointerId && distanceFromPress(event) > CLICK_TOLERANCE) press.dragged = true;
  }

  function cancel(event) {
    if (press?.id === event.pointerId) press = null;
  }

  function up(event) {
    if (press?.id !== event.pointerId) return;
    const clicked = !press.dragged && distanceFromPress(event) <= CLICK_TOLERANCE;
    press = null;
    if (!clicked) return;

    const rect = canvas.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    if (x < 0 || y < 0 || x >= rect.width || y >= rect.height) return;
    pointer.set((x / rect.width) * 2 - 1, 1 - (y / rect.height) * 2);
    camera.updateMatrixWorld();
    raycaster.setFromCamera(pointer, camera);
    // Use the nearest visible mesh so a wall or the boxer can occlude the bag.
    const [hit] = raycaster.intersectObjects(meshes, false);
    if (hit && selectable.has(hit.object)) onPick();
  }

  const options = { signal: listeners.signal };
  canvas.addEventListener('pointerdown', down, options);
  canvas.addEventListener('pointermove', move, options);
  canvas.addEventListener('pointerup', up, options);
  canvas.addEventListener('pointercancel', cancel, options);
  canvas.addEventListener('lostpointercapture', cancel, options);
  return () => listeners.abort();
}

export async function createScene(container) {
  const scene = new THREE.Scene();
  const load = new AbortController();
  let renderer;
  let controls;
  let resizeObserver;
  let stopPicking;
  let motion;
  let disposed = false;

  // The caller can remove the container while createScene is still awaiting the GLB.
  const mountObserver = new MutationObserver(() => {
    if (!container.isConnected) dispose();
  });

  function resetView() {
    controls.enableDamping = false;
    controls.update();
    controls.reset();
    controls.enableDamping = true;
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    load.abort();
    mountObserver.disconnect();
    resizeObserver?.disconnect();
    window.removeEventListener('pagehide', dispose);
    container.removeEventListener('sensai:reset-view', resetView);
    stopPicking?.();
    motion?.dispose();
    controls?.dispose();
    disposeObjects(scene);
    if (renderer) {
      renderer.dispose();
      renderer.forceContextLoss();
      renderer.domElement.remove();
    }
  }

  if (!container.isConnected) throw new DOMException('Scene mount was removed.', 'AbortError');
  mountObserver.observe(container.ownerDocument, { childList: true, subtree: true });
  window.addEventListener('pagehide', dispose);

  function addLoaded(model) {
    if (disposed || !container.isConnected) {
      disposeObjects(model);
      throw new DOMException('Scene mount was removed.', 'AbortError');
    }
    scene.add(model);
  }

  try {
    const boxer = await loadModel(BOXER_URL, load.signal);
    addLoaded(boxer);
    const gym = await loadGym(load.signal);
    if (gym) addLoaded(gym.room);
    if (disposed || !container.isConnected) throw new DOMException('Scene mount was removed.', 'AbortError');
    mountObserver.disconnect();

    const { bag, target, chain } = gym ?? addFallbackGym(scene);
    motion = createMotion(boxer);
    const placement = placeBoxer(boxer, gym?.anchor);
    if (!gym) {
      // Align the temporary station at glove reach. Authored gym anchors take priority.
      target.getWorldPosition(placement.position);
      placement.position.y = 0;
      placement.rotation.y = bag.rotation.y + Math.PI;
      placement.translateZ(-0.86);
    }
    scene.add(placement);
    scene.updateMatrixWorld(true);
    const subjects = new THREE.Box3().setFromObject(boxer, true).expandByObject(bag).expandByObject(target);
    const focus = gym ? subjects.getCenter(new THREE.Vector3()) : new THREE.Vector3(-0.45, 0.96, 0);
    const size = subjects.getSize(new THREE.Vector3());
    const viewScale = Math.max(1, Math.max(size.x, size.y, size.z) / 3);

    const meshes = visibleMeshes(scene);
    const targetMeshes = visibleMeshes(target);
    const selectable = new Set([...visibleMeshes(bag), ...targetMeshes]);
    const updatePulse = addTargetPulse(targetMeshes);
    const updateSwing = createBagSwing(scene, bag, target, chain, placement.position);
    if (gym) {
      for (const mesh of visibleMeshes(gym.room)) mesh.receiveShadow = true;
      for (const mesh of visibleMeshes(bag)) mesh.castShadow = true;
    }

    scene.background = new THREE.Color(0x1b232e);
    scene.add(new THREE.HemisphereLight(0xe9f1ff, 0x9ca5b5, 1.65));
    const key = new THREE.DirectionalLight(0xffead9, 2.15);
    key.position.set(2, 5, 3.2);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    key.shadow.camera = new THREE.OrthographicCamera(-3, 3, 3, -3, 0.5, 12);
    key.shadow.normalBias = 0.018;
    if (gym) {
      key.position.add(focus);
      key.target.position.copy(focus);
      scene.add(key.target);
    }
    scene.add(key);

    const camera = new THREE.PerspectiveCamera(FIELD_OF_VIEW, 1, 0.05, 32 * viewScale);
    const viewOffset = gym ? new THREE.Vector3(3.63, 1.61, 4.75) : new THREE.Vector3(-1.35, 1.05, 3.8);
    camera.position.copy(focus).addScaledVector(viewOffset, viewScale);
    renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.shadowMap.enabled = true;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    Object.assign(renderer.domElement.style, { display: 'block', width: '100%', height: '100%' });
    renderer.domElement.setAttribute('aria-label', '3D view of the boxer and practice bag');

    controls = new OrbitControls(camera, renderer.domElement);
    controls.target.copy(focus);
    controls.enableDamping = true;
    controls.enablePan = false;
    controls.minDistance = 2.5;
    controls.maxDistance = 11 * viewScale;
    controls.maxPolarAngle = Math.PI / 2 - 0.03;
    controls.update();
    controls.saveState();
    container.addEventListener('sensai:reset-view', resetView);
    stopPicking = enablePicking(renderer.domElement, camera, meshes, selectable, () => {
      container.dispatchEvent(new Event('sensai:bag-click'));
    });

    function resize() {
      const { clientWidth: width, clientHeight: height } = container;
      if (disposed || width === 0 || height === 0) return;
      camera.aspect = width / height;
      // Preserve horizontal framing when a narrow viewport becomes taller than it is wide.
      const halfFov = THREE.MathUtils.degToRad(FIELD_OF_VIEW / 2);
      camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(halfFov) / Math.min(1, camera.aspect)));
      camera.updateProjectionMatrix();
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO));
      renderer.setSize(width, height, false);
    }

    container.append(renderer.domElement);
    resize();
    resizeObserver = new ResizeObserver(resize);
    resizeObserver.observe(container);

    return {
      update(frame) {
        if (disposed) return;
        motion.update(frame);
        updatePulse(frame);
        updateSwing(frame);
        controls.update();
        renderer.render(scene, camera);
      },
      dispose,
      gym: gym ? 'real' : 'fallback',
    };
  } catch (error) {
    dispose();
    throw error;
  }
}
