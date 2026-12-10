/* The Atlas: every housing scheme in Ireland as a column on a 3D island.
   Height = homes, colour = chance of planning. Hover to read, click to fly in. */
import * as T from "three";

const stage = document.getElementById("atlas-stage");
const tipEl = document.getElementById("tooltip");
const card = document.getElementById("atlas-card");
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
const DUBLIN = { x: 115.8, y: -15.3 }; // ITM km relative to (600, 750)

const ISLAND_TOP = 2.8;
const STATUS_WORDS = { pending: "Waiting for a decision", granted: "Granted", refused: "Refused", split: "Part granted", withdrawn: "Withdrawn", invalid: "Invalid" };

let renderer, scene, camera, controls, columns, glows, marker, hemi, sun, islandMat, coastMat, ringMats = [];
let map = null, n = 0, heights, colors, visible, delays;
let active = true, hover = -1, selected = -1, filter = "all";
let intro = { t0: 0, running: false };
let fly = null;
const tmp = new T.Object3D();
const c1 = new T.Color(), c2 = new T.Color();
const pointer = new T.Vector2();
const ray = new T.Raycaster();

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const isDark = () => css("color-scheme") === "dark";
const pct = (v) => `${Math.round(v * 100)}%`;
const int = (v) => Math.round(v).toLocaleString("en-IE");
const ease = (k) => 1 - Math.pow(1 - k, 3);
const easeInOut = (k) => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);

function webglOK() {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch (_) { return false; }
}

/* ------------------------------------------------------------ colour ramp */
function rampColor(p, out) {
  // heather (likely refused) -> neutral stone -> moss (likely granted)
  const lo = css("--heather"), mid = css("--ramp-mid"), hi = css("--moss");
  if (p <= 0.55) {
    const k = Math.max(0, Math.min(1, (p - 0.35) / 0.2));
    return out.set(lo).lerp(c2.set(mid), k);
  }
  const k = Math.max(0, Math.min(1, (p - 0.55) / 0.2));
  return out.set(mid).lerp(c2.set(hi), k);
}

/* ------------------------------------------------------------ scene */
function buildIsland(outline) {
  const group = new T.Group();
  const shapes = outline.polygons.map((poly) => {
    const pts = (ring) => ring.map(([x, y]) => new T.Vector2((x - 600000) / 1000, (y - 750000) / 1000));
    const shape = new T.Shape(pts(poly[0]));
    poly.slice(1).forEach((h) => shape.holes.push(new T.Path(pts(h))));
    return shape;
  });
  const geo = new T.ExtrudeGeometry(shapes, { depth: 2.2, bevelEnabled: true, bevelThickness: 0.6, bevelSize: 0.5, bevelSegments: 2, curveSegments: 1 });
  islandMat = new T.MeshStandardMaterial({ roughness: 0.95, metalness: 0 });
  const mesh = new T.Mesh(geo, islandMat);
  mesh.rotation.x = -Math.PI / 2;
  group.add(mesh);

  // coastline on top, and "sea contours" around the main island, like a chart
  coastMat = new T.LineBasicMaterial({ transparent: true, opacity: 0.55 });
  const main = outline.polygons[0][0].map(([x, y]) => [(x - 600000) / 1000, (y - 750000) / 1000]);
  outline.polygons.forEach((poly) => {
    const pts = poly[0].map(([x, y]) => new T.Vector3((x - 600000) / 1000, ISLAND_TOP + 0.02, -(y - 750000) / 1000));
    group.add(new T.LineLoop(new T.BufferGeometry().setFromPoints(pts), coastMat));
  });
  let cx = 0, cy = 0;
  main.forEach(([x, y]) => { cx += x; cy += y; });
  cx /= main.length; cy /= main.length;
  [1.03, 1.07, 1.12, 1.18, 1.26].forEach((s, i) => {
    const m = new T.LineBasicMaterial({ transparent: true, opacity: 0.32 - i * 0.05 });
    ringMats.push(m);
    const pts = main.filter((_, j) => j % 2 === 0).map(([x, y]) => new T.Vector3(cx + (x - cx) * s, 0, -(cy + (y - cy) * s)));
    group.add(new T.LineLoop(new T.BufferGeometry().setFromPoints(pts), m));
  });
  scene.add(group);
  return { cx, cy };
}

