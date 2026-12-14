/* Live radar + precipitation type viewer.  Each frame is a gzip file of five uint8 planes on a regular 0.02 degree grid
 * (see build.py encode()); the current-hour winter grids are one more file on a 0.05 degree grid (build_env()). */
'use strict';
(function () {
const $ = (s) => document.querySelector(s);
const TYPES = ['rain', 'snow', 'sleet', 'zr'];
const TYPE_LABEL = ['Rain', 'Snow', 'Sleet', 'Freezing rain'];
const CONF_COLORS = ['#d73027', '#fc8d59', '#fee08b', '#d9ef8b', '#91cf60', '#1a9850'];          // 25-100 %, six equal classes
const S = { man: null, i: 0, playing: false, product: 'ptype', fade: false, opacity: 0.9, cur: null, env: null, lines: null, over: new Set() };
const isEnv = () => S.product.startsWith('env_');

const rgb = (h) => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];
const pack = (c) => (0xff000000 | (c[2] << 16) | (c[1] << 8) | c[0]) >>> 0;
const LUT = TYPES.map((t) => REFL_BY_TYPE[t].map((h) => pack(rgb(h))));          // REFL_BY_TYPE comes from colors.js
const CONF = CONF_COLORS.map((h) => pack(rgb(h)));

// hourly amount: bins (in/h, lower edges) and colors by type, in the order of TYPES
const RATE_LABEL = ['Rain', 'Snow depth', 'Sleet depth', 'Flat ice'];
const RATE_BINS = [
  [0.01, 0.1, 0.25, 0.5, 1, 1.5, 2, 3, 4],
  [0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3],
  [0.05, 0.1, 0.25, 0.5, 0.75, 1],
  [0.01, 0.03, 0.05, 0.1, 0.15, 0.25],
];
const RATE_COLORS = [
  ['#a1d99b', '#41ab5d', '#006d2c', '#ffff3b', '#ffb000', '#ff6a00', '#e31a1c', '#99000d', '#ee16f5'],
  ['#c9ffff', '#93d7ff', '#5cadff', '#2885ff', '#005ef5', '#003cc0', '#001a8d', '#00043d'],
  ['#f9ddcc', '#f9bbae', '#f99f94', '#f8766f', '#e0443f', '#a50f15'],
  ['#fcc5f5', '#fc92ef', '#eb78df', '#d14dc3', '#af189f', '#5e0881'],
];
const RATE_MIN = 0.001, RATE_MAX = 20;                                          // the same as config.py
const amountOf = (code) => RATE_MIN * Math.exp(((code - 1) / 254) * Math.log(RATE_MAX / RATE_MIN));
const binOf = (t, v) => { let k = -1; while (k + 1 < RATE_BINS[t].length && v >= RATE_BINS[t][k + 1] * 0.98) k++; return k; };          // 2 % covers the byte rounding
const RATE_LUT = RATE_COLORS.map((cols, t) => Uint32Array.from({ length: 256 }, (_, c) => { const k = c ? binOf(t, amountOf(c)) : -1; return k < 0 ? 0 : pack(rgb(cols[k])); }));

// detailed winter types: the order of detail.py (0 = none)
const KIND_NAME = ['', 'Rain', 'Drizzle', 'Freezing drizzle', 'Freezing rain', 'Sleet', 'Snow', 'Wet snow', 'Snow pellets', 'Rain/snow mix', 'Freezing rain/sleet mix', 'Snow/sleet mix'];
const KIND_COLOR = ['', '#2ca25f', '#a1d99b', '#f4a6e8', '#af189f', '#f8766f', '#2885ff', '#7fe0f0', '#6a51a3', '#ffb000', '#99000d', '#b39ddb'];
const KIND = KIND_COLOR.map((h) => (h ? pack(rgb(h)) : 0));

// current-hour grids: a value below the first edge is not drawn; `below` labels an open-ended first class
const ENV = {
  env_type: { name: 'Precip type', title: 'Type if Precipitation Falls (model)' },
  // ramps are ColorBrewer: RdBu and RdYlBu diverge at freezing, BuPu, Purples and YlGnBu run one way
  env_tw: { key: 'tw', name: 'Surface wet-bulb', title: 'Surface Wet-Bulb (°F)', iso: 'tw', text: (v) => `${Math.floor(v)} °F`, below: '<10',
    edges: [-999, 10, 20, 24, 28, 30, 32, 34, 36, 40, 50], colors: ['#053061', '#2166ac', '#4393c3', '#92c5de', '#d1e5f0', '#f7f7f7', '#fddbc7', '#f4a582', '#d6604d', '#b2182b', '#67001f'] },
  env_warm: { key: 'warm', name: 'Warm layer aloft', title: 'Warmest Wet-Bulb Aloft (°C)', iso: 'warm', text: (v) => `${v.toFixed(1)} °C`, labels: ['<-8', -8, -4, -2.2, 0, 1, 2, 3, 5, 8],
    edges: [-999, -8, -4, -2.25, 0, 1, 2, 3, 5, 8], colors: ['#4575b4', '#74add1', '#abd9e9', '#e0f3f8', '#ffffbf', '#fee090', '#fdae61', '#f46d43', '#d73027', '#a50026'] },
  env_slr: { key: 'slr', name: 'Snow ratio', title: 'Snow-to-Liquid Ratio (Kuchera)', text: (v) => `${v.toFixed(0)}:1`,
    edges: [3, 8, 10, 12, 15, 18, 22], colors: ['#bfd3e6', '#9ebcda', '#8c96c6', '#8c6bb1', '#88419d', '#810f7c', '#4d004b'] },
  env_dgz: { key: 'dgz', name: 'Snow growth zone', title: 'Saturated Snow Growth Zone Depth (ft)', text: (v) => `${v.toLocaleString('en-US')} ft`,
    edges: [500, 1000, 2000, 3000, 4000, 6000], colors: ['#dadaeb', '#bcbddc', '#9e9ac8', '#807dba', '#6a51a3', '#3f007d'] },
  env_snowlevel: { key: 'snowlevel', name: 'Snow level', title: 'Snow Level (ft above sea level)', text: (v) => `${v.toLocaleString('en-US')} ft`, below: '<500',
    edges: [-999, 500, 1000, 2000, 3000, 4000, 6000, 8000, 10000], colors: ['#081d58', '#253494', '#225ea8', '#1d91c0', '#41b6c4', '#7fcdbb', '#c7e9b4', '#edf8b1', '#ffffd9'] },
};
// contour lines, drawn bottom to top.  Levels are [key in the data, color, tag on the line, name in the legend]
const RED = '#e31a1c', BLUE = '#1f4fd8';
const CONTOURS = {
  dgz: { name: 'Growth zone', width: 1.8, levels: [['2000', '#35978f', 'DGZ 2k', '2k ft'], ['4000', '#01665e', 'DGZ 4k', '4k ft']] },
  snowlevel: { name: 'Snow level', width: 1.8, levels: [['1000', '#bf812d', 'SL 1k', '1k'], ['2000', '#8c510a', 'SL 2k', '2k'], ['4000', '#543005', 'SL 4k', '4k ft']] },
  slr: { name: 'Snow ratio', width: 1.8, levels: [['10', '#807dba', '10:1', '10:1'], ['15', '#6a51a3', '15:1', '15:1'], ['20', '#3f007d', '20:1', '20:1']] },
  warm: { name: 'Aloft Tw', width: 2.2, dash: [9, 5], levels: [['28', BLUE, '28°F aloft', '28°F'], ['32', RED, '32°F aloft', '32°F']] },
  tw: { name: 'Surface Tw', width: 2.2, levels: [['28', BLUE, '28°F', '28°F'], ['32', RED, '32°F', '32°F']] },
};
// what is on: the boxes ticked under Layers, plus a wet-bulb grid's own lines while it is the product
const shownContours = () => Object.keys(CONTOURS).filter((k) => S.over.has(k) || (isEnv() && ENV[S.product].iso === k));
const classOf = (edges, v) => { let k = -1; while (k + 1 < edges.length && v >= edges[k + 1]) k++; return k; };
const envValue = (spec, meta, code) => { const q = meta.planes[spec.key], v = (code - 1) * q.step + q.offset; return v; };

// ---------------------------------------------------------------- map
const map = L.map('map', { minZoom: 3, maxZoom: 10, zoomSnap: 0.5, zoomDelta: 0.5, wheelPxPerZoomLevel: 90, zoomAnimation: false, fadeAnimation: false, markerZoomAnimation: false });
for (const [n, z] of [['base', 200], ['alerts', 230], ['wx', 250], ['iso', 280], ['bnd', 300]]) { const p = map.createPane(n); p.style.zIndex = z; p.style.pointerEvents = 'none'; }
map.fitBounds([[24.5, -124.5], [49.5, -67]]);
map.setMaxBounds([[15, -140], [59, -50]]);
const view = /^#(-?[\d.]+),(-?[\d.]+),([\d.]+)$/.exec(location.hash);
if (view) map.setView([+view[1], +view[2]], +view[3]);
L.control.scale({ metric: false, position: 'bottomright' }).addTo(map);
map.attributionControl.addAttribution('NOAA/NSSL MRMS, NCEP, NESDIS, NWS &middot; Natural Earth &middot; GeoNames &middot; search &copy; OpenStreetMap');
BM.init(map);
BM.load('basemap.json?v=__V__');

const canvas = document.createElement('canvas');
canvas.style.position = 'absolute';
map.getPane('wx').appendChild(canvas);

const isoCanvas = document.createElement('canvas');
isoCanvas.style.position = 'absolute';
map.getPane('iso').appendChild(isoCanvas);

// the lines are smoothed more for the wide view than close in; labels sit on the lines in small tags
let isoDrawn = '';          // what the line canvas holds, so that looping the radar does not redo it every frame
function drawIso(w, h) {
  const dpr = window.devicePixelRatio || 1, on = S.lines ? shownContours() : [], at = map.getCenter();
  const state = [at.lat, at.lng, map.getZoom(), w, h, dpr, S.lines && S.lines.file, ...on].join();
  if (state === isoDrawn) return;
  isoDrawn = state;
  isoCanvas.width = w * dpr; isoCanvas.height = h * dpr;
  isoCanvas.style.width = `${w}px`; isoCanvas.style.height = `${h}px`;
  L.DomUtil.setPosition(isoCanvas, map.containerPointToLayerPoint([0, 0]));
  if (!on.length) return;
  const zoom = map.getZoom(), wide = zoom < 4.5, ctx = isoCanvas.getContext('2d'), view = map.getBounds().pad(0.1), tags = [];
  ctx.scale(dpr, dpr);
  ctx.lineJoin = 'round';
  for (const field of on) {
    const spec = CONTOURS[field], set = S.lines.sets[field];
    if (!set) continue;
    const lines = set[zoom < 6.5 ? 'coarse' : 'fine'], scale = wide ? 0.6 : 1;
    const smallest = (wide ? 28 : 14) * (spec.width < 2 ? 2 : 1);          // pixels across before a line is worth drawing
    for (const [key, color, tag] of spec.levels) {
      const paths = [];
      for (const line of lines[key] || []) {
        if (!line.box) {
          let [a, b, c, d] = [999, 999, -999, -999];
          for (let i = 0; i < line.length; i += 2) { a = Math.min(a, line[i]); c = Math.max(c, line[i]); b = Math.min(b, line[i + 1]); d = Math.max(d, line[i + 1]); }
          line.box = [a, b, c, d];
        }
        const [a, b, c, d] = line.box;
        if (c < view.getWest() || a > view.getEast() || d < view.getSouth() || b > view.getNorth()) continue;
        const nw = map.latLngToContainerPoint([d, a]), se = map.latLngToContainerPoint([b, c]);
        if (Math.max(se.x - nw.x, se.y - nw.y) < smallest) continue;
        const pts = [];
        for (let i = 0; i < line.length; i += 2) pts.push(map.latLngToContainerPoint([line[i + 1], line[i]]));
        paths.push(pts);
      }
      const stroke = (style, width, dash, cap) => {
        ctx.strokeStyle = style; ctx.lineWidth = width; ctx.lineCap = cap; ctx.setLineDash(dash); ctx.beginPath();
        for (const pts of paths) pts.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
        ctx.stroke();
      };
      stroke('rgba(255,255,255,0.9)', (spec.width + 2.4) * scale, [], 'round');          // pale casing keeps the line readable over radar or fill
      stroke(color, spec.width * scale, spec.dash || [], spec.dash ? 'butt' : 'round');
      tags.push({ paths, color, tag });
    }
  }
  ctx.setLineDash([]);
  // tags go on after all the lines; the fields drawn last (wet-bulbs) get first pick of the room
  const placed = [], every = wide ? 500 : 340;
  ctx.font = '700 11px "Segoe UI", system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  for (const { paths, color, tag } of tags.reverse()) {
    const bw = ctx.measureText(tag).width + 10;
    for (const pts of paths) {
      let run = every - 120;          // pixels along the line since the last tag
      for (let i = 1; i < pts.length; i++) {
        const p = pts[i], q = pts[i - 1];
        run += Math.hypot(p.x - q.x, p.y - q.y);
        if (run < every || p.x < 40 || p.x > w - 40 || p.y < 20 || p.y > h - 20 || placed.some((o) => Math.hypot(o.x - p.x, o.y - p.y) < 90)) continue;
        placed.push({ x: p.x, y: p.y, color, tag, bw });
        run = 0;
      }
    }
  }
  for (const t of placed) {
    ctx.fillStyle = '#fff'; ctx.strokeStyle = t.color; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.roundRect(t.x - t.bw / 2, t.y - 8, t.bw, 16, 8); ctx.fill(); ctx.stroke();
    ctx.fillStyle = t.color; ctx.fillText(t.tag, t.x, t.y + 0.5);
  }
}

