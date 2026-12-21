# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from painel_variabilidade.core import liberacao, impressao

def F(cod): return {"codigo": cod, "nome": cod}
def S(cod, dias=30): return {"codigo": cod, "dias": dias}

def test_acumulando_e_entrada_longe_nao_libera():
    r = liberacao.avaliar(F("acumulando"), S(1, 35))
    assert r["liberada"] is False and r["codigo"] == "aguardar"
    assert "vigor" in r["texto"] and "35 dias" in r["texto"]

def test_plato_e_entrada_longe_nao_libera():
    assert liberacao.avaliar(F("plato"), S(1, 20))["liberada"] is False

def test_queda_do_pico_libera_mesmo_com_sentinela_1():
    for c in ("inicio_queda", "maturando"):
        r = liberacao.avaliar(F(c), S(1, 25))
        assert r["liberada"] is True and r["codigo"] == "ok"

def test_entrada_em_ate_10_dias_libera():
    for s in (2, 3, 4, 5):
        assert liberacao.avaliar(F("acumulando"), S(s, 5))["liberada"] is True

def test_sem_dado_de_fase_e_sentinela_1_nao_libera_e_diz_por_que():
    r = liberacao.avaliar(F("sem_dado"), S(1, 30))
    assert r["liberada"] is False and "fase" in r["texto"]

def test_sem_nada_nao_quebra():
    assert liberacao.avaliar(None, None)["liberada"] is False

def test_prontos_traz_aviso_quando_nao_liberada(tmp_path):
    gp = tmp_path / "zonas.gpkg"; gp.write_text("x")
    cenas = [{"data": "2026-11-13", "ndre_med": 0.65, "ndmi_med": 0.3, "pct_obs": 100, "valida": True},
             {"data": "2026-12-05", "ndre_med": 0.78, "ndmi_med": 0.4, "pct_obs": 100, "valida": True}]
    res = {"1002": {"fazenda": "F", "dados_ate": "2026-12-06", "cenas": cenas, "sentinela": S(1, 35)}}
    conf = {"1002": {"zonas": {"situacao": "geradas", "pasta": str(tmp_path), "classes": [1, 2, 3]}}}
    it = impressao.prontos(res, conf)["1002"]
    assert it["liberada"] is False and "vigor" in it["aviso_fase"]

def test_aviso_regioes_junta_so_os_nao_liberados():
    itens = [{"talhao": "1002", "liberada": False, "aviso_fase": "a"}, {"talhao": "1003", "liberada": True, "aviso_fase": ""},
             {"talhao": "1004", "liberada": False, "aviso_fase": "b"}]
    t = impressao.aviso_regioes(itens)
    assert "1002" in t and "1004" in t and "1003" not in t and "maturação" in t
    assert impressao.aviso_regioes([itens[1]]) == ""