function buildColumns(m) {
  map = m;
  n = m.rows.length;
  heights = new Float32Array(n);
  colors = [];
  visible = new Uint8Array(n).fill(1);
  delays = new Float32Array(n);
  let maxD = 1;
  m.rows.forEach((r, i) => {
    heights[i] = 1.6 + Math.sqrt(r[4]) * 1.35;
    const d = Math.hypot(r[2] - DUBLIN.x, r[3] - DUBLIN.y);
    delays[i] = d;
    maxD = Math.max(maxD, d);
  });
  delays.forEach((d, i) => { delays[i] = (d / maxD) * 0.55 + Math.random() * 0.08; });

  const geo = new T.CylinderGeometry(0.62, 0.62, 1, 6, 1);
  geo.translate(0, 0.5, 0);
  const mat = new T.MeshStandardMaterial({ roughness: 0.5, metalness: 0.05 });
  columns = new T.InstancedMesh(geo, mat, n);
  const gGeo = new T.CircleGeometry(1.7, 24);
  gGeo.rotateX(-Math.PI / 2);
  const gMat = new T.MeshBasicMaterial({ transparent: true, depthWrite: false });
  glows = new T.InstancedMesh(gGeo, gMat, n);
  glows.renderOrder = 1;
  for (let i = 0; i < n; i++) {
    rampColor(m.rows[i][5], c1);
    colors.push(c1.clone());
    columns.setColorAt(i, c1);
    glows.setColorAt(i, c1);
  }
  setMatrices(reduce ? 1 : 0);
  scene.add(glows, columns);

  const ring = new T.RingGeometry(1.7, 2.3, 48);
  ring.rotateX(-Math.PI / 2);
  marker = new T.Mesh(ring, new T.MeshBasicMaterial({ transparent: true, opacity: 0.95, depthWrite: false }));
  marker.visible = false;
  marker.renderOrder = 2;
  scene.add(marker);
}

function setMatrices(t) {
  for (let i = 0; i < n; i++) {
    const r = map.rows[i];
    const k = t >= 1 ? 1 : ease(Math.max(0, Math.min(1, (t - delays[i]) / 0.4)));
    const show = visible[i] ? 1 : 0;
    const grow = i === hover ? 1.18 : 1;
    tmp.position.set(r[2], ISLAND_TOP, -r[3]);
    tmp.scale.set(grow, Math.max(0.0001, heights[i] * k * show), grow);
    tmp.updateMatrix();
    columns.setMatrixAt(i, tmp.matrix);
    tmp.position.y = ISLAND_TOP + 0.03;
    tmp.scale.set(show * k + 0.0001, 1, show * k + 0.0001);
    tmp.updateMatrix();
    glows.setMatrixAt(i, tmp.matrix);
  }
  columns.instanceMatrix.needsUpdate = true;
  glows.instanceMatrix.needsUpdate = true;
  columns.computeBoundingSphere();
}

function applyTheme() {
  if (!scene) return;
  const dark = isDark();
  islandMat.color.set(dark ? "#1d2c26" : "#eef2ed");
  islandMat.emissive.set(dark ? "#0b1411" : "#000000");
  coastMat.color.set(dark ? "#7f988b" : "#90a097");
  ringMats.forEach((m) => m.color.set(dark ? "#5f776b" : "#9fb0a6"));
  hemi.color.set(dark ? "#c9dbd1" : "#ffffff");
  hemi.groundColor.set(dark ? "#0c1512" : "#b9c4bd");
  hemi.intensity = dark ? 1.25 : 1.7;
  sun.intensity = dark ? 1.3 : 2.1;
  glows.material.blending = dark ? T.AdditiveBlending : T.NormalBlending;
  glows.material.opacity = dark ? 0.2 : 0.16;
  glows.material.needsUpdate = true;
  marker.material.color.set(css("--gorse"));
  for (let i = 0; i < n; i++) {
    rampColor(map.rows[i][5], c1);
    colors[i].copy(c1);
    columns.setColorAt(i, i === hover || i === selected ? c2.set(css("--gorse")) : c1);
    glows.setColorAt(i, c1);
  }
  columns.instanceColor.needsUpdate = true;
  glows.instanceColor.needsUpdate = true;
  scene.fog = new T.Fog(css("--bg"), 700, 1700);
}

