# -*- coding: utf-8 -*-
import sys, os, datetime as dt
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", ".."))
from painel_variabilidade.core import entrada_clima as C

D = dt.date
ENT = {"data": "2026-12-16", "faixa_ini": "2026-12-12", "faixa_fim": "2026-12-22", "dias_restantes": 10, "base": "imagem",
       "imagem_data": "2026-11-13", "imagem_sensor": "S2", "dias_desde_imagem": 23, "n_imagens": 5, "aviso": "", "modelo": 1}


def _serie(a, b, t):
    d, s = a, {}
    while d <= b:
        s[d] = t
        d += dt.timedelta(days=1)
    return s


NORMAL = {(D(2026, 1, 1) + dt.timedelta(days=i)).strftime("%m-%d"): (18.0, 30.0) for i in range(365)}   # 14 GD/dia


def test_clima_igual_ao_normal_nao_muda_a_data():
    r = C.continuar(ENT, _serie(D(2026, 11, 14), D(2026, 12, 6), (18.0, 30.0)), NORMAL, D(2026, 12, 6))
    assert r["data"] == ENT["data"] and r["clima"]["deslocamento"] == 0


def test_mais_quente_adianta():
    r = C.continuar(ENT, _serie(D(2026, 11, 14), D(2026, 12, 6), (20.0, 34.0)), NORMAL, D(2026, 12, 6))
    assert r["data"] < ENT["data"] and r["clima"]["deslocamento"] < 0
    assert (D.fromisoformat(r["faixa_fim"]) - D.fromisoformat(r["faixa_ini"])).days == 10


def test_mais_frio_atrasa():
    r = C.continuar(ENT, _serie(D(2026, 11, 14), D(2026, 12, 6), (16.0, 26.0)), NORMAL, D(2026, 12, 6))
    assert r["data"] > ENT["data"] and r["dias_restantes"] == (D.fromisoformat(r["data"]) - D(2026, 12, 6)).days


def test_previsao_conta_depois_do_corte_e_chuva_so_informa():
    s = _serie(D(2026, 11, 14), D(2026, 12, 6), (18.0, 30.0))
    prev = _serie(D(2026, 12, 7), D(2026, 12, 20), (22.0, 36.0))
    r = C.continuar(ENT, s, NORMAL, D(2026, 12, 6), previsao=prev, chuva={D(2026, 11, 20): 12.5, D(2026, 12, 1): 7.5})
    assert r["clima"]["dias_previsao"] > 0 and r["data"] < ENT["data"]
    assert r["clima"]["chuva_mm_desde_imagem"] == 20.0
    r2 = C.continuar(ENT, s, NORMAL, D(2026, 12, 6), previsao=prev)
    assert r2["data"] == r["data"]


def test_sem_imagem_ou_calendario_devolve_igual():
    cal = dict(ENT, base="calendario", imagem_data=None)
    assert C.continuar(cal, {}, NORMAL, D(2026, 12, 6)) is cal
