# -*- coding: utf-8 -*-
"""Qual imagem alimenta as medianas por talhão do resumo (0.21.2). Sem dependência do QGIS.

Regra do Márcio (03/12): a imagem principal vale sozinha se mostrar ao menos 90% do talhão; só quando não chega a isso
entra a composição. Antes, o resumo usava sempre a imagem principal (ex.: 712 com 82% de pixels limpos)."""
import numpy as np

MIN_PIXELS = 30      # mesmo mínimo de engine.talhao_stats


def _cobertura(arr, mask):
    n = int(mask.sum())
    if arr is None or n == 0:
        return 0.0
    return 100.0 * int((mask & np.isfinite(arr)).sum()) / n


def escolher(frac_principal, min_pct, compostos, mask):
    """'composicao' ou 'principal'. frac_principal em 0–1; min_pct em % (0 desliga a regra)."""
    if not min_pct or min_pct <= 0 or frac_principal is None or not compostos:
        return "principal"
    if 100.0 * float(frac_principal) >= float(min_pct) - 1e-9:
        return "principal"
    mask = np.asarray(mask, bool)
    piso = 100.0 * float(frac_principal)
    if _cobertura(compostos.get("ndre"), mask) < piso or _cobertura(compostos.get("ndmi"), mask) < piso:
        return "principal"       # só troca se a composição enxergar pelo menos o que a imagem principal já enxerga
    return "composicao"


def stats_composto(compostos, mask):
    """Mediana e amplitude P90−P10 de NDRE e NDMI na composição, mesmas chaves de engine.talhao_stats."""
    mask = np.asarray(mask, bool)
    out = {}
    for nome in ("ndmi", "ndre"):
        a = compostos.get(nome)
        if a is None:
            continue
        v = np.asarray(a)[mask & np.isfinite(a)]
        if v.size >= MIN_PIXELS:
            out[nome + "_med_talhao"] = round(float(np.median(v)), 3)
            out["spread_" + nome] = round(float(np.percentile(v, 90) - np.percentile(v, 10)), 3)
    return out
