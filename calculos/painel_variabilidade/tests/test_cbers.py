# -*- coding: utf-8 -*-
import numpy as np

from painel_variabilidade.motor_zonas import cbers


def _cena(n=40, seed=0):
    rng = np.random.default_rng(seed)
    b = rng.normal(60, 3, (n, n)).astype(np.float32)
    g = rng.normal(90, 3, (n, n)).astype(np.float32)
    r = rng.normal(70, 3, (n, n)).astype(np.float32)
    nir = rng.normal(200, 5, (n, n)).astype(np.float32)
    return b, g, r, nir


def test_indices_ndvi_ngrdi():
    b, g, r, nir = (np.full((2, 2), v, np.float32) for v in (50, 90, 60, 180))
    ndvi, ngrdi = cbers.indices(b, g, r, nir)
    assert abs(float(ndvi[0, 0]) - 0.5) < 1e-6 and abs(float(ngrdi[0, 0]) - 0.2) < 1e-6


def test_mascara_pega_nuvem_e_nevoa_e_deixa_o_resto():
    b, g, r, nir = _cena()
    mask = np.ones(b.shape, bool)
    for a in (b, g, r):
        a[:5, :5] += 150                      # nuvem: brilho muito acima
    b[20:25, 20:25] += 90                     # névoa: só o azul sobe
    ruim, razao = cbers.mascara_nuvem(b, g, r, nir, mask)
    assert ruim[:5, :5].all() and ruim[20:25, 20:25].all()
    assert ruim.sum() < 0.1 * ruim.size


def test_montar_tira_ruim_dos_indices_e_conta():
    b, g, r, nir = _cena()
    mask = np.ones(b.shape, bool)
    for a in (b, g, r):
        a[:4, :4] += 200
    d = cbers.montar(b, g, r, nir, mask, 20000, "CBERS-4A WFI", 55)
    assert np.isnan(d["GLI"][:4, :4]).all() and np.isfinite(d["GLI"][10, 10])
    assert np.isnan(d["NDMI"]).all() and np.isnan(d["NDRE"]).all() and np.isfinite(d["NDVI"][10, 10])
    assert d["pct_nuvem"] > 0 and d["fonte"] == "CBERS-4A WFI"
    assert 0 <= np.nanmin(d["R"]) and np.nanmax(d["R"]) <= 1


def test_escolha_da_passagem_prefere_pixel_fino():
    ps = cbers.unicas([{"data": "2026-12-22", "sensor": "CBERS-4A WFI", "pixel_m": 55, "colecao": "a", "item": {}},
                       {"data": "2026-12-22", "sensor": "CBERS-4A MUX", "pixel_m": 16, "colecao": "b", "item": {}},
                       {"data": "2026-12-22", "sensor": "CBERS-4A WFI", "pixel_m": 55, "colecao": "a", "item": {}}])
    assert len(ps) == 2 and cbers.escolher(ps, "2026-12-22")["sensor"] == "CBERS-4A MUX"
    assert cbers.escolher(ps, "2026-12-26") is None
    assert cbers.eh_cbers("CBERS-4A WFI") and not cbers.eh_cbers("L8/9")
