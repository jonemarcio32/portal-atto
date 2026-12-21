# -*- coding: utf-8 -*-
"""Imagens que existem no Earth Engine mas não deixaram nenhum pixel do talhão (nuvem, sombra, filtros).
O coletor as guarda como "vazia" para a Ficha mostrar por que a imagem do dia não entrou."""
import datetime as dt

MOTIVO = "0% do talhão visível (nuvem, sombra ou filtro de qualidade): não entra no cálculo"


def cena_vazia(data, sensor=None):
    c = {"data": data, "n_pix": 0, "pct_obs": 0.0, "vazia": True}
    if sensor:
        c["sensor"] = sensor
    return c


def sem_vazias(medidas):
    return [m for m in medidas if not m.get("vazia")]


def listar(medidas, inicio, corte):
    """Imagens sem dado entre `inicio` e `corte` (datas), em ordem, com sensor e motivo."""
    saida = []
    for m in sorted(medidas, key=lambda x: (x["data"], x.get("sensor") or "")):
        if not m.get("vazia"):
            continue
        if inicio <= dt.date.fromisoformat(m["data"]) <= corte:
            saida.append({"data": m["data"], "sensor": m.get("sensor") or "S2", "pct_obs": 0.0, "motivo": MOTIVO})
    return saida
