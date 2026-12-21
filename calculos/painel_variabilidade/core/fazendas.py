# -*- coding: utf-8 -*-
"""Seleção das fazendas de interesse (grupo de comparação)."""


def chave(nome):
    return str(nome or "").strip().casefold()


def listar(cadastro):
    """[(nome, nº de talhões)] em ordem alfabética; grafias que só diferem em caixa ou espaço contam juntas."""
    nomes, n = {}, {}
    for reg in cadastro.values():
        k = chave(reg.get("fazenda"))
        if not k:
            continue
        nomes.setdefault(k, str(reg["fazenda"]).strip())
        n[k] = n.get(k, 0) + 1
    return [(nomes[k], n[k]) for k in sorted(nomes)]


def filtrar(cadastro, marcadas):
    """Sem nada marcado, devolve tudo."""
    quero = {chave(f) for f in marcadas or []} - {""}
    if not quero:
        return dict(cadastro)
    return {t: r for t, r in cadastro.items() if chave(r.get("fazenda")) in quero}
