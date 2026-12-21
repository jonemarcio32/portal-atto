# -*- coding: utf-8 -*-
"""Data da primeira entrada por graus-dia: clima real até o corte, previsão logo depois, normal no resto.

Puro (sem QGIS). Série = {date: (tmin, tmax)}; normal = {'MM-DD': (tmin, tmax)}.
"""
import datetime as dt

from . import grausdia

HORIZONTE = 90


def gd_entre(serie, emergencia, data, base=10.0, teto=None):
    """Graus-dia dos dias emergência+1 até `data` (inclusive); dia sem dado não soma."""
    total, d = 0.0, emergencia + dt.timedelta(days=1)
    while d <= data:
        if d in serie:
            total += grausdia.gd_do_dia(serie[d][0], serie[d][1], base, teto)
        d += dt.timedelta(days=1)
    return round(total, 1)


def _normal_do_dia(normal, d):
    return normal.get("02-28" if d.month == 2 and d.day == 29 else d.strftime("%m-%d"))


def prever_data(emergencia, gd_alvo, real, normal, corte, previsao=None, base=10.0, teto=None, horizonte=HORIZONTE):
    """Dia em que os graus-dia acumulados chegam a gd_alvo.
    Até `corte` usa `real`; depois, `previsao` (se houver o dia) e, onde faltar, o `normal`."""
    previsao = previsao or {}
    cum, d = 0.0, emergencia + dt.timedelta(days=1)
    fim = max(corte, emergencia) + dt.timedelta(days=horizonte)
    while d <= fim:
        t = real.get(d) if d <= corte else (previsao.get(d) or _normal_do_dia(normal, d))
        if t is None and d <= corte:
            t = previsao.get(d) or _normal_do_dia(normal, d)   # buraco no dado real: usa normal
        if t is not None:
            cum += grausdia.gd_do_dia(t[0], t[1], base, teto)
        if cum >= gd_alvo:
            return {"data": d, "dias_do_corte": (d - corte).days, "gd_corte_ate": round(cum, 1)}
        d += dt.timedelta(days=1)
    return None
