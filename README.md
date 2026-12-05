# Bogor Weather Ops — Dashboard Cuaca Real-time 2.5D

Dashboard cuaca untuk **Kota Bogor** dan **Kabupaten Bogor**: peta 2.5D interaktif
(MapLibre GL + DEM), 28 titik pantau, interpolasi IDW, radar hujan, prakiraan 12 jam
dan 3 hari, plus paket **QGIS** (proyek, gaya layer, DEM, layout cetak) yang memakai
sumber data yang sama.

![preview](data/qgis_preview.png)

## Jalankan (1 perintah)

```bash
cd bogor-weather
python3 serve.py                 # http://127.0.0.1:8080/dashboard/
python3 serve.py --port 9000 --host 0.0.0.0   # akses dari HP / LAN
```

`serve.py` menjalankan pipeline data (`fetch_weather.py`) di latar belakang setiap
**10 menit**, lalu menyajikan dashboard + GeoJSON. Tidak perlu cron.

| Endpoint | Fungsi |
|---|---|
| `GET /dashboard/` | dashboard |
| `GET /api/status` | umur data, jadwal refresh, jumlah stasiun |
| `POST /api/refresh` | paksa tarik data sekarang |

Data juga bisa diperbarui manual: `python3 fetch_weather.py` (±20 detik untuk 28 titik).

## API key CARTO (wajib sejak 25 September 2026)

Basemap CARTO menolak tile tanpa key dan menampilkan watermark
`API KEY REQUIRED`. Ambil key gratis (tanpa akun) di
<https://carto.com/basemaps/apikey/>, lalu pilih salah satu:

```bash
# disarankan: key tidak ikut tersimpan di repo
CARTO_API_KEY="eyJ..." python3 serve.py
# atau
python3 serve.py --carto-key "eyJ..."
```

Untuk hosting statis (tanpa `serve.py`), isi `dashboard/config.js`:

```js
window.BOGOR_CONFIG = { cartoKey: "eyJ..." };
```

`serve.py` menyajikan `/dashboard/config.js` secara dinamis dari env
`CARTO_API_KEY`, jadi key tidak perlu ditulis ke file. Batasi key per-domain
di dashboard CARTO dan **jangan hapus atribusi** `© OpenStreetMap contributors, © CARTO`.

Kuota CARTO (per bulan UTC, semua key digabung):

| Penggunaan | Gratis | Berbayar |
|---|---|---|
| Non-komersial | 5 juta tile | minta kenaikan limit |
| Komersial | 1 juta tile | $500/bln ≤10 juta; $1.500/bln ≤50 juta |

### Estimasi 30.000 pengguna/bulan

Asumsi: 1,5 sesi/pengguna, 60–120 tile/sesi (muat awal + pan/zoom + ganti
basemap), 20–30% tile repeat dilayani cache browser.

| Skenario | Tile/bulan |
|---|---|
| Rendah (1 sesi, 50 tile) | ±1,5 juta |
| Realistis (1,5 sesi, 80 tile, cache 30%) | ±2,5 juta |
| Tinggi (2,5 sesi, 150 tile) | ±8–11 juta |

Artinya untuk penggunaan **komersial** dengan 30 ribu pengguna, anggarkan
**Basemaps Commercial $500/bln** (≈ Rp 270/pengguna/bulan). Untuk non-komersial,
2,5 juta masih di bawah limit 5 juta; di atas itu hubungi CARTO (biasanya
limit dinaikkan gratis).

Catatan: dashboard sekarang **hanya memakai CARTO** untuk basemap (dua gaya,
dark & terang) supaya tidak menyentuh `tile.openstreetmap.org` — server tile
OSM komunitas tidak boleh dipakai untuk trafik sebesar 30 ribu pengguna.
DEM terrarium tetap dari AWS Open Data (tanpa key); untuk trafik besar
pertimbangkan cache/self-host DEM.

## Fitur dashboard

- **Peta 2.5D**: MapLibre GL, pitch 58°, terrain SRTM (terrarium), hillshade,
  pilar heksagon yang meninggi mengikuti nilai cuaca, basemap CARTO dark/terang.
- **28 stasiun**: 6 kecamatan Kota Bogor + 22 titik Kabupaten Bogor (Cibinong,
  Cileungsi, Cisarua/Puncak, Leuwiliang, Parung, Jonggol, dll).
- **3 metrik**: suhu, curah hujan, peluang hujan — legenda + interpolasi IDW 991 sel.
- **Panel detail**: kelembapan, angin, hembusan, tekanan, awan, UV, grafik 12 jam,
  prakiraan 3 hari, sunrise/sunset.
