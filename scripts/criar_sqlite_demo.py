#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cria um SQLite de DEMONSTRAÇÃO (dados fictícios, 3 execuções) com o código do plugin — para os testes do portal.
Uso: python scripts/criar_sqlite_demo.py saida.sqlite"""
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, "calculos"))

from painel_variabilidade.core import analise, banco, demo  # noqa: E402


def main(saida):
    if os.path.exists(saida):
        os.remove(saida)
    d = demo.gerar()
    b = banco.Banco(saida)
    poligonos = {t: [[list(p) for p in pts]] for t, pts in d["poligonos"].items()}
    for corte in demo.CORTES:
        p = dict(analise.PADRAO)
        res = analise.analisar(d["cadastro"], d["pontos"], d["medidas"], d["clima"], corte, p)
        b.salvar(res, corte, "demo", "demonstração (dados fictícios)", p, {"poligonos": poligonos, "demo": True})
    print("Criado %s (%d execuções, %d talhões)" % (saida, len(demo.CORTES), len(d["cadastro"])))


if __name__ == "__main__":
    main(sys.argv[1])
