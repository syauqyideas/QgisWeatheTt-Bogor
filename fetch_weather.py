#!/usr/bin/env python3
"""Bogor Weather Dashboard - data pipeline.

Sumber cuaca  : Open-Meteo (model ECMWF/GFS/ICON, update ~15 menit)
Sumber peta    : OpenStreetMap (batas administrasi via Nominatim, jalan via Overpass)
Output         : data/weather.json, data/stations.geojson, data/cells.geojson,
                 data/kota_bogor.geojson, data/kabupaten_bogor.geojson

Jalankan: python3 fetch_weather.py
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
DATA.mkdir(exist_ok=True)
UA = "BogorWeatherDashboard/1.0 (dashboard cuaca lokal, non-komersial)"
TZ = "Asia/Jakarta"

# ---------------------------------------------------------------- stasiun
# Titik ukur tersebar: 6 kecamatan Kota Bogor + wilayah Kabupaten Bogor
STATIONS = [
    # (id, nama, wilayah, lat, lon, kecamatan)
    ("BOB-01", "Bogor Tengah",    "Kota Bogor",     -6.5950, 106.7970, "Bogor Tengah"),
    ("BOB-02", "Bogor Utara",     "Kota Bogor",     -6.5650, 106.8000, "Bogor Utara"),
    ("BOB-03", "Bogor Timur",     "Kota Bogor",     -6.6000, 106.8200, "Bogor Timur"),
    ("BOB-04", "Bogor Barat",     "Kota Bogor",     -6.5850, 106.7700, "Bogor Barat"),
    ("BOB-05", "Bogor Selatan",   "Kota Bogor",     -6.6300, 106.7950, "Bogor Selatan"),
    ("BOB-06", "Tanah Sareal",    "Kota Bogor",     -6.5600, 106.7750, "Tanah Sareal"),
    ("KBB-01", "Cibinong",        "Kabupaten Bogor", -6.4810, 106.8550, "Cibinong"),
    ("KBB-02", "Cileungsi",       "Kabupaten Bogor", -6.3950, 106.9600, "Cileungsi"),
    ("KBB-03", "Jonggol",         "Kabupaten Bogor", -6.4700, 107.0700, "Jonggol"),
    ("KBB-04", "Cariu",           "Kabupaten Bogor", -6.5100, 107.1300, "Cariu"),
    ("KBB-05", "Leuwiliang",      "Kabupaten Bogor", -6.5700, 106.6300, "Leuwiliang"),
    ("KBB-06", "Cigudeg",         "Kabupaten Bogor", -6.4700, 106.5200, "Cigudeg"),
    ("KBB-07", "Parung",          "Kabupaten Bogor", -6.4200, 106.7300, "Parung"),
    ("KBB-08", "Ciawi",           "Kabupaten Bogor", -6.6600, 106.8500, "Ciawi"),
    ("KBB-09", "Cisarua (Puncak)", "Kabupaten Bogor", -6.7000, 106.9300, "Cisarua"),
    ("KBB-10", "Megamendung",     "Kabupaten Bogor", -6.6800, 106.8900, "Megamendung"),
    ("KBB-11", "Sukaraja",        "Kabupaten Bogor", -6.5500, 106.8300, "Sukaraja"),
    ("KBB-12", "Gunung Putri",    "Kabupaten Bogor", -6.4300, 106.9100, "Gunung Putri"),
    ("KBB-13", "Citeureup",       "Kabupaten Bogor", -6.4800, 106.8900, "Citeureup"),
    ("KBB-14", "Rumpin",          "Kabupaten Bogor", -6.4300, 106.6000, "Rumpin"),
    ("KBB-15", "Nanggung",        "Kabupaten Bogor", -6.6100, 106.5600, "Nanggung"),
    ("KBB-16", "Dramaga",         "Kabupaten Bogor", -6.5700, 106.7300, "Dramaga"),
    ("KBB-17", "Ciampea",         "Kabupaten Bogor", -6.5600, 106.6900, "Ciampea"),
    ("KBB-18", "Caringin",        "Kabupaten Bogor", -6.6800, 106.8200, "Caringin"),
    ("KBB-19", "Cijeruk",         "Kabupaten Bogor", -6.7000, 106.8000, "Cijeruk"),
    ("KBB-20", "Bojonggede",      "Kabupaten Bogor", -6.4700, 106.8000, "Bojonggede"),
    ("KBB-21", "Tajurhalang",     "Kabupaten Bogor", -6.4700, 106.7550, "Tajurhalang"),
    ("KBB-22", "Cigombong",       "Kabupaten Bogor", -6.7200, 106.7900, "Cigombong"),
]

WMO = {
    0: ("Cerah", "☀️"), 1: ("Sebagian Cerah", "🌤️"), 2: ("Berawan", "⛅"),
    3: ("Mendung", "☁️"), 45: ("Berkabut", "🌫️"), 48: ("Kabut Rime", "🌫️"),
    51: ("Gerimis Ringan", "🌦️"), 53: ("Gerimis", "🌦️"), 55: ("Gerimis Lebat", "🌦️"),
    56: ("Gerimis Beku", "🌧️"), 57: ("Gerimis Beku Lebat", "🌧️"),
    61: ("Hujan Ringan", "🌧️"), 63: ("Hujan Sedang", "🌧️"), 65: ("Hujan Lebat", "🌧️"),
    66: ("Hujan Beku", "🌧️"), 67: ("Hujan Beku Lebat", "🌧️"),
    71: ("Salju Ringan", "🌨️"), 73: ("Salju", "🌨️"), 75: ("Salju Lebat", "🌨️"),
    77: ("Butiran Salju", "🌨️"),
    80: ("Hujan Lokal Ringan", "🌦️"), 81: ("Hujan Lokal", "🌧️"), 82: ("Hujan Lokal Lebat", "⛈️"),
    85: ("Hujan Salju Ringan", "🌨️"), 86: ("Hujan Salju Lebat", "🌨️"),
    95: ("Badai Petir", "⛈️"), 96: ("Badai Petir + Hail", "⛈️"), 99: ("Badai Petir Hebat", "⛈️"),
}

CURRENT_VARS = [
    "temperature_2m", "relative_humidity_2m", "apparent_temperature", "is_day",
    "precipitation", "rain", "weather_code", "cloud_cover", "pressure_msl",
    "surface_pressure", "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m",
]
HOURLY_VARS = [
    "temperature_2m", "relative_humidity_2m", "precipitation",
    "precipitation_probability", "weather_code", "wind_speed_10m", "wind_direction_10m",
]
DAILY_VARS = [
    "weather_code", "temperature_2m_max", "temperature_2m_min",
    "precipitation_sum", "precipitation_probability_max", "sunrise", "sunset",
    "uv_index_max", "wind_speed_10m_max",
]


def http_json(url: str, tries: int = 4) -> dict:
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read().decode())
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"gagal ambil {url}: {last}")


def fetch_current() -> dict:
    """Open-Meteo mendukung banyak koordinat dalam satu request -> satu list hasil."""
    lat = ",".join(f"{s[3]:.4f}" for s in STATIONS)
    lon = ",".join(f"{s[4]:.4f}" for s in STATIONS)
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
        "latitude": lat,
        "longitude": lon,
        "current": ",".join(CURRENT_VARS),
        "hourly": ",".join(HOURLY_VARS),
        "daily": ",".join(DAILY_VARS),
        "timezone": TZ,
        "forecast_days": 3,
        "wind_speed_unit": "kmh",
    })
    res = http_json(url)
    if isinstance(res, dict):
        res = [res]
    return {s[0]: r for s, r in zip(STATIONS, res)}


def geojson_polygon(obj_or_feature):
    return obj_or_feature


def fetch_boundaries() -> dict:
    """Batas administrasi dari OSM via Nominatim (polygon_geojson)."""
    out = {}
    for key, query in {
        "kota": "Kota Bogor, Jawa Barat, Indonesia",
        "kabupaten": "Kabupaten Bogor, Jawa Barat, Indonesia",
    }.items():
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({
            "q": query, "format": "json", "polygon_geojson": 1, "limit": 1,
            "addressdetails": 1,
        })
        j = http_json(url)
        if not j:
            raise RuntimeError(f"batas {key} tidak ditemukan")
        it = j[0]
        geom = it["geojson"]
        out[key] = {
            "type": "Feature",
            "properties": {
                "name": "Kota Bogor" if key == "kota" else "Kabupaten Bogor",
                "osm_id": it["osm_id"],
                "osm_type": it["osm_type"],
                "admin": it.get("type"),
                "display_name": it["display_name"],
            },
            "geometry": geom,
        }
    return out


def ring_area(ring):
    a = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[i + 1][0], ring[i + 1][1]
        a += x1 * y2 - x2 * y1
    return a / 2


def point_in_feature(lon: float, lat: float, geom) -> bool:
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    for poly in polys:
        outer = poly[0]
        if not point_in_ring(lon, lat, outer):
            continue
        if any(point_in_ring(lon, lat, hole) for hole in poly[1:]):
            continue
        return True
    return False


def point_in_ring(x, y, ring) -> bool:
    inside = False
    n = len(ring)
    for i in range(n - 1):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[i + 1][0], ring[i + 1][1]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xi:
                inside = not inside
    return inside


def idw(lat, lon, pts, power=2.0, radius_km=25.0):
    """Inverse distance weighting untuk suhu/hujan antar stasiun."""
    num = den = 0.0
    for (plat, plon, val, w) in pts:
        d = haversine(lat, lon, plat, plon)
        d = max(d, 0.4)
        if d > radius_km * 4:
            continue
        ww = w / (d ** power)
        num += val * ww
        den += ww
    return num / den if den else None


def haversine(lat1, lon1, lat2, lon2):
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def hexagon(lat, lon, radius_km):
    """Heksagon pointy-top (derajat) untuk layer fill-extrusion 2.5D."""
    coords = []
    for k in range(6):
        ang = math.radians(30 + 60 * k)
        dlat = (radius_km / 111.32) * math.sin(ang)
        dlon = (radius_km / (111.32 * math.cos(math.radians(lat)))) * math.cos(ang)
        coords.append([round(lon + dlon, 5), round(lat + dlat, 5)])
    coords.append(coords[0])
    return coords


def temp_color(t: float) -> str:
    stops = [
        (16, "#08306b"), (19, "#2171b5"), (22, "#41b6c4"), (25, "#c7e9b4"),
        (28, "#fee391"), (31, "#fd8d3c"), (34, "#e31a1c"), (38, "#7f0000"),
    ]
    if t <= stops[0][0]:
        return stops[0][1]
    if t >= stops[-1][0]:
        return stops[-1][1]
    for (t1, c1), (t2, c2) in zip(stops, stops[1:]):
        if t1 <= t <= t2:
            f = (t - t1) / (t2 - t1)
            r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
            r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
            return "#%02x%02x%02x" % (
                round(r1 + (r2 - r1) * f), round(g1 + (g2 - g1) * f),
                round(b1 + (b2 - b1) * f))
    return "#cccccc"


def build_grid(boundaries, obs):
    """Grid heksagon IDW di dalam batas Kota + Kabupaten Bogor."""
    pts_t = [(o["lat"], o["lon"], o["temperature_2m"], 1.0) for o in obs]
    pts_p = [(o["lat"], o["lon"], o["precipitation"], 1.0) for o in obs]
    pts_h = [(o["lat"], o["lon"], o["precipitation_probability"], 1.0) for o in obs]

    polys = []
    for key in ("kota", "kabupaten"):
        g = boundaries[key]["geometry"]
        polys.extend([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"])

    lons = [p[0] for poly in polys for p in poly[0]]
    lats = [p[1] for poly in polys for p in poly[0]]
    minlon, maxlon = min(lons), max(lons)
    minlat, maxlat = min(lats), max(lats)

    # grid heksagon pointy-top yang saling menempel (tanpa celah)
    r_km = 1.1
    feats = []
    lat = minlat
    row = 0
    while lat <= maxlat:
        dlon = (math.sqrt(3) * r_km) / (111.32 * math.cos(math.radians(lat)))
        lon = minlon + (dlon / 2 if row % 2 else 0.0)
        while lon <= maxlon:
            if any(point_in_feature(lon, lat, {"type": "Polygon", "coordinates": p}) for p in polys):
                t = idw(lat, lon, pts_t)
                pr = idw(lat, lon, pts_p)
                ph = idw(lat, lon, pts_h)
                if t is not None:
                    feats.append({
                        "type": "Feature",
                        "properties": {
                            "temp": round(t, 1),
                            "precip": round(pr or 0, 2),
                            "prob": round(ph or 0),
                            "color": temp_color(t),
                            "h": round(max(0.0, (pr or 0)) * 900 + max(0.0, (ph or 0) - 40) * 6, 1),
                        },
                        "geometry": {"type": "Polygon", "coordinates": [hexagon(lat, lon, r_km)]},
                    })
            lon += dlon
        lat += (1.5 * r_km) / 111.32
        row += 1
    return feats


def main() -> int:
    started = time.time()
    print("[1/4] batas administrasi OSM ...")
    boundaries = fetch_boundaries()
    for k, f in boundaries.items():
        print("      ", f["properties"]["name"], f["properties"]["osm_id"], f["geometry"]["type"])

    print("[2/4] cuaca realtime Open-Meteo ...")
    raw = fetch_current()

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    obs = []
    for (sid, name, region, lat, lon, kec) in STATIONS:
        r = raw.get(sid)
        if not r:
            continue
        cur = r["current"]
        code = int(cur.get("weather_code", 0))
        label, icon = WMO.get(code, ("Tidak diketahui", "❔"))
        hourly = r.get("hourly", {})
        times = hourly.get("time", [])
        # 8 titik forecast berikutnya (per 3 jam) dari waktu sekarang
        try:
            i0 = next(i for i, t in enumerate(times) if t >= cur["time"])
        except StopIteration:
            i0 = 0
        fc = []
        for i in range(i0, min(i0 + 24, len(times))):
            fc.append({
                "t": times[i],
                "temp": hourly["temperature_2m"][i],
                "rh": hourly["relative_humidity_2m"][i],
                "rain": hourly["precipitation"][i],
                "prob": hourly["precipitation_probability"][i],
                "code": hourly["weather_code"][i],
                "wind": hourly["wind_speed_10m"][i],
                "wdir": hourly["wind_direction_10m"][i],
            })
        daily = []
        d = r.get("daily", {})
        for i, day in enumerate(d.get("time", [])[:3]):
            dc = int(d["weather_code"][i])
            daily.append({
                "date": day,
                "code": dc,
                "label": WMO.get(dc, ("-", "❔"))[0],
                "tmax": d["temperature_2m_max"][i],
                "tmin": d["temperature_2m_min"][i],
                "rain": d["precipitation_sum"][i],
                "prob": d["precipitation_probability_max"][i],
                "sunrise": d["sunrise"][i][11:16],
                "sunset": d["sunset"][i][11:16],
                "uv": d["uv_index_max"][i],
            })
        obs.append({
            "id": sid, "name": name, "region": region, "kecamatan": kec,
            "lat": lat, "lon": lon, "elevation": r.get("elevation"),
            "time": cur["time"],
            "temperature_2m": cur["temperature_2m"],
            "apparent_temperature": cur["apparent_temperature"],
            "relative_humidity_2m": cur["relative_humidity_2m"],
            "precipitation": cur["precipitation"],
            "precipitation_probability": fc[0]["prob"] if fc else 0,
            "weather_code": code, "weather_label": label, "icon": icon,
            "cloud_cover": cur["cloud_cover"],
            "pressure_msl": cur["pressure_msl"],
            "wind_speed_10m": cur["wind_speed_10m"],
            "wind_direction_10m": cur["wind_direction_10m"],
            "wind_gusts_10m": cur["wind_gusts_10m"],
            "is_day": cur["is_day"],
            "forecast": fc[:12],
            "daily": daily,
        })

    print(f"      {len(obs)} stasiun, waktu lokal {obs[0]['time'] if obs else '-'}")

    print("[3/4] grid 2.5D (IDW heksagon) ...")
    cells = build_grid(boundaries, obs)
    print(f"      {len(cells)} sel heksagon")

    print("[4/4] tulis file ...")
    payload = {
        "generated_at": now_iso,
        "generated_at_local": datetime.now(ZoneInfo(TZ)).strftime("%Y-%m-%d %H:%M:%S"),
        "timezone": TZ,
        "sources": [
            "Open-Meteo forecast API (model ECMWF IFS / GFS / ICON, resolusi ~2-11 km)",
            "OpenStreetMap - batas administrasi (Nominatim / relasi OSM)",
            "OpenStreetMap - ubin peta (tile.openstreetmap.org)",
        ],
        "stations": obs,
    }
    (DATA / "weather.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1))

    (DATA / "kota_bogor.geojson").write_text(json.dumps({
        "type": "FeatureCollection", "features": [boundaries["kota"]],
    }, ensure_ascii=False))
    (DATA / "kabupaten_bogor.geojson").write_text(json.dumps({
        "type": "FeatureCollection", "features": [boundaries["kabupaten"]],
    }, ensure_ascii=False))

    (DATA / "stations.geojson").write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {k: v for k, v in o.items() if k not in ("forecast", "daily")},
            "geometry": {"type": "Point", "coordinates": [o["lon"], o["lat"]]},
        } for o in obs],
    }, ensure_ascii=False, indent=1))

    (DATA / "cells.geojson").write_text(json.dumps({
        "type": "FeatureCollection", "features": cells,
    }, ensure_ascii=False))

    # bbox untuk zoom awal
    lons = [o["lon"] for o in obs]
    lats = [o["lat"] for o in obs]
    (DATA / "bbox.json").write_text(json.dumps({
        "kota": {"min_lon": 106.73, "min_lat": -6.66, "max_lon": 106.85, "max_lat": -6.53},
        "all": {"min_lon": min(lons) - .05, "min_lat": min(lats) - .05,
                "max_lon": max(lons) + .05, "max_lat": max(lats) + .05},
    }))
    print(f"selesai dalam {time.time() - started:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
