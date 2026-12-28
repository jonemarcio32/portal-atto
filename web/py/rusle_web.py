# -*- coding: utf-8 -*-
"""Executor do RUSLE Conservacionista no navegador (Pyodide).

Roda o `processAlgorithm` ORIGINAL do plugin (v1.0.x) sem alterar nenhuma linha dele:
  - `qgis.core` é substituído por classes vazias (só para o módulo importar);
  - `osgeo` vem da camada de compatibilidade em web/py/osgeo (ou do GDAL real, se existir);
  - só o recorte do limite (QgsVectorFileWriter/QgsCoordinateTransform) é reescrito aqui, com pyproj + shapely.
Entradas: GeoTIFF do MDT e GeoJSON dos talhões. Saídas: pasta com GPKG, 10 mapas PNG, relatórios e rasters.
"""
import json
import os
import sys
import tempfile
import types
import zipfile

import numpy as np

_PADRAO = {
    "PARAM_R": 7500.0, "PARAM_K": 0.012, "PARAM_C": 0.15, "PARAM_SOIL_GROUP": 0,
    "PARAM_CORD_WIDTH": 10.0, "PARAM_SPECIES": "Brachiaria brizantha cv. Marandu",
    "PARAM_FLOW_THRESHOLD": 1.5, "PARAM_WIDTH_HIGH": 30.0, "PARAM_WIDTH_MOD": 20.0,
    "PARAM_WIDTH_LOW": 10.0, "PARAM_SCENARIO_ZONES": "1,2,3,4", "PARAM_SCENARIO_RISKS": "Alto",
}


def _instalar_stub_qgis():
    if "qgis.core" in sys.modules and getattr(sys.modules["qgis.core"], "STUB_PORTAL", False):
        return
    pkg = types.ModuleType("qgis")
    core = types.ModuleType("qgis.core")
    core.STUB_PORTAL = True

    class _Vazio(object):
        Double = 1

        def __init__(self, *a, **k):
            pass

    for n in ("QgsProcessingAlgorithm", "QgsProcessingParameterRasterLayer", "QgsProcessingParameterVectorLayer",
              "QgsProcessingParameterFolderDestination", "QgsProcessingParameterNumber",
              "QgsProcessingParameterString", "QgsProcessingParameterEnum", "QgsVectorLayer", "QgsFeature",
              "QgsField", "QgsProcessingParameterBoolean", "QgsCoordinateTransform",
              "QgsCoordinateReferenceSystem", "QgsProject", "QgsVectorFileWriter"):
        setattr(core, n, type(n, (_Vazio,), {}))
    pkg.core = core
    sys.modules["qgis"] = pkg
    sys.modules["qgis.core"] = core


def _preparar_osgeo():
    """Usa o GDAL real quando existir (computador); no navegador usa a camada de compatibilidade."""
    try:
        from osgeo import gdal  # noqa: F401
        return False
    except Exception:
        return True


class _Feedback(object):
    def __init__(self, cb=None):
        self._cb = cb
        self.log = []
        self.cancelado = False

    def _e(self, nivel, m):
        self.log.append((nivel, str(m)))
        if self._cb:
            self._cb(nivel, str(m))

    def pushInfo(self, m): self._e("info", m)
    def pushWarning(self, m): self._e("aviso", m)
    def reportError(self, m, fatal=False): self._e("erro", m)
    def setProgress(self, p): self._e("progresso", int(p))
    def isCanceled(self): return self.cancelado


class _Geom(object):
    def __init__(self, area): self._a = area
    def area(self): return self._a


class _Feicao(object):
    def __init__(self, shp, props, crs, area_m2):
        self.shp, self.props, self.crs, self._area = shp, props, crs, area_m2

    def geometry(self): return _Geom(self._area)


class _Camada(object):
    def __init__(self, feicoes, crs):
        self._f, self._crs = feicoes, crs

    def getFeatures(self): return list(self._f)
    def selectedFeatures(self): return []


class _Raster(object):
    def __init__(self, caminho): self._c = caminho
    def source(self): return self._c


def _geom(geojson_geom):
    import shapely
    from shapely.geometry import shape
    return shapely.force_2d(shape(geojson_geom))


def _nomes(props):
    p = {str(k).lower(): v for k, v in (props or {}).items()}
    talhao = ""
    for k in ("talhao", "talhão", "nome", "name", "cod_talhao", "id_talhao", "cod", "label", "descricao", "desc"):
        v = p.get(k)
        if v is not None and str(v).strip():
            talhao = str(v).strip()
            break
    fazenda = ""
    for k in ("fazenda", "farm", "propriedade", "prop", "unidade"):
        v = p.get(k)
        if v is not None and str(v).strip():
            fazenda = str(v).strip()
            break
    if not fazenda:  # KML exportado do Google Earth: "Fazenda: X | Talhão: 20 | Área: ..."
        desc = str(p.get("description") or "")
        for parte in desc.split("|"):
            if parte.strip().lower().startswith("fazenda:"):
                fazenda = parte.split(":", 1)[1].strip()
    return talhao, fazenda


