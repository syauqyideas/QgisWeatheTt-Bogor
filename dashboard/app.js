/* ══════════════════════════════════════════════════════════════════════
   BOGOR WEATHER OPS — app.js
   Peta 2.5D (MapLibre GL + DEM terrarium) · data Open-Meteo · OSM
   ══════════════════════════════════════════════════════════════════════ */
'use strict';

const REFRESH_MS = 5 * 60 * 1000;
const GLYPHS = 'https://fonts.openmaptiles.org/{fontstack}/{range}.pbf';

/* ── konfigurasi basemap (diisi lewat dashboard/config.js atau env CARTO_API_KEY) ── */
const CFG = window.BOGOR_CONFIG || {};
const CARTO_KEY = String(CFG.cartoKey || '').trim();
const CARTO_ATTR = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, ' +
  '© <a href="https://carto.com/attribution/">CARTO</a>';
function cartoTiles(style) {
  const base = `https://basemaps.cartocdn.com/rastertiles/${style}/{z}/{x}/{y}.png`;
  return CARTO_KEY ? `${base}?key=${encodeURIComponent(CARTO_KEY)}` : base;
}

const state = {
  data: null,
  stations: [],
  selected: null,
  metric: 'temp',
  basemap: 'dark',      // 'dark' | 'light'
  terrain: true,
  radar: false,
  region: 'all',
  query: '',
  radarTiles: null,
  lastFetch: 0,
  fetching: false,
  geo: null,
  qgisPreview: false,
};

/* ───────────────────────── skala warna ───────────────────────── */
const TEMP_STOPS = [
  [16, '#0b3d91'], [18, '#2171b5'], [20, '#41b6c4'], [22, '#7fd4c1'],
  [24, '#c7e9b4'], [26, '#fee391'], [28, '#fdae61'], [30, '#f46d43'],
  [32, '#d7301f'], [35, '#8b0000'],
];

const METRICS = {
  temp: {
    label: 'Suhu udara',
    unit: '°C',
    color: ['interpolate', ['linear'], ['get', 'temp'],
      16, '#0b3d91', 18, '#2171b5', 20, '#41b6c4', 22, '#7fd4c1',
      24, '#c7e9b4', 26, '#fee391', 28, '#fdae61', 30, '#f46d43', 32, '#d7301f', 35, '#8b0000'],
    height: ['*', ['max', 0, ['-', ['get', 'temp'], 19.5]], 110],
    legend: ['16', '20', '24', '28', '32', '35 °C'],
    gradient: 'linear-gradient(90deg,#0b3d91,#2171b5,#41b6c4,#7fd4c1,#c7e9b4,#fee391,#fdae61,#f46d43,#d7301f,#8b0000)',
    note: 'Tinggi pilar = suhu di atas 19,5 °C (skala 340 m per °C). Warna = suhu permukaan hasil interpolasi IDW dari 28 titik ukur.',
  },
  rain: {
    label: 'Curah hujan',
    unit: 'mm/j',
    color: ['interpolate', ['linear'], ['get', 'precip'],
      0, '#0d2233', 0.1, '#16405e', 0.4, '#1f6f9e', 1, '#2a9fd0',
      2, '#4fc3f7', 4, '#8ce4ff', 8, '#d6f6ff', 15, '#ffffff'],
    height: ['*', ['get', 'precip'], 260],
    legend: ['0', '0,5', '1', '2', '4', '≥8 mm'],
    gradient: 'linear-gradient(90deg,#0d2233,#16405e,#1f6f9e,#2a9fd0,#4fc3f7,#8ce4ff,#d6f6ff)',
    note: 'Tinggi pilar = intensitas hujan saat ini (1 mm ≈ 1,4 km). Warna biru muda = hujan lebat.',
  },
  prob: {
    label: 'Peluang hujan',
    unit: '%',
    color: ['interpolate', ['linear'], ['get', 'prob'],
      0, '#0b2a33', 25, '#115e6b', 45, '#1a8fa3', 65, '#2fd4cf',
      80, '#8be36b', 92, '#ffd166', 100, '#ff8a5c'],
    height: ['*', ['get', 'prob'], 14],
    legend: ['0', '20', '40', '60', '80', '100 %'],
    gradient: 'linear-gradient(90deg,#0b2a33,#115e6b,#1a8fa3,#2fd4cf,#8be36b,#ffd166,#ff8a5c)',
    note: 'Tinggi pilar = probabilitas hujan 1 jam ke depan. Hijau–kuning = peluang tinggi.',
  },
};

