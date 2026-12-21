# -*- coding: utf-8 -*-
"""Variáveis de radar (Sentinel-1) e alvo óptico para o modelo treinado em todos os talhões.

A MESMA função `feature_image` é usada no treino e dentro do plugin: é isso que garante que o
modelo veja, na aplicação, exatamente o que viu no treino.

Idéia: o alvo é "quão adiantado está o pixel EM RELAÇÃO ao resto do talhão" (z-score do óptico
dentro do talhão). Por isso as variáveis de radar também são z-scores dentro do talhão: o
modelo aprende o padrão relativo, e não diferenças entre talhões ou datas.

Redução de ruído (speckle), em camadas:
  1. média temporal de até 3 passagens da MESMA órbita, em escala linear de potência;
  2. por passagem: recorte no talhão (sem contaminar a borda), filtro de Lee 7x7 e média focal
     de 30 m, ANTES da média temporal;
  3. três escalas espaciais (30, 60, 90 m) da média temporal, e o modelo escolhe a escala;
  4. variabilidade temporal (CV) e local (desvio focal) como variáveis, não como ruído jogado fora.
"""
from . import selection as sel
from .gee_source import S1_GRD, _s1_records, filtered_lin

Z_FEATURES = ["VH30", "VH60", "VH90", "CR30", "CR90", "VV30", "RVI30",
              "VH_CHG", "VH_CV", "VH_LSD", "ANGLE"]
CTX_FEATURES = ["VH_MEAN", "CR_MEAN", "N_SC", "DT_MIN"]
FEATURES = Z_FEATURES + CTX_FEATURES
FEATURE_SCALE = 30        # m: resolução efetiva do radar tratado


def _db(ee, lin):
    return lin.log10().multiply(10)


def _zscore(ee, img, geom, bands, scale=30):
    """Padroniza cada banda pela média/desvio dentro do talhão (server-side)."""
    red = ee.Reducer.mean().combine(ee.Reducer.stdDev(), sharedInputs=True)
    st = img.select(bands).reduceRegion(reducer=red, geometry=geom, scale=scale,
                                        maxPixels=int(1e9), bestEffort=True)
    outs = []
    for b in bands:
        mean = ee.Number(st.get(b + "_mean"))
        std = ee.Number(st.get(b + "_stdDev")).max(1e-6)
        outs.append(img.select(b).subtract(ee.Image.constant(mean))
                    .divide(ee.Image.constant(std)).rename(b))
    return ee.Image.cat(outs), st


