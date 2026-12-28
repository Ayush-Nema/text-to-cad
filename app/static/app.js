import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { STLLoader } from "three/addons/loaders/STLLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { toCreasedNormals } from "three/addons/utils/BufferGeometryUtils.js";

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n, d = 2) => (typeof n === "number" ? +n.toFixed(d) : n);
const num = (n) => (typeof n === "number" ? n.toLocaleString(undefined, { maximumFractionDigits: 1 }) : "—");

// Every example was run through the pipeline with gpt-5.4-mini. "Works sometimes" tags show the measured
// success rate; "Limits" are out of scope or currently fail / build the wrong part (kept to show the limits).
const EXAMPLES = [
  ["Plates & blocks", "Mounting plate", "A 60×40×8 mm mounting plate with four 4.5 mm through holes 5 mm from each edge, and 1 mm fillets on the vertical edges"],
  ["Plates & blocks", "Counterbored block", "A 50×50×20 mm block with a centered counterbored hole: 6.6 mm through hole with an 11 mm diameter counterbore 6.5 mm deep, and 1 mm chamfers on the top edges"],
  ["Plates & blocks", "Countersunk strip", "A 100×30×6 mm strip with three 4.5 mm countersunk holes in a row along its length, 30 mm apart, with 9 mm diameter 90° countersinks"],
  ["Plates & blocks", "Pocketed block", "An 80×60×10 mm block with a 60×40 mm rectangular pocket 6 mm deep centered on top, with 4 mm pocket corner radius"],
  ["Plates & blocks", "Spacer plate", "A square spacer plate 40×40×5 mm with a 20 mm center hole and four 3.4 mm holes on a 30 mm square pattern, and 0.5 mm chamfers on all edges"],
  ["Round & turned", "Flange", "A round flange 80 mm in diameter and 12 mm thick, with a 30 mm center bore and six 6.6 mm holes on a 60 mm bolt circle"],
  ["Round & turned", "Washer", "A flat washer with 17 mm outer diameter, 8.4 mm inner diameter and 1.6 mm thickness"],
  ["Round & turned", "Arc-slot disc", "A disc 60 mm in diameter and 8 mm thick with a 90 degree arc slot between radius 18 mm and 24 mm"],
  ["Round & turned", "Cone frustum", "A cone frustum with a 40 mm base diameter, 20 mm top diameter and 30 mm height, with a 10 mm through hole along its axis"],
  ["Round & turned", "Stepped shaft", "A stepped shaft made by revolving a profile: 20 mm diameter for the first 30 mm, then 12 mm diameter for the next 25 mm"],
  ["Round & turned", "O-ring", "An O-ring (torus) with a 22 mm major radius and a 2 mm minor radius"],
  ["Prisms & profiles", "Hex standoff", "A hexagonal standoff 10 mm across flats and 20 mm long, with a 3.2 mm through hole along its axis"],
  ["Prisms & profiles", "Hex nut blank", "A hex nut blank 13 mm across flats and 6.5 mm thick, with an 8 mm through hole"],
  ["Prisms & profiles", "T-extrusion", "A T-shaped extrusion: a 40 mm wide, 6 mm thick flange on top of a 30 mm tall, 8 mm thick stem, extruded 100 mm long"],
  ["Free-form", "Enclosure", "A hollow electronics enclosure 80×50×30 mm with 2 mm walls, open on top"],
  ["Multi-feature", "Heatsink", "A heatsink: a 50 × 50 × 4 mm base with 9 parallel fins on top, each 1.5 mm thick and 20 mm tall, running the full 50 mm length, evenly spaced so the outer fins are flush with the sides of the base"],
  ["Works sometimes", "Standoff plate · ~6/10", "A 60 × 40 × 3 mm plate with four 6 mm diameter standoffs rising 8 mm above its top face, centered 6 mm in from each corner, each with a 2.5 mm hole through the standoff and the plate"],
  ["Works sometimes", "Enclosure with bosses · ~4/10", "An electronics enclosure 100 × 60 × 35 mm, open on top, 2 mm walls and floor, with four 6 mm diameter screw bosses in the inside corners (touching both walls) rising from the floor to 5 mm below the rim, each with a 2.5 mm hole 15 mm deep from its top, and a 12 mm wide × 6 mm tall rectangular cutout through the middle of one 60 mm wall, its bottom edge 6 mm above the floor"],
  ["Works sometimes", "Flange adapter · ~4/10", "A pipe flange adapter: a 100 mm diameter, 10 mm thick round flange with eight 9 mm holes on an 80 mm bolt circle, and a tube of 50 mm outer and 42 mm inner diameter rising 40 mm above the flange; the 42 mm bore goes through the flange too"],
  ["Limits", "Threaded bolt", "An M8 bolt 40 mm long with real threads"],
  ["Limits", "Cable comb (slots go missing)", "A cable comb: a 60 × 12 × 15 mm block with six 4 mm wide slots cut 10 mm deep into its top face, running across the 12 mm width, evenly spaced along the 60 mm length"],
  ["Limits", "Divided tray (wrong walls)", "A storage tray 120 × 80 × 25 mm, open on top, with 2 mm walls and floor, divided into three equal compartments along its length by two 2 mm thick internal walls running the full width and height"],
  ["Limits", "Pillow block", "A pillow block: a 70 × 30 × 8 mm base plate with two 6.5 mm holes 55 mm apart along its length, and a 36 mm diameter, 30 mm long round boss lying along the 30 mm direction on top, its axis 22 mm above the bottom, with a 22 mm bore through it"],
  ["Limits", "Vented cover", "A vented cover plate 80 × 50 × 3 mm with a row of eight 3 × 30 mm ventilation slots through it, 8 mm apart, centered on the plate, and four 3.4 mm mounting holes 5 mm from each edge"],
];

const STEP_INFO = {
  spec: ["Interpret request", "The LLM turns your prompt into a typed PartSpec"],
  validate: ["Validate spec", "Deterministic dimension and geometry checks"],
  repair: ["Repair spec", "The LLM fixes the spec using the errors above"],
  codegen: ["Plan build steps", "General route: the LLM writes the part as a feature tree, one CadQuery step at a time"],
  compile: ["Build & verify", "Run CadQuery, export STEP/STL, check measurements"],
  advise: ["Explain failure", "The LLM explains what went wrong and suggests prompts"],
};

/* ---------------- Viewer ---------------- */
const viewerEl = $("#viewer");
const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap; // PCF honours shadow.radius (per-preset softness); PCFSoft ignores it
viewerEl.appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 1e5);
camera.up.set(0, 0, 1); // CAD convention: Z up
camera.position.set(100, -100, 80);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.zoomToCursor = true;
const key = new THREE.DirectionalLight(0xffffff, 2);
key.castShadow = true;
key.shadow.mapSize.set(2048, 2048);
const rim = new THREE.DirectionalLight(0x9fb8ff, 0); // back light that outlines the silhouette
const head = new THREE.DirectionalLight(0xffffff, 0); // follows the camera (classic CAD shading)
const hemi = new THREE.HemisphereLight(0xffffff, 0x444444, 0); // sky/ground fill
scene.add(key, key.target, rim, rim.target, head, head.target, hemi);
// Invisible floor that only shows the part's shadow.
const ground = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShadowMaterial({ opacity: 0.35 }));
ground.receiveShadow = true;
scene.add(ground);

// Each preset changes light colour and angle, shadow length/softness/strength, the part's
// material and the viewer backdrop together, so they read as clearly different looks.
//   key/rim: [intensity, direction, colour]   hemi: [intensity, sky, ground]   head: camera light
//   shadow: [floor opacity, softness radius] (opacity 0 = no shadows)   part: [colour, roughness, metalness]
const LIGHTS = {
  studio:    { label: "Studio",    env: 0.55, exposure: 1.0,  key: [2.4, [-0.9, -1, 1.1], 0xffffff], rim: [0.8, [1, 1.4, 0.8], 0xdfe8ff], hemi: [0.15, 0xffffff, 0x30343a], head: 0,
               shadow: [0.6, 1.5], part: [0x9ea8b5, 0.4, 0.2], edges: 0.75, glow: "#1a1f27" },
  soft:      { label: "Soft",      env: 1.0,  exposure: 1.1,  key: [0.4, [0.2, -0.3, 1], 0xeef4ff], rim: [0], hemi: [1.6, 0xd6e6ff, 0x2a3140], head: 0,
               shadow: [0.3, 16], part: [0xdfe9f5, 0.95, 0], edges: 0.25, glow: "#202836" },
  dramatic:  { label: "Dramatic",  env: 0.06, exposure: 1.15, key: [7, [1.6, -0.5, 0.45], 0xfff0dc], rim: [5, [-1.2, 1.6, 0.7], 0x6f9bff], hemi: [0], head: 0,
               shadow: [0.85, 1], part: [0x98a1ac, 0.35, 0.35], edges: 0.5, glow: "#0b0c0f" },
  sunset:    { label: "Sunset",    env: 0.2,  exposure: 1.1,  key: [5, [-1.5, -0.9, 0.35], 0xff8f45], rim: [3, [1.3, 1.4, 0.6], 0x4f74ff], hemi: [0.5, 0xffb27a, 0x1b2340], head: 0,
               shadow: [0.65, 3], part: [0xdcd4c8, 0.5, 0.1], edges: 0.55, glow: "#2b1c17" },
  metal:     { label: "Metal",     env: 1.7,  exposure: 1.15, key: [2, [1, -1.5, 2.2], 0xffffff], rim: [2, [-1.5, 2, 1], 0xffffff], hemi: [0], head: 0,
               shadow: [0.4, 3], part: [0xb5bcc5, 0.12, 1], edges: 0.35, glow: "#1a2029" },
  clay:      { label: "Clay",      env: 0.5,  exposure: 1.05, key: [1.8, [-0.8, -1, 1.4], 0xfff1e0], rim: [0], hemi: [0.7, 0xfff4e8, 0x4a3328], head: 0,
               shadow: [0.55, 7], part: [0xc7856a, 0.95, 0], edges: 0.3, glow: "#241c18" },
  technical: { label: "Technical", env: 0,    exposure: 1.0,  key: [0], rim: [0], hemi: [1.1, 0xffffff, 0x8a929c], head: 1.9,
               shadow: [0, 0], part: [0xe8ecf1, 1, 0], edges: 1, glow: "#1c2128" },
};

