# -*- coding: utf-8 -*-
"""Imagens PRELIMINARES do Landsat 8/9 em tempo real (Earth Engine: LANDSAT/LC0x/C02/T1_RT_TOA), 0.27.4.

O HLS (a fonte normal do Landsat) demora alguns dias para publicar a cena. Enquanto isso a passagem do dia existe só
na versão em tempo real, sem correção atmosférica. Essas cenas entram no painel SINALIZADAS como preliminares e só com um
índice de vegetação feito de RGB (GLI), indicador RELATIVO de área foliar, não calibrado em m²/m² e sem relação provada
com NDRE/NDMI. Não entram no ranking, na data de entrada nem nas zonas. Quando o HLS publica a cena daquela data, a
preliminar some e vale o fluxo normal. Parte pura (sem Earth Engine, sem QGIS)."""
import datetime as dt

SENSOR = "L8/9 RT"
SENSOR_S2 = "S2 L1C"
AVISO = ("PRELIMINAR: Landsat em tempo real, sem correção atmosférica e ainda sem a versão HLS. O índice de área foliar "
         "(GLI, só RGB) é relativo; não entra no ranking, na data de entrada nem nas zonas.")


def gli(r, g, b):
    """Green Leaf Index = (2G - R - B) / (2G + R + B), de refletâncias (TOA) 0..1. Sem divisão por zero: None."""
    d = 2.0 * g + r + b
    if d is None or d <= 0:
        return None
    return (2.0 * g - r - b) / d


def efetivas(prelim, medidas, inicio, corte):
    """Preliminares de um talhão que valem na tela: dentro de [inicio, corte] e SEM a versão tratada na mesma data (HLS L8/9
    para o Landsat, L2A para o Sentinel-2; vazia ou não) (com HLS, segue o fluxo normal). Ordem por data."""
    hls = {m["data"] for m in (medidas or []) if (m.get("sensor") or "S2") == "L8/9"}
    s2 = {m["data"] for m in (medidas or []) if (m.get("sensor") or "S2") == "S2"}
    saida = []
    for c in sorted(prelim or [], key=lambda x: x["data"]):
        d = dt.date.fromisoformat(c["data"])
        sensor = c.get("sensor") or SENSOR
        if d < inicio or d > corte or c["data"] in (s2 if sensor == SENSOR_S2 else hls):
            continue
        x = dict(c)
        x["preliminar"] = True
        x["sensor"] = sensor
        x["aviso"] = AVISO
        saida.append(x)
    return saida


def estatisticas(v, total, sensor=SENSOR):
    """v: propriedades devolvidas pelo Earth Engine (GLI_p10, GLI_p50, GLI_p90, GLI_count); total: pixels do talhão.
    Devolve a cena preliminar ou None (sem pixel limpo)."""
    n = v.get("GLI_count") or 0
    if not n or not total:
        return None
    r = lambda k: None if v.get(k) is None else round(float(v[k]), 3)
    return {"data": v["data"], "sensor": sensor, "n_pix": int(n), "pct_obs": round(min(100.0, 100.0 * n / total), 1),
            "iaf_rgb_p10": r("GLI_p10"), "iaf_rgb_med": r("GLI_p50"), "iaf_rgb_p90": r("GLI_p90")}
