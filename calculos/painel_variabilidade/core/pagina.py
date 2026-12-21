# -*- coding: utf-8 -*-
"""Monta o HTML do painel com os dados embutidos (funciona sem internet)."""
import io
import json
import os

from . import fase, homogeneidade, impressao, liberacao, plano, resumo

MODELO = os.path.join(os.path.dirname(__file__), "..", "ui", "painel.html")


def montar_dados(banco, eid, poligonos, zonas=None, demo=False, embutido=False,
                 selecionado=None, todas=False, estado=None):
    execs = banco.execucoes()
    atual = [e for e in execs if e["id"] == eid][0]
    entradas = banco.entradas(eid)
    resultados = banco.resultados(eid)
    conferencias = banco.conferencias(eid)
    indice = atual["parametros"].get("indice", "ndre")
    idade_max = atual["parametros"].get("idade_max", 35)
    frases, vimos = resumo.frases_e_vimos(resultados, indice, idade_max)
    anteriores = [e for e in execs if e["id"] < eid]
    ant = anteriores[-1] if anteriores else None
    resumo_dia = resumo.resumo_do_dia(
        resultados, banco.resultados(ant["id"]) if ant else None, indice, idade_max,
        (ant["parametros"].get("indice", "ndre") if ant else None), (ant["parametros"].get("idade_max", 35) if ant else None),
        atual["parametros"].get("horizonte_olhar", resumo.HORIZONTE_OLHAR))
    resumo_dia["anterior_corte"] = ant["data_corte"] if ant and resumo_dia["tem_anterior"] else None
    dados = {
        "meta": {"execucao": eid, "corte": atual["data_corte"], "origem": atual["origem"],
                 "parametros": atual["parametros"], "demo": demo, "embutido": embutido,
                 "recalculavel": bool(not demo and "cadastro" in entradas)},
        "execucoes": [{"id": e["id"], "data_corte": e["data_corte"]} for e in execs],
        "talhoes": resultados, "poligonos": poligonos or {}, "zonas": zonas or {},
        "historico": banco.historico(atual["parametros"]["indice"]),
        "conferencias": conferencias, "validacoes": banco.validacoes(eid), "selecionado": selecionado, "estado": estado,
        "areas": plano.areas(dict(entradas, poligonos=entradas.get("poligonos") or poligonos or {})),
        "resumo_dia": resumo_dia, "frases": frases, "vimos": vimos,
        "impressao": impressao.para_a_pagina(impressao.prontos(resultados, conferencias)),
        "fase": {t: fase.avaliar(r.get("cenas"), r.get("dados_ate"), atual["parametros"].get("min_obs", 50.0))
                 for t, r in resultados.items()},
        "liberacao": {t: liberacao.avaliar(fase.avaliar(r.get("cenas"), r.get("dados_ate"), atual["parametros"].get("min_obs", 50.0)),
                                           r.get("sentinela")) for t, r in resultados.items()},
        "ranking_homog": homogeneidade.ranking(
            resultados, plano.areas(dict(entradas, poligonos=entradas.get("poligonos") or poligonos or {})), atual["parametros"]),
        "plano_zonas": plano.zonas_do_painel(conferencias, resultados, "ndmi", os.path.splitext(banco.caminho)[0] + "_mapas"),
    }
    if todas:
        dados["todas"] = {e["id"]: banco.resultados(e["id"]) for e in execs}
    return dados


def montar_html(dados):
    with io.open(MODELO, encoding="utf-8") as f:
        modelo = f.read()
    j = json.dumps(dados, ensure_ascii=False, separators=(",", ":"))
    j = j.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return modelo.replace("/*DADOS*/", j, 1)
