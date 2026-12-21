# -*- coding: utf-8 -*-
"""Testes automatizados das funções puras reaproveitadas do RUSLE Conservacionista v1.0.16."""
import os
import sys
import unittest
import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", "calculos"))

from rusle_conservacionista.processing.slope_calculator import calculate_slope
from rusle_conservacionista.processing.zone_classifier import classify_zones
from rusle_conservacionista.processing.rusle_calculator import (
    compute_ls_factor,
    calculate_rusle_and_scenarios,
)


class _DummyBuffer:
    def __init__(self, area_m2):
        self._area = float(area_m2)

    def GetArea(self):
        return self._area


class TestRusleConservacionista(unittest.TestCase):
    def test_slope_plano_zero(self):
        mdt = np.full((10, 10), 500.0, dtype=np.float32)
        slope = calculate_slope(mdt, pixel_size=10.0)
        self.assertTrue(np.isnan(slope[0, 0]))
        self.assertTrue(np.allclose(slope[1:-1, 1:-1], 0.0, atol=1e-6))

    def test_slope_rampa_constante(self):
        # 10% de declividade na direção X (1 m por 10 m)
        xs = np.arange(10, dtype=np.float32) * 1.0
        mdt = np.tile(xs, (10, 1))
        slope = calculate_slope(mdt, pixel_size=10.0)
        self.assertTrue(np.allclose(slope[1:-1, 1:-1], 10.0, atol=1e-4))

    def test_classify_zones_limiares(self):
        slope = np.array([[0.5, 3.0, 3.1, 8.0, 10.0, 13.5, 20.0, 25.0]], dtype=np.float32)
        mask = np.ones_like(slope, dtype=bool)
        zones = classify_zones(slope, mask)
        self.assertEqual(zones.tolist()[0], [1, 1, 2, 2, 3, 4, 4, 5])

    def test_classify_zones_respeita_mascara(self):
        slope = np.array([[2.0, 10.0]], dtype=np.float32)
        mask = np.array([[True, False]], dtype=bool)
        zones = classify_zones(slope, mask)
        self.assertEqual(zones.tolist()[0], [1, 0])

    def test_compute_ls_factor_positivo_e_monotonico(self):
        s = np.array([0.0, 2.0, 8.0, 15.0], dtype=np.float32)
        ls = compute_ls_factor(s, ramp_length_m=100.0, m=0.5)
        self.assertTrue(np.all(ls > 0))
        self.assertTrue(np.all(np.diff(ls) > 0))
        # Referência para s=0.1 (clamped), lambda=22.13 => l_fac=1
        ls_ref = compute_ls_factor(np.array([0.0]), ramp_length_m=22.13, m=0.5)[0]
        esperado = 0.065 + 0.045 * 0.1 + 0.0065 * (0.1 ** 2)
        self.assertAlmostEqual(float(ls_ref), esperado, places=6)

    def test_calculate_rusle_and_scenarios(self):
        slope = np.full((10, 10), 5.0, dtype=np.float32)
        slope[:5, :] = 2.0   # Z1
        slope[5:, :] = 10.0  # Z3
        mask = np.ones((10, 10), dtype=bool)
        zones = classify_zones(slope, mask)
        mdt_info = {"pixel_size": 10.0}
        zone_params = {1: {"eh": 150.0}, 3: {"eh": 80.0}}
        cordoes = [
            {"zona": 1, "buffer": _DummyBuffer(1000.0)},
            {"zona": 3, "buffer": _DummyBuffer(2000.0)},
        ]
        talvegues = [
            {"risco": "Alto", "buffer": _DummyBuffer(1500.0)},
            {"risco": "Baixo", "buffer": _DummyBuffer(500.0)},
        ]
        out = calculate_rusle_and_scenarios(
            slope, zones, mask, mdt_info, zone_params,
            cordoes, talvegues, R=7500.0, K=0.012, C=0.15,
            custom_zones=[3], custom_risks=["Alto"],
        )
        self.assertAlmostEqual(out["area_total_ha"], 1.0, places=2)
        self.assertIn("Z1", out["zonas"])
        self.assertIn("Z3", out["zonas"])
        self.assertLess(
            out["cenarios"]["COMPLETO"]["rusle_t_ha_ano"],
            out["cenarios"]["SEM_CONSERVACAO"]["rusle_t_ha_ano"],
        )
        self.assertEqual(
            out["cenarios"]["MINIMO"]["rusle_t_ha_ano"],
            out["cenarios"]["PERSONALIZADO"]["rusle_t_ha_ano"],
        )


if __name__ == "__main__":
    unittest.main()
