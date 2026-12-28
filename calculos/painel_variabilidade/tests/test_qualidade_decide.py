# -*- coding: utf-8 -*-
"""0.29.2: a qualidade da imagem decide a cena principal, a referência da série e a âncora; o satélite só desempata."""
import numpy as np

from painel_variabilidade.motor_zonas import regra_zonas, rgb_prelim, selection as sel

S2, LS = "S2", "L8/9"


def _c(date, frac, sensor):
    return {"date": date, "frac": frac, "sensor": sensor}


def test_principal_landsat_limpo_ganha_do_sentinel_mais_novo_e_sujo():
    cands = [_c("2026-12-13", 0.88, S2), _c("2026-12-20", 1.0, LS), _c("2026-12-23", 0.60, S2)]
    assert sel.choose_optical_scene(cands, 0.5)["date"] == "2026-12-20"


def test_principal_entre_duas_boas_vale_a_mais_recente_e_na_mesma_data_o_sentinel():
    cands = [_c("2026-12-18", 0.97, S2), _c("2026-12-20", 0.95, LS)]
    assert sel.choose_optical_scene(cands, 0.5)["sensor"] == LS
    cands = [_c("2026-12-20", 0.95, LS), _c("2026-12-20", 0.93, S2)]
    assert sel.choose_optical_scene(cands, 0.5)["sensor"] == S2


def test_principal_sem_nenhuma_boa_usa_a_mais_recente_que_passa_do_minimo_de_qualquer_satelite():
    cands = [_c("2026-12-10", 0.70, S2), _c("2026-12-20", 0.60, LS), _c("2026-12-22", 0.20, S2)]
    assert sel.choose_optical_scene(cands, 0.5)["date"] == "2026-12-20"


def test_principal_sem_nenhuma_que_chegue_ao_minimo_pega_a_mais_limpa():
    cands = [_c("2026-12-10", 0.30, S2), _c("2026-12-20", 0.40, LS)]
    assert sel.choose_optical_scene(cands, 0.5)["date"] == "2026-12-20"
    assert sel.choose_optical_scene([_c("2026-12-20", 0.0, LS)], 0.5) is None


def test_referencia_da_serie_e_a_mais_recente_boa_nao_a_mais_recente():
    cands = [_c("2026-12-05", 0.66, S2), _c("2026-12-13", 0.88, S2), _c("2026-12-20", 1.0, LS),
             _c("2026-12-23", 0.60, S2)]
    pool, ref = sel.choose_serie_scenes(cands, "2026-12-23")
    assert ref["date"] == "2026-12-20" and len(pool) == 4


def test_referencia_da_serie_sem_nenhuma_boa_continua_a_mais_recente_acima_de_30():
    cands = [_c("2026-12-05", 0.66, S2), _c("2026-12-13", 0.88, S2), _c("2026-12-23", 0.60, S2)]
    assert sel.choose_serie_scenes(cands, "2026-12-23")[1]["date"] == "2026-12-23"


def _cena(day, label, nd=True):
    a = np.linspace(0.2, 0.8, 100).reshape(10, 10)
    return {"day": day, "label": label, "valid": np.ones((10, 10), bool), "ndmi": a,
            "ndre": (a if nd else np.full((10, 10), np.nan))}


def test_ancora_e_a_boa_mais_recente_de_qualquer_satelite():
    cenas = [_cena(100, "2026-12-13"), _cena(107, "2026-12-20 Landsat", nd=False)]
    idx, sem = regra_zonas.escolher_ancora(cenas, np.ones((10, 10), bool), 0.5, 90.0)
    assert idx == 1 and sem is False


def test_ancora_na_mesma_data_prefere_a_que_tem_ndre():
    cenas = [_cena(107, "2026-12-20 Landsat", nd=False), _cena(107, "2026-12-20")]
    assert regra_zonas.escolher_ancora(cenas, np.ones((10, 10), bool), 0.5, 90.0)[0] == 1


def test_ultima_tratada_olha_a_serie_inteira_e_nao_so_a_principal():
    meta = {"data_optico": "2026-12-13", "serie_datas": ["2026-12-04 L8/9 16%", "2026-12-20 L8/9 100%"]}
    assert rgb_prelim.ultima_tratada(meta) == "2026-12-20"
    assert rgb_prelim.ultima_tratada({"data_optico": "2026-12-13"}) == "2026-12-13"
    assert rgb_prelim.ultima_tratada({}) is None