def _crs_do_geojson(gj):
    nome = ((gj.get("crs") or {}).get("properties") or {}).get("name", "")
    if "CRS84" in nome or not nome:
        return "EPSG:4326"
    if "EPSG" in nome.upper():
        return "EPSG:" + nome.upper().split("EPSG")[-1].strip(":").split(":")[-1]
    return "EPSG:4326"


def _transformar(shp, crs_origem, crs_destino):
    import shapely
    from pyproj import Transformer
    t = Transformer.from_crs(crs_origem, crs_destino, always_xy=True)
    return shapely.transform(shp, lambda c: np.column_stack(t.transform(c[:, 0], c[:, 1])), include_z=False)


def _cabecalho_mdt(caminho):
    """Lê só o cabeçalho do GeoTIFF (sem decodificar os pixels): (crs_wkt, extent_minx,miny,maxx,maxy)."""
    from PIL import Image
    from pyproj import CRS
    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(caminho)
    tags = im.tag_v2
    esc, pt = tags.get(33550), tags.get(33922)
    if not esc or not pt:
        raise ValueError("O arquivo do MDT não tem georreferenciamento (precisa ser um GeoTIFF).")
    w, h = im.size
    x0 = pt[3] - pt[0] * esc[0]
    y0 = pt[4] + pt[1] * esc[1]
    chaves = tags.get(34735) or ()
    cod = None
    for i in range(4, len(chaves) - 3, 4):
        if chaves[i] in (3072, 2048):
            cod = chaves[i + 3]
    crs = CRS.from_epsg(int(cod)) if cod else CRS.from_epsg(4674)
    return crs, (x0, y0 - h * esc[1], x0 + w * esc[0], y0), (w, h, esc[0])


def listar_talhoes(caminho_mdt, caminho_geojson):
    """Talhões do GeoJSON que tocam o MDT: [{idx, fazenda, talhao, ha_no_mdt}] ordenados por fazenda/talhão."""
    import shapely
    from shapely import geometry as sg
    crs_mdt, (a, b, c, d), (w, h, res) = _cabecalho_mdt(caminho_mdt)
    caixa = sg.box(a, b, c, d)
    with open(caminho_geojson, encoding="utf-8") as f:
        gj = json.load(f)
    crs_gj = _crs_do_geojson(gj)
    saida = []
    for i, ft in enumerate(gj.get("features", [])):
        try:
            g = _geom(ft["geometry"])
            g = _transformar(g, crs_gj, crs_mdt)
        except Exception:
            continue
        if g.is_empty or not g.intersects(caixa):
            continue
        talhao, fazenda = _nomes(ft.get("properties"))
        saida.append({"idx": i, "fazenda": fazenda, "talhao": talhao,
                      "ha_no_mdt": round(g.intersection(caixa).area / 10000.0, 1),
                      "ha_total": round(g.area / 10000.0, 1)})
    saida.sort(key=lambda r: (r["fazenda"], r["talhao"]))
    return {"mdt": {"largura": w, "altura": h, "resolucao_m": res, "crs": crs_mdt.to_string()}, "talhoes": saida}