/* ───────────────────────── util ───────────────────────── */
const $ = (s) => document.querySelector(s);
const el = (tag, cls, html) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (html != null) n.innerHTML = html;
  return n;
};
const fmt1 = (v) => (v == null ? '–' : Number(v).toFixed(1).replace('.', ','));
const fmtT = (iso) => {
  if (!iso) return '–';
  // string waktu Open-Meteo sudah waktu lokal Asia/Jakarta (tanpa offset),
  // jadi jangan dikonversi lagi lewat Date() yang memakai zona browser.
  const m = iso.match(/T(\d{2}):(\d{2})/);
  return m ? `${m[1]}.${m[2]}` : iso;
};
const dayName = (iso) => {
  const d = new Date(iso + 'T00:00:00');
  return ['Min', 'Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab'][d.getDay()];
};

function tempColor(t) {
  const s = TEMP_STOPS;
  if (t <= s[0][0]) return s[0][1];
  if (t >= s[s.length - 1][0]) return s[s.length - 1][1];
  for (let i = 0; i < s.length - 1; i++) {
    const [t1, c1] = s[i], [t2, c2] = s[i + 1];
    if (t >= t1 && t <= t2) return c1; // cukup untuk badge (tidak perlu gradien halus)
  }
  return '#8aa';
}

function toast(msg, ms = 2600) {
  let t = $('.toast');
  if (!t) { t = el('div', 'toast'); document.body.appendChild(t); }
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.remove('show'), ms);
}

/* ───────────────────────── peta ───────────────────────── */
let map = null;
let mapReady = false;
let mapError = null;

try {
map = new maplibregl.Map({
  container: 'map',
  style: {
    version: 8,
    glyphs: GLYPHS,
    sources: {
      cartoDark: {
        type: 'raster', tileSize: 256, maxzoom: 20,
        tiles: [cartoTiles('dark_all')],
        attribution: CARTO_ATTR,
      },
      cartoLight: {
        type: 'raster', tileSize: 256, maxzoom: 20,
        tiles: [cartoTiles('voyager')],
        attribution: CARTO_ATTR,
      },
      dem: {
        type: 'raster-dem', encoding: 'terrarium', tileSize: 256, maxzoom: 14,
        tiles: ['https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'],
      },
      cells: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
      kota: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
      kabupaten: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
      stations: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
      selected: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
    },
    layers: [
      { id: 'bg', type: 'background', paint: { 'background-color': '#070d15' } },
      {
        id: 'hillshade', type: 'hillshade', source: 'dem',
        paint: {
          'hillshade-exaggeration': 0.62,
          'hillshade-shadow-color': '#00060d',
          'hillshade-highlight-color': '#9fe0ff',
          'hillshade-accent-color': '#12293d',
        },
      },
      { id: 'basemap-dark', type: 'raster', source: 'cartoDark', paint: { 'raster-opacity': 0.92, 'raster-saturation': -0.15 } },
      { id: 'basemap-light', type: 'raster', source: 'cartoLight', layout: { visibility: 'none' }, paint: { 'raster-opacity': 0.95, 'raster-saturation': -0.05 } },

      /* batas administrasi */
      { id: 'kab-fill', type: 'fill', source: 'kabupaten', paint: { 'fill-color': '#5fd0ff', 'fill-opacity': 0.03 } },
      { id: 'kab-glow', type: 'line', source: 'kabupaten', paint: { 'line-color': '#7fe3ff', 'line-width': 7, 'line-opacity': 0.07, 'line-blur': 6 } },
      { id: 'kab-line', type: 'line', source: 'kabupaten', paint: { 'line-color': '#8fdcff', 'line-width': 1.2, 'line-opacity': 0.55, 'line-dasharray': [3, 2] } },
      { id: 'kota-glow', type: 'line', source: 'kota', paint: { 'line-color': '#4ee0c1', 'line-width': 14, 'line-opacity': 0.12, 'line-blur': 10 } },
      { id: 'kota-line', type: 'line', source: 'kota', paint: { 'line-color': '#4ee0c1', 'line-width': 1.9, 'line-opacity': 0.9 } },

      /* permukaan suhu / hujan */
      { id: 'cells-base', type: 'fill', source: 'cells', paint: { 'fill-color': '#41b6c4', 'fill-opacity': 0.42 } },
      {
        id: 'cells-extrude', type: 'fill-extrusion', source: 'cells',
        paint: {
          'fill-extrusion-color': '#41b6c4',
          'fill-extrusion-height': 0,
          'fill-extrusion-base': 0,
          'fill-extrusion-opacity': 0.88,
          'fill-extrusion-vertical-gradient': true,
        },
      },
      { id: 'cells-grid', type: 'line', source: 'cells', paint: { 'line-color': '#d8f7ff', 'line-width': 0.3, 'line-opacity': 0.07 } },

      /* stasiun */
      { id: 'st-halo', type: 'circle', source: 'stations', paint: { 'circle-radius': 11, 'circle-color': '#4ee0c1', 'circle-opacity': 0.12, 'circle-blur': 0.6 } },
      {
        id: 'st-dot', type: 'circle', source: 'stations',
        paint: {
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 3.2, 12, 6],
          'circle-color': '#ffffff',
          'circle-stroke-color': '#04121a', 'circle-stroke-width': 1.2,
        },
      },
      {
        id: 'st-name', type: 'symbol', source: 'stations',
        layout: {
          'text-field': ['upcase', ['get', 'name']],
          'text-font': ['Open Sans Semibold'],
          'text-size': ['interpolate', ['linear'], ['zoom'], 8, 8, 11, 10],
          'text-letter-spacing': 0.06,
          'text-offset': [0, -1.5],
          'text-anchor': 'bottom',
          'text-allow-overlap': false,
          'text-padding': 3,
        },
        paint: { 'text-color': '#eaf6ff', 'text-halo-color': 'rgba(2,8,14,.92)', 'text-halo-width': 1.3 },
      },
      {
        id: 'st-temp', type: 'symbol', source: 'stations',
        layout: {
          'text-field': ['concat', ['to-string', ['round', ['get', 'temperature_2m']]], '°'],
          'text-font': ['Open Sans Bold'],
          'text-size': ['interpolate', ['linear'], ['zoom'], 8, 9.5, 11, 13],
          'text-offset': [0, 0.9],
          'text-anchor': 'top',
          'text-allow-overlap': true,
        },
        paint: { 'text-color': '#ffffff', 'text-halo-color': 'rgba(2,8,14,.92)', 'text-halo-width': 1.4 },
      },
      {
        id: 'st-sel', type: 'circle', source: 'selected',
        paint: { 'circle-radius': 15, 'circle-color': 'rgba(78,224,193,0)', 'circle-stroke-color': '#4ee0c1', 'circle-stroke-width': 1.6 },
      },
    ],
  },
  center: [106.78, -6.56],
  zoom: 9.4,
  pitch: 58,
  bearing: -18,
  maxPitch: 78,
  minZoom: 7.6,
  maxZoom: 16,
  antialias: true,
  attributionControl: { compact: true },
});
} catch (err) {
  mapError = err;
  map = null;
  console.warn('MapLibre/WebGL tidak tersedia:', err);
  showMapFallback();
}

