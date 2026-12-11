/* Planning Alpha web app. Plain JavaScript, no build step. Every number comes from the API. */
"use strict";

/* ------------------------------------------------------------------ helpers */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ESC[c]);
const MINUS = "−";
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

const fmt = {
  eur(v, exact = false) {
    if (v == null || !isFinite(v)) return "n/a";
    const sign = v < 0 ? MINUS : "";
    const a = Math.abs(v);
    if (!exact && a >= 1e6) return `${sign}€${(a / 1e6).toFixed(a >= 1e8 ? 0 : 2)}m`;
    if (!exact && a >= 1e4) return `${sign}€${Math.round(a / 1e3).toLocaleString("en-IE")}k`;
    return `${sign}€${Math.round(a).toLocaleString("en-IE")}`;
  },
  pct(v, d = 1) {
    if (v == null || !isFinite(v)) return "n/a";
    const s = (v * 100).toFixed(d);
    return (v < 0 ? MINUS + s.slice(1) : s) + "%";
  },
  mult(v) { return v == null || !isFinite(v) ? "n/a" : `${v.toFixed(2)}x`; },
  pts(v) { const s = (Math.abs(v) * 100).toFixed(1); return `${v < 0 ? MINUS : "+"}${s} pts`; },
  int(v) { return v == null ? "n/a" : Math.round(v).toLocaleString("en-IE"); },
  date(s) { return s ? new Date(s).toLocaleDateString("en-IE", { day: "numeric", month: "short", year: "numeric" }) : ""; },
};

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {},
    ...opts,
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status}).`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
      else if (Array.isArray(body.detail)) msg = body.detail.map((d) => `${d.loc.slice(-1)[0]}: ${d.msg}`).join("; ");
    } catch (_) { /* keep default */ }
    throw new Error(msg);
  }
  return opts.raw ? res : res.json();
}

/* Run fn now if idle; if it is already running, run it once more when it ends. Edits made
   while a slow request is out never queue up behind each other, and the last edit always
   gets a run with the latest inputs. */
function latestOnly(fn) {
  let busy = false, again = false;
  const run = async () => {
    if (busy) { again = true; return; }
    busy = true;
    try { await fn(); } catch (_) { /* fn reports its own errors */ } finally {
      busy = false;
      if (again) { again = false; run(); }
    }
  };
  run.queued = () => again;
  return run;
}

function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

function toast(msg, ms = 3200) {
  const el = $("#toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => { el.hidden = true; }, ms);
}

function getPath(obj, path) { return path.split(".").reduce((o, k) => (o == null ? o : o[k]), obj); }
function setPath(obj, path, v) {
  const keys = path.split(".");
  const last = keys.pop();
  keys.reduce((o, k) => o[k], obj)[last] = v;
}

function countTo(el, to, render, ms = 450) {
  const from = el._value;
  el._value = to;
  if (reduceMotion || from == null || to == null || !isFinite(from) || !isFinite(to)) {
    el.textContent = render(to);
    return;
  }
  const t0 = performance.now();
  const step = (t) => {
    const k = Math.min(1, (t - t0) / ms);
    const e = 1 - Math.pow(1 - k, 3);
    el.textContent = render(from + (to - from) * e);
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

const INFO = `<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.3"/><path d="M8 7.2v4M8 4.9v.1" stroke-linecap="round"/></svg>`;
function infoBtn(term) {
  return `<button type="button" class="info" data-term="${esc(term)}" aria-label="What is ${esc(term)}?">${INFO}</button>`;
}

/* ------------------------------------------------------------------ state */
const S = {
  meta: null,
  req: null,
  defaults: null,
  oddsMode: "model",
  site: null,
  sites: [],
  total: 0,
  offset: 0,
  under: null,
  sim: null,
  simBid: null,
  seq: { under: 0, sim: 0, bid: 0, sites: 0 },
  firstDraw: true,
  reportLoaded: false,
  sizing: null,      // how the deal was sized to the current site, from the server
  edited: false,     // the user changed a deal term since the site was picked
  picked: false,     // the user picked a site before the default one finished loading
  queued: null,      // a site sent from the atlas before the app finished starting
};

/* The atlas can send a site before boot() has finished (slow first load). Catch it now and
   handle it once the app is ready, so a click is never lost. */
addEventListener("pa:underwrite", (e) => {
  S.picked = true;
  if (!S.req) { S.queued = { detail: e.detail }; return; }
  underwriteFromAtlas(e.detail);
});