function draw() {
  const size = map.getSize(), w = size.x, h = size.y;
  canvas.width = w; canvas.height = h;
  L.DomUtil.setPosition(canvas, map.containerPointToLayerPoint([0, 0]));
  canvas.style.opacity = S.opacity;
  drawIso(w, h);
  if (isEnv()) { drawEnv(w, h); return; }
  const f = S.cur;
  if (!f) return;
  const g = S.man.grid, ctx = canvas.getContext('2d'), img = ctx.createImageData(w, h), out = new Uint32Array(img.data.buffer);
  const n = g.ny * g.nx, d = f.planes, rate = S.product === 'rate', detail = S.product === 'detail';
  // columns depend only on longitude and rows only on latitude, so each is worked out once
  const span = (vals, max) => vals.map((v) => { const a = Math.round(v[0]), b = Math.max(a, Math.round(v[1]) - 1); return [Math.max(0, a), Math.min(max - 1, b)]; });
  const lonAt = (x) => map.containerPointToLatLng([x, 0]).lng, latAt = (y) => map.containerPointToLatLng([0, y]).lat;
  const cols = span(Array.from({ length: w }, (_, x) => [(lonAt(x) - g.lon0) / g.dd, (lonAt(x + 1) - g.lon0) / g.dd]), g.nx);
  const rows = span(Array.from({ length: h }, (_, y) => [(g.lat0 - latAt(y)) / g.dd, (g.lat0 - latAt(y + 1)) / g.dd]), g.ny);
  for (let y = 0; y < h; y++) {
    const [j0, j1] = rows[y];
    if (j1 < j0) continue;
    const sj = Math.max(1, Math.ceil((j1 - j0 + 1) / 3));
    for (let x = 0; x < w; x++) {
      const [i0, i1] = cols[x];
      if (i1 < i0) continue;
      // zoomed out, a pixel covers several cells: show the strongest of up to 3 x 3 samples so small echoes survive
      const si = Math.max(1, Math.ceil((i1 - i0 + 1) / 3));
      let best = -1, z = 0;
      for (let j = j0; j <= j1; j += sj) for (let i = i0; i <= i1; i += si) {
        const k = j * g.nx + i, v = rate ? d[3 * n + k] : d[k];
        if (v > z && (!rate || RATE_LUT[d[n + k]][v])) { z = v; best = k; }
      }
      if (best < 0) continue;
      const type = d[n + best], conf = d[2 * n + best];
      let c = rate ? RATE_LUT[type][z] : detail ? KIND[d[4 * n + best]]
        : S.product === 'conf' ? CONF[Math.max(0, Math.min(5, Math.floor((conf - 25) / 12.5)))] : LUT[type][Math.max(0, Math.min(LUT[0].length - 1, z - REFL_MIN))];
      if (S.fade && conf < 60) c = ((c & 0x00ffffff) | (0x66000000)) >>> 0;
      out[y * w + x] = c;
    }
  }
  ctx.putImageData(img, 0, 0);
}
function drawEnv(w, h) {
  const f = S.env;
  if (!f) return;
  const g = f.meta.grid, n = g.ny * g.nx, d = f.planes, spec = ENV[S.product];
  const plane = spec.key ? f.meta.planes[spec.key].plane : 0;
  const lut = new Uint32Array(256);          // byte -> pixel, a little see-through so warnings and the map show faintly
  for (let c = 1; c < 256; c++) {
    const hex = spec.key ? spec.colors[classOf(spec.edges, envValue(spec, f.meta, c))] : KIND_COLOR[c];
    if (hex) lut[c] = ((pack(rgb(hex)) & 0x00ffffff) | 0xcc000000) >>> 0;
  }
  const ctx = canvas.getContext('2d'), img = ctx.createImageData(w, h), out = new Uint32Array(img.data.buffer);
  const cols = Int32Array.from({ length: w }, (_, x) => Math.round((map.containerPointToLatLng([x + 0.5, 0]).lng - g.lon0) / g.dd));
  for (let y = 0; y < h; y++) {
    const j = Math.round((g.lat0 - map.containerPointToLatLng([0, y + 0.5]).lat) / g.dd);
    if (j < 0 || j >= g.ny) continue;
    for (let x = 0; x < w; x++) if (cols[x] >= 0 && cols[x] < g.nx) out[y * w + x] = lut[d[plane * n + j * g.nx + cols[x]]];
  }
  ctx.putImageData(img, 0, 0);
}

