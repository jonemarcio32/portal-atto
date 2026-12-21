# -*- coding: utf-8 -*-
"""Graus-dia pela normal climática e data de alerta ajustada pelo clima da safra (0.12.0).

1) Valor de referência FIXO por talhão (cultivar e local): graus-dia esperados entre a emergência e o alerta, em
   10 a 20 anos de temperatura do próprio talhão (mediana dos anos), nas mesmas datas do calendário, com o ciclo da
   cultivar. Não depende de grupo de vizinhos.
2) Data ajustada: o dia em que os graus-dia da safra (medidos até a data de corte, clima normal depois) chegam a esse
   valor. Safra mais quente adianta, mais fria atrasa. O deslocamento tem teto de ±10% do ciclo.
O ajuste só mexe na ORDEM de colheita; limites de dados e imagens continuam pelo calendário."""
import datetime as dt
import statistics

from . import calendario as cal_mod
from . import grausdia

MIN_ANOS = 10
MAX_ANOS = 20
TETO_PCT = 0.10           # teto do deslocamento: 10% do ciclo
HORIZONTE = 60            # dias depois do alerta em que ainda se procura o valor de referência


def clima_normal(hist):
    """{'MM-DD': (tmin médio, tmax médio)} de uma série diária de vários anos (29/02 fica fora)."""
    soma = {}
    for d, (a, b) in hist.items():
        k = d.strftime("%m-%d")
        if k == "02-29":
            continue
        s = soma.setdefault(k, [0.0, 0.0, 0])
        s[0] += a
        s[1] += b
        s[2] += 1
    return {k: (round(v[0] / v[2], 2), round(v[1] / v[2], 2)) for k, v in soma.items()}


def _ano(d, y):
    try:
        return d.replace(year=y)
    except ValueError:            # 29/02
        return d.replace(year=y, day=28)


def gd_alvo(hist, emergencia, alerta, tbase=10.0, teto=None, max_falhas=5, min_anos=MIN_ANOS, max_anos=MAX_ANOS):
    """Graus-dia da emergência ao alerta em cada ano anterior à safra (mesmas datas do calendário); mediana dos anos.
    Ano com mais de max_falhas dias sem temperatura fica de fora. Devolve {gd, anos, min, max} ou None com menos de
    min_anos anos válidos."""
    dias = (alerta - emergencia).days
    ultimo = max(hist) if hist else None
    valores = []
    for y in range(emergencia.year - 1, emergencia.year - 1 - max_anos, -1):
        ini = _ano(emergencia, y)
        fim = ini + dt.timedelta(days=dias)
        if ultimo is None or fim > ultimo:
            continue
        g, _f = grausdia.acumulado(hist, ini, fim, tbase, teto, max_falhas)
        if g is not None:
            valores.append(g)
    if len(valores) < min_anos:
        return None
    return {"gd": round(statistics.median(valores), 1), "anos": len(valores), "min": min(valores), "max": max(valores)}


def data_ajustada(real, n, emergencia, referencia, corte, ciclo, tbase=10.0, teto=None):
    """real: {data: (tmin, tmax)} da safra; n: {"gd_alvo", "anos", "clima": {MM-DD: (tmin, tmax)}}.
    Acumula os graus-dia da safra (dia sem temperatura até o corte e todo dia depois do corte usam o clima normal) e
    devolve o dia em que chegam a gd_alvo, com o deslocamento em relação ao calendário limitado a ±10% do ciclo."""
    cap = int(TETO_PCT * ciclo + 0.5)
    clima = n["clima"]
    cum, gd_corte, hit = 0.0, 0.0, None
    d = emergencia + dt.timedelta(days=1)
    fim = referencia + dt.timedelta(days=HORIZONTE)
    while d <= fim:
        t = real.get(d) if d <= corte else None
        if t is None:
            t = clima.get("02-28" if d.month == 2 and d.day == 29 else d.strftime("%m-%d"))
        if t is not None:
            cum += grausdia.gd_do_dia(t[0], t[1], tbase, teto)
        if hit is None and cum >= n["gd_alvo"]:
            hit = d
            if d > corte:
                break
        d += dt.timedelta(days=1)
    # graus-dia da emergência até o corte: da safra (clima normal onde falta temperatura) e o que a normal daria
    gd_corte = norm_corte = 0.0
    d = emergencia + dt.timedelta(days=1)
    while d <= corte:
        k = "02-28" if d.month == 2 and d.day == 29 else d.strftime("%m-%d")
        tn = clima.get(k)
        t = real.get(d) or tn
        if t is not None:
            gd_corte += grausdia.gd_do_dia(t[0], t[1], tbase, teto)
        if tn is not None:
            norm_corte += grausdia.gd_do_dia(tn[0], tn[1], tbase, teto)
        d += dt.timedelta(days=1)
    bruto = (hit - referencia).days if hit else HORIZONTE
    desloc = max(-cap, min(cap, bruto))
    return {"data": (referencia + dt.timedelta(days=desloc)).isoformat(), "deslocamento": desloc, "bruto": bruto,
            "limitado": desloc != bruto, "teto_dias": cap, "gd_alvo": n["gd_alvo"], "gd_real_corte": round(gd_corte, 1), "gd_normal_corte": round(norm_corte, 1),
            "anos": n["anos"], "alerta_calendario": referencia.isoformat()}


def resolver(hist, cadastro, p):
    """hist: talhão ou '*' -> {data: (tmin, tmax)} de vários anos. Devolve talhão -> {"gd_alvo", "anos", "min", "max",
    "clima"} só para quem tem anos suficientes (o resto fica sem ajuste)."""
    saida, cache = {}, {}
    for t, reg in cadastro.items():
        serie = hist.get(t) or hist.get("*")
        if not serie:
            continue
        cal = cal_mod.calendario(reg, p["ciclo_desde"], p["dias_emerg"], p["antecedencia"], p["faixa"], p["previa"],
                                 p["bloqueio"], p["idade_max"])
        r = gd_alvo(serie, cal["emergencia"], cal["referencia"], p["tbase"], p["tteto"], p["max_falhas_clima"])
        if not r:
            continue
        if id(serie) not in cache:
            cache[id(serie)] = {k: list(v) for k, v in clima_normal(serie).items()}
        saida[t] = {"gd_alvo": r["gd"], "anos": r["anos"], "min": r["min"], "max": r["max"], "clima": cache[id(serie)]}
    return saida