let model = null, edges = null, grid = null, camTween = null, span = 100;
const opts = { edges: true, wire: false, grid: true, pan: false, light: LIGHTS[localStorage.getItem("ttc.light")] ? localStorage.getItem("ttc.light") : "studio", inspect: localStorage.getItem("ttc.inspect") !== "0" };

function applyLight() {
  const L = LIGHTS[opts.light] || LIGHTS.studio;
  scene.environmentIntensity = L.env;
  renderer.toneMappingExposure = L.exposure;
  const center = new THREE.Vector3(0, 0, model ? model.geometry.boundingBox.max.z / 2 : 0);
  for (const [light, [power = 0, dir = [0, 0, 1], color = 0xffffff]] of [[key, L.key], [rim, L.rim]]) {
    light.intensity = power;
    light.color.set(color);
    light.target.position.copy(center);
    light.position.copy(new THREE.Vector3(...dir).normalize().multiplyScalar(span * 3).add(center));
  }
  const [hp = 0, sky = 0xffffff, gnd = 0x444444] = L.hemi;
  hemi.intensity = hp; hemi.color.set(sky); hemi.groundColor.set(gnd);
  hemi.position.set(0, 0, 1); // Z-up sky
  head.intensity = L.head;
  // Low key lights cast long shadows: widen the shadow camera to cover them.
  const [shadowOpacity, softness] = L.shadow;
  const reach = span * (1.2 + 1.5 * (1 - Math.min(1, Math.abs(key.position.clone().sub(center).normalize().z) * 1.2)));
  const s = key.shadow.camera;
  s.left = s.bottom = -reach; s.right = s.top = reach; s.near = span * 0.5; s.far = span * 6;
  s.updateProjectionMatrix();
  key.shadow.radius = softness;
  key.shadow.bias = -0.0004; key.shadow.normalBias = span * 0.002;
  key.castShadow = shadowOpacity > 0 && L.key[0] > 0;
  ground.material.opacity = shadowOpacity;
  ground.visible = shadowOpacity > 0;
  ground.scale.setScalar(span * 10);
  if (model) {
    const [color, rough, metal] = L.part;
    model.material.color.set(color);
    Object.assign(model.material, { roughness: rough, metalness: metal });
    edges.material.opacity = L.edges;
  }
  document.querySelector(".viewer-wrap").style.setProperty("--viewer-glow", L.glow);
  markLight(opts.light);
}

function resize() {
  const { clientWidth: w, clientHeight: h } = viewerEl;
  renderer.setSize(w, h); // also sets the canvas CSS size; without it a 2x display shows the canvas at double size
  camera.aspect = w / h || 1;
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(viewerEl);

renderer.setAnimationLoop((t) => {
  // Display scale can change mid-session (window moved to another monitor, browser zoom): keep both canvases sharp.
  const pr = Math.min(devicePixelRatio, 2);
  if (pr !== renderer.getPixelRatio()) {
    renderer.setPixelRatio(pr);
    gRenderer.setPixelRatio(pr);
    gRenderer.setSize(GLOBE_PX, GLOBE_PX);
    resize();
  }
  if (camTween) {
    const k = Math.min(1, (t - camTween.t0) / 350), e = 1 - (1 - k) ** 3;
    camera.position.lerpVectors(camTween.from, camTween.to, e);
    if (k === 1) camTween = null;
  }
  controls.update();
  if (head.intensity) { head.position.copy(camera.position); head.target.position.copy(controls.target); }
  renderer.render(scene, camera);
  if (!$("#navpad").classList.contains("collapsed") && model) renderGlobe();
});

function clearModel() {
  clearFace(true);
  for (const o of [model, edges, grid]) if (o) { scene.remove(o); o.geometry?.dispose(); }
  model = edges = grid = faceData = null;
  $("#t-inspect").disabled = true;
}

// Prefer the per-face mesh (real CAD faces, pickable); fall back to the STL for older runs.
async function loadModel(files) {
  // Runs recorded before the server reported `faces` may still have the file next to the STL.
  const facesUrl = files.faces || files.stl?.replace(/\.stl$/, ".faces.json");
  if (facesUrl) {
    try {
      const res = await fetch(facesUrl);
      if (res.ok) {
        const d = await res.json();
        const geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.Float32BufferAttribute(d.positions, 3));
        geo.setIndex(d.indices);
        geo.computeVertexNormals(); // vertices aren't shared across faces: smooth within a face, sharp between
        const triFace = new Uint32Array(d.indices.length / 3);
        d.ranges.forEach(([s, n], i) => triFace.fill(i, s, s + n));
        return showGeometry(geo, geo.clone(), { ...d, triFace });
      }
    } catch { /* fall through to STL */ }
  }
  const geo = await new STLLoader().loadAsync(files.stl);
  // STL normals are per facet: smooth across curved faces, keep edges sharper than 30° crisp.
  return showGeometry(toCreasedNormals(geo, THREE.MathUtils.degToRad(30)), geo, null);
}

function showGeometry(geo, edgeSrc, faces) {
  clearModel();
  geo.computeBoundingBox();
  const bb = geo.boundingBox.clone(), c = bb.getCenter(new THREE.Vector3());
  modelOffset.set(-c.x, -c.y, -bb.min.z); // centered, resting on the grid
  geo.translate(modelOffset.x, modelOffset.y, modelOffset.z);
  edgeSrc.translate(modelOffset.x, modelOffset.y, modelOffset.z);
  geo.computeBoundingBox();
  model = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: 0xb9c3d1, metalness: 0.15, roughness: 0.5, polygonOffset: true, polygonOffsetFactor: 1 }));
  edges = new THREE.LineSegments(new THREE.EdgesGeometry(edgeSrc, 25), new THREE.LineBasicMaterial({ color: 0x0b0d10, transparent: true, opacity: 0.7 }));
  edgeSrc.dispose();
  const size = bb.getSize(new THREE.Vector3());
  span = Math.max(size.x, size.y, size.z);
  model.castShadow = model.receiveShadow = true;
  const step = 10 ** Math.floor(Math.log10(span / 2));
  const gsize = Math.ceil((span * 3) / step) * step;
  grid = new THREE.GridHelper(gsize, Math.round(gsize / step), 0x3a4250, 0x232831);
  grid.rotation.x = Math.PI / 2;
  grid.position.z = span * 1e-3; // above the shadow floor
  scene.add(model, edges, grid);
  faceData = faces;
  $("#t-inspect").disabled = !faces;
  $("#t-inspect").title = faces ? "Inspect faces on hover (H)" : "Face data isn't available for this run. Generate again to inspect faces.";
  applyOpts();
  applyLight();
  setView("iso", false);
}

