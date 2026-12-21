# -*- coding: utf-8 -*-
"""Parte 4: Landsat 8/9 (HLS, 30 m) ao lado do Sentinel-2. O Landsat só tem NDMI e NDVI (sem NDRE).
O ajuste entre satélites é a diferença das medianas: para cada imagem Landsat com uma imagem Sentinel-2 a até
DIAS_PAR dias (ambas com cobertura de uso), diferença = mediana do Sentinel-2 − mediana do Landsat; o deslocamento do
talhão é a mediana dessas diferenças (um para o NDMI, outro para o NDVI). Os percentis do Landsat andam juntos.
Sem nenhum par, o Landsat fica sem ajuste e não entra no número nem na detecção de queda.
O Landsat mede a 30 m: a amplitude P90−P10 sai um pouco menor que a do Sentinel-2 a 20 m. Não validado em campo."""

DIAS_PAR = 3
LANDSAT = "L8/9"
SENTINEL = "S2"


def sensor(m):
    return m.get("sensor") or SENTINEL


def _dias(a, b):
    import datetime as dt
    return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)


def _mediana(v):
    v = sorted(v)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0


def ajustar(medidas, min_obs=50.0):
    """Lista nova: Sentinel-2 intacto; Landsat deslocado ('ajustada', 'ajuste_ndmi', 'ajuste_ndvi', 'pares_ajuste').
    Landsat na mesma data de um Sentinel-2 sai da lista (vale o Sentinel-2), depois de contar como par."""
    s = [m for m in medidas if sensor(m) == SENTINEL]
    l = [dict(m) for m in medidas if sensor(m) == LANDSAT]
    util = [m for m in s if m.get("pct_obs", 0) >= min_obs]
    dif = {"ndmi": [], "ndvi": []}
    for x in l:
        if x.get("pct_obs", 0) < min_obs:
            continue
        perto = [m for m in util if _dias(m["data"], x["data"]) <= DIAS_PAR]
        if not perto:
            continue
        a = min(perto, key=lambda m: (_dias(m["data"], x["data"]), m["data"]))
        for k in dif:
            if a.get(k + "_med") is not None and x.get(k + "_med") is not None:
                dif[k].append(a[k + "_med"] - x[k + "_med"])
    pares = len(dif["ndmi"])
    ajuste = {k: (_mediana(v) if v else None) for k, v in dif.items()}
    datas_s2 = {m["data"] for m in s}
    saida = list(s)
    for x in l:
        if x["data"] in datas_s2:
            continue
        x["pares_ajuste"] = pares
        x["ajustada"] = pares > 0 and ajuste["ndmi"] is not None
        if x["ajustada"]:
            for k in ("ndmi", "ndvi"):
                d = ajuste[k] if ajuste[k] is not None else 0.0
                x["ajuste_" + k] = round(d, 4)
                for suf in ("p10", "med", "p90"):
                    if x.get("%s_%s" % (k, suf)) is not None:
                        x["%s_%s" % (k, suf)] = round(x["%s_%s" % (k, suf)] + d, 4)
        saida.append(x)
    return sorted(saida, key=lambda m: (m["data"], sensor(m)))
