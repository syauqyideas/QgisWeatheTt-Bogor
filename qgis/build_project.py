#!/usr/bin/python3
"""Bangun proyek QGIS + layout cetak untuk dashboard cuaca Bogor.

Prasyarat (sekali saja):
    sudo apt install qgis python3-qgis
    /usr/bin/python3 qgis/make_dem.py        # DEM SRTM -> GeoTIFF
    /usr/bin/python3 qgis/make_basemap.py    # cache tile OSM -> GeoTIFF

Jalankan:
    QT_QPA_PLATFORM=offscreen /usr/bin/python3 qgis/build_project.py

Output:
    qgis/bogor_weather.qgz          proyek QGIS siap dibuka
    qgis/styles/*.qml               gaya layer (bisa dipakai ulang)
    qgis/bogor_weather_2p5d.pdf     layout A3
    data/qgis_preview.png           render layout untuk dashboard/fallback
"""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QPainter

from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFillSymbol,
    QgsGraduatedSymbolRenderer,
    QgsHillshadeRenderer,
    QgsLayoutExporter,
    QgsLayoutItemLabel,
    QgsLayoutItemMap,
    QgsLayoutItemPicture,
    QgsLayoutItemScaleBar,
    QgsLayoutItemShape,
    QgsLayoutPoint,
    QgsLayoutSize,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsPrintLayout,
    QgsProject,
    QgsProperty,
    QgsRasterLayer,
    QgsRectangle,
    QgsRendererRange,
    QgsSymbolLayer,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsUnitTypes,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
    Qgis,
)

BASE = Path(__file__).resolve().parent.parent
QDIR = BASE / "qgis"
DATA = BASE / "data"
STYLES = QDIR / "styles"
STYLES.mkdir(parents=True, exist_ok=True)

ACCENT = "#4ee0c1"
TEMP_COLORS = ["#0b3d91", "#2171b5", "#41b6c4", "#7fd4c1", "#c7e9b4",
               "#fee391", "#fdae61", "#f46d43", "#d7301f"]


def log(msg: str) -> None:
    print(msg, flush=True)


def llabel(layout, text, x, y, w, h, size=8, color="#1b2a38", bold=False,
           align=Qt.AlignLeft, italic=False):
    it = QgsLayoutItemLabel(layout)
    it.setText(text)
    f = QFont("DejaVu Sans")
    f.setPointSizeF(float(size))
    f.setBold(bold)
    f.setItalic(italic)
    it.setFont(f)
    it.setFontColor(QColor(color))
    it.setHAlign(align)
    it.setVAlign(Qt.AlignVCenter)
    it.attemptMove(QgsLayoutPoint(x, y, QgsUnitTypes.LayoutMillimeters))
    it.attemptResize(QgsLayoutSize(w, h, QgsUnitTypes.LayoutMillimeters))
    layout.addLayoutItem(it)
    return it


def lrect(layout, x, y, w, h, color, border=None, ellipse=False, opacity=1.0):
    it = QgsLayoutItemShape(layout)
    it.setShapeType(QgsLayoutItemShape.Ellipse if ellipse else QgsLayoutItemShape.Rectangle)
    opts = {"color": color, "outline_style": "no"}
    if border:
        opts.update({"outline_color": border, "outline_width": "0.22"})
    sym = QgsFillSymbol.createSimple(opts)
    sym.setOpacity(opacity)
    it.setSymbol(sym)
    it.attemptMove(QgsLayoutPoint(x, y, QgsUnitTypes.LayoutMillimeters))
    it.attemptResize(QgsLayoutSize(w, h, QgsUnitTypes.LayoutMillimeters))
    layout.addLayoutItem(it)
    return it


def hex_rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"{r},{g},{b},{max(0, min(255, round(alpha * 255)))}"


def polygon_style(layer: QgsVectorLayer, fill: str, opacity: float,
                  outline: str, width: float, dash: bool = False) -> None:
    sym = QgsFillSymbol.createSimple({
        "color": hex_rgba(fill, opacity),
        "outline_color": outline,
        "outline_width": str(width),
        "outline_style": "dash" if dash else "solid",
    })
    layer.renderer().setSymbol(sym)
    layer.triggerRepaint()


