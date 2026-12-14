/* Live radar + precipitation type viewer.  Each frame is a gzip file of six uint8 planes on a regular 0.02 degree grid (see build.py encode()). */
'use strict';
(function () {
const $ = (s) => document.querySelector(s);
const TYPES = ['rain', 'snow', 'sleet', 'zr'];
const TYPE_LABEL = ['Rain', 'Snow', 'Sleet', 'Freezing rain'];
const RULES = [[1, 'Radar melting layer moved probability from snow'], [2, 'Warm cloud tops (drizzle rule)'], [4, 'Surface wet-bulb ≥ 3 °C: rain'], [8, 'No melting in the column: snow'], [16, 'Nudged by surface reports']];
const CONF_COLORS = ['#d73027', '#fc8d59', '#fee08b', '#d9ef8b', '#91cf60', '#1a9850'];          // 25-100 %, six equal classes
const S = { man: null, i: 0, playing: false, product: 'ptype', fade: false, opacity: 0.9, cur: null };

const rgb = (h) => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];
const pack = (c) => (0xff000000 | (c[2] << 16) | (c[1] << 8) | c[0]) >>> 0;
const LUT = TYPES.map((t) => REFL_BY_TYPE[t].map((h) => pack(rgb(h))));          // REFL_BY_TYPE comes from colors.js
const CONF = CONF_COLORS.map((h) => pack(rgb(h)));

// ---------------------------------------------------------------- map
const map = L.map('map', { minZoom: 3, maxZoom: 10, zoomSnap: 0.5, zoomDelta: 0.5, wheelPxPerZoomLevel: 90, zoomAnimation: false, fadeAnimation: false, markerZoomAnimation: false });
for (const [n, z] of [['base', 200], ['wx', 250], ['bnd', 300]]) { const p = map.createPane(n); p.style.zIndex = z; p.style.pointerEvents = 'none'; }
map.fitBounds([[24.5, -124.5], [49.5, -67]]);
map.setMaxBounds([[15, -140], [59, -50]]);
const view = /^#(-?[\d.]+),(-?[\d.]+),([\d.]+)$/.exec(location.hash);
if (view) map.setView([+view[1], +view[2]], +view[3]);
L.control.scale({ metric: false, position: 'bottomright' }).addTo(map);
map.attributionControl.addAttribution('NOAA/NSSL MRMS, NCEP, NESDIS &middot; Natural Earth &middot; GeoNames');
BM.init(map);
BM.load('basemap.json?v=__V__');

const canvas = document.createElement('canvas');
canvas.style.position = 'absolute';
map.getPane('wx').appendChild(canvas);

function draw() {
  const size = map.getSize(), w = size.x, h = size.y;
  canvas.width = w; canvas.height = h;
  L.DomUtil.setPosition(canvas, map.containerPointToLayerPoint([0, 0]));
  canvas.style.opacity = S.opacity;
  const f = S.cur;
  if (!f) return;
  const g = S.man.grid, ctx = canvas.getContext('2d'), img = ctx.createImageData(w, h), out = new Uint32Array(img.data.buffer);
  const n = g.ny * g.nx, d = f.planes;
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
      for (let j = j0; j <= j1; j += sj) for (let i = i0; i <= i1; i += si) { const k = j * g.nx + i; if (d[k] > z) { z = d[k]; best = k; } }
      if (best < 0) continue;
      const conf = d[2 * n + best];
      let c = S.product === 'conf' ? CONF[Math.max(0, Math.min(5, Math.floor((conf - 25) / 12.5)))] : LUT[d[n + best] & 3][Math.max(0, Math.min(LUT[0].length - 1, z - REFL_MIN))];
      if (S.fade && conf < 60) c = ((c & 0x00ffffff) | (0x66000000)) >>> 0;
      out[y * w + x] = c;
    }
  }
  ctx.putImageData(img, 0, 0);
}
let queued = false;
const redraw = () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; draw(); }); } };
map.on('moveend resize', () => { const c = map.getCenter(); history.replaceState(null, '', `#${c.lat.toFixed(3)},${c.lng.toFixed(3)},${map.getZoom()}`); redraw(); });
map.on('movestart zoomstart', () => { $('#tip').hidden = true; });
map.on('zoomstart', () => canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height));

// ---------------------------------------------------------------- frames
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
    const planes = new Uint8Array(await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
    return { planes, meta };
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
  $('#timeLabel').textContent = `${fmt(t, 'America/New_York')} ET · ${meta.time.slice(11, 16)}Z`;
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
  } catch (e) { if (!S.man) $('#status').textContent = 'No data yet: run the "Update radar" workflow'; else status(); }
}

