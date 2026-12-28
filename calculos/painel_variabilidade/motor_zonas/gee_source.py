# -*- coding: utf-8 -*-
"""Acesso ao Google Earth Engine: baixa, por talhão, os insumos do motor.

Por talhão gera dois GeoTIFF na MESMA grade (UTM, 10 m):
  <id>_optico.tif : NDRE, NDMI, VALID      (cena de referência, dia único)
  <id>_radar.tif  : RVI_PEAK, RVI_RECENT, RVI_PRIOR
e um <id>_meta.json com datas, órbita, nº de imagens e avisos.

Requer `earthengine-api` e um projeto Cloud registrado no Earth Engine.
Sem dados fora do polígono: o recorte aplica clip + unmask(NODATA).
"""
import io
import json
import os
import urllib.request
import zipfile

from . import mascara
from . import selection as sel

NODATA = -9999.0
S2_SR = "COPERNICUS/S2_SR_HARMONIZED"
S2_CP = "COPERNICUS/S2_CLOUD_PROBABILITY"
S1_GRD = "COPERNICUS/S1_GRD"
HLS_L30 = "NASA/HLS/HLSL30/v002"      # Landsat 8/9 harmonizado ao Sentinel-2, 30 m
PRELIM_BANDS = ["GLI", "R", "G", "B", "NDMI", "NDVI", "NDRE", "DIA", "INSIDE"]
L8_RT = ("LANDSAT/LC08/C02/T1_RT_TOA", "LANDSAT/LC08/C02/T1_TOA", "LANDSAT/LC09/C02/T1_TOA")
S2_L1C = "COPERNICUS/S2_HARMONIZED"
OPT_BANDS = ["NDRE", "NDMI", "VALID", "INSIDE"]
NDVI_BANDS = ["NDVI", "INSIDE"]                     # só informativo
RGB_BANDS = ["R", "G", "B", "SRC"]
RAD_BANDS = ["RVI_PEAK", "RVI_RECENT", "RVI_PRIOR", "VH_REC", "CR_REC", "VH_PRI", "INSIDE"]
EMB_COL = "GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL"    # AlphaEarth: 64 bandas, anual, 10 m
EMB_BANDS = ["A%02d" % i for i in range(64)]
CS_COLECAO = "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"
SHADOW_NIR, CS_MIN = mascara.SHADOW_NIR, mascara.CS_MIN
NUVEM_NDVI, NUVEM_NDMI = mascara.NUVEM_NDVI, mascara.NUVEM_NDMI
FILTROS_PADRAO = {"cs_min": CS_MIN, "fisico": True}
MAX_BYTES = 40 * 1024 * 1024      # limite de ~48 MB por download do EE


class GeeError(Exception):
    pass


def init_ee(project):
    try:
        import ee
    except ImportError:
        raise GeeError("Biblioteca 'earthengine-api' não instalada no Python do QGIS. "
                       "No console Python do QGIS: import subprocess, sys; "
                       "subprocess.check_call([sys.executable,'-m','pip','install','earthengine-api'])")
    try:
        ee.Initialize(project=project) if project else ee.Initialize()
    except Exception as e:  # noqa: BLE001
        raise GeeError("Não foi possível iniciar o Earth Engine (%s). Autentique pelo plugin "
                       "'Google Earth Engine' (Plugins > Google Earth Engine > Sign-In) ou rode "
                       "ee.Authenticate() no console Python e informe um projeto Cloud válido." % e)
    return ee


def _strip_z(coords):
    if isinstance(coords, (list, tuple)) and coords and isinstance(coords[0], (int, float)):
        return list(coords[:2])
    return [_strip_z(c) for c in coords]


def geojson_2d(gj):
    """GeoJSON (dict) -> mesma geometria sem Z."""
    return {"type": gj["type"], "coordinates": _strip_z(gj["coordinates"])}


# ----------------------------------------------------------------------------
# óptico
# ----------------------------------------------------------------------------
def _s2_prepared(ee, geom, start, end_excl, cloud_prob_max, filtros=None):
    filtros = filtros or FILTROS_PADRAO
    cs_min = filtros["cs_min"]
    col = ee.ImageCollection(S2_SR).filterBounds(geom).filterDate(start, end_excl)
    if cs_min:
        col = col.linkCollection(ee.ImageCollection(CS_COLECAO), ["cs_cdf"])
    cp = ee.ImageCollection(S2_CP).filterBounds(geom).filterDate(start, end_excl)
    joined = ee.ImageCollection(ee.Join.saveFirst("cp").apply(
        primary=col, secondary=cp,
        condition=ee.Filter.equals(leftField="system:index", rightField="system:index")))

    def prep(img):
        cpi = ee.Image(ee.Algorithms.If(
            ee.Algorithms.IsEqual(img.get("cp"), None),
            ee.Image.constant(0).rename("probability"),
            ee.Image(img.get("cp")).select("probability")))
        bad = mascara.ruim_s2(ee, img, cpi, cloud_prob_max, filtros)
        # NDVI não entra em escore nem em zonas; serve de informação e para o filtro de valores impossíveis
        ndvi = mascara.ndvi_s2(img)
        b8a = img.select("B8A").divide(10000)
        b5 = img.select("B5").divide(10000)
        ndre = b8a.subtract(b5).divide(b8a.add(b5)).rename("NDRE")
        ndmi = mascara.ndmi_s2(img)
        valid = bad.Not().rename("VALID")
        return (ee.Image.cat([ndre, ndmi, valid, ndvi])
                .set("system:time_start", img.get("system:time_start")))

    return joined.map(prep)


