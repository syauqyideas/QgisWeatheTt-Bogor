#!/usr/bin/python3
"""Unduh DEM terrarium (SRTM/ASTER, AWS Open Data) untuk wilayah Bogor
dan susun menjadi GeoTIFF EPSG:3857 untuk dipakai QGIS.

Jalankan dengan Python sistem yang punya PyQt5 + GDAL (paket qgis):

    /usr/bin/python3 qgis/make_dem.py

Output: qgis/dem_bogor.tif (float32, meter)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from osgeo import gdal, osr
from PyQt5.QtGui import QImage

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
OUT = BASE / "qgis" / "dem_bogor.tif"
ZOOM = 12
TILE = 256
R = 6378137.0
ORIGIN = math.pi * R  # 20037508.342789244
TILE_SPAN = (2 * ORIGIN) / (2 ** ZOOM)  # meter per tile


def lonlat_to_tile(lon: float, lat: float, z: int) -> tuple[float, float]:
    n = 2 ** z
    x = (lon + 180.0) / 360.0 * n
    lat_r = math.radians(lat)
    y = (1 - math.log(math.tan(lat_r) + 1 / math.cos(lat_r)) / math.pi) / 2 * n
    return x, y


def fetch_tile(z: int, x: int, y: int) -> np.ndarray:
    import urllib.request

    url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
    req = urllib.request.Request(url, headers={"User-Agent": "bogor-weather/1.0"})
    with urllib.request.urlopen(req, timeout=40) as resp:
        raw = resp.read()
    img = QImage.fromData(raw, "PNG")
    if img.isNull():
        raise RuntimeError(f"gagal decode {url}")
    img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    ptr = img.constBits()
    ptr.setsize(img.byteCount())
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape(h, img.bytesPerLine() // 4, 4)[:, :w, :]
    r = arr[:, :, 0].astype(np.float32)
    g = arr[:, :, 1].astype(np.float32)
    b = arr[:, :, 2].astype(np.float32)
    return (r * 256.0 + g + b / 256.0) - 32768.0


def main() -> int:
    bbox = json.loads((DATA / "bbox.json").read_text())
    b = bbox.get("all") or {"min_lon": 106.47, "min_lat": -6.77, "max_lon": 107.18, "max_lat": -6.345}
    pad = 0.02
    min_lon, max_lon = b["min_lon"] - pad, b["max_lon"] + pad
    min_lat, max_lat = b["min_lat"] - pad, b["max_lat"] + pad

    x0f, y0f = lonlat_to_tile(min_lon, max_lat, ZOOM)  # top-left
    x1f, y1f = lonlat_to_tile(max_lon, min_lat, ZOOM)  # bottom-right
    x0, y0 = int(math.floor(x0f)), int(math.floor(y0f))
    x1, y1 = int(math.floor(x1f)), int(math.floor(y1f))
    nx, ny = x1 - x0 + 1, y1 - y0 + 1
    print(f"DEM z{ZOOM}: {nx}x{ny} tile ({nx * ny} unduhan)")

    mosaic = np.zeros((ny * TILE, nx * TILE), dtype=np.float32)
    for j in range(ny):
        for i in range(nx):
            tb = fetch_tile(ZOOM, x0 + i, y0 + j)
            mosaic[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE] = tb
        print(f"  baris {j + 1}/{ny} selesai", flush=True)

    res = TILE_SPAN / TILE
    origin_x = -ORIGIN + x0 * TILE_SPAN
    origin_y = ORIGIN - y0 * TILE_SPAN

    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(str(OUT), mosaic.shape[1], mosaic.shape[0], 1, gdal.GDT_Float32,
                    options=["COMPRESS=DEFLATE", "TILED=YES", "PREDICTOR=3"])
    ds.SetGeoTransform((origin_x, res, 0.0, origin_y, 0.0, -res))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(3857)
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(-32768)
    band.WriteArray(mosaic)
    band.SetDescription("Elevasi (m) - terrarium SRTM/ASTER via AWS Open Data")
    ds.FlushCache()
    ds = None

    print(f"OK -> {OUT}  ({mosaic.shape[1]}x{mosaic.shape[0]} px, "
          f"elevasi {mosaic.min():.0f}..{mosaic.max():.0f} m)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
