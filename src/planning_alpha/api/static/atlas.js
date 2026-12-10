/* The Atlas: Ireland's housing pipeline as a city you can fly over.
   Schemes are grouped into 1.6 km blocks. Each block is a glass tower:
   height = homes, colour = chance of planning. Day theme casts shadows; night theme lights
   the windows. Click a tower to see the schemes inside and underwrite one. */
import * as T from "three";

const stage = document.getElementById("atlas-stage");
const tipEl = document.getElementById("tooltip");
const card = document.getElementById("atlas-card");
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

const GRID = 1.6;          // km per city block
const FOOT = 1.16;         // tower footprint, leaves streets between blocks
const ISLAND_TOP = 2.8;
const SEA_Y = 0.55;
const DUBLIN = { x: 115.8, y: -15.3 };
const STATUS_WORDS = { pending: "Waiting", granted: "Granted", refused: "Refused", split: "Part granted", withdrawn: "Withdrawn", invalid: "Invalid" };

let renderer, scene, camera, controls, composer, bloom, pmrem;
let towers = null, towerMat, beam, hemi, sun, capMat, cliffMat, seaMat, coastMat, ringMats = [];
let map = null, blocks = [], heights = null, delays = null, baseColors = [];
let active = true, hover = -1, selected = -1, filter = "all";
let intro = { t0: 0, running: false };
let fly = null;
let islandView = null, wide = false;
const tmp = new T.Object3D();
const c1 = new T.Color(), c2 = new T.Color();
const pointer = new T.Vector2();
const ray = new T.Raycaster();
const uniforms = { uNight: { value: 0 }, uLit: { value: new T.Color("#ffd58a") } };

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const isDark = () => css("color-scheme") === "dark";
const pct = (v) => `${Math.round(v * 100)}%`;
const int = (v) => Math.round(v).toLocaleString("en-IE");
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");
const ease = (k) => 1 - Math.pow(1 - k, 3);
const easeInOut = (k) => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);
const short = (c) => c.replace(" County Council", "").replace(" City Council", " City");

function webglOK() {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch (_) { return false; }
}

/* ------------------------------------------------------------ colour */
function rampColor(p, out) {
  const lo = css("--heather"), mid = css("--ramp-mid"), hi = css("--moss");
  if (p <= 0.55) return out.set(lo).lerp(c2.set(mid), Math.max(0, Math.min(1, (p - 0.35) / 0.2)));
  return out.set(mid).lerp(c2.set(hi), Math.max(0, Math.min(1, (p - 0.55) / 0.2)));
}

/* ------------------------------------------------------------ blocks */
function binBlocks() {
  const cells = new Map();
  map.rows.forEach((r, i) => {
    if (filter === "pending" && map.statuses[r[6]] !== "pending") return;
    const ix = Math.floor(r[2] / GRID), iy = Math.floor(r[3] / GRID);
    const key = `${ix},${iy}`;
    let b = cells.get(key);
    if (!b) { b = { ix, iy, x: (ix + 0.5) * GRID, y: (iy + 0.5) * GRID, rows: [], homes: 0, pw: 0, waiting: 0, councils: {} }; cells.set(key, b); }
    b.rows.push(i);
    b.homes += r[4];
    b.pw += r[5] * r[4];
    if (map.statuses[r[6]] === "pending") b.waiting += 1;
    const c = map.councils[r[1]];
    b.councils[c] = (b.councils[c] || 0) + r[4];
  });
  blocks = [...cells.values()].map((b) => {
    b.p = b.pw / b.homes;
    b.council = Object.entries(b.councils).sort((a, z) => z[1] - a[1])[0][0];
    b.rows.sort((a, z) => map.rows[z][4] - map.rows[a][4]);
    const meds = b.rows.map((i) => map.rows[i][7]).filter((v) => v != null).sort((a, z) => a - z);
    b.median = meds.length ? meds[Math.floor(meds.length / 2)] : null;
    return b;
  });
}