def _hls_prepared(ee, geom, start, end_excl, filtros=None):
    """Landsat 8/9 (HLS L30, 30 m): NDMI = (NIR - SWIR1)/(NIR + SWIR1) = (B5 - B6)/(B5 + B6).
    Não há borda do vermelho no Landsat: NDRE vai como nodata e o motor usa só NDMI.
    O ruído de reamostragem/radiometria entre sensores é tratado pela calibração
    relativa (mapeamento de quantis) no motor, não aqui."""
    col = ee.ImageCollection(HLS_L30).filterBounds(geom).filterDate(start, end_excl)

    def prep(img):
        fm = img.select("Fmask")                       # máscara: vizinho mais próximo
        # bits 0-4: cirro, nuvem, adjacente a nuvem/sombra, sombra, neve/gelo
        bad = fm.bitwiseAnd(31).neq(0).focalMax(radius=30, kernelType="circle", units="meters")
        px = img.select(["B5", "B6"]).resample("bilinear")   # 30 m -> 10 m suave
        ndmi = px.normalizedDifference(["B5", "B6"]).rename("NDMI")
        ndre = ee.Image.constant(NODATA).toFloat().rename("NDRE")
        ndvi = (img.select(["B5", "B4"]).resample("bilinear")      # não entra em escore nem zonas
                .normalizedDifference(["B5", "B4"]).rename("NDVI"))
        f = filtros or FILTROS_PADRAO
        if f["fisico"]:
            bad = bad.Or(ndvi.lt(f.get("ndvi", NUVEM_NDVI)).And(ndmi.gt(f.get("ndmi", NUVEM_NDMI)))
                         .focalMax(radius=30, kernelType="circle", units="meters"))
        valid = bad.Not().rename("VALID")
        return (ee.Image.cat([ndre, ndmi, valid, ndvi])
                .set("system:time_start", img.get("system:time_start")))

    return col.map(prep)


def _day_candidates(ee, prepared, geom, label, log, start=None, end=None):
    """[{'date','frac','sensor'}] de uma coleção preparada (fração limpa do talhão por dia)."""
    times = prepared.aggregate_array("system:time_start").getInfo() or []
    out = []
    for d in sorted({sel.day_str(t) for t in times}):
        day = prepared.filterDate(d, sel.next_day(d)).mosaic()
        frac = day.select("VALID").unmask(0).reduceRegion(
            reducer=ee.Reducer.mean(), geometry=geom, scale=20,
            maxPixels=int(1e9), bestEffort=True).get("VALID").getInfo()
        rec = {"date": d, "frac": None if frac is None else float(frac), "sensor": label}
        off = 0 if start is None else sel.day_offset(d, start, end)
        if off:
            rec["offset"] = off
        out.append(rec)
        log("  %s %s: %.0f%% limpo%s" % (label, d, 100 * (frac or 0),
                                         "" if not off else " (%+d d da faixa)" % off))
    return out


def _cand_meta(c):
    d = {"date": c["date"], "frac": c["frac"]}
    if c.get("offset"):
        d["offset"] = c["offset"]
    return d


def pick_optical(ee, geom, start, end, cloud_prob_max, min_frac, log=print, use_landsat=False,
                 buf_before=0, buf_after=0, filtros=None):
    """Devolve (imagem EE 3 bandas | None, meta).

    A busca usa a faixa [start, end] ampliada por buf_before/buf_after dias. Cenas dentro da
    faixa têm prioridade; as da margem só entram se nenhuma dentro atinge min_frac."""
    s_ext, e_ext = sel.expand_window(start, end, buf_before, buf_after)
    end_excl = sel.next_day(e_ext)
    prep_s2 = _s2_prepared(ee, geom, s_ext, end_excl, cloud_prob_max, filtros=filtros)
    cands = _day_candidates(ee, prep_s2, geom, "S2", log, start, end)
    meta = {"candidatas_s2": [_cand_meta(c) for c in cands]}
    prep = {"S2": prep_s2}
    if use_landsat:
        try:
            prep["L8/9"] = _hls_prepared(ee, geom, s_ext, end_excl, filtros)
            lc = _day_candidates(ee, prep["L8/9"], geom, "L8/9", log, start, end)
            cands += lc
            meta["candidatas_landsat"] = [_cand_meta(c) for c in lc]
        except Exception as e:  # noqa: BLE001
            meta.setdefault("avisos", []).append("Landsat (HLS) indisponível: %s" % e)
    pick = sel.choose_optical_scene(cands, min_frac, start=start, end=end)
    if pick is None:
        meta.setdefault("avisos", []).append(
            "nenhuma cena óptica com pixels limpos na janela de busca (%s a %s)" % (s_ext, e_ext))
        return None, meta
    day = prep[pick.get("sensor", "S2")].filterDate(pick["date"], sel.next_day(pick["date"])).mosaic()
    meta.update(data_optico=pick["date"], frac_limpa_ref=pick["frac"],
                sensor_optico=pick.get("sensor", "S2"))
    off = sel.day_offset(pick["date"], start, end)
    if off:
        meta["offset_dias_optico"] = off
        meta.setdefault("avisos", []).append(
            "nenhuma cena limpa dentro da faixa: cena principal de %s está %d dia(s) %s da faixa"
            % (pick["date"], abs(off), "antes" if off < 0 else "depois")
            + ("" if off < 0 else " (o talhão pode já estar colhido)"))
    return day, meta


