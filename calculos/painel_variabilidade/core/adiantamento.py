# -*- coding: utf-8 -*-
"""Ordem de colheita (1º = mais adiantado). A data manda: alerta = plantio (ou emergência) + ciclo − antecedência,
ajustado pelo clima da safra (graus-dia contra a normal de 10 a 20 anos, teto de ±10% do ciclo; core/normal.py).
A imagem só desempata datas iguais e sinaliza discordância. Sinal da imagem = quanto a mediana do índice
já caiu desde o maior valor do próprio talhão. Proposta não validada em campo.
Quando a imagem indica maturação ANTES do que a data prevê, o talhão ganha "verificar": pedido de conferência no campo
(a ordem não muda). Pede quando há imagem recente, o alerta ainda não chegou e (a) o índice já caiu QUEDA_VERIFICAR %
ou mais desde o pico ("queda") ou (b) a imagem o põe bem à frente dos outros do que a data põe ("grupo").
A tela (painel.html, função calcularOrdem) repete esta regra."""
import datetime as dt
import math

QUEDA_VERIFICAR = 30.0  # queda (%) do índice desde o pico que pede verificação no campo; proposta, ainda sem validação

FAIXAS = ("adiantado", "intermediario", "atrasado")  # terços da ordem; mesmos nomes das zonas


def sinal(r, indice):
    """{queda (%), data, data_pico, idade} ou None. Só imagens válidas (as suspeitas ficam fora)."""
    campo = indice + "_med"
    v = [m for m in r.get("cenas", []) if m.get("valida") and m.get(campo) is not None]
    if len(v) < 2:
        return None
    pico = max(v, key=lambda m: m[campo])
    ult = v[-1]
    if pico[campo] <= 0:
        return None
    idade = (dt.date.fromisoformat(r["dados_ate"]) - dt.date.fromisoformat(ult["data"])).days
    return {"queda": math.floor(1000.0 * (pico[campo] - ult[campo]) / pico[campo] + 0.5) / 10.0,  # igual à tela
            "data": ult["data"], "data_pico": pico["data"], "idade": idade}


def ordem(resultados, indice="ndre", idade_max=35):
    """talhao -> {lugar, de, faixa, alerta, sinal, posicao_imagem, imagem_de, diverge}.
    Uma ordem por safra + cultura; todos entram, com ou sem imagem e em qualquer situação de prazo."""
    grupos = {}
    for t, r in resultados.items():
        k = (str(r.get("safra", "")).strip().casefold(), str(r.get("cultura", "")).strip().casefold())
        grupos.setdefault(k, []).append(t)
    saida = {}
    for ts in grupos.values():
        sinais = {t: sinal(resultados[t], indice) for t in ts}
        alerta = {t: resultados[t].get("alerta_ajustado") or resultados[t]["calendario"]["referencia"] for t in ts}
        recentes = [t for t in ts if sinais[t] and sinais[t]["idade"] <= idade_max]
        chave = {t: (alerta[t], -sinais[t]["queda"] if t in recentes else 1.0) for t in ts}
        # para o aviso: quantos dias faltavam para o alerta na data da própria imagem
        # (no teste histórico cada talhão é visto até uma data diferente)
        falta = {t: (dt.date.fromisoformat(alerta[t]) - dt.date.fromisoformat(sinais[t]["data"])).days for t in recentes}
        limiar = max(2, int(math.ceil(len(recentes) / 3.0)))
        for t in ts:
            lugar = 1 + sum(1 for o in ts if chave[o] < chave[t])
            pos_img = diverge = None
            if t in recentes:
                pos_img = 1 + sum(1 for o in recentes if sinais[o]["queda"] > sinais[t]["queda"])
                pos_data = 1 + sum(1 for o in recentes if falta[o] < falta[t])
                if len(recentes) >= 3 and abs(pos_data - pos_img) >= limiar:
                    diverge = "mais" if pos_data > pos_img else "menos"
            verificar = motivo = None
            ate = dt.date.fromisoformat(resultados[t]["dados_ate"])
            if t in recentes and (dt.date.fromisoformat(alerta[t]) - ate).days > 0:
                if sinais[t]["queda"] >= QUEDA_VERIFICAR:
                    motivo = "queda"
                elif diverge == "mais":
                    motivo = "grupo"
            saida[t] = {"verificar": motivo is not None, "verificar_motivo": motivo, "lugar": lugar, "de": len(ts),
                        "faixa": FAIXAS[(lugar - 1) * 3 // len(ts)] if len(ts) >= 3 else None,
                        "alerta": alerta[t], "alerta_calendario": resultados[t]["calendario"]["referencia"],
                        "deslocamento": (dt.date.fromisoformat(alerta[t]) -
                                         dt.date.fromisoformat(resultados[t]["calendario"]["referencia"])).days,
                        "sinal": sinais[t], "posicao_imagem": pos_img,
                        "imagem_de": len(recentes), "diverge": diverge}
    return saida