/* ---------------- Face inspector ---------------- */
let faceData = null, hoverFace = -1, pinnedFace = -1;
const modelOffset = new THREE.Vector3();
const raycaster = new THREE.Raycaster(), ndc = new THREE.Vector2();
const hlMat = (color, opacity) => new THREE.MeshBasicMaterial({ color, transparent: true, opacity, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
const hoverMesh = new THREE.Mesh(new THREE.BufferGeometry(), hlMat(0x5b8cff, 0.45));
const pinMesh = new THREE.Mesh(new THREE.BufferGeometry(), hlMat(0xf5b84a, 0.5));
hoverMesh.visible = pinMesh.visible = false;
hoverMesh.renderOrder = pinMesh.renderOrder = 2;
scene.add(hoverMesh, pinMesh);

// Highlight one face by drawing a range of the model's own buffers (no copying).
function showFaceMesh(mesh, id) {
  if (id < 0 || !model) { mesh.visible = false; return; }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", model.geometry.attributes.position);
  g.setIndex(model.geometry.index);
  const [s, n] = faceData.ranges[id];
  g.setDrawRange(s * 3, n * 3);
  mesh.geometry = g;
  mesh.visible = true;
}

function pickFace(e) {
  const r = renderer.domElement.getBoundingClientRect();
  ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  raycaster.setFromCamera(ndc, camera);
  const hit = raycaster.intersectObject(model, false)[0];
  return hit ? faceData.triFace[hit.faceIndex] : -1;
}

const n3 = (v) => v.map((x) => fmt(x, 3));
function dirLabel(v) {
  const axes = ["X", "Y", "Z"], i = v.findIndex((x) => Math.abs(Math.abs(x) - 1) < 1e-3);
  return i >= 0 ? `${v[i] > 0 ? "+" : "−"}${axes[i]}` : `(${n3(v).join(", ")})`;
}
const axisLabel = (v) => dirLabel(v).replace(/^[+−]/, "");
const TYPE_NAME = { plane: "Plane", cylinder: "Cylinder", cone: "Cone", sphere: "Sphere", torus: "Torus", bspline: "Freeform (B-spline)", bezier: "Freeform (Bézier)", revolution: "Surface of revolution", extrusion: "Extruded surface", offset: "Offset surface" };

function faceCardHTML(id, pinned) {
  const f = faceData.faces[id], rows = [];
  if (f.type === "plane") {
    rows.push(["Normal", dirLabel(f.normal)]);
    const axis = f.normal.findIndex((x) => Math.abs(Math.abs(x) - 1) < 1e-3);
    if (axis >= 0) rows.push([`${"XYZ"[axis]} position`, `${fmt(f.center[axis])} mm`]);
  }
  if (f.radius != null) rows.push(["Diameter", `Ø ${fmt(f.radius * 2, 3)} mm`], ["Radius", `${fmt(f.radius, 3)} mm`]);
  if (f.half_angle_deg != null) rows.push(["Half angle", `${fmt(f.half_angle_deg)}°`]);
  if (f.major_radius != null) rows.push(["Major radius", `${fmt(f.major_radius, 3)} mm`], ["Minor radius", `${fmt(f.minor_radius, 3)} mm`]);
  if (f.axis) rows.push(["Axis", axisLabel(f.axis)]);
  rows.push(["Area", `${num(f.area)} mm²`], ["Center", `(${n3(f.center).join(", ")})`]);
  return `<div class="fc-head"><span class="fc-type t-${esc(f.type)}">${esc(TYPE_NAME[f.type] || f.type)}</span><span class="fc-id">Face ${id + 1} of ${faceData.faces.length}</span></div>
    <dl class="kv">${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
    <div class="fc-foot">${current?.built
      ? (pinned ? "Selected · describe the change in the prompt · Esc clears" : "Click to select and modify this face")
      : (pinned ? "Pinned · click empty space or Esc to clear" : "Click to pin")}</div>`;
}

// A face in words, in the part's own coordinates: `label` for the chip, `desc` for the LLM.
const SIDE = { "+Z": "Top", "−Z": "Bottom", "+X": "Right", "−X": "Left", "+Y": "Back", "−Y": "Front" };
function faceText(id) {
  const f = faceData.faces[id], at = `centered at (${n3(f.center).join(", ")}) mm, area ${num(f.area)} mm²`;
  if (f.type === "plane") {
    const dir = dirLabel(f.normal), axis = f.normal.findIndex((x) => Math.abs(Math.abs(x) - 1) < 1e-3);
    if (axis < 0) return { label: `Angled flat face`, desc: `a flat face with normal ${dir}, ${at}` };
    const bb = model.geometry.boundingBox, c = f.center[axis], k = "xyz"[axis];
    const outer = Math.abs(c - ((f.normal[axis] > 0 ? bb.max[k] : bb.min[k]) - modelOffset[k])) < 1e-3 * span;
    const pos = `${"XYZ"[axis]} = ${fmt(c)} mm`;
    return outer
      ? { label: `${SIDE[dir]} face (${dir})`, desc: `the part's outer ${SIDE[dir].toLowerCase()} face (on_face "${dir.replace("−", "-")}"), flat, at ${pos}, ${at}` }
      : { label: `Flat face facing ${dir} · ${pos}`, desc: `an inner flat face facing ${dir} at ${pos} (not the outer ${SIDE[dir].toLowerCase()} face), ${at}` };
  }
  const name = (TYPE_NAME[f.type] || f.type).toLowerCase(), axis = f.axis ? `, axis ${axisLabel(f.axis)}` : "";
  const size = f.radius != null ? ` Ø ${fmt(f.radius * 2, 3)} mm` : f.major_radius != null ? ` R ${fmt(f.major_radius, 3)}/${fmt(f.minor_radius, 3)} mm` : "";
  return { label: `${name[0].toUpperCase()}${name.slice(1)}${size}${axis}`, desc: `a ${name} face${size}${axis}, ${at}` };
}

// The pinned face rides along with the next refinement; only a built part can be refined.
const selFace = () => (pinnedFace >= 0 && current?.built && current.status !== "run" ? { id: pinnedFace, ...faceText(pinnedFace) } : null);
function syncFaceChip() {
  const f = selFace(), chip = $("#face-chip");
  chip.classList.toggle("hidden", !f);
  $("#prompt-form").classList.toggle("has-face", !!f);
  if (f) chip.innerHTML = `<span class="sw" aria-hidden="true"></span><span class="txt">${esc(f.label)}<small>Your change applies to this face</small></span><button type="button" data-unpin title="Clear selection (Esc)" aria-label="Clear face selection">✕</button>`;
  if (current?.built) $("#prompt").placeholder = f
    ? "e.g. add a 6 mm hole in the middle of this face, or chamfer its edges 1 mm"
    : "e.g. make it 5 mm thicker, add a 4 mm hole in each corner — or click a face to change just that face";
}

function placeCard(e) {
  const card = $("#face-card"), wrap = viewerEl.getBoundingClientRect();
  let x = e.clientX - wrap.left + 16, y = e.clientY - wrap.top + 16;
  if (x + card.offsetWidth > wrap.width - 8) x = e.clientX - wrap.left - card.offsetWidth - 16;
  if (y + card.offsetHeight > wrap.height - 8) y = e.clientY - wrap.top - card.offsetHeight - 16;
  card.style.transform = `translate(${Math.max(8, x)}px, ${Math.max(8, y)}px)`;
}

function setHover(id, e) {
  if (id !== hoverFace) {
    hoverFace = id;
    showFaceMesh(hoverMesh, id === pinnedFace ? -1 : id);
  }
  const card = $("#face-card"), shown = id >= 0 ? id : pinnedFace;
  card.classList.toggle("hidden", shown < 0);
  if (shown >= 0) {
    card.innerHTML = faceCardHTML(shown, shown === pinnedFace);
    card.classList.toggle("pinned", shown === pinnedFace);
    if (id >= 0 || !card.dataset.placed) placeCard(e);
    card.dataset.placed = "1";
  }
  renderer.domElement.style.cursor = id >= 0 ? "pointer" : opts.pan ? "move" : "grab";
}

function clearFace(all) {
  hoverFace = -1; hoverMesh.visible = false;
  if (all) { pinnedFace = -1; pinMesh.visible = false; }
  const card = $("#face-card");
  if (pinnedFace < 0) { card.classList.add("hidden"); delete card.dataset.placed; }
  else card.innerHTML = faceCardHTML(pinnedFace, true);
  syncFaceChip();
}

let pickRaf = 0, downAt = null;
const canvas = renderer.domElement;
canvas.addEventListener("pointermove", (e) => {
  if (!opts.inspect || !faceData || e.pointerType !== "mouse") return;
  if (e.buttons) { if (hoverFace >= 0) clearFace(false); return; } // dragging the view
  cancelAnimationFrame(pickRaf);
  pickRaf = requestAnimationFrame(() => setHover(pickFace(e), e));
});
canvas.addEventListener("pointerleave", () => { cancelAnimationFrame(pickRaf); if (hoverFace >= 0) clearFace(false); });
canvas.addEventListener("pointerdown", (e) => { downAt = [e.clientX, e.clientY]; });
canvas.addEventListener("pointerup", (e) => {
  if (!opts.inspect || !faceData || !downAt || e.button !== 0) return;
  const moved = Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 4; // a drag, not a click
  downAt = null;
  if (moved) return;
  const id = pickFace(e);
  pinnedFace = id === pinnedFace ? -1 : id;
  showFaceMesh(pinMesh, pinnedFace);
  hoverFace = -2; // force refresh
  if (pinnedFace < 0) clearFace(false);
  setHover(id === pinnedFace ? id : -1, e);
  syncFaceChip();
  if (selFace()) { setPanel("left", false); $("#prompt").focus(); } // straight to typing the change
});

function applyOpts() {
  // Pan mode swaps left-drag to pan (right-drag / Shift+drag always pan).
  controls.mouseButtons.LEFT = opts.pan ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE;
  controls.touches.ONE = opts.pan ? THREE.TOUCH.PAN : THREE.TOUCH.ROTATE;
  $("#t-pan").classList.toggle("on", opts.pan);
  $("#t-rotate").classList.toggle("on", !opts.pan);
  $("#t-pan").setAttribute("aria-checked", String(opts.pan));
  $("#t-rotate").setAttribute("aria-checked", String(!opts.pan));
  $("#nav-mode").textContent = opts.pan ? "Pan" : "Rotate";
  $("#nav-mode-icon").innerHTML = $(opts.pan ? "#t-pan svg" : "#t-rotate svg").innerHTML;
  $("#navhint").innerHTML = opts.pan
    ? "Drag the globe or the part to <b>pan</b><br>Click an axis to snap · scroll zooms"
    : "Drag the globe or the part to <b>rotate</b><br>Click an axis to snap · scroll zooms";
  $("#globe").classList.toggle("pan", opts.pan);
  renderer.domElement.style.cursor = opts.pan ? "move" : "grab";
  if (!model) return;
  edges.visible = opts.edges && !opts.wire;
  model.material.wireframe = opts.wire;
  grid.visible = opts.grid;
  for (const k of ["edges", "wire", "grid"]) {
    $(`#t-${k}`).classList.toggle("on", opts[k]);
    $(`#t-${k}`).setAttribute("aria-pressed", String(opts[k]));
  }
  // Wireframe draws every edge itself, so the Edges toggle has no effect while it is on.
  $("#t-edges").classList.toggle("muted-on", opts.wire);
  $("#t-edges").title = opts.wire ? "Edges are part of the wireframe; turn Wire off to use this (E)" : "Show the part's edges (E)";
  $("#t-inspect").classList.toggle("on", opts.inspect && !!faceData);
  $("#t-inspect").setAttribute("aria-pressed", String(opts.inspect));
}

const VIEWS = { iso: [1, -1, 0.8], top: [0, -1e-3, 1], front: [0, -1, 0], right: [1, 0, 0] };
const FILL = 0.72; // fraction of the viewer the part's on-screen outline spans (leaves room for overlays)
// Frame the part from a direction: center its projected outline on screen and fit it on both axes.
// Projects real vertices (not the bounding box, whose corners overshoot round parts), iterating
// because perspective makes the outline shift as the camera moves.
function frame(dir) {
  const pos = model.geometry.attributes.position, stride = Math.max(1, Math.floor(pos.count / 20000));
  const pts = [];
  for (let i = 0; i < pos.count; i += stride) pts.push(new THREE.Vector3().fromBufferAttribute(pos, i));
  const sphere = model.geometry.boundingSphere ?? (model.geometry.computeBoundingSphere(), model.geometry.boundingSphere);
  const cam = camera.clone(), target = sphere.center.clone(), v = new THREE.Vector3();
  const right = new THREE.Vector3(), up = new THREE.Vector3();
  const tanV = Math.tan(THREE.MathUtils.degToRad(cam.fov / 2));
  let dist = sphere.radius / Math.min(tanV, tanV * cam.aspect);
  for (let it = 0; it < 5; it++) {
    cam.near = dist / 100; cam.far = dist * 100; cam.updateProjectionMatrix();
    cam.position.copy(dir).multiplyScalar(dist).add(target);
    cam.lookAt(target); cam.updateMatrixWorld();
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const p of pts) { v.copy(p).project(cam); x0 = Math.min(x0, v.x); x1 = Math.max(x1, v.x); y0 = Math.min(y0, v.y); y1 = Math.max(y1, v.y); }
    const halfH = dist * tanV, halfW = halfH * cam.aspect;
    right.setFromMatrixColumn(cam.matrixWorld, 0); up.setFromMatrixColumn(cam.matrixWorld, 1);
    target.addScaledVector(right, ((x0 + x1) / 2) * halfW).addScaledVector(up, ((y0 + y1) / 2) * halfH);
    dist *= Math.max((x1 - x0) / 2, (y1 - y0) / 2) / FILL;
  }
  return { target, position: dir.clone().multiplyScalar(dist).add(target), dist };
}

function setView(name, animate = true) {
  if (!model) return;
  if (typeof name === "string") markView(name);
  // "fit" keeps the current viewing direction and re-centers/re-frames the part.
  const dir = name === "fit" ? camera.position.clone().sub(controls.target) : new THREE.Vector3(...(Array.isArray(name) ? name : VIEWS[name]));
  const { target, position, dist } = frame(dir.normalize());
  controls.target.copy(target);
  camera.near = dist / 100; camera.far = dist * 100; camera.updateProjectionMatrix();
  if (animate) camTween = { from: camera.position.clone(), to: position, t0: performance.now() };
  else camera.position.copy(position);
}

/* Time and token usage per request. Prices come from the model menu's options (US$ per 1M tokens). */
const fmtTok = (n) => (n >= 1e4 ? `${(n / 1e3).toFixed(0)}k` : n >= 1e3 ? `${(n / 1e3).toFixed(1)}k` : String(n));
const fmtSecs = (ms) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${ms}ms`);
function costUSD(model, tok) {
  const o = [...$("#model").options].find((x) => x.value === model);
  const [pin, pout] = (o?.dataset.price || "").split("/").map((x) => parseFloat(x.replace(/[^0-9.]/g, "")));
  return o && tok ? (tok.in * pin + tok.out * pout) / 1e6 : null;
}
// Small amounts read better in cents: 0.0088 -> "0.88¢", 0.034 -> "3.4¢", 1.25 -> "$1.25".
const fmtUSD = (c) => (c == null ? "" : c >= 1 ? `≈$${c.toFixed(2)}` : `≈${(c * 100).toFixed(c * 100 < 1 ? 2 : 1)}¢`);
// A finished run's totals come from its done/error event; a live run sums its finished steps.
function runUsage(run) {
  const end = run.events.find((e) => (e.type === "done" || e.type === "error") && e.usage);
  if (end) return { tok: end.usage, ms: end.elapsed_ms };
  const tok = { in: 0, out: 0 };
  for (const e of run.events) if (e.tokens) { tok.in += e.tokens.in; tok.out += e.tokens.out; }
  return { tok, ms: null };
}
function showUsage(run) {
  const { tok } = runUsage(run), n = tok.in + tok.out;
  $("#usage").innerHTML = n ? `${fmtTok(n)}<span class="sep">·</span>${fmtUSD(costUSD(run.model, tok))}` : "";
}
// Result footer: time, tokens (with the input/output split as a bar) and estimated cost.
function usageLine(run) {
  const { tok, ms } = runUsage(run), n = tok.in + tok.out;
  if (!n && ms == null) return "";
  const pin = n ? Math.max(2, Math.round((tok.in / n) * 100)) : 0;
  const tile = (k, v, sub) => `<div class="stat"><div class="k">${k}</div><div class="v">${v}</div><div class="sub">${sub}</div></div>`;
  return `<div class="usage-strip" title="Totals for this request, including retries">
    ${tile("Time", ms != null ? `${(ms / 1000).toFixed(1)}<small>s</small>` : "—", "end to end")}
    ${tile("Tokens", n ? n.toLocaleString() : "—", n ? `<span class="bar"><i style="width:${pin}%"></i></span><span class="split"><span class="in">${fmtTok(tok.in)} in</span><span class="out">${fmtTok(tok.out)} out</span></span>` : "")}
    ${tile("Cost", n ? fmtUSD(costUSD(run.model, tok)) : "—", esc(run.model))}
  </div>`;
}

/* Model picker: a menu built from the hidden #model <select>, which stays the single source of truth. */
const costMeter = (n) => `<span class="cost" title="Relative cost">${[1, 2, 3].map((k) => `<i class="${k <= n ? "on" : ""}">$</i>`).join("")}</span>`;
const priceLine = (p) => {
  const [inp, out] = String(p || "").split("/").map((x) => x.trim());
  return `<span class="pr">Input <b>${esc(inp)}</b> · Output <b>${esc(out)}</b> <span class="per">per 1M tokens</span></span>`;
};
function renderModelPicker() {
  const sel = $("#model");
  $("#ms-menu").innerHTML = [...sel.querySelectorAll("optgroup")].map((g) => `<div class="ms-group">${esc(g.label)}</div>` +
    [...g.children].map((o) => `<button type="button" class="ms-item" role="menuitemradio" aria-checked="${o.value === sel.value}" data-model="${esc(o.value)}">
      <span class="ck" aria-hidden="true">✓</span><span class="nm">${esc(o.textContent)}</span>${costMeter(+o.dataset.cost)}
      <span class="ds">${esc(o.dataset.desc)}</span>${priceLine(o.dataset.price)}</button>`).join("")).join("")
    + `<div class="ms-foot">Input = what the app sends the model; output = what the model writes back. A part that builds first try uses about 9k tokens (≈1¢ on gpt-5.4-mini); each retry adds more. Every run shows its own count.</div>`;
  const cur = sel.selectedOptions[0];
  $("#ms-cur").innerHTML = `${esc(cur.textContent)}${costMeter(+cur.dataset.cost)}`;
}
const setModel = (v) => { $("#model").value = v; renderModelPicker(); };
$("#ms-menu").addEventListener("click", (e) => {
  const b = e.target.closest("[data-model]");
  if (!b) return;
  setModel(b.dataset.model);
  $("#modelpick").open = false;
  $("#modelpick summary").focus();
});
renderModelPicker();

document.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => { setView(b.dataset.view); $("#viewsel").open = false; }));
// The picker's button shows the last view chosen (menu or I/T/F/R keys).
function markView(name) {
  const b = document.querySelector(`.tmenu-list [data-view="${name}"]`);
  if (!b) return;
  $("#view-cur").innerHTML = b.querySelector("svg").outerHTML + b.querySelector("span").outerHTML;
  document.querySelectorAll(".tmenu-list [data-view]").forEach((x) => x.classList.toggle("on", x === b));
}
$("#t-edges").onclick = () => { opts.edges = !opts.edges; applyOpts(); };
$("#t-wire").onclick = () => { opts.wire = !opts.wire; applyOpts(); };
$("#t-grid").onclick = () => { opts.grid = !opts.grid; applyOpts(); };
$("#t-inspect").onclick = () => {
  opts.inspect = !opts.inspect;
  localStorage.setItem("ttc.inspect", opts.inspect ? "1" : "0");
  if (!opts.inspect) clearFace(true);
  applyOpts();
};
function setLight(name) {
  opts.light = name;
  localStorage.setItem("ttc.light", name);
  applyLight();
}
// The lighting button shows the current preset; the menu marks it.
function markLight(name) {
  const b = document.querySelector(`.tmenu-list [data-light="${name}"]`);
  if (!b) return;
  $("#light-cur").innerHTML = b.querySelector("svg").outerHTML + `<span class="lbl">${esc(LIGHTS[name].label)}</span>`;
  document.querySelectorAll(".tmenu-list [data-light]").forEach((x) => {
    x.classList.toggle("on", x === b);
    x.setAttribute("aria-checked", String(x === b));
  });
}
document.querySelectorAll("[data-light]").forEach((b) => b.addEventListener("click", () => { setLight(b.dataset.light); $("#lightsel").open = false; }));
markLight(opts.light);
$("#t-rotate").onclick = () => { opts.pan = false; applyOpts(); };

/* Nav pad: each arrow applies a small step per frame while held. */
const _q = new THREE.Quaternion().setFromUnitVectors(camera.up, new THREE.Vector3(0, 1, 0));
const _qi = _q.clone().invert(), _sph = new THREE.Spherical(), _v = new THREE.Vector3();
function orbit(dTheta, dPhi) {
  _v.copy(camera.position).sub(controls.target).applyQuaternion(_q);
  _sph.setFromVector3(_v);
  _sph.theta += dTheta;
  _sph.phi = THREE.MathUtils.clamp(_sph.phi + dPhi, 0.01, Math.PI - 0.01);
  camera.position.copy(controls.target).add(_v.setFromSpherical(_sph).applyQuaternion(_qi));
}
function pan(dx, dy) { // dx, dy: fraction of the view height the part moves on screen
  const h = 2 * camera.position.distanceTo(controls.target) * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  camera.updateMatrix();
  const move = new THREE.Vector3().setFromMatrixColumn(camera.matrix, 0).multiplyScalar(-dx * h)
    .add(new THREE.Vector3().setFromMatrixColumn(camera.matrix, 1).multiplyScalar(-dy * h));
  camera.position.add(move); controls.target.add(move);
}
function zoom(f) { camera.position.sub(controls.target).multiplyScalar(f).add(controls.target); }
const DIRS = { left: [-1, 0], right: [1, 0], up: [0, 1], down: [0, -1] };
function nudge(dir, usePan = opts.pan, scale = 1) {
  if (!model) return;
  camTween = null;
  if (dir === "in" || dir === "out") return zoom(dir === "in" ? 1 - 0.03 * scale : 1 + 0.03 * scale);
  const [x, y] = DIRS[dir];
  if (usePan) pan(0.012 * x * scale, 0.012 * y * scale);
  else orbit(-0.035 * x * scale, 0.035 * y * scale); // arrow = direction the near face moves
}
/* Orientation globe: mirrors the camera; drag to rotate (or pan), click an axis dot to snap. */
const GLOBE_PX = 132;
const gRenderer = new THREE.WebGLRenderer({ canvas: $("#globe"), antialias: true, alpha: true });
gRenderer.setPixelRatio(Math.min(devicePixelRatio, 2));
gRenderer.setSize(GLOBE_PX, GLOBE_PX);
const gScene = new THREE.Scene(), gCam = new THREE.PerspectiveCamera(28, 1, 0.1, 20);
const GLOBE_DIST = 5.4;
{
  // Latitude/longitude lines every 30°; the equator (XY plane) is brighter.
  const pts = [], eq = [], seg = 64;
  const ring = (out, f) => { for (let i = 0; i < seg; i++) out.push(f(i / seg * Math.PI * 2), f((i + 1) / seg * Math.PI * 2)); };
  for (let lon = 0; lon < 180; lon += 30) {
    const a = THREE.MathUtils.degToRad(lon);
    ring(pts, (t) => new THREE.Vector3(Math.cos(t) * Math.cos(a), Math.cos(t) * Math.sin(a), Math.sin(t)));
  }
  for (const lat of [-60, -30, 30, 60]) {
    const z = Math.sin(THREE.MathUtils.degToRad(lat)), r = Math.cos(THREE.MathUtils.degToRad(lat));
    ring(pts, (t) => new THREE.Vector3(r * Math.cos(t), r * Math.sin(t), z));
  }
  ring(eq, (t) => new THREE.Vector3(Math.cos(t), Math.sin(t), 0));
  const lines = new THREE.BufferGeometry().setFromPoints(pts), eqLine = new THREE.BufferGeometry().setFromPoints(eq);
  // Back half drawn faint first; a depth-only sphere then hides it from the bright front pass.
  const back = new THREE.LineSegments(lines, new THREE.LineBasicMaterial({ color: 0x5b6575, transparent: true, opacity: 0.16, depthTest: false }));
  const occluder = new THREE.Mesh(new THREE.SphereGeometry(0.985, 48, 32), new THREE.MeshBasicMaterial({ colorWrite: false }));
  const front = new THREE.LineSegments(lines, new THREE.LineBasicMaterial({ color: 0x8b94a3, transparent: true, opacity: 0.55 }));
  const equator = new THREE.LineSegments(eqLine, new THREE.LineBasicMaterial({ color: 0x5b8cff, transparent: true, opacity: 0.8 }));
  back.renderOrder = 0; occluder.renderOrder = 1; front.renderOrder = equator.renderOrder = 2;
  gScene.add(back, occluder, front, equator);
}
const AXES = [["X", [1, 0, 0], "#ff6b6b"], ["Y", [0, 1, 0], "#3ecf8e"], ["Z", [0, 0, 1], "#5b8cff"]];
const globeDots = [];
function dotTexture(color, letter) {
  const c = document.createElement("canvas"); c.width = c.height = 64;
  const g = c.getContext("2d");
  g.beginPath(); g.arc(32, 32, 28, 0, Math.PI * 2);
  if (letter) { g.fillStyle = color; g.fill(); g.fillStyle = "#0d0f12"; g.font = "bold 34px -apple-system, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(letter, 32, 34); }
  else { g.fillStyle = color + "55"; g.fill(); g.lineWidth = 5; g.strokeStyle = color; g.stroke(); }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}
for (const [name, v, color] of AXES) {
  for (const sign of [1, -1]) {
    const dir = new THREE.Vector3(...v).multiplyScalar(sign);
    const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: dotTexture(color, sign > 0 ? name : ""), depthTest: false, transparent: true }));
    s.position.copy(dir).multiplyScalar(1.12);
    s.scale.setScalar(sign > 0 ? 0.42 : 0.3);
    s.renderOrder = 3;
    // ±Z views get a hair of tilt so the Z-up orbit controls stay well defined.
    s.userData = { dir, view: name === "Z" ? [0, -sign * 1e-3, sign] : dir.toArray(), label: `${sign > 0 ? "+" : "−"}${name}`, base: s.scale.x };
    globeDots.push(s); gScene.add(s);
  }
  const axis = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(...v).multiplyScalar(0.92)]), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.9 }));
  axis.renderOrder = 2; gScene.add(axis);
}
let globeHover = null, globeDrag = null;
function renderGlobe() {
  gCam.quaternion.copy(camera.quaternion);
  gCam.position.set(0, 0, GLOBE_DIST).applyQuaternion(camera.quaternion);
  const toCam = gCam.position.clone().normalize();
  for (const s of globeDots) {
    const facing = s.userData.dir.dot(toCam); // dots behind the globe fade out
    s.material.opacity = 0.3 + 0.7 * Math.max(0, facing + 0.25);
    s.scale.setScalar(s.userData.base * (s === globeHover ? 1.25 : 1));
  }
  gRenderer.render(gScene, gCam);
}
function globeHit(e) {
  const r = $("#globe").getBoundingClientRect();
  ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  raycaster.setFromCamera(ndc, gCam);
  const hits = raycaster.intersectObjects(globeDots, false);
  // Prefer the dot nearest the viewer (front dots win over ones peeking from behind).
  hits.sort((a, b) => b.object.userData.dir.dot(gCam.position) - a.object.userData.dir.dot(gCam.position));
  return hits[0]?.object ?? null;
}
const globeEl = $("#globe");
globeEl.addEventListener("pointerdown", (e) => {
  if (!model) return;
  e.preventDefault();
  globeEl.setPointerCapture(e.pointerId);
  globeDrag = { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, moved: false };
  camTween = null;
});
globeEl.addEventListener("pointermove", (e) => {
  if (!globeDrag) {
    const hit = globeHit(e);
    globeHover = hit;
    globeEl.classList.toggle("snap", !!hit);
    globeEl.title = hit ? `View from ${hit.userData.label}` : "";
    return;
  }
  const dx = e.clientX - globeDrag.x, dy = e.clientY - globeDrag.y;
  globeDrag.x = e.clientX; globeDrag.y = e.clientY;
  if (Math.hypot(e.clientX - globeDrag.x0, e.clientY - globeDrag.y0) > 3) { globeDrag.moved = true; globeEl.classList.add("dragging"); }
  if (!globeDrag.moved) return;
  // Same feel as dragging the part: the globe's surface follows the pointer.
  if (opts.pan) pan(dx / GLOBE_PX * 0.6, -dy / GLOBE_PX * 0.6);
  else orbit(-Math.PI * dx / GLOBE_PX, -Math.PI * dy / GLOBE_PX);
});
const endGlobeDrag = (e) => {
  if (!globeDrag) return;
  const wasClick = !globeDrag.moved;
  globeDrag = null;
  globeEl.classList.remove("dragging");
  if (wasClick && e.type === "pointerup") { const hit = globeHit(e); if (hit) setView(hit.userData.view); }
};
globeEl.addEventListener("pointerup", endGlobeDrag);
globeEl.addEventListener("pointercancel", endGlobeDrag);
globeEl.addEventListener("pointerleave", () => { if (!globeDrag) { globeHover = null; globeEl.classList.remove("snap"); } });
globeEl.addEventListener("dblclick", () => setView("fit"));

const NAV_KEY = "ttc.navOpen";
function setNavOpen(open) {
  $("#navpad").classList.toggle("collapsed", !open);
  $("#nav-toggle").setAttribute("aria-expanded", String(open));
  $("#nav-toggle").title = `${open ? "Hide" : "Show"} rotate / pan controls (N)`;
  localStorage.setItem(NAV_KEY, open ? "1" : "0");
}
$("#nav-toggle").onclick = () => { setNavOpen($("#navpad").classList.contains("collapsed")); localStorage.setItem(NAV_KEY + ".seen", "1"); };
// Auto-collapse shortly after the pointer leaves; re-entering cancels it, holding a button defers it.
const NAV_LEAVE_MS = 300;
let navLeaveTimer = null;
function scheduleNavCollapse() {
  clearTimeout(navLeaveTimer);
  navLeaveTimer = setTimeout(() => (held || globeDrag ? scheduleNavCollapse() : setNavOpen(false)), NAV_LEAVE_MS);
}
$("#navpad").addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") scheduleNavCollapse(); });
$("#navpad").addEventListener("pointerenter", () => clearTimeout(navLeaveTimer));
let held = null;
function hold(btn) {
  release();
  if (btn.dataset.nav === "fit") return setView("fit");
  btn.classList.add("held");
  const dir = btn.dataset.nav, t0 = performance.now();
  // First press is a visible step; holding then accelerates into continuous motion.
  nudge(dir, opts.pan, 3);
  const tick = (t) => { if (held?.btn !== btn) return; if (t - t0 > 250) nudge(dir, opts.pan, Math.min(1.5, (t - t0) / 600)); held.raf = requestAnimationFrame(tick); };
  held = { btn, raf: requestAnimationFrame(tick) };
}
function release() { if (!held) return; cancelAnimationFrame(held.raf); held.btn.classList.remove("held"); held = null; }
document.querySelectorAll("[data-nav]").forEach((b) => {
  b.addEventListener("pointerdown", (e) => { e.preventDefault(); b.setPointerCapture(e.pointerId); hold(b); });
  b.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); b.dataset.nav === "fit" ? setView("fit") : nudge(b.dataset.nav, opts.pan, 3); } });
});
["pointerup", "pointercancel", "blur"].forEach((t) => window.addEventListener(t, release));
$("#t-pan").onclick = () => { opts.pan = true; applyOpts(); };

/* ---------------- Rendering helpers ---------------- */
function highlightPy(src) {
  const re = /(#[^\n]*)|("""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|\b(\d+\.?\d*(?:e[-+]?\d+)?)\b|\b(def|return|import|from|as|for|in|if|else|elif|while|with|class|lambda|and|or|not|None|True|False|try|except|raise|pass|is)\b|\b([A-Za-z_]\w*)(?=\()/g;
  let out = "", last = 0, m;
  while ((m = re.exec(src))) {
    out += esc(src.slice(last, m.index));
    const cls = m[1] ? "c" : m[2] ? "s" : m[3] ? "n" : m[4] ? "k" : "f";
    out += `<span class="${cls}">${esc(m[0])}</span>`;
    last = re.lastIndex;
  }
  return out + esc(src.slice(last));
}

const compact = (v) => {
  if (v == null) return "—";
  if (Array.isArray(v)) return v.length && typeof v[0] === "object" ? `${v.length} pts` : `[${v.map(compact).join(", ")}]`;
  if (typeof v === "object") return Object.entries(v).filter(([k]) => k !== "id").map(([k, x]) => (k === "type" ? x : `${k} ${compact(x)}`)).join(", ");
  return typeof v === "number" ? fmt(v, 3) : String(v);
};
// hideZero: the base schema carries every shape's fields; unused ones are 0.
const params = (o, hideZero) => Object.entries(o || {}).filter(([k, v]) => !["type", "id"].includes(k) && v != null && v !== "" && !(hideZero && (v === 0 || (typeof v === "object" && Object.values(v).every((x) => x === 0)))) && !(Array.isArray(v) && !v.length));
const kv = (o, hideZero) => `<dl class="kv">${params(o, hideZero).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(compact(v))}</dd>`).join("")}</dl>`;
const dfmList = (w) => (w?.length ? `<h4>Manufacturability warnings</h4><ul class="list">${w.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "");
const codeBlock = (src, name) => `<pre class="code">${highlightPy(src)}</pre><div class="tools"><button class="link" data-copy>Copy</button>${name ? `<a class="link" href="${esc(name)}" download>Download</a>` : ""}</div>`;
const errList = (errs) => `<ul class="errs">${errs.map((e) => `<li>${e.path ? `<code>${esc(e.path)}</code> ` : ""}${esc(e.message)}${e.hint ? `<div class="why">Why: ${esc(e.hint)}</div>` : ""}</li>`).join("")}</ul>`;

function specSummary(spec) {
  if (!spec) return "";
  if (spec.general_geometry) {
    const b = spec.checks?.expected_bbox;
    return `General route${b ? ` · ${fmt(b.x)}×${fmt(b.y)}×${fmt(b.z)} ${spec.units}` : ""}`;
  }
  if (!spec.base) return "No geometry";
  const n = spec.features?.length || 0;
  return `${spec.base.type.replace(/_/g, " ")} · ${n} feature${n === 1 ? "" : "s"}`;
}

function specBody(d) {
  const s = d.spec;
  if (!s) return `<h4>Problem</h4><ul class="list">${d.unsupported.map((u) => `<li>${esc(u)}</li>`).join("")}</ul>`;
  let h = `<h4>Part</h4><dl class="kv"><dt>name</dt><dd>${esc(s.part_name)}</dd><dt>units</dt><dd>${esc(s.units)}</dd><dt>route</dt><dd>${s.general_geometry ? "general (custom CadQuery)" : s.base ? "spec (deterministic compiler)" : "none"}</dd></dl>`;
  if (s.base) h += `<h4>Base · ${esc(s.base.type)}</h4>${kv(s.base, true)}`;
  if (s.features?.length) h += `<h4>Features</h4><div class="feat">${s.features.map((f) => `<div><div class="t">${esc(f.type.replace(/_/g, " "))}</div>${kv(f)}</div>`).join("")}</div>`;
  if (s.design_notes) h += `<h4>Design notes</h4><p class="small" style="margin:0;white-space:pre-wrap">${esc(s.design_notes)}</p>`;
  const ck = s.checks || {};
  if (ck.expected_bbox || ck.volume_min != null || ck.volume_max != null) h += `<h4>Checks to verify</h4>${kv(ck)}`;
  if (s.assumptions?.length) h += `<h4>Assumptions</h4><ul class="list">${s.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>`;
  if (s.defaults_applied?.length) h += `<h4>Defaults applied</h4><ul class="list">${s.defaults_applied.map((a) => `<li><code>${esc(a.path)}</code> = ${esc(compact(a.value))} — ${esc(a.reason)}</li>`).join("")}</ul>`;
  if (d.clarifications?.length) h += `<h4>Questions</h4><ul class="list">${d.clarifications.map((c) => `<li>${esc(c.question)}${c.blocking ? "" : " <span class='muted'>(non-blocking)</span>"}</li>`).join("")}</ul>`;
  h += `<div class="tools"><button class="link" data-json>Show raw JSON</button></div><pre class="code hidden">${esc(JSON.stringify(s, null, 2))}</pre>`;
  return h;
}

// Each node's result -> [status, one-line summary, body html, open-by-default]
// Feature tree of a general-route part: each step, and once built, how it changed the part.
const OP = { add: ["+", "Adds material"], cut: ["−", "Removes material"], modify: ["~", "Reshapes (shell, fillet…)"] };
function stepTree(steps, results, failed) {
  if (!steps?.length) return "";
  return `<h4>Build steps</h4><ol class="tree">${steps.map((s, i) => {
    const r = results?.[i], st = failed === i + 1 ? "err" : r ? "ok" : failed && i + 1 > failed ? "skip" : "";
    const [sym, tip] = OP[s.op] || ["·", s.op];
    const meta = st === "err" ? "failed" : st === "skip" ? "not run" : r ? `${num(r.volume_mm3)} mm³` : "";
    return `<li class="${st}"><span class="op op-${esc(s.op)}" title="${esc(tip)}">${sym}</span><span class="lbl">${esc(s.label)}</span><span class="meta">${meta}</span></li>`;
  }).join("")}</ol>`;
}

function describe(node, d, run) {
  switch (node) {
    case "spec":
    case "repair": {
      const st = d.unsupported.length || d.needs_clarification ? "warn" : d.spec ? "ok" : "err";
      const sum = d.unsupported.length ? "Outside supported scope" : d.needs_clarification ? "Needs clarification" : specSummary(d.spec);
      return [st, (node === "repair" ? `Attempt ${d.attempt} · ` : "") + sum, specBody(d), node === "spec"];
    }
    case "validate":
      if (d.is_valid) return ["ok", "All checks passed", `<span class="pass">✓ Spec is geometrically consistent.</span>`, false];
      if (!d.errors.length) return ["warn", "Skipped", `<span class="muted">Nothing to validate yet.</span>`, false];
      return ["err", `${d.errors.length} problem${d.errors.length > 1 ? "s" : ""} found`, errList(d.errors), true];
    case "codegen": {
      if (!d.code) return ["err", "No code returned", `<span class="muted">The model didn't return a valid module.</span>`, true];
      run.planSteps = d.steps;
      const n = d.steps?.length;
      const what = n ? `${n} build step${n > 1 ? "s" : ""}` : `${d.code.split("\n").length} lines`;
      return ["ok", `${what}${d.attempt ? ` · retry ${d.attempt}` : ""}`, stepTree(d.steps) + codeBlock(d.code), false];
    }
    case "compile": {
      const tree = stepTree(run.planSteps, d.step_results, d.failed_step);
      if (!d.ok) return ["err", d.failed_step ? `Step ${d.failed_step} failed` : "Build or verification failed", errList(d.errors) + tree, true];
      const m = d.metrics;
      const body = tree + `<h4>Measured</h4><dl class="kv"><dt>bbox</dt><dd>${m.bbox_mm.map((v) => fmt(v)).join(" × ")} mm</dd><dt>volume</dt><dd>${num(m.volume_mm3)} mm³</dd><dt>solids</dt><dd>${m.n_solids}</dd><dt>valid</dt><dd>${m.is_valid ? "yes" : "no"}</dd></dl>`
        + dfmList(d.warnings)
        + (d.source ? `<h4>Design file</h4>${codeBlock(d.source, d.files.design)}` : "");
      const nw = d.warnings?.length;
      return ["ok", `Valid solid · ${num(m.volume_mm3)} mm³${nw ? ` · ${nw} manufacturability warning${nw > 1 ? "s" : ""}` : ""}`, body, false];
    }
    case "advise":
      if (!d.advice) return ["warn", "No explanation available", `<span class="muted">See the errors above.</span>`, false];
      return ["warn", "Explanation and suggestions ready", `<p class="small" style="margin:0">${esc(d.advice.summary)}</p>`, false];
  }
  return ["ok", "", "", false];
}

