# -*- coding: utf-8 -*-
"""Medidas no Earth Engine. Só Sentinel-2 (mesmo sensor para todos), 20 m.
NDVI é medido só para comparação, nos mesmos pixels do NDRE e do NDMI.
A regra de nuvem, sombra e pixels é a mesma das zonas (motor_zonas/mascara.py). O filtro de estradas
é só das zonas. Cálculos salvos antes da regra 2 continuam sendo conferidos com a máscara antiga."""
import datetime as dt
import os
import tempfile
import urllib.request

from .core import analise, vazias
from .motor_zonas import gee_source, mascara

ESCALA = 20
CS_COLECAO = "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"


def iniciar(projeto):
    try:
        import ee
    except ImportError:
        raise RuntimeError("A biblioteca 'earthengine-api' não está instalada no Python deste QGIS.")
    try:
        ee.Initialize(project=projeto)
    except Exception as e:
        raise RuntimeError("Falha ao iniciar o Earth Engine (projeto %s): %s" % (projeto, e))
    return ee


def embedding_disponivel(ee, geojson, ano):
    """Mesmo critério das zonas: há embedding anual cobrindo o talhão neste ano?"""
    col = (ee.ImageCollection("GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL")
           .filterBounds(ee.Geometry(geojson))
           .filterDate("%d-01-01" % ano, "%d-01-01" % (ano + 1)))
    return int(col.size().getInfo() or 0) > 0


