"""gdal mínimo: Dataset/Band em memória, GeoTIFF via Pillow, Warp (reamostragem bilinear e reprojeção),
Polygonize e ContourGenerate sobre numpy/shapely/contourpy."""
import io
import math
import os

import numpy as np
import shapely
from shapely import geometry as sg

from . import ogr as _ogr

GDT_Byte, GDT_Float32 = 1, 6
GRA_Bilinear = 1
_NP = {1: np.uint8, 6: np.float32}
_registro = {}


def UseExceptions():
    pass


class Band(object):
    def __init__(self, ds, arr):
        self._ds, self._arr, self._nodata = ds, arr, None

    @property
    def XSize(self):
        return self._arr.shape[1]

    @property
    def YSize(self):
        return self._arr.shape[0]

    def Fill(self, v):
        self._arr[...] = v

    def WriteArray(self, a, xoff=0, yoff=0):
        a = np.asarray(a)
        self._arr[yoff:yoff + a.shape[0], xoff:xoff + a.shape[1]] = a
        return 0

    def ReadAsArray(self, *a, **k):
        return self._arr.copy()

    def SetNoDataValue(self, v):
        self._nodata = None if v is None else float(v)

    def GetNoDataValue(self):
        return self._nodata


class Dataset(object):
    def __init__(self, cols, rows, nb=1, dtype=GDT_Float32, caminho=""):
        self.RasterXSize, self.RasterYSize = cols, rows
        self._bandas = [Band(self, np.zeros((rows, cols), dtype=_NP.get(dtype, np.float32))) for _ in range(nb)]
        self._gt = (0.0, 1.0, 0.0, 0.0, 0.0, -1.0)
        self._proj = ""
        self._caminho = caminho
        self._salvar = False

    def SetGeoTransform(self, gt):
        self._gt = tuple(float(v) for v in gt)

    def GetGeoTransform(self):
        return self._gt

    def SetProjection(self, wkt):
        self._proj = wkt or ""

    def GetProjection(self):
        return self._proj

    def GetRasterBand(self, i=1):
        return self._bandas[i - 1]

    def FlushCache(self):
        if self._salvar and self._caminho:
            _escrever_tif(self._caminho, self)

    def __del__(self):
        try:
            self.FlushCache()
        except Exception:
            pass


class Driver(object):
    def __init__(self, nome):
        self.nome = nome

    def Create(self, caminho, cols, rows, nb=1, dtype=GDT_Float32, options=None):
        ds = Dataset(cols, rows, nb, dtype, caminho or "")
        if self.nome == "GTiff" and caminho:
            _registro[caminho] = ds
        return ds


def GetDriverByName(nome):
    return Driver(nome)


def _gravar_pendentes(prefixo):
    """Grava no disco os GeoTIFF criados sob `prefixo` (o GDAL real faz isso ao fechar o dataset) e esvazia o registro."""
    for caminho, ds in list(_registro.items()):
        if caminho.startswith(prefixo):
            _escrever_tif(caminho, ds)
    _registro.clear()


# ---- GeoTIFF --------------------------------------------------------------------
def _epsg_de_chaves(chaves):
    # GeoKeyDirectory: (version, rev, minor, n) + n × (id, loc, count, value)
    cod = {}
    for i in range(4, len(chaves) - 3, 4):
        cod[chaves[i]] = chaves[i + 3]
    return cod.get(3072) or cod.get(2048)


def _ler_tif(caminho):
    from PIL import Image
    from pyproj import CRS
    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(caminho)
    arr = np.asarray(im, dtype=np.float32)
    tags = im.tag_v2
    esc = tags.get(33550)
    pt = tags.get(33922)
    if not esc or not pt:
        raise ValueError("TIFF sem georreferenciamento (GeoTIFF).")
    gt = (pt[3] - pt[0] * esc[0], esc[0], 0.0, pt[4] + pt[1] * esc[1], 0.0, -esc[1])
    ds = Dataset(arr.shape[1], arr.shape[0], 1, GDT_Float32, caminho)
    ds._bandas[0]._arr = arr
    ds._gt = gt
    cod = _epsg_de_chaves(tags.get(34735) or ())
    if cod:
        ds._proj = CRS.from_epsg(int(cod)).to_wkt()
    nd = tags.get(42113)
    if nd:
        try:
            ds._bandas[0]._nodata = float(str(nd).strip("\x00 "))
        except Exception:
            pass
    return ds


