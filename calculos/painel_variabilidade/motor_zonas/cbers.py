# -*- coding: utf-8 -*-
"""CBERS-4 / CBERS-4A como imagem PRELIMINAR (0.30.0).

Fonte: catálogo STAC do INPE (Brazil Data Cube), aberto, sem login. Só 4 bandas (azul, verde, vermelho, NIR): serve para
NDVI e NGRDI, NÃO para NDRE/NDMI (sem red-edge nem SWIR). Os produtos L4-DN são números digitais, sem correção atmosférica:
tudo aqui é relativo ao talhão, igual à preliminar de Landsat/Sentinel-2, e entra sempre sinalizado com "!" e só com o botão.

As funções puras (índices, máscara, escolha de itens) não precisam de rede nem de GDAL; a leitura do raster precisa do GDAL
do QGIS e de rede."""
import json
import urllib.request

import numpy as np

STAC = "https://data.inpe.br/bdc/stac/v1/search"
# coleção -> (rótulo, [azul, verde, vermelho, NIR], tamanho do pixel em m); o MUX (mais fino) vence o WFI na mesma data
COLECOES = (
    ("CB4A-MUX-L4-DN-1", "CBERS-4A MUX", ("BAND5", "BAND6", "BAND7", "BAND8"), 16),
    ("CB4-MUX-L4-SR-1", "CBERS-4 MUX", ("BAND5", "BAND6", "BAND7", "BAND8"), 20),
    ("CB4A-WFI-L4-DN-1", "CBERS-4A WFI", ("BAND13", "BAND14", "BAND15", "BAND16"), 55),
    ("CB4-WFI-L4-SR-1", "CBERS-4 WFI", ("BAND13", "BAND14", "BAND15", "BAND16"), 64),
)
_INFO = {c[0]: c for c in COLECOES}
PREFIXO = "CBERS"


def eh_cbers(sensor):
    return str(sensor or "").upper().startswith(PREFIXO)


