# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from painel_variabilidade.core import fase

def c(data, ndre, ndmi=0.3, pct=100.0, valida=True, **k):
    d = {"data": data, "ndre_med": ndre, "ndmi_med": ndmi, "pct_obs": pct, "valida": valida}
    d.update(k)
    return d

def test_subindo_e_acumulando_massa():
    r = fase.avaliar([c("2026-11-13", 0.65, 0.33), c("2026-12-05", 0.78, 0.48)])
    assert r["codigo"] == "acumulando" and r["queda_pct"] == 0.0 and r["dias"] == 22
    assert "massa" in r["nome"].lower() and "não" in r["texto"].lower()

def test_platô_perto_do_pico():
    r = fase.avaliar([c("2026-12-01", 0.80), c("2026-12-10", 0.801)])
    assert r["codigo"] == "plato"

def test_inicio_de_queda():
    r = fase.avaliar([c("2026-12-01", 0.80), c("2026-12-10", 0.77)])
    assert r["codigo"] == "inicio_queda" and r["queda_pct"] == 3.8

def test_maturando_com_queda_grande():
    r = fase.avaliar([c("2026-12-01", 0.80), c("2026-12-10", 0.72), c("2026-12-20", 0.50)])
    assert r["codigo"] == "maturando" and r["queda_pct"] == 37.5 and r["data_pico"] == "2026-12-01"

def test_pico_considera_so_imagens_validas_e_ate_a_data():
    cs = [c("2026-12-01", 0.80), c("2026-12-05", 0.95, valida=False), c("2026-12-10", 0.78), c("2026-12-30", 0.1)]
    r = fase.avaliar(cs, ate="2026-12-10")
    assert r["pico"] == 0.80 and r["data_ult"] == "2026-12-10"

def test_cobertura_baixa_fica_fora():
    r = fase.avaliar([c("2026-12-01", 0.80), c("2026-12-05", 0.2, pct=30.0)], min_obs=50.0)
    assert r["codigo"] == "sem_dado"

def test_sem_ndre_nao_inventa_fase():
    r = fase.avaliar([c("2026-12-01", None), c("2026-12-05", None)])
    assert r["codigo"] == "sem_dado" and r["texto"]

def test_ndmi_acompanha_para_dizer_se_perde_agua():
    r = fase.avaliar([c("2026-12-01", 0.80, 0.50), c("2026-12-10", 0.70, 0.40)])
    assert r["ndmi_delta"] == -0.1 and "água" in r["texto"]
