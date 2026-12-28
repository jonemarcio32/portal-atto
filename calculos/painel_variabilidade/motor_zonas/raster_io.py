# -*- coding: utf-8 -*-
"""Leitura/escrita de rasters e poligonização via GDAL (osgeo vem com o QGIS)."""
import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
NODATA = -9999.0


def _read_one(path):
    ds = gdal.Open(path)
    arrs = [ds.GetRasterBand(i + 1).ReadAsArray().astype(np.float32)
            for i in range(ds.RasterCount)]
    gt, wkt = ds.GetGeoTransform(), ds.GetProjection()
    ds = None
    return arrs, gt, wkt


def read_stack(spec, bands):
    """spec = {'single': caminho} | {'multi': {banda: caminho}} | None
    -> (dict banda->array float32 com NaN no nodata, geotransform, wkt) | None"""
    if not spec:
        return None
    out, gt, wkt = {}, None, None
    if "single" in spec:
        arrs, gt, wkt = _read_one(spec["single"])
        if len(arrs) != len(bands):
            raise ValueError("%s tem %d bandas, esperado %d" % (spec["single"], len(arrs), len(bands)))
        out = dict(zip(bands, arrs))
    else:
        for b in bands:
            arrs, g, w = _read_one(spec["multi"][b])
            out[b] = arrs[0]
            gt = gt or g
            wkt = wkt or w
    for k in out:
        out[k] = np.where(out[k] == NODATA, np.nan, out[k]).astype(np.float32)
    return out, gt, wkt


def resample_nearest(arr, gt_src, gt_dst, shape_dst):
    """Reamostra (vizinho mais próximo) uma matriz de uma grade para outra, ambas norte-em-cima.
    Usada para levar a previsão de radar (30 m) à grade de 10 m dos demais insumos."""
    H, W = shape_dst
    cols = (gt_dst[0] + (np.arange(W) + 0.5) * gt_dst[1] - gt_src[0]) / gt_src[1]
    rows = (gt_dst[3] + (np.arange(H) + 0.5) * gt_dst[5] - gt_src[3]) / gt_src[5]
    ci = np.floor(cols).astype(int)
    ri = np.floor(rows).astype(int)
    out = np.full((H, W), np.nan, np.float32)
    okc = (ci >= 0) & (ci < arr.shape[1])
    okr = (ri >= 0) & (ri < arr.shape[0])
    sub = arr[np.clip(ri, 0, arr.shape[0] - 1)][:, np.clip(ci, 0, arr.shape[1] - 1)]
    out[np.ix_(okr, okc)] = sub[np.ix_(okr, okc)]
    return out


def _to_grid(arr, gt_src, gt_dst, shape_dst):
    """Leva uma matriz à grade de referência (vizinho mais próximo) se ela for outra."""
    if arr.shape == tuple(shape_dst) and all(abs(a - b) < 1e-6 for a, b in zip(gt_src, gt_dst)):
        return arr
    return resample_nearest(arr, gt_src, gt_dst, shape_dst)


def load_inputs(fetched, opt_bands, rad_bands, rgb_bands=None, feat_bands=None,
                serie_bands=None, emb_bands=None):
    """Junta óptico, radar, série temporal e embedding na mesma grade.
    Retorna dict ou None se não há nada."""
    opt = read_stack(fetched.get("optico"), opt_bands)
    rad = read_stack(fetched.get("radar"), rad_bands)
    ser_meta = (fetched.get("meta") or {}).get("serie") or []
    ser = None
    if fetched.get("serie") and ser_meta and serie_bands:
        ser = read_stack(fetched["serie"], serie_bands(len(ser_meta)))
    ref = opt or rad or ser
    if ref is None:
        return None
    gt, wkt = ref[1], ref[2]
    shape = next(iter(ref[0].values())).shape
    if opt and rad:
        if next(iter(rad[0].values())).shape != shape or \
                any(abs(a - b) > 1e-6 for a, b in zip(opt[1], rad[1])):
            raise ValueError("óptico e radar vieram em grades diferentes "
                             "(%s vs %s)" % (shape, next(iter(rad[0].values())).shape))
    nan = np.full(shape, np.nan, np.float32)
    inside = (opt or rad or ser)[0]["INSIDE"]
    d = {
        "mask": inside == 1,
        "ndre": opt[0]["NDRE"] if opt else nan,
        "ndmi": opt[0]["NDMI"] if opt else nan,
        "opt_valid": (opt[0]["VALID"] > 0.5) if opt else np.zeros(shape, bool),
        "rvi_peak": rad[0]["RVI_PEAK"] if rad else nan,
        "rvi_recent": rad[0]["RVI_RECENT"] if rad else nan,
        "rvi_prior": rad[0]["RVI_PRIOR"] if rad else nan,
        "rad_extra": ({k: rad[0][k] for k in ("VH_REC", "CR_REC", "VH_PRI") if k in rad[0]}
                      if rad else {}),
        "gt": gt, "wkt": wkt,
        "fills": [],
    }
    d["ndvi"] = nan
    if opt and fetched.get("ndvi"):
        try:                                # informativo: erro aqui não derruba o talhão
            n = read_stack(fetched["ndvi"], ["NDVI", "INSIDE"])
            d["ndvi"] = _to_grid(n[0]["NDVI"], n[1], gt, shape)
        except Exception:  # noqa: BLE001
            fetched["meta"].setdefault("avisos", []).append("NDVI (informativo) ilegível")
    if ser:
        gts = ser[1]
        scenes = []
        for i, m in enumerate(ser_meta):
            nd = _to_grid(ser[0]["NDMI_%d" % i], gts, gt, shape)
            nr = _to_grid(ser[0]["NDRE_%d" % i], gts, gt, shape)
            scenes.append({"day": None, "date": m["date"], "label": m["label"],
                           "ndre": nr, "ndmi": nd, "valid": np.isfinite(nd)})
        d["serie"] = {"scenes": scenes}
    if emb_bands and fetched.get("emb"):
        e = read_stack(fetched["emb"], list(emb_bands) + ["INSIDE"])
        if e:
            d["emb"] = {k: _to_grid(e[0][k], e[1], gt, shape) for k in emb_bands}
    if rgb_bands and fetched.get("rgb"):
        r = read_stack(fetched["rgb"], rgb_bands)
        if r and next(iter(r[0].values())).shape == shape:
            d["rgb"] = r[0]
    if feat_bands and fetched.get("radfeat"):
        r = read_stack(fetched["radfeat"], feat_bands)
        if r:
            d["radfeat"] = {"bands": r[0], "gt": r[1]}
    if opt:
        for spec in fetched.get("optico_fill") or []:
            f = read_stack(spec, opt_bands)
            if f and next(iter(f[0].values())).shape == shape:
                d["fills"].append({"ndre": f[0]["NDRE"], "ndmi": f[0]["NDMI"],
                                   "valid": f[0]["VALID"] > 0.5})
    return d