/* ------------------------------------------------------------ camera */
function flyTo(target, distance, ms = 1200) {
  controls.autoRotate = false;
  const dir = camera.position.clone().sub(controls.target).normalize();
  if (dir.y < 0.6) { dir.y = 0.8; dir.normalize(); }
  const endPos = target.clone().add(dir.multiplyScalar(distance));
  fly = { t0: performance.now(), ms: reduce ? 1 : ms, fromPos: camera.position.clone(), toPos: endPos, fromT: controls.target.clone(), toT: target.clone() };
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
  const hit = ray.intersectObject(columns, false).find((h) => visible[h.instanceId]);
  return hit ? hit.instanceId : -1;
}

function paint(i, on) {
  if (i < 0) return;
  columns.setColorAt(i, on ? c2.set(css("--gorse")) : colors[i]);
  columns.instanceColor.needsUpdate = true;
}

function setHover(i, ev) {
  if (i !== hover) {
    if (hover !== selected) paint(hover, false);
    hover = i;
    paint(hover, true);
    if (!intro.running) setMatrices(1);
    renderer.domElement.style.cursor = i >= 0 ? "pointer" : "grab";
  }
  if (i < 0) { tipEl.hidden = true; return; }
  const r = map.rows[i];
  tipEl.innerHTML = `<strong>${esc(cap(r[9]).slice(0, 90))}${r[9].length > 90 ? "…" : ""}</strong>
    <div class="tt-row"><span>${esc(map.councils[r[1]])}</span></div>
    <div class="tt-row"><span>Homes</span><span>${int(r[4])}</span></div>
    <div class="tt-row"><span>Chance of planning</span><span>${pct(r[5])}</span></div>
    <div class="tt-row"><span>Status</span><span>${esc(STATUS_WORDS[map.statuses[r[6]]] || "")}</span></div>`;
  tipEl.hidden = false;
  const tr = tipEl.getBoundingClientRect();
  let left = ev.clientX + 16, top = ev.clientY - tr.height - 14;
  if (left + tr.width > innerWidth - 8) left = ev.clientX - tr.width - 16;
  if (top < 70) top = ev.clientY + 18;
  tipEl.style.left = `${left}px`;
  tipEl.style.top = `${top}px`;
}

const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");

function summary(i) {
  const r = map.rows[i];
  return {
    app_id: r[0], council: map.councils[r[1]], description: r[9], units: r[4], p_approval: r[5],
    status: map.statuses[r[6]], median_decision_months: r[7], received: r[8], source: r[10] ? "shd" : "council",
  };
}

function select(i) {
  if (selected >= 0 && selected !== hover) paint(selected, false);
  selected = i;
  if (i < 0) { marker.visible = false; card.hidden = true; document.body.classList.remove("atlas-focus"); return; }
  paint(i, true);
  const r = map.rows[i];
  marker.position.set(r[2], ISLAND_TOP + 0.06, -r[3]);
  marker.visible = true;
  flyTo(new T.Vector3(r[2], ISLAND_TOP, -r[3]), 150);
  document.body.classList.add("atlas-focus");
  const s = summary(i);
  document.getElementById("ac-meta").textContent = `${s.council}, reference ${s.app_id.split("/").pop()}`;
  const t = cap(s.description);
  document.getElementById("ac-title").textContent = t.length > 120 ? `${t.slice(0, 117).trim()}…` : t;
  document.getElementById("ac-p").textContent = pct(s.p_approval);
  const ring = document.getElementById("ac-ring");
  ring.style.setProperty("--p", `${(s.p_approval * 360).toFixed(1)}deg`);

  const facts = [
    ["Homes", int(s.units)],
    ["Status", STATUS_WORDS[s.status] || s.status],
    ["Lodged", new Date(s.received).toLocaleDateString("en-IE", { day: "numeric", month: "short", year: "numeric" })],
    ["Typical decision", s.median_decision_months != null ? `month ${s.median_decision_months}` : "over 5 years"],
  ];
  if (s.source === "shd") facts.push(["Route", "Fast-track SHD"]);
  document.getElementById("ac-facts").innerHTML = facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("");
  card.hidden = false;
}

