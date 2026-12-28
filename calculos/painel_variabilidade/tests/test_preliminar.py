# -*- coding: utf-8 -*-
import datetime as dt

from painel_variabilidade.core import preliminar as pr

D = dt.date


def test_gli_planta_verde_e_solo():
    assert pr.gli(0.05, 0.12, 0.04) > 0.2      # folha: verde domina
    assert pr.gli(0.30, 0.20, 0.12) < 0.0      # solo: vermelho domina
    assert pr.gli(0, 0, 0) is None


def test_preliminar_do_dia_aparece_marcada():
    c = {"data": "2026-12-20", "sensor": "L8/9 RT", "pct_obs": 80.0, "iaf_rgb_med": 0.31}
    out = pr.efetivas([c], [], D(2026, 11, 26), D(2026, 12, 20))
    assert len(out) == 1 and out[0]["preliminar"] is True and "PRELIMINAR" in out[0]["aviso"]


def test_com_hls_na_mesma_data_segue_o_fluxo_normal():
    c = {"data": "2026-12-20", "pct_obs": 80.0}
    hls_vazia = {"data": "2026-12-20", "sensor": "L8/9", "vazia": True}
    assert pr.efetivas([c], [hls_vazia], D(2026, 11, 26), D(2026, 12, 20)) == []
    s2 = {"data": "2026-12-20", "sensor": "S2"}      # Sentinel-2 no mesmo dia não tira a preliminar
    assert len(pr.efetivas([c], [s2], D(2026, 11, 26), D(2026, 12, 20))) == 1


def test_fora_da_janela_nao_entra():
    cs = [{"data": "2026-11-20"}, {"data": "2026-12-21"}]
    assert pr.efetivas(cs, [], D(2026, 11, 26), D(2026, 12, 20)) == []


def test_estatisticas_sem_pixel_limpo():
    assert pr.estatisticas({"data": "2026-12-20", "GLI_count": 0}, 100) is None
    e = pr.estatisticas({"data": "2026-12-20", "GLI_count": 50, "GLI_p10": 0.1, "GLI_p50": 0.2, "GLI_p90": 0.3}, 100)
    assert e["pct_obs"] == 50.0 and e["iaf_rgb_med"] == 0.2 and e["sensor"] == "L8/9 RT"


def test_janela_de_busca_inclui_o_dia_final():
    from painel_variabilidade.motor_zonas import selection as sel
    s, e = sel.expand_window("2026-11-26", "2026-12-20", 0, 0)
    assert e == "2026-12-20" and sel.next_day(e) == "2026-12-21"      # filterDate(fim exclusivo) cobre o dia 20


def test_analisar_guarda_preliminar_e_nao_muda_o_ranking():
    from painel_variabilidade.core import analise
    reg = {"talhao": "1", "plantio": None, "emergencia_informada": D(2026, 10, 31), "ciclo": 111, "safra": "26-27",
           "cultura": "SOJA", "cultivar": "M 7426 I2X", "fazenda": "F"}
    clima = {"*": {D(2026, 11, 1) + dt.timedelta(days=i): (19.0, 30.0) for i in range(60)}}
    cena = {"data": "2026-12-05", "pct_obs": 100.0, "n_pix": 100, "ndre_p10": .4, "ndre_med": .5, "ndre_p90": .6,
            "ndmi_p10": .1, "ndmi_med": .2, "ndmi_p90": .3, "ndvi_p10": .5, "ndvi_med": .8, "ndvi_p90": .9}
    pre = {"1": [{"data": "2026-12-20", "sensor": "L8/9 RT", "pct_obs": 90.0, "iaf_rgb_med": 0.3}]}
    corte = D(2026, 12, 20)
    sem = analise.analisar({"1": reg}, {"1": (-55.0, -15.0)}, {"1": [cena]}, clima, corte, {})["1"]
    com = analise.analisar({"1": reg}, {"1": (-55.0, -15.0)}, {"1": [cena]}, clima, corte, {}, preliminares=pre)["1"]
    assert sem["preliminares"] == []
    assert len(com["preliminares"]) == 1 and com["preliminares"][0]["preliminar"] is True
    assert com["entrada"]["data"] == sem["entrada"]["data"] and com["alerta_ajustado"] == sem["alerta_ajustado"]


def test_s2_preliminar_some_quando_ha_s2_tratado_na_data():
    import datetime as dt
    from painel_variabilidade.core import preliminar as P
    prelim = [{"data": "2026-12-10", "sensor": P.SENSOR_S2, "n_pix": 9, "pct_obs": 80.0},
              {"data": "2026-12-12", "sensor": P.SENSOR_S2, "n_pix": 9, "pct_obs": 80.0},
              {"data": "2026-12-12", "sensor": P.SENSOR, "n_pix": 9, "pct_obs": 80.0}]
    medidas = [{"data": "2026-12-10", "sensor": "S2"}, {"data": "2026-12-12", "sensor": "L8/9"}]
    r = P.efetivas(prelim, medidas, dt.date(2026, 11, 1), dt.date(2026, 12, 20))
    assert [(x["data"], x["sensor"]) for x in r] == [("2026-12-12", P.SENSOR_S2)]


def test_estatisticas_guarda_o_sensor():
    from painel_variabilidade.core import preliminar as P
    c = P.estatisticas({"data": "2026-12-12", "GLI_count": 50, "GLI_p50": 0.1}, 100, sensor=P.SENSOR_S2)
    assert c["sensor"] == P.SENSOR_S2


def test_indice_rgb_cai_quando_o_vermelho_sobe_e_acompanha_o_claro_mais_adiantado():
    """0.29.1 (NGRDI): lavoura que amarela reflete mais vermelho; o índice tem de cair (claro = mais adiantado)."""
    verde = pr.gli(0.04, 0.08, 0.07)
    amarelando = pr.gli(0.07, 0.09, 0.07)
    seca = pr.gli(0.12, 0.11, 0.08)
    assert verde > amarelando > seca
    assert abs(pr.gli(0.04, 0.08, 0.07) - (0.08 - 0.04) / (0.08 + 0.04)) < 1e-12
