#!/usr/bin/env python3
"""Bogor Weather Ops - server realtime.

Menjalankan:
  python3 serve.py                # http://127.0.0.1:8080/dashboard/
  python3 serve.py --port 9000 --host 0.0.0.0

Fitur:
  * menyajikan dashboard statis + data GeoJSON
  * pipeline fetch_weather.py dijalankan di latar belakang tiap N detik
    (default 10 menit) sehingga data selalu segar tanpa cron
  * POST /api/refresh  -> paksa tarik data sekarang
  * GET  /api/status   -> umur data, jadwal berikutnya, jumlah stasiun
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
WEATHER = DATA / "weather.json"
FETCH = BASE / "fetch_weather.py"

STATE = {
    "running": False,
    "last_run": None,        # epoch
    "last_ok": None,         # epoch
    "last_error": None,
    "next_run": None,        # epoch
    "runs": 0,
}
LOCK = threading.Lock()


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def run_fetch() -> bool:
    """Jalankan pipeline. Return True kalau sukses."""
    with LOCK:
        if STATE["running"]:
            return False
        STATE["running"] = True
        STATE["last_run"] = time.time()
    t0 = time.time()
    try:
        proc = subprocess.run(
            [sys.executable, str(FETCH)],
            cwd=str(BASE), capture_output=True, text=True, timeout=240,
        )
        ok = proc.returncode == 0
        if ok:
            with LOCK:
                STATE["last_ok"] = time.time()
                STATE["last_error"] = None
                STATE["runs"] += 1
            log(f"data diperbarui dalam {time.time() - t0:.1f}s")
        else:
            err = (proc.stderr or proc.stdout or "").strip().splitlines()
            with LOCK:
                STATE["last_error"] = err[-1] if err else f"exit {proc.returncode}"
            log(f"fetch gagal: {STATE['last_error']}")
        return ok
    except Exception as exc:  # noqa: BLE001
        with LOCK:
            STATE["last_error"] = str(exc)
        log(f"fetch error: {exc}")
        return False
    finally:
        with LOCK:
            STATE["running"] = False


def scheduler(interval: int) -> None:
    while True:
        with LOCK:
            STATE["next_run"] = time.time() + interval
        run_fetch()
        # tidur dengan granularitas 1 dtk supaya Ctrl+C responsif
        target = time.time() + interval
        while time.time() < target:
            with LOCK:
                STATE["next_run"] = target
            time.sleep(min(5, max(0.2, target - time.time())))


def data_age() -> float | None:
    try:
        return max(0.0, time.time() - WEATHER.stat().st_mtime)
    except OSError:
        return None


def status_payload(interval: int) -> dict:
    with LOCK:
        st = dict(STATE)
    payload = {
        "server_time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "interval_seconds": interval,
        "data_age_seconds": data_age(),
        "carto_key_set": bool(os.environ.get("CARTO_API_KEY", "").strip()),
        "refresh": st,
    }
    try:
        w = json.loads(WEATHER.read_text())
        payload["generated_at_local"] = w.get("generated_at_local")
        payload["stations"] = len(w.get("stations", []))
        payload["sample"] = (w.get("stations") or [{}])[0].get("time")
    except Exception:  # noqa: BLE001
        pass
    return payload


class Handler(SimpleHTTPRequestHandler):
    server_version = "BogorWeather/1.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE), **kwargs)

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/dashboard/config.js":
            key = os.environ.get("CARTO_API_KEY", "").strip()
            body = ("/* dihasilkan serve.py - jangan simpan key di file ini */\n"
                    f"window.BOGOR_CONFIG = {{ cartoKey: {json.dumps(key)} }};\n")
            raw = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/api/status":
            self._json(status_payload(self.server.interval))  # type: ignore[attr-defined]
            return
        if self.path in ("/", ""):
            self.send_response(302)
            self.send_header("Location", "/dashboard/")
            self.end_headers()
            return
        super().do_GET()

    def do_POST(self):  # noqa: N802
        if self.path.split("?")[0] == "/api/refresh":
            threading.Thread(target=run_fetch, daemon=True).start()
            self._json({"queued": True, "status": "refresh dimulai"})
            return
        self.send_error(404, "not found")

    def _json(self, obj, code: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def log_message(self, fmt, *args):  # ringkas: hanya error
        if args and str(args[0]).startswith(("4", "5")):
            log(f"{self.address_string()} {fmt % args}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Server dashboard cuaca Bogor (realtime)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8080)))
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--interval", type=int, default=int(os.environ.get("REFRESH_SEC", 600)),
                    help="detik antar refresh data (default 600)")
    ap.add_argument("--no-fetch", action="store_true", help="hanya sajikan file, jangan tarik data")
    ap.add_argument("--carto-key", default="", help="API key CARTO Basemaps (atau set env CARTO_API_KEY)")
    args = ap.parse_args()

    if args.carto_key.strip():
        os.environ["CARTO_API_KEY"] = args.carto_key.strip()

    if not args.no_fetch:
        threading.Thread(target=scheduler, args=(args.interval,), daemon=True).start()
        log(f"penjadwal aktif - refresh tiap {args.interval}s")
    else:
        log("mode statis - penjadwal dimatikan")

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.interval = args.interval  # type: ignore[attr-defined]
    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '') else args.host}:{args.port}/dashboard/"
    log(f"dashboard siap di {url}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log("berhenti")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