def write_tif(path, arr, gt, wkt, nodata=None):
    if arr.dtype == np.uint8:
        gtype = gdal.GDT_Byte
    else:
        gtype = gdal.GDT_Float32
        arr = arr.astype(np.float32)
    h, w = arr.shape
    ds = gdal.GetDriverByName("GTiff").Create(path, w, h, 1, gtype,
                                              options=["COMPRESS=DEFLATE"])
    ds.SetGeoTransform(gt)
    ds.SetProjection(wkt)
    band = ds.GetRasterBand(1)
    if nodata is not None:
        band.SetNoDataValue(nodata)
        if gtype == gdal.GDT_Float32:
            arr = np.where(np.isfinite(arr), arr, np.float32(nodata))
    band.WriteArray(arr)
    band.FlushCache()
    ds = None


def write_rgb_tif(path, rgb_u8, alpha, gt, wkt):
    """GeoTIFF de 4 bandas (R, G, B, alfa) em Byte: abre direto como cor no QGIS."""
    h, w, _ = rgb_u8.shape
    ds = gdal.GetDriverByName("GTiff").Create(path, w, h, 4, gdal.GDT_Byte,
                                              options=["COMPRESS=DEFLATE", "PHOTOMETRIC=RGB",
                                                       "ALPHA=YES"])
    ds.SetGeoTransform(gt)
    ds.SetProjection(wkt)
    for i in range(3):
        ds.GetRasterBand(i + 1).WriteArray(rgb_u8[..., i])
    ds.GetRasterBand(4).WriteArray(np.where(alpha, 255, 0).astype(np.uint8))
    for b in range(1, 5):
        ds.GetRasterBand(b).FlushCache()
    ds = None


def _mem_vector_driver():
    for name in ("MEM", "Memory"):
        drv = ogr.GetDriverByName(name)
        if drv is not None:
            return drv
    raise RuntimeError("driver vetorial em memória do GDAL indisponível")


def polygonize_classes(cls, gt, wkt):
    """Poligoniza uma matriz uint8 de classes. Retorna {classe: [wkt, ...]} (classe > 0)."""
    h, w = cls.shape
    mem = gdal.GetDriverByName("MEM").Create("", w, h, 1, gdal.GDT_Byte)
    mem.SetGeoTransform(gt)
    mem.SetProjection(wkt)
    mem.GetRasterBand(1).WriteArray(cls.astype(np.uint8))
    srs = osr.SpatialReference()
    srs.ImportFromWkt(wkt)
    drv = _mem_vector_driver()
    vds = drv.CreateDataSource("zonas")
    lyr = vds.CreateLayer("zonas", srs=srs, geom_type=ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn("cls", ogr.OFTInteger))
    gdal.Polygonize(mem.GetRasterBand(1), None, lyr, 0, [], callback=None)
    out = {}
    lyr.ResetReading()
    for f in lyr:
        c = int(f.GetField("cls"))
        if c > 0:
            out.setdefault(c, []).append(f.GetGeometryRef().ExportToWkt())
    return out