def _escrever_tif(caminho, ds):
    from PIL import Image
    from PIL.TiffImagePlugin import ImageFileDirectory_v2
    from pyproj import CRS
    b = ds.GetRasterBand(1)
    arr = b._arr
    gt = ds._gt
    ifd = ImageFileDirectory_v2()
    ifd[33550] = (abs(gt[1]), abs(gt[5]), 0.0)
    ifd.tagtype[33550] = 12
    ifd[33922] = (0.0, 0.0, 0.0, gt[0], gt[3], 0.0)
    ifd.tagtype[33922] = 12
    cod = None
    try:
        cod = CRS.from_wkt(ds._proj).to_epsg() if ds._proj else None
    except Exception:
        pass
    if cod:
        geografico = CRS.from_epsg(cod).is_geographic
        chaves = [1, 1, 0, 3, 1024, 0, 1, 2 if geografico else 1, 1025, 0, 1, 1,
                  2048 if geografico else 3072, 0, 1, cod]
        ifd[34735] = tuple(chaves)
        ifd.tagtype[34735] = 3
    if b._nodata is not None:
        ifd[42113] = "%g" % b._nodata
        ifd.tagtype[42113] = 2
    if arr.dtype == np.uint8:
        im = Image.fromarray(arr, mode="L")
    else:
        im = Image.fromarray(np.ascontiguousarray(arr, dtype=np.float32), mode="F")
    im.save(caminho, format="TIFF", tiffinfo=ifd, compression="tiff_adobe_deflate")


def Open(caminho):
    if caminho in _registro:
        return _registro[caminho]
    if not os.path.exists(caminho):
        raise RuntimeError("%s: arquivo não encontrado" % caminho)
    return _ler_tif(caminho)


# ---- Warp -----------------------------------------------------------------------
def _pesos_triangulo(n_dst, n_src, origem_dst, res_dst, origem_src, res_src):
    """Matriz esparsa (n_dst × n_src) do filtro triangular escalado (como o warper bilinear do GDAL ao reduzir)."""
    from scipy import sparse
    escala = res_dst / res_src
    raio = max(escala, 1.0)
    centros = (origem_dst + (np.arange(n_dst) + 0.5) * res_dst - origem_src) / res_src - 0.5  # em índice de src
    linhas, cols, vals = [], [], []
    for i, c in enumerate(centros):
        j0 = int(math.floor(c - raio)) + 1
        j1 = int(math.ceil(c + raio))
        j = np.arange(max(j0, 0), min(j1, n_src - 1) + 1)
        if j.size == 0:
            continue
        w = 1.0 - np.abs(j - c) / raio
        k = w > 0
        linhas.append(np.full(k.sum(), i)); cols.append(j[k]); vals.append(w[k])
    if not linhas:
        return sparse.csr_matrix((n_dst, n_src))
    return sparse.csr_matrix((np.concatenate(vals), (np.concatenate(linhas), np.concatenate(cols))),
                             shape=(n_dst, n_src))


