# -*- coding: utf-8 -*-
"""Base local SQLite. Cada cálculo é uma execução nova; nada é sobrescrito."""
import datetime as dt
import json
import sqlite3

ESQUEMA = """
CREATE TABLE IF NOT EXISTS execucao(id INTEGER PRIMARY KEY AUTOINCREMENT, criado TEXT, data_corte TEXT,
  versao TEXT, origem TEXT, parametros TEXT, entradas TEXT);
CREATE TABLE IF NOT EXISTS resultado(execucao INTEGER, talhao TEXT, dados TEXT, PRIMARY KEY(execucao, talhao));
CREATE TABLE IF NOT EXISTS conferencia(id INTEGER PRIMARY KEY AUTOINCREMENT, execucao INTEGER, talhao TEXT,
  criado TEXT, dados TEXT);
CREATE TABLE IF NOT EXISTS validacao(id INTEGER PRIMARY KEY AUTOINCREMENT, execucao INTEGER, talhao TEXT,
  data_imagem TEXT, criado TEXT, observacao TEXT);
CREATE TABLE IF NOT EXISTS cache_coleta(chave TEXT PRIMARY KEY, talhao TEXT, ate TEXT, criado TEXT, dados TEXT);
CREATE TRIGGER IF NOT EXISTS trava_resultado BEFORE UPDATE ON resultado
  BEGIN SELECT RAISE(ABORT, 'resultado travado'); END;
CREATE TRIGGER IF NOT EXISTS trava_execucao BEFORE UPDATE ON execucao
  BEGIN SELECT RAISE(ABORT, 'execução travada'); END;
"""


class Banco(object):
    def __init__(self, caminho):
        self.caminho = caminho
        with self._con() as c:
            c.executescript(ESQUEMA)
        c.close()

    def _con(self):
        return sqlite3.connect(self.caminho)

    def _consulta(self, sql, args=()):
        c = self._con()
        try:
            return c.execute(sql, args).fetchall()
        finally:
            c.close()

    def salvar(self, resultados, corte, versao, origem, parametros, entradas=None):
        c = self._con()
        try:
            with c:
                cur = c.execute(
                    "INSERT INTO execucao(criado,data_corte,versao,origem,parametros,entradas) VALUES(?,?,?,?,?,?)",
                    (dt.datetime.now().isoformat(timespec="seconds"), corte.isoformat(), versao, origem,
                     json.dumps(parametros), json.dumps(entradas or {})))
                eid = cur.lastrowid
                c.executemany("INSERT INTO resultado VALUES(?,?,?)",
                              [(eid, t, json.dumps(r, ensure_ascii=False)) for t, r in resultados.items()])
            return eid
        finally:
            c.close()

    def cache_ler(self, chave):
        """(criado, ate, dados) ou None."""
        r = self._consulta("SELECT criado,ate,dados FROM cache_coleta WHERE chave=?", (chave,))
        return (r[0][0], r[0][1], json.loads(r[0][2])) if r else None

    def cache_gravar(self, chave, talhao, ate, dados):
        c = self._con()
        try:
            with c:
                c.execute("INSERT OR REPLACE INTO cache_coleta VALUES(?,?,?,?,?)",
                          (chave, talhao, str(ate), dt.datetime.now().isoformat(timespec="seconds"), json.dumps(dados)))
        finally:
            c.close()

    def execucoes(self):
        cols = ("id", "criado", "data_corte", "versao", "origem", "parametros")
        linhas = self._consulta("SELECT %s FROM execucao ORDER BY id" % ",".join(cols))
        saida = [dict(zip(cols, r)) for r in linhas]
        for e in saida:
            e["parametros"] = json.loads(e["parametros"])
        return saida

    def resultados(self, eid):
        return {t: json.loads(d) for t, d in
                self._consulta("SELECT talhao,dados FROM resultado WHERE execucao=?", (eid,))}

    def entradas(self, eid):
        r = self._consulta("SELECT entradas FROM execucao WHERE id=?", (eid,))
        return json.loads(r[0][0]) if r else {}

    def historico(self, indice):
        """talhao -> lista de atualizações (o que se sabia em cada data de corte)."""
        saida = {}
        for eid, corte, d in self._consulta(
                "SELECT e.id, e.data_corte, r.dados FROM resultado r JOIN execucao e ON e.id=r.execucao "
                "ORDER BY e.data_corte, e.id"):
            r = json.loads(d)
            cena = r.get("cena") or {}
            saida.setdefault(r["talhao"], []).append(
                {"execucao": eid, "corte": corte, "amp": cena.get("amp_" + indice), "med": cena.get(indice + "_med"), "indice": indice,
                 "cena": cena.get("data"), "confianca": r.get("confianca"),
                 "pos": r.get("pos_" + indice), "grupo": r["grupo"]["status"]})
        return saida

    def salvar_conferencia(self, eid, talhao, dados):
        c = self._con()
        try:
            with c:
                c.execute("INSERT INTO conferencia(execucao,talhao,criado,dados) VALUES(?,?,?,?)",
                          (eid, talhao, dt.datetime.now().isoformat(timespec="seconds"), json.dumps(dados)))
        finally:
            c.close()

    def conferencias(self, eid):
        saida = {}
        for t, criado, d in self._consulta(
                "SELECT talhao,criado,dados FROM conferencia WHERE execucao=? ORDER BY id", (eid,)):
            x = json.loads(d)
            x["criado"] = criado
            saida[t] = x
        return saida

    def salvar_validacoes(self, eid, itens, observacao=""):
        """itens: [(talhao, data da imagem)]. Registro de quem mandou manter a imagem no cálculo."""
        agora = dt.datetime.now().isoformat(timespec="seconds")
        c = self._con()
        try:
            with c:
                c.executemany("INSERT INTO validacao(execucao,talhao,data_imagem,criado,observacao) VALUES(?,?,?,?,?)",
                              [(eid, t, d, agora, observacao or "") for t, d in itens])
        finally:
            c.close()

    def validacoes(self, eid):
        cols = ("talhao", "data_imagem", "criado", "observacao")
        return [dict(zip(cols, r)) for r in self._consulta(
            "SELECT %s FROM validacao WHERE execucao=? ORDER BY id" % ",".join(cols), (eid,))]