let queued = false;
const redraw = () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; draw(); }); } };
map.on('moveend resize', () => { const c = map.getCenter(); history.replaceState(null, '', `#${c.lat.toFixed(3)},${c.lng.toFixed(3)},${map.getZoom()}`); redraw(); });
map.on('movestart zoomstart', () => { $('#tip').hidden = true; });
map.on('zoomstart', () => { isoDrawn = ''; for (const c of [canvas, isoCanvas]) c.getContext('2d').clearRect(0, 0, c.width, c.height); });

// ---------------------------------------------------------------- frames
const gunzip = async (buf) => new Uint8Array(await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());

// the contour lines of the current model hour, fetched only once something needs them
let linesJob = null;
function loadLines() {
  const meta = S.man && S.man.env;
  if (!meta || !meta.lines) return Promise.resolve();
  if (linesJob && linesJob.file === meta.lines) return linesJob.done;
  const job = linesJob = { file: meta.lines };
  job.done = (async () => {
    try {
      const r = await fetch('data/' + meta.lines);
      if (!r.ok) throw new Error(`${meta.lines} ${r.status}`);
      const sets = JSON.parse(new TextDecoder().decode(await gunzip(await r.arrayBuffer())));
      if (linesJob !== job) return;          // a newer hour was asked for meanwhile
      S.lines = { file: meta.lines, time: meta.time, sets };
      legend(); redraw();
    } catch (e) { console.warn(e); if (linesJob === job) linesJob = null; }          // try again next time
  })();
  return job.done;
}

