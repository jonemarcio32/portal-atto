# -*- coding: utf-8 -*-
"""Graus-dia acumulados desde a emergência."""
import datetime as dt

from .tabela import chave_talhao, ler_data, ler_tabela, normalizar


def gd_do_dia(tmin, tmax, base=10.0, teto=None):
    if teto is not None:
        tmin, tmax = min(tmin, teto), min(tmax, teto)
    return max(0.0, (tmin + tmax) / 2.0 - base)


def acumulado(serie, emergencia, data, base=10.0, teto=None, max_falhas=2):
    """serie: {date: (tmin, tmax)}. Devolve (gd ou None, dias preenchidos).
    Até max_falhas dias sem dado são estimados pela média dos 10 dias anteriores
    disponíveis (cobre o atraso da fonte); acima disso não há número."""
    if data < emergencia:
        return None, 0
    total, falhas, recentes = 0.0, 0, []
    d = emergencia + dt.timedelta(days=1)
    while d <= data:
        if d in serie:
            g = gd_do_dia(serie[d][0], serie[d][1], base, teto)
            total += g
            recentes = (recentes + [g])[-10:]
        else:
            falhas += 1
            if recentes:
                total += sum(recentes) / len(recentes)
            else:
                return None, falhas
        d += dt.timedelta(days=1)
    if falhas > max_falhas:
        return None, falhas
    return round(total, 1), falhas


def ler_clima_csv(caminho):
    """Colunas: data, tmin, tmax e, opcionalmente, talhao.
    Sem 'talhao', a série vale para todos (chave '*')."""
    colunas, linhas = ler_tabela(caminho)
    n = {normalizar(c): c for c in colunas}
    falta = [c for c in ("data", "tmin", "tmax") if c not in n]
    if falta:
        raise ValueError("Arquivo de temperatura sem as colunas: %s" % ", ".join(falta))
    saida = {}
    for linha in linhas:
        t = chave_talhao(linha.get(n["talhao"])) if "talhao" in n else "*"
        try:
            tmin = float(str(linha[n["tmin"]]).replace(",", "."))
            tmax = float(str(linha[n["tmax"]]).replace(",", "."))
        except (ValueError, TypeError):
            continue
        if not (-20 <= tmin <= tmax <= 60):
            continue
        saida.setdefault(t or "*", {})[ler_data(linha[n["data"]])] = (tmin, tmax)
    return saida
