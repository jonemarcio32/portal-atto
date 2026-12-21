# -*- coding: utf-8 -*-
import numpy as np

from painel_variabilidade.motor_zonas import engine, rgb_prelim as rp


def _res(shape, M=None):
    M = np.full(shape, np.nan, np.float32) if M is None else M
    src = np.where(np.isfinite(M), engine.SRC_OPT, 0).astype(np.uint8)
    return {"M": M, "cls": np.zeros(shape, np.uint8), "src": src, "stats": {"modo": "optico", "avisos": []}}


def test_sem_referencia_so_abaixo_de_metade():
    mask = np.ones((10, 10), bool)
    src = np.zeros((10, 10), np.uint8)
    assert rp.sem_referencia(src, mask)
    src[:6] = 1
    assert not rp.sem_referencia(src, mask)


def test_so_gli_classifica_tudo_e_menos_folha_e_mais_adiantado():
    mask = np.ones((40, 40), bool)
    gli = np.tile(np.linspace(0.40, 0.05, 40), (40, 1))          # coluna da direita = menos folha
    out, info = rp.aplicar(_res(mask.shape), mask, gli, ncls=3, majority_k=1)
    assert info["calibrado"] is False and out["stats"]["modo"] == "rgb_preliminar"
    assert (out["src"][mask] == engine.SRC_RGB).all() and (out["cls"][mask] > 0).all()
    assert out["cls"][:, -1].mean() < out["cls"][:, 0].mean()     # classe 1 = mais adiantada, à direita
    assert any("PRELIMINAR" in a for a in out["stats"]["avisos"])
    assert out["stats"]["pct_sem_classe"] == 0.0


def test_gli_concordante_com_o_tratado_so_preenche_lacuna():
    rng = np.random.default_rng(1)
    mask = np.ones((60, 60), bool)
    verdade = np.tile(np.linspace(0, 1, 60), (60, 1))
    gli = 0.4 - 0.3 * verdade + rng.normal(0, 0.01, verdade.shape)
    M = np.where(np.arange(60)[None, :] < 30, verdade, np.nan).astype(np.float32)   # tratado só na metade esquerda
    out, info = rp.aplicar(_res(mask.shape, M), mask, gli, ncls=3, majority_k=1)
    assert info["calibrado"] is True and info["rho"] >= 0.3
    assert (out["src"][:, :30] == engine.SRC_OPT).all() and (out["src"][:, 30:] == engine.SRC_RGB_CAL).all()


def test_gli_que_discorda_do_tratado_nao_preenche_lacuna():
    rng = np.random.default_rng(2)
    mask = np.ones((60, 60), bool)
    gli = rng.normal(0.2, 0.05, (60, 60))                         # ruído: sem relação com o tratado
    verdade = np.tile(np.linspace(0, 1, 60), (60, 1))
    M = np.where(np.arange(60)[None, :] < 30, verdade, np.nan).astype(np.float32)
    out, info = rp.aplicar(_res(mask.shape, M), mask, gli, ncls=3, majority_k=1)
    assert info["calibrado"] is False and out["stats"]["modo"] == "rgb_preliminar"


def test_poucos_pixels_de_gli_nao_aplica():
    mask = np.ones((10, 10), bool)
    gli = np.full((10, 10), np.nan)
    gli[0, :5] = 0.2
    out, info = rp.aplicar(_res(mask.shape), mask, gli)
    assert info is None and out["stats"]["modo"] == "optico"


def test_confianca_baixa_e_origem_rgb_preliminar():
    from painel_variabilidade.core import zonas
    st = {"ordem_fontes": "x", "pct_sem_classe": 0.0, "pct_rgb_prelim": 100.0, "pct_optico": 0.0}
    r = zonas.resumo_zonas(st)
    assert r["origem"]["rgb_preliminar"] == 100.0
    assert r["confianca"]["nivel"] == "baixa"
    assert any("PRELIMINAR" in m for m in r["confianca"]["motivos"])


def test_stats_recalculadas_apos_so_gli():
    mask = np.ones((40, 40), bool)
    gli = np.tile(np.linspace(0.4, 0.05, 40), (40, 1))
    res = _res(mask.shape)
    res["stats"]["pct_optico"] = 15.0
    out, _ = rp.aplicar(res, mask, gli, majority_k=1)
    assert out["stats"]["pct_optico"] == 0.0 and out["stats"]["pct_rgb_prelim"] == 100.0


def test_painel_de_auditoria_mostra_a_imagem_preliminar(tmp_path):
    from painel_variabilidade.motor_zonas import audit
    H = W = 30
    mask = np.ones((H, W), bool)
    z = np.zeros((H, W, 3), np.uint8)
    prelim = {"rgb_u8": z, "ok": np.ones((H, W), bool), "gli": np.random.default_rng(0).random((H, W)), "titulo": "t"}
    p = tmp_path / "a.png"
    ok = audit.make_panel(str(p), "x", z, np.zeros((H, W), bool), z, np.zeros((H, W), bool),
                          np.random.default_rng(1).random((H, W)).astype(np.float32), np.ones((H, W), np.uint8),
                          np.ones((H, W), np.uint8), mask, 3, ["a"], prelim=prelim)
    assert ok and p.stat().st_size > 1000


def test_rotular_gli_como_referencia_mantem_radar_e_embedding():
    src = np.array([[engine.SRC_OPT, engine.SRC_RAD_CAL, engine.SRC_EMB, engine.SRC_NONE]], np.uint8)
    res = {"M": np.zeros((1, 4), np.float32), "cls": np.ones((1, 4), np.uint8), "src": src,
           "stats": {"modo": "optico+radar", "avisos": [], "pct_optico": 25.0}}
    out = rp.rotular(res, np.ones((1, 4), bool))
    assert list(out["src"][0]) == [engine.SRC_RGB, engine.SRC_RAD_CAL, engine.SRC_EMB, engine.SRC_NONE]
    st = out["stats"]
    assert st["pct_rgb_prelim"] == 25.0 and st["pct_optico"] == 0.0 and st["modo"].startswith("rgb_preliminar")
    assert any("PRELIMINAR" in a for a in st["avisos"])


def test_limpar_tira_nuvem_branca_que_escapou_da_mascara():
    arrs = {"GLI": np.array([0.05, 0.0, np.nan], np.float32), "R": np.array([0.04, 0.9, 0.04], np.float32),
            "G": np.array([0.08, 0.9, 0.08], np.float32), "B": np.array([0.03, 0.9, 0.03], np.float32)}
    out = rp.limpar(arrs)
    assert np.isfinite(out["GLI"][0]) and np.isnan(out["GLI"][1]) and np.isnan(out["R"][1])
    assert out["R"][0] == np.float32(0.04)
