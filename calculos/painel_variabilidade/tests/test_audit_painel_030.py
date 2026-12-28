# -*- coding: utf-8 -*-
import os

import numpy as np

from painel_variabilidade.motor_zonas import audit, cbers


def test_painel_com_indices_preliminar_e_controle_de_nuvem(tmp_path):
    n = 30
    rng = np.random.default_rng(3)
    mask = np.ones((n, n), bool)
    b, g, r, nir = (rng.normal(m, 3, (n, n)).astype(np.float32) for m in (60, 90, 70, 200))
    for a in (b, g, r):
        a[:4, :4] += 200
    pv = cbers.montar(b, g, r, nir, mask, 20000, "CBERS-4A WFI", 55)
    rgb = np.zeros((n, n, 3), np.uint8)
    ok = np.ones((n, n), bool)
    M = rng.random((n, n)).astype(np.float32)
    cls = np.ones((n, n), np.uint8)
    src = np.ones((n, n), np.uint8)
    prelim = {"rgb_u8": rgb, "ok": ok, "gli": pv["GLI"], "ndvi": pv["NDVI"], "ndmi": pv["NDMI"], "titulo": "! RGB PRELIMINAR",
              "controle": {"nuvem": pv["nuvem"], "razao": pv["razao_br"], "pct": pv["pct_nuvem"], "fonte": pv["fonte"]}}
    idx = {"NDRE": rng.random((n, n)).astype(np.float32), "NDMI": rng.random((n, n)).astype(np.float32),
           "NDVI": rng.random((n, n)).astype(np.float32)}
    out = str(tmp_path / "a.png")
    assert audit.make_panel(out, "1001", rgb, ok, rgb, ok, M, cls, src, mask, 3, ["x"], prelim=prelim, indices=idx)
    assert os.path.getsize(out) > 20000


def test_painel_simples_continua_igual(tmp_path):
    n = 12
    mask = np.ones((n, n), bool)
    rgb = np.zeros((n, n, 3), np.uint8)
    ok = np.ones((n, n), bool)
    out = str(tmp_path / "b.png")
    assert audit.make_panel(out, "1", rgb, ok, rgb, ok, np.random.rand(n, n).astype(np.float32),
                            np.ones((n, n), np.uint8), np.ones((n, n), np.uint8), mask, 3, ["x"])
