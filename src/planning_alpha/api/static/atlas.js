/* The Atlas: a ridgeline map of Ireland's housing pipeline.
   Every line is a west-to-east slice of the island. Where homes are planned the line rises;
   its colour is the chance those homes get planning. Lines exist only over land, so the
   gaps between them draw the coast. Plain canvas 2D, crisp at any pixel density. */

const stage = document.getElementById("atlas-stage");
const tipEl = document.getElementById("tooltip");
const card = document.getElementById("atlas-card");
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

const LINE_KM = 3.2;      // distance between slices (north-south)
const STEP_KM = 0.8;      // sample spacing along a slice
const SIGMA_KM = 2.6;     // smoothing of each scheme's ridge
const TILT = 0.6;         // vertical squash for the oblique view
const AREA_KM = 4.5;      // hover / click radius
const STATUS_WORDS = { pending: "Waiting", granted: "Granted", refused: "Refused", split: "Part granted", withdrawn: "Withdrawn", invalid: "Invalid", unrecorded: "No decision on record" };

const canvas = document.createElement("canvas");
const ctx = canvas.getContext("2d");
stage.appendChild(canvas);

let map = null, outline = null, filter = "all";
let lines = [];
let bbox = null, dMax = 1, peaks = [];
let view = { scale: 1, ox: 0, oy: 0, peakPx: 100, w: 0, h: 0, dpr: 1 };
let reveal = reduce ? 1 : 0, t0 = 0;
let hoverPt = null, selected = null;
let colors = {};
let raf = 0;

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const pct = (v) => `${Math.round(v * 100)}%`;
const int = (v) => Math.round(v).toLocaleString("en-IE");
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");
const short = (c) => c.replace(" County Council", "").replace(" City Council", " City").replace("Dun Laoghaire Rathdown", "Dún Laoghaire");
const ease = (k) => 1 - Math.pow(1 - k, 3);

/* ------------------------------------------------------------ colour */
function hexToRgb(h) {
  const v = h.replace("#", "");
  const n = parseInt(v.length === 3 ? v.split("").map((c) => c + c).join("") : v, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
function mixRgb(a, b, k) { return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k]; }
// Colour breaks come from the data: the lowest tenth of odds is full heather, the middle is
// neutral, the top tenth is full moss. The legend shows the actual numbers.
let breaks = { lo: 0.4, mid: 0.55, hi: 0.7 };
function setBreaks() {
  const ps = map.rows.map((r) => r[5]).sort((a, b) => a - b);
  const q = (k) => ps[Math.min(ps.length - 1, Math.floor(k * ps.length))];
  breaks = { lo: q(0.1), mid: q(0.5), hi: q(0.9) };
  const labels = document.querySelectorAll(".ramp-labels span");
  if (labels.length === 3) {
    labels[0].textContent = `${pct(breaks.lo)} or less`;
    labels[1].textContent = pct(breaks.mid);
    labels[2].textContent = `${pct(breaks.hi)} or more`;
  }
}
function ramp(p) {
  const { lo, mid, hi } = breaks;
  if (p <= mid) return mixRgb(colors.heather, colors.mid, Math.max(0, Math.min(1, (p - lo) / Math.max(1e-6, mid - lo))));
  return mixRgb(colors.mid, colors.moss, Math.max(0, Math.min(1, (p - mid) / Math.max(1e-6, hi - mid))));
}
const rgba = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
function readColors() {
  colors = {
    heather: hexToRgb(css("--heather")), mid: hexToRgb(css("--ramp-mid")), moss: hexToRgb(css("--moss")),
    ink: hexToRgb(css("--ink")), gorse: hexToRgb(css("--gorse")),
    dark: css("color-scheme") === "dark",
  };
}

/* ------------------------------------------------------------ geometry */
function landIntervals(yKm) {
  const xs = [];
  for (const poly of outline) {
    for (const ring of poly) {
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const [x1, y1] = ring[i], [x2, y2] = ring[j];
        if ((y1 > yKm) !== (y2 > yKm)) xs.push(x1 + ((yKm - y1) / (y2 - y1)) * (x2 - x1));
      }
    }
  }
  xs.sort((a, b) => a - b);
  const out = [];
  for (let i = 0; i + 1 < xs.length; i += 2) if (xs[i + 1] - xs[i] > 0.6) out.push([xs[i], xs[i + 1]]);
  return out;
}

