#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gera, em Python normal (CPython), o painel EXATO do plugin a partir do SQLite. É a REFERÊNCIA de fidelidade:
o portal tem de abrir no navegador o mesmo painel, rodando este mesmo código (via Pyodide), sem reescrever nada.

Uso (na raiz do repositório):
  python scripts/gerar_painel_referencia.py "caminho.sqlite" saida_variabilidade/painel_plugin_referencia.html
Trabalha numa CÓPIA do SQLite (o Banco do plugin tenta criar tabelas/gatilhos ao abrir)."""
import os
import shutil
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, "calculos"))

from painel_variabilidade.core import banco as B  # noqa: E402
from painel_variabilidade.core import pagina as P  # noqa: E402


def main(origem, destino):
    tmp = os.path.join(tempfile.mkdtemp(), "copia.sqlite")
    shutil.copyfile(origem, tmp)
    b = B.Banco(tmp)
    eid = b.execucoes()[-1]["id"]
    ent = b.entradas(eid)
    dados = P.montar_dados(b, eid, ent.get("poligonos"), ent.get("zonas"), demo=False, embutido=False,
                                 todas=len(b.execucoes()) > 1)
    os.makedirs(os.path.dirname(os.path.abspath(destino)), exist_ok=True)
    with open(destino, "w", encoding="utf-8") as f:
        f.write(P.montar_html(dados))
    print("Gerado: %s (%d talhões, corte %s)" % (destino, len(dados["talhoes"]), dados["meta"]["corte"]))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