/* ------------------------------------------------------------------ theme */
const THEME_KEY = "pa-theme";
function applyTheme(choice) {
  document.documentElement.dataset.theme = choice;
  $$("[data-theme-choice]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.themeChoice === choice)));
  try { localStorage.setItem(THEME_KEY, choice); } catch (_) { /* storage off */ }
}
function initTheme() {
  let choice = "auto";
  try { choice = localStorage.getItem(THEME_KEY) || "auto"; } catch (_) { /* storage off */ }
  applyTheme(choice);
  $$("[data-theme-choice]").forEach((b) => b.addEventListener("click", () => applyTheme(b.dataset.themeChoice)));
}

/* ------------------------------------------------------------------ landscape contours */
function drawContours() {
  const svg = $("#contours");
  const W = 1600, H = 1000;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  let seed = 20251218;
  const rnd = () => ((seed = (seed * 1664525 + 1013904223) % 4294967296) / 4294967296);
  const hills = [
    { x: 260, y: 220, rings: 16, base: 30, step: 34 },
    { x: 1330, y: 760, rings: 18, base: 26, step: 36 },
    { x: 980, y: 140, rings: 9, base: 20, step: 30 },
  ];
  const paths = [];
  for (const h of hills) {
    const ph = [rnd() * 6.28, rnd() * 6.28, rnd() * 6.28, rnd() * 6.28];
    for (let k = 0; k < h.rings; k++) {
      const r = h.base + k * h.step;
      const amp = 0.08 + k * 0.012;
      const pts = [];
      const n = 48;
      for (let i = 0; i < n; i++) {
        const a = (i / n) * Math.PI * 2;
        const wob = 1 + amp * Math.sin(2 * a + ph[0] + k * 0.15) + amp * 0.6 * Math.sin(3 * a + ph[1])
          + amp * 0.35 * Math.sin(5 * a + ph[2] + k * 0.3) + 0.05 * Math.sin(7 * a + ph[3]);
        pts.push([h.x + r * wob * Math.cos(a) * 1.25, h.y + r * wob * Math.sin(a)]);
      }
      let d = "";
      for (let i = 0; i < n; i++) {
        const p0 = pts[(i - 1 + n) % n], p1 = pts[i], p2 = pts[(i + 1) % n], p3 = pts[(i + 2) % n];
        if (i === 0) d += `M${p1[0].toFixed(1)} ${p1[1].toFixed(1)}`;
        const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
        const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
        d += `C${c1[0].toFixed(1)} ${c1[1].toFixed(1)} ${c2[0].toFixed(1)} ${c2[1].toFixed(1)} ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
      }
      paths.push(`<path d="${d}Z"${k % 5 === 4 ? ' class="index"' : ""}/>`);
    }
  }
  svg.innerHTML = paths.join("");
}

/* ------------------------------------------------------------------ tooltip */
const tip = {
  el: null,
  show(html, x, y) {
    const el = this.el;
    el.innerHTML = html;
    el.hidden = false;
    const r = el.getBoundingClientRect();
    let left = x + 14, top = y - r.height - 12;
    if (left + r.width > innerWidth - 8) left = x - r.width - 14;
    if (top < 8) top = y + 16;
    el.style.left = `${Math.max(8, left)}px`;
    el.style.top = `${top}px`;
  },
  hide() { this.el.hidden = true; },
};

/* ------------------------------------------------------------------ charts */
function niceTicks(lo, hi, count = 5) {
  const span = hi - lo || 1;
  const raw = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= count) || 10 * mag;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

function frame(el, height, pad) {
  const W = Math.max(280, el.clientWidth || 600);
  const H = height;
  const P = { l: 46, r: 16, t: 14, b: 28, ...pad };
  return { W, H, P, iw: W - P.l - P.r, ih: H - P.t - P.b };
}

/** Line chart with crosshair tooltip. opts: xs, ys, yMin, yMax, xFmt, yFmt, xTicks, yTicks, decorate, tipHtml */
function lineChart(el, o) {
  const f = frame(el, o.height || 240, o.pad);
  const xs = o.xs, ys = o.ys;
  const xMin = o.xMin ?? Math.min(...xs), xMax = o.xMax ?? Math.max(...xs);
  const finite = ys.filter((v) => v != null && isFinite(v));
  let yMin = o.yMin ?? Math.min(...finite), yMax = o.yMax ?? Math.max(...finite);
  if (yMax - yMin < 1e-9) { yMax += 0.05; yMin -= 0.05; }
  const yt = o.yTicks || niceTicks(yMin, yMax, 4);
  yMin = Math.min(yMin, yt[0]); yMax = Math.max(yMax, yt[yt.length - 1]);
  const sx = (v) => f.P.l + ((v - xMin) / (xMax - xMin)) * f.iw;
  const sy = (v) => f.P.t + (1 - (v - yMin) / (yMax - yMin)) * f.ih;
  const xt = o.xTicks || niceTicks(xMin, xMax, 5);

  let d = "";
  xs.forEach((x, i) => {
    if (ys[i] == null || !isFinite(ys[i])) return;
    d += `${d ? "L" : "M"}${sx(x).toFixed(1)} ${sy(Math.max(yMin, Math.min(yMax, ys[i]))).toFixed(1)}`;
  });
  const parts = [];
  parts.push(`<g class="grid">${yt.map((v) => `<line x1="${f.P.l}" x2="${f.W - f.P.r}" y1="${sy(v)}" y2="${sy(v)}"/>`).join("")}</g>`);
  parts.push(`<g class="axis">${yt.map((v) => `<text x="${f.P.l - 8}" y="${sy(v) + 4}" text-anchor="end">${esc(o.yFmt(v))}</text>`).join("")}`
    + `${xt.map((v) => `<text x="${sx(v)}" y="${f.H - 8}" text-anchor="middle">${esc(o.xFmt(v))}</text>`).join("")}</g>`);
  if (o.under) parts.push(o.under({ sx, sy, f, yMin, yMax }));
  const animate = S.firstDraw && !reduceMotion;
  parts.push(`<path class="line ${o.color || "moss"}${animate ? " draw" : ""}" d="${d}" pathLength="1000" style="--len:1000"/>`);
  if (o.decorate) parts.push(o.decorate({ sx, sy, f, yMin, yMax }));
  parts.push(`<g class="hover" visibility="hidden"><line class="cross" y1="${f.P.t}" y2="${f.H - f.P.b}"/><circle class="dot ${o.color || "moss"}" r="5"/></g>`);
  parts.push(`<rect class="hit" x="${f.P.l}" y="${f.P.t}" width="${f.iw}" height="${f.ih}"/>`);
  el.innerHTML = `<svg viewBox="0 0 ${f.W} ${f.H}" height="${f.H}">${parts.join("")}</svg>`;

  const svg = el.firstChild, hover = $(".hover", svg), hit = $(".hit", svg);
  const move = (ev) => {
    const pt = svg.getBoundingClientRect();
    const scale = f.W / pt.width;
    const mx = (ev.clientX - pt.left) * scale;
    let best = 0, bd = Infinity;
    xs.forEach((x, i) => { const dd = Math.abs(sx(x) - mx); if (dd < bd && ys[i] != null) { bd = dd; best = i; } });
    const X = sx(xs[best]), Y = sy(ys[best]);
    hover.setAttribute("visibility", "visible");
    $("line", hover).setAttribute("x1", X); $("line", hover).setAttribute("x2", X);
    $("circle", hover).setAttribute("cx", X); $("circle", hover).setAttribute("cy", Y);
    tip.show(o.tipHtml(best), ev.clientX, ev.clientY);
  };
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerleave", () => { hover.setAttribute("visibility", "hidden"); tip.hide(); });
}

function roundedTopBar(x, y, w, h, r) {
  if (h <= 0) return "";
  r = Math.min(r, w / 2, h);
  return `M${x} ${y + h}V${y + r}Q${x} ${y} ${x + r} ${y}H${x + w - r}Q${x + w} ${y} ${x + w} ${y + r}V${y + h}Z`;
}

function histogram(el, hist, pcts) {
  const f = frame(el, 220, { l: 16, r: 16, b: 62 });
  const { edges, counts } = hist;
  const total = counts.reduce((a, b) => a + b, 0) || 1;
  const top = Math.max(...counts) || 1;
  const n = counts.length;
  const bw = f.iw / n;
  const sx = (v) => f.P.l + (v / edges[edges.length - 1]) * f.iw;
  const bars = counts.map((c, i) => {
    const h = (c / top) * f.ih;
    const cls = edges[i + 1] <= 1.0 + 1e-9 ? "heather" : "moss";
    return `<path class="bar ${cls}" data-i="${i}" d="${roundedTopBar(f.P.l + i * bw + 1, f.P.t + f.ih - h, bw - 2, h, 3)}"/>`;
  }).join("");
  const ticks = [0, 0.5, 1, 1.5, 2, 2.5, 3].map((v) => `<text x="${sx(v)}" y="${f.P.t + f.ih + 18}" text-anchor="middle">${v.toFixed(1)}x${v === 3 ? "+" : ""}</text>`).join("");
  // Labels sit under their mark, turn inward at the edges, and drop to a second row
  // rather than overlap the one before (about 6.5 px a character at this size).
  let lastRight = -Infinity;
  const marks = [["p5", "Bad case"], ["p50", "Middle"], ["p95", "Good case"]].map(([k, label]) => {
    const v = Math.min(pcts[k], 2.999), x = sx(v), text = `${label} ${fmt.mult(pcts[k])}`, w = text.length * 6.5;
    const anchor = x - w / 2 < f.P.l ? "start" : x + w / 2 > f.W - f.P.r ? "end" : "middle";
    const left = anchor === "start" ? x : anchor === "end" ? x - w : x - w / 2;
    const row = left < lastRight + 8 ? 1 : 0;
    if (!row) lastRight = left + w;
    return `<line class="pmark" x1="${x}" x2="${x}" y1="${f.P.t + f.ih + 24}" y2="${f.P.t + f.ih + 30 + row * 14}"/>`
      + `<text class="lbl" x="${x}" y="${f.P.t + f.ih + 42 + row * 14}" text-anchor="${anchor}">${text}</text>`;
  }).join("");
  const one = sx(1);
  el.innerHTML = `<svg viewBox="0 0 ${f.W} ${f.H}" height="${f.H}">
    <line class="baseline" x1="${f.P.l}" x2="${f.W - f.P.r}" y1="${f.P.t + f.ih}" y2="${f.P.t + f.ih}"/>
    <line class="target" x1="${one}" x2="${one}" y1="${f.P.t - 4}" y2="${f.P.t + f.ih}"/>
    <text class="lbl" x="${one - 6}" y="${f.P.t + 6}" text-anchor="end">Loss</text>
    <text class="lbl" x="${one + 6}" y="${f.P.t + 6}">Gain</text>
    ${bars}<g class="axis">${ticks}</g>${marks}</svg>`;
  $$(".bar", el).forEach((b) => {
    b.addEventListener("pointermove", (ev) => {
      const i = +b.dataset.i;
      tip.show(`<strong>${edges[i].toFixed(1)}x to ${edges[i + 1].toFixed(1)}x${i === n - 1 ? " or more" : ""}</strong>
        <div class="tt-row"><span>Outcomes</span><span>${fmt.int(counts[i])}</span></div>
        <div class="tt-row"><span>Share</span><span>${fmt.pct(counts[i] / total)}</span></div>`, ev.clientX, ev.clientY);
    });
    b.addEventListener("pointerleave", () => tip.hide());
  });
}

/* ------------------------------------------------------------------ deal terms form */
const FIELDS = [
  { group: "Purchase", items: [
    { k: "deal.acquisition_costs", label: "Stamp duty and fees", t: "eur", wide: true },
    { k: "deal.ltv", label: "Loan to value", t: "pct", max: 95 },
    { k: "deal.interest_rate", label: "Interest rate", t: "pct", max: 100 },
    { k: "deal.interest_mode", label: "Interest", t: "seg", wide: true, opts: [["paid", "Paid monthly"], ["rolled", "Rolled up"]] },
  ] },
  { group: "Plan", items: [
    { k: "deal.planning_spend", label: "Design and planning spend", t: "eur", wide: true },
    { k: "deal.planning_spend_start", label: "Spend from month", t: "int", min: 1, max: 120 },
    { k: "deal.planning_spend_end", label: "Lodge in month", t: "int", min: 1, max: 120 },
    { k: "deal.construction_cost", label: "Build cost (equity)", t: "eur", wide: true },
    { k: "deal.construction_start", label: "Build from month", t: "int", min: 1, max: 600 },
    { k: "deal.construction_periods", label: "Build months", t: "int", min: 0, max: 120 },
    { k: "deal.hold_periods", label: "Sale month", t: "sale", min: 1, max: 600 },
  ] },
  { group: "Exit", items: [
    { k: "value_approved", label: "Site value with planning", t: "eur", wide: true },
    { k: "value_refused", label: "Site value if refused", t: "eur", wide: true },
    { k: "deal.selling_costs_pct", label: "Selling costs", t: "pct", max: 99 },
  ] },
  { group: "odds" },
  { group: "Fund terms", closed: true, items: [
    { k: "waterfall.gp_commitment", label: "GP share of equity", t: "pct", max: 99 },
    { k: "waterfall.pref_rate", label: "Preferred return", t: "pct", max: 100 },
    { k: "waterfall.carry", label: "Carry", t: "pct", max: 99 },
    { k: "waterfall.catch_up", label: "GP catch-up share", t: "pct", max: 100 },
  ] },
  { group: "After a refusal", closed: true, items: [
    { k: "options.appeal_cost", label: "Appeal cost", t: "eur" },
    { k: "options.appeal_months", label: "Appeal months", t: "int", min: 1, max: 36 },
    { k: "options.appeal_success", label: "Appeal success", t: "pct", max: 100 },
    { k: "options.redesign_cost", label: "Redesign cost", t: "eur" },
    { k: "options.redesign_months", label: "Redesign months", t: "int", min: 1, max: 48 },
    { k: "options.redesign_success", label: "Redesign success", t: "pct", max: 100 },
    { k: "options.redesign_value_share", label: "Value after redesign", t: "pct", max: 150 },
    { k: "options.refusal_sale_lag_months", label: "Months to sell if refused", t: "int", min: 0, max: 36 },
  ] },
  { group: "Market risk", closed: true, items: [
    { k: "exit_vol", label: "Exit value swing (yearly)", t: "pct", max: 100 },
    { k: "paths", label: "Scenarios to run", t: "int", min: 500, max: 20000 },
    { k: "options.sale_lag_months", label: "Months to sell after approval", t: "int", min: 0, max: 36, wide: true },
  ] },
];

function show(t, v) {
  if (v == null) return "";
  if (t === "eur") return Math.round(v).toLocaleString("en-IE");
  if (t === "pct") return String(+(v * 100).toFixed(2));
  return String(v);
}
function parse(t, raw) {
  const s = String(raw).replace(/[€,%\s]/g, "").replace(MINUS, "-");
  if (s === "") return NaN;
  let n = Number(s.toLowerCase().endsWith("m") ? Number(s.slice(0, -1)) * 1e6 : s.toLowerCase().endsWith("k") ? Number(s.slice(0, -1)) * 1e3 : s);
  if (t === "pct") n /= 100;
  if (t === "int") n = Math.round(n);
  return n;
}

function fieldHtml(it) {
  const id = `f-${it.k.replace(/\./g, "-")}`;
  if (it.t === "sale") {
    return `<div class="field wide"><span class="label-like">${esc(it.label)}</span>
      <div class="segmented full" role="radiogroup" aria-label="Sale month">
        <button type="button" role="radio" data-sale="auto">After the decision</button>
        <button type="button" role="radio" data-sale="fixed">Fixed month</button>
      </div>
      <div class="control"><input id="${id}" data-k="${it.k}" data-t="int" data-min="1" data-max="600" inputmode="numeric" aria-label="Sale month"></div>
      <span class="hint" id="sale-hint"></span></div>`;
  }
  if (it.t === "seg") {
    return `<div class="field wide"><span class="sr">${esc(it.label)}</span><div class="segmented full" role="radiogroup" aria-label="${esc(it.label)}">
      ${it.opts.map(([v, l]) => `<button type="button" role="radio" data-seg="${it.k}" data-val="${v}">${esc(l)}</button>`).join("")}</div></div>`;
  }
  const unit = it.t === "eur" ? `<span class="unit">€</span>` : it.t === "pct" ? `<span class="unit after">%</span>` : "";
  const style = it.t === "eur" ? ' style="padding-left:24px"' : "";
  return `<div class="field${it.wide ? " wide" : ""}"><label for="${id}">${esc(it.label)}</label>
    <div class="control">${unit}<input id="${id}" data-k="${it.k}" data-t="${it.t}" inputmode="decimal"${style}
      ${it.min != null ? `data-min="${it.min}"` : ""} ${it.max != null ? `data-max="${it.max}"` : ""}></div></div>`;
}

function buildForm() {
  const form = $("#terms");
  form.innerHTML = FIELDS.map((g) => {
    if (g.group === "odds") {
      return `<fieldset><legend>Approval odds</legend>
        <div class="segmented full" role="radiogroup" aria-label="Approval odds">
          <button type="button" role="radio" data-odds="model" id="odds-model">Model</button>
          <button type="button" role="radio" data-odds="own">My own view</button>
        </div>
        <div class="field odds-own" id="odds-own" hidden><label for="f-p-approval">Your approval odds</label>
          <div class="control"><span class="unit after">%</span><input id="f-p-approval" inputmode="decimal" data-t="pct" data-min="0" data-max="100"></div></div>
      </fieldset>`;
    }
    const body = `<div class="fields">${g.items.map(fieldHtml).join("")}</div>`;
    return g.closed ? `<details><summary>${esc(g.group)}</summary>${body}</details>`
      : `<fieldset><legend>${esc(g.group)}</legend>${body}</fieldset>`;
  }).join("");

  $$("input[data-k]", form).forEach((inp) => {
    inp.addEventListener("input", () => onField(inp));
    inp.addEventListener("blur", () => { if (inp.getAttribute("aria-invalid") !== "true") inp.value = show(inp.dataset.t, getPath(S.req, inp.dataset.k)); });
  });
  $$("[data-seg]", form).forEach((b) => b.addEventListener("click", () => {
    setPath(S.req, b.dataset.seg, b.dataset.val);
    syncForm();
    refresh();
  }));
  $$("[data-sale]", form).forEach((b) => b.addEventListener("click", () => {
    const auto = b.dataset.sale === "auto";
    if (!auto && S.req.auto_sale_month && S.under) S.req.deal.hold_periods = S.under.deal.hold_months;
    S.req.auto_sale_month = auto;
    syncForm();
    refresh();
  }));
  $$("[data-odds]", form).forEach((b) => b.addEventListener("click", () => {
    S.oddsMode = b.dataset.odds;
    if (S.oddsMode === "model") S.req.p_approval = null;
    else S.req.p_approval = S.under ? S.under.planning.p_approval_model : 0.6;
    syncForm();
    refresh();
  }));
  $("#f-p-approval").addEventListener("input", (e) => {
    const v = parse("pct", e.target.value);
    const bad = !(v >= 0 && v <= 1);
    e.target.setAttribute("aria-invalid", String(bad));
    if (!bad) { S.req.p_approval = v; refresh(); }
  });
}

function onField(inp) {
  const v = parse(inp.dataset.t, inp.value);
  const min = inp.dataset.min != null ? +inp.dataset.min : 0;
  const max = inp.dataset.max != null ? +inp.dataset.max : Infinity;
  const scaled = inp.dataset.t === "pct" ? v * 100 : v;
  const bad = !isFinite(v) || scaled < min || scaled > max;
  inp.setAttribute("aria-invalid", String(bad));
  if (bad) { status(`Check "${inp.closest(".field").querySelector("label").textContent}".`); return; }
  setPath(S.req, inp.dataset.k, v);
  markEdited();
  status("");
  refresh();
}

function syncForm() {
  $$("input[data-k]").forEach((inp) => {
    if (document.activeElement !== inp) inp.value = show(inp.dataset.t, getPath(S.req, inp.dataset.k));
    inp.setAttribute("aria-invalid", "false");
  });
  $$("[data-seg]").forEach((b) => b.setAttribute("aria-checked", String(getPath(S.req, b.dataset.seg) === b.dataset.val)));
  const auto = S.req.auto_sale_month !== false;
  $$("[data-sale]").forEach((b) => b.setAttribute("aria-checked", String((b.dataset.sale === "auto") === auto)));
  const hold = $("#f-deal-hold_periods");
  if (hold) {
    hold.disabled = auto;
    if (auto && S.under) hold.value = S.under.deal.hold_months;
    const lodged = S.under?.planning.already_lodged;
    $("#sale-hint").textContent = auto
      ? `${lodged ? "Already lodged" : `Lodge in month ${S.req.deal.planning_spend_end}`}, decision in about ${S.under ? Math.round(S.under.deal.expected_decision_months) : "…"} months, then ${S.req.options.sale_lag_months} months to sell.`
      : "You set the sale month. Late decisions still cut the return in the simulation.";
  }
  $$("[data-odds]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.odds === S.oddsMode)));
  $("#odds-own").hidden = S.oddsMode !== "own";
  if (S.oddsMode === "own" && document.activeElement !== $("#f-p-approval")) $("#f-p-approval").value = show("pct", S.req.p_approval);
  if (document.activeElement !== $("#calc-price")) $("#calc-price").value = Math.round(S.req.deal.price).toLocaleString("en-IE");
  if (document.activeElement !== $("#calc-target")) $("#calc-target").value = +(S.req.target_irr * 100).toFixed(1);
}

function status(msg) { $("#terms-status").textContent = msg; }

/* ------------------------------------------------------------------ sites */
const STATUS_WORDS = { pending: "Waiting", granted: "Granted", refused: "Refused", split: "Part granted", withdrawn: "Withdrawn", invalid: "Invalid", unrecorded: "No decision on record" };

async function loadSites(append = false) {
  const seq = ++S.seq.sites;
  if (!append) S.offset = 0;
  const params = new URLSearchParams({
    q: $("#site-q").value.trim(), council: $("#site-council").value, status: $("#site-status").value,
    sort: $("#site-sort").value, limit: "40", offset: String(S.offset),
  });
  try {
    const data = await api(`/v1/sites?${params}`);
    if (seq !== S.seq.sites) return;
    S.total = data.total;
    S.sites = append ? S.sites.concat(data.items) : data.items;
    S.offset = S.sites.length;
    renderSites();
  } catch (e) { toast(e.message); }
}

function renderSites() {
  $("#site-count").textContent = `${fmt.int(S.total)} schemes`;
  const list = $("#site-list");
  if (!S.sites.length) {
    list.innerHTML = `<li class="note" style="padding:12px 10px">No schemes match. Clear the search or pick another council.</li>`;
  } else {
    list.innerHTML = S.sites.map((s) => `<li><button type="button" class="site-row" data-id="${esc(s.app_id)}" aria-current="${S.req && S.req.site_id === s.app_id}">
      <span class="r1"><span>${esc(s.council.replace(" County Council", "").replace(" City Council", " City"))}</span><span class="status ${esc(s.status)}">${esc(STATUS_WORDS[s.status] || s.status)}</span></span>
      <span class="r2">${esc(s.description.charAt(0).toUpperCase() + s.description.slice(1))}</span>
      <span class="r3"><span>${fmt.int(s.units)} homes</span>
        <span class="meter" title="${s.odds_basis === "further_info" ? "Live odds: updated after the council asked for further information" : "Approval odds"}"><i><b style="width:${(s.p_approval * 100).toFixed(0)}%"></b></i>${fmt.pct(s.p_approval, 0)}${s.odds_basis === "further_info" ? `<b class="live-tag">live</b>` : ""}</span>
        ${s.median_decision_months != null ? `<span>${s.median_decision_months} mo</span>` : ""}</span>
    </button></li>`).join("");
  }
  $("#site-more").hidden = S.sites.length >= S.total;
}

const SIZED_DEAL = ["price", "acquisition_costs", "planning_spend"];
const SIZED_OPTIONS = ["appeal_cost", "redesign_cost"];

function selectSite(id) {
  // A site of your own starts from the default deal, not the size of the scheme open before;
  // terms you typed yourself are kept.
  if (!id && S.sizing && !S.edited) {
    SIZED_DEAL.forEach((k) => { S.req.deal[k] = S.defaults.deal[k]; });
    SIZED_OPTIONS.forEach((k) => { S.req.options[k] = S.defaults.options[k]; });
    S.req.value_approved = S.defaults.value_approved;
    S.req.value_refused = S.defaults.value_refused;
  }
  S.site = id ? S.sites.find((s) => s.app_id === id) || S.site : null;
  S.req.site_id = id;
  S.req.size_to_site = Boolean(id);
  S.sizing = null;
  S.edited = false;
  S.req.council = id ? null : ($("#site-council").value || null);
  $$(".site-row[data-id]").forEach((b) => b.setAttribute("aria-current", String(b.dataset.id === id)));
  $("#custom-site").setAttribute("aria-current", String(!id));
  S.firstDraw = true;
  renderSiteHead();
  refresh(true);
}

function renderSiteHead() {
  const s = S.site;
  if (!S.req.site_id || !s) {
    const c = S.req.council || "any Irish council";
    $("#site-meta").textContent = "Your own site";
    $("#site-title").textContent = `A site not on the register, priced with ${c === "any Irish council" ? "national" : `${c}'s`} average odds and timing`;
    $("#site-chips").innerHTML = "";
    $("#site-facts").innerHTML = "";
    return;
  }
  // ids are "<planning authority>/<application number>", and the number itself can contain
  // slashes (e.g. WEBPWSDZ5859/25): keep everything after the authority
  const ref = s.app_id.slice(s.app_id.indexOf("/") + 1);
  $("#site-meta").textContent = s.app_id.startsWith("SHD/")
    ? `${s.council}, An Bord Pleanála case ${ref}`
    : `${s.council}, reference ${ref}`;
  const text = s.description.charAt(0).toUpperCase() + s.description.slice(1);
  $("#site-title").textContent = text.length > 150 ? `${text.slice(0, 147).trim()}…` : text;
  const chips = [`${fmt.int(s.units)} homes`, `Lodged ${fmt.date(s.received)}`, STATUS_WORDS[s.status] || s.status];
  if (s.source === "shd") chips.push("Fast-track SHD");
  $("#site-chips").innerHTML = chips.map((c) => `<span class="chip">${esc(c)}</span>`).join("");
  renderSiteNote();
}

const DECIDED_WORDS = { granted: "granted", refused: "refused", split: "partly granted", withdrawn: "withdrawn", invalid: "ruled invalid", unrecorded: "has no decision on record" };
function renderSiteNote() {
  const el = $("#site-note"), s = S.site, z = S.sizing;
  if (!S.req.site_id || !s) { el.hidden = true; return; }
  const parts = [];
  if (s.status && s.status !== "pending") {
    const word = DECIDED_WORDS[s.status] || s.status;
    parts.push(`This application was ${word === "has no decision on record" ? "lodged but " + word : word}. The numbers price a new application like it, at the odds the model gives at filing.`);
  }
  if (z) {
    parts.push(`Deal sized to ${fmt.int(z.units)} homes at ${fmt.eur(z.value_per_home)} of site value a home with planning (${z.region}, SCSI build-cost data)${S.edited ? ", then your edits" : ""}. Change any term in Deal terms.`);
  }
  el.textContent = parts.join(" ");
  el.title = z ? z.source : "";
  el.hidden = !parts.length;
}

/* ------------------------------------------------------------------ analysis */
let underCtl = null;
const refresh = debounce(async () => {
  const seq = ++S.seq.under;
  underCtl?.abort();
  underCtl = new AbortController();
  simPending(true);
  try {
    const u = await api("/v1/underwrite", { method: "POST", body: JSON.stringify(S.req), signal: underCtl.signal });
    if (seq !== S.seq.under) return;
    if (u.sizing) {
      const z = u.sizing;
      Object.assign(S.req.deal, z.deal);
      Object.assign(S.req.options, z.options);
      S.req.value_approved = z.value_approved;
      S.req.value_refused = z.value_refused;
      S.sizing = z;
    }
    S.req.size_to_site = false;
    S.under = u;
    renderUnder();
    renderSiteNote();
    runSim();
  } catch (e) {
    if (e.name === "AbortError") return;
    if (seq === S.seq.under) { toast(e.message); simPending(false); }
  }
}, 160);

function renderUnder() {
  const u = S.under, pl = u.planning, c = u.cases;
  syncForm();
  const live = pl.odds_basis === "further_info";
  $("#site-facts").innerHTML = (pl.site_facts || []).map((f) => `<span class="chip fact" title="${esc(f.detail)}">${esc(f.label)}</span>`).join("");
  $("#odds-model").textContent = live
    ? `Model ${fmt.pct(pl.p_approval_model, 0)} live, ${fmt.pct(pl.p_filing, 0)} at filing`
    : `Model ${fmt.pct(pl.p_approval_model, 0)}`;

  // calculator steps
  const timing = pl.median_decision_months != null
    ? `month ${pl.median_decision_months}<small> after lodging</small>`
    : "after month 60";
  $("#calc-steps").innerHTML = `
    <li><span>Approval odds ${infoBtn("Approval odds")}</span><span class="v">${fmt.pct(pl.p_approval, 0)} <small>${pl.odds_source !== "model" ? "yours" : live ? "live" : "model"}</small></span></li>
    <li><span>Typical decision ${infoBtn("Decision timing")}</span><span class="v">${timing}</span></li>
    <li class="moss"><span>If approved</span><span class="v">${fmt.mult(c.approval.multiple)} <small>${fmt.pct(c.approval.irr)}</small></span></li>
    <li class="heather"><span>If refused</span><span class="v">${fmt.mult(c.refusal.multiple)} <small>${fmt.pct(c.refusal.irr)}</small></span></li>`;
  countTo($("#calc-irr"), c.weighted.irr, (v) => fmt.pct(v));
  $("#calc-mult").textContent = `${fmt.mult(c.weighted.multiple)} IRR`;

  const bid = u.max_bid, ask = u.deal.price, num = $("#bid-number");
  if (bid == null) {
    num.classList.add("flat");
    num._value = null;
    num.textContent = "No price works";
    $("#bid-sub").textContent = `Even at a twentieth of the asking price, the odds-weighted IRR stays below ${fmt.pct(u.target_irr, 0)}.`;
    $("#use-bid").hidden = true;
  } else {
    num.classList.remove("flat");
    countTo(num, bid, (v) => fmt.eur(v), S.firstDraw ? 900 : 450);
    const gap = bid - ask;
    $("#bid-sub").innerHTML = gap >= 0
      ? `That is ${fmt.eur(gap)} of headroom over the ${fmt.eur(ask)} price above.`
      : `That is ${fmt.eur(-gap)} below the ${fmt.eur(ask)} price above.`;
    $("#use-bid").hidden = Math.abs(gap) < 1000;
  }
  renderPriceChart();
  renderClock();
  renderDrivers();
  renderReturns();
  renderFundFixed();
  S.firstDraw = false;
}

function renderPriceChart() {
  const u = S.under, pts = u.price_curve;
  const xs = pts.map((p) => p.price), ys = pts.map((p) => p.irr);
  const target = u.target_irr, bid = u.max_bid, ask = u.deal.price;
  const finite = ys.filter((v) => v != null);
  const yMin = Math.min(target, ...finite), yMax = Math.max(target, ...finite);
  lineChart($("#chart-price"), {
    xs, ys, yMin: Math.max(-0.5, yMin), yMax: Math.min(2, yMax), height: Math.max(300, ($(".calc")?.offsetHeight || 340) - 64),
    xFmt: (v) => `€${+(v / 1e6).toFixed(v % 1e6 === 0 ? 0 : 1)}m`, yFmt: (v) => fmt.pct(v, 0),
    under: ({ sx, f }) => bid == null ? "" : `<rect class="area moss" x="${f.P.l}" y="${f.P.t}" width="${Math.max(0, Math.min(sx(bid), f.W - f.P.r) - f.P.l)}" height="${f.ih}" opacity=".7"/>`,
    decorate: ({ sx, sy, f }) => {
      let g = `<line class="target" x1="${f.P.l}" x2="${f.W - f.P.r}" y1="${sy(target)}" y2="${sy(target)}"/>
        <text class="lbl" x="${f.W - f.P.r}" y="${sy(target) - 6}" text-anchor="end">Target ${fmt.pct(target, 0)}</text>`;
      g += `<line class="ask" x1="${sx(ask)}" x2="${sx(ask)}" y1="${f.P.t}" y2="${f.H - f.P.b}"/>
        <text class="lbl strong" x="${sx(ask) + 6}" y="${f.P.t + 10}">Price ${fmt.eur(ask)}</text>`;
      if (bid != null && bid >= xs[0] && bid <= xs[xs.length - 1]) {
        g += `<line class="needle" x1="${sx(bid)}" x2="${sx(bid)}" y1="${sy(target)}" y2="${f.H - f.P.b}"/>
          <circle class="needle-dot" cx="${sx(bid)}" cy="${sy(target)}" r="6"/>
          <text class="lbl strong" x="${sx(bid) + 9}" y="${sy(target) + 18}">Max bid ${fmt.eur(bid)}</text>`;
      }
      if (bid != null) g += `<text class="lbl" x="${f.P.l + 8}" y="${f.H - f.P.b - 8}">Meets target</text>`;
      return g;
    },
    tipHtml: (i) => `<strong>At ${fmt.eur(xs[i])}</strong><div class="tt-row"><span>Odds-weighted IRR</span><span>${fmt.pct(ys[i])}</span></div>`,
  });
  $("#price-note").textContent = bid == null
    ? "The line never reaches the target in this price range."
    : "Shaded prices meet your target. The line falls as you pay more, because the same planning upside is bought for more.";
}

function renderClock() {
  const pl = S.under.planning;
  const cdf = pl.decision_cdf.slice(0, 49);
  const xs = cdf.map((_, i) => i);
  lineChart($("#chart-clock"), {
    xs, ys: cdf, yMin: 0, yMax: 1, height: 220, yTicks: [0, 0.25, 0.5, 0.75, 1], xTicks: [0, 12, 24, 36, 48],
    xFmt: (v) => (v === 0 ? "Lodged" : `${v} mo`), yFmt: (v) => fmt.pct(v, 0),
    decorate: ({ sx, sy }) => [12, 24].map((m) => `<circle class="dot moss" cx="${sx(m)}" cy="${sy(cdf[m])}" r="4.5"/>
      <text class="lbl strong" x="${sx(m) + 7}" y="${sy(cdf[m]) + 15}">${fmt.pct(cdf[m], 0)}</text>`).join(""),
    tipHtml: (i) => `<strong>Month ${i}</strong><div class="tt-row"><span>Decided by then</span><span>${fmt.pct(cdf[i], 0)}</span></div>`,
  });
  const lodged = pl.already_lodged ? "This application is already waiting, so the curve counts from today. " : "";
  $("#clock-note").textContent = `${lodged}${pl.median_decision_months != null ? `Half of similar schemes have a final decision, appeals included, by month ${pl.median_decision_months}.` : "Fewer than half are decided within 5 years."}`;
}

function renderDrivers() {
  const d = S.under.planning.drivers || [];
  const el = $("#drivers");
  if (!d.length) {
    el.innerHTML = `<p class="empty">Pick a site from the list to see what drives its odds. A site that isn't listed uses the council average.</p>`;
    return;
  }
  const top = Math.max(...d.map((x) => Math.abs(x.effect)), 0.01);
  el.innerHTML = d.map((x) => {
    const w = (Math.abs(x.effect) / top) * 50;
    return `<div class="driver"><span class="dl">${esc(x.label)}</span>
      <span class="track"><span class="bar ${x.effect >= 0 ? "up" : "down"}" style="width:${w.toFixed(1)}%"></span></span>
      <span class="dv">${fmt.pts(x.effect)}</span></div>`;
  }).join("");
}

function renderReturns() {
  const u = S.under, c = u.cases, p = u.planning.p_approval;
  const row = (sw, label, chance, x) => `<tr><td><span class="swatch ${sw}"></span>${label}</td><td>${chance}</td>
    <td>${fmt.eur(x.equity_in)}</td><td>${fmt.eur(x.equity_out)}</td>
    <td class="${x.profit < 0 ? "neg" : ""}">${fmt.eur(x.profit)}</td><td>${fmt.mult(x.multiple)}</td><td>${fmt.pct(x.irr)}</td></tr>`;
  $("#returns-table tbody").innerHTML = row("moss", "If approved", fmt.pct(p, 0), c.approval)
    + row("heather", "If refused", fmt.pct(1 - p, 0), c.refusal)
    + row("ink", "Odds-weighted", "", c.weighted);
  const d = u.approval_irr_if_delayed;
  $("#delay-note").textContent = `Fixed plan: sale in month ${u.deal.hold_months}. If approval arrives 6 months late, the approved IRR drops to ${fmt.pct(d["6m"])}; 12 months late, ${fmt.pct(d["12m"])}.`;
}

function stat(term, label, value, small) {
  return `<div><dt>${esc(label)}${term ? infoBtn(term) : ""}</dt><dd>${value}${small ? `<small>${small}</small>` : ""}</dd></div>`;
}

function renderFundFixed() {
  const f = S.under.lp_gp_if_approved;
  S.fundFixed = stat("LP / GP", "LP IRR if approved", fmt.pct(f.lp_irr))
    + stat("", "LP multiple if approved", fmt.mult(f.lp_multiple))
    + stat("", "GP promote if approved", fmt.eur(f.gp_promote));
  $("#fund-stats").innerHTML = S.fundFixed + (S.fundSim || "");
}

/* ------------------------------------------------------------------ simulation */
function simPending(on) {
  ["#chart-hist", "#sim-stats", "#range-lead"].forEach((s) => $(s)?.classList.toggle("stale", on));
  $("#sim-updating").hidden = !on;
}

const simLoop = latestOnly(async () => {
  const body = JSON.stringify(S.req);
  try {
    const out = await api("/v1/simulate", { method: "POST", body });
    S.sim = out.simulation;
    S.simFor = body;
    renderSim();
    bidLoop();
  } catch (e) {
    toast(e.message);
  } finally {
    if (!simLoop.queued()) simPending(false);
  }
});
const runSim = debounce(simLoop, 200);

const bidLoop = latestOnly(async () => {
  const body = JSON.stringify(S.req);
  try {
    const out = await api("/v1/max-price", { method: "POST", body });
    if (body !== S.simFor) return; // inputs moved on; the next run will fill it in
    S.simBid = out.simulated;
    renderSimStats();
  } catch (_) { /* optional extra */ }
});

function renderSim() {
  const s = S.sim;
  S.simBid = undefined;
  histogram($("#chart-hist"), s.multiple_histogram, s.multiple_percentiles);
  $("#range-lead").textContent = `${fmt.int(s.paths)} futures for this deal: the decision comes early or late, it is granted or refused, and the exit value moves with the market. Each bar counts the outcomes with that equity multiple.`;
  renderSimStats();
  const a = s.refusal_action, refused = a.sell + a.appeal + a.redesign;
  const best = Object.entries({ selling: a.sell, "appealing": a.appeal, redesigning: a.redesign }).sort((x, y) => y[1] - x[1])[0];
  $("#refusal-note").textContent = refused > 0
    ? `After a refusal the best next step was ${best[0]} (${fmt.pct(best[1] / refused, 0)} of refused paths). Having that choice is worth ${fmt.eur(s.value_of_flexibility_eur)} today compared with always selling. The simulation sells soon after the decision, on average in month ${Math.round(s.mean_sale_month)}.`
    : "No refusals in these scenarios.";
  const lp = s.lp;
  S.fundSim = stat("", "LP IRR, middle case", fmt.pct(lp.median_irr), "all scenarios")
    + stat("", "Chance LPs miss the pref", fmt.pct(lp.chance_misses_pref, 0));
  $("#fund-stats").innerHTML = (S.fundFixed || "") + S.fundSim;
}

function renderSimStats() {
  const s = S.sim;
  if (!s) return;
  const mp = s.multiple_percentiles;
  const bid = S.simBid === undefined ? '<span class="working">Working…</span>' : fmt.eur(S.simBid);
  $("#sim-stats").innerHTML =
    stat("Expected IRR", "Expected IRR", fmt.pct(s.expected_irr))
    + stat("P5 / P50 / P95", "Bad case", fmt.mult(mp.p5), "P5 multiple")
    + stat("", "Middle", fmt.mult(mp.p50), "P50 multiple")
    + stat("", "Good case", fmt.mult(mp.p95), "P95 multiple")
    + stat("Chance of loss", "Chance of loss", fmt.pct(s.chance_of_loss, 0))
    + stat("Max bid", "Max bid, simulated", bid, `for ${fmt.pct(S.req.target_irr, 0)}`);
}

/* ------------------------------------------------------------------ model report */
const GATE_WORDS = {
  auc_at_least_0_70: "Separates approvals from refusals well (AUC 0.70 or more)",
  beats_or_is_logistic_baseline: "At least as good as the simple baseline model",
  decile_gap_within_5_points: "Predicted odds within 5 points of reality in every band",
  concordance_at_least_0_65: "Orders decision times well (concordance 0.65 or more)",
  horizon_gap_within_5_points: "Share decided by 6, 12 and 18 months within 5 points of reality",
};
const MODEL_WORDS = { logistic: "Logistic regression", boosting: "Gradient-boosted trees", text: "Logistic regression that also reads the description" };
const MODEL_SHORT = { logistic: "Logistic", boosting: "Boosted trees", text: "Text-aware" };
const baseName = (k) => String(k || "").replace(/_live$/, "");
const ptsOf = (v) => (v == null ? "n/a" : `${(v * 100).toFixed(1)} pts`);

async function loadReport() {
  if (S.reportLoaded) return;
  const el = $("#model-report");
  try {
    const r = await api("/v1/model-report");
    S.reportLoaded = true;
    const a = r.approval, t = r.timing, bt = r.backtest, lv = r.approval_live, lt = lv?.test || {};
    const geo = r.map_layers || {};
    const at = a.test || {}, tt = t.test || {};
    const gates = { ...(a.gates || {}), ...(t.gates || {}) };
    const auc = at.auc;
    const cand = Object.entries(a.valid?.scores || {});
    el.innerHTML = `
      <h1>How good are the models?</h1>
      <p class="intro">Every score here comes from applications the models never saw while learning: they learn on years up to ${esc(a.train?.to || "")}, are tuned on the next year, and are scored on everything after.</p>
      ${r.data === "synthetic" ? `<div class="callout">These scores come from made-up demo data, so they only prove the tool works end to end. Real scores appear here after the first live data build.</div>` : ""}

      <h2>Approval odds</h2>
      <dl class="facts">
        ${stat("", "Ranks correctly", auc != null ? fmt.pct(auc, 0) : "n/a", "of approved/refused pairs (AUC)")}
        ${stat("", "Average miss across bands", ptsOf(at.average_gap), `largest ${ptsOf(at.max_decile_gap)}; chance alone moves a band up to ${ptsOf(at.decile_noise_95)}`)}
        ${stat("", "Applications tested", fmt.int(at.rows), `approval rate ${fmt.pct(at.approval_rate, 0)}`)}
        ${stat("", "Model chosen", esc(MODEL_SHORT[a.chosen] || a.chosen), a.chosen === "text" ? "reads the description too; best on the tuning year" : "best on the tuning year")}
      </dl>
      ${lv ? `<h3>Live odds for schemes still waiting</h3>
      <p>Once a council asks for further information, a second model that knows this takes over for that scheme. It ranks correctly ${fmt.pct(lt.auc, 0)} of the time on the same test years (at-filing model ${fmt.pct(auc, 0)}). ${fmt.int(r.live_scored)} waiting schemes have live odds now.</p>` : ""}
      ${geo.zoning_known_share != null || geo.flood_b_share != null ? `<h3>Map layers</h3>
      <p>${geo.zoning_known_share != null ? `Zoning in force at lodging is known for ${fmt.pct(geo.zoning_known_share, 0)} of schemes. ` : ""}${geo.flood_b_share != null ? `${fmt.pct(geo.flood_b_share, 0)} sit inside an OPW flood extent (${fmt.pct(geo.flood_a_share, 0)} in zone A). ` : ""}${geo.on_rzlt_share != null ? `${fmt.pct(geo.on_rzlt_share, 0)} are on the 2026 serviced-land tax map.` : ""}</p>` : ""}
      <h3>Predicted odds against what happened</h3>
      <div class="chart" id="chart-calib" role="img" aria-label="Calibration: predicted against actual approval rate"></div>
      <p class="note">Each dot is a tenth of the test schemes, grouped by predicted odds. On the dashed line, prediction equals reality. With about ${fmt.int(Math.round((at.rows || 0) / 10))} schemes per dot, chance alone moves a dot up to ${ptsOf(at.decile_noise_95)}.</p>
      <h3>Models that competed</h3>
      <div class="table-scroll"><table class="ledger"><thead><tr><th>Model</th><th>Ranks correctly (AUC)</th><th>Average error (Brier)</th><th>Log loss</th></tr></thead><tbody>
        ${cand.map(([k, v]) => `<tr><td>${esc(MODEL_WORDS[k] || k)}${k === a.chosen ? " <span class=\"chip\">chosen</span>" : ""}</td><td>${fmt.pct(v.auc, 1)}</td><td>${v.brier?.toFixed(3)}</td><td>${v.log_loss?.toFixed(3)}</td></tr>`).join("")}
      </tbody></table></div>
      <p class="note">Lower average error wins. The winner is then re-trained on every year. Approval rates have risen every year since 2022, so its odds are set to match the latest decided schemes and carry half of the latest yearly rise forward.</p>

      ${bt && bt.quarters?.length ? `<h2>Backtest, quarter by quarter</h2>
        <p>Each quarter, the model is trained only on decisions known before that quarter began, then asked about the schemes lodged in it. Overall it predicted ${fmt.pct(bt.overall.predicted_approval, 0)} approval; ${fmt.pct(bt.overall.actual_approval, 0)} happened.</p>
        <div class="chart" id="chart-bt" role="img" aria-label="Predicted and actual approval rate by quarter"></div>` : ""}

      <h2>Decision timing</h2>
      <dl class="facts">
        ${stat("", "Orders waits correctly", tt.concordance != null ? fmt.pct(tt.concordance, 0) : "n/a", "of pairs (concordance)")}
        ${Object.entries(tt.horizons || {}).map(([h, v]) => stat("", `Decided by ${h.replace("m", " months")}`, fmt.pct(v.predicted, 0), `actual ${fmt.pct(v.observed, 0)}`)).join("")}
      </dl>
      <h3>Typical wait by council</h3>
      <div class="table-scroll"><table class="ledger"><thead><tr><th>Council</th><th>Schemes</th><th>Half decided by</th><th>Decided in 12 months</th><th>Decided in 24 months</th></tr></thead><tbody>
        ${(t.km_by_council || []).sort((x, y) => (x.median_months ?? 99) - (y.median_months ?? 99)).map((k) => `<tr><td>${esc(k.council)}</td><td>${fmt.int(k.rows)}</td><td>${k.median_months != null ? `${k.median_months.toFixed(1)} months` : "n/a"}</td><td>${fmt.pct(k.decided_by_12m, 0)}</td><td>${fmt.pct(k.decided_by_24m, 0)}</td></tr>`).join("")}
      </tbody></table></div>

      <h2>Quality checks</h2>
      <ul class="checks">${Object.entries(gates).map(([k, v]) => `<li><span class="mark ${v ? "ok" : "no"}" aria-hidden="true">${v ? "✓" : "!"}</span><span><strong>${v ? "Passed" : "Not yet"}:</strong> ${esc(GATE_WORDS[k] || k)}</span></li>`).join("")}</ul>
      <p class="note">A check that is not yet passed is shown, never hidden. Treat the odds from a model that misses a check as a starting point for your planning consultant, not a final answer.</p>`;
    drawReportCharts(a, bt);
    S.reportData = { a, bt };
  } catch (e) {
    el.innerHTML = `<p class="note">The model report could not load: ${esc(e.message)} Reload the page to try again.</p>`;
  }
}

function drawReportCharts(a, bt) {
  const cal = a.test?.calibration || [];
  const el = $("#chart-calib");
  if (el && cal.length) {
    const f = frame(el, 280, { l: 48, b: 34 });
    const sx = (v) => f.P.l + v * f.iw, sy = (v) => f.P.t + (1 - v) * f.ih;
    const t = [0, 0.25, 0.5, 0.75, 1];
    el.innerHTML = `<svg viewBox="0 0 ${f.W} ${f.H}" height="${f.H}">
      <g class="grid">${t.map((v) => `<line x1="${f.P.l}" x2="${f.W - f.P.r}" y1="${sy(v)}" y2="${sy(v)}"/>`).join("")}</g>
      <g class="axis">${t.map((v) => `<text x="${f.P.l - 8}" y="${sy(v) + 4}" text-anchor="end">${fmt.pct(v, 0)}</text><text x="${sx(v)}" y="${f.H - 14}" text-anchor="middle">${fmt.pct(v, 0)}</text>`).join("")}</g>
      <text class="lbl" x="${f.P.l + f.iw / 2}" y="${f.H}" text-anchor="middle">Predicted approval</text>
      <line class="target" x1="${sx(0)}" y1="${sy(0)}" x2="${sx(1)}" y2="${sy(1)}"/>
      ${cal.map((c, i) => `<circle class="dot moss cal" data-i="${i}" cx="${sx(c.predicted)}" cy="${sy(c.actual)}" r="${Math.max(5, Math.min(9, Math.sqrt(c.rows) / 1.4))}"/>`).join("")}
    </svg>`;
    $$(".cal", el).forEach((d) => {
      d.addEventListener("pointermove", (ev) => {
        const c = cal[+d.dataset.i];
        tip.show(`<strong>Band ${c.bin} of ${cal.length}</strong><div class="tt-row"><span>Predicted</span><span>${fmt.pct(c.predicted, 0)}</span></div><div class="tt-row"><span>Actual</span><span>${fmt.pct(c.actual, 0)}</span></div><div class="tt-row"><span>Schemes</span><span>${fmt.int(c.rows)}</span></div>`, ev.clientX, ev.clientY);
      });
      d.addEventListener("pointerleave", () => tip.hide());
    });
  }
  const bel = $("#chart-bt");
  if (bel && bt?.quarters?.length) {
    const q = bt.quarters, xs = q.map((_, i) => i);
    const pred = q.map((r) => r.predicted_approval), act = q.map((r) => r.actual_approval);
    lineChart(bel, {
      xs, ys: act, color: "ink", height: 240, yMin: 0, yMax: 1, yTicks: [0, 0.25, 0.5, 0.75, 1], xTicks: xs,
      pad: { r: 80 },
      xFmt: (i) => q[i]?.quarter.replace("Q", " Q") ?? "", yFmt: (v) => fmt.pct(v, 0),
      decorate: ({ sx, sy }) => {
        const d = pred.map((v, i) => `${i ? "L" : "M"}${sx(i)} ${sy(v)}`).join("");
        const last = xs.length - 1;
        return `<path class="line moss" d="${d}"/>
          <text class="lbl strong" x="${sx(last) + 8}" y="${sy(pred[last]) + 4}">Predicted</text>
          <text class="lbl strong" x="${sx(last) + 8}" y="${sy(act[last]) + (act[last] > pred[last] ? -6 : 14)}">Actual</text>`;
      },
      tipHtml: (i) => `<strong>${esc(q[i].quarter)}</strong><div class="tt-row"><span>Predicted</span><span>${fmt.pct(pred[i], 0)}</span></div><div class="tt-row"><span>Actual</span><span>${fmt.pct(act[i], 0)}</span></div><div class="tt-row"><span>Schemes</span><span>${fmt.int(q[i].rows)}</span></div>`,
    });
  }
}

/* ------------------------------------------------------------------ views */
/* Views cross-fade: the old one fades out fast, the new one fades and rises in. The tab pill
   slides to the new tab. Rapid clicks cancel the half-done switch. */
let viewToken = 0;
function placeTabPill(instant = false) {
  const nav = $(".tabs"), pill = $(".tab-pill", nav), on = $("[role=tab][aria-selected=true]", nav);
  if (!pill || !on) return;
  if (instant) pill.style.transition = "none";
  pill.style.width = `${on.offsetWidth}px`;
  pill.style.transform = `translateX(${on.offsetLeft - 3}px)`;
  if (instant) { pill.getBoundingClientRect(); pill.style.transition = ""; }
}

function showView(name, { instant = false } = {}) {
  const token = ++viewToken;
  const next = $(`#view-${name}`);
  const cur = $$(".view").find((v) => !v.hidden && v !== next);
  $$(".tabs [role=tab]").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.view === name)));
  placeTabPill(instant);
  if (location.hash !== `#${name}`) history.replaceState(null, "", name === "atlas" ? location.pathname : `#${name}`);
  const animate = !instant && !reduceMotion && cur && typeof next.animate === "function";

  const swap = () => {
    if (token !== viewToken) return;
    $$(".view").forEach((v) => { v.hidden = v !== next; });
    document.body.dataset.view = name;
    window.scrollTo(0, 0);
    window.dispatchEvent(new CustomEvent("pa:view", { detail: name }));
    if (name === "underwrite" && S.under) {
      renderPriceChart(); renderClock();
      if (S.sim) histogram($("#chart-hist"), S.sim.multiple_histogram, S.sim.multiple_percentiles);
    }
    if (name === "models") loadReport();
    if (animate) {
      // the atlas holds a fixed full-screen canvas, which a transform would knock out of place
      const rise = name === "atlas" ? [] : [{ transform: "translateY(10px)" }, { transform: "none" }];
      next.animate(
        rise.length ? [{ opacity: 0, ...rise[0] }, { opacity: 1, ...rise[1] }] : [{ opacity: 0 }, { opacity: 1 }],
        { duration: 280, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" },
      );
    }
  };
  if (!animate) { swap(); return; }
  const out = cur.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 110, easing: "ease-in", fill: "forwards" });
  out.finished.then(() => { swap(); out.cancel(); }, () => {});
}