function build() {
  const rows = map.rows.filter((r) => filter === "all" || map.statuses[r[6]] === "pending");
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  outline.forEach((poly) => poly[0].forEach(([x, y]) => {
    minX = Math.min(minX, x); maxX = Math.max(maxX, x); minY = Math.min(minY, y); maxY = Math.max(maxY, y);
  }));
  bbox = { minX, maxX, minY, maxY };
  const nx = Math.ceil((maxX - minX) / STEP_KM) + 1;
  lines = [];
  for (let y = maxY - LINE_KM / 2; y > minY; y -= LINE_KM) {
    lines.push({ y, intervals: landIntervals(y), d: new Float32Array(nx), pw: new Float32Array(nx) });
  }
  const reach = SIGMA_KM * 3;
  for (const r of rows) {
    const x = r[2], y = r[3], homes = r[4], p = r[5];
    const j0 = Math.max(0, Math.floor((maxY - LINE_KM / 2 - (y + reach)) / LINE_KM));
    const j1 = Math.min(lines.length - 1, Math.ceil((maxY - LINE_KM / 2 - (y - reach)) / LINE_KM));
    const i0 = Math.max(0, Math.floor((x - reach - minX) / STEP_KM));
    const i1 = Math.min(nx - 1, Math.ceil((x + reach - minX) / STEP_KM));
    for (let j = j0; j <= j1; j++) {
      const dy = lines[j].y - y;
      const wy = Math.exp(-(dy * dy) / (2 * SIGMA_KM * SIGMA_KM));
      if (wy < 0.01) continue;
      const L = lines[j];
      for (let i = i0; i <= i1; i++) {
        const dx = minX + i * STEP_KM - x;
        const w = homes * wy * Math.exp(-(dx * dx) / (2 * SIGMA_KM * SIGMA_KM));
        L.d[i] += w;
        L.pw[i] += w * p;
      }
    }
  }
  const all = [];
  lines.forEach((L) => L.d.forEach((v) => { if (v > 0) all.push(v); }));
  all.sort((a, b) => a - b);
  dMax = all.length ? all[Math.floor(all.length * 0.997)] || all[all.length - 1] : 1;
  findPeaks(rows);
}

function findPeaks(rows) {
  const cand = [];
  lines.forEach((L, j) => {
    for (let i = 1; i < L.d.length - 1; i++) {
      if (L.d[i] > dMax * 0.25 && L.d[i] >= L.d[i - 1] && L.d[i] >= L.d[i + 1]) cand.push({ j, i, d: L.d[i] });
    }
  });
  cand.sort((a, b) => b.d - a.d);
  peaks = [];
  for (const c of cand) {
    const x = bbox.minX + c.i * STEP_KM, y = lines[c.j].y;
    if (peaks.some((p) => Math.hypot(p.x - x, p.y - y) < 32)) continue;
    const near = {};
    for (const r of rows) {
      if (Math.hypot(r[2] - x, r[3] - y) < 8) near[r[1]] = (near[r[1]] || 0) + r[4];
    }
    const top = Object.entries(near).sort((a, b) => b[1] - a[1])[0];
    if (top) peaks.push({ x, y, j: c.j, label: short(map.councils[+top[0]]) });
    if (peaks.length >= 5) break;
  }
}

/* ------------------------------------------------------------ layout */
function layout() {
  const w = stage.clientWidth, h = stage.clientHeight;
  if (!w || !h || !bbox) return;
  const dpr = Math.min(devicePixelRatio || 1, 3);
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  canvas.style.width = `${w}px`;
  canvas.style.height = `${h}px`;
  const narrow = w < 920;
  const left = narrow ? 16 : Math.min(520, w * 0.36);
  const intro = document.querySelector(".atlas-intro");
  const top = narrow && intro ? intro.offsetTop + intro.offsetHeight + 56 : 110;
  const right = narrow ? 16 : 56;
  const bottom = narrow ? 90 : 40;
  const rw = w - left - right, rh = h - top - bottom;
  const kmW = bbox.maxX - bbox.minX, kmH = (bbox.maxY - bbox.minY) * TILT;
  const peakShare = 0.24;
  const scale = Math.min(rw / kmW, (rh * (1 - peakShare)) / kmH);
  const usedW = kmW * scale, usedH = kmH * scale;
  view = {
    w, h, dpr, scale,
    ox: left + (rw - usedW) / 2 - bbox.minX * scale,
    oy: top + rh * peakShare + (rh * (1 - peakShare) - usedH) / 2,
    peakPx: Math.max(60, rh * 0.3),
  };
}
const sx = (xKm) => view.ox + xKm * view.scale;
const syBase = (yKm) => view.oy + (bbox.maxY - yKm) * TILT * view.scale;
const lift = (d) => Math.pow(Math.min(1.25, d / dMax), 0.55);

