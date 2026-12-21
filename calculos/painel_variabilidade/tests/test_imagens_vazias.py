# -*- coding: utf-8 -*-
import sys, os, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from painel_variabilidade.core import analise

D = dt.date
EM = D(2024, 10, 20)

def cena(data, pct=100.0, **k):
    c = {"data": data, "pct_obs": pct, "n_pix": 100, "ndre_p10": 0.4, "ndre_med": 0.5, "ndre_p90": 0.6, "ndmi_p10": 0.1,
         "ndmi_med": 0.2, "ndmi_p90": 0.3, "ndvi_p10": 0.5, "ndvi_med": 0.8, "ndvi_p90": 0.9}
    c.update(k)
    return c

def vazia(data, **k):
    return dict({"data": data, "pct_obs": 0.0, "n_pix": 0, "vazia": True}, **k)

def rodar(medidas):
    reg = {"plantio": D(2024, 10, 10), "emergencia_informada": EM, "ciclo": 105, "cultivar": "BMX OLIMPO IPRO",
           "fazenda": "F1", "safra": "24-25", "cultura": "Soja"}
    return analise.analisar({"T1": reg}, {"T1": (-55.0, -15.0)}, {"T1": medidas}, {"*": {}}, D(2025, 1, 22),
                            {"bloqueio": -30})["T1"]

def test_imagem_vazia_nao_vira_cena_do_calculo():
    r = rodar([cena("2025-01-10"), vazia("2025-01-15"), vazia("2025-01-20", sensor="L8/9")])
    assert [c["data"] for c in r["cenas"]] == ["2025-01-10"]
    assert r["cena"] is None or r["cena"]["data"] != "2025-01-15"

def test_resultado_lista_imagens_sem_dado_com_motivo():
    r = rodar([cena("2025-01-10"), vazia("2025-01-15"), vazia("2025-01-20", sensor="L8/9")])
    v = r["imagens_vazias"]
    assert [(x["data"], x["sensor"]) for x in v] == [("2025-01-15", "S2"), ("2025-01-20", "L8/9")]
    assert all("nuvem" in x["motivo"] for x in v)

def test_vazias_fora_do_periodo_nao_entram():
    r = rodar([cena("2025-01-10"), vazia("2024-10-01"), vazia("2025-02-10")])
    assert r["imagens_vazias"] == []

def test_sem_vazias_lista_vazia():
    assert rodar([cena("2025-01-10")])["imagens_vazias"] == []

def test_entrada_ignora_imagem_vazia():
    a = rodar([cena("2025-01-19")])["entrada"]        # 91 dias de emergida (87% do ciclo): o modelo já vale
    b = rodar([cena("2025-01-19"), vazia("2025-01-21")])["entrada"]
    assert a["data"] == b["data"] and b["imagem_data"] == "2025-01-19"

def test_coletor_guarda_cena_sem_pixel_como_vazia():
    from painel_variabilidade.core import vazias
    assert vazias.cena_vazia("2025-01-15")["vazia"] is True
    assert "sensor" not in vazias.cena_vazia("2025-01-15")          # Sentinel-2 não leva a chave, como as outras
    assert vazias.cena_vazia("2025-01-15", sensor="L8/9")["sensor"] == "L8/9"
    assert vazias.cena_vazia("2025-01-15")["pct_obs"] == 0.0 and vazias.cena_vazia("2025-01-15")["n_pix"] == 0
