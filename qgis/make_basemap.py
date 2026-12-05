#!/usr/bin/python3
"""Cache ubin OpenStreetMap untuk bbox Bogor menjadi GeoTIFF.

QGIS tidak menunggu tile XYZ selesai dimuat saat ekspor layout, jadi untuk
cetak/preview kita simpan mosaik tile sekali di disk:

    /usr/bin/python3 qgis/make_basemap.py
    -> qgis/basemap_osm.tif  (RGB, EPSG:3857, z12)

Hanya ~54 tile, sekali unduh, dengan User-Agent yang jelas.
"""
from __future__ import annotations

import json
import math
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from osgeo import gdal, osr
from PyQt5.QtGui import QImage

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
OUT = BASE / "qgis" / "basemap_osm.tif"
ZOOM = 12
TILE = 256
R = 6378137.0
ORIGIN = math.pi * R
TILE_SPAN = (2 * ORIGIN) / (2 ** ZOOM)
UA = "BogorWeatherDashboard/1.0 (peta cuaca lokal non-komersial; kontak: lokal)"


def lonlat_to_tile(lon: float, lat: float, z: int) -> tuple[float, float]:
    n = 2 ** z
    x = (lon + 180.0) / 360.0 * n
    lat_r = math.radians(lat)
    y = (1 - math.log(math.tan(lat_r) + 1 / math.cos(lat_r)) / math.pi) / 2 * n
    return x, y


def fetch_tile(z: int, x: int, y: int) -> np.ndarray:
    url = f"https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=40) as resp:
        raw = resp.read()
    img = QImage.fromData(raw, "PNG")
    if img.isNull():
        raise RuntimeError(f"gagal decode {url}")
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    ptr = img.constBits()
    ptr.setsize(img.byteCount())
    return np.frombuffer(ptr, dtype=np.uint8).reshape(h, img.bytesPerLine() // 3, 3)[:, :w, :].copy()


def main() -> int:
    b = json.loads((DATA / "bbox.json").read_text())
    box = b["all"]
    pad = 0.02
    x0f, y0f = lonlat_to_tile(box["min_lon"] - pad, box["max_lat"] + pad, ZOOM)
    x1f, y1f = lonlat_to_tile(box["max_lon"] + pad, box["min_lat"] - pad, ZOOM)
    x0, y0 = int(math.floor(x0f)), int(math.floor(y0f))
    x1, y1 = int(math.floor(x1f)), int(math.floor(y1f))
    nx, ny = x1 - x0 + 1, y1 - y0 + 1
    print(f"OSM z{ZOOM}: {nx}x{ny} tile")

    mosaic = np.zeros((ny * TILE, nx * TILE, 3), dtype=np.uint8)
    for j in range(ny):
        for i in range(nx):
            mosaic[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE, :] = fetch_tile(ZOOM, x0 + i, y0 + j)
            time.sleep(0.05)  # sopan terhadap server OSM
        print(f"  baris {j + 1}/{ny}", flush=True)

    res = TILE_SPAN / TILE
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(str(OUT), mosaic.shape[1], mosaic.shape[0], 3, gdal.GDT_Byte,
                    options=["COMPRESS=JPEG", "JPEG_QUALITY=88", "TILED=YES", "PHOTOMETRIC=YCBCR"])
    ds.SetGeoTransform((-ORIGIN + x0 * TILE_SPAN, res, 0, ORIGIN - y0 * TILE_SPAN, 0, -res))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(3857)
    ds.SetProjection(srs.ExportToWkt())
    for idx in range(3):
        bnd = ds.GetRasterBand(idx + 1)
        bnd.WriteArray(mosaic[:, :, idx])
        bnd.SetDescription(["Red", "Green", "Blue"][idx])
    ds.FlushCache()
    ds = None
    print(f"OK -> {OUT} ({mosaic.shape[1]}x{mosaic.shape[0]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
