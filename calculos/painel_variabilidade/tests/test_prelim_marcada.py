# -*- coding: utf-8 -*-
"""0.29.0: imagem preliminar marcada pelo usuário no painel entra nas regiões, sinalizada com "!"."""
import datetime as dt

import numpy as np

from painel_variabilidade.core import preliminar, zonas
from painel_variabilidade.motor_zonas import engine, rgb_prelim as rp


def _res(shape, M):
    src = np.where(np.isfinite(M), engine.SRC_OPT, 0).astype(np.uint8)
    return {"M": M.astype(np.float32), "cls": np.ones(shape, np.uint8), "src": src,
            "stats": {"modo": "optico", "avisos": [], "ordem_fontes": "optico > reserva > radar > embedding"}}


def test_concordancia_positiva_quando_gli_baixo_e_adiantado():
    rng = np.random.default_rng(2)
    mask = np.ones((50, 50), bool)
    verdade = np.tile(np.linspace(0, 1, 50), (50, 1))
    gli = 0.4 - 0.3 * verdade + rng.normal(0, 0.01, verdade.shape)
    rho, n = rp.concordancia(_res(mask.shape, verdade), mask, gli)
    assert n == 2500 and rho > 0.9


def test_concordancia_negativa_quando_o_gli_contraria_o_tratado():
    mask = np.ones((50, 50), bool)
    verdade = np.tile(np.linspace(0, 1, 50), (50, 1))
    gli = 0.1 + 0.3 * verdade            # GLI sobe com o adiantamento: contraria a regra
    rho, _ = rp.concordancia(_res(mask.shape, verdade), mask, gli)
    assert rho < -0.9
    assert rp.classe_concordancia(rho) == "contraditória"


def test_concordancia_sem_pixels_suficientes_devolve_none():
    mask = np.ones((10, 10), bool)
    rho, n = rp.concordancia(_res(mask.shape, np.full((10, 10), np.nan)), mask, np.full((10, 10), 0.1))
    assert rho is None and n == 0
    assert rp.classe_concordancia(None) == "sem medida"


def test_classes_de_concordancia():
    assert rp.classe_concordancia(0.55) == "boa"
    assert rp.classe_concordancia(0.30) == "boa"
    assert rp.classe_concordancia(0.21) == "fraca"
    assert rp.classe_concordancia(0.0) == "fraca"
    assert rp.classe_concordancia(-0.01) == "contraditória"


def test_sinalizar_forcada_poe_o_ponto_de_exclamacao_nos_avisos_e_nas_estatisticas():
    res = _res((4, 4), np.zeros((4, 4)))
    out = rp.sinalizar_forcada(res, ["2026-12-20"], -0.21, 14382)
    st = out["stats"]
    assert st["prelim_forcada"] is True and st["prelim_datas"] == ["2026-12-20"]
    assert st["rgb_prelim_concord"] == -0.21 and st["rgb_prelim_concord_n"] == 14382
    assert st["avisos"][-1].startswith("!") and "20/12" in st["avisos"][-1] and "contraditória" in st["avisos"][-1]
    assert "prelim_forcada" not in res["stats"]       # não mexe no original


def test_parametros_do_motor_levam_a_marca_e_as_datas():
    j = {"SEASON": "2026-09-19", "START": "2026-11-16", "END": "2026-12-22", "BUFB": 0, "BUFA": 0,
         "PRELIMUSAR": True, "PRELIMDATAS": ["2026-12-20", "2026-12-19"]}
    q = zonas.parametros_plugin(j, None, "x.geojson", "pasta", "proj")
    assert q["PRELIMUSAR"] is True and q["RGBPRELIM"] is True
    assert q["PRELIMDATAS"] == "2026-12-19,2026-12-20"
    sem = zonas.parametros_plugin({k: v for k, v in j.items() if not k.startswith("PRELIM")}, None, "x", "p", "pr")
    assert "PRELIMUSAR" not in sem and "PRELIMDATAS" not in sem


def _st(**k):
    base = {"ordem_fontes": "optico > reserva > radar > embedding", "pct_optico": 0.0, "pct_optico_preench": 2.1,
            "pct_radar_cal": 0.0, "pct_radar_puro": 0.0, "pct_embedding": 0.0, "pct_sem_classe": 0.0,
            "pct_rgb_prelim": 97.9, "serie_val_rho": 0.4, "imagens_usadas": ["a", "b"]}
    base.update(k)
    return base


def test_confianca_forcada_baixa_com_motivo_proprio_e_sem_falar_em_falta_de_optico():
    st = _st(prelim_forcada=True, prelim_datas=["2026-12-20"], rgb_prelim_concord=-0.21)
    c = zonas.confianca_zonas(st)
    assert c["nivel"] == "baixa"
    txt = " ".join(c["motivos"])
    assert txt.startswith("!") and "preliminar" in txt.lower() and "-0.21" in txt
    assert "sem imagem óptica" not in txt and "sem referência tratada" not in txt


def test_resumo_traz_a_origem_rgb_e_o_bloco_da_preliminar_forcada():
    st = _st(prelim_forcada=True, prelim_datas=["2026-12-20"], rgb_prelim_concord=-0.21, rgb_prelim_concord_n=900)
    r = zonas.resumo_zonas(st)
    assert r["origem"]["rgb_preliminar"] == 97.9
    assert r["prelim_forcada"] == {"datas": ["2026-12-20"], "concordancia": -0.21, "n": 900,
                                   "classe": "contraditória"}
    assert "prelim_forcada" not in zonas.resumo_zonas(_st(pct_rgb_prelim=0.0))


def test_ultimo_recurso_continua_com_o_motivo_de_antes():
    c = zonas.confianca_zonas(_st())
    assert any("sem referência tratada" in m for m in c["motivos"])


def test_aviso_da_preliminar_diz_que_entra_nas_regioes_so_se_marcada():
    assert "marc" in preliminar.AVISO.lower() and "regiões" in preliminar.AVISO


def test_marcas_validas_ignoram_data_que_virou_tratada():
    prel = [{"data": "2026-12-20"}, {"data": "2026-12-19"}]
    assert preliminar.marcas_validas(["2026-12-20", "2026-12-10", "2026-12-20"], prel) == ["2026-12-20"]
    assert preliminar.marcas_validas(None, prel) == []
    assert preliminar.marcas_validas(["2026-12-20"], None) == []