def pick_s1_scenes(ee, geom, ref_day, back=45, fwd=7, n=3):
    """Até n passagens Sentinel-1 da mesma órbita, as mais próximas de ref_day.
    Devolve (lista de registros | [], meta)."""
    col = (ee.ImageCollection(S1_GRD).filterBounds(geom)
           .filterDate(sel.add_days(ref_day, -back), sel.next_day(sel.add_days(ref_day, fwd)))
           .filter(ee.Filter.eq("instrumentMode", "IW"))
           .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
           .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH")))
    recs = _s1_records(ee, col)
    key, series = sel.choose_s1_orbit(recs)
    if not series:
        return [], {"motivo": "sem passagens Sentinel-1 na janela"}
    from datetime import datetime, timezone
    ref_ms = datetime.strptime(ref_day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000
    best = sorted(series, key=lambda r: abs(r["t_ms"] - ref_ms))[:n]
    dt = min(abs(r["t_ms"] - ref_ms) for r in best) / 86400000.0
    return best, {"orbita": key[0], "sentido": key[1], "datas": [sel.day_str(r["t_ms"]) for r in
                                                              sorted(best, key=lambda r: r["t_ms"])],
                  "dt_min_dias": round(dt, 2)}


def feature_image(ee, geom, ref_day, min_scenes=2, log=print):
    """Imagem EE com FEATURES (z-scores dentro do talhão + contexto) ou (None, meta)."""
    best, meta = pick_s1_scenes(ee, geom, ref_day)
    if len(best) < min_scenes:
        meta["motivo"] = meta.get("motivo") or "menos de %d passagens S1" % min_scenes
        return None, meta
    from datetime import datetime, timezone
    ref_ms = datetime.strptime(ref_day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000
    best = sorted(best, key=lambda r: abs(r["t_ms"] - ref_ms))      # [0] = mais próxima
    imgs = [ee.Image("%s/%s" % (S1_GRD, r["id"])) for r in best]

    def lin30(im):
        return filtered_lin(ee, im, geom, 30)

    per = [lin30(im) for im in imgs]
    col = ee.ImageCollection(per)
    m = col.mean()
    vv_m, vh_m = m.select("vv"), m.select("vh")

    def smooth(x, r):
        return x.focalMean(radius=r, kernelType="circle", units="meters")

    vh30, vv30 = _db(ee, vh_m), _db(ee, vv_m)
    vh60, vh90 = _db(ee, smooth(vh_m, 60)), _db(ee, smooth(vh_m, 90))
    cr30 = vh30.subtract(vv30)
    cr90 = vh90.subtract(_db(ee, smooth(vv_m, 90)))
    rvi = vh_m.multiply(4).divide(vv_m.add(vh_m))
    # variação recente: passagem mais próxima menos a média das outras
    others = ee.ImageCollection(per[1:]).mean().select("vh")
    chg = _db(ee, per[0].select("vh")).subtract(_db(ee, others))
    cv = col.select("vh").reduce(ee.Reducer.stdDev()).divide(vh_m)
    lsd = vh30.reduceNeighborhood(reducer=ee.Reducer.stdDev(),
                                  kernel=ee.Kernel.circle(radius=40, units="meters"))
    ang = ee.ImageCollection([im.select("angle") for im in imgs]).mean()

    raw = ee.Image.cat([vh30.rename("VH30"), vh60.rename("VH60"), vh90.rename("VH90"),
                        cr30.rename("CR30"), cr90.rename("CR90"), vv30.rename("VV30"),
                        rvi.rename("RVI30"), chg.rename("VH_CHG"), cv.rename("VH_CV"),
                        lsd.rename("VH_LSD"), ang.rename("ANGLE")])
    z, st = _zscore(ee, raw, geom, Z_FEATURES)
    red = ee.Reducer.mean()
    ctx = ee.Image.cat([vh30.rename("VH_MEAN"), cr30.rename("CR_MEAN")]).reduceRegion(
        reducer=red, geometry=geom, scale=30, maxPixels=int(1e9), bestEffort=True)
    const = ee.Image.cat([
        ee.Image.constant(ee.Number(ctx.get("VH_MEAN"))).rename("VH_MEAN"),
        ee.Image.constant(ee.Number(ctx.get("CR_MEAN"))).rename("CR_MEAN"),
        ee.Image.constant(len(best)).rename("N_SC"),
        ee.Image.constant(meta["dt_min_dias"]).rename("DT_MIN")])
    return z.addBands(const).select(FEATURES).toFloat(), meta


def target_image(ee, day_img, geom, w_ndmi=0.5):
    """Alvo: avanço relativo do pixel no talhão = média ponderada dos z-scores de (-NDMI) e
    (-NDRE) nos pixels ópticos válidos. Maior = mais seco/adiantado. Banda 'Y'."""
    valid = day_img.select("VALID")
    x = ee.Image.cat([day_img.select("NDMI").multiply(-1).rename("a"),
                      day_img.select("NDRE").multiply(-1).rename("b")]).updateMask(valid)
    z, _ = _zscore(ee, x, geom, ["a", "b"], scale=20)
    w = float(min(max(w_ndmi, 0.0), 1.0))
    return z.select("a").multiply(w).add(z.select("b").multiply(1.0 - w)).rename("Y")