def buscar(bbox_ll, ini, fim, timeout=40):
    """Passagens CBERS sobre o bbox (minlon, minlat, maxlon, maxlat) entre as datas ISO ini e fim (inclusive).
    Devolve [{data, sensor, colecao, pixel_m, item}] em ordem de data; uma por (data, sensor), a mais fina primeiro.
    Erro de rede ou coleção ausente vira lista vazia nessa coleção (nunca derruba a análise)."""
    saida = []
    for col, rotulo, _, px in COLECOES:
        corpo = {"collections": [col], "bbox": [float(x) for x in bbox_ll], "limit": 100,
                 "datetime": "%sT00:00:00Z/%sT23:59:59Z" % (ini, fim)}
        try:
            req = urllib.request.Request(STAC, data=json.dumps(corpo).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                feats = json.loads(r.read().decode()).get("features", [])
        except Exception:  # noqa: BLE001
            continue
        for f in feats:
            dia = str(f.get("properties", {}).get("datetime", ""))[:10]
            if dia:
                saida.append({"data": dia, "sensor": rotulo, "colecao": col, "pixel_m": px, "item": f})
    return unicas(saida)


def unicas(passagens):
    """Uma passagem por (data, sensor), em ordem de data (a mais recente por último)."""
    vistas, out = set(), []
    for p in sorted(passagens, key=lambda x: (x["data"], x["pixel_m"])):
        k = (p["data"], p["sensor"])
        if k not in vistas:
            vistas.add(k)
            out.append(p)
    return out


def escolher(passagens, data):
    """A melhor passagem de uma data: a de pixel mais fino. None se não há."""
    c = [p for p in passagens if p["data"] == data]
    return min(c, key=lambda p: p["pixel_m"]) if c else None


def indices(b, g, r, nir):
    """NDVI e NGRDI a partir dos números digitais (razões, sem calibração absoluta)."""
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = (nir - r) / (nir + r)
        ngrdi = (g - r) / (g + r)
    return ndvi.astype(np.float32), ngrdi.astype(np.float32)


def _robusto(x):
    x = x[np.isfinite(x)]
    if not x.size:
        return np.nan, np.nan
    m = float(np.median(x))
    return m, 1.4826 * float(np.median(np.abs(x - m)))


def mascara_nuvem(b, g, r, nir, mask, k=3.5):
    """Máscara RELATIVA ao talhão (os DN não têm refletância absoluta): nuvem = brilho muito acima do típico do talhão;
    aerossol/névoa = azul/vermelho muito acima do típico com brilho acima da mediana. Heurística: confira no RGB.
    Devolve (ruim bool, razão azul/vermelho)."""
    with np.errstate(divide="ignore", invalid="ignore"):
        brilho = (b + g + r) / 3.0
        razao = b / r
    ok = mask & np.isfinite(brilho) & np.isfinite(razao) & (brilho > 0)
    m_b, s_b = _robusto(np.where(ok, brilho, np.nan))
    m_r, s_r = _robusto(np.where(ok, razao, np.nan))
    if not np.isfinite(m_b):
        return np.zeros(b.shape, bool), razao.astype(np.float32)
    s_b = max(s_b, 0.03 * m_b)
    s_r = max(s_r, 0.03 * m_r)
    nuvem = brilho > m_b + k * s_b
    nevoa = (razao > m_r + k * s_r) & (brilho > m_b)
    return ((nuvem | nevoa) & ok), razao.astype(np.float32)


def para_exibir(b, g, r, mask):
    """Bandas em 0..1 só para o RGB de conferência (corte em P2-P98 do talhão; não é refletância)."""
    out = []
    for x in (b, g, r):
        v = x[mask & np.isfinite(x)]
        if v.size < 10:
            out.append(np.full(x.shape, np.nan, np.float32))
            continue
        lo, hi = np.percentile(v, [2, 98])
        out.append(np.clip((x - lo) / max(hi - lo, 1e-9), 0, 1).astype(np.float32))
    return out


def montar(b, g, r, nir, mask, dia, rotulo, pixel_m):
    """Dicionário no mesmo formato da preliminar do Earth Engine (GLI = NGRDI), com NDVI e o controle de nuvem/aerossol."""
    ruim, razao = mascara_nuvem(b, g, r, nir, mask)
    ndvi, ngrdi = indices(b, g, r, nir)
    bom = np.isfinite(ngrdi) & ~ruim
    nan = np.full(b.shape, np.nan, np.float32)
    rb, rg, rr = para_exibir(b, g, r, mask)
    ndvi = np.where(bom, ndvi, np.nan).astype(np.float32)
    ngrdi = np.where(bom, ngrdi, np.nan).astype(np.float32)
    n_tot = max(int(mask.sum()), 1)
    return {"GLI": ngrdi, "R": np.where(bom, rr, np.nan), "G": np.where(bom, rg, np.nan), "B": np.where(bom, rb, np.nan),
            "NDMI": nan, "NDVI": ndvi, "NDRE": nan.copy(),
            "DIA": np.full(b.shape, float(dia), np.float32), "fonte": rotulo, "pixel_m": pixel_m,
            "nuvem": ruim, "razao_br": razao, "pct_nuvem": round(100.0 * int((ruim & mask).sum()) / n_tot, 1),
            "rgb_bruto": (rb, rg, rr)}


def ler_cena(passagem, gt, wkt, shape, mask):
    """Lê as 4 bandas da passagem na grade do talhão (GDAL + /vsicurl). Precisa de rede. Devolve o dicionário de montar()
    ou None se quase nada do talhão está dentro da cena."""
    import datetime as dt
    from osgeo import gdal
    gdal.UseExceptions()
    gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    gdal.SetConfigOption("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif,.tiff")
    _, rotulo, bandas, px = _INFO[passagem["colecao"]][0:4]
    h, w = shape
    xmin, ymax = gt[0], gt[3]
    xmax, ymin = xmin + gt[1] * w, ymax + gt[5] * h
    arrs = []
    for nome in bandas:
        href = passagem["item"]["assets"][nome]["href"]
        ds = gdal.Warp("", "/vsicurl/" + href, format="MEM", outputBounds=(xmin, ymin, xmax, ymax), width=w, height=h,
                       dstSRS=wkt, resampleAlg="bilinear", outputType=gdal.GDT_Float32, srcNodata=0, dstNodata=np.nan)
        arrs.append(ds.GetRasterBand(1).ReadAsArray().astype(np.float32))
        ds = None
    b, g, r, nir = arrs
    if int((np.isfinite(r) & np.isfinite(nir) & mask).sum()) < 0.05 * max(int(mask.sum()), 1):
        return None
    dia = (dt.date.fromisoformat(passagem["data"]) - dt.date(1970, 1, 1)).days
    return montar(b, g, r, nir, mask, dia, passagem["sensor"], px)
