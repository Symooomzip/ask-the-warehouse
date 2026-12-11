import * as THREE from 'three';
import { SVGRenderer } from 'three/addons/renderers/SVGRenderer.js';
import artwork from './conveyor.svg?raw';
import { currentTheme, retintHex, retintPaths } from './theme.js';

const FRAME = { width: 640, height: 232 };

function createStudio(three) {
  const frameWidth = 12.55;
  const frameHeight = frameWidth * FRAME.height / FRAME.width;
  const camera = new three.OrthographicCamera(
    -frameWidth / 2, frameWidth / 2, frameHeight / 2, -frameHeight / 2, 0.1, 60
  );
  camera.position.set(-6.3, 8.45, 15.3);
  camera.lookAt(0, 1.18, -0.12);
  camera.updateMatrixWorld();

  const unitCube = new three.BoxGeometry(1, 1, 1);
  const disk = new three.CircleGeometry(1, 28);
  const axle = new three.CylinderGeometry(1, 1, 1, 12);
  const materials = new Map();

  function material(color, unlit = false) {
    const key = color + (unlit ? '/ink' : '/solid');
    if (!materials.has(key)) {
      const Material = unlit ? three.MeshBasicMaterial : three.MeshLambertMaterial;
      const made = new Material({ color: retintHex(color) });
      made.userData.baseColor = color; // the artwork colour, re-tinted per theme
      materials.set(key, made);
    }
    return materials.get(key);
  }

  function scene() {
    const layer = new three.Scene();
    const daylight = new three.DirectionalLight(0xfff4df, 0.98);
    daylight.position.set(-4, 8, 5);
    const rim = new three.DirectionalLight(0xc5d9ff, 0.43);
    rim.position.set(5, 3, -2);
    layer.add(new three.AmbientLight(0xa59bb7), daylight, rim);
    return layer;
  }

  function box(parent, size, position, color, order = 0) {
    const body = new three.Mesh(unitCube, material(color));
    body.scale.set(...size);
    body.position.set(...position);
    body.renderOrder = order;
    parent.add(body);
    return body;
  }

  function roll(parent, x, y, z, radius, length, color, order = 0) {
    const body = new three.Mesh(axle, material(color));
    body.rotation.x = Math.PI / 2;
    body.scale.set(radius, length, radius);
    body.position.set(x, y, z);
    body.renderOrder = order;
    parent.add(body);
    return body;
  }

  function shadow(parent, x, y, z, length, depth, color, order) {
    const shape = new three.Mesh(disk, material(color, true));
    shape.rotation.x = -Math.PI / 2;
    shape.position.set(x, y, z);
    shape.scale.set(length, depth, 1);
    shape.renderOrder = order;
    parent.add(shape);
    return shape;
  }

  function renderer() {
    const drawing = new SVGRenderer();
    drawing.setSize(FRAME.width, FRAME.height);
    drawing.setPrecision(1);
    drawing.overdraw = 0.19;
    return drawing;
  }

  function applyTheme(name) {
    for (const made of materials.values()) made.color.set(retintHex(made.userData.baseColor, name));
  }

  return { applyTheme, box, camera, material, renderer, roll, scene, shadow, three };
}

function interval(value, start, end) {
  return Math.min(1, Math.max(0, (value - start) / (end - start)));
}

function glide(progress, start, end) {
  const t = interval(progress, start, end);
  return t * t * (3 - 2 * t);
}