- **Radar hujan** RainViewer (frame terbaru), auto-refresh 5 menit, jam WIB.
- **Fallback tanpa WebGL**: data tetap tampil + render QGIS sebagai latar.

## Sumber data

| Data | Sumber | Lisensi/ketentuan |
|---|---|---|
| Cuaca & prakiraan | [Open-Meteo](https://open-meteo.com/) (ECMWF IFS, GFS, ICON; ~2–11 km, update ~15 mnt) | non-komersial, tanpa API key |
| Batas administrasi | OpenStreetMap via Nominatim (relasi 14745927 & 14762112) | ODbL |
| Basemap | CARTO Basemaps (data OpenStreetMap): `dark_all` & `voyager` | © OpenStreetMap, © CARTO; perlu API key |
| DEM | SRTM/ASTER terrarium, AWS Open Data | public domain / CC-BY |
| Radar | RainViewer public API | © RainViewer |

> Nilai di peta adalah **interpolasi IDW** dari titik grid Open-Meteo, bukan
> pengukuran stasiun fisik. Cocok untuk pantauan cepat, bukan peringatan dini resmi
> (gunakan BMKG untuk itu).

## Struktur

```
bogor-weather/
├── serve.py                 server + penjadwal refresh
├── fetch_weather.py         pipeline: OSM boundaries + Open-Meteo + IDW
├── data/
│   ├── weather.json         observasi + forecast 28 stasiun
│   ├── stations.geojson     titik stasiun
│   ├── cells.geojson        991 heksagon IDW
│   ├── kota_bogor.geojson   batas kota (OSM)
│   ├── kabupaten_bogor.geojson
│   └── qgis_preview.png     render QGIS (dibuat build_project.py)
├── dashboard/               index.html · styles.css · app.js
└── qgis/
    ├── bogor_weather.qgz    proyek QGIS siap buka
    ├── bogor_weather_2p5d.pdf
    ├── build_project.py     generator proyek + layout
    ├── make_dem.py          unduh DEM → GeoTIFF EPSG:3857
    ├── make_basemap.py      cache ubin OSM → GeoTIFF (offline print)
    ├── dem_bogor.tif
    ├── basemap_osm.tif
    └── styles/*.qml         gaya layer (suhu, stasiun, batas)
```

## Integrasi QGIS

QGis **3.34+** (dites 3.34.4). Proyek sudah berisi: OSM XYZ, CARTO, DEM hillshade,
batas kota/kabupaten, heksagon IDW (graduated suhu), dan stasiun berlabel.

```bash
qgis qgis/bogor_weather.qgz
```

Regenerasi paket QGIS (mis. setelah data berubah):

```bash
/usr/bin/python3 qgis/make_dem.py         # sekali; unduh DEM z12 (±2 MB)
/usr/bin/python3 qgis/make_basemap.py     # sekali; cache 54 tile OSM
QT_QPA_PLATFORM=offscreen /usr/bin/python3 qgis/build_project.py
```

`build_project.py` menulis ulang `.qgz`, QML di `qgis/styles/`, `data/qgis_preview.png`,
dan PDF A3. Preview PNG adalah snapshot saat build; jalankan ulang setelah data berubah
jika ingin gambarnya ikut terbaru.

### Tampilan 3D di QGIS

1. **View → 3D Map Views → New 3D Map View**.
2. Terrain: pilih `DEM Bogor (SRTM 30 m)`, exaggeration `2`.
3. Centang layer `Interpolasi IDW (heksagon)` → **Properties → 3D View**:
   *Enable 3D renderer*, extrusion `temperature_2m` × `40`, agar pilar suhu tampak.
4. Stasiun tetap tampil sebagai billboard label.

Konfigurasi 3D view tidak tersimpan portabel di `.qgz`, jadi langkah ini manual
(satu kali per mesin). Tampilan 2.5D utama ada di dashboard (MapLibre).

## Lisensi

Kode proyek ini **MIT** (lihat `LICENSE`). Data dan basemap pihak ketiga tetap
tunduk pada ketentuan masing-masing: OpenStreetMap (ODbL), Open-Meteo,
CARTO Basemaps, AWS Open Data, dan RainViewer.

## Catatan teknis

- Waktu stasiun dari Open-Meteo sudah **Asia/Jakarta**; UI tidak mengonversi ulang.
- `generated_at_local` dihitung dengan `zoneinfo("Asia/Jakarta")`, bukan zona server.
- `serve.py` memakai `ThreadingHTTPServer` + satu thread penjadwal; aman untuk
  pemakaian lokal/LAN.
- Refresh data memakai `cache: no-store` di sisi browser, jadi tidak ada data basi.
- Boundary OSM di-cache di `data/nominatim_raw.json`; fetch ulang hanya bila file hilang.
