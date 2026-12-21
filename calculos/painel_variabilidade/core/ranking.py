# -*- coding: utf-8 -*-
"""Ranking 1º, 2º, 3º dos talhões pela amplitude na cena do alerta (1º = mais desuniforme).
Vale para qualquer situação de prazo. A tela (painel.html, função lugares) repete esta regra."""


def mediana(v):
    v = sorted(v)
    n = len(v)
    return None if not n else (v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0)


def lugares(resultados, indice="ndre", ignorar_cultivar=False, tol_gd=100.0):
    """talhao -> {lugar, de, bloco, fora_fase} ou None (sem número).
    Um ranking por safra + cultura + cultivar. Empate divide o lugar.
    fora_fase: graus-dia da cena a mais de tol_gd da mediana do bloco."""
    campo = "amp_" + indice
    blocos, saida = {}, {t: None for t in resultados}
    for t, r in resultados.items():
        if not r["cena"] or r["cena"].get(campo) is None:
            continue
        nomes = [r.get("safra", ""), r.get("cultura", "")] + ([] if ignorar_cultivar else [r.get("cultivar", "")])
        blocos.setdefault(tuple(str(n).strip().casefold() for n in nomes), []).append(t)
    for ts in blocos.values():
        valores = {t: resultados[t]["cena"][campo] for t in ts}
        gds = {t: resultados[t]["cena"].get("gd") for t in ts}
        meio = mediana([g for g in gds.values() if g is not None])
        r0 = resultados[ts[0]]
        nome = " · ".join(n for n in (r0.get("safra", ""), r0.get("cultura", ""),
                                      "" if ignorar_cultivar else r0.get("cultivar", "")) if n)
        for t in ts:
            saida[t] = {"lugar": 1 + sum(1 for v in valores.values() if v > valores[t]), "de": len(ts),
                        "bloco": nome,
                        "fora_fase": gds[t] is None or meio is None or abs(gds[t] - meio) > tol_gd}
    return saida
