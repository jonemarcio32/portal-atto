# -*- coding: utf-8 -*-
"""0.29.3: a imagem preliminar também entrega NDMI/NDVI (e NDRE no Sentinel-2) e todos saem como .tif."""
import numpy as np

from painel_variabilidade.motor_zonas import gee_source, rgb_prelim


def test_bandas_da_preliminar_trazem_os_indices_antes_do_inside():
    b = gee_source.PRELIM_BANDS
    for k in ("GLI", "NDMI", "NDVI", "NDRE"):
        assert k in b
    assert b[-1] == "INSIDE"


def test_limpar_apaga_os_indices_nos_pixels_de_nuvem_tambem():
    n = 4
    arrs = {k: np.full((n, n), 0.1, np.float32) for k in ("GLI", "R", "G", "B", "NDMI", "NDVI", "NDRE", "DIA")}
    arrs["B"][0, 0] = 0.5
    out = rgb_prelim.limpar(arrs)
    for k in ("GLI", "NDMI", "NDVI", "NDRE"):
        assert np.isnan(out[k][0, 0]) and np.isfinite(out[k][1, 1])


def test_limpar_aceita_preliminar_antiga_sem_os_indices():
    arrs = {k: np.full((2, 2), 0.1, np.float32) for k in ("GLI", "R", "G", "B", "DIA")}
    assert "NDMI" not in rgb_prelim.limpar(arrs)


def test_tifs_da_preliminar(tmp_path):
    arrs = {k: np.full((3, 3), 0.5, np.float32) for k in ("GLI", "NDMI", "NDVI")}
    arrs["NDRE"] = np.full((3, 3), np.nan, np.float32)          # Landsat: sem red-edge
    mask = np.ones((3, 3), bool)
    nomes = rgb_prelim.nomes_tifs(arrs, mask, "1001")
    assert sorted(nomes) == ["1001_ndmi_prelim.tif", "1001_ndvi_prelim.tif", "1001_ngrdi_prelim.tif"]


def test_cena_da_preliminar_para_a_serie():
    import datetime as dt
    n = 20
    mask = np.ones((n, n), bool)
    d0 = (dt.date(2026, 12, 20) - dt.date(1970, 1, 1)).days
    a = {"NDMI": np.random.default_rng(1).uniform(0.2, 0.6, (n, n)).astype(np.float32),
         "NDRE": np.full((n, n), np.nan, np.float32), "DIA": np.full((n, n), d0, np.float32),
         "GLI": np.zeros((n, n), np.float32)}
    c = rgb_prelim.cena_serie(a, mask, min_px=50)
    assert c["date"] == "2026-12-20" and c["label"] == "! 2026-12-20 Preliminar"
    assert c["valid"].all() and not np.isfinite(c["ndre"]).any()
    a["NDMI"][:] = np.nan
    assert rgb_prelim.cena_serie(a, mask, min_px=50) is None
    assert rgb_prelim.cena_serie({"GLI": a["GLI"]}, mask) is None      # preliminar antiga, sem NDMI


def test_sinalizar_no_indice():
    res = {"stats": {"imagens_usadas": ["2026-12-13", "! 2026-12-20 Preliminar"]}}
    r = rgb_prelim.sinalizar_no_indice(res, "! 2026-12-20 Preliminar", ["2026-12-20"], True)
    assert r["stats"]["prelim_no_indice"] is True
    assert r["stats"]["avisos"][0].startswith("!") and "sem correção atmosférica" in r["stats"]["avisos"][0]
    r2 = rgb_prelim.sinalizar_no_indice({"stats": {}}, "x", ["2026-12-20"], False)
    assert r2["stats"]["prelim_no_indice"] is False and "descartada" in r2["stats"]["avisos"][0]


def test_rgb_tratado_ignora_a_preliminar_nos_rotulos_usados():
    assert gee_source.picks_das_usadas(["2026-12-13", "! 2026-12-20 Preliminar", "2026-12-12 Landsat"]) == [
        ("2026-12-13", "S2"), ("2026-12-12", "L8/9")]