if (map) {
  map.addControl(new maplibregl.ScaleControl({ maxWidth: 90, unit: 'metric' }), 'bottom-right');
  map.on('load', () => {
    mapReady = true;
    applyTerrain();
    syncDataToMap();
    if (state.selected) drawSelected(state.selected);
    renderLegend();
  });
}

function mapDo(fn) {
  if (!mapReady || !map) return;
  try { fn(map); } catch (e) { console.warn('map op gagal:', e); }
}

function showMapFallback() {
  const lg = document.getElementById('legend');
  if (lg) lg.style.display = 'none';
  const el = document.createElement('div');
  el.className = 'map-fallback';
  el.innerHTML = `
    <div class="mf-card">
      <img src="../data/qgis_preview.png?t=${Date.now()}" alt="Render QGIS relief Bogor" onerror="this.remove()" />
      <div class="mf-text">
        <h3>Peta interaktif butuh WebGL</h3>
        <p>Browser ini belum mengaktifkan WebGL, jadi peta 2.5D tidak bisa digambar.
           Data cuaca real-time tetap dimuat di panel. Buka di Chrome/Firefox desktop,
           atau lihat render QGIS di atas.</p>
        <p class="hint">Jika memakai Chrome: <code>chrome://settings/system</code> → aktifkan
           <em>Use graphics acceleration when available</em>.</p>
      </div>
    </div>`;
  document.body.appendChild(el);
}

function applyTerrain() {
  if (!mapReady || !map) return;
  if (state.terrain) {
    map.setTerrain({ source: 'dem', exaggeration: 1.45 });
    map.setPaintProperty('hillshade', 'hillshade-exaggeration', state.basemap === 'dark' ? 0.62 : 0.4);
  } else {
    map.setTerrain(null);
  }
}

function syncDataToMap() {
  if (!mapReady || !map || !state.geo) return;
  const { cells, kota, kab, stations } = state.geo;
  map.getSource('cells').setData(cells);
  map.getSource('kota').setData(kota);
  map.getSource('kabupaten').setData(kab);
  map.getSource('stations').setData(stations);
  setMetric(state.metric, true);
}

function drawSelected(s) {
  mapDo((m) => m.getSource('selected').setData({
    type: 'FeatureCollection',
    features: [{ type: 'Feature', properties: {}, geometry: { type: 'Point', coordinates: [s.lon, s.lat] } }],
  }));
}

