import importlib.util, os, unittest
import numpy as np

_p = os.path.join(os.path.dirname(__file__), "..", "motor_zonas", "medias_resumo.py")
spec = importlib.util.spec_from_file_location("medias_resumo", _p)
mr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mr)


class Escolher(unittest.TestCase):
    def setUp(self):
        self.mask = np.ones((20, 20), bool)
        self.comp = {"ndre": np.full((20, 20), 0.45, np.float32), "ndmi": np.full((20, 20), 0.28, np.float32)}

    def test_principal_cobre_90_fica_principal(self):
        self.assertEqual(mr.escolher(0.93, 90.0, self.comp, self.mask), "principal")

    def test_principal_exatamente_90_fica_principal(self):
        self.assertEqual(mr.escolher(0.90, 90.0, self.comp, self.mask), "principal")

    def test_principal_abaixo_de_90_usa_composicao(self):          # caso 712: 82%
        self.assertEqual(mr.escolher(0.82, 90.0, self.comp, self.mask), "composicao")

    def test_sem_composicao_fica_principal(self):
        self.assertEqual(mr.escolher(0.82, 90.0, None, self.mask), "principal")
        self.assertEqual(mr.escolher(0.82, 90.0, {"ndre": None, "ndmi": None}, self.mask), "principal")

    def test_composicao_que_enxerga_menos_que_a_principal_nao_e_usada(self):
        c = {"ndre": np.full((20, 20), np.nan, np.float32), "ndmi": np.full((20, 20), np.nan, np.float32)}
        c["ndre"][:5] = 0.4; c["ndmi"][:5] = 0.2                    # só 25% coberto
        self.assertEqual(mr.escolher(0.82, 90.0, c, self.mask), "principal")

    def test_composicao_melhor_que_a_principal_mesmo_sem_90_e_usada(self):
        c = {"ndre": np.full((20, 20), np.nan, np.float32), "ndmi": np.full((20, 20), np.nan, np.float32)}
        c["ndre"][:17] = 0.4; c["ndmi"][:17] = 0.2                  # 85% coberto > 82%
        self.assertEqual(mr.escolher(0.82, 90.0, c, self.mask), "composicao")

    def test_regra_desligada(self):
        self.assertEqual(mr.escolher(0.5, 0, self.comp, self.mask), "principal")
        self.assertEqual(mr.escolher(None, 90.0, self.comp, self.mask), "principal")


class StatsComposto(unittest.TestCase):
    def test_mediana_e_amplitude(self):
        mask = np.ones((10, 10), bool)
        a = np.tile(np.linspace(0.0, 1.0, 10, dtype=np.float32), (10, 1))
        r = mr.stats_composto({"ndre": a, "ndmi": a * 0.5}, mask)
        self.assertAlmostEqual(r["ndre_med_talhao"], round(float(np.median(a)), 3), places=3)
        self.assertAlmostEqual(r["spread_ndre"], round(float(np.percentile(a, 90) - np.percentile(a, 10)), 3), places=3)
        self.assertIn("ndmi_med_talhao", r)

    def test_ignora_nan_e_fora_do_talhao(self):
        mask = np.zeros((10, 10), bool); mask[:5] = True
        a = np.full((10, 10), 0.5, np.float32); a[0, :] = np.nan; a[7, :] = 9.0
        r = mr.stats_composto({"ndre": a, "ndmi": a}, mask)
        self.assertEqual(r["ndre_med_talhao"], 0.5)

    def test_poucos_pixels_nao_gera_numero(self):
        mask = np.zeros((10, 10), bool); mask[0, :5] = True
        a = np.full((10, 10), 0.5, np.float32)
        self.assertEqual(mr.stats_composto({"ndre": a, "ndmi": a}, mask), {})


if __name__ == "__main__":
    unittest.main()
