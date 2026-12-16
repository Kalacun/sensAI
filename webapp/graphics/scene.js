import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const BOXER_URL = '/assets/models/boxer.glb';
const FIELD_OF_VIEW = 36;
const MAX_PIXEL_RATIO = 1.75;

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

export async function createScene(container) {
  const scene = new THREE.Scene();
  const load = new AbortController();
  let renderer;
  let controls;
  let resizeObserver;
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

  try {
    // Fetch separately so unmount can abort the GLB transfer. The GLB embeds its textures.
    let boxer;
    try {
      const response = await fetch(BOXER_URL, { signal: load.signal });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const glb = await response.arrayBuffer();
      const { scene: model } = await new GLTFLoader().parseAsync(glb, '/assets/models/');
      boxer = model;
    } catch (error) {
      if (load.signal.aborted) throw load.signal.reason;
      throw new Error(`Could not load boxer.glb (${error.message}).`, { cause: error });
    }

    // GLTFLoader can finish decoding images after the transfer has completed and the mount is gone.
    if (disposed || !container.isConnected) {
      disposeObjects(boxer);
      throw new DOMException('Scene mount was removed.', 'AbortError');
    }
    mountObserver.disconnect();

    scene.add(boxer);
    boxer.rotation.y = -1.78;
    boxer.position.set(0.77, 0, 0.32);
    boxer.updateMatrixWorld(true);
    const bounds = new THREE.Box3().setFromObject(boxer, true);
    if (bounds.isEmpty()) throw new Error('boxer.glb contains no visible geometry.');
    boxer.position.y -= bounds.min.y;
    boxer.traverse(object => {
      if (object.isMesh) object.castShadow = true;
    });
    addFallbackGym(scene);

    scene.background = new THREE.Color(0x1b232e);
    scene.add(new THREE.HemisphereLight(0xe9f1ff, 0x9ca5b5, 1.65));
    const key = new THREE.DirectionalLight(0xffead9, 2.15);
    key.position.set(2, 5, 3.2);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    key.shadow.camera = new THREE.OrthographicCamera(-3, 3, 3, -3, 0.5, 12);
    key.shadow.normalBias = 0.018;
    scene.add(key);

    const camera = new THREE.PerspectiveCamera(FIELD_OF_VIEW, 1, 0.05, 32);
    camera.position.set(3.55, 2.65, 4.75);
    renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.shadowMap.enabled = true;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    Object.assign(renderer.domElement.style, { display: 'block', width: '100%', height: '100%' });
    renderer.domElement.setAttribute('aria-label', '3D view of the boxer and practice bag');

    controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(-0.08, 1.04, 0);
    controls.enableDamping = true;
    controls.enablePan = false;
    controls.minDistance = 2.5;
    controls.maxDistance = 11;
    controls.maxPolarAngle = Math.PI / 2 - 0.03;
    controls.update();
    controls.saveState();
    container.addEventListener('sensai:reset-view', resetView);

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
      update(_frame) {
        if (disposed) return;
        controls.update();
        renderer.render(scene, camera);
      },
      dispose,
      gym: 'fallback',
    };
  } catch (error) {
    dispose();
    throw error;
  }
}