async function loadEnv() {
  const meta = S.man && S.man.env;
  if (!meta) { S.env = null; $('#timeLabel').textContent = 'No model grid in this update'; redraw(); return; }
  if (shownContours().length) loadLines();
  if (!S.env || S.env.meta.file !== meta.file) {
    try {
      const r = await fetch('data/' + meta.file);
      if (!r.ok) throw new Error(`${meta.file} ${r.status}`);
      S.env = { planes: await gunzip(await r.arrayBuffer()), meta };
    } catch (e) { console.warn(e); $('#timeLabel').textContent = 'Could not load the model grid'; return; }
  }
  if (isEnv()) { $('#timeLabel').textContent = `Model grid · ${fmt(new Date(meta.time), 'America/New_York')} ET`; redraw(); about(); }
}

const cache = new Map();          // file -> Promise of { planes }; a few decoded frames only (37 MB each)
const packed = new Map();         // file -> compressed bytes, so looping does not download again
function frame(meta) {
  let p = cache.get(meta.file);
  if (p) { cache.delete(meta.file); cache.set(meta.file, p); return p; }
  p = (async () => {
    let buf = packed.get(meta.file);
    if (!buf) {
      const r = await fetch('data/' + meta.file);
      if (!r.ok) throw new Error(`${meta.file} ${r.status}`);
      buf = await r.arrayBuffer(); packed.set(meta.file, buf);
    }
    return { planes: await gunzip(buf), meta };
  })();
  p.catch(() => cache.delete(meta.file));
  cache.set(meta.file, p);
  while (cache.size > 4) cache.delete(cache.keys().next().value);
  return p;
}

