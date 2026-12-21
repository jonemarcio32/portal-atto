# -*- coding: utf-8 -*-
"""Dados FICTÍCIOS para testar a interface sem Earth Engine nem planilha."""
import datetime as dt
import math
import random

CORTES = [dt.date(2027, 1, 3), dt.date(2027, 1, 8), dt.date(2027, 1, 13)]


def gerar(semente=7):
    r = random.Random(semente)
    cad, pontos, poligonos, medidas = {}, {}, {}, {}
    for i in range(40):
        t = "D%02d" % (i + 1)
        col, lin = i % 8, i // 8
        lon = -53.60 + col * 0.016 + r.uniform(-0.002, 0.002)
        lat = -16.90 - lin * 0.015 + r.uniform(-0.002, 0.002)
        dx, dy = r.uniform(0.0048, 0.0068), r.uniform(0.0045, 0.0062)
        pontos[t] = (lon, lat)
        poligonos[t] = [(lon - dx, lat - dy), (lon + dx, lat - dy * r.uniform(.7, 1)),
                        (lon + dx * r.uniform(.8, 1), lat + dy), (lon - dx, lat + dy * r.uniform(.75, 1))]
        cultivar = "Cultivar fictícia A" if i % 8 < 5 else "Cultivar fictícia B"
        plantio = dt.date(2026, 9, 25) + dt.timedelta(days=r.randint(0, 12))
        cad[t] = {"talhao": t, "plantio": plantio, "emergencia_informada": None,
                  "ciclo": 117 if cultivar.endswith("A") else 112, "safra": "DEMO 2026/27",
                  "cultura": "Soja", "cultivar": cultivar, "fazenda": "Fazenda Demonstração %d" % (col // 3 + 1)}
        desuni = r.uniform(0.5, 1.2) * (2.1 if i in (3, 11, 20, 29) else 1.0)
        emerg = plantio + dt.timedelta(days=5)
        ms = []
        d = dt.date(2026, 10, 6)
        while d <= CORTES[-1]:
            dae = (d - emerg).days
            if dae >= 8:
                obs = r.choice([100, 99, 97, 94, 88, 76, 63, 41, 12])
                verde = 1 / (1 + math.exp(-(dae - 35) / 8.0)) - 1 / (1 + math.exp(-(dae - 102) / 6.0))
                evi2 = 0.16 + 0.58 * verde + r.uniform(-.02, .02)
                abre = 1 + 1.3 / (1 + math.exp(-(dae - 90) / 6.0))
                a1 = max(.01, 0.045 * desuni * abre + r.uniform(-.006, .006))
                a2 = max(.01, 0.060 * desuni * abre + r.uniform(-.008, .008))
                med1, med2 = 0.12 + 0.38 * verde, -0.05 + 0.40 * verde
                med3, a3 = 0.20 + 0.68 * verde, 0.8 * (a1 + a2) / 2 * (1.35 - verde)
                ms.append({"data": d.isoformat(), "pct_obs": float(obs), "n_pix": int(25 * obs),
                           "ndre_med": round(med1, 3), "ndre_p10": round(med1 - a1 / 2, 4), "ndre_p90": round(med1 + a1 / 2, 4),
                           "ndmi_med": round(med2, 3), "ndmi_p10": round(med2 - a2 / 2, 4), "ndmi_p90": round(med2 + a2 / 2, 4),
                           "ndvi_med": round(med3, 3), "ndvi_p10": round(med3 - a3 / 2, 4), "ndvi_p90": round(med3 + a3 / 2, 4),
                           "evi2_med": round(evi2, 3)})
            d += dt.timedelta(days=5)
        medidas[t] = ms
    serie = {}
    d = dt.date(2026, 9, 1)
    while d <= CORTES[-1]:
        serie[d] = (round(r.uniform(19.5, 23), 1), round(r.uniform(29, 34), 1))
        d += dt.timedelta(days=1)
    return {"cadastro": cad, "pontos": pontos, "poligonos": poligonos, "medidas": medidas, "clima": {"*": serie}}
