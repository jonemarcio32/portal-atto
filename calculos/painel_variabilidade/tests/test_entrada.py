# -*- coding: utf-8 -*-
import sys, os, json, datetime as dt
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", ".."))
from painel_variabilidade.core import entrada as E

D = dt.date
M = E.carregar_modelo()

def test_preditor_puro_igual_ao_sklearn():
    ref = json.load(open(os.path.join(AQUI, "ref_entrada.json")))
    assert len(ref) >= 20
    for r in ref:
        assert abs(E.prever_dias(M, r["x"]) - r["y"]) < 1e-6

def cena(data, ndvi, ndmi, ndre=None, pct=90.0, sensor=None):
    c = {"data": data, "pct_obs": pct, "ndvi_med": ndvi, "ndmi_med": ndmi, "ndre_med": ndre}
    if sensor:
        c["sensor"] = sensor
    return c

CENAS = [cena("2025-01-05", 0.90, 0.40, 0.70), cena("2025-01-12", 0.80, 0.33, 0.55), cena("2025-01-18", 0.62, 0.20, 0.45)]
EM = D(2024, 10, 17)

def test_usa_a_imagem_mais_recente_e_ignora_nuvem():
    cs = CENAS + [cena("2025-01-20", 0.30, -0.1, 0.2, pct=20.0)]       # pouca cobertura: fora
    r = E.estimar(cs, EM, "BMX OLIMPO IPRO", D(2025, 1, 22), M)
    assert r["base"] == "imagem" and r["imagem_data"] == "2025-01-18"
    assert r["dias_desde_imagem"] == 4 and r["n_imagens"] == 3
    assert r["faixa_ini"] <= r["data"] <= r["faixa_fim"]

def test_nada_posterior_ao_corte_entra():
    r = E.estimar(CENAS, EM, "BMX OLIMPO IPRO", D(2025, 1, 13), M)
    assert r["imagem_data"] == "2025-01-12"

def test_sem_imagem_cai_no_calendario_com_faixa_ampla():
    r = E.estimar([], EM, "BMX OLIMPO IPRO", D(2025, 1, 13), M)
    assert r["base"] == "calendario" and r["imagem_data"] is None
    assert r["data"] == (EM + dt.timedelta(days=int(round(M["cultivar_dias"]["BMX OLIMPO IPRO"])))).isoformat()
    assert (D.fromisoformat(r["faixa_fim"]) - D.fromisoformat(r["faixa_ini"])).days >= 10

def test_cultivar_desconhecida_usa_media_geral():
    a = E.estimar([], EM, "CULTIVAR NOVA", D(2025, 1, 13), M)
    assert a["data"] == (EM + dt.timedelta(days=int(round(M["media_geral"])))).isoformat()
    assert a["aviso"]

def test_landsat_sem_ndre_nao_quebra():
    cs = [cena("2025-01-12", 0.80, 0.33, None, sensor="L8/9")]
    r = E.estimar(cs, EM, "BMX OLIMPO IPRO", D(2025, 1, 14), M)
    assert r["base"] == "imagem" and r["imagem_sensor"] == "L8/9"

def test_faixa_mais_estreita_perto_da_entrada():
    perto = E.estimar(CENAS, EM, "BMX OLIMPO IPRO", D(2025, 1, 19), M)
    longe = E.estimar([CENAS[0]], EM, "BMX OLIMPO IPRO", D(2025, 1, 6), M)
    larg = lambda r: (D.fromisoformat(r["faixa_fim"]) - D.fromisoformat(r["faixa_ini"])).days
    assert larg(perto) <= larg(longe)

def test_resultado_serializavel():
    r = E.estimar(CENAS, EM, "BMX OLIMPO IPRO", D(2025, 1, 19), M)
    json.dumps(r)

def test_analisar_traz_entrada_no_resultado():
    from painel_variabilidade.core import analise
    reg = {"plantio": D(2024, 10, 10), "emergencia_informada": EM, "ciclo": 105, "cultivar": "BMX OLIMPO IPRO",
           "fazenda": "F1", "safra": "24-25", "cultura": "Soja"}
    cadastro = {"T1": reg}
    medidas = {"T1": [dict(c, ndre_p10=0.4, ndre_med=0.5, ndre_p90=0.6, ndmi_p10=0.1, ndmi_p90=0.3, ndvi_p10=0.5,
                           ndvi_p90=0.9, n_pix=100) for c in CENAS]}
    r = analise.analisar(cadastro, {"T1": (-55.0, -15.0)}, medidas, {"*": {}}, D(2025, 1, 22), {"bloqueio": -30})
    e = r["T1"]["entrada"]
    assert e["base"] == "imagem" and e["imagem_data"] == "2025-01-18" and e["faixa_ini"] <= e["data"] <= e["faixa_fim"]

if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); print("ok", k)