const fmt = (d, zone) => d.toLocaleString('en-US', { timeZone: zone, weekday: 'short', hour: 'numeric', minute: '2-digit' });
async function show(i) {
  const fr = S.man.frames;
  S.i = Math.max(0, Math.min(fr.length - 1, i));
  $('#rngTime').value = S.i;
  const meta = fr[S.i], t = new Date(meta.time);
  if (!isEnv()) $('#timeLabel').textContent = `${fmt(t, 'America/New_York')} ET · ${meta.time.slice(11, 16)}Z`;
  try {
    const f = await frame(meta);
    if (S.man.frames[S.i].file !== meta.file) return;
    S.cur = f; redraw(); about();
  } catch (e) { console.warn(e); $('#status').textContent = 'Could not load that frame'; }
}

function status() {
  const fr = S.man.frames, last = new Date(fr[fr.length - 1].time), age = Math.round((Date.now() - last) / 60000);
  $('#status').textContent = `Latest radar ${fmt(last, 'America/New_York')} ET (${age} min old)`;
  $('#status').classList.toggle('stale', age > 30);
}

async function refresh() {
  try {
    const r = await fetch('data/manifest.json?t=' + Date.now(), { cache: 'no-store' });
    if (!r.ok) throw new Error(r.status);
    const man = await r.json();
    if (!man.frames.length) throw new Error('no frames');
    const atEnd = !S.man || S.i === S.man.frames.length - 1, here = S.man && S.man.frames[S.i].time;
    S.man = man;
    const keep = new Set(man.frames.map((f) => f.file));
    for (const k of packed.keys()) if (!keep.has(k)) packed.delete(k);
    $('#rngTime').max = man.frames.length - 1;
    status();
    const j = man.frames.findIndex((f) => f.time === here);
    if (!S.playing) await show(atEnd || j < 0 ? man.frames.length - 1 : j);
    if (isEnv()) await loadEnv(); else if (S.over.size) await loadLines();
  } catch (e) { if (!S.man) $('#status').textContent = 'No data yet: run the "Update radar" workflow'; else status(); }
}