/* ------------------------------------------------------------------ actions */
async function downloadMemo() {
  const btn = $("#download-memo");
  btn.setAttribute("aria-busy", "true");
  status("Writing the memo…");
  try {
    const res = await api("/v1/report", { method: "POST", body: JSON.stringify(S.req), raw: true });
    const blob = await res.blob();
    const name = (res.headers.get("Content-Disposition") || "").match(/filename="(.+)"/)?.[1] || "IC-memo.pdf";
    const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: name });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    status("");
    toast("IC memo downloaded");
  } catch (e) {
    status(e.message);
  } finally {
    btn.removeAttribute("aria-busy");
  }
}

async function uploadXlsx(file) {
  if (!file) return;
  const body = new FormData();
  body.append("file", file);
  status("Reading the workbook…");
  try {
    const out = await api("/v1/upload-assumptions", { method: "POST", body });
    S.req.deal = { ...S.req.deal, ...out.deal };
    markEdited();
    S.req.value_approved = out.value_approved;
    S.req.value_refused = out.value_refused;
    S.req.waterfall = out.waterfall;
    if (out.target_irr != null) S.req.target_irr = out.target_irr;
    S.oddsMode = "own";
    S.req.p_approval = out.p_approval;
    status("");
    toast(`Deal terms loaded from ${file.name}`);
    syncForm();
    refresh();
  } catch (e) {
    status(e.message);
  }
}