def temp_graduated(layer: QgsVectorLayer):
    vals = [f["temp"] for f in layer.getFeatures() if f["temp"] is not None]
    lo = math.floor(min(vals) * 2) / 2 - 0.1
    hi = math.ceil(max(vals) * 2) / 2 + 0.1
    n = 8
    step = (hi - lo) / n
    colors = ["#174a7e", "#2171b5", "#2f8fc4", "#41b6c4",
              "#7fd4c1", "#c7e9b4", "#fee391", "#fdae61"]
    ranges = []
    breaks = []
    for i, col in enumerate(colors):
        a, b = lo + i * step, lo + (i + 1) * step
        sym = QgsFillSymbol.createSimple({
            "color": hex_rgba(col, 0.9), "outline_style": "no",
        })
        ranges.append(QgsRendererRange(a, b, sym, f"{a:.1f} - {b:.1f}"))
        breaks.append((a, b))
    r = QgsGraduatedSymbolRenderer("temp", ranges)
    layer.setRenderer(r)
    return breaks


def station_style(layer: QgsVectorLayer) -> None:
    sym = QgsMarkerSymbol.createSimple({
        "name": "circle", "color": "#ffffff", "size": "2.8",
        "outline_color": "#04121a", "outline_width": "0.5",
    })
    sym.symbolLayer(0).setDataDefinedProperty(
        QgsSymbolLayer.PropertySize,
        QgsProperty.fromExpression('CASE WHEN "precipitation" > 0.1 THEN 3.6 ELSE 2.8 END'))
    layer.renderer().setSymbol(sym)

    pal = QgsPalLayerSettings()
    pal.fieldName = "\"name\" || '  ' || round(\"temperature_2m\") || '°'"
    pal.isExpression = True
    pal.enabled = True
    pal.placement = QgsPalLayerSettings.AroundPoint
    pal.dist = 1.6
    fmt = QgsTextFormat()
    fmt.setFont(QFont("DejaVu Sans", 8, QFont.DemiBold))
    fmt.setSize(8)
    fmt.setColor(QColor("#eaf6ff"))
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(1.4)
    buf.setColor(QColor("#02080e"))
    fmt.setBuffer(buf)
    pal.setFormat(fmt)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(pal))
    layer.setLabelsEnabled(True)


def add_xyz(project: QgsProject, url: str, name: str, zmax: int = 19) -> QgsRasterLayer:
    uri = f"type=xyz&url={url}&zmax={zmax}&zmin=0"
    layer = QgsRasterLayer(uri, name, "wms")
    if not layer.isValid():
        log(f"  ! basemap tidak valid: {name}")
    layer.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    project.addMapLayer(layer, False)
    return layer