// ---------------------------------------------------------------- legend, hover, sources
function legend() {
  const el = $('#legend');
  const swatches = (names, colors) => '<div class="keys">' + names.map((t, k) => `<span><i style="background:${colors[k]}"></i>${t}</span>`).join('') + '</div>';
  const bins = (labels, colors) => '<div class="bins wide">' + labels.map((t, k) => `<i><b style="background:${colors[k]}"></b>${t}</i>`).join('') + '</div>';
  const lineKey = () => {
    const on = shownContours().reverse();
    if (!on.length) return '';
    const when = S.lines ? `, ${fmt(new Date(S.lines.time), 'America/New_York')} ET` : '';
    return `<div class="lines"><div><span>Model lines${when}</span></div>` + on.map((k) => `<div><span>${CONTOURS[k].name}</span>`
      + CONTOURS[k].levels.slice().sort((a, b) => (k === 'tw' || k === 'warm' ? b[0] - a[0] : a[0] - b[0]))
        .map(([, color, , text]) => `<span><i style="background:${CONTOURS[k].dash ? `repeating-linear-gradient(90deg,${color} 0 5px,#fff 5px 8px)` : color}"></i>${text}</span>`).join('') + '</div>').join('') + '</div>';
  };
  const done = (html) => { el.innerHTML = html + lineKey() + alertKey(); };
  if (S.product === 'detail' || S.product === 'env_type') {
    done(`<b class="t">${S.product === 'detail' ? 'Precipitation Type' : ENV.env_type.title}</b>` + swatches(KIND_NAME.slice(1), KIND_COLOR.slice(1)));
    return;
  }
  if (isEnv()) {
    const spec = ENV[S.product];
    const marks = spec.labels || spec.edges.map((v, k) => (k === 0 && spec.below ? spec.below : spec.key === 'dgz' || spec.key === 'snowlevel' ? (v >= 1000 ? `${v / 1000}k` : v) : v));
    done(`<b class="t">${spec.title}</b>` + bins(marks, spec.colors));
    return;
  }
  if (S.product === 'rate') {
    done('<b class="t">Precipitation Rate (inches per hour)</b>' + RATE_BINS.map((edges, t) => `<div class="rate"><span>${RATE_LABEL[t]}</span><div class="bins">`
      + edges.map((v, k) => `<i><b style="background:${RATE_COLORS[t][k]}"></b>${String(v).replace(/^0/, '')}</i>`).join('') + '</div></div>').join(''));
    return;
  }
  if (S.product === 'conf') {
    done('<b class="t">Probability of the Type Shown</b>' + CONF_COLORS.map((c, k) => `<div class="row"><i style="width:14px;height:10px;background:${c}"></i>${Math.round(25 + 12.5 * k)}–${Math.round(37.5 + 12.5 * k)}%</div>`).join(''));
    return;
  }
  el.innerHTML = '<b class="t">Reflectivity (dBZ) by Precipitation Type</b>' + TYPE_LABEL.map((l, k) => `<div class="row"><span>${l}</span><canvas data-k="${k}" width="${REFL_N}" height="1"></canvas></div>`).join('')
    + '<div class="ticks">' + [10, 20, 30, 40, 50, 60, 70].map((v) => `<i style="left:${(100 * (v - REFL_MIN)) / REFL_N}%">${v}</i>`).join('') + '</div>';
  for (const c of el.querySelectorAll('canvas')) { const x = c.getContext('2d'); REFL_BY_TYPE[TYPES[+c.dataset.k]].forEach((col, i) => { x.fillStyle = col; x.fillRect(i, 0, 1, 1); }); }
  el.insertAdjacentHTML('beforeend', lineKey() + alertKey());          // added after, so the filled canvases are left alone
}

function about() {
  const shown = isEnv() ? S.env : S.cur;
  if (!shown) return;
  const rows = Object.entries(shown.meta.sources).map(([k, v]) => `<tr><td>${k}</td><td>${v}</td></tr>`).join('');
  $('#about').innerHTML = `<h3>Inputs for this ${isEnv() ? 'grid' : 'frame'}</h3><table>${rows}</table>
    <p>Echoes of 9 dBZ and up from MRMS base reflectivity. Background type is a weighted blend: HRRR Bourgouin 45%, RRFS Bourgouin 30%, HRRR model p-type 25%, with the low levels corrected to RTMA.
    Bright band and correlation coefficient can only move probability away from snow. A decision tree applies surface wet-bulb and cloud-top limits, then METAR and mPING reports pull nearby cells toward what is observed.</p>
    <p>Precipitation rate is the intensity at this time as inches per hour, not a total. Rain: MRMS rate. Snow depth: liquid x Kuchera ratio. Sleet depth: liquid x 3. Flat ice: FRAM.</p>
    <p>The finer types add rules of thumb: drizzle is a weak echo from a shallow or warm-topped cloud, wet snow has a surface wet-bulb of -0.5 °C or warmer, snow pellets need steep lapse rates, and a mix means both types are at least 30% likely.
    The model grids are the current hour from HRRR and RRFS with RTMA at the surface. They are not a forecast.</p>
    <p>Alert areas: NWS watch, warning and advisory map service, read by your browser every 2 minutes. Place search: OpenStreetMap Nominatim.</p>
    <p><b>Experimental.</b> The weights and thresholds are first guesses that have not been verified. Not for safety decisions; use official NWS products.</p>`;
}

function valueAt(ll) {
  if (isEnv()) {
    const f = S.env;
    if (!f) return null;
    const g = f.meta.grid, i = Math.round((ll.lng - g.lon0) / g.dd), j = Math.round((g.lat0 - ll.lat) / g.dd);
    if (i < 0 || j < 0 || i >= g.nx || j >= g.ny) return null;
    const spec = ENV[S.product], k = j * g.nx + i;
    const code = f.planes[(spec.key ? f.meta.planes[spec.key].plane : 0) * g.ny * g.nx + k];
    if (!code) return null;
    if (!spec.key) return KIND_NAME[code];
    const v = envValue(spec, f.meta, code);
    return v < spec.edges[0] ? null : `${spec.name} - ${spec.text(v)}`;
  }
  if (!S.cur) return null;
  const g = S.man.grid, d = S.cur.planes, n = g.ny * g.nx;
  const i = Math.round((ll.lng - g.lon0) / g.dd), j = Math.round((g.lat0 - ll.lat) / g.dd), k = j * g.nx + i;
  if (i < 0 || j < 0 || i >= g.nx || j >= g.ny || !d[k]) return null;
  const top = d[n + k];
  if (S.product === 'detail') return `${KIND_NAME[d[4 * n + k]]} - ${d[k]} dBZ`;
  if (S.product === 'conf') return `${TYPE_LABEL[top]} - ${d[2 * n + k]}%`;
  if (S.product === 'rate') {
    const code = d[3 * n + k];
    return RATE_LUT[top][code] ? `${TYPE_LABEL[top]} - ${amountOf(code).toFixed(2)} in/hr` : null;
  }
  return `${TYPE_LABEL[top]} - ${d[k]} dBZ`;
}

function hover(e) {
  const tip = $('#tip'), text = valueAt(e.latlng);
  if (!text) { tip.hidden = true; return; }
  tip.textContent = text;
  tip.hidden = false;
  const W = map.getSize(), x = e.containerPoint.x, y = e.containerPoint.y;
  tip.style.left = `${x + 16 + tip.offsetWidth > W.x ? x - tip.offsetWidth - 14 : x + 16}px`;
  tip.style.top = `${y + 16 + tip.offsetHeight > W.y ? y - tip.offsetHeight - 14 : y + 16}px`;
}
map.on('mousemove click', hover);
map.on('mouseout', () => { $('#tip').hidden = true; });

// ---------------------------------------------------------------- controls
let timer = 0;
function play(on) {
  S.playing = on && !!S.man;
  $('#btnPlay').textContent = S.playing ? 'Pause' : 'Play';
  clearTimeout(timer);
  const step = async () => {
    if (!S.playing) return;
    await show((S.i + 1) % S.man.frames.length);
    if (S.playing) timer = setTimeout(step, S.i === S.man.frames.length - 1 ? 1500 : 450);
  };
  if (S.playing) step();
}
$('#btnPlay').onclick = () => play(!S.playing);
$('#btnPrev').onclick = () => { play(false); if (S.man) show(S.i - 1); };
$('#btnNext').onclick = () => { play(false); if (S.man) show(S.i + 1); };
$('#rngTime').oninput = (e) => { play(false); if (S.man) show(+e.target.value); };
$('#selProduct').onchange = async (e) => {
  S.product = e.target.value;
  if (isEnv()) play(false);
  for (const id of ['#btnPlay', '#btnPrev', '#btnNext', '#rngTime', '#chkFade']) $(id).disabled = isEnv();          // one time only, no loop
  $('#tip').hidden = true;
  legend(); redraw();
  if (isEnv()) await loadEnv(); else if (S.man) await show(S.i);
  about();
};
$('#chkFade').onchange = (e) => { S.fade = e.target.checked; redraw(); };
$('#rngOpacity').oninput = (e) => { S.opacity = e.target.value / 100; canvas.style.opacity = S.opacity; };
$('#btnAbout').onclick = () => { $('#about').hidden = !$('#about').hidden; };
for (const c of document.querySelectorAll('[data-bm]')) c.onchange = () => BM.set({ [c.dataset.bm]: c.checked });
$('#btnTheme').onclick = () => { const dark = document.body.classList.toggle('dark'); $('#btnTheme').textContent = dark ? 'Light' : 'Dark'; BM.set({ theme: dark ? 'dark' : 'light' }); };

// ---------------------------------------------------------------- NWS winter alert areas, drawn under the weather
// product name, official NWS map color, group.  Later entries are drawn on top.
const ALERTS = [
  ['Frost Advisory', '#6495ed', 'cold'], ['Freeze Watch', '#00ffff', 'cold'], ['Freeze Warning', '#483d8b', 'cold'], ['Cold Weather Advisory', '#afeeee', 'cold'],
  ['Extreme Cold Watch', '#5f9ea0', 'cold'], ['Extreme Cold Warning', '#0000ff', 'cold'],
  ['Freezing Fog Advisory', '#008080', 'winter'], ['Winter Weather Advisory', '#7b68ee', 'winter'], ['Winter Storm Watch', '#4682b4', 'winter'], ['Winter Storm Warning', '#ff69b4', 'winter'],
  ['Lake Effect Snow Warning', '#008b8b', 'winter'], ['Ice Storm Warning', '#8b008b', 'winter'], ['Blizzard Warning', '#ff4500', 'winter'], ['Snow Squall Warning', '#c71585', 'winter'],
];
const ALERT = new Map(ALERTS.map(([name, color, group], rank) => [name, { color, group, rank }]));
const ALERT_URL = 'https://mapservices.weather.noaa.gov/eventdriven/rest/services/WWA/watch_warn_adv/MapServer';
const A = { list: [], on: { winter: true, cold: false }, failed: false, layer: null, renderer: L.canvas({ pane: 'alerts', padding: 0.3 }) };

async function alertFeatures(layer) {
  const out = [];
  for (let offset = 0; offset < 20000;) {
    const q = new URLSearchParams({ where: `prod_type IN (${ALERTS.map((a) => `'${a[0]}'`).join(',')})`, outFields: 'prod_type,onset,ends,expiration',
      geometry: '-130,20,-60,55', geometryType: 'esriGeometryEnvelope', inSR: '4326', spatialRel: 'esriSpatialRelIntersects', outSR: '4326', geometryPrecision: '3', maxAllowableOffset: '0.01', resultOffset: String(offset), f: 'geojson' });
    const r = await fetch(`${ALERT_URL}/${layer}/query?${q}`);
    if (!r.ok) throw new Error(r.status);
    const j = await r.json();
    if (!j.features) throw new Error('no features in the reply');
    out.push(...j.features);
    if (!(j.exceededTransferLimit || (j.properties && j.properties.exceededTransferLimit)) || !j.features.length) break;
    offset += j.features.length;
  }
  return out;
}

async function loadAlerts() {
  try {
    const all = (await Promise.all([alertFeatures(1), alertFeatures(0)])).flat();          // zone-based products, then storm-based (snow squalls)
    A.list = all.filter((f) => f.geometry && ALERT.has(f.properties.prod_type)).map((f) => {
      const polys = f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : f.geometry.coordinates;
      let w = 180, s = 90, e = -180, n = -90;
      for (const poly of polys) for (const [x, y] of poly[0]) { w = Math.min(w, x); e = Math.max(e, x); s = Math.min(s, y); n = Math.max(n, y); }
      return { f, polys, box: [w, s, e, n], name: f.properties.prod_type, ...ALERT.get(f.properties.prod_type) };
    }).sort((a, b) => a.rank - b.rank);
    A.failed = false;
  } catch (e) { console.warn('alerts', e); A.failed = true; }          // the areas already on the map stay
  drawAlerts();
}

function drawAlerts() {
  if (A.layer) A.layer.remove();
  const shown = A.list.filter((a) => A.on[a.group]);
  A.layer = L.geoJSON(shown.map((a) => a.f), { renderer: A.renderer, pane: 'alerts', interactive: false,
    style: (f) => { const c = ALERT.get(f.properties.prod_type).color; return { color: c, weight: 1.2, opacity: 1, fillColor: c, fillOpacity: 0.4 }; } }).addTo(map);
  legend();
}

function alertKey() {
  const names = [...new Set(A.list.filter((a) => A.on[a.group]).map((a) => a.name))].reverse();
  if (!names.length && !A.failed) return '';
  return '<div class="alerts"><b>NWS alerts' + (A.failed ? ' (not updating)' : '') + '</b><div class="keys">' + names.map((t) => `<span><i style="background:${ALERT.get(t).color}"></i>${t}</span>`).join('') + '</div></div>';
}

// even-odd test over the rings, so holes are honored
function inRings(rings, x, y) {
  let inside = false;
  for (const r of rings) for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    if ((r[i][1] > y) !== (r[j][1] > y) && x < ((r[j][0] - r[i][0]) * (y - r[i][1])) / (r[j][1] - r[i][1]) + r[i][0]) inside = !inside;
  }
  return inside;
}

map.on('click', (e) => {
  const x = e.latlng.lng, y = e.latlng.lat, lines = new Map();
  for (const a of [...A.list].reverse()) {
    if (!A.on[a.group] || x < a.box[0] || x > a.box[2] || y < a.box[1] || y > a.box[3] || !a.polys.some((p) => inRings(p, x, y))) continue;
    const p = a.f.properties, start = p.onset && new Date(p.onset), end = new Date(p.ends || p.expiration);
    const when = (start && start > Date.now() ? `from ${fmt(start, 'America/New_York')} ` : '') + (Number.isNaN(end.getTime()) ? '' : `until ${fmt(end, 'America/New_York')}`);
    lines.set(`${a.name}|${when}`, `<div class="al"><i style="background:${a.color}"></i><b>${a.name}</b><br>${when} ET</div>`);
  }
  if (lines.size) L.popup({ autoPan: false, maxWidth: 280 }).setLatLng(e.latlng).setContent([...lines.values()].join('')).openOn(map);
});

// ---------------------------------------------------------------- location search and regions
const REGIONS = {
  conus: [[24.5, -124.5], [49.5, -67]], nne: [[42.7, -73.5], [47.5, -66.9]], newengland: [[40.9, -73.8], [47.5, -66.9]], northeast: [[38.8, -80.6], [47.5, -66.9]],
  midatlantic: [[36.5, -83.5], [42.5, -73.8]], southeast: [[24.5, -92], [37, -75.5]], midwest: [[37, -97.5], [49.5, -80.5]], nplains: [[40, -111], [49.5, -92]],
  splains: [[25.8, -107], [40, -91]], rockies: [[36.5, -117], [49, -102]], southwest: [[31, -124.5], [42, -103]], northwest: [[41.5, -125], [49.5, -110]],
};
let pin = null;
const unpin = () => { if (pin) { pin.remove(); pin = null; } };
$('#selRegion').onchange = (e) => {
  if (!e.target.value) return;
  unpin();
  map.closePopup();
  map.fitBounds(REGIONS[e.target.value]);
  e.target.value = '';          // so the same region can be picked again
};

let places = null;
async function localPlace(q) {          // fallback: the basemap's own cities, the biggest match first
  places = places || (await (await fetch('basemap.json?v=__V__')).json()).places;
  const want = q.split(',')[0].trim().toLowerCase();
  const hit = places.find((p) => p[0].toLowerCase() === want);
  return hit && { lat: hit[1], lon: hit[2], name: hit[0] };
}
async function geocode(q) {
  const ll = /^\s*(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)\s*$/.exec(q);
  if (ll) {
    const lat = +ll[1], lon = +ll[2] > 0 ? -+ll[2] : +ll[2];          // CONUS longitudes are west, with or without the minus sign
    return lat > 15 && lat < 59 && lon > -140 && lon < -50 ? { lat, lon, name: `${lat}, ${lon}` } : null;
  }
  try {
    const zip = /^\d{5}$/.test(q), p = new URLSearchParams({ format: 'jsonv2', limit: '1', countrycodes: zip ? 'us' : 'us,ca,mx', [zip ? 'postalcode' : 'q']: q });
    const r = await fetch('https://nominatim.openstreetmap.org/search?' + p);
    if (!r.ok) throw new Error(r.status);
    const [hit] = await r.json();
    return hit ? { lat: +hit.lat, lon: +hit.lon, name: hit.display_name.split(',').slice(0, 2).join(',') } : null;
  } catch (e) { console.warn('search', e); return localPlace(q); }
}
$('#frmFind').onsubmit = async (e) => {
  e.preventDefault();
  const q = $('#txtFind').value.trim();
  if (!q) return;
  $('#findMsg').textContent = 'Searching…';
  let hit = null;
  try { hit = await geocode(q); } catch (err) { console.warn(err); }
  $('#findMsg').textContent = hit ? '' : 'Not found';
  if (!hit) return;
  unpin();
  map.closePopup();
  pin = L.circleMarker([hit.lat, hit.lon], { radius: 7, color: '#111', weight: 2.5, fillColor: '#fff', fillOpacity: 0.9, interactive: false }).addTo(map);
  map.setView([hit.lat, hit.lon], 9);
  $('#txtFind').blur();
};

for (const c of document.querySelectorAll('[data-ov]')) {
  c.checked = false;          // browsers like to restore ticks on reload
  c.onchange = async () => {
    S.over[c.checked ? 'add' : 'delete'](c.dataset.ov);
    legend(); redraw();
    if (c.checked) await loadLines();
  };
}
for (const c of document.querySelectorAll('[data-al]')) c.onchange = () => { A.on[c.dataset.al] = c.checked; map.closePopup(); drawAlerts(); };
$('#legend').onclick = () => $('#legend').classList.toggle('min');
if (matchMedia('(max-width: 700px)').matches) $('#legend').classList.add('min');
legend();
refresh();
loadAlerts();
setInterval(refresh, 120e3);
setInterval(loadAlerts, 120e3);
})();