function makeMovingParts(studio) {
  const { box, scene, shadow, three } = studio;
  const layer = scene();
  const parcel = new three.Group();
  layer.add(parcel);

  // The tape wraps over the lid and down the face of one kraft carton.
  box(parcel, [1.30, 0.90, 1.06], [0, 0.45, 0], '#f2c69f');
  box(parcel, [1.32, 0.055, 1.08], [0, 0.89, 0], '#f7d3af', 1);
  box(parcel, [0.27, 0.024, 1.09], [-0.25, 0.929, 0], '#fb65a7', 2);
  box(parcel, [0.27, 0.85, 0.012], [-0.25, 0.455, 0.542], '#f374a7', 2);
  box(parcel, [0.40, 0.30, 0.014], [0.25, 0.45, 0.54], '#fff1cf', 2);
  const barcode = [0.021, 0.013, 0.032, 0.009, 0.019, 0.031, 0.011];
  let barX = 0.11;
  for (const width of barcode) {
    box(parcel, [width, 0.14, 0.007], [barX, 0.47, 0.55], '#443345', 3);
    barX += width + 0.017;
  }
  box(parcel, [0.19, 0.024, 0.008], [0.20, 0.36, 0.55], '#755967', 3);

  // The printer applies a slip at Translate. The guard adds the seal at Check.
  const slip = new three.Group();
  parcel.add(slip);
  box(slip, [0.46, 0.023, 0.58], [0, 0, 0], '#fff0d5', 4);
  for (const [z, width] of [[-0.15, 0.30], [-0.02, 0.23], [0.12, 0.29]]) {
    box(slip, [width, 0.006, 0.038], [-0.02, 0.016, z], '#63506c', 5);
  }
  const seal = box(parcel, [0.22, 0.16, 0.013], [-0.25, 0.68, 0.554], '#a6e7e9', 5);
  const shortStroke = box(parcel, [0.06, 0.025, 0.008], [-0.28, 0.67, 0.562], '#283c4a', 6);
  shortStroke.rotation.z = -0.67;
  const longStroke = box(parcel, [0.103, 0.025, 0.008], [-0.223, 0.685, 0.562], '#283c4a', 6);
  longStroke.rotation.z = 0.88;

  const contact = shadow(layer, 0, 1.06, 0.05, 0.83, 0.62, '#43334f', -2);
  const scannerLine = box(parcel, [0.035, 0.85, 0.012], [0, 0.46, 0.574], '#9afff0', 8);
  const scannerTop = box(parcel, [0.035, 0.012, 1.06], [0, 0.96, 0], '#a6fff4', 8);
  const drivePins = [-5.09, 5.05].map(x => {
    const mark = box(layer, [0.12, 0.025, 0.008], [x, 0.805, 1.084], '#493749', 0);
    return { x, mark };
  });

  function setProgress(progress) {
    const toPrinter = glide(progress, 0.045, 0.24);
    const toGuard = glide(progress, 0.49, 0.66);
    const toOutput = glide(progress, 0.80, 0.985);
    const distance = 2.94 * toPrinter + 3.10 * toGuard + 2.70 * toOutput;
    parcel.position.set(-4.38 + distance, 1.06, -0.03);
    contact.position.x = parcel.position.x;
    for (const { x, mark } of drivePins) {
      const angle = -distance / 0.163;
      mark.rotation.z = angle;
      mark.position.x = x + 0.025 * Math.cos(angle);
      mark.position.y = 0.805 + 0.025 * Math.sin(angle);
    }
    const labelDrop = glide(progress, 0.28, 0.44);
    slip.visible = progress >= 0.28;
    slip.position.set(0.24, 0.932 + (1 - labelDrop) * 0.60, -0.03);
    slip.rotation.z = (1 - labelDrop) * -0.20;
    const scanning = progress >= 0.665 && progress < 0.775;
    scannerLine.visible = scannerTop.visible = scanning;
    const scanX = -0.64 + 1.28 * glide(progress, 0.665, 0.775);
    scannerLine.position.x = scannerTop.position.x = scanX;
    seal.visible = shortStroke.visible = longStroke.visible = progress >= 0.775;
  }

  setProgress(0);
  return { layer, setProgress };
}



export function mountSortingFloor(host) {
  host.dataset.live = '1';
  host.innerHTML = artwork;
  const studio = createStudio(THREE);
  const cargo = makeMovingParts(studio);
  const renderer = studio.renderer();
  const svg = renderer.domElement;
  svg.id = 'parcel-layer';
  svg.setAttribute('x', -FRAME.width / 2);
  svg.setAttribute('y', -FRAME.height / 2);
  host.querySelector('#parcel-layer').replaceWith(svg);

  // The static artwork was drawn in purple and pink; keep each original fill
  // and re-tint it whenever the theme changes.
  const painted = [...host.querySelectorAll('path[style*="fill:rgb"]')].filter(path => !svg.contains(path));
  function applyTheme(name = currentTheme()) {
    retintPaths(painted, name);
    studio.applyTheme(name);
    paint();
  }
  const onTheme = event => applyTheme(event.detail);
  document.addEventListener('themechange', onTheme);

  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const duration = 6600;
  const stops = { model: 0.455, guard: 0.72, sqlite: 0.79, deliver: 1 };
  let progress = 0;
  let target = 0;
  let frame = 0;
  let previous = 0;

  function paint() {
    cargo.setProgress(progress);
    renderer.render(cargo.layer, studio.camera);
  }

  function tick(now) {
    progress = motion.matches ? target : Math.min(target, progress + (now - previous) / duration);
    previous = now;
    paint();
    frame = progress < target ? requestAnimationFrame(tick) : 0;
  }

  applyTheme();
  return {
    reset() {
      cancelAnimationFrame(frame);
      frame = 0;
      progress = target = 0;
      paint();
    },
    setStage(name, state) {
      if (state === 'failed') {
        cancelAnimationFrame(frame);
        frame = 0;
        return;
      }
      target = stops[name];
      if (!frame && progress < target) {
        previous = performance.now();
        frame = requestAnimationFrame(tick);
      }
    },
    dispose() {
      cancelAnimationFrame(frame);
      document.removeEventListener('themechange', onTheme);
      host.replaceChildren();
    }
  };
}
