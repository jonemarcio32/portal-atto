# -*- coding: utf-8 -*-
"""Quais talhões já têm mapa de zonas para imprimir, e qual conjunto o usuário pediu (talhão, fazenda ou seleção).
Não calcula nada: só lê o que o painel já guardou na conferência de cada talhão."""
import os
import re
import unicodedata

from . import fase, liberacao



def _natural(v):
    return [(0, int(x), "") if x.isdigit() else (1, 0, x.lower()) for x in re.split(r"(\d+)", str(v)) if x]


def prontos(resultados, conferencias):
    """talhao -> {talhao, fazenda, gpkg, pasta, classes, ancora, dados_ate}. Só talhão do cálculo com zonas geradas
    e com o arquivo zonas.gpkg ainda na pasta."""
    saida = {}
    for t, r in resultados.items():
        z = (conferencias.get(t) or {}).get("zonas") or {}
        pasta = z.get("pasta") or ""
        gpkg = os.path.join(pasta, "zonas.gpkg") if pasta else ""
        if z.get("situacao") != "geradas" or not gpkg or not os.path.exists(gpkg):
            continue
        lib = liberacao.avaliar(fase.avaliar(r.get("cenas"), r.get("dados_ate")), r.get("sentinela"))
        saida[t] = {"talhao": t, "fazenda": r.get("fazenda") or "", "gpkg": gpkg, "pasta": pasta,
                    "classes": list(z.get("classes") or []), "ancora": conferencias[t].get("ancora_escolhida"),
                    "dados_ate": r.get("dados_ate"), "liberada": lib["liberada"],
                    "aviso_fase": "" if lib["liberada"] else lib["texto"]}
    return saida


def aviso_regioes(itens):
    """Texto de alerta para o PDF quando algum talhão ainda não indica maturação; vazio se todos estão liberados."""
    nomes = [x["talhao"] for x in itens if x.get("liberada") is False]
    if not nomes:
        return ""
    return ("ATENÇÃO: talhão(ões) %s ainda sem sinal de maturação. As regiões mostram diferença de vigor, não quem colhe "
            "primeiro. Confirme no campo." % ", ".join(nomes))


def para_a_pagina(pronto):
    """O que a página precisa para habilitar os botões (sem caminhos de arquivo)."""
    return {t: {"fazenda": x["fazenda"], "ancora": x["ancora"], "zonas": len(x["classes"])} for t, x in pronto.items()}


def escolher(pronto, escopo, t=None, fazenda=None, talhoes=None):
    """Lista de itens (ordem natural do talhão) para o escopo pedido; só entra quem está pronto."""
    if escopo == "talhao":
        nomes = [t] if t in pronto else []
    elif escopo == "fazenda":
        nomes = [k for k, x in pronto.items() if x["fazenda"] == fazenda]
    elif escopo == "selecionados":
        nomes = [k for k in (talhoes or []) if k in pronto]
    else:
        nomes = []
    return [pronto[k] for k in sorted(set(nomes), key=_natural)]


def _limpo(texto):
    s = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")


def nome_arquivo(escopo, fazenda, talhao, carimbo, modo="completo"):
    alvo = _limpo(fazenda) if escopo == "fazenda" and fazenda else (_limpo(talhao) if talhao else "selecao")
    return "Zonas_%s%s%s_%s.pdf" % ("campo_" if modo == "campo" else "", "talhao_" if escopo == "talhao" else "", alvo, carimbo)
