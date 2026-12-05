/* Konfigurasi runtime dashboard.
 *
 * CARTO Basemaps mewajibkan API key sejak 25 Sep 2026.
 * Ambil key gratis di https://carto.com/basemaps/apikey/
 * lalu isi di bawah ini, ATAU jalankan server dengan env CARTO_API_KEY
 * (serve.py akan menyuntikkan nilainya otomatis).
 *
 * Contoh:
 *   CARTO_API_KEY=eyJ... python3 serve.py
 *
 * Jangan commit key asli ke repo publik. Batasi key per-domain di
 * dashboard CARTO, dan jaga atribusi "© OpenStreetMap contributors, © CARTO".
 */
window.BOGOR_CONFIG = {
  cartoKey: '',
};