// ---------------------------------------------------------------- legend, hover, sources
function legend() {
  const el = $('#legend');
  if (S.product === 'conf') {
    el.innerHTML = '<b class="t">Probability of the Type Shown</b>' + CONF_COLORS.map((c, k) => `<div class="row"><i style="width:14px;height:10px;background:${c}"></i>${Math.round(25 + 12.5 * k)}–${Math.round(37.5 + 12.5 * k)}%</div>`).join('');
    return;
  }
  el.innerHTML = '<b class="t">Reflectivity (dBZ) by Precipitation Type</b>' + TYPE_LABEL.map((l, k) => `<div class="row"><span>${l}</span><canvas data-k="${k}" width="${REFL_N}" height="1"></canvas></div>`).join('')
    + '<div class="ticks">' + [10, 20, 30, 40, 50, 60, 70].map((v) => `<i style="left:${(100 * (v - REFL_MIN)) / REFL_N}%">${v}</i>`).join('') + '</div>';
  for (const c of el.querySelectorAll('canvas')) { const x = c.getContext('2d'); REFL_BY_TYPE[TYPES[+c.dataset.k]].forEach((col, i) => { x.fillStyle = col; x.fillRect(i, 0, 1, 1); }); }
}

function about() {
  if (!S.cur) return;
  const rows = Object.entries(S.cur.meta.sources).map(([k, v]) => `<tr><td>${k}</td><td>${v}</td></tr>`).join('');
  $('#about').innerHTML = `<h3>Inputs for this frame</h3><table>${rows}</table>
    <p>Echoes of 9 dBZ and up from MRMS base reflectivity. Background type is a weighted blend: HRRR Bourgouin 45%, RRFS Bourgouin 30%, HRRR model p-type 25%, with the low levels corrected to RTMA.
    Bright band and correlation coefficient can only move probability away from snow. A decision tree applies surface wet-bulb and cloud-top limits, then METAR and mPING reports pull nearby cells toward what is observed.</p>
    <p><b>Experimental.</b> The weights and thresholds are first guesses that have not been verified. Not for safety decisions; use official NWS products.</p>`;
}

function hover(e) {
  const tip = $('#tip');
  if (!S.cur) return;
  const g = S.man.grid, d = S.cur.planes, n = g.ny * g.nx;
  const i = Math.round((e.latlng.lng - g.lon0) / g.dd), j = Math.round((g.lat0 - e.latlng.lat) / g.dd);
  const k = j * g.nx + i;
  if (i < 0 || j < 0 || i >= g.nx || j >= g.ny || !d[k]) { tip.hidden = true; return; }
  const top = d[n + k] & 3, second = (d[n + k] >> 2) & 3, p1 = d[2 * n + k], p2 = d[3 * n + k], twC = d[4 * n + k] / 2 - 50, fl = d[5 * n + k];
  tip.innerHTML = `<b>${TYPE_LABEL[top]} · ${d[k]} dBZ</b><div>${p1}% ${TYPE_LABEL[top].toLowerCase()}${p2 >= 5 ? `, ${p2}% ${TYPE_LABEL[second].toLowerCase()}` : ''}</div>`
    + `<div>Surface wet-bulb ${(twC * 1.8 + 32).toFixed(0)} °F (${twC.toFixed(1)} °C)</div>` + RULES.filter((r) => fl & r[0]).map((r) => `<small>${r[1]}</small>`).join('')
    + `<small>${e.latlng.lat.toFixed(2)}, ${e.latlng.lng.toFixed(2)}</small>`;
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
$('#selProduct').onchange = (e) => { S.product = e.target.value; legend(); redraw(); };
$('#chkFade').onchange = (e) => { S.fade = e.target.checked; redraw(); };
$('#rngOpacity').oninput = (e) => { S.opacity = e.target.value / 100; canvas.style.opacity = S.opacity; };
$('#btnAbout').onclick = () => { $('#about').hidden = !$('#about').hidden; };
for (const c of document.querySelectorAll('[data-bm]')) c.onchange = () => BM.set({ [c.dataset.bm]: c.checked });
$('#btnTheme').onclick = () => { const dark = document.body.classList.toggle('dark'); $('#btnTheme').textContent = dark ? 'Light' : 'Dark'; BM.set({ theme: dark ? 'dark' : 'light' }); };

$('#legend').onclick = () => $('#legend').classList.toggle('min');
if (matchMedia('(max-width: 700px)').matches) $('#legend').classList.add('min');
legend();
refresh();
setInterval(refresh, 120e3);
})();