/* ---------------- Run state ---------------- */
const STORE = "ttc.runs.v1";
let runs = JSON.parse(localStorage.getItem(STORE) || "[]");
let current = null, abort = null, timerId = null;
const save = () => localStorage.setItem(STORE, JSON.stringify(runs.slice(0, 25)));

function resetPipeline(run) {
  $("#steps").innerHTML = "";
  $("#outcome").innerHTML = "";
  $("#run-title").innerHTML = run ? promptHtml(run.prompt) : "No run yet";
  $("#run-title").classList.toggle("muted", !run);
  $("#route-badge").classList.add("hidden");
  $("#timer").textContent = "";
  $("#usage").textContent = "";
  ["#toolbar", "#dims", "#downloads", "#viewer-busy", "#navpad"].forEach((s) => $(s).classList.add("hidden"));
  $("#downloads").open = false;
  $("#viewer-empty h2").textContent = "Describe a part to begin";
  $("#viewer-empty p").textContent = "Each step of the pipeline shows up on the right while it runs.";
  $("#viewer-empty").classList.toggle("hidden", !!run);
  clearModel();
}

function stepEl(id) { return document.querySelector(`.step[data-id="${CSS.escape(id)}"]`); }

function apply(ev, run, live) {
  if (ev.type === "step_start") {
    const [name, sub] = STEP_INFO[ev.node] || [ev.node, ""];
    const li = document.createElement("li");
    li.className = "step run";
    li.dataset.id = ev.id;
    li.innerHTML = `<span class="icon"></span><div class="step-card"><button class="step-head" type="button" aria-expanded="false"><span class="name">${esc(name)}</span><span class="ms"></span><span class="chev">›</span></button><div class="step-sub">${esc(sub)}…</div><div class="step-body"></div></div>`;
    $("#steps").appendChild(li);
    $("#busy-text").textContent = `${name}…`;
    if (live) li.scrollIntoView({ block: "nearest", behavior: "smooth" });
  } else if (ev.type === "step_end") {
    const li = stepEl(ev.id);
    if (!li) return;
    let [st, sum, body, open] = ev.error ? ["err", "Crashed", errList([{ message: ev.error }]), true] : describe(ev.node, ev.data, run);
    li.className = `step ${st}${open ? " open" : ""}`;
    li.querySelector(".icon").textContent = { ok: "✓", err: "!", warn: "?" }[st];
    const tk = ev.tokens && ev.tokens.in + ev.tokens.out;
    li.querySelector(".ms").innerHTML = (tk ? `<span class="tok">${fmtTok(tk)} tok</span>` : "") + fmtSecs(ev.ms);
    li.querySelector(".ms").title = tk ? `${ev.tokens.in.toLocaleString()} input + ${ev.tokens.out.toLocaleString()} output tokens` : "";
    showUsage(run);
    li.querySelector(".step-sub").textContent = sum;
    li.querySelector(".step-body").innerHTML = body;
    li.querySelector(".step-head").setAttribute("aria-expanded", String(open));
    const spec = ev.data?.spec;
    if (spec) {
      const b = $("#route-badge");
      b.className = `badge ${spec.general_geometry ? "general" : spec.base ? "spec" : ""}`;
      b.textContent = spec.general_geometry ? "General route" : spec.base ? "Spec route" : "No geometry";
    }
    if (ev.node === "compile" && ev.data?.ok) run.result = ev.data;
    if (ev.node in { spec: 1, repair: 1 }) run.lastSpec = ev.data;
    if (ev.node === "spec") run.firstSpec = ev.data?.spec;
    if (ev.node in { validate: 1, compile: 1 } && ev.data?.errors?.length) run.lastErrors = ev.data.errors;
    if (ev.node === "advise") run.advice = ev.data?.advice;
  } else if (ev.type === "done" || ev.type === "error") {
    // What a refinement of this run starts from.
    if (ev.ok) run.built = { spec: ev.spec, code: ev.code || null, steps: ev.steps || null };
    finish(ev, run, live);
  }
}

