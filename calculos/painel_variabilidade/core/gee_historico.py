# -*- coding: utf-8 -*-
"""Série longa de temperatura (para a normal climática) em blocos pequenos, para não estourar o limite do Earth Engine."""
import datetime as dt

BLOCO_ANOS = 3


def temperatura_historica(ee, celula, ano_ini, ano_fim, buscar):
    """{data: (tmin, tmax)} de 1/1/ano_ini a 31/12/ano_fim. buscar(ee, celula, ini, fim) é gee.temperatura_era5.
    Um bloco que falha é pulado (o ano que depender dele fica de fora da normal, sem derrubar os outros)."""
    saida = {}
    for a in range(ano_ini, ano_fim + 1, BLOCO_ANOS):
        try:
            saida.update(buscar(ee, celula, dt.date(a, 1, 1), dt.date(min(a + BLOCO_ANOS - 1, ano_fim), 12, 31)))
        except Exception:
            continue
    return saida
