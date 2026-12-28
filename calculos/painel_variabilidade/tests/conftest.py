# Põe a pasta `calculos` no caminho para `import painel_variabilidade` funcionar fora do QGIS.
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
