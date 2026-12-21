# -*- coding: utf-8 -*-
"""Chuva e radiação do ciclo inteiro, para o estudo clima × data de colheita (0.27.0).

Parte pura (sem Earth Engine, sem QGIS), testada com linhas de mentira:
  era5()   linhas do ERA5-Land diário (chuva em m, radiação em J/m²)  ->  {data: (mm, MJ/m²)}
  gfs()    previsão do GFS (passos horários/3-horários da última rodada) ->  {data: (tmin, tmax, mm, MJ/m²)}
  montar() junta o dado real e a previsão do ciclo de um talhão, dia a dia, dizendo a origem de cada dia.
Dia sem real nem previsão fica de fora (não é inventado); quem usa o estudo completa com a normal ou deixa de fora."""
import datetime as dt

HORIZONTE_PREVISAO = 16        # dias de previsão do GFS usados
FUSO_H = -4                    # Mato Grosso (Cuiabá)


def era5(cab, linhas):
    """cab e linhas do getRegion de ECMWF/ERA5_LAND/DAILY_AGGR com as bandas total_precipitation_sum (m) e
    surface_solar_radiation_downwards_sum (J/m²). Devolve {data: (mm, MJ/m²)}; linha sem uma das duas fica de fora."""
    it = cab.index("time")
    ic = cab.index("total_precipitation_sum")
    ir = cab.index("surface_solar_radiation_downwards_sum")
    saida = {}
    for r in linhas:
        if r[ic] is None or r[ir] is None:
            continue
        d = dt.datetime.fromtimestamp(r[it] / 1000.0, dt.timezone.utc).date()
        saida[d] = (round(max(0.0, r[ic]) * 1000.0, 2), round(r[ir] / 1e6, 2))
    return saida


def gfs(criacao, passos, fuso_h=FUSO_H):
    """criacao: instante da rodada (datetime UTC). passos: lista de {'F': horas de previsão, 'temp': °C, 'chuva':
    kg/m² (acumulado de 1 a 6 h antes), 'rad': W/m²}. A chuva do dia é a soma dos blocos de 6 h (F múltiplo de 6),
    cada um no dia do seu meio; a radiação é a média dos passos x 86400 s. Só entram dias com os 4 blocos de 6 h.
    Devolve {data local: (tmin, tmax, mm, MJ/m²)}."""
    dias = {}
    for p in passos:
        F = p.get("F")
        if F is None or F <= 0:
            continue
        valido = criacao + dt.timedelta(hours=F)
        loc = valido + dt.timedelta(hours=fuso_h)
        x = dias.setdefault(loc.date(), {"t": [], "r": [], "blocos": {}})
        if p.get("temp") is not None:
            x["t"].append(p["temp"])
        if p.get("rad") is not None:
            x["r"].append(p["rad"])
    # chuva: bloco de 6 h que termina em F (múltiplo de 6) vale para o dia do seu meio
    for p in passos:
        F = p.get("F")
        if F is None or F <= 0 or F % 6 or p.get("chuva") is None:
            continue
        meio = criacao + dt.timedelta(hours=F - 3) + dt.timedelta(hours=fuso_h)
        x = dias.setdefault(meio.date(), {"t": [], "r": [], "blocos": {}})
        x["blocos"][F] = max(0.0, p["chuva"])
    saida = {}
    for d, x in dias.items():
        if len(x["blocos"]) < 4 or not x["t"] or not x["r"]:
            continue
        saida[d] = (round(min(x["t"]), 2), round(max(x["t"]), 2), round(sum(x["blocos"].values()), 2),
                    round(sum(x["r"]) / len(x["r"]) * 86400 / 1e6, 2))
    return saida


def montar(real, previsao, ini, fim):
    """Série do ciclo, de ini a fim: {iso: [mm, MJ/m², 'real'|'previsao']}. O dado real vence a previsão no mesmo
    dia. Devolve (série, resumo); resumo diz quantos dias vieram de cada fonte e quantos faltaram (e de que a que)."""
    serie, falta = {}, []
    n_real = n_prev = 0
    d = ini
    while d <= fim:
        if d in real:
            serie[d.isoformat()] = [real[d][0], real[d][1], "real"]
            n_real += 1
        elif previsao and d in previsao:
            serie[d.isoformat()] = [previsao[d][2], previsao[d][3], "previsao"]
            n_prev += 1
        else:
            falta.append(d)
        d += dt.timedelta(days=1)
    resumo = {"dias": (fim - ini).days + 1 if fim >= ini else 0, "real": n_real, "previsao": n_prev, "faltam": len(falta),
              "falta_ini": falta[0].isoformat() if falta else None, "falta_fim": falta[-1].isoformat() if falta else None}
    return serie, resumo