def pick_fill_images(ee, geom, start, end, cloud_prob_max, meta, min_frac=0.05, max_n=4,
                     use_landsat=False, buf_before=0, buf_after=0, filtros=None):
    """Cenas ópticas extras (outras datas e sensores) para completar a nuvem da principal.
    Devolve [(rótulo, imagem EE)]; vazio se a principal já cobre o talhão todo."""
    ref = meta.get("frac_limpa_ref")
    if ref is None or ref >= 0.999:
        return []
    cands = [dict(c, sensor="S2") for c in meta.get("candidatas_s2", [])]
    if use_landsat:
        cands += [dict(c, sensor="L8/9") for c in meta.get("candidatas_landsat", [])]
    picks = sel.choose_fill_scenes(cands, meta.get("data_optico"), min_frac, max_n,
                                   meta.get("sensor_optico", "S2"), start=start, end=end)
    if not picks:
        return []
    s_ext, e_ext = sel.expand_window(start, end, buf_before, buf_after)
    end_excl = sel.next_day(e_ext)
    prep = {}
    out = []
    for p in picks:
        sn = p.get("sensor", "S2")
        if sn not in prep:
            prep[sn] = (_s2_prepared(ee, geom, s_ext, end_excl, cloud_prob_max, filtros=filtros) if sn == "S2"
                        else _hls_prepared(ee, geom, s_ext, end_excl, filtros))
        img = prep[sn].filterDate(p["date"], sel.next_day(p["date"])).mosaic()
        out.append((p["date"] if sn == "S2" else "%s Landsat" % p["date"], img))
    return out


def rgb_image(ee, geom, day, sensor, start_pad=0):
    """Cor verdadeira (B4,B3,B2; reflectância 0..1) da cena escolhida, para conferência visual."""
    nxt = sel.next_day(day)
    if sensor == "L8/9":
        col = ee.ImageCollection(HLS_L30).filterBounds(geom).filterDate(day, nxt)
        return col.select(["B4", "B3", "B2"]).mosaic().rename(["R", "G", "B"])
    col = ee.ImageCollection(S2_SR).filterBounds(geom).filterDate(day, nxt)
    return col.select(["B4", "B3", "B2"]).mosaic().divide(10000).rename(["R", "G", "B"])


def rgb_composite(ee, geom, picks, cloud_prob_max, s_ext, end_excl, filtros=None):
    """Cor verdadeira composta com as MESMAS cenas e máscaras de nuvem do mapa de maturação.

    picks = [(dia, sensor)] na ordem de prioridade (a principal primeiro). Cada pixel recebe a
    cor da primeira cena em que está limpo; banda SRC = índice (1..n) da cena usada. Onde
    nenhuma cena está limpa o pixel fica sem dado. Reflectância 0..1."""
    # no modo série, cenas usadas no mapa podem ser anteriores à faixa de busca (lookback);
    # o período precisa cobrir todas elas, senão a máscara do dia vem vazia e o RGB falha
    if picks:
        s_ext = min([s_ext] + [day for day, _ in picks])
        end_excl = max([end_excl] + [sel.next_day(day) for day, _ in picks])
    prep = {}
    layers = []
    for k, (day, sensor) in enumerate(picks, 1):
        nxt = sel.next_day(day)
        if sensor == "L8/9":
            if "L8/9" not in prep:
                prep["L8/9"] = _hls_prepared(ee, geom, s_ext, end_excl, filtros)
            valid = prep["L8/9"].filterDate(day, nxt).mosaic().select("VALID")
            rgb = (ee.ImageCollection(HLS_L30).filterBounds(geom).filterDate(day, nxt)
                   .select(["B4", "B3", "B2"]).mosaic().rename(["R", "G", "B"]))
        else:
            if "S2" not in prep:
                prep["S2"] = _s2_prepared(ee, geom, s_ext, end_excl, cloud_prob_max, filtros=filtros)
            valid = prep["S2"].filterDate(day, nxt).mosaic().select("VALID")
            rgb = (ee.ImageCollection(S2_SR).filterBounds(geom).filterDate(day, nxt)
                   .select(["B4", "B3", "B2"]).mosaic().divide(10000).rename(["R", "G", "B"]))
        valid = valid.gt(0.5)
        layers.append(rgb.addBands(ee.Image.constant(k).toFloat().rename("SRC"))
                      .updateMask(valid))
    return ee.ImageCollection(layers[::-1]).mosaic()     # o último da lista fica por baixo


def picks_das_usadas(rotulos):
    """[(dia, sensor)] das imagens que o mapa usou, na ordem dos rótulos ('AAAA-MM-DD' ou 'AAAA-MM-DD Landsat')."""
    return [(r.split()[0], "L8/9" if "Landsat" in r else "S2") for r in rotulos or []
            if not str(r).startswith("!")]       # 0.29.4: a preliminar ("!") não existe no RGB tratado; tem o rgb_prelim.tif


def _picks_from_meta(meta):
    picks = [(meta["data_optico"], meta.get("sensor_optico", "S2"))]
    for lab in meta.get("datas_preenchimento", []):
        picks.append((lab.split()[0], "L8/9" if "Landsat" in lab else "S2"))
    return picks


# ----------------------------------------------------------------------------
# radar
# ----------------------------------------------------------------------------
ENL_S1 = 4.4      # nº equivalente de looks do GRDH IW (ESA)


