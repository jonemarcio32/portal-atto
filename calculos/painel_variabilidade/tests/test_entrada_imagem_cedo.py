# -*- coding: utf-8 -*-
"""Imagem cedo demais no ciclo não decide a data de entrada (o modelo só vale perto do fim do ciclo)."""
import sys, os, datetime as dt
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", ".."))
from painel_variabilidade.core import entrada as E

D = dt.date
M = E.carregar_modelo()
CULT = "M 7426 I2X"


def _cenas(em, dias):
    return [{"data": (em + dt.timedelta(days=n)).isoformat(), "pct_obs": 95.0, "ndvi_med": v, "ndmi_med": 0.3, "ndre_med": 0.5}
            for n, v in dias]


def test_imagem_com_43_dias_de_111_cai_no_calendario():
    em = D(2026, 10, 31)
    cs = _cenas(em, [(36, 0.80), (43, 0.84)])
    r = E.estimar(cs, em, CULT, D(2026, 12, 20), M, ciclo=111)
    sem = E.estimar([], em, CULT, D(2026, 12, 20), M, ciclo=111)
    assert r["base"] == "calendario" and r["data"] == sem["data"]
    assert r["imagem_data"] is None and "cedo" in r["aviso"] and "43" in r["aviso"]


def test_imagem_no_fim_do_ciclo_continua_valendo():
    em = D(2026, 9, 19)
    cs = _cenas(em, [(80, 0.90), (92, 0.80), (97, 0.62)])        # 97/108 = 90% do ciclo
    r = E.estimar(cs, em, "BMX TORMENTA CE", D(2026, 12, 25), M, ciclo=108)
    assert r["base"] == "imagem" and r["imagem_data"] == (em + dt.timedelta(days=97)).isoformat()


def test_sem_ciclo_nada_muda():
    em = D(2026, 10, 31)
    cs = _cenas(em, [(36, 0.80), (43, 0.84)])
    assert E.estimar(cs, em, CULT, D(2026, 12, 20), M)["base"] == "imagem"


def test_entrada_cedo_nao_passa_na_frente_de_quem_emergiu_antes():
    """603 (emergiu 31/10, imagem aos 43 d) não pode ficar antes de 1003 (emergiu 19/09, imagem aos 85 d)."""
    corte = D(2026, 12, 20)
    e603 = E.estimar(_cenas(D(2026, 10, 31), [(36, 0.80), (43, 0.84)]), D(2026, 10, 31), CULT, corte, M, ciclo=111)
    e1003 = E.estimar(_cenas(D(2026, 9, 19), [(70, 0.9), (78, 0.85), (85, 0.8)]), D(2026, 9, 19), "BMX TORMENTA CE", corte, M, ciclo=108)
    assert e1003["data"] < e603["data"]
    assert (D.fromisoformat(e603["data"]) - D(2026, 10, 31)).days >= 100


def test_historico_com_imagem_cedo_usa_calendario_sem_quebrar():
    from painel_variabilidade.core import sentinela
    em = D(2026, 10, 31)
    cs = _cenas(em, [(36, 0.80), (43, 0.84)])
    h = sentinela.historico(cs, em, CULT, D(2026, 12, 20), M, ciclo=111)
    assert len(h) == 2 and h[0]["estimativa"] == h[1]["estimativa"] and h[1]["mudou_dias"] == 0
    assert "cedo demais" in h[1]["motivo"] and h[1]["imagem_data"] == cs[1]["data"]