/* ───────────────────────── data ───────────────────────── */
async function loadData(silent = false) {
  if (state.fetching) return;
  state.fetching = true;
  const btn = $('#btn-refresh');
  if (!silent) btn.classList.add('spin');
  try {
    const res = await fetch(`../data/weather.json?t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();

    const [cells, kota, kab, stations] = await Promise.all([
      fetch(`../data/cells.geojson?t=${Date.now()}`).then((r) => r.json()),
      fetch(`../data/kota_bogor.geojson?t=${Date.now()}`).then((r) => r.json()),
      fetch(`../data/kabupaten_bogor.geojson?t=${Date.now()}`).then((r) => r.json()),
      fetch(`../data/stations.geojson?t=${Date.now()}`).then((r) => r.json()),
    ]);

    state.data = data;
    state.stations = data.stations;
    state.geo = { cells, kota, kab, stations };

    syncDataToMap();
    renderKpis();
    renderList();
    if (!state.selected) {
      const center = pickDefaultStation();
      selectStation(center.id, false);
    } else {
      selectStation(state.selected.id, false);
    }
    renderLegend();
    updateStatus();

    if (!silent) {
      btn.classList.remove('spin');
      $('#sync-dot').style.background = 'var(--accent)';
      $('#sync-text').textContent = 'Tersinkron';
    }
    state.lastFetch = Date.now();
    state.fetching = false;
    toast(`Data diperbarui · ${data.generated_at_local.slice(11, 16)} WIB`, 2200);
  } catch (err) {
    console.error(err);
    state.fetching = false;
    btn.classList.remove('spin');
    $('#sync-dot').style.background = 'var(--warn)';
    $('#sync-text').textContent = 'Gagal muat';
    if (!state.data) {
      document.querySelector('.panel-right').innerHTML =
        `<div class="src-note" style="padding:24px 18px;color:#ffb0b8">Tidak bisa memuat data cuaca.<br><br>Jalankan <code>python3 fetch_weather.py</code> lalu sajikan folder ini lewat HTTP:<br><code>python3 -m http.server 8080</code></div>`;
    }
    toast('Gagal memuat data — cek koneksi / server', 4000);
  }
}

function pickDefaultStation() {
  return state.stations.find((s) => s.id === 'BOB-01') || state.stations[0];
}

function renderKpis() {
  const s = state.stations;
  if (!s.length) { $('#kpis').innerHTML = ''; return; }
  const temps = s.map((x) => x.temperature_2m);
  const avg = temps.reduce((a, b) => a + b, 0) / temps.length;
  const hottest = s.reduce((a, b) => (b.temperature_2m > a.temperature_2m ? b : a));
  const coldest = s.reduce((a, b) => (b.temperature_2m < a.temperature_2m ? b : a));
  const wet = s.filter((x) => x.precipitation >= 0.1 || x.weather_code >= 51);

  $('#kpis').innerHTML = `
    <div class="kpi"><label>Suhu rata²</label><b>${fmt1(avg)}<small>°C</small></b><span>${s.length} stasiun</span></div>
    <div class="kpi"><label>Terpanas</label><b>${fmt1(hottest.temperature_2m)}<small>°C</small></b><span>${hottest.name}</span></div>
    <div class="kpi"><label>Terdingin</label><b>${fmt1(coldest.temperature_2m)}<small>°C</small></b><span>${coldest.name}</span></div>
    <div class="kpi"><label>Hujan aktif</label><b>${wet.length}<small>/ ${s.length}</small></b><span>${wet.length ? wet.slice(0, 2).map((w) => w.name).join(', ') : 'tidak ada'}</span></div>`;

  const chip = $('#rain-chip');
  if (wet.length) {
    const heavy = wet.some((x) => x.precipitation >= 2 || x.weather_code >= 63);
    chip.className = 'chip ' + (heavy ? 'alert' : 'wet');
    chip.textContent = heavy ? `⚠ ${wet.length} titik hujan` : `${wet.length} titik gerimis`;
  } else {
    chip.className = 'chip';
    chip.textContent = 'Kering';
  }
  $('#station-count').textContent = s.length;
}

function renderList() {
  const list = $('#station-list');
  const q = state.query.toLowerCase();
  const rows = state.stations.filter((s) => {
    const okRegion = state.region === 'all'
      || (state.region === 'Kota' && s.region === 'Kota Bogor')
      || (state.region === 'Kab' && s.region === 'Kabupaten Bogor');
    const okQ = !q || s.name.toLowerCase().includes(q) || s.kecamatan.toLowerCase().includes(q) || s.id.toLowerCase().includes(q);
    return okRegion && okQ;
  });

  list.innerHTML = '';
  if (!rows.length) {
    list.appendChild(el('div', 'src-note', 'Tidak ada stasiun yang cocok.'));
    return;
  }
  const groups = { 'Kota Bogor': [], 'Kabupaten Bogor': [] };
  rows.forEach((r) => groups[r.region] && groups[r.region].push(r));

  Object.entries(groups).forEach(([g, arr]) => {
    if (!arr.length) return;
    list.appendChild(el('div', 'group-label', `${g} · ${arr.length}`));
    arr.forEach((s) => {
      const row = el('div', 'st' + (state.selected && state.selected.id === s.id ? ' sel' : ''));
      row.dataset.id = s.id;
      const rainTag = s.precipitation >= 0.1
        ? `${fmt1(s.precipitation)} mm`
        : (s.precipitation_probability >= 55 ? `${s.precipitation_probability}% peluang` : 'kering');
      row.innerHTML = `
        <div class="ico">${s.icon}</div>
        <div>
          <div class="nm">${s.name}</div>
          <div class="sub">${s.kecamatan}<span class="dotsep"></span>${rainTag}</div>
        </div>
        <div class="t" style="color:${tempColor(s.temperature_2m)}">${fmt1(s.temperature_2m)}<small>°</small></div>`;
      row.addEventListener('click', () => selectStation(s.id, true));
      list.appendChild(row);
    });
  });
}

/* ───────────────────────── detail ───────────────────────── */
function selectStation(id, fly) {
  const s = state.stations.find((x) => x.id === id);
  if (!s) return;
  state.selected = s;
  document.querySelectorAll('.st').forEach((n) => n.classList.toggle('sel', n.dataset.id === id));
  drawSelected(s);
  renderDetail(s);
  if (fly) {
    mapDo((m) => m.flyTo({ center: [s.lon, s.lat], zoom: Math.max(m.getZoom(), 10.6), pitch: 62, speed: 0.9, essential: true }));
  }
}

function renderDetail(s) {
  const p = $('.panel-right');
  const rainAlert = s.precipitation >= 2
    ? { cls: 'danger', txt: `Hujan lebat terdeteksi — ${fmt1(s.precipitation)} mm/jam. Waspada genangan & jarak pandang.` }
    : s.precipitation >= 0.1
      ? { cls: '', txt: `Hujan ringan — ${fmt1(s.precipitation)} mm/jam.` }
      : s.precipitation_probability >= 70
        ? { cls: '', txt: `Peluang hujan ${s.precipitation_probability}% dalam 1 jam ke depan.` }
        : null;

  const windDir = compass(s.wind_direction_10m);
  const uv = (s.daily && s.daily[0] && s.daily[0].uv) || 0;

  p.innerHTML = `
    <div class="detail-hero" style="--hero-glow:${hexA(tempColor(s.temperature_2m), 0.22)}">
      <div class="dh-top">
        <div>
          <h2 class="dh-name">${s.name}</h2>
          <p class="dh-loc">${s.kecamatan} · ${s.region} · ${s.elevation ? Math.round(s.elevation) + ' mdpl' : ''}</p>
        </div>
        <span class="chip">${s.id}</span>
      </div>
      <div class="dh-main">
        <div class="dh-temp" style="color:${tempColor(s.temperature_2m)}">${fmt1(s.temperature_2m)}<sup>°C</sup></div>
        <div>
          <div class="dh-cond"><span class="ic">${s.icon}</span>${s.weather_label}</div>
          <div class="dh-feels">Terasa ${fmt1(s.apparent_temperature)} °C · data ${fmtT(s.time)} WIB</div>
        </div>
      </div>
      ${rainAlert ? `<div class="dh-alert ${rainAlert.cls}"><span>${rainAlert.cls ? '⚠' : '☔'}</span><span>${rainAlert.txt}</span></div>` : ''}
    </div>

    <div class="metrics">
      ${metric('Kelembapan', s.relative_humidity_2m, '%', s.relative_humidity_2m, '#4ee0c1')}
      ${metric('Angin', fmt1(s.wind_speed_10m), 'km/j', s.wind_speed_10m / 60 * 100, '#7fd4ff')}
      ${metric('Hembusan', fmt1(s.wind_gusts_10m), 'km/j', s.wind_gusts_10m / 90 * 100, '#7fd4ff')}
      ${metric('Tekanan', Math.round(s.pressure_msl), 'hPa', (s.pressure_msl - 995) / 30 * 100, '#ffd166')}
      ${metric('Awan', s.cloud_cover, '%', s.cloud_cover, '#c3d1e0')}
      ${metric('UV indeks', fmt1(uv), '', uv / 11 * 100, '#ff9a5c')}
    </div>

    <div class="sect">
      <div class="sect-head">
        <h3>Prakiraan 12 jam</h3>
        <span>${windDir} · ${Math.round(s.wind_direction_10m)}°</span>
      </div>
      ${hourlyChart(s)}
    </div>

    <div class="sect" style="padding-bottom:2px">
      <div class="sect-head"><h3>3 hari ke depan</h3><span>Open-Meteo</span></div>
      <div class="days">
        ${s.daily.map((d) => `
          <div class="day">
            <div class="d">${dayName(d.date)}</div>
            <div class="ic">${iconFor(d.code)}</div>
            <div class="tt">${Math.round(d.tmax)}° <span>${Math.round(d.tmin)}°</span></div>
            <div class="rn">${d.prob}% · ${fmt1(d.rain)} mm</div>
            <div class="uv">UV ${fmt1(d.uv)}</div>
          </div>`).join('')}
      </div>
      <div class="sun-row">
        <span>🌅 Terbit <b>${s.daily[0].sunrise}</b></span>
        <span>🌇 Terbenam <b>${s.daily[0].sunset}</b></span>
        <span>🌧 Total <b>${fmt1(s.daily[0].rain)} mm</b></span>
      </div>
    </div>

    <div class="src-note">
      Sumber cuaca: Open-Meteo (model ECMWF IFS / GFS / ICON) · elevasi ${s.elevation ? Math.round(s.elevation) + ' m' : '—'}.
      Batas wilayah &amp; peta dasar: OpenStreetMap. Nilai di peta diinterpolasi IDW, bukan hasil pengukuran langsung di titik tersebut.
    </div>`;
}

function metric(label, val, unit, pct, color) {
  const w = Math.max(2, Math.min(100, pct || 0));
  return `<div class="metric"><label>${label}</label><b>${val}<small>${unit}</small></b>
    <div class="bar"><i style="width:${w}%;background:${color}"></i></div></div>`;
}

function hourlyChart(s) {
  const pts = s.forecast.slice(0, 12);
  if (!pts.length) return '';
  const W = 320, H = 96, padL = 4, padR = 4, padT = 14, padB = 20;
  const temps = pts.map((p) => p.temp);
  const tmin = Math.min(...temps) - 0.8, tmax = Math.max(...temps) + 0.8;
  const x = (i) => padL + (i * (W - padL - padR)) / (pts.length - 1);
  const y = (t) => padT + (1 - (t - tmin) / (tmax - tmin)) * (H - padT - padB);
  const bw = (W - padL - padR) / pts.length * 0.52;

  const bars = pts.map((p, i) => {
    const h = (p.prob / 100) * (H - padT - padB);
    return `<rect x="${x(i) - bw / 2}" y="${H - padB - h}" width="${bw}" height="${h}" rx="${Math.min(2, bw / 3)}"
      fill="url(#pg)" opacity="${0.35 + p.prob / 200}"></rect>`;
  }).join('');

  const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.temp).toFixed(1)}`).join(' ');
  const area = `${line} L${x(pts.length - 1)},${H - padB} L${x(0)},${H - padB} Z`;

  const labels = pts.map((p, i) => (i % 3 === 0
    ? `<text class="axis" x="${x(i)}" y="${H - 6}" text-anchor="middle">${p.t.slice(11, 16)}</text>
       <text class="axis" x="${x(i)}" y="${y(p.temp) - 7}" text-anchor="middle" fill="#dfeaf5">${Math.round(p.temp)}°</text>`
    : '')).join('');

  const rainDots = pts.filter((p) => p.rain > 0.1).length;

  return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
    <defs>
      <linearGradient id="pg" x1="0" y1="1" x2="0" y2="0">
        <stop offset="0%" stop-color="#1f6f9e" stop-opacity=".25"/>
        <stop offset="100%" stop-color="#63d9ff" stop-opacity=".85"/>
      </linearGradient>
      <linearGradient id="tg" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#4ee0c1" stop-opacity=".22"/>
        <stop offset="100%" stop-color="#4ee0c1" stop-opacity="0"/>
      </linearGradient>
    </defs>
    <line x1="0" y1="${H - padB}" x2="${W}" y2="${H - padB}" stroke="rgba(255,255,255,.1)" stroke-width="1"/>
    ${bars}
    <path d="${area}" fill="url(#tg)"/>
    <path d="${line}" fill="none" stroke="#4ee0c1" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/>
    ${pts.map((p, i) => `<circle cx="${x(i)}" cy="${y(p.temp)}" r="1.9" fill="#0b111a" stroke="#4ee0c1" stroke-width="1.4"/>`).join('')}
    ${labels}
    <text class="axis" x="${W - 2}" y="10" text-anchor="end" fill="#5b6b7e">peluang hujan ${rainDots > 0 ? '· ' + rainDots + ' jam hujan' : ''}</text>
  </svg>`;
}

function compass(deg) {
  const dirs = ['U', 'UL', 'BL', 'B', 'BD', 'S', 'SB', 'U'];
  return dirs[Math.round(deg / 45) % 8] + ' ' + deg + '°';
}

function iconFor(code) {
  const c = Number(code);
  if (c === 0) return '☀️';
  if (c === 1) return '🌤️';
  if (c === 2) return '⛅';
  if (c === 3) return '☁️';
  if (c === 45 || c === 48) return '🌫️';
  if (c >= 51 && c <= 57) return '🌦️';
  if (c >= 61 && c <= 67) return '🌧️';
  if (c >= 80 && c <= 82) return '🌧️';
  if (c >= 95) return '⛈️';
  return '🌡️';
}

function hexA(hex, a) {
  const r = parseInt(hex.slice(1, 3), 16), g = parseInt(hex.slice(3, 5), 16), b = parseInt(hex.slice(5, 7), 16);
  return `rgba(${r},${g},${b},${a})`;
}

/* ───────────────────────── metrik peta ───────────────────────── */
function setMetric(key, force) {
  if (!force && state.metric === key) return;
  state.metric = key;
  const m = METRICS[key];
  document.querySelectorAll('[data-metric]').forEach((b) => b.classList.toggle('on', b.dataset.metric === key));

  mapDo((mp) => {
    mp.setPaintProperty('cells-base', 'fill-color', m.color);
    mp.setPaintProperty('cells-extrude', 'fill-extrusion-color', m.color);
    mp.setPaintProperty('cells-extrude', 'fill-extrusion-height', m.height);
    mp.setPaintProperty('cells-extrude', 'fill-extrusion-opacity', key === 'temp' ? 0.86 : 0.9);
  });
  renderLegend();
  $('#scale-note').textContent = `pilar 2.5D · ${m.label.toLowerCase()} · ${m.unit}`;
}

function renderLegend() {
  const m = METRICS[state.metric];
  $('#legend').style.display = mapError ? 'none' : 'block';
  $('#legend').innerHTML = `
    <h4>Legenda <span>${m.label} (${m.unit})</span></h4>
    <div class="grad" style="background:${m.gradient}"></div>
    <div class="grad" style="background:none"><div class="ticks">${m.legend.map((t) => `<span>${t}</span>`).join('')}</div></div>
    <div class="note">
      <svg viewBox="0 0 24 24"><path d="M12 3v18M3 12h18"/></svg>
      <span>${m.note}</span>
    </div>`;
}

/* ───────────────────────── status & jam ───────────────────────── */
function updateStatus() {
  if (!state.data) return;
  $('#updated-at').textContent = `${state.data.generated_at_local.slice(11, 16)} WIB`;
}

function startClock() {
  const tick = () => {
    const now = new Date();
    $('#clock').textContent = now.toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: 'Asia/Jakarta' });
    $('#datestamp').textContent = now.toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'Asia/Jakarta' });
    const elapsed = (Date.now() - state.lastFetch) / REFRESH_MS;
    const bar = $('#progress-bar');
    if (bar && state.lastFetch) bar.style.width = `${Math.max(0, 100 - elapsed * 100)}%`;
    if (state.lastFetch && Date.now() - state.lastFetch > REFRESH_MS) { state.lastFetch = Date.now(); loadData(true); }
  };
  tick();
  setInterval(tick, 1000);
}

/* ───────────────────────── radar ───────────────────────── */
async function toggleRadar() {
  const on = !state.radar;
  if (on && !mapReady) { toast('Peta belum siap — radar butuh WebGL', 3000); return; }
  state.radar = on;
  $('#btn-radar').classList.toggle('on', on);
  if (!on) {
    if (map.getLayer('radar')) map.setLayoutProperty('radar', 'visibility', 'none');
    return;
  }
  try {
    if (!state.radarTiles) {
      const r = await fetch('https://api.rainviewer.com/public/weather-maps.json').then((x) => x.json());
      const frames = (r.radar && r.radar.past) || [];
      if (!frames.length) throw new Error('no frames');
      const last = frames[frames.length - 1];
      state.radarTiles = `${r.host}${last.path}/512/{z}/{x}/{y}/4/1_1.png`;
      state.radarTime = new Date(last.time * 1000);
    }
    if (!map.getSource('radar')) {
      map.addSource('radar', { type: 'raster', tileSize: 512, tiles: [state.radarTiles], attribution: 'Radar © RainViewer' });
      map.addLayer({
        id: 'radar', type: 'raster', source: 'radar',
        paint: { 'raster-opacity': 0.62, 'raster-fade-duration': 200, 'raster-resampling': 'linear' },
      }, 'st-halo');
    } else {
      map.getSource('radar').setTiles([state.radarTiles]);
      map.setLayoutProperty('radar', 'visibility', 'visible');
    }
    toast(`Radar hujan aktif · frame ${state.radarTime.toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Jakarta' })} WIB`, 3000);
  } catch (e) {
    console.warn(e);
    state.radar = false;
    $('#btn-radar').classList.remove('on');
    toast('Radar tidak tersedia saat ini', 3000);
  }
}

/* ───────────────────────── interaksi ───────────────────────── */
document.querySelectorAll('[data-metric]').forEach((b) => b.addEventListener('click', () => setMetric(b.dataset.metric)));

$('#btn-terrain').addEventListener('click', () => {
  state.terrain = !state.terrain;
  $('#btn-terrain').classList.toggle('on', state.terrain);
  applyTerrain();
  mapDo((m) => m.easeTo({ pitch: state.terrain ? 58 : 0, duration: 900 }));
  toast(state.terrain ? 'Relief 3D aktif (DEM SRTM)' : 'Mode peta datar');
});

$('#btn-radar').addEventListener('click', toggleRadar);

$('#btn-basemap').addEventListener('click', () => {
  if (!mapReady) { toast('Peta belum siap — basemap butuh WebGL', 2600); return; }
  state.basemap = state.basemap === 'dark' ? 'light' : 'dark';
  const dark = state.basemap === 'dark';
  map.setLayoutProperty('basemap-dark', 'visibility', dark ? 'visible' : 'none');
  map.setLayoutProperty('basemap-light', 'visibility', dark ? 'none' : 'visible');
  map.setPaintProperty('hillshade', 'hillshade-exaggeration', dark ? 0.62 : 0.38);
  map.setPaintProperty('hillshade', 'hillshade-shadow-color', dark ? '#00060d' : '#2a2416');
  map.setPaintProperty('hillshade', 'hillshade-highlight-color', dark ? '#9fe0ff' : '#fff8ec');
  map.setPaintProperty('kab-fill', 'fill-opacity', dark ? 0.03 : 0.02);
  $('#basemap-label').textContent = dark ? 'Gelap' : 'Terang';
  toast(dark ? 'Basemap: CARTO Dark (data OSM)' : 'Basemap: CARTO Voyager (data OSM)');
});

$('#btn-refresh').addEventListener('click', () => loadData());

$('#btn-zoom-in').addEventListener('click', () => mapDo((m) => m.zoomIn()));
$('#btn-zoom-out').addEventListener('click', () => mapDo((m) => m.zoomOut()));
$('#btn-reset').addEventListener('click', () => {
  mapDo((m) => m.easeTo({ center: [106.78, -6.56], zoom: 9.4, pitch: 58, bearing: -18, duration: 1200 }));
});

$('#search').addEventListener('input', (e) => {
  state.query = e.target.value;
  renderList();
});

document.querySelectorAll('#seg-region button').forEach((b) => b.addEventListener('click', () => {
  document.querySelectorAll('#seg-region button').forEach((x) => x.classList.remove('on'));
  b.classList.add('on');
  state.region = b.dataset.region;
  renderList();
}));

if (map) {
  ['st-dot', 'st-temp', 'st-name'].forEach((layer) => {
    map.on('mouseenter', layer, () => { map.getCanvas().style.cursor = 'pointer'; });
    map.on('mouseleave', layer, () => { map.getCanvas().style.cursor = ''; });
    map.on('click', layer, (e) => {
      const f = e.features[0];
      selectStation(f.properties.id, true);
    });
  });

  /* tooltip heksagon */
  let cellPopup = null;
  map.on('mousemove', 'cells-extrude', (e) => {
    if (!e.features || !e.features.length) return;
    const p = e.features[0].properties;
    const t = Number(p.temp), r = Number(p.precip), pr = Number(p.prob);
    const html = `<div class="pp-t">Sel interpolasi · IDW</div>
      <div class="pp-v" style="color:${tempColor(t)}">${fmt1(t)} °C</div>
      <div class="pp-r">Hujan ${fmt1(r)} mm · peluang ${pr}%</div>`;
    if (!cellPopup) {
      cellPopup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 8, className: 'cell-pop' });
    }
    cellPopup.setLngLat(e.lngLat).setHTML(html).addTo(map);
  });
  map.on('mouseleave', 'cells-extrude', () => { if (cellPopup) cellPopup.remove(); });
}

/* keyboard */
document.addEventListener('keydown', (e) => {
  if (e.target.matches('input')) return;
  if (e.key === '3') $('#btn-terrain').click();
  if (e.key === 'r') $('#btn-radar').click();
  if (e.key === '1') setMetric('temp');
  if (e.key === '2') setMetric('rain');
});

window.addEventListener('resize', () => mapDo((m) => m.resize()));

/* ───────────────────────── boot ───────────────────────── */
loadData();
startClock();
if (!CARTO_KEY) {
  console.warn('CARTO_API_KEY belum diisi. Basemap akan menampilkan watermark "API KEY REQUIRED".');
  setTimeout(() => toast('API key CARTO belum diisi — basemap berwatermark. Lihat README.', 6000), 2500);
}