def lee_filter(ee, img, enl=ENL_S1, k=3):
    """Filtro de Lee (adaptativo) em escala LINEAR, janela (2k+1)². Em área homogênea tende à
    média local (remove speckle); onde a variância local excede a do speckle (bordas, alvos)
    mantém o pixel. Pixels mascarados não entram nas estatísticas."""
    cu2 = 1.0 / float(enl)
    red = ee.Reducer.mean().combine(ee.Reducer.variance(), sharedInputs=True)
    st = img.reduceNeighborhood(reducer=red, kernel=ee.Kernel.square(k, "pixels"))
    outs = []
    for b in ("vv", "vh"):
        m = st.select(b + "_mean")
        v = st.select(b + "_variance")
        ci2 = v.divide(m.multiply(m))
        w = ee.Image.constant(1).subtract(ee.Image.constant(cu2).divide(ci2)).clamp(0, 1)
        outs.append(m.add(w.multiply(img.select(b).subtract(m))).rename(b))
    return ee.Image.cat(outs)


def filtered_lin(ee, im, geom, speckle_m):
    """VV e VH lineares de UMA passagem, tratados: (1) recorte no talhão ANTES de filtrar, para
    o filtro não misturar estrada/vizinho na borda; (2) Lee 7x7; (3) média focal de speckle_m."""
    vv = ee.Image.constant(10).pow(im.select("VV").divide(10)).rename("vv")
    vh = ee.Image.constant(10).pow(im.select("VH").divide(10)).rename("vh")
    lin = ee.Image.cat([vv, vh])
    if geom is not None:
        lin = lin.clip(geom)
    lin = lee_filter(ee, lin)
    return lin.focalMean(radius=speckle_m, kernelType="circle", units="meters")


def _rvi_image(ee, img, speckle_m, geom=None):
    """RVI = 4*VH/(VV+VH) em potência linear, com tratamento de speckle."""
    f = filtered_lin(ee, img, geom, speckle_m)
    vv, vh = f.select("vv"), f.select("vh")
    return vh.multiply(4).divide(vv.add(vh)).rename("RVI")


def _lin_means(ee, imgs, speckle_m, geom=None):
    """Média TEMPORAL em escala linear (potência) de VV e VH das cenas, cada uma já com
    suavização de speckle (focal), e só depois convertida em dB: média em dB enviesa o
    resultado e amplifica o ruído. Devolve (VH_dB, razão VH-VV em dB)."""
    def lin(im):
        return filtered_lin(ee, im, geom, speckle_m)
    m = ee.ImageCollection(imgs).map(lin).mean()
    vv_db = m.select("vv").log10().multiply(10)
    vh_db = m.select("vh").log10().multiply(10)
    return vh_db, vh_db.subtract(vv_db)


def _s1_records(ee, col):
    """Uma feature por cena, com os campos juntos (sem listas paralelas que se
    desalinham quando uma propriedade falta em alguma cena)."""
    def f(im):
        return ee.Feature(None, {
            "id": im.get("system:index"),
            "t": im.get("system:time_start"),
            "orbit": im.get("relativeOrbitNumber_start"),
            "pass": im.get("orbitProperties_pass")})
    feats = (ee.FeatureCollection(col.map(f)).getInfo() or {}).get("features", [])
    recs = []
    for ft in feats:
        pr = ft.get("properties", {})
        if pr.get("t") is None:
            continue
        recs.append({"id": pr.get("id"), "t_ms": pr["t"],
                     "orbit": pr.get("orbit"), "pass": pr.get("pass")})
    return recs


def _s1_diag(ee, geom, season_start, end):
    """Diagnóstico SEM filtro de modo/polarização: o que o EE tem na janela."""
    try:
        raw = ee.ImageCollection(S1_GRD).filterBounds(geom).filterDate(
            season_start, sel.next_day(end))
        return {"s1_bruto_total": raw.size().getInfo(),
                "s1_bruto_modos": raw.aggregate_histogram("instrumentMode").getInfo(),
                "s1_bruto_pols": raw.aggregate_histogram(
                    "transmitterReceiverPolarisation").getInfo()}
    except Exception as e:  # noqa: BLE001
        return {"s1_bruto_erro": str(e)}


