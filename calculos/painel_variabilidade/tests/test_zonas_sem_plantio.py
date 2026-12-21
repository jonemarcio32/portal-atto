# -*- coding: utf-8 -*-
import datetime as dt

from painel_variabilidade.core import zonas


def test_data_para_embedding_sem_plantio_usa_inicio_da_safra_da_janela():
    janela = {"SEASON": "2026-09-19", "START": "2026-11-16", "END": "2026-12-20"}
    assert zonas.data_plantio_zonas({"plantio": None}, janela) == dt.date(2026, 9, 19)
    assert zonas.data_plantio_zonas({}, janela) == dt.date(2026, 9, 19)


def test_data_para_embedding_com_plantio_usa_o_plantio():
    janela = {"SEASON": "2026-09-19"}
    assert zonas.data_plantio_zonas({"plantio": "2026-09-14"}, janela) == dt.date(2026, 9, 14)


def test_sem_janela_nao_ha_data():
    assert zonas.data_plantio_zonas({"plantio": None}, None) is None
