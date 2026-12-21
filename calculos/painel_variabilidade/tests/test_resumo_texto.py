import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from painel_variabilidade.core import resumo


class TextoMotivo(unittest.TestCase):
    def test_verificar_plural(self):
        self.assertEqual(resumo.texto_motivo("verificar_campo", 7), "7 talhões para verificar no campo")

    def test_verificar_singular(self):
        self.assertEqual(resumo.texto_motivo("verificar_campo", 1), "1 talhão para verificar no campo")

    def test_diverge(self):
        self.assertEqual(resumo.texto_motivo("imagem_diverge", 25),
                         "25 talhões em que a imagem e a data de alerta discordam")
        self.assertEqual(resumo.texto_motivo("imagem_diverge", 1),
                         "1 talhão em que a imagem e a data de alerta discordam")

    def test_estresse(self):
        self.assertEqual(resumo.texto_motivo("estresse_provavel", 3), "3 talhões com estresse hídrico provável")
        self.assertEqual(resumo.texto_motivo("estresse_provavel", 1), "1 talhão com estresse hídrico provável")

    def test_motivo_desconhecido_nao_quebra(self):
        self.assertEqual(resumo.texto_motivo("outro", 2), "2 talhões: outro")


if __name__ == "__main__":
    unittest.main()