async function finish(ev, run, live) {
  $("#viewer-busy").classList.add("hidden");
  const out = $("#outcome");
  const empty = (h, p) => { $("#viewer-empty h2").textContent = h; $("#viewer-empty p").textContent = p; $("#viewer-empty").classList.remove("hidden"); };
  if (ev.type === "error") {
    run.status = "err";
    empty("No part built", "The run stopped with an error. Details are on the right.");
    out.innerHTML = `<div class="outcome err"><h3>Something went wrong</h3><p>${esc(ev.message)}</p><button class="btn" data-retry>Retry</button></div>`;
  } else if (ev.ok && run.result) {
    run.status = "ok";
    const r = run.result, m = r.metrics;
    const adj = specChanges(run.firstSpec, run.lastSpec?.spec);
    out.innerHTML = `<div class="outcome ok"><h3>Part ready</h3><p>Built a valid solid and checked it against the spec. Download it with the download button at the top right of the viewer. To change it, type what to change in the prompt box on the left.</p>
      ${adj.length ? `<div class="adjusted"><h4>Adjusted from your request so it would build</h4><ul class="list">${adj.map(([p, a, b]) => `<li><code>${esc(p)}</code> ${esc(compact(a))} → <b>${esc(compact(b))}</b></li>`).join("")}</ul><p class="small">Not what you wanted? Retry, or describe the change differently.</p></div>` : ""}
      ${r.warnings?.length ? `<div class="adjusted">${dfmList(r.warnings)}<p class="small">The part built and matches the spec; these are advisory. Ask for a thicker wall or more edge distance to clear them.</p></div>` : ""}</div>`;
    $("#dims").innerHTML = ["X", "Y", "Z"].map((a, i) => `<span>${a} <b>${fmt(m.bbox_mm[i])}</b></span>`).join("") + `<span>V <b>${num(m.volume_mm3)}</b> mm³</span>`;
    $("#dl-step").href = r.files.step; $("#dl-stl").href = r.files.stl; $("#dl-py").href = r.files.design;
    $("#dl-svg").hidden = !r.files.drawing; if (r.files.drawing) $("#dl-svg").href = r.files.drawing;
    try {
      await loadModel(r.files);
      ["#toolbar", "#dims", "#downloads", "#navpad"].forEach((s) => $(s).classList.remove("hidden"));
      setNavOpen(localStorage.getItem(NAV_KEY) === "1");
      // Draw the eye to the collapsed panel until the user has opened it once.
      if (live && !localStorage.getItem(NAV_KEY + ".seen")) {
        const np = $("#navpad"); np.classList.remove("beckon"); void np.offsetWidth; np.classList.add("beckon");
      }
    } catch {
      out.insertAdjacentHTML("beforeend", `<p class="small muted">The model files for this run are no longer on disk.</p>`);
    }
  } else if (ev.needs_clarification && run.lastSpec) {
    run.status = "warn";
    const d = run.lastSpec, oos = d.unsupported.length > 0;
    const qs = d.clarifications.filter((c) => c.blocking);
    empty(oos ? "Not buildable as asked" : "Waiting on your answer", "See the questions on the right.");
    out.innerHTML = `<div class="outcome ask"><h3>${oos ? "Outside what I can build" : "A few questions first"}</h3>
      <p>${oos ? "This needs geometry the pipeline can't model reliably. Pick an alternative or rephrase." : "Answer below and I'll regenerate with your answer."}</p>
      ${qs.map((c, i) => `<div class="q" data-q="${i}"><div>${esc(c.question)}</div>
        <div class="opts">${c.options.map((o) => `<button class="chip" data-answer="${esc(o)}">${esc(o)}</button>`).join("")}</div>
        <form class="answer"><input placeholder="Or type your own answer" aria-label="Your answer"><button class="btn">Send</button></form></div>`).join("")}</div>`;
    out._questions = qs;
  } else {
    run.status = "err";
    empty("No valid part", "Every repair attempt failed verification. Details are on the right.");
    out.innerHTML = failureCard(run);
  }
  out.insertAdjacentHTML("beforeend", usageLine(run));
  showUsage(run);
  const { ms } = runUsage(run);
  if (ms != null) $("#timer").textContent = `${(ms / 1000).toFixed(1)}s`;
  if (live) {
    clearInterval(timerId);
    save();
    renderHistory();
  }
  if (current === run) renderComposer();
}

