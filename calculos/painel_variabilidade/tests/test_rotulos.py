import importlib.util, os, unittest

_p = os.path.join(os.path.dirname(__file__), "..", "motor_zonas", "rotulos.py")


def _carrega():
    spec = importlib.util.spec_from_file_location("rotulos", _p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class OrigemNumero(unittest.TestCase):
    def test_712_cena_principal(self):
        r = _carrega().origem_numero({"opt_frac_principal": 0.82}, {"data_optico": "2025-01-22", "sensor_optico": "S2"})
        self.assertEqual(r, "NDRE, NDMI e NDVI do talhão: imagem principal 22/01/25 (S2), só os pixels sem nuvem "
                            "dela (82% do talhão); não é a composição dos mapas")

    def test_sem_data(self):
        r = _carrega().origem_numero({"opt_frac_principal": 0.5}, {})
        self.assertIn("imagem principal (data não registrada)", r)
        self.assertIn("50% do talhão", r)

    def test_sem_cobertura(self):
        r = _carrega().origem_numero({}, {"data_optico": "2025-01-22"})
        self.assertNotIn("% do talhão", r)
        self.assertIn("22/01/25", r)

    def test_712_composicao_quando_principal_nao_chega_a_90(self):
        r = _carrega().origem_numero({"opt_frac_principal": 0.82, "medias_origem": "composicao"},
                                     {"data_optico": "2025-01-22", "sensor_optico": "S2"})
        self.assertEqual(r, "NDRE e NDMI do talhão: composição das imagens usadas no mapa, porque a imagem principal "
                            "22/01/25 (S2) mostrou só 82% do talhão (abaixo do mínimo); NDVI: imagem principal")

    def test_principal_explicita(self):
        r = _carrega().origem_numero({"opt_frac_principal": 0.95, "medias_origem": "principal"}, {"data_optico": "2025-01-22"})
        self.assertIn("imagem principal 22/01/25", r)

    def test_sem_nada_devolve_none(self):
        self.assertIsNone(_carrega().origem_numero({}, {}))


if __name__ == "__main__":
    unittest.main()