/* ------------------------------------------------------------ draw */
function lineReveal(j) {
  if (reveal >= 1) return 1;
  const k = reveal * 1.5 - (j / lines.length) * 0.5;
  return ease(Math.max(0, Math.min(1, k)));
}

function draw() {
  raf = 0;
  const { dpr } = view;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, view.w, view.h);
  if (!lines.length) return;
  const muted = colors.dark ? 0.26 : 0.3;
  const lw = Math.max(0.8, Math.min(1.5, view.scale * 0.55));
  const hoverJ = hoverPt ? hoverPt.j : -1;
  const selJ = selected ? selected.j : -1;

  for (let j = 0; j < lines.length; j++) {
    const L = lines[j];
    const k = lineReveal(j);
    if (k <= 0) continue;
    const base = syBase(L.y);
    for (const [x0, x1] of L.intervals) {
      const i0 = Math.max(0, Math.ceil((x0 - bbox.minX) / STEP_KM));
      const i1 = Math.min(L.d.length - 1, Math.floor((x1 - bbox.minX) / STEP_KM));
      if (i1 <= i0) continue;
      const pts = [];
      for (let i = i0; i <= i1; i++) {
        const xKm = bbox.minX + i * STEP_KM;
        const edge = Math.min(1, (xKm - x0) / 2, (x1 - xKm) / 2);
        pts.push([sx(xKm), base - lift(L.d[i]) * view.peakPx * k * Math.max(0, edge)]);
      }
      // erase whatever lies behind this ridge, then stroke it
      ctx.globalCompositeOperation = "destination-out";
      ctx.beginPath();
      ctx.moveTo(pts[0][0], base + 1);
      pts.forEach(([x, y]) => ctx.lineTo(x, y));
      ctx.lineTo(pts[pts.length - 1][0], base + 1);
      ctx.closePath();
      ctx.fill();
      ctx.globalCompositeOperation = "source-over";

      const grad = ctx.createLinearGradient(pts[0][0], 0, pts[pts.length - 1][0], 0);
      const n = i1 - i0;
      const stops = Math.min(48, n);
      for (let s = 0; s <= stops; s++) {
        const i = i0 + Math.round((s / stops) * n);
        const a = Math.min(1, lift(L.d[i]) * 3.2);
        const p = L.d[i] > 0 ? L.pw[i] / L.d[i] : 0.6;
        const c = mixRgb(colors.ink, ramp(p), a);
        grad.addColorStop(s / stops, rgba(c, muted + (1 - muted) * a));
      }
      ctx.strokeStyle = grad;
      ctx.lineWidth = j === hoverJ || j === selJ ? lw * 2.2 : lw;
      ctx.lineJoin = "round";
      let peak = 0;
      for (let i = i0; i <= i1; i++) peak = Math.max(peak, L.d[i]);
      const glow = colors.dark && lift(peak) > 0.18;
      if (glow) { ctx.shadowColor = rgba(colors.moss, 0.55); ctx.shadowBlur = 10; }
      ctx.beginPath();
      pts.forEach(([x, y], q) => (q ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.stroke();
      if (glow) { ctx.shadowBlur = 0; ctx.shadowColor = "transparent"; }
    }
  }
  drawPeaks();
  drawMarker(hoverPt, false);
  drawMarker(selected, true);
}

function curveY(j, xKm) {
  const L = lines[j];
  const i = Math.round((xKm - bbox.minX) / STEP_KM);
  if (i < 0 || i >= L.d.length) return null;
  if (!L.intervals.some(([a, b]) => xKm >= a && xKm <= b)) return null;
  return syBase(L.y) - lift(L.d[i]) * view.peakPx * lineReveal(j);
}

function drawPeaks() {
  if (reveal < 1) return;
  ctx.font = `600 12.5px "Mona Sans", system-ui, sans-serif`;
  ctx.textAlign = "center";
  const placed = [];
  for (const p of peaks) {
    const x = sx(p.x), y = curveY(p.j, p.x);
    if (y == null) continue;
    const w = ctx.measureText(p.label).width + 16;
    if (placed.some((q) => Math.abs(q.x - x) < (q.w + w) / 2 + 12 && Math.abs(q.y - y) < 60)) continue;
    placed.push({ x, y, w });
    ctx.strokeStyle = rgba(colors.ink, 0.45);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, y - 6);
    ctx.lineTo(x, y - 26);
    ctx.stroke();
    ctx.fillStyle = rgba(colors.ink, 0.85);
    ctx.fillText(p.label, x, y - 32);
  }
}