/* ------------------------------------------------------------ materials */
function makeTowerMaterial() {
  const m = new T.MeshStandardMaterial({ roughness: 0.42, metalness: 0.2 });
  m.onBeforeCompile = (sh) => {
    sh.uniforms.uNight = uniforms.uNight;
    sh.uniforms.uLit = uniforms.uLit;
    sh.vertexShader = sh.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vPA; varying vec3 vPN; varying vec4 vInst;")
      .replace("#include <begin_vertex>", `#include <begin_vertex>
        #ifdef USE_INSTANCING
          vPA = (instanceMatrix * vec4(transformed, 1.0)).xyz;
          vInst = vec4(instanceMatrix[3].xyz, instanceMatrix[1].y);
        #else
          vPA = transformed; vInst = vec4(0.0);
        #endif
        vPN = normal;`);
    sh.fragmentShader = sh.fragmentShader
      .replace("#include <common>", `#include <common>
        uniform float uNight; uniform vec3 uLit;
        varying vec3 vPA; varying vec3 vPN; varying vec4 vInst;
        float paHash(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }`)
      .replace("#include <color_fragment>", `#include <color_fragment>
        float paRoof = step(0.5, abs(vPN.y));
        float paSide = 1.0 - paRoof;
        float paU = (abs(vPN.x) > 0.5 ? vPA.z : vPA.x) * 3.4;
        float paV = (vPA.y - vInst.y) * 1.9;
        vec2 paCell = vec2(floor(paU), floor(paV));
        vec2 paF = fract(vec2(paU, paV));
        float paWin = smoothstep(0.12, 0.2, paF.x) * smoothstep(0.88, 0.8, paF.x)
                    * smoothstep(0.18, 0.26, paF.y) * smoothstep(0.84, 0.76, paF.y) * paSide;
        float paTop = smoothstep(vInst.w - 0.55, vInst.w - 0.05, vPA.y - vInst.y) * paSide;
        float paSeed = paHash(paCell + vInst.xz * 7.13);
        float paLit = step(0.42, paSeed) * paWin;
        vec3 paFacade = diffuseColor.rgb * mix(1.0, 0.5, uNight);
        diffuseColor.rgb = mix(paFacade * 0.78, paFacade * 0.32 + vec3(0.025), paWin);
        diffuseColor.rgb = mix(diffuseColor.rgb, paFacade * 0.55, paRoof);
        diffuseColor.rgb = mix(diffuseColor.rgb, paFacade * 1.05 + 0.06, paTop * (1.0 - paWin));`)
      .replace("#include <roughnessmap_fragment>", `#include <roughnessmap_fragment>
        roughnessFactor = mix(roughnessFactor, 0.06, paWin);`)
      .replace("#include <metalnessmap_fragment>", `#include <metalnessmap_fragment>
        metalnessFactor = mix(metalnessFactor, 0.55, paWin);`)
      .replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>
        totalEmissiveRadiance += uLit * paLit * uNight * (0.28 + 0.42 * paSeed);
        totalEmissiveRadiance += paFacade * paTop * uNight * 0.22;`);
  };
  return m;
}

function makeBeam() {
  const geo = new T.CylinderGeometry(0.75, 0.75, 140, 32, 1, true);
  geo.translate(0, 70, 0);
  const mat = new T.ShaderMaterial({
    transparent: true, depthWrite: false, blending: T.AdditiveBlending, side: T.DoubleSide,
    uniforms: { uColor: { value: new T.Color("#e3b341") }, uTime: { value: 0 } },
    vertexShader: "varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }",
    fragmentShader: `uniform vec3 uColor; uniform float uTime; varying vec2 vUv;
      void main(){ float a = pow(1.0 - vUv.y, 2.2) * (0.55 + 0.15 * sin(uTime * 3.0 - vUv.y * 18.0));
        float edge = 1.0 - abs(vUv.x - 0.5) * 2.0; gl_FragColor = vec4(uColor, a * (0.35 + 0.65 * edge)); }`,
  });
  const m = new T.Mesh(geo, mat);
  m.visible = false;
  m.renderOrder = 3;
  return m;
}

/* ------------------------------------------------------------ world */
function buildWorld(outline) {
  const shapes = outline.polygons.map((poly) => {
    const pts = (ring) => ring.map(([x, y]) => new T.Vector2((x - 600000) / 1000, (y - 750000) / 1000));
    const shape = new T.Shape(pts(poly[0]));
    poly.slice(1).forEach((h) => shape.holes.push(new T.Path(pts(h))));
    return shape;
  });
  const geo = new T.ExtrudeGeometry(shapes, { depth: 2.2, bevelEnabled: true, bevelThickness: 0.6, bevelSize: 0.5, bevelSegments: 3, curveSegments: 1 });
  capMat = new T.MeshStandardMaterial({ roughness: 0.93, metalness: 0 });
  cliffMat = new T.MeshStandardMaterial({ roughness: 0.85, metalness: 0 });
  const island = new T.Mesh(geo, [capMat, cliffMat]);
  island.rotation.x = -Math.PI / 2;
  island.receiveShadow = true;
  scene.add(island);

  seaMat = new T.MeshPhysicalMaterial({ roughness: 0.22, metalness: 0, clearcoat: 0.8, clearcoatRoughness: 0.25 });
  const sea = new T.Mesh(new T.PlaneGeometry(6000, 6000), seaMat);
  sea.rotation.x = -Math.PI / 2;
  sea.position.y = SEA_Y;
  scene.add(sea);

  coastMat = new T.LineBasicMaterial({ transparent: true, opacity: 0.6 });
  outline.polygons.forEach((poly) => {
    const pts = poly[0].map(([x, y]) => new T.Vector3((x - 600000) / 1000, ISLAND_TOP + 0.02, -(y - 750000) / 1000));
    scene.add(new T.LineLoop(new T.BufferGeometry().setFromPoints(pts), coastMat));
  });
  const main = outline.polygons[0][0].map(([x, y]) => [(x - 600000) / 1000, (y - 750000) / 1000]);
  let cx = 0, cy = 0;
  main.forEach(([x, y]) => { cx += x; cy += y; });
  cx /= main.length; cy /= main.length;
  [1.035, 1.075, 1.13, 1.2, 1.29].forEach((s, i) => {
    const m = new T.LineBasicMaterial({ transparent: true, opacity: 0.4 - i * 0.065 });
    ringMats.push(m);
    const pts = main.filter((_, j) => j % 2 === 0).map(([x, y]) => new T.Vector3(cx + (x - cx) * s, SEA_Y + 0.05, -(cy + (y - cy) * s)));
    scene.add(new T.LineLoop(new T.BufferGeometry().setFromPoints(pts), m));
  });
  return { cx, cy };
}

function buildTowers() {
  if (towers) { scene.remove(towers); towers.dispose(); }
  binBlocks();
  const n = blocks.length;
  heights = new Float32Array(n);
  delays = new Float32Array(n);
  baseColors = [];
  let maxD = 1;
  blocks.forEach((b, i) => {
    heights[i] = 1.4 + Math.sqrt(b.homes) * 0.62;
    const d = Math.hypot(b.x - DUBLIN.x, b.y - DUBLIN.y);
    delays[i] = d;
    maxD = Math.max(maxD, d);
  });
  delays.forEach((d, i) => { delays[i] = (d / maxD) * 0.5 + Math.random() * 0.12; });
  const geo = new T.BoxGeometry(1, 1, 1);
  geo.translate(0, 0.5, 0);
  towers = new T.InstancedMesh(geo, towerMat, n);
  towers.castShadow = true;
  towers.receiveShadow = true;
  blocks.forEach((b, i) => {
    baseColors.push(rampColor(b.p, new T.Color()));
    towers.setColorAt(i, baseColors[i]);
  });
  scene.add(towers);
  hover = -1;
  selected = -1;
  beam.visible = false;
}

function setMatrices(t) {
  if (!towers) return;
  for (let i = 0; i < blocks.length; i++) {
    const b = blocks[i];
    const k = t >= 1 ? 1 : ease(Math.max(0, Math.min(1, (t - delays[i]) / 0.42)));
    const grow = i === hover ? 1.08 : 1;
    tmp.position.set(b.x, ISLAND_TOP, -b.y);
    tmp.scale.set(FOOT * grow, Math.max(0.001, heights[i] * k), FOOT * grow);
    tmp.updateMatrix();
    towers.setMatrixAt(i, tmp.matrix);
  }
  towers.instanceMatrix.needsUpdate = true;
  towers.computeBoundingSphere();
}

function paint(i, on) {
  if (i < 0 || !towers || i >= blocks.length) return;
  towers.setColorAt(i, on ? c2.set(css("--gorse")) : baseColors[i]);
  towers.instanceColor.needsUpdate = true;
}

function applyTheme() {
  if (!scene) return;
  const dark = isDark();
  const bg = css("--bg");
  scene.background = new T.Color(bg);
  scene.fog = new T.Fog(bg, dark ? 420 : 520, dark ? 1350 : 1600);
  uniforms.uNight.value = dark ? 1 : 0;
  uniforms.uLit.value.set(dark ? "#ffcf7a" : "#ffffff");
  capMat.color.set(dark ? "#18251f" : "#f6f8f4");
  cliffMat.color.set(dark ? "#0e1814" : "#b5c2b9");
  seaMat.color.set(dark ? "#070f0c" : "#cfd9d2");
  seaMat.envMapIntensity = dark ? 0.03 : 0.45;
  seaMat.clearcoat = dark ? 0 : 0.8;
  seaMat.roughness = dark ? 0.75 : 0.22;
  towerMat.envMapIntensity = dark ? 0.16 : 0.95;
  coastMat.color.set(dark ? "#6f8a7d" : "#7e9188");
  ringMats.forEach((m) => m.color.set(dark ? "#3d5348" : "#a9b8af"));
  hemi.color.set(dark ? "#9fb3a8" : "#ffffff");
  hemi.groundColor.set(dark ? "#050a08" : "#aab6ae");
  hemi.intensity = dark ? 0.55 : 1.35;
  sun.color.set(dark ? "#b9cbd0" : "#fff1dc");
  sun.intensity = dark ? 0.45 : 2.6;
  renderer.toneMappingExposure = dark ? 1.0 : 1.05;
  bloom.enabled = dark;
  beam.material.uniforms.uColor.value.set(css("--gorse"));
  blocks.forEach((b, i) => { rampColor(b.p, baseColors[i]); paint(i, i === hover || i === selected); });
}

/* ------------------------------------------------------------ camera */
function flyTo(target, distance, ms = 1300, fixedDir = null) {
  controls.autoRotate = false;
  const dir = fixedDir ? fixedDir.clone().normalize() : camera.position.clone().sub(controls.target).normalize();
  if (!fixedDir && dir.y < 0.55) { dir.y = 0.75; dir.normalize(); }
  fly = { t0: performance.now(), ms: reduce ? 1 : ms, fromPos: camera.position.clone(), toPos: target.clone().add(dir.multiplyScalar(distance)), fromT: controls.target.clone(), toT: target.clone() };
}
function stepFly(now) {
  if (!fly) return;
  const k = Math.min(1, (now - fly.t0) / fly.ms);
  const e = easeInOut(k);
  camera.position.lerpVectors(fly.fromPos, fly.toPos, e);
  controls.target.lerpVectors(fly.fromT, fly.toT, e);
  if (k >= 1) fly = null;
}

/* ------------------------------------------------------------ interaction */
function pick(ev) {
  const r = renderer.domElement.getBoundingClientRect();
  pointer.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(pointer, camera);
  const hit = towers ? ray.intersectObject(towers, false)[0] : null;
  return hit ? hit.instanceId : -1;
}

function setHover(i, ev) {
  if (i !== hover) {
    if (hover !== selected) paint(hover, false);
    hover = i;
    paint(hover, true);
    if (!intro.running) setMatrices(1);
    renderer.domElement.style.cursor = i >= 0 ? "pointer" : "grab";
  }
  if (i < 0 || !ev) { tipEl.hidden = true; return; }
  const b = blocks[i];
  tipEl.innerHTML = `<strong>${b.rows.length} scheme${b.rows.length > 1 ? "s" : ""} in ${esc(short(b.council))}</strong>
    <div class="tt-row"><span>Homes</span><span>${int(b.homes)}</span></div>
    <div class="tt-row"><span>Chance of planning</span><span>${pct(b.p)}</span></div>
    <div class="tt-row"><span>Waiting for a decision</span><span>${b.waiting}</span></div>`;
  tipEl.hidden = false;
  const tr = tipEl.getBoundingClientRect();
  let left = ev.clientX + 16, top = ev.clientY - tr.height - 14;
  if (left + tr.width > innerWidth - 8) left = ev.clientX - tr.width - 16;
  if (top < 70) top = ev.clientY + 18;
  tipEl.style.left = `${left}px`;
  tipEl.style.top = `${top}px`;
}

function summary(rowIndex) {
  const r = map.rows[rowIndex];
  return {
    app_id: r[0], council: map.councils[r[1]], description: r[9], units: r[4], p_approval: r[5],
    status: map.statuses[r[6]], median_decision_months: r[7], received: r[8], source: r[10] ? "shd" : "council",
  };
}

function select(i) {
  if (selected >= 0 && selected !== hover) paint(selected, false);
  selected = i;
  if (i < 0) { beam.visible = false; card.hidden = true; document.body.classList.remove("atlas-focus"); return; }
  paint(i, true);
  const b = blocks[i];
  beam.position.set(b.x, ISLAND_TOP + heights[i], -b.y);
  beam.visible = true;
  flyTo(new T.Vector3(b.x, ISLAND_TOP + heights[i] * 0.35, -b.y), 70 + heights[i] * 1.8);
  document.body.classList.add("atlas-focus");

  document.getElementById("ac-meta").textContent = `${b.council}`;
  document.getElementById("ac-title").textContent = `${b.rows.length} scheme${b.rows.length > 1 ? "s" : ""}, ${int(b.homes)} homes`;
  document.getElementById("ac-p").textContent = pct(b.p);
  document.getElementById("ac-p-note").textContent = "chance of planning, weighted by homes";
  document.getElementById("ac-ring").style.setProperty("--p", `${(b.p * 360).toFixed(1)}deg`);
  document.getElementById("ac-facts").innerHTML = [
    ["Waiting for a decision", `${b.waiting} of ${b.rows.length}`],
    ["Typical decision", b.median != null ? `month ${b.median}` : "over 5 years"],
  ].map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("");
  document.getElementById("ac-list").innerHTML = b.rows.slice(0, 6).map((ri) => {
    const r = map.rows[ri];
    return `<li><button type="button" data-row="${ri}">
      <span class="acl-d">${esc(cap(r[9]).slice(0, 80))}${r[9].length > 80 ? "…" : ""}</span>
      <span class="acl-m"><span>${int(r[4])} homes</span><span>${esc(STATUS_WORDS[map.statuses[r[6]]] || "")}</span><span class="acl-p"><i style="--w:${Math.round(r[5] * 100)}%"></i>${pct(r[5])}</span></span>
    </button></li>`;
  }).join("") + (b.rows.length > 6 ? `<li class="acl-more">and ${b.rows.length - 6} more in Underwrite</li>` : "");
  document.getElementById("ac-go").textContent = "Underwrite the largest scheme";
  card.hidden = false;
}

function underwriteRow(ri) {
  window.dispatchEvent(new CustomEvent("pa:underwrite", { detail: ri >= 0 ? summary(ri) : null }));
}

function setFilter(f) {
  filter = f;
  document.querySelectorAll("[data-atlas-filter]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.atlasFilter === f)));
  select(-1);
  buildTowers();
  applyTheme();
  setMatrices(reduce ? 1 : 0);
  if (!reduce) intro = { t0: performance.now(), running: true };
}

function renderStats(s) {
  const el = document.getElementById("atlas-stats");
  const stat = (label, value, small) => `<div><dt>${esc(label)}</dt><dd>${value}${small ? `<small>${esc(small)}</small>` : ""}</dd></div>`;
  el.innerHTML = stat("Schemes", int(s.schemes), `${s.councils} councils`)
    + stat("Homes", int(s.homes), "proposed")
    + stat("Waiting now", int(s.waiting), `${int(s.homes_waiting)} homes`)
    + stat("Chance of planning", pct(s.avg_p), "average");
}

/* ------------------------------------------------------------ loop */
function resize() {
  const w = stage.clientWidth, h = stage.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h, false);
  composer.setSize(w, h);
  camera.aspect = w / h;
  if (w > 920) camera.setViewOffset(w, h, -Math.min(250, w * 0.17), 0, w, h);
  else camera.clearViewOffset();
  camera.updateProjectionMatrix();
}

function loop(now) {
  requestAnimationFrame(loop);
  if (!active || document.hidden) return;
  if (intro.running) {
    const t = (now - intro.t0) / 1900;
    setMatrices(Math.min(1, t));
    if (t >= 1) intro.running = false;
  }
  stepFly(now);
  beam.material.uniforms.uTime.value = reduce ? 0 : now / 1000;
  controls.update();
  if (bloom.enabled) composer.render();
  else renderer.render(scene, camera);
}

/* ------------------------------------------------------------ boot */
async function boot() {
  const mapReq = fetch("/v1/map").then((r) => r.json());
  if (!webglOK()) {
    document.getElementById("atlas-fallback").hidden = false;
    renderStats((await mapReq).summary);
    return;
  }
  renderer = new T.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.outputColorSpace = T.SRGBColorSpace;
  renderer.toneMapping = T.ACESFilmicToneMapping;
  renderer.shadowMap.enabled = true;
  renderer.domElement.style.cursor = "grab";
  stage.appendChild(renderer.domElement);

  scene = new T.Scene();
  pmrem = new T.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new T.RoomEnvironment(), 0.04).texture;
  camera = new T.PerspectiveCamera(30, 1, 1, 6000);
  hemi = new T.HemisphereLight("#ffffff", "#aab6ae", 1.3);
  sun = new T.DirectionalLight("#fff1dc", 2.6);
  sun.castShadow = true;
  sun.shadow.mapSize.set(4096, 4096);
  sun.shadow.bias = -0.0004;
  sun.shadow.normalBias = 0.6;
  Object.assign(sun.shadow.camera, { left: -260, right: 260, top: 260, bottom: -260, near: 10, far: 2000 });
  scene.add(hemi, sun, sun.target);

  towerMat = makeTowerMaterial();
  beam = makeBeam();
  scene.add(beam);

  const [outline, m] = await Promise.all([fetch("/static/ireland-itm.json").then((r) => r.json()), mapReq]);
  map = m;
  const { cx, cy } = buildWorld(outline);
  sun.position.set(cx - 260, 420, -cy + 220);
  sun.target.position.set(cx, 0, -cy);
  buildTowers();
  renderStats(m.summary);

  const rt = new T.WebGLRenderTarget(1, 1, { samples: 4, type: T.HalfFloatType });
  composer = new T.EffectComposer(renderer, rt);
  composer.addPass(new T.RenderPass(scene, camera));
  bloom = new T.UnrealBloomPass(new T.Vector2(512, 512), 0.55, 0.4, 0.8);
  composer.addPass(bloom);
  composer.addPass(new T.OutputPass());
  applyTheme();

  controls = new T.OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.07;
  controls.minDistance = 18;
  controls.maxDistance = 1200;
  controls.maxPolarAngle = 1.25;
  controls.autoRotate = !reduce;
  controls.autoRotateSpeed = 0.35;
  const narrow = innerWidth < 920;
  controls.target.set(DUBLIN.x - 12, ISLAND_TOP, -DUBLIN.y);
  camera.position.set(DUBLIN.x + 150, narrow ? 190 : 120, -DUBLIN.y + (narrow ? 170 : 125));
  islandView = { target: new T.Vector3(cx + 20, 0, -cy), dist: narrow ? 1150 : 760 };
  setMatrices(reduce ? 1 : 0);
  if (!reduce) {
    const end = camera.position.clone();
    camera.position.set(end.x + 260, end.y + 340, end.z + 220);
    fly = { t0: performance.now(), ms: 2600, fromPos: camera.position.clone(), toPos: end, fromT: controls.target.clone(), toT: controls.target.clone() };
    intro = { t0: performance.now(), running: true };
  }
  controls.addEventListener("start", () => { controls.autoRotate = false; fly = null; });

  new ResizeObserver(resize).observe(stage);
  resize();

  let down = null, frame = 0;
  const el = renderer.domElement;
  el.addEventListener("pointerdown", (e) => { down = { x: e.clientX, y: e.clientY }; });
  el.addEventListener("pointermove", (e) => {
    if (frame) return;
    frame = requestAnimationFrame(() => { frame = 0; if (!down) setHover(pick(e), e); });
  });
  el.addEventListener("pointerleave", () => setHover(-1, null));
  el.addEventListener("pointerup", (e) => {
    if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 6) select(pick(e));
    down = null;
  });

  document.getElementById("atlas-close").addEventListener("click", () => select(-1));
  document.getElementById("ac-list").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-row]");
    if (btn) underwriteRow(+btn.dataset.row);
  });
  document.getElementById("ac-go").addEventListener("click", () => { if (selected >= 0) underwriteRow(blocks[selected].rows[0]); });
  document.getElementById("atlas-start").addEventListener("click", () => underwriteRow(selected >= 0 ? blocks[selected].rows[0] : -1));
  const viewBtn = document.getElementById("atlas-dublin");
  viewBtn.textContent = "See all of Ireland";
  viewBtn.addEventListener("click", () => {
    select(-1);
    if (wide) flyTo(new T.Vector3(DUBLIN.x - 12, ISLAND_TOP, -DUBLIN.y), 200, 1800);
    else flyTo(islandView.target, islandView.dist, 1800, new T.Vector3(0, 0.84, 0.55));
    wide = !wide;
    viewBtn.textContent = wide ? "Fly to Dublin" : "See all of Ireland";
  });
  document.querySelectorAll("[data-atlas-filter]").forEach((b) => b.addEventListener("click", () => setFilter(b.dataset.atlasFilter)));
  addEventListener("keydown", (e) => { if (e.key === "Escape" && active) select(-1); });

  new MutationObserver(applyTheme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);
  addEventListener("pa:view", (e) => {
    active = e.detail === "atlas";
    if (active) requestAnimationFrame(resize);
    else tipEl.hidden = true;
  });
  active = !document.getElementById("view-atlas").hidden;
  requestAnimationFrame(loop);
}

boot().catch((err) => {
  console.error(err);
  document.getElementById("atlas-fallback").hidden = false;
});
