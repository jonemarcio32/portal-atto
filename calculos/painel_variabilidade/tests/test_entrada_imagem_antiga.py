# -*- coding: utf-8 -*-
import sys, os, datetime as dt
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", ".."))
from painel_variabilidade.core import entrada as E

D = dt.date
M = E.carregar_modelo()
EM = D(2024, 10, 17)
CENAS = [{"data": d, "pct_obs": 90.0, "ndvi_med": v, "ndmi_med": m, "ndre_med": r}
         for d, v, m, r in (("2025-01-05", 0.90, 0.40, 0.70), ("2025-01-12", 0.80, 0.33, 0.55), ("2025-01-18", 0.62, 0.20, 0.45))]


def test_imagem_antiga_continua_valendo_e_avisa():
    r = E.estimar(CENAS, EM, "BMX OLIMPO IPRO", D(2025, 2, 5), M)      # 18 dias
    assert r["base"] == "imagem" and r["imagem_data"] == "2025-01-18" and "imagem base com 18 dias" in r["aviso"]


def test_imagem_com_14_dias_nao_avisa():
    r = E.estimar(CENAS, EM, "BMX OLIMPO IPRO", D(2025, 2, 1), M)
    assert r["dias_desde_imagem"] == 14 and "imagem base com" not in r["aviso"]


def test_cobertura_minima_continua_50():
    cs = CENAS + [{"data": "2025-01-30", "pct_obs": 49.0, "ndvi_med": 0.3, "ndmi_med": 0.0, "ndre_med": 0.2}]
    r = E.estimar(cs, EM, "BMX OLIMPO IPRO", D(2025, 2, 1), M)
    assert r["imagem_data"] == "2025-01-18"
