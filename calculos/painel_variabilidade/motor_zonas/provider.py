# -*- coding: utf-8 -*-
from qgis.core import QgsProcessingProvider

from .algorithm import ZonasMaturacaoAlgorithm


class ZonasPainelProvider(QgsProcessingProvider):
    """Provedor próprio, com outro identificador: não disputa nada com o plugin antigo."""

    def loadAlgorithms(self):
        self.addAlgorithm(ZonasMaturacaoAlgorithm())

    def id(self):
        return "painelzonas"

    def name(self):
        return "Painel de Variabilidade (zonas)"

    def longName(self):
        return "Painel de Variabilidade: zonas de maturação (óptico + radar)"