def utm(lon, lat):
    return "EPSG:%d" % ((32700 if lat < 0 else 32600) + int((lon + 180) // 6) + 1)


def _regiao(ee, geojson, borda):
    g = ee.Geometry(geojson)
    dentro = g.buffer(-borda, 1)
    # talhão estreito: se a borda tirar mais de 80%, não corta
    return ee.Geometry(ee.Algorithms.If(dentro.area(1).lt(g.area(1).multiply(0.2)), g, dentro))


def filtros_nuvem(p):
    """(probabilidade máxima, filtros) da regra única; None = cálculo salvo com a regra antiga do painel."""
    if p.get("regra_nuvem", 1) < 2:
        return None
    return int(p["cloud_prob"]), {"cs_min": p["cs_min"], "fisico": p["nuvem_ndvi"] > 0,
                                  "ndvi": p["nuvem_ndvi"], "ndmi": p["nuvem_ndmi"]}


def _ruim_antigo(ee, img, cs_min):
    """Máscara da versão 0.6.0, sem mudança: só para conferir cálculos salvos com ela."""
    scl = img.select("SCL")
    ruim = scl.remap([0, 1, 3, 8, 9, 10, 11], [1, 1, 1, 1, 1, 1, 1], 0)
    prob = ee.Image(img.get("nuvem")).select("probability")
    ruim = ruim.Or(prob.gt(40))
    if cs_min:
        # sem nota para a imagem: o filtro não atua (a medida registra isso em cs_med vazio)
        cs = img.select("cs_cdf")
        ruim = ruim.Or(cs.unmask(1, False).lt(cs_min))
    return ruim.focal_max(20, "circle", "meters")


def _colecao(ee, regiao, inicio, corte, regras=None):
    """regras: os ajustes salvos com o cálculo (None = os padrões atuais)."""
    regras = analise.PADRAO if regras is None else regras
    cs_min = regras.get("cs_min", 0)
    nova = filtros_nuvem(regras)
    fim = (corte + dt.timedelta(days=1)).isoformat()  # nunca depois da data de corte
    sr = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(regiao).filterDate(inicio.isoformat(), fim)
    if cs_min:
        sr = sr.linkCollection(ee.ImageCollection(CS_COLECAO), ["cs_cdf"])
    nuvem = ee.ImageCollection("COPERNICUS/S2_CLOUD_PROBABILITY").filterBounds(regiao).filterDate(inicio.isoformat(), fim)
    junto = ee.Join.saveFirst("nuvem").apply(sr, nuvem, ee.Filter.equals(leftField="system:index", rightField="system:index"))

    def preparar(img):
        img = ee.Image(img)
        if nova is None:
            ruim = _ruim_antigo(ee, img, cs_min)
        else:
            prob = ee.Image(img.get("nuvem")).select("probability")
            ruim = mascara.ruim_s2(ee, img, prob, nova[0], nova[1])
        r = img.select(["B4", "B8"]).divide(10000)
        evi2 = r.expression("2.5*(n-r)/(n+2.4*r+1)", {"n": r.select("B8"), "r": r.select("B4")}).rename("EVI2")
        saida = (img.normalizedDifference(["B8A", "B5"]).rename("NDRE")
                 .addBands(img.normalizedDifference(["B8A", "B11"]).rename("NDMI")).addBands(evi2))
        comum = saida.mask().reduce(ee.Reducer.min()).And(ruim.Not())
        # NDVI entra depois da máscara comum: não muda quais pixels valem para NDRE e NDMI
        ndvi = img.normalizedDifference(["B8", "B4"]).rename("NDVI").updateMask(comum)
        pronto = saida.updateMask(comum).addBands(ndvi)
        if cs_min:
            pronto = pronto.addBands(img.select("cs_cdf").rename("CS"))  # nota no talhão inteiro, só para informar
        return pronto.copyProperties(img, ["system:time_start"])

    return ee.ImageCollection(junto).map(preparar)


def medir_talhao(ee, geojson, ponto, inicio, corte, borda=20, regras=None):
    """Lista de cenas com percentis por data, para um talhão."""
    regiao = _regiao(ee, geojson, borda)
    regras = analise.PADRAO if regras is None else regras
    cs_min = regras.get("cs_min", 0)
    col = _colecao(ee, regiao, inicio, corte, regras)
    crs = utm(*ponto)
    datas = col.aggregate_array("system:time_start").map(lambda t: ee.Date(t).format("YYYY-MM-dd")).distinct()
    total = ee.Image.constant(1).rename("t").reduceRegion(
        ee.Reducer.count(), regiao, crs=crs, scale=ESCALA, maxPixels=1e8).get("t")
    redutor = ee.Reducer.percentile([10, 50, 90]).combine(ee.Reducer.count(), sharedInputs=True)

    def por_data(d):
        dia = ee.Date(d)
        img = col.filterDate(dia, dia.advance(1, "day")).mosaic()
        est = img.reduceRegion(redutor, regiao, crs=crs, scale=ESCALA, maxPixels=1e8)
        return ee.Feature(None, est).set("data", d).set("total", total)

    info = ee.FeatureCollection(datas.map(por_data)).getInfo()
    saida = []
    for f in info.get("features", []):
        v = f["properties"]
        n = v.get("NDRE_count") or 0
        if not v.get("total"):
            continue
        if not n:   # imagem existe, mas 100% com nuvem/sombra: guarda como vazia para a Ficha explicar
            saida.append(vazias.cena_vazia(v["data"]))
            continue
        m = {"data": v["data"], "n_pix": int(n), "pct_obs": round(min(100.0, 100.0 * n / v["total"]), 1)}
        for banda, nome in (("NDRE", "ndre"), ("NDMI", "ndmi"), ("NDVI", "ndvi")):
            for p, suf in ((10, "p10"), (50, "med"), (90, "p90")):
                m["%s_%s" % (nome, suf)] = _r(v.get("%s_p%d" % (banda, p)))
        m["evi2_med"] = _r(v.get("EVI2_p50"))
        if cs_min:
            m["cs_med"] = _r(v.get("CS_p50"))
        saida.append(m)
    return sorted(saida, key=lambda x: x["data"])


def medir_landsat(ee, geojson, ponto, inicio, corte, borda=20, regras=None):
    """Parte 4: Landsat 8/9 (HLS L30, 30 m), uma medida por data, no mesmo formato de medir_talhao. Só NDMI e NDVI
    (o Landsat não tem NDRE: os campos ndre_* ficam vazios). Máscara Fmask com margem de 30 m e valores impossíveis,
    como nas zonas (gee_source._hls_prepared). Sem ajuste ao Sentinel-2: ele é feito em core/satelites."""
    regiao = _regiao(ee, geojson, borda)
    regras = analise.PADRAO if regras is None else regras
    crs = utm(*ponto)
    fim = (corte + dt.timedelta(days=1)).isoformat()
    filtros = {"cs_min": 0, "fisico": regras["nuvem_ndvi"] > 0, "ndvi": regras["nuvem_ndvi"], "ndmi": regras["nuvem_ndmi"]}
    col = gee_source._hls_prepared(ee, regiao, inicio.isoformat(), fim, filtros)
    com_valor = col.map(lambda i: ee.Image(i).updateMask(ee.Image(i).select("VALID")).select(["NDMI", "NDVI"])
                        .copyProperties(i, ["system:time_start"]))
    datas = col.aggregate_array("system:time_start").map(lambda t: ee.Date(t).format("YYYY-MM-dd")).distinct()
    total = ee.Image.constant(1).rename("t").reduceRegion(
        ee.Reducer.count(), regiao, crs=crs, scale=30, maxPixels=1e8).get("t")
    redutor = ee.Reducer.percentile([10, 50, 90]).combine(ee.Reducer.count(), sharedInputs=True)

    def por_data(d):
        dia = ee.Date(d)
        img = com_valor.filterDate(dia, dia.advance(1, "day")).mosaic()
        est = img.reduceRegion(redutor, regiao, crs=crs, scale=30, maxPixels=1e8)
        return ee.Feature(None, est).set("data", d).set("total", total)

    info = ee.FeatureCollection(datas.map(por_data)).getInfo()
    saida = []
    for f in info.get("features", []):
        v = f["properties"]
        n = v.get("NDMI_count") or 0
        if not v.get("total"):
            continue
        if not n:
            saida.append(vazias.cena_vazia(v["data"], sensor="L8/9"))
            continue
        m = {"data": v["data"], "sensor": "L8/9", "n_pix": int(n),
             "pct_obs": round(min(100.0, 100.0 * n / v["total"]), 1)}
        for banda, nome in (("NDMI", "ndmi"), ("NDVI", "ndvi")):
            for pc, suf in ((10, "p10"), (50, "med"), (90, "p90")):
                m["%s_%s" % (nome, suf)] = _r(v.get("%s_p%d" % (banda, pc)))
        for suf in ("p10", "med", "p90"):
            m["ndre_" + suf] = None
        saida.append(m)
    return sorted(saida, key=lambda x: x["data"])


# Landsat 9 não tem versão RT (o Earth Engine recusa LC09 T1_RT_TOA); o T1_TOA dele sai em horas. LC08 T1_TOA cobre o que já saiu do RT.
RT_COLECOES = ("LANDSAT/LC08/C02/T1_RT_TOA", "LANDSAT/LC08/C02/T1_TOA", "LANDSAT/LC09/C02/T1_TOA")


def medir_landsat_rt(ee, geojson, ponto, inicio, corte, borda=20):
    """0.27.4: cenas PRELIMINARES do Landsat 8/9 em tempo real (TOA, sem correção atmosférica), uma por data, só com o
    índice de vegetação de RGB (NGRDI = (G-R)/(G+R); até 0.29.0 era o GLI, que no 1003 contrariava o mapa tratado). A busca inclui o dia do corte. Máscara de nuvem/sombra/cirro pelo
    QA_PIXEL (bits 1 a 5). Quem decide se a cena vale é core.preliminar.efetivas (some quando o HLS publica a data)."""
    from .core import preliminar
    regiao = _regiao(ee, geojson, borda)
    crs = utm(*ponto)
    fim = (corte + dt.timedelta(days=1)).isoformat()      # fim exclusivo: o dia do corte entra
    juntas = None
    for nome in RT_COLECOES:
        c = ee.ImageCollection(nome).filterBounds(regiao).filterDate(inicio.isoformat(), fim)
        try:
            c.size().getInfo()        # coleção que o Earth Engine recusa não derruba as outras
        except Exception:
            continue
        juntas = c if juntas is None else juntas.merge(c)
    if juntas is None:
        raise RuntimeError("nenhuma coleção Landsat TOA disponível no Earth Engine")

    def prep(img):
        img = ee.Image(img)
        qa = img.select("QA_PIXEL")
        ruim = qa.bitwiseAnd(62).neq(0).focalMax(radius=30, kernelType="circle", units="meters")
        b, g, r = img.select("B2"), img.select("B3"), img.select("B4")
        gli = g.subtract(r).divide(g.add(r)).rename("GLI")   # NGRDI = (G-R)/(G+R); o canal continua chamado GLI por dentro
        return gli.updateMask(ruim.Not()).copyProperties(img, ["system:time_start"])

    col = juntas.map(prep)
    datas = juntas.aggregate_array("system:time_start").map(lambda t: ee.Date(t).format("YYYY-MM-dd")).distinct()
    total = ee.Image.constant(1).rename("t").reduceRegion(
        ee.Reducer.count(), regiao, crs=crs, scale=30, maxPixels=1e8).get("t")
    redutor = ee.Reducer.percentile([10, 50, 90]).combine(ee.Reducer.count(), sharedInputs=True)

    def por_data(d):
        dia = ee.Date(d)
        img = col.filterDate(dia, dia.advance(1, "day")).mosaic()
        est = img.reduceRegion(redutor, regiao, crs=crs, scale=30, maxPixels=1e8)
        return ee.Feature(None, est).set("data", d).set("total", total)

    info = ee.FeatureCollection(datas.map(por_data)).getInfo()
    saida = []
    for f in info.get("features", []):
        v = f["properties"]
        c = preliminar.estatisticas(v, v.get("total"))
        if c:
            saida.append(c)
    return sorted(saida, key=lambda x: x["data"])


def medir_s2_prelim(ee, geojson, ponto, inicio, corte, borda=20):
    """0.28.0: cenas PRELIMINARES do Sentinel-2 L1C (TOA, ainda sem a versão L2A tratada), uma por data, só com o índice de RGB (NGRDI).
    Máscara de nuvem/cirro pelo QA60. Quem decide se a cena vale é core.preliminar.efetivas (some quando há L2A na data)."""
    from .core import preliminar
    regiao = _regiao(ee, geojson, borda)
    crs = utm(*ponto)
    fim = (corte + dt.timedelta(days=1)).isoformat()      # fim exclusivo: o dia do corte entra
    juntas = (ee.ImageCollection("COPERNICUS/S2_HARMONIZED").filterBounds(regiao).filterDate(inicio.isoformat(), fim)
              .linkCollection(ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"), ["cs_cdf"]))

    def prep(img):
        img = ee.Image(img)
        qa = img.select("QA60")
        b, g, r = img.select("B2").divide(10000), img.select("B3").divide(10000), img.select("B4").divide(10000)
        # QA60 sozinho deixa nuvem passar (índice ~0 parecia lavoura adiantada): soma Cloud Score+ e azul alto demais
        ruim = (qa.bitwiseAnd(1 << 10).neq(0).Or(qa.bitwiseAnd(1 << 11).neq(0)).Or(img.select("cs_cdf").lt(0.6))
                .Or(b.gt(0.2)).focalMax(radius=30, kernelType="circle", units="meters"))
        gli = g.subtract(r).divide(g.add(r)).rename("GLI")   # NGRDI = (G-R)/(G+R); o canal continua chamado GLI por dentro
        return gli.updateMask(ruim.Not()).copyProperties(img, ["system:time_start"])

    col = juntas.map(prep)
    datas = juntas.aggregate_array("system:time_start").map(lambda t: ee.Date(t).format("YYYY-MM-dd")).distinct()
    total = ee.Image.constant(1).rename("t").reduceRegion(
        ee.Reducer.count(), regiao, crs=crs, scale=10, maxPixels=1e8).get("t")
    redutor = ee.Reducer.percentile([10, 50, 90]).combine(ee.Reducer.count(), sharedInputs=True)

    def por_data(d):
        dia = ee.Date(d)
        img = col.filterDate(dia, dia.advance(1, "day")).mosaic()
        est = img.reduceRegion(redutor, regiao, crs=crs, scale=10, maxPixels=1e8)
        return ee.Feature(None, est).set("data", d).set("total", total)

    info = ee.FeatureCollection(datas.map(por_data)).getInfo()
    saida = []
    for f in info.get("features", []):
        v = f["properties"]
        c = preliminar.estatisticas(v, v.get("total"), sensor=preliminar.SENSOR_S2)
        if c:
            saida.append(c)
    return sorted(saida, key=lambda x: x["data"])


def _r(v):
    return None if v is None else round(v, 4)


def temperatura_era5(ee, ponto, inicio, corte):
    """{date: (tmin, tmax)} em °C, ERA5-Land diário (célula de ~11 km)."""
    col = (ee.ImageCollection("ECMWF/ERA5_LAND/DAILY_AGGR")
           .filterDate(inicio.isoformat(), (corte + dt.timedelta(days=1)).isoformat())
           .select(["temperature_2m_min", "temperature_2m_max"]))
    linhas = col.getRegion(ee.Geometry.Point(list(ponto)), 11132).getInfo()
    cab = linhas[0]
    it, imin, imax = cab.index("time"), cab.index("temperature_2m_min"), cab.index("temperature_2m_max")
    saida = {}
    for r in linhas[1:]:
        if r[imin] is None or r[imax] is None:
            continue
        d = dt.datetime.fromtimestamp(r[it] / 1000.0, dt.timezone.utc).date()
        saida[d] = (round(r[imin] - 273.15, 2), round(r[imax] - 273.15, 2))
    return saida


def hidrico_era5(ee, ponto, inicio, fim):
    """{date: (chuva mm, radiação MJ/m²)} do ERA5-Land diário (célula de ~11 km), de inicio a fim. Não testado no
    Earth Engine real: confira no primeiro uso (core.clima_ext.era5 faz as contas)."""
    from .core import clima_ext
    col = (ee.ImageCollection("ECMWF/ERA5_LAND/DAILY_AGGR")
           .filterDate(inicio.isoformat(), (fim + dt.timedelta(days=1)).isoformat())
           .select(["total_precipitation_sum", "surface_solar_radiation_downwards_sum"]))
    linhas = col.getRegion(ee.Geometry.Point(list(ponto)), 11132).getInfo()
    return clima_ext.era5(linhas[0], linhas[1:])


def previsao_gfs(ee, ponto):
    """{date: (tmin, tmax, chuva mm, radiação MJ/m²)} da última rodada do GFS (NOAA/GFS0P25) para os próximos dias.
    Não testado no Earth Engine real. A rodada mais nova é a da imagem de maior system:time_start; chuva e
    radiação seguem a descrição do catálogo (core.clima_ext.gfs)."""
    from .core import clima_ext
    base = ee.ImageCollection("NOAA/GFS0P25")
    criacao = base.sort("system:time_start", False).first().get("creation_time").getInfo()
    ms = criacao if criacao > 1e11 else criacao * 1000.0           # segundos ou milissegundos
    rodada = (base.filter(ee.Filter.eq("creation_time", criacao)).filter(ee.Filter.gt("forecast_hours", 0))
              .filter(ee.Filter.lte("forecast_hours", 24 * clima_ext.HORIZONTE_PREVISAO))
              .select(["temperature_2m_above_ground", "total_precipitation_surface", "downward_shortwave_radiation_flux"]))
    ponto_ee = ee.Geometry.Point(list(ponto))

    def passo(im):
        v = im.reduceRegion(ee.Reducer.mean(), ponto_ee, 27830)
        return ee.Feature(None, {"F": im.get("forecast_hours"), "temp": v.get("temperature_2m_above_ground"),
                                 "chuva": v.get("total_precipitation_surface"), "rad": v.get("downward_shortwave_radiation_flux")})
    passos = [f["properties"] for f in rodada.map(passo).getInfo()["features"]]
    return clima_ext.gfs(dt.datetime.fromtimestamp(ms / 1000.0, dt.timezone.utc).replace(tzinfo=None), passos)


def baixar_indices(ee, geojson, ponto, data, borda=20, regras=None):
    """GeoTIFF cru da data salva: NDRE, NDMI e VALIDO (1 = pixel usado).
    Passar por conferencia.preparar_tif antes de usar."""
    regiao = _regiao(ee, geojson, borda)
    dia = dt.date.fromisoformat(data)
    img = _colecao(ee, regiao, dia, dia, regras).mosaic().select(["NDRE", "NDMI"]).toFloat()
    recorte = img.clip(regiao)
    valido = recorte.mask().reduce(ee.Reducer.min()).gt(0).rename("VALIDO")
    # sameFootprint=False: sem isso o preenchimento não alcança a área fora do recorte,
    # que chega no GeoTIFF como 0. A banda VALIDO garante a exclusão mesmo assim.
    saida = recorte.unmask(-9999, False).addBands(valido.unmask(0, False)).toFloat()
    url = saida.getDownloadURL(
        {"format": "GEO_TIFF", "region": regiao.bounds(1), "scale": ESCALA, "crs": utm(*ponto)})
    destino = os.path.join(tempfile.mkdtemp(prefix="pv_"), "indices_%s.tif" % data)
    urllib.request.urlretrieve(url, destino)
    return destino


def _rotulo(data):
    return data.replace("-", "")


def baixar_pixels(ee, geojson, ponto, datas, borda=20, regras=None):
    """Um GeoTIFF por talhão com NDRE, NDMI e VALIDO de cada data (mesma máscara de nuvem dos números) e a banda AREA
    (1 = dentro da área de cálculo, sem a borda). Serve à composição de imagens (core.composicao). Ler com ler_pixels."""
    regiao = _regiao(ee, geojson, borda)
    datas = sorted(datas)
    ini, fim = dt.date.fromisoformat(datas[0]), dt.date.fromisoformat(datas[-1])
    col = _colecao(ee, regiao, ini, fim, regras)
    bandas = []
    for d in datas:
        dia = ee.Date(d)
        img = col.filterDate(dia, dia.advance(1, "day")).mosaic().select(["NDRE", "NDMI"]).toFloat().clip(regiao)
        valido = img.mask().reduce(ee.Reducer.min()).gt(0)
        r = _rotulo(d)
        bandas.append(img.unmask(-9999, False).rename(["NDRE_" + r, "NDMI_" + r]))
        bandas.append(valido.unmask(0, False).rename("V_" + r))
    area = ee.Image.constant(1).clip(regiao).unmask(0, False).rename("AREA")
    saida = ee.Image.cat(bandas + [area]).toFloat()
    url = saida.getDownloadURL({"format": "GEO_TIFF", "region": regiao.bounds(1), "scale": ESCALA, "crs": utm(*ponto)})
    destino = os.path.join(tempfile.mkdtemp(prefix="pv_"), "pixels.tif")
    urllib.request.urlretrieve(url, destino)
    return destino, datas


def ler_pixels(caminho, datas):
    """(máscara, [{'data','ndre','ndmi','valido'}]) a partir do GeoTIFF de baixar_pixels (3 bandas por data + AREA)."""
    import numpy as np
    from osgeo import gdal
    ds = gdal.Open(caminho)
    if ds is None or ds.RasterCount != 3 * len(datas) + 1:
        raise ValueError("GeoTIFF de pixels com %s bandas; esperado %d." % (ds.RasterCount if ds else "0", 3 * len(datas) + 1))
    le = lambda i: ds.GetRasterBand(i).ReadAsArray().astype("float64")
    mask = le(ds.RasterCount) > 0.5
    imagens = []
    for k, d in enumerate(datas):
        a, b, v = le(3 * k + 1), le(3 * k + 2), le(3 * k + 3)
        valido = (v > 0.5) & mask & np.isfinite(a) & np.isfinite(b) & (a >= -1) & (a <= 1) & (b >= -1) & (b <= 1)
        imagens.append({"data": d, "ndre": np.where(valido, a, np.nan), "ndmi": np.where(valido, b, np.nan),
                        "valido": valido})
    ds = None
    return mask, imagens