def pick_radar(ee, geom, season_start, end, speckle_m=30, n_recent=2, n_prior=2, log=print):
    """Devolve (imagem EE 3 bandas | None, meta)."""
    col = (ee.ImageCollection(S1_GRD).filterBounds(geom)
           .filterDate(season_start, sel.next_day(end))
           .filter(ee.Filter.eq("instrumentMode", "IW"))
           .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
           .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH")))
    recs = _s1_records(ee, col)
    diag = _s1_diag(ee, geom, season_start, end)
    log("  S1: %d cenas IW VV+VH (sem filtro: %s; modos %s; pols %s)" % (
        len(recs), diag.get("s1_bruto_total"), diag.get("s1_bruto_modos"),
        diag.get("s1_bruto_pols")))
    key, series = sel.choose_s1_orbit(recs)
    meta = {"s1_total_imagens": len(recs)}
    meta.update(diag)
    if not series:
        meta["avisos"] = ["nenhuma imagem Sentinel-1 VV+VH na janela"]
        return None, meta
    recent, prior, avisos = sel.split_recent_prior(series, n_recent, n_prior)
    meta.update(s1_orbita=key[0], s1_sentido=key[1], s1_n_serie=len(series),
                s1_datas_recentes=[sel.day_str(r["t_ms"]) for r in recent],
                s1_datas_anteriores=[sel.day_str(r["t_ms"]) for r in prior],
                avisos=avisos)
    log("  S1 órbita %s %s: %d imagens; recentes %s" % (
        key[0], key[1], len(series), meta["s1_datas_recentes"]))

    def mk(rs):
        return ee.ImageCollection(ee.List([ee.Image("%s/%s" % (S1_GRD, r["id"])) for r in rs]))

    full = mk(series).map(lambda im: _rvi_image(ee, im, speckle_m, geom))
    peak = full.reduce(ee.Reducer.percentile([90])).rename("RVI_PEAK") \
        if len(series) >= 4 else full.max().rename("RVI_PEAK")
    rec = mk(recent).map(lambda im: _rvi_image(ee, im, speckle_m, geom)).mean().rename("RVI_RECENT")
    pri = mk(prior).map(lambda im: _rvi_image(ee, im, speckle_m, geom)).mean().rename("RVI_PRIOR")
    vh_rec, cr_rec = _lin_means(ee, [ee.Image("%s/%s" % (S1_GRD, r["id"])) for r in recent], speckle_m, geom)
    vh_pri, _cr = _lin_means(ee, [ee.Image("%s/%s" % (S1_GRD, r["id"])) for r in prior], speckle_m, geom)
    return ee.Image.cat([peak, rec, pri, vh_rec.rename("VH_REC"), cr_rec.rename("CR_REC"),
                         vh_pri.rename("VH_PRI")]), meta



# ----------------------------------------------------------------------------
# série temporal óptica (modo série)
# ----------------------------------------------------------------------------
def serie_bands(n):
    """Nomes das bandas do <id>_serie.tif para n cenas: NDRE_i, NDMI_i (nodata onde há nuvem)."""
    return ["%s_%d" % (b, i) for i in range(n) for b in ("NDRE", "NDMI")] + ["INSIDE"]


def pick_serie(ee, geom, start, end, lookback, cloud_prob_max, min_frac=0.05, max_n=8,
               use_landsat=True, buf_after=0, tau=7.0, log=print, filtros=None):
    """Cenas ópticas da série (Sentinel-2 e Landsat/HLS) de [start - lookback, end + buf_after].

    Aceita cenas com pouco pixel limpo (>= min_frac): o modo série as combina, então uma cena
    com 20% limpo ainda contribui. Devolve (imagem EE com NDRE_i/NDMI_i nodata sob nuvem | None,
    meta) com meta['serie'] = [{'date','sensor','frac','label'}] na ordem das bandas."""
    s_ser = sel.add_days(start, -int(lookback))
    e_ext = sel.add_days(end, int(buf_after))
    end_excl = sel.next_day(e_ext)
    prep = {"S2": _s2_prepared(ee, geom, s_ser, end_excl, cloud_prob_max, filtros=filtros)}
    cands = _day_candidates(ee, prep["S2"], geom, "S2", log)
    avisos = []
    if use_landsat:
        try:
            prep["L8/9"] = _hls_prepared(ee, geom, s_ser, end_excl, filtros)
            cands += _day_candidates(ee, prep["L8/9"], geom, "L8/9", log)
        except Exception as e:  # noqa: BLE001
            avisos.append("série: Landsat (HLS) indisponível: %s" % e)
    picks, ref = sel.choose_serie_scenes(cands, e_ext, max_n, min_frac, tau)
    meta = {"avisos": avisos}
    if not picks:
        avisos.append("série: nenhuma cena óptica com pixels limpos entre %s e %s" % (s_ser, e_ext))
        return None, meta
    imgs, serie = [], []
    for i, p in enumerate(picks):
        sn = p.get("sensor", "S2")
        day = prep[sn].filterDate(p["date"], sel.next_day(p["date"])).mosaic()
        valid = day.select("VALID").gt(0.5)
        imgs.append(day.select(["NDRE", "NDMI"]).updateMask(valid)
                    .rename(["NDRE_%d" % i, "NDMI_%d" % i]))
        serie.append({"date": p["date"], "sensor": sn, "frac": round(float(p["frac"]), 3),
                      "label": p["date"] if sn == "S2" else "%s Landsat" % p["date"]})
    meta["serie"] = serie
    meta["serie_ref"] = ref["date"]
    meta["serie_ref_idx"] = next(i for i, p in enumerate(picks)
                                 if p["date"] == ref["date"] and p.get("sensor", "S2") == ref.get("sensor", "S2"))
    return ee.Image.cat(imgs), meta


def pick_embedding(ee, geom, year, season_year, log=print):
    """Embedding anual do Google (AlphaEarth) para o talhão. year=0: tenta o ano do início da
    safra e depois os dois anteriores (o ano corrente só existe depois de publicado).
    Devolve (imagem 64 bandas | None, ano usado | None)."""
    years = [int(year)] if year else [season_year, season_year - 1, season_year - 2]
    for y in years:
        col = (ee.ImageCollection(EMB_COL).filterBounds(geom)
               .filterDate("%d-01-01" % y, "%d-01-01" % (y + 1)))
        if int(col.size().getInfo() or 0) > 0:
            log("  embedding Google do ano %d" % y)
            return col.mosaic().select(EMB_BANDS), y
    return None, None


# ----------------------------------------------------------------------------
# download
# ----------------------------------------------------------------------------
def _download(ee, image, geom, region, crs, scale, out_path, bands):
    inside = ee.Image.constant(1).rename("INSIDE")
    img = (image.addBands(inside).select(bands).clip(geom).unmask(NODATA).toFloat())
    url = img.getDownloadURL({"region": region, "crs": crs, "scale": scale,
                              "format": "GEO_TIFF"})
    with urllib.request.urlopen(url, timeout=600) as r:
        data = r.read()
    if data[:2] == b"PK":                         # versão zipada: um tif por banda
        zf = zipfile.ZipFile(io.BytesIO(data))
        names = {n.split(".")[-2]: n for n in zf.namelist() if n.lower().endswith(".tif")}
        if not all(b in names for b in bands):
            raise GeeError("Resposta do EE sem todas as bandas esperadas: %s" % list(names))
        base = os.path.splitext(out_path)[0]
        paths = {}
        for b in bands:
            p = "%s__%s.tif" % (base, b)
            with open(p, "wb") as f:
                f.write(zf.read(names[b]))
            paths[b] = p
        return {"multi": paths}
    if data[:4] not in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        raise GeeError("Resposta inesperada do Earth Engine: %r" % data[:200])
    with open(out_path, "wb") as f:
        f.write(data)
    return {"single": out_path}


def _fit_scale(bbox_ll, scale, n_bands):
    """Aumenta a escala se o download estourar o limite do EE. bbox_ll=(minlon,minlat,maxlon,maxlat)."""
    import math
    w = (bbox_ll[2] - bbox_ll[0]) * 111320.0 * math.cos(math.radians((bbox_ll[1] + bbox_ll[3]) / 2))
    h = (bbox_ll[3] - bbox_ll[1]) * 110574.0
    s_ = float(scale)
    while (w / s_) * (h / s_) * n_bands * 4 > MAX_BYTES:
        s_ *= 2
    return s_


def fetch_rgb(ee, tid, geom_geojson, bbox_ll, epsg, out_dir, meta, used_labels, start, end,
              cloud_prob_max=40, buf_before=0, buf_after=0, log=print, filtros=None, usadas=None):
    """RGB composto SÓ com as cenas que o mapa realmente usou (principal + extras usadas; na regra nova das zonas,
    exatamente as imagens usadas, na ordem em que o mapa as usou).
    Poucas camadas mantêm o pedido ao EE pequeno; se falhar, tenta só a cena principal.
    Devolve spec de arquivo ({'single'|'multi'}) ou None."""
    if not meta.get("data_optico"):
        return None
    geom = ee.Geometry(geojson_2d(geom_geojson))
    crs = "EPSG:%d" % int(epsg)
    scale = _fit_scale(bbox_ll, meta.get("escala_m", 10), len(RGB_BANDS))
    region = geom.bounds(1, crs)
    s_e, e_e = sel.expand_window(start, end, buf_before, buf_after)
    used = set(used_labels or [])
    full = dict(meta, datas_preenchimento=[d for d in meta.get("datas_preenchimento", [])
                                           if d in used])
    path = os.path.join(out_dir, "%s_rgb.tif" % tid)
    base = picks_das_usadas(usadas) or _picks_from_meta(full)
    for picks in (base, base[:1]):
        try:
            return _download(ee, rgb_composite(ee, geom, picks, cloud_prob_max, s_e,
                                               sel.next_day(e_e), filtros),
                             geom, region, crs, scale, path, RGB_BANDS)
        except Exception as e:  # noqa: BLE001
            log("  RGB com %d cena(s) falhou: %s" % (len(picks), e))
            if len(picks) == 1:
                break
    return None


def fetch_talhao(ee, tid, geom_geojson, bbox_ll, epsg, out_dir, start, end, season_start,
                 cloud_prob_max=40, min_frac=0.6, speckle_m=30, scale=10, log=print,
                 use_landsat=True, fill_min_frac=0.05, max_fill=4,
                 buf_before=0, buf_after=0, use_radar=True, export_rgb=False,
                 use_model=False, use_serie=False, lookback=30, serie_max=8,
                 serie_min_frac=0.05, tau=7.0, use_emb=False, emb_year=0, filtros=None):
    """Baixa os insumos de um talhão. Devolve dict com caminhos e meta.
    bbox_ll = (minlon, minlat, maxlon, maxlat) do talhão em WGS84."""
    geom = ee.Geometry(geojson_2d(geom_geojson))
    crs = "EPSG:%d" % int(epsg)
    scale = _fit_scale(bbox_ll, scale, len(OPT_BANDS))
    region = geom.bounds(1, crs)
    s_ext, e_ext = sel.expand_window(start, end, buf_before, buf_after)
    meta = {"talhao": tid, "crs": crs, "escala_m": scale, "janela": [start, end],
            "janela_busca": [s_ext, e_ext],
            "inicio_safra": season_start,
            "avisos": []}
    out = {"meta": meta, "optico": None, "radar": None}
    os.makedirs(out_dir, exist_ok=True)

    log("Talhão %s: Sentinel-2" % tid)
    img_o, m_o = pick_optical(ee, geom, start, end, cloud_prob_max, min_frac, log,
                              use_landsat=use_landsat, buf_before=buf_before,
                              buf_after=buf_after, filtros=filtros)
    meta.update({k: v for k, v in m_o.items() if k != "avisos"})
    meta["avisos"] += m_o.get("avisos", [])
    if img_o is not None:
        out["optico"] = _download(ee, img_o, geom, region, crs, scale,
                                  os.path.join(out_dir, "%s_optico.tif" % tid), OPT_BANDS)
        try:            # NDVI da cena principal, à parte: se falhar, as zonas saem do mesmo jeito
            out["ndvi"] = _download(ee, img_o.select("NDVI"), geom, region, crs, scale,
                                    os.path.join(out_dir, "%s_ndvi_cena.tif" % tid), NDVI_BANDS)
        except Exception as e:  # noqa: BLE001
            meta["avisos"].append("NDVI (informativo) não exportado: %s" % e)
        out["optico_fill"], meta["datas_preenchimento"] = [], []

        def _baixar_fills():
            fills = pick_fill_images(ee, geom, start, end, cloud_prob_max, meta, fill_min_frac,
                                     max_fill, use_landsat, buf_before, buf_after, filtros)
            for k, (dia, im) in enumerate(fills, 1):
                log("  cena extra %s para completar a nuvem da cena principal" % dia)
                out["optico_fill"].append(_download(
                    ee, im, geom, region, crs, scale,
                    os.path.join(out_dir, "%s_optico_fill%d.tif" % (tid, k)), OPT_BANDS))
                meta["datas_preenchimento"].append(dia)
        if not use_serie:           # no modo série as cenas vizinhas vêm da própria série
            _baixar_fills()
        if export_rgb:
            try:
                s_e, e_e = sel.expand_window(start, end, buf_before, buf_after)
                out["rgb"] = _download(
                    ee, rgb_composite(ee, geom, _picks_from_meta(meta), cloud_prob_max, s_e,
                                      sel.next_day(e_e), filtros),
                    geom, region, crs, scale, os.path.join(out_dir, "%s_rgb.tif" % tid), RGB_BANDS)
            except Exception as e:  # noqa: BLE001
                meta["avisos"].append("RGB não exportado: %s" % e)

    if use_serie:
        log("Talhão %s: série temporal óptica (%d dias antes da faixa)" % (tid, lookback))
        try:
            img_s, m_s = pick_serie(ee, geom, start, end, lookback, cloud_prob_max,
                                    serie_min_frac, serie_max, use_landsat, buf_after, tau, log,
                                    filtros)
            meta["avisos"] += m_s.get("avisos", [])
            if img_s is not None:
                n_s = len(m_s["serie"])
                bands_s = serie_bands(n_s)
                sc_s = _fit_scale(bbox_ll, scale, len(bands_s))
                out["serie"] = _download(ee, img_s, geom, region, crs, sc_s,
                                         os.path.join(out_dir, "%s_serie.tif" % tid), bands_s)
                meta.update(serie=m_s["serie"], serie_ref=m_s["serie_ref"],
                            serie_ref_idx=m_s["serie_ref_idx"], serie_escala_m=sc_s)
                meta["serie_datas"] = ["%s %s %d%%" % (x["date"], x["sensor"], round(100 * x["frac"]))
                                       for x in m_s["serie"]]
                if not meta.get("data_optico"):     # nenhuma cena >= min_frac: usa a de referência
                    ref = m_s["serie"][m_s["serie_ref_idx"]]
                    meta.update(data_optico=ref["date"], sensor_optico=ref["sensor"],
                                frac_limpa_ref=ref["frac"])
                    meta["avisos"].append("modo série: nenhuma cena com %.0f%% limpo; referência "
                                          "%s (%.0f%% limpo) completada pelas cenas vizinhas"
                                          % (100 * min_frac, ref["date"], 100 * ref["frac"]))
        except Exception as e:  # noqa: BLE001
            meta["avisos"].append("série temporal não exportada: %s" % e)
        if out.get("serie") is None and out.get("optico") is not None:
            try:                    # sem série: volta ao preenchimento com algumas cenas extras
                _baixar_fills()
            except Exception as e:  # noqa: BLE001
                meta["avisos"].append("cenas extras não exportadas: %s" % e)

    if use_emb:
        try:
            try:
                season_year = int(str(season_start)[:4])
            except ValueError:
                season_year = int(str(start)[:4])
            img_e, y_e = pick_embedding(ee, geom, emb_year, season_year, log)
            if img_e is None:
                meta["avisos"].append("embedding Google indisponível para este talhão/ano")
            else:
                sc_e = _fit_scale(bbox_ll, scale, len(EMB_BANDS) + 1)
                out["emb"] = _download(ee, img_e, geom, region, crs, sc_e,
                                       os.path.join(out_dir, "%s_emb.tif" % tid),
                                       EMB_BANDS + ["INSIDE"])
                meta["embedding_ano"] = y_e
                meta["embedding_escala_m"] = sc_e
        except Exception as e:  # noqa: BLE001
            meta["avisos"].append("embedding Google não exportado: %s" % e)

    img_r = None
    if use_radar:
        log("Talhão %s: Sentinel-1" % tid)
        img_r, m_r = pick_radar(ee, geom, season_start, e_ext, speckle_m, log=log)
        meta.update({k: v for k, v in m_r.items() if k != "avisos"})
        meta["avisos"] += m_r.get("avisos", [])
    else:
        meta["radar"] = "desligado"
    if img_r is not None:
        out["radar"] = _download(ee, img_r, geom, region, crs, scale,
                                 os.path.join(out_dir, "%s_radar.tif" % tid), RAD_BANDS)

    if use_model:
        from . import radar_features as RF
        ref = meta.get("data_optico") or e_ext
        try:
            img_f, m_f = RF.feature_image(ee, geom, ref, log=log)
            meta["radar_modelo"] = dict(m_f, data_referencia=ref)
            if img_f is None:
                meta["avisos"].append("radar treinado: %s" % m_f.get("motivo"))
            else:
                sc_f = _fit_scale(bbox_ll, RF.FEATURE_SCALE, len(RF.FEATURES) + 1)
                out["radfeat"] = _download(ee, img_f, geom, region, crs, sc_f,
                                           os.path.join(out_dir, "%s_radfeat.tif" % tid),
                                           RF.FEATURES)
        except Exception as e:  # noqa: BLE001
            meta["avisos"].append("variáveis do modelo de radar não exportadas: %s" % e)

    with open(os.path.join(out_dir, "%s_meta.json" % tid), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return out


def _prelim_img(ee, im, r, g, b, ruim, nir, swir, re=None):
    gli = g.subtract(r).divide(g.add(r)).rename("GLI")   # NGRDI = (G-R)/(G+R); o canal continua chamado GLI por dentro
    # 0.29.3: índices espectrais da mesma cena (TOA, sem correção atmosférica). Landsat não tem red-edge: NDRE fica vazio.
    ndmi = nir.subtract(swir).divide(nir.add(swir)).rename("NDMI")
    ndvi = nir.subtract(r).divide(nir.add(r)).rename("NDVI")
    ndre = (nir.subtract(re).divide(nir.add(re)) if re is not None
            else ee.Image.constant(0).selfMask()).rename("NDRE")
    dia = im.metadata("system:time_start").divide(86400000).floor().rename("DIA")
    return (gli.addBands([r.rename("R"), g.rename("G"), b.rename("B"), ndmi, ndvi, ndre, dia.toFloat()])
            .updateMask(ruim.Not()).set("system:time_start", im.get("system:time_start")))


def _gli_landsat(ee, geom, ini, fim_excl):
    out = []
    for nome in L8_RT:
        try:
            col = ee.ImageCollection(nome).filterBounds(geom).filterDate(ini, fim_excl)
            col.size().getInfo()
        except Exception:  # noqa: BLE001
            continue

        def f(im):
            ruim = im.select("QA_PIXEL").bitwiseAnd(62).neq(0).focalMax(30, "square", "meters")
            return _prelim_img(ee, im, im.select("B4"), im.select("B3"), im.select("B2"), ruim,
                               im.select("B5"), im.select("B6"))
        out.append(col.map(f))
    return out


def _gli_s2(ee, geom, ini, fim_excl):
    col = (ee.ImageCollection(S2_L1C).filterBounds(geom).filterDate(ini, fim_excl)
           .linkCollection(ee.ImageCollection(CS_COLECAO), ["cs_cdf"]))

    def f(im):
        qa = im.select("QA60")
        b = im.select("B2").divide(10000)
        ruim = (qa.bitwiseAnd(1 << 10).neq(0).Or(qa.bitwiseAnd(1 << 11).neq(0)).Or(im.select("cs_cdf").lt(0.6))
                .Or(b.gt(0.2)))
        return _prelim_img(ee, im, im.select("B4").divide(10000), im.select("B3").divide(10000), b, ruim,
                           im.select("B8").divide(10000), im.select("B11").divide(10000),
                           im.select("B5").divide(10000))
    return [col.map(f)]


def fetch_gli_prelim(ee, tid, geom_geojson, bbox_ll, epsg, out_dir, apos, fim, serie="auto", log=print, datas=None):
    """Índice de área foliar de RGB (GLI) preliminar do talhão: cena mais recente, pixel a pixel (mosaico do mais
    novo para o mais velho), SÓ de datas depois de `apos` (a última imagem tratada que o mapa tem) até `fim` inclusive.
    serie: 'landsat', 's2' ou 'auto' (as duas). datas (0.29.0): só as passagens dessas datas (ISO), as que o usuário
    marcou no painel; sem elas, todas depois de `apos`. Devolve spec {'single'|'multi'} ou None."""
    geom = ee.Geometry(geojson_2d(geom_geojson))
    crs = "EPSG:%d" % int(epsg)
    scale = _fit_scale(bbox_ll, 10 if serie == "s2" else 30, len(PRELIM_BANDS))
    region = geom.bounds(1, crs)
    if not datas and apos and sel.next_day(apos) > sel.next_day(fim):    # nada depois da última imagem tratada
        return None
    if datas:       # datas marcadas pelo usuário: valem mesmo antes da última imagem tratada
        ini = min(datas)
        fim = max(max(datas), fim)
    else:
        ini = sel.next_day(apos) if apos else sel.add_days(fim, -30)
    cols = []
    if serie in ("landsat", "auto"):
        cols += _gli_landsat(ee, geom, ini, sel.next_day(fim))
    if serie in ("s2", "auto"):
        cols += _gli_s2(ee, geom, ini, sel.next_day(fim))
    if not cols:
        return None
    todas = cols[0]
    for c in cols[1:]:
        todas = todas.merge(c)
    if datas:
        todas = todas.filter(ee.Filter.Or(*[ee.Filter.date(d, sel.next_day(d)) for d in datas]))
    img = todas.sort("system:time_start", False).mosaic()      # o mais novo por cima
    return _download(ee, img, geom, region, crs, scale, os.path.join(out_dir, "%s_gli_prelim.tif" % tid),
                     PRELIM_BANDS)
