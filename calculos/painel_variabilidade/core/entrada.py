# -*- coding: utf-8 -*-
"""Data estimada da PRIMEIRA ENTRADA da colheitadeira (0.22.0, versão de teste).

Puro Python (sem QGIS, sem numpy, sem scikit-learn): o modelo (árvores de regressão com gradiente) fica em
modelo_entrada.json e é avaliado aqui. Cada imagem útil (>= 50% do talhão observado) prevê quantos dias faltam; a data
estimada vem da imagem mais recente até o dia de corte. A faixa é a distribuição do erro de validação fora da região de
treino, por faixa de dias previstos. Sem imagem, usa a média de dias da emergência até a entrada da cultivar.
"""
import datetime as dt
import json
import math
import os

_ARQ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modelo_entrada.json")
_CACHE = {}
MIN_OBS = 50.0
FASE_MIN = 0.85     # a imagem só decide a data quando já passou desta fração do ciclo (dias desde a emergência / ciclo)
IDADE_AVISO = 14  # dias: imagem base mais velha que isto = estimativa menos firme (continua valendo; o clima desde a imagem entra por entrada_clima)


def carregar_modelo(caminho=None):
    caminho = caminho or _ARQ
    if caminho not in _CACHE:
        with open(caminho, encoding="utf-8") as f:
            _CACHE[caminho] = json.load(f)
    return _CACHE[caminho]


def _nan(v):
    return v is None or (isinstance(v, float) and math.isnan(v))


def prever_dias(modelo, x):
    """Dias que faltam até a entrada, dado o dicionário de variáveis de uma imagem."""
    v = [modelo["nan"] if _nan(x.get(k)) else float(x[k]) for k in modelo["chaves"]]
    total = modelo["init"]
    for a in modelo["arvores"]:
        i = 0
        while a["l"][i] != -1:
            i = a["l"][i] if v[a["f"][i]] <= a["t"][i] else a["r"][i]
        total += modelo["lr"] * a["v"][i]
    return total


def _dias_cultivar(modelo, cultivar):
    d = modelo["cultivar_dias"].get(cultivar)
    return (d, True) if d is not None else (modelo["media_geral"], False)


def _faixa(modelo, rem):
    for f in modelo["faixas"]:
        if f["ate"] is None or rem < f["ate"]:
            return f["p10"], f["p90"]
    return modelo["faixas"][-1]["p10"], modelo["faixas"][-1]["p90"]


def _iso(d):
    return d.isoformat()


def estimar(cenas, emergencia, cultivar, corte, modelo=None, min_obs=MIN_OBS, ciclo=None):
    """cenas: medidas brutas do talhão (data, pct_obs, ndvi_med, ndmi_med, ndre_med, sensor).
    Devolve dict serializável: data, faixa_ini, faixa_fim, dias_restantes (a partir do corte), base ('imagem' ou
    'calendario'), imagem_data, imagem_sensor, dias_desde_imagem, n_imagens, aviso."""
    modelo = modelo or carregar_modelo()
    dias_cult, conhecida = _dias_cultivar(modelo, cultivar)
    aviso = "" if conhecida else "cultivar com poucos talhões no treino: usando a média geral"
    uteis = sorted(
        [c for c in cenas if c.get("pct_obs", 0) >= min_obs and c.get("ndvi_med") is not None
         and emergencia <= dt.date.fromisoformat(c["data"]) <= corte],
        key=lambda c: (c["data"], c.get("sensor") or ""))
    cedo = None
    if uteis and ciclo:
        dae_ult = (dt.date.fromisoformat(uteis[-1]["data"]) - emergencia).days
        if dae_ult < FASE_MIN * ciclo:
            cedo = ("imagem de %s com %d dias de emergida (%d%% do ciclo): cedo demais para o modelo "
                    "(vale a partir de %d%%); usando o calendário da cultivar"
                    % (dt.date.fromisoformat(uteis[-1]["data"]).strftime("%d/%m"), dae_ult, round(100.0 * dae_ult / ciclo),
                       round(100 * FASE_MIN)))
    if not uteis or cedo:
        data = emergencia + dt.timedelta(days=int(round(dias_cult)))
        fc = modelo["faixa_calendario"]
        return {"data": _iso(data), "faixa_ini": _iso(data + dt.timedelta(days=int(round(fc["p10"])))),
                "faixa_fim": _iso(data + dt.timedelta(days=int(round(fc["p90"])))), "dias_restantes": (data - corte).days,
                "base": "calendario", "imagem_data": None, "imagem_sensor": None, "dias_desde_imagem": None,
                "n_imagens": len(uteis) if cedo else 0,
                "aviso": (aviso + "; " if aviso else "") + (cedo or "sem imagem útil: só o calendário da cultivar"),
                "modelo": modelo.get("versao")}
    ant = uteis[-2] if len(uteis) > 1 else None
    c = uteis[-1]
    d = dt.date.fromisoformat(c["data"])
    s2 = c.get("sensor") in (None, "S2")
    dae = (d - emergencia).days
    x = {"dae": dae, "ndvi": c["ndvi_med"], "ndmi": c.get("ndmi_med"), "ndre": c.get("ndre_med") if s2 else None,
         "s2": 1 if s2 else 0, "cal": dias_cult - dae, "dndvi": None, "dndmi": None}
    if ant is not None:
        gap = max(1, (d - dt.date.fromisoformat(ant["data"])).days)
        x["dndvi"] = (c["ndvi_med"] - ant["ndvi_med"]) / gap
        if ant.get("ndmi_med") is not None:
            x["dndmi"] = ((c.get("ndmi_med") or float("nan")) - ant["ndmi_med"]) / gap
    rem = prever_dias(modelo, x)
    p10, p90 = _faixa(modelo, rem)
    data = d + dt.timedelta(days=int(round(max(rem, 0.0))))
    idade = (corte - d).days
    if idade > IDADE_AVISO:
        aviso = (aviso + "; " if aviso else "") + "imagem base com %d dias (nuvem nas imagens mais novas): estimativa menos firme" % idade
    return {"data": _iso(data), "faixa_ini": _iso(data + dt.timedelta(days=int(round(p10)))),
            "faixa_fim": _iso(data + dt.timedelta(days=int(round(p90)))), "dias_restantes": (data - corte).days,
            "base": "imagem", "imagem_data": c["data"], "imagem_sensor": c.get("sensor") or "S2",
            "dias_desde_imagem": (corte - d).days, "n_imagens": len(uteis), "aviso": aviso, "modelo": modelo.get("versao")}