def executar(caminho_mdt, caminho_geojson, indices, parametros=None, pasta_saida="/saida", callback=None):
    """Roda o plugin para os talhões escolhidos. Devolve {'pasta', 'zip', 'arquivos', 'log'}."""
    import shapely
    if _preparar_osgeo():
        if os.path.join(os.path.dirname(__file__)) not in sys.path:
            sys.path.insert(0, os.path.dirname(__file__))
    _instalar_stub_qgis()
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if False else None  # noqa
    import importlib
    alg = importlib.import_module("rusle_conservacionista.processing.algorithm")
    mdtp = importlib.import_module("rusle_conservacionista.processing.mdt_processor")

    fb = _Feedback(callback)
    prm = dict(_PADRAO)
    prm.update(parametros or {})
    prm["OUTPUT_DIR"] = pasta_saida

    with open(caminho_geojson, encoding="utf-8") as f:
        gj = json.load(f)
    crs_gj = _crs_do_geojson(gj)
    crs_mdt, _, _ = _cabecalho_mdt(caminho_mdt)
    feicoes = []
    for i in indices:
        ft = gj["features"][int(i)]
        g = _geom(ft["geometry"])
        gu = _transformar(g, crs_gj, crs_mdt)
        feicoes.append(_Feicao(g, ft.get("properties") or {}, crs_gj, gu.area))
    camada = _Camada(feicoes, crs_gj)

    # --- recorte do limite (substitui a parte QGIS de reproject_and_rasterize_boundary) ---------------
    from osgeo import ogr
    from pyproj import CRS

    def _og(shp):
        return ogr.CreateGeometryFromWkt(shapely.to_wkt(shp, rounding_precision=-1, trim=True))

    def reprojetar_e_rasterizar(feat, mdt_info, work_dir, feedback):
        crs_dst = CRS.from_wkt(mdt_info["projection"])
        g_utm = _transformar(feat.shp, feat.crs, crs_dst)
        gt = mdt_info["geotransform"]
        rows, cols = mdt_info["rows"], mdt_info["cols"]
        mask = np.zeros((rows, cols), dtype=bool)
        x0, y0, sx, sy = gt[0], gt[3], gt[1], gt[5]
        minx, miny, maxx, maxy = g_utm.bounds
        c0 = max(int(np.floor((minx - x0) / sx)) - 1, 0)
        c1 = min(int(np.ceil((maxx - x0) / sx)) + 1, cols)
        r0 = max(int(np.floor((maxy - y0) / sy)) - 1, 0)
        r1 = min(int(np.ceil((miny - y0) / sy)) + 1, rows)
        if c1 > c0 and r1 > r0:
            xs = x0 + (np.arange(c0, c1) + 0.5) * sx
            ys = y0 + (np.arange(r0, r1) + 0.5) * sy
            X, Y = np.meshgrid(xs, ys)
            mask[r0:r1, c0:c1] = shapely.contains_xy(g_utm, X, Y)
        feedback.pushInfo(f"Máscara: {int(mask.sum())} pixels dentro do limite "
                          f"({mask.sum() * mdt_info['pixel_size'] ** 2 / 10000:.1f} ha)")
        x_max = x0 + cols * sx
        y_min = y0 + rows * sy
        extent = _og(shapely.box(x0, y_min, x_max, y0))
        partes = []
        poligonos = list(g_utm.geoms) if g_utm.geom_type == "MultiPolygon" else [g_utm]
        for p in poligonos:
            if _og(p).Intersects(extent):
                partes.append(_og(shapely.force_2d(p)))
        feedback.pushInfo(f"Polígonos verificados: {len(poligonos)}, dentro do extent MDT: {len(partes)}")
        if not partes:
            return None, mask, _og(g_utm)
        multi = ogr.Geometry(ogr.wkbMultiPolygon)
        for p in partes:
            multi.AddGeometry(p)
        uniao = multi.UnionCascaded()
        uniao.FlattenTo2D()
        if not uniao.IsValid():
            feedback.pushWarning("boundary_geom inválida — aplicando MakeValid()...")
            uniao = uniao.MakeValid()
        return None, mask, uniao

    alg.reproject_and_rasterize_boundary = reprojetar_e_rasterizar

    class AlgoWeb(alg.RusleConservacionistaAlgorithm):
        def parameterAsDouble(self, p, n, c=None): return float(prm[n])
        def parameterAsString(self, p, n, c=None): return str(prm[n])
        def parameterAsEnum(self, p, n, c=None): return int(prm[n])
        def parameterAsBool(self, p, n, c=None): return False
        def parameterAsRasterLayer(self, p, n, c=None): return _Raster(caminho_mdt)
        def parameterAsVectorLayer(self, p, n, c=None): return camada
        def parameterAsFolder(self, p, n, c=None): return pasta_saida
        def _extract_feature_names(self, feat, bound_layer): return _nomes(feat.props)
        def _build_single_feature_layer(self, feat, bound_layer, work_dir, suffix=""): return feat
        def _get_target_features(self, bound_layer, use_selected, feedback): return bound_layer.getFeatures()

    # processAlgorithm lê campos só para listar no log
    camada.fields = lambda: []
    os.makedirs(pasta_saida, exist_ok=True)
    parametros_qgis = {"OUTPUT_DIR": pasta_saida}
    original_mkdtemp = tempfile.mkdtemp
    a = AlgoWeb()
    saida = a.processAlgorithm(parametros_qgis, None, fb)

    try:
        from osgeo import gdal as _gdal
        if hasattr(_gdal, "_gravar_pendentes"):
            _gdal._gravar_pendentes(pasta_saida)
    except Exception as e:
        fb.pushWarning("Não consegui gravar os GeoTIFF: %s" % e)
    import gc
    gc.collect()  # fecha os GeoPackage (a conexão SQLite é fechada no descarte)
    arquivos = []
    for pasta, _, nomes in os.walk(pasta_saida):
        for n in sorted(nomes):
            arquivos.append(os.path.relpath(os.path.join(pasta, n), pasta_saida))
    caminho_zip = os.path.join(os.path.dirname(pasta_saida.rstrip("/")) or "/", "resultado_rusle.zip")
    with zipfile.ZipFile(caminho_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for r in arquivos:
            z.write(os.path.join(pasta_saida, r), r)
    return {"pasta": pasta_saida, "zip": caminho_zip, "arquivos": arquivos, "saida": saida, "log": fb.log}