function underwrite(i) {
  window.dispatchEvent(new CustomEvent("pa:underwrite", { detail: i >= 0 ? summary(i) : null }));
}

function setFilter(f) {
  filter = f;
  document.querySelectorAll("[data-atlas-filter]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.atlasFilter === f)));
  for (let i = 0; i < n; i++) visible[i] = f === "all" || map.statuses[map.rows[i][6]] === "pending" ? 1 : 0;
  if (selected >= 0 && !visible[selected]) select(-1);
  setMatrices(1);
}

/* ------------------------------------------------------------ stats */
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
  camera.aspect = w / h;
  // On wide screens, centre the island in the space right of the intro panel.
  if (w > 920) camera.setViewOffset(w, h, -Math.min(250, w * 0.17), 0, w, h);
  else camera.clearViewOffset();
  camera.updateProjectionMatrix();
}

function loop(now) {
  requestAnimationFrame(loop);
  if (!active || document.hidden) return;
  if (intro.running) {
    const t = (now - intro.t0) / 1800;
    setMatrices(Math.min(1, t));
    if (t >= 1) intro.running = false;
  }
  stepFly(now);
  if (marker.visible && !reduce) {
    const s = 1 + 0.12 * Math.sin(now / 320);
    marker.scale.set(s, 1, s);
  }
  controls.update();
  renderer.render(scene, camera);
}

/* ------------------------------------------------------------ boot */
async function boot() {
  const mapReq = fetch("/v1/map").then((r) => r.json());
  if (!webglOK()) {
    document.getElementById("atlas-fallback").hidden = false;
    renderStats((await mapReq).summary);
    return;
  }
  renderer = new T.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.outputColorSpace = T.SRGBColorSpace;
  renderer.domElement.style.cursor = "grab";
  stage.appendChild(renderer.domElement);

  scene = new T.Scene();
  camera = new T.PerspectiveCamera(30, 1, 1, 6000);
  hemi = new T.HemisphereLight("#ffffff", "#b9c4bd", 1.7);
  sun = new T.DirectionalLight("#ffffff", 2.1);
  sun.position.set(-300, 500, 200);
  scene.add(hemi, sun);

  const [outline, m] = await Promise.all([fetch("/static/ireland-itm.json").then((r) => r.json()), mapReq]);
  const { cx, cy } = buildIsland(outline);
  buildColumns(m);
  renderStats(m.summary);
  applyTheme();

  controls = new T.OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.07;
  controls.minDistance = 25;
  controls.maxDistance = 1200;
  controls.maxPolarAngle = 1.2;
  controls.autoRotate = !reduce;
  controls.autoRotateSpeed = 0.28;
  controls.target.set(cx + 20, 0, -cy);
  const narrow = innerWidth < 920;
  camera.position.set(cx + 20 - 165, narrow ? 860 : 560, -cy + (narrow ? 780 : 560));
  if (!reduce) {
    const end = camera.position.clone();
    camera.position.set(end.x * 1.6, end.y * 1.9, end.z * 1.6);
    fly = { t0: performance.now(), ms: 2200, fromPos: camera.position.clone(), toPos: end, fromT: controls.target.clone(), toT: controls.target.clone() };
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
  el.addEventListener("pointerleave", () => { setHover(-1, null); });
  el.addEventListener("pointerup", (e) => {
    if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 6) {
      const i = pick(e);
      if (i >= 0) select(i);
    }
    down = null;
  });

  document.getElementById("atlas-close").addEventListener("click", () => select(-1));
  document.getElementById("ac-go").addEventListener("click", () => underwrite(selected));
  document.getElementById("atlas-start").addEventListener("click", () => underwrite(selected));
  document.getElementById("atlas-dublin").addEventListener("click", () => flyTo(new T.Vector3(DUBLIN.x, 0, -DUBLIN.y), 170, 1600));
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