def Warp(destino, origem, **kw):
    """Casos usados pelo plugin: reamostrar para xRes/yRes (bilinear) e reprojetar de graus para UTM."""
    from pyproj import CRS, Transformer
    src = origem
    arr = src._bandas[0]._arr
    nd = src._bandas[0]._nodata
    gt = src._gt
    proj = src._proj
    if kw.get("dstSRS"):
        crs_src = CRS.from_user_input(kw.get("srcSRS") or proj)
        crs_dst = CRS.from_user_input(kw["dstSRS"])
        t = Transformer.from_crs(crs_src, crs_dst, always_xy=True)
        h, w = arr.shape
        xs = gt[0] + (np.array([0, w, 0, w, w / 2]) ) * gt[1]
        ys = gt[3] + (np.array([0, 0, h, h, h / 2])) * gt[5]
        X, Y = t.transform(xs, ys)
        # resolução de saída: tamanho do pixel central no CRS de destino (aprox. do GDAL)
        cx, cy = gt[0] + w / 2 * gt[1], gt[3] + h / 2 * gt[5]
        x1, y1 = t.transform(cx, cy); x2, y2 = t.transform(cx + gt[1], cy)
        res = float(math.hypot(x2 - x1, y2 - y1))
        xmin, xmax, ymax, ymin = min(X), max(X), max(Y), min(Y)
        ncols = int(round((xmax - xmin) / res)); nrows = int(round((ymax - ymin) / res))
        xx = xmin + (np.arange(ncols) + 0.5) * res
        yy = ymax - (np.arange(nrows) + 0.5) * res
        XX, YY = np.meshgrid(xx, yy)
        inv = Transformer.from_crs(crs_dst, crs_src, always_xy=True)
        sx, sy = inv.transform(XX, YY)
        col = (sx - gt[0]) / gt[1] - 0.5
        lin = (sy - gt[3]) / gt[5] - 0.5
        from scipy.ndimage import map_coordinates
        valido = np.ones(arr.shape, dtype=bool) if nd is None else (arr != nd)
        v = map_coordinates(np.where(valido, arr, 0.0), [lin, col], order=1, mode="constant", cval=0.0)
        m = map_coordinates(valido.astype(np.float64), [lin, col], order=1, mode="constant", cval=0.0)
        saida = np.where(m > 0.5, v / np.maximum(m, 1e-9), nd if nd is not None else -9999.0).astype(np.float32)
        ds = Dataset(ncols, nrows, 1, GDT_Float32, destino)
        ds._bandas[0]._arr = saida
        ds._gt = (xmin, res, 0.0, ymax, 0.0, -res)
        ds._proj = crs_dst.to_wkt()
        ds._bandas[0]._nodata = nd if nd is not None else -9999.0
    else:
        xr, yr = float(kw["xRes"]), float(kw["yRes"])
        h, w = arr.shape
        ncols = int(round(w * abs(gt[1]) / xr)); nrows = int(round(h * abs(gt[5]) / yr))
        Wx = _pesos_triangulo(ncols, w, gt[0], xr, gt[0], gt[1])
        Wy = _pesos_triangulo(nrows, h, 0.0, yr, 0.0, abs(gt[5])).tocsr()
        # Em blocos de linhas de saída: o MDT original pode ter dezenas de milhões de pixels e a memória do
        # navegador é limitada, então nada de cópias em float64 do raster inteiro.
        num = np.zeros((nrows, ncols), dtype=np.float64)
        den = np.zeros((nrows, ncols), dtype=np.float64)
        bloco = 32
        for i0 in range(0, nrows, bloco):
            i1 = min(i0 + bloco, nrows)
            sub = Wy[i0:i1]
            cols_usadas = sub.indices
            if cols_usadas.size == 0:
                continue
            r0, r1 = int(cols_usadas.min()), int(cols_usadas.max()) + 1
            fonte = arr[r0:r1]
            v = (fonte != nd) if nd is not None else np.ones(fonte.shape, dtype=bool)
            a0 = np.where(v, fonte, 0.0).astype(np.float32)
            sub = sub[:, r0:r1]
            num[i0:i1] = np.asarray((sub @ a0) @ Wx.T)
            den[i0:i1] = np.asarray((sub @ v.astype(np.float32)) @ Wx.T)
        fora = nd if nd is not None else -9999.0
        total = np.outer(np.asarray(Wy.sum(axis=1)).ravel(), np.asarray(Wx.sum(axis=1)).ravel())
        # como o GDAL, a célula só vale onde ao menos metade do peso do filtro cai em pixels válidos
        saida = np.where(den >= 0.5 * np.maximum(total, 1e-12), num / np.maximum(den, 1e-12), fora).astype(np.float32)
        ds = Dataset(ncols, nrows, 1, GDT_Float32, destino)
        ds._bandas[0]._arr = saida
        ds._gt = (gt[0], xr, 0.0, gt[3], 0.0, -yr)
        ds._proj = proj
        ds._bandas[0]._nodata = nd if nd is not None else -9999.0
    if destino:
        _registro[destino] = ds
    return ds


