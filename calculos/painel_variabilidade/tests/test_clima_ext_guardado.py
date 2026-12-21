# -*- coding: utf-8 -*-
import datetime as dt

import pytest

from painel_variabilidade.core import banco as banco_mod, recalculo


def _base(tmp_path):
    b = banco_mod.Banco(str(tmp_path / "t.sqlite"))
    eid = b.salvar({"1": {"talhao": "1"}, "2": {"talhao": "2"}}, dt.date(2026, 12, 1), "0.27.0", "teste",
                   {"ciclo_desde": "emergencia"}, {"cadastro": {"1": {}}, "pontos": {"1": [0, 0]}})
    return b, eid


def test_guarda_serie_sem_mudar_resultados(tmp_path):
    b, eid = _base(tmp_path)
    serie = {"1": {"2026-11-01": [3.0, 20.0, "real"]}}
    resumo = {"1": {"dias": 1, "real": 1, "previsao": 0, "faltam": 0, "falta_ini": None, "falta_fim": None}}
    novo = recalculo.com_clima_ext(b, eid, serie, resumo, "0.27.0")
    assert novo != eid
    assert b.entradas(novo)["clima_ext"] == serie
    assert b.resultados(novo) == b.resultados(eid)
    assert "clima_ext" not in b.entradas(eid)          # a execução anterior não muda


def test_sem_nenhum_talhao_com_dado_avisa(tmp_path):
    b, eid = _base(tmp_path)
    with pytest.raises(ValueError):
        recalculo.com_clima_ext(b, eid, {"9": {"2026-11-01": [1, 1, "real"]}}, {}, "0.27.0")