function glossaryHtml() {
  return Object.entries(S.meta.glossary).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
}

/* ------------------------------------------------------------------ boot */
async function boot() {
  tip.el = $("#tooltip");
  initTheme();
  drawContours();
  buildForm();

  try {
    S.meta = await api("/v1/meta");
  } catch (e) {
    $("#site-title").textContent = "The service is not answering. Reload in a minute.";
    return;
  }
  S.defaults = JSON.parse(JSON.stringify(S.meta.defaults));
  S.req = JSON.parse(JSON.stringify(S.meta.defaults));
  S.req.paths = 3000;

  const badge = $("#data-badge");
  badge.hidden = false;
  if (S.meta.data === "synthetic") {
    badge.textContent = "Demo data";
    badge.classList.add("demo");
    badge.title = "Made-up planning records that show how the tool works. Not for investment decisions.";
  } else {
    badge.textContent = `Live data, ${fmt.date(S.meta.snapshot)}`;
  }
  $("#site-council").innerHTML = `<option value="">All councils</option>` + S.meta.councils.map((c) => `<option>${esc(c)}</option>`).join("");
  $("#glossary").innerHTML = glossaryHtml();
  syncForm();

  // events
  $$(".tabs [role=tab]").forEach((t) => t.addEventListener("click", () => showView(t.dataset.view)));
  $("#site-q").addEventListener("input", debounce(() => loadSites(), 250));
  ["#site-council", "#site-status", "#site-sort"].forEach((s) => $(s).addEventListener("change", () => {
    loadSites();
    if (!S.req.site_id) selectSite(null);
  }));
  $("#site-more").addEventListener("click", () => loadSites(true));
  $("#site-list").addEventListener("click", (e) => {
    const b = e.target.closest(".site-row[data-id]");
    if (b) {
      S.picked = true;
      selectSite(b.dataset.id);
      if (innerWidth <= 920) $("#main").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth" });
    }
  });
  $("#custom-site").addEventListener("click", () => selectSite(null));
  $("#calc-price").addEventListener("input", (e) => {
    const v = parse("eur", e.target.value);
    if (v >= 100000 && v <= 5e9) { S.req.deal.price = v; markEdited(); syncFormPartial(); refresh(); }
  });
  $("#calc-price").addEventListener("blur", (e) => { e.target.value = Math.round(S.req.deal.price).toLocaleString("en-IE"); });
  $("#calc-target").addEventListener("input", (e) => {
    const v = parse("pct", e.target.value);
    if (v > 0 && v <= 1) { S.req.target_irr = v; refresh(); }
  });
  $("#use-bid").addEventListener("click", () => {
    if (S.under?.max_bid) {
      const ratio = S.under.max_bid / S.req.deal.price;
      S.req.deal.price = S.under.max_bid;
      S.req.deal.acquisition_costs = Math.round(S.req.deal.acquisition_costs * ratio);
      markEdited();
      syncForm();
      refresh();
      toast("Price set to the max bid. Stamp duty and fees scaled with it.");
    }
  });
  $("#rerun").addEventListener("click", () => { S.req.seed = Math.floor(Math.random() * 1e9); runSim(); });
  $("#reset-terms").addEventListener("click", () => {
    const keep = { site_id: S.req.site_id, council: S.req.council };
    S.req = { ...JSON.parse(JSON.stringify(S.defaults)), ...keep, paths: 3000, size_to_site: Boolean(keep.site_id) };
    S.sizing = null;
    S.edited = false;
    S.oddsMode = "model";
    syncForm();
    refresh();
    toast("Deal terms reset");
  });
  $("#download-memo").addEventListener("click", downloadMemo);
  $("#upload-xlsx").addEventListener("change", (e) => { uploadXlsx(e.target.files[0]); e.target.value = ""; });
  document.addEventListener("click", (e) => {
    const b = e.target.closest(".info");
    if (!b) return;
    const r = b.getBoundingClientRect();
    tip.show(`<strong>${esc(b.dataset.term)}</strong><br>${esc(S.meta.glossary[b.dataset.term] || "")}`, r.right, r.top);
    setTimeout(() => document.addEventListener("click", () => tip.hide(), { once: true }), 0);
  });
  document.addEventListener("mouseover", (e) => {
    const b = e.target.closest(".info");
    if (b) { const r = b.getBoundingClientRect(); tip.show(`<strong>${esc(b.dataset.term)}</strong><br>${esc(S.meta.glossary[b.dataset.term] || "")}`, r.right, r.top); }
  });
  document.addEventListener("mouseout", (e) => { if (e.target.closest(".info")) tip.hide(); });
  $$(".mobile-nav [data-jump]").forEach((b) => b.addEventListener("click", () => {
    const target = b.dataset.jump === "main" ? $("#main") : $(`.${b.dataset.jump}`);
    target.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
    $$(".mobile-nav [data-jump]").forEach((x) => x.setAttribute("aria-current", String(x === b)));
  }));
  addEventListener("keydown", (e) => { if (e.key === "Escape") tip.hide(); });
  let lastW = innerWidth;
  addEventListener("resize", debounce(() => {
    if (Math.abs(innerWidth - lastW) < 8) return;
    lastW = innerWidth;
    if (S.under) { renderPriceChart(); renderClock(); }
    if (S.sim) histogram($("#chart-hist"), S.sim.multiple_histogram, S.sim.multiple_percentiles);
    if (S.reportData) drawReportCharts(S.reportData.a, S.reportData.bt);
  }, 150));

  const view = location.hash.replace("#", "");
  const nav = $(".tabs");
  nav.insertAdjacentHTML("afterbegin", '<span class="tab-pill" aria-hidden="true"></span>');
  nav.classList.add("has-pill");
  showView(["underwrite", "models", "method"].includes(view) ? view : "atlas", { instant: true });
  document.fonts?.ready.then(() => placeTabPill(true));
  addEventListener("resize", debounce(() => placeTabPill(true), 100));
  if (S.queued) { const q = S.queued; S.queued = null; underwriteFromAtlas(q.detail); }

  // first site: the newest scheme still waiting for a decision, unless the user already
  // picked one from the atlas while this was loading
  $("#site-status").value = "pending";
  await loadSites();
  if (!S.sites.length) { $("#site-status").value = "all"; await loadSites(); }
  if (S.picked) {
    if (S.site && !S.sites.some((x) => x.app_id === S.site.app_id)) { S.sites.unshift(S.site); renderSites(); }
    return;
  }
  if (S.sites.length) selectSite(S.sites[0].app_id); else selectSite(null);
}

function underwriteFromAtlas(s) {
  if (s) {
    if (!S.sites.some((x) => x.app_id === s.app_id)) { S.sites.unshift(s); renderSites(); }
    S.site = s;
    selectSite(s.app_id);
  }
  showView("underwrite");
}

/* The user changed a money term: their value wins over a site sizing still on its way. */
function markEdited() {
  S.req.size_to_site = false;
  if (S.sizing && !S.edited) { S.edited = true; renderSiteNote(); }
}

function syncFormPartial() {
  const inp = $("#f-deal-acquisition_costs");
  if (inp && document.activeElement !== inp) inp.value = show("eur", S.req.deal.acquisition_costs);
}

boot();