# ---- Polygonize / ContourGenerate ---------------------------------------------------
def _caixas_por_linha(mask, gt):
    """Une, por valor, as células iguais (conectividade 4) num multipolígono, percorrendo corridas por linha."""
    x0, sx, _, y0, _, sy = gt
    caixas = []
    for r in range(mask.shape[0]):
        linha = mask[r]
        if not linha.any():
            continue
        d = np.diff(np.concatenate(([0], linha.astype(np.int8), [0])))
        ini = np.flatnonzero(d == 1)
        fim = np.flatnonzero(d == -1)
        ya, yb = y0 + r * sy, y0 + (r + 1) * sy
        for a, b in zip(ini, fim):
            caixas.append(sg.box(x0 + a * sx, min(ya, yb), x0 + b * sx, max(ya, yb)))
    return caixas


def Polygonize(banda, mascara, camada, campo, opcoes=None, callback=None):
    arr = banda._arr
    gt = banda._ds._gt
    for v in np.unique(arr):
        if v == 0 and arr.dtype == np.uint8:
            continue  # fundo: o plugin só usa os polígonos DN=1 (evita vetorizar o MDT inteiro)
        caixas = _caixas_por_linha(arr == v, gt)
        if not caixas:
            continue
        uniao = shapely.union_all(caixas)
        partes = list(uniao.geoms) if uniao.geom_type == "MultiPolygon" else [uniao]
        for p in partes:
            f = _ogr.Feature(camada.GetLayerDefn())
            f.SetGeometry(_ogr.Geometry._wrap(p))
            f.SetField(camada.campos[campo].name if campo >= 0 else "DN", int(v))
            camada.CreateFeature(f)
    return 0


def ContourGenerate(banda, intervalo, base, niveis_fixos, usar_nodata, nodata, camada, campo_id, campo_elev):
    import contourpy
    arr = banda._arr.astype(np.float64)
    gt = banda._ds._gt
    h, w = arr.shape
    invalido = ~np.isfinite(arr)
    if usar_nodata:
        invalido |= (arr == nodata)
    if invalido.all():
        return 0
    x = gt[0] + (np.arange(w) + 0.5) * gt[1]
    y = gt[3] + (np.arange(h) + 0.5) * gt[5]
    z = np.ma.array(arr, mask=invalido)
    zmin, zmax = float(z.min()), float(z.max())
    if niveis_fixos:
        niveis = [float(v) for v in niveis_fixos]
    else:
        k0 = int(math.ceil((zmin - base) / intervalo))
        k1 = int(math.floor((zmax - base) / intervalo))
        niveis = [base + k * intervalo for k in range(k0, k1 + 1)]
    cg = contourpy.contour_generator(x, y, z, name="serial", line_type=contourpy.LineType.Separate)
    nome_elev = camada.campos[campo_elev].name if campo_elev >= 0 else "ELEV"
    for nv in niveis:
        for pts in cg.lines(nv):
            if len(pts) < 2:
                continue
            f = _ogr.Feature(camada.GetLayerDefn())
            f.SetGeometry(_ogr.Geometry._wrap(sg.LineString(pts)))
            f.SetField(nome_elev, float(nv))
            camada.CreateFeature(f)
    return 0