def main() -> int:
    qgs = QgsApplication([], False)
    qgs.setPrefixPath("/usr", True)
    qgs.initQgis()
    log(f"QGIS {Qgis.QGIS_VERSION} siap")

    project = QgsProject.instance()
    project.clear()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    project.setTitle("Bogor Weather Ops - Cuaca Real-time Kota & Kabupaten Bogor")

    root = project.layerTreeRoot()

    def vector(path: Path, name: str) -> QgsVectorLayer | None:
        if not path.exists():
            log(f"  ! tidak ada {path}")
            return None
        ly = QgsVectorLayer(str(path), name, "ogr")
        if not ly.isValid():
            log(f"  ! layer tidak valid: {name}")
            return None
        project.addMapLayer(ly, False)
        return ly

    kab = vector(DATA / "kabupaten_bogor.geojson", "Batas Kabupaten Bogor")
    kota = vector(DATA / "kota_bogor.geojson", "Batas Kota Bogor")
    cells = vector(DATA / "cells.geojson", "Interpolasi IDW (heksagon)")
    sts = vector(DATA / "stations.geojson", "Stasiun Cuaca (28 titik)")

    if kab:
        polygon_style(kab, "#5fd0ff", 0.03, "#2b9fd8", 1.1, dash=True)
        kab.saveNamedStyle(str(STYLES / "batas_kabupaten.qml"))
    if kota:
        polygon_style(kota, "#4ee0c1", 0.05, "#046b5c", 2.0)
        kota.saveNamedStyle(str(STYLES / "batas_kota.qml"))
    temp_breaks = []
    if cells:
        temp_breaks = temp_graduated(cells)
        cells.saveNamedStyle(str(STYLES / "idw_suhu.qml"))
    if sts:
        station_style(sts)
        sts.saveNamedStyle(str(STYLES / "stasiun.qml"))

    # ---- raster -------------------------------------------------------
    base_tif = QDIR / "basemap_osm.tif"
    base = None
    if base_tif.exists():
        base = QgsRasterLayer(str(base_tif), "OpenStreetMap (cache z12)")
        if base.isValid():
            project.addMapLayer(base, False)
            log("  basemap OSM offline siap")
        else:
            log("  ! basemap OSM tidak valid")
            base = None

    dem_path = QDIR / "dem_bogor.tif"
    dem = None
    if dem_path.exists():
        dem = QgsRasterLayer(str(dem_path), "DEM Bogor (SRTM 30 m)")
        if dem.isValid():
            hs = QgsHillshadeRenderer(dem.dataProvider(), 1, 315, 45)
            hs.setZFactor(2.2)
            hs.setMultiDirectional(True)
            dem.setRenderer(hs)
            dem.setOpacity(0.5)
            dem.setBlendMode(QPainter.CompositionMode_Multiply)
            project.addMapLayer(dem, False)
            log("  DEM hillshade siap")
        else:
            log("  ! DEM tidak valid")
            dem = None
    else:
        log("  ! dem_bogor.tif belum ada - jalankan qgis/make_dem.py")

    osm = add_xyz(project, "https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png",
                  "OpenStreetMap (live)", 19)
    carto = add_xyz(project, "https://basemaps.cartocdn.com/dark_all/%7Bz%7D/%7Bx%7D/%7By%7D.png",
                    "CARTO Dark (live)", 20)

    # urutan tampilan: stasiun > sel > batas > DEM > basemap
    order = [sts, kota, kab, cells, dem, osm, carto, base]
    for ly in reversed([x for x in order if x is not None]):
        root.insertLayer(0, ly)
    for hidden in (carto, osm):
        if hidden:
            root.findLayer(hidden.id()).setItemVisibilityChecked(False)

    # ---- layout cetak ------------------------------------------------
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName("Bogor 2.5D - Cuaca Real-time")
    page = layout.pageCollection().page(0)
    page.setPageSize(QgsLayoutSize(420, 297, QgsUnitTypes.LayoutMillimeters))

    extent_4326 = QgsRectangle(106.47, -6.77, 107.18, -6.345)
    xform = QgsCoordinateTransform(
        QgsCoordinateReferenceSystem("EPSG:4326"),
        QgsCoordinateReferenceSystem("EPSG:3857"), project)
    extent = xform.transformBoundingBox(extent_4326)

    map_item = QgsLayoutItemMap(layout)
    map_item.attemptMove(QgsLayoutPoint(10, 30, QgsUnitTypes.LayoutMillimeters))
    map_item.attemptResize(QgsLayoutSize(400, 244, QgsUnitTypes.LayoutMillimeters))
    map_item.setExtent(extent)
    map_item.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    layout.addLayoutItem(map_item)

    llabel(layout, "BOGOR WEATHER OPS", 14, 6, 240, 14, size=25,
           color="#0b1b29", bold=True)
    llabel(layout, "Peta cuaca real-time Kota Bogor & Kabupaten Bogor  |  suhu permukaan (IDW) "
                   "+ relief SRTM  |  Open-Meteo · OpenStreetMap · QGIS",
           15, 20, 390, 7, size=9, color="#43566b")

    try:
        wdata = json.loads((DATA / "weather.json").read_text())
        stamp = wdata["generated_at_local"]
        llabel(layout, f"DATA {stamp[11:16].replace(':', '.')} WIB  ·  "
                       f"{len(wdata.get('stations', []))} STASIUN  ·  LIVE",
               250, 6, 156, 14, size=9, color="#0f7a68", bold=True, align=Qt.AlignRight)
    except Exception as exc:  # noqa: BLE001
        log(f"  ! timestamp dilewati: {exc}")

    # panel legenda manual (agar tidak menampilkan entri band raster)
    lrect(layout, 310, 34, 100, 92, "#ffffff", border="#b9c8d6", opacity=0.94)
    llabel(layout, "LEGENDA", 315, 36, 90, 5, size=10, color="#0b1b29", bold=True)

    lrect(layout, 316, 45, 3.2, 3.2, "#ffffff", border="#04121a", ellipse=True)
    llabel(layout, "Stasiun cuaca (28 titik)", 322, 44.4, 84, 4.6, size=7.5)
    ncell = cells.featureCount() if cells else 0
    llabel(layout, f"Suhu permukaan — interpolasi IDW {ncell:,} sel".replace(",", "."),
           315, 51, 92, 4.4, size=6.6, color="#5b6b7e", italic=True)

    legend_colors = ["#174a7e", "#2171b5", "#2f8fc4", "#41b6c4",
                     "#7fd4c1", "#c7e9b4", "#fee391", "#fdae61"]
    for i, (a, b) in enumerate(temp_breaks):
        y = 57 + i * 4.0
        lrect(layout, 315, y, 5.4, 3.2, legend_colors[i % len(legend_colors)])
        llabel(layout, f"{a:.1f} - {b:.1f}", 322.5, y - 0.5, 40, 4.2, size=7)

    yb = 93
    lrect(layout, 315, yb, 6, 0.9, "#0f9b83")
    llabel(layout, "Batas Kota Bogor", 323, yb - 1.8, 60, 4.4, size=7)
    lrect(layout, 315, yb + 5, 6, 0.9, "#2b9fd8")
    llabel(layout, "Batas Kabupaten Bogor", 323, yb + 3.2, 70, 4.4, size=7)
    llabel(layout, "Sumber: OpenStreetMap (ODbL) · Open-Meteo", 315, yb + 10, 92, 4,
           size=6.2, color="#6b7c8e")

    scale = QgsLayoutItemScaleBar(layout)
    scale.setStyle("Single Box")
    scale.setLinkedMap(map_item)
    scale.setUnits(QgsUnitTypes.DistanceKilometers)
    scale.setNumberOfSegments(2)
    scale.setNumberOfSegmentsLeft(1)
    scale.setUnitsPerSegment(10)
    scale.setUnitLabel("km")
    scale.setFont(QFont("DejaVu Sans", 8))
    scale.attemptMove(QgsLayoutPoint(14, 279, QgsUnitTypes.LayoutMillimeters))
    layout.addLayoutItem(scale)

    llabel(layout, "Data cuaca: Open-Meteo (ECMWF/GFS/ICON), pembaruan ~15 menit  |  "
                   "Batas administrasi & jalan: OpenStreetMap (ODbL)  |  "
                   "DEM: SRTM/ASTER via AWS Open Data  |  Dibuat dengan QGIS 3.34",
           14, 285, 395, 5, size=6.6, color="#5b6b7e")

    north = QgsLayoutItemPicture(layout)
    svg = Path("/usr/share/qgis/svg/arrows/NorthArrow_02.svg")
    if svg.exists():
        north.setPicturePath(str(svg))
        north.attemptMove(QgsLayoutPoint(386, 36, QgsUnitTypes.LayoutMillimeters))
        north.attemptResize(QgsLayoutSize(16, 16, QgsUnitTypes.LayoutMillimeters))
        layout.addLayoutItem(north)

    project.layoutManager().addLayout(layout)

    # simpan proyek
    qgz = QDIR / "bogor_weather.qgz"
    project.write(str(qgz))
    log(f"proyek disimpan: {qgz}")

    # render preview untuk dashboard
    out_png = DATA / "qgis_preview.png"
    exporter = QgsLayoutExporter(layout)
    img = QgsLayoutExporter.ImageExportSettings()
    img.dpi = 110
    res = exporter.exportToImage(str(out_png), img)
    log(f"render PNG: {out_png} -> {res}")

    pdf = QDIR / "bogor_weather_2p5d.pdf"
    pdfs = QgsLayoutExporter.PdfExportSettings()
    pdfs.dpi = 110
    res2 = exporter.exportToPdf(str(pdf), pdfs)
    log(f"render PDF: {pdf} -> {res2}")

    log("selesai")
    sys.stdout.flush()
    os._exit(0 if res == QgsLayoutExporter.Success else 1)


if __name__ == "__main__":
    sys.exit(main())