function drawMarker(pt, strong) {
  if (!pt) return;
  const x = sx(pt.x), y = curveY(pt.j, pt.x);
  if (y == null) return;
  ctx.beginPath();
  ctx.arc(x, y, strong ? 7 : 5, 0, Math.PI * 2);
  ctx.fillStyle = rgba(colors.gorse, 1);
  ctx.fill();
  ctx.lineWidth = 2.5;
  ctx.strokeStyle = colors.dark ? "rgba(12,21,18,0.9)" : "rgba(255,255,255,0.95)";
  ctx.stroke();
  if (strong) {
    ctx.beginPath();
    ctx.arc(x, y, 14, 0, Math.PI * 2);
    ctx.strokeStyle = rgba(colors.gorse, 0.45);
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }
}

function schedule() { if (!raf) raf = requestAnimationFrame(draw); }

function animateIn() {
  if (reduce) { reveal = 1; schedule(); return; }
  reveal = 0;
  t0 = performance.now();
  const step = (now) => {
    reveal = Math.min(1, (now - t0) / 2200);
    draw();
    if (reveal < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/* ------------------------------------------------------------ interaction */
function locate(mx, my) {
  if (!lines.length) return null;
  const xKm = (mx - view.ox) / view.scale;
  if (xKm < bbox.minX || xKm > bbox.maxX) return null;
  const ys = lines.map((_, j) => curveY(j, xKm));
  const base = (j) => syBase(lines[j].y);
  // Ridges are drawn back (north, j = 0) to front (south) and each one hides what is behind
  // it. So the visible ridge under the pointer is the front-most one whose silhouette (from
  // its curve down to its baseline) contains the pointer, give or take 3 px for thin lines.
  for (let j = lines.length - 1; j >= 0; j--) {
    const y = ys[j];
    if (y == null) continue;
    if (my >= y - 3 && my <= base(j) + 2) return { j, x: xKm, y: lines[j].y };
  }
  // In a gap between lines: the nearest curve that is not hidden behind a nearer ridge.
  const hidden = (j, y) => {
    for (let k = j + 1; k < lines.length; k++) if (ys[k] != null && ys[k] < y - 1 && base(k) + 1 >= y) return true;
    return false;
  };
  let best = null, bestD = 8;
  for (let j = 0; j < lines.length; j++) {
    const y = ys[j];
    if (y == null) continue;
    const d = Math.abs(y - my);
    if (d < bestD && !hidden(j, y)) { best = j; bestD = d; }
  }
  return best == null ? null : { j: best, x: xKm, y: lines[best].y };
}

function areaRows(pt) {
  const out = [];
  map.rows.forEach((r, i) => {
    if (filter === "pending" && map.statuses[r[6]] !== "pending") return;
    if (Math.hypot(r[2] - pt.x, r[3] - pt.y) <= AREA_KM) out.push(i);
  });
  out.sort((a, b) => map.rows[b][4] - map.rows[a][4]);
  return out;
}

function areaStats(idx) {
  let homes = 0, pw = 0, waiting = 0, live = 0;
  const councils = {};
  idx.forEach((i) => {
    const r = map.rows[i];
    homes += r[4];
    pw += r[4] * r[5];
    if (map.statuses[r[6]] === "pending") waiting += 1;
    if (r[11]) live += 1;
    councils[map.councils[r[1]]] = (councils[map.councils[r[1]]] || 0) + r[4];
  });
  const council = Object.entries(councils).sort((a, b) => b[1] - a[1])[0]?.[0] || "";
  const meds = idx.map((i) => map.rows[i][7]).filter((v) => v != null).sort((a, b) => a - b);
  return { homes, p: homes ? pw / homes : null, waiting, live, council, median: meds.length ? meds[Math.floor(meds.length / 2)] : null };
}

function showTip(pt, ev) {
  const idx = areaRows(pt);
  if (!idx.length) {
    tipEl.innerHTML = `<strong>No schemes of 10+ homes nearby</strong>`;
  } else {
    const s = areaStats(idx);
    tipEl.innerHTML = `<strong>Around ${esc(short(s.council))}</strong>
      <div class="tt-row"><span>Schemes within ${AREA_KM} km</span><span>${idx.length}</span></div>
      <div class="tt-row"><span>Homes</span><span>${int(s.homes)}</span></div>
      <div class="tt-row"><span>Chance of planning</span><span>${pct(s.p)}</span></div>
      <div class="tt-row"><span>Waiting for a decision</span><span>${s.waiting}</span></div>
      ${s.live ? `<div class="tt-row"><span>Odds updated after a further-info request</span><span>${s.live}</span></div>` : ""}`;
  }
  tipEl.hidden = false;
  const tr = tipEl.getBoundingClientRect();
  let left = ev.clientX + 16, top = ev.clientY - tr.height - 14;
  if (left + tr.width > innerWidth - 8) left = ev.clientX - tr.width - 16;
  if (top < 70) top = ev.clientY + 18;
  tipEl.style.left = `${left}px`;
  tipEl.style.top = `${top}px`;
}

function summary(i) {
  const r = map.rows[i];
  return {
    app_id: r[0], council: map.councils[r[1]], description: r[9], units: r[4], p_approval: r[5],
    status: map.statuses[r[6]], median_decision_months: r[7], received: r[8], source: r[10] ? "shd" : "council",
  };
}

function select(pt) {
  selected = pt;
  if (!pt) { card.hidden = true; document.body.classList.remove("atlas-focus"); schedule(); return; }
  const idx = areaRows(pt);
  if (!idx.length) { selected = null; card.hidden = true; schedule(); return; }
  const s = areaStats(idx);
  selected.rows = idx;
  document.body.classList.add("atlas-focus");
  document.getElementById("ac-meta").textContent = `Within ${AREA_KM} km, ${short(s.council)}`;
  document.getElementById("ac-title").textContent = `${idx.length} scheme${idx.length > 1 ? "s" : ""}, ${int(s.homes)} homes`;
  document.getElementById("ac-p").textContent = pct(s.p);
  document.getElementById("ac-p-note").textContent = "chance of planning, weighted by homes";
  document.getElementById("ac-ring").style.setProperty("--p", `${(s.p * 360).toFixed(1)}deg`);
  document.getElementById("ac-facts").innerHTML = [
    ["Waiting for a decision", `${s.waiting} of ${idx.length}`],
    ...(s.live ? [["Live odds", `${s.live} after further info`]] : []),
    ["Typical decision", s.median != null ? `month ${s.median}` : "over 5 years"],
  ].map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("");
  document.getElementById("ac-body").scrollTop = 0; // a new area starts at the top
  document.getElementById("ac-list").innerHTML = idx.slice(0, 8).map((ri) => {
    const r = map.rows[ri];
    return `<li><button type="button" data-row="${ri}">
      <span class="acl-d">${esc(cap(r[9]).slice(0, 84))}${r[9].length > 84 ? "…" : ""}</span>
      <span class="acl-m"><span>${int(r[4])} homes</span><span>${esc(STATUS_WORDS[map.statuses[r[6]]] || "")}</span><span class="acl-p"><i style="--w:${Math.round(r[5] * 100)}%"></i>${pct(r[5])}${r[11] ? `<b class="live-tag" title="Updated after the council asked for further information">live</b>` : ""}</span></span>
    </button></li>`;
  }).join("") + (idx.length > 8 ? `<li class="acl-more">and ${idx.length - 8} more in Underwrite</li>` : "");
  const go = document.getElementById("ac-go");
  go.textContent = map.statuses[map.rows[bestRow(idx)][6]] === "pending" ? "Underwrite the largest waiting scheme" : "Underwrite the largest scheme";
  card.hidden = false;
  schedule();
}

/* The scheme the card's main button opens: the largest one still waiting for a decision,
   because that is where planning risk is live; the largest of all if none is waiting. */
function bestRow(idx) {
  return idx.find((i) => map.statuses[map.rows[i][6]] === "pending") ?? idx[0];
}

function underwriteRow(ri) {
  window.dispatchEvent(new CustomEvent("pa:underwrite", { detail: ri >= 0 ? summary(ri) : null }));
}

function renderStats(s) {
  const el = document.getElementById("atlas-stats");
  const stat = (label, value, small) => `<div><dt>${esc(label)}</dt><dd>${value}${small ? `<small>${esc(small)}</small>` : ""}</dd></div>`;
  el.innerHTML = stat("Schemes", int(s.schemes), `${s.councils} councils`)
    + stat("Homes", int(s.homes), "proposed")
    + stat("Waiting now", int(s.waiting), `${int(s.homes_waiting)} homes`)
    + stat("Chance of planning", pct(s.avg_p), "average");
}

function setFilter(f) {
  filter = f;
  document.querySelectorAll("[data-atlas-filter]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.atlasFilter === f)));
  select(null);
  build();
  animateIn();
}

/* ------------------------------------------------------------ boot */
async function boot() {
  const [o, m] = await Promise.all([
    fetch("/static/ireland-itm.json").then((r) => r.json()),
    fetch("/v1/map").then((r) => r.json()),
  ]);
  outline = o.polygons.map((poly) => poly.map((ring) => ring.map(([x, y]) => [(x - 600000) / 1000, (y - 750000) / 1000])));
  map = m;
  setBreaks();
  renderStats(m.summary);
  document.getElementById("atlas-stats").classList.remove("loading");
  document.getElementById("atlas-loading").classList.add("done");
  readColors();
  build();
  layout();
  animateIn();

  new ResizeObserver(() => { if (stage.clientWidth) { layout(); schedule(); } }).observe(stage);
  canvas.addEventListener("pointermove", (e) => {
    const r = canvas.getBoundingClientRect();
    const pt = locate(e.clientX - r.left, e.clientY - r.top);
    hoverPt = pt;
    canvas.style.cursor = pt ? "pointer" : "default";
    if (pt) showTip(pt, e); else tipEl.hidden = true;
    schedule();
  });
  canvas.addEventListener("pointerleave", () => { hoverPt = null; tipEl.hidden = true; schedule(); });
  canvas.addEventListener("click", (e) => {
    const r = canvas.getBoundingClientRect();
    select(locate(e.clientX - r.left, e.clientY - r.top));
  });

  document.getElementById("atlas-close").addEventListener("click", () => select(null));
  document.getElementById("ac-list").addEventListener("click", (e) => {
    const b = e.target.closest("[data-row]");
    if (b) underwriteRow(+b.dataset.row);
  });
  document.getElementById("ac-go").addEventListener("click", () => { if (selected?.rows?.length) underwriteRow(bestRow(selected.rows)); });
  document.getElementById("atlas-start").addEventListener("click", () => underwriteRow(selected?.rows?.length ? bestRow(selected.rows) : -1));
  document.querySelectorAll("[data-atlas-filter]").forEach((b) => b.addEventListener("click", () => setFilter(b.dataset.atlasFilter)));
  addEventListener("keydown", (e) => { if (e.key === "Escape") select(null); });

  const retheme = () => { readColors(); schedule(); };
  new MutationObserver(retheme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", retheme);
  addEventListener("pa:view", (e) => {
    if (e.detail === "atlas") requestAnimationFrame(() => { layout(); schedule(); });
    else tipEl.hidden = true;
  });
}

/* Read-only hooks for the browser tests (hit-testing against a pixel ID buffer, card
   totals). Nothing in the app uses them. */
window.__atlasTest = {
  ready: () => Boolean(map && lines.length && reveal >= 1),
  view: () => ({ ...view }),
  lines: () => lines.map((L) => ({ y: L.y, intervals: L.intervals })),
  curve: (j, xKm) => curveY(j, xKm),
  base: (j) => syBase(lines[j].y),
  locate: (mx, my) => locate(mx, my),
  selected: () => (selected ? { j: selected.j, x: selected.x, y: selected.y, rows: selected.rows?.length ?? 0 } : null),
  peaks: () => peaks.map((p) => ({ x: sx(p.x), y: curveY(p.j, p.x), label: p.label })),
  areaKm: AREA_KM,
  stepKm: STEP_KM,
  bbox: () => ({ ...bbox }),
};

boot().catch((err) => {
  console.error(err);
  document.getElementById("atlas-loading").classList.add("done");
  document.getElementById("atlas-fallback").hidden = false;
});
