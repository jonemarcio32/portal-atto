# -*- coding: utf-8 -*-
import datetime as dt

from painel_variabilidade.core import normal as N


def _rodar(tmin, tmax):
    em = dt.date(2026, 11, 1)
    ref = em + dt.timedelta(days=105)
    corte = em + dt.timedelta(days=50)
    clima = {(em + dt.timedelta(days=i)).strftime("%m-%d"): (20.0, 30.0) for i in range(0, 200)}   # 15 GD/dia
    real = {em + dt.timedelta(days=i): (tmin, tmax) for i in range(1, 51)}
    return N.data_ajustada(real, {"gd_alvo": 15 * 105, "anos": 19, "clima": clima}, em, ref, corte, 107)


def test_graus_dia_abaixo_da_normal_atrasa():
    r = _rodar(18, 26)
    assert r["gd_real_corte"] < r["gd_normal_corte"]
    assert r["deslocamento"] > 0


def test_graus_dia_acima_da_normal_adianta():
    r = _rodar(22, 34)
    assert r["gd_real_corte"] > r["gd_normal_corte"]
    assert r["deslocamento"] < 0


def test_normal_igual_nao_muda_e_normal_do_corte_bate():
    r = _rodar(20, 30)
    assert r["deslocamento"] == 0 and r["gd_normal_corte"] == r["gd_real_corte"] == 750.0


def test_graus_dia_ate_o_corte_com_alerta_ja_passado():
    em = dt.date(2026, 1, 1)
    corte = em + dt.timedelta(days=400)
    clima = {(em + dt.timedelta(days=i)).strftime("%m-%d"): (20.0, 30.0) for i in range(0, 366)}
    real = {em + dt.timedelta(days=i): (20, 30) for i in range(1, 401)}
    r = N.data_ajustada(real, {"gd_alvo": 1575, "anos": 19, "clima": clima}, em, em + dt.timedelta(days=105), corte, 107)
    assert r["gd_real_corte"] == r["gd_normal_corte"] == 6000.0