// Geometry values the repair loop changed between the first interpretation and the built spec:
// a deterministic record, so a repair that quietly alters the request is always visible.
function specChanges(a, b) {
  if (!a || !b) return [];
  const flat = (o, p = "", out = {}) => {
    if (o && typeof o === "object") for (const [k, v] of Object.entries(o)) flat(v, p ? `${p}${Array.isArray(o) ? `[${k}]` : `.${k}`}` : k, out);
    else out[p] = o;
    return out;
  };
  const pick = (s) => flat({ units: s.units, base: s.base, features: s.features, design_notes: s.design_notes });
  const fa = pick(a), fb = pick(b);
  return [...new Set([...Object.keys(fa), ...Object.keys(fb)])]
    .filter((k) => JSON.stringify(fa[k]) !== JSON.stringify(fb[k]))
    .map((k) => [k, fa[k] ?? "—", fb[k] ?? "—"]).slice(0, 8);
}

// Failed run: plain explanation, prompts to try (send or edit), then the raw errors for the curious.
function failureCard(run) {
  const a = run.advice, errs = run.lastErrors || [];
  const hints = errs.filter((e) => e.hint).map((e) => e.hint);
  const summary = a?.summary || hints[0] || "Every automatic repair attempt still failed the checks.";
  const causes = (a?.causes?.length ? a.causes : hints.slice(a ? 0 : 1)).slice(0, 3);
  const sugg = a?.suggestions || [];
  return `<div class="outcome err"><h3>Couldn't build this part</h3><p>${esc(summary)}</p>
    ${causes.length ? `<h4>Likely causes</h4><ul class="list">${causes.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}
    ${sugg.length ? `<h4>Try one of these</h4><div class="suggest">${sugg.map((s) => `<div class="sug"><button class="chip" data-suggest="${esc(s.prompt)}" title="Send this prompt"><span class="tag">${esc(s.label)}</span>${esc(s.prompt)}</button><button class="link" data-suggest-edit="${esc(s.prompt)}" title="Put it in the prompt box to edit first">Edit</button></div>`).join("")}</div>` : ""}
    <div class="tools" style="margin-top:10px"><button class="btn" data-retry>Retry same prompt</button><button class="btn ghost" data-edit>Edit prompt</button></div>
    ${errs.length ? `<details class="tech"><summary>Technical details</summary>${errList(errs)}</details>` : ""}</div>`;
}

/* ---------------- Running ---------------- */
// parent: the run whose built part this prompt changes; omitted for a new part.
// base ({ spec, code }) is copied onto the run so retries work even after the parent leaves storage.
// face ({ label, desc }): the face picked in the viewer that this change targets.
async function generate(prompt, parent = null, base = parent?.built || null, root = parent ? rootOf(parent) : null, face = null) {
  prompt = prompt.trim();
  if (!prompt) return $("#prompt").focus();
  abort?.abort();
  const run = { id: crypto.randomUUID(), prompt, model: $("#model").value, ts: Date.now(), status: "run", events: [], base,
    parent: parent?.id, root, face: face && { label: face.label, desc: face.desc } };
  run.root ||= run.id;
  $("#prompt").value = "";
  current = run;
  runs.unshift(run);
  renderHistory();
  resetPipeline(run);
  $("#viewer-busy").classList.remove("hidden");
  renderComposer();
  const t0 = performance.now();
  timerId = setInterval(() => ($("#timer").textContent = `${((performance.now() - t0) / 1000).toFixed(1)}s`), 100);

  abort = new AbortController();
  const signal = abort.signal;
  try {
    const res = await fetch("/api/generate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt: face ? `${prompt}\n\n(Selected face — apply the change to this face: ${face.desc})` : prompt, model: run.model, base_spec: base?.spec, base_code: base?.code, base_steps: base?.steps || undefined }), signal });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `HTTP ${res.status}`);
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += value;
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, i); buf = buf.slice(i + 2);
        if (!line.startsWith("data: ")) continue;
        const ev = JSON.parse(line.slice(6));
        if (ev.type === "run") continue;
        run.events.push(ev);
        if (current === run) apply(ev, run, true);
      }
    }
    if (run.status === "run") { const ev = { type: "error", message: "The connection closed before the run finished." }; run.events.push(ev); apply(ev, run, true); }
  } catch (e) {
    if (e.name === "AbortError") {
      run.status = "err"; runs = runs.filter((r) => r !== run); save();
      if (current === run) {
        // A stopped refinement goes back to the version it started from.
        const p = runs.find((r) => r.id === run.parent);
        if (p) show(p); else { current = null; resetPipeline(null); renderComposer(); }
      }
      renderHistory();
    }
    else { const ev = { type: "error", message: e.message }; run.events.push(ev); if (current === run) apply(ev, run, true); }
  } finally {
    clearInterval(timerId);
    if (current === run) setBusy(false);
  }
}

function setBusy(busy) {
  const b = $("#go");
  b.textContent = busy ? "Stop" : current?.built || current?.base ? "Apply change" : "Generate";
  b.classList.toggle("primary", !busy);
}

const rootOf = (r) => r.root || r.id;

// The composer shows the current part's prompts in order; sending from it refines the open version.
function renderComposer() {
  const thread = current ? runs.filter((r) => rootOf(r) === rootOf(current)).sort((a, b) => a.ts - b.ts) : [];
  const ol = $("#thread");
  ol.innerHTML = thread.map((r, i) => `<li><button type="button" class="bubble${r === current ? " active" : ""}" data-run="${r.id}" title="Open this version"><span class="dot ${r.status}"></span><span class="txt">${r.face ? `<span class="on-face" title="${esc(r.face.desc)}">${esc(r.face.label)}</span>` : ""}${promptHtml(r.prompt)}</span><span class="v">v${i + 1}</span></button><button type="button" class="rerun" data-rerun="${r.id}" title="Retry this prompt (adds a new version)" aria-label="Retry v${i + 1}">↻</button><button type="button" class="rerun del" data-del="${r.id}" title="Delete this version" aria-label="Delete v${i + 1}">✕</button></li>`).join("");
  ol.classList.toggle("hidden", !thread.length);
  ol.querySelector(".active")?.scrollIntoView({ block: "nearest" });
  const refining = !!(current?.built || current?.base);
  $("#prompt-form").classList.toggle("refining", refining);
  $("#prompt-label").textContent = refining ? "Refine this part" : "Describe a part";
  $("#prompt").placeholder = refining
    ? "e.g. make it 5 mm thicker, add a 4 mm hole in each corner"
    : "e.g. A 60×40×8 mm mounting plate with four M4 through holes 5 mm from each edge and 1 mm fillets on vertical edges";
  setBusy(current?.status === "run");
  syncFaceChip();
}

function show(run) {
  if (abort && current?.status === "run") abort.abort();
  current = run;
  resetPipeline(run);
  $("#prompt").value = "";
  if ([...$("#model").options].some((o) => o.value === run.model)) setModel(run.model); // older runs may use a retired model
  run.result = run.lastSpec = run.firstSpec = run.lastErrors = run.advice = undefined;
  run.events.forEach((ev) => apply(ev, run, false));
  const total = run.events.reduce((s, e) => s + (e.ms || 0), 0);
  if (total && runUsage(run).ms == null) $("#timer").textContent = `${(total / 1000).toFixed(1)}s`; // runs saved before elapsed_ms existed
  renderHistory();
  renderComposer();
}

function renderHistory() {
  const ul = $("#history-list");
  // One entry per part: its first prompt, opening its newest version (runs is newest first).
  const parts = new Map();
  for (const r of runs) {
    const p = parts.get(rootOf(r));
    if (p) { p.first = r; p.n++; } else parts.set(rootOf(r), { latest: r, first: r, n: 1 });
  }
  ul.innerHTML = [...parts.entries()].map(([root, p]) => `<li><button class="${current && rootOf(current) === root ? "active" : ""}" data-run="${p.latest.id}"><span class="dot ${p.latest.status}"></span><span class="txt">${esc(p.first.prompt)}${p.n > 1 ? ` <span class="muted">· ${p.n} versions</span>` : ""}</span></button></li>`).join("");
  $("#history-empty").classList.toggle("hidden", runs.length > 0);
  $("#clear-history").classList.toggle("hidden", !runs.length);
  $("#history-count").textContent = parts.size || "";
  railStatus(current?.status);
}

/* ---------------- Events ---------------- */
/* Examples: category tabs over a short list */
const EX_CATS = [...new Set(EXAMPLES.map((e) => e[0]))];
let exCat = localStorage.getItem("ttc.exCat");
if (!EX_CATS.includes(exCat)) exCat = EX_CATS[0];
$("#ex-count").textContent = EXAMPLES.length;
function renderExamples() {
  $("#ex-cats").innerHTML = EX_CATS.map((c) => `<button role="tab" aria-selected="${c === exCat}" data-excat="${esc(c)}">${esc(c)}<span class="n">${EXAMPLES.filter((e) => e[0] === c).length}</span></button>`).join("");
  $("#ex-list").innerHTML = EXAMPLES.filter((e) => e[0] === exCat).map(([, tag, p]) => `<button class="chip" data-example="${esc(p)}"><span class="tag">${esc(tag)}</span>${esc(p)}</button>`).join("");
}
renderExamples();

/* Collapsible side panels */
function setPanel(side, collapsed) {
  $("#layout").classList.toggle(`${side}-collapsed`, collapsed);
  document.querySelectorAll(`[data-toggle="${side}"]`).forEach((b) => b.setAttribute("aria-expanded", String(!collapsed)));
  if (side === "left") localStorage.setItem("ttc.leftCollapsed", collapsed ? "1" : "0");
}
const togglePanel = (side) => setPanel(side, !$("#layout").classList.contains(`${side}-collapsed`));
// The pipeline panel (route + progress) always starts open; only the left panel remembers being collapsed.
setPanel("left", localStorage.getItem("ttc.leftCollapsed") === "1");
setPanel("right", false);
localStorage.removeItem("ttc.rightCollapsed");
// Mirror the current run's status on the collapsed pipeline rail.
const railStatus = (st) => { $("#rail-status").className = `dot ${st || ""}`; };

$("#prompt-form").addEventListener("submit", (e) => {
  e.preventDefault();
  if (current?.status === "run" && abort) { abort.abort(); return; }
  const v = $("#prompt").value;
  // A built part is refined; after a failure or question, the prompt is re-tried in the same thread.
  if (current?.built) generate(v, current, undefined, undefined, selFace());
  else if (current) retry(v);
  else generate(v);
});
$("#prompt").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.isComposing) return;
  e.preventDefault();
  // Enter sends; ⌘/Ctrl+Enter (or Shift+Enter) adds a new line.
  if (e.metaKey || e.ctrlKey || e.shiftKey) e.target.setRangeText("\n", e.target.selectionStart, e.target.selectionEnd, "end");
  else $("#prompt-form").requestSubmit();
});
$("#new-btn").onclick = newPart;
function newPart() {
  if (current?.status === "run") abort?.abort();
  current = null;
  resetPipeline(null);
  $("#prompt").value = "";
  $("#prompt").focus();
  renderHistory();
  renderComposer();
}
$("#clear-history").onclick = () => {
  runs = runs.filter((r) => r.status === "run"); save(); renderHistory(); };

document.addEventListener("click", (e) => {
  const dl = $("#downloads");
  if (dl.open && (!dl.contains(e.target) || e.target.closest(".dl-menu a"))) dl.open = false;
  for (const m of ["#viewsel", "#lightsel"]) if ($(m).open && !$(m).contains(e.target)) $(m).open = false;
  if ($("#modelpick").open && !$("#modelpick").contains(e.target)) $("#modelpick").open = false;
  const t = e.target.closest("button, a");
  if (!t) return;
  if (t.dataset.toggle) { togglePanel(t.dataset.toggle); return; }
  if (t.dataset.excat) { exCat = t.dataset.excat; localStorage.setItem("ttc.exCat", exCat); renderExamples(); return; }
  if (t.dataset.example) generate(t.dataset.example);
  else if (t.dataset.run) { const r = runs.find((x) => x.id === t.dataset.run); if (r && r !== current) show(r); }
  else if (t.classList.contains("step-head")) {
    const li = t.closest(".step"); li.classList.toggle("open");
    t.setAttribute("aria-expanded", String(li.classList.contains("open")));
  }
  else if ("copy" in t.dataset) {
    navigator.clipboard.writeText(t.closest(".tools").previousElementSibling.textContent);
    t.textContent = "Copied"; setTimeout(() => (t.textContent = "Copy"), 1200);
  }
  else if ("json" in t.dataset) {
    const pre = t.parentElement.nextElementSibling; pre.classList.toggle("hidden");
    t.textContent = pre.classList.contains("hidden") ? "Show raw JSON" : "Hide raw JSON";
  }
  else if (t.dataset.del) deleteRun(t.dataset.del);
  else if (t.dataset.rerun) { const r = runs.find((x) => x.id === t.dataset.rerun); if (r) retry(r.prompt, r); }
  else if (t.dataset.suggest && current) retry(t.dataset.suggest);
  else if (t.dataset.suggestEdit !== undefined) { $("#prompt").value = t.dataset.suggestEdit; $("#prompt").focus(); }
  else if ("retry" in t.dataset && current) retry(current.prompt);
  else if ("edit" in t.dataset) { $("#prompt").value = current?.prompt || ""; $("#prompt").focus(); }
  else if ("unpin" in t.dataset) { clearFace(true); $("#prompt").focus(); }
  else if (t.dataset.answer && current) answer(t.closest(".q"), t.dataset.answer);
});
document.addEventListener("submit", (e) => {
  if (!e.target.classList.contains("answer")) return;
  e.preventDefault();
  const v = e.target.querySelector("input").value.trim();
  if (v) answer(e.target.closest(".q"), v);
});
// Prompt text as HTML, with each folded-in "(Clarification: … Answer: …)" (see answer()) styled apart.
const promptHtml = (text) => esc(text).replace(/\s*\(Clarification: ([\s\S]*?) Answer: ([\s\S]*?)\)(?=\s*(?:\n|$))/g,
  ' <span class="clar"><span class="k">Clarification</span> <span class="q">$1</span> <span class="k ans">Answer</span> <span class="a">$2</span></span>');

// The graph reads only the latest prompt, so a clarification answer is folded into it.
function answer(qEl, text) {
  const q = $("#outcome")._questions?.[+qEl.dataset.q];
  const prompt = `${current.prompt}\n\n(Clarification: ${q ? q.question : ""} Answer: ${text})`;
  retry(prompt);
}

// Remove one version from its thread. Later versions keep working: each run stores the part it started from.
function deleteRun(id) {
  const r = runs.find((x) => x.id === id);
  if (!r || !confirm(`Delete this version?\n\n"${r.prompt.slice(0, 120)}"`)) return;
  if (r.status === "run") abort?.abort();
  runs = runs.filter((x) => x !== r);
  save();
  if (current === r) {
    const rest = runs.filter((x) => rootOf(x) === rootOf(r));
    const next = runs.find((x) => x.id === r.parent) || rest[0]; // its parent, else the thread's newest
    if (next) show(next); else newPart();
  } else {
    renderHistory();
    renderComposer();
  }
}

// Re-run a prompt as a sibling of the current run: same starting part, same place in the thread.
function retry(prompt, of = current) {
  generate(prompt, runs.find((r) => r.id === of.parent) || null, of.base || null, rootOf(of), of.face);
}

document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, textarea, select")) {
    if (e.key === "Escape") e.target.blur();
    return;
  }
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "Escape" && $("#modelpick").open) { $("#modelpick").open = false; $("#modelpick summary").focus(); return; }
  for (const m of ["#viewsel", "#lightsel"]) if (e.key === "Escape" && $(m).open) { $(m).open = false; $(`${m} summary`).focus(); return; }
  if (e.key === "Escape" && $("#downloads").open) { $("#downloads").open = false; $("#downloads summary").focus(); return; }
  const k = e.key.toLowerCase();
  const views = { i: "iso", t: "top", f: "front", r: "right" };
  if (views[k]) setView(views[k]);
  else if (k === "e") $("#t-edges").click();
  else if (k === "w") $("#t-wire").click();
  else if (k === "g") $("#t-grid").click();
  else if (k === "h") $("#t-inspect").click();
  else if (k === "l") { const ks = Object.keys(LIGHTS); setLight(ks[(ks.indexOf(opts.light) + 1) % ks.length]); }
  else if (k === "p") { opts.pan = !opts.pan; applyOpts(); }
  else if (k === "n" && model) $("#nav-toggle").click();
  else if (k.startsWith("arrow")) { e.preventDefault(); nudge(k.slice(5), e.shiftKey ? !opts.pan : opts.pan, 2); } // Shift = other mode
  else if (k === "+" || k === "=") nudge("in", false, 2);
  else if (k === "-") nudge("out", false, 2);
  else if (k === "0") setView("fit");
  else if (k === "[") togglePanel("left");
  else if (k === "]") togglePanel("right");
  else if (k === "escape" && pinnedFace >= 0) clearFace(true);
  else if (k === "escape") newPart();
  else if (k === "/") { e.preventDefault(); $("#prompt").focus(); }
});

// Runs interrupted by a page reload never finished.
runs.forEach((r) => { if (r.status === "run") r.status = "err"; });
renderHistory();
$("#prompt").focus();
