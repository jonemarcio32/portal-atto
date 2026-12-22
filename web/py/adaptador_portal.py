# -*- coding: utf-8 -*-
"""Adaptador do portal: roda o código ORIGINAL do plugin Painel de Variabilidade (core/banco.py e core/pagina.py),
sem alterá-lo, sobre um SQLite montado em modo somente leitura. Devolve o HTML do painel do plugin.

O Banco original cria tabelas e gatilhos ao abrir; aqui isso é desligado e a conexão é só de leitura."""
import sqlite3

from painel_variabilidade.core import banco as _banco
from painel_variabilidade.core import pagina as _pagina


class BancoSomenteLeitura(_banco.Banco):
    def __init__(self, caminho):
        self.caminho = caminho  # não executa o esquema (nada é gravado)

    def _con(self):
        return sqlite3.connect("file:%s?mode=ro&immutable=1" % self.caminho, uri=True)


def gerar_painel(caminho, execucao=None):
    """HTML do painel (modo "todas as execuções": o seletor de execução funciona dentro da própria página)."""
    b = BancoSomenteLeitura(caminho)
    execs = b.execucoes()
    if not execs:
        raise ValueError("O banco não tem nenhuma execução (análise).")
    eid = int(execucao) if execucao else execs[-1]["id"]
    ent = b.entradas(eid)
    dados = _pagina.montar_dados(b, eid, ent.get("poligonos"), ent.get("zonas"), demo=False, embutido=False,
                                 todas=len(execs) > 1)
    return _pagina.montar_html(dados)
