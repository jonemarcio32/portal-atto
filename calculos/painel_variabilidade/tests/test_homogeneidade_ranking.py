# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from painel_variabilidade.core import homogeneidade as H

P = {"min_numero": 90}

def res(amp, dias=8, pct=100.0, ndmi_amp=0.15, fazenda="F1"):
    cena = {"data": "2026-12-01", "pct_obs": pct, "amp_ndre": amp, "ndre_p10": 0.5, "ndre_med": 0.6, "ndre_p90": 0.5 + amp,
            "amp_ndmi": ndmi_amp, "ndmi_p10": 0.1, "ndmi_med": 0.2, "ndmi_p90": 0.25}
    return {"fazenda": fazenda, "cultura": "SOJA", "entrada": {"dias_restantes": dias, "data": "2026-12-09"},
            "homogeneidade": H.avaliar(cena, None, P, "SOJA"), "cena": cena}

def lin(r, t):
    return [x for x in r if x["talhao"] == t][0]

def test_ranking_do_mais_desuniforme_ao_mais_uniforme():
    R = {"A": res(0.12), "B": res(0.05), "C": res(0.08)}
    r = H.ranking(R, {"A": 100, "B": 100, "C": 100})
    assert [x["talhao"] for x in r] == ["A", "C", "B"]   # 1º = maior amplitude = mais desuniforme, como na fila Hoje
    assert [x["posicao"] for x in r] == [1, 2, 3]
    assert all(x["de"] == 3 for x in r)

def test_sem_dado_vai_para_o_fim_sem_posicao():
    R = {"A": res(0.05), "X": res(0.1, pct=40.0)}
    r = H.ranking(R, {})
    assert [x["talhao"] for x in r] == ["A", "X"]
    assert r[1]["posicao"] is None and r[1]["regioes"]["codigo"] == "sem_dado"

def test_uniforme_nao_precisa_de_regioes():
    r = H.ranking({"A": res(0.04), "B": res(0.065)}, {"A": 120, "B": 120})
    assert lin(r, "A")["regioes"]["codigo"] == "nao" and lin(r, "B")["regioes"]["codigo"] == "nao"

def test_desuniforme_perto_da_entrada_e_grande_precisa_de_regioes():
    x = lin(H.ranking({"A": res(0.2, dias=8)}, {"A": 150}), "A")["regioes"]
    assert x["codigo"] == "sim" and x["n"] == 3

def test_desuniforme_pequeno_nao_vale_regioes():
    x = lin(H.ranking({"A": res(0.2, dias=8)}, {"A": 35}), "A")["regioes"]
    assert x["codigo"] == "nao" and "20 ha" in x["texto"]

def test_desuniforme_longe_da_entrada_e_so_talvez():
    x = lin(H.ranking({"A": res(0.2, dias=20)}, {"A": 150}), "A")["regioes"]
    assert x["codigo"] == "talvez" and "20 dias" in x["texto"]

def test_intermediario_e_talvez():
    assert lin(H.ranking({"A": res(0.085)}, {"A": 150}), "A")["regioes"]["codigo"] == "talvez"

def test_desuniforme_sem_area_e_talvez():
    assert lin(H.ranking({"A": res(0.2)}, {}), "A")["regioes"]["codigo"] == "talvez"

def test_numero_de_regioes_segue_a_area():
    assert lin(H.ranking({"A": res(0.2)}, {"A": 300}), "A")["regioes"]["n"] == 5

def test_limites_vem_dos_parametros():
    p = dict(P, regioes_area_min=100)
    x = lin(H.ranking({"A": res(0.2)}, {"A": 80}, p), "A")["regioes"]
    assert x["codigo"] == "nao"

def test_traz_amplitudes_e_cobertura():
    x = lin(H.ranking({"A": res(0.07, ndmi_amp=0.3)}, {}), "A")
    assert x["amp_ndre"] == 0.07 and x["amp_ndmi"] == 0.3 and x["cobertura"] == 100.0 and x["classe_codigo"] == 2

if __name__ == "__MAIN__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); print("ok", k)


def test_percentual_relativo_estavel_ndre_e_ndmi():
    r = res(0.07, ndmi_amp=0.111)
    r["cena"].update(ndre_med=0.5, ndmi_med=-0.108)
    x = lin(H.ranking({"A": r}, {}), "A")
    assert x["pct_ndre"] == 14.0                    # 0,07 ÷ 0,5
    assert x["pct_ndmi"] == 12.4                    # 0,111 ÷ (−0,108 + 1): NDMI deslocado para ficar positivo, sem passar de 100%

def test_percentual_nulo_quando_mediana_ndre_perto_de_zero():
    r = res(0.07)
    r["cena"].update(ndre_med=0.03)
    assert lin(H.ranking({"A": r}, {}), "A")["pct_ndre"] is None
