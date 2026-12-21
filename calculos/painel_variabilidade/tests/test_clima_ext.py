# -*- coding: utf-8 -*-
import datetime as dt

from painel_variabilidade.core import clima_ext as c


def _ms(d):
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


def test_era5_converte_metro_em_mm_e_joule_em_megajoule():
    cab = ["id", "longitude", "latitude", "time", "total_precipitation_sum", "surface_solar_radiation_downwards_sum"]
    linhas = [["a", 0, 0, _ms(dt.date(2025, 1, 10)), 0.0123, 21500000.0],
              ["b", 0, 0, _ms(dt.date(2025, 1, 11)), None, 20000000.0],
              ["c", 0, 0, _ms(dt.date(2025, 1, 12)), -0.0001, 18000000.0]]
    r = c.era5(cab, linhas)
    assert r == {dt.date(2025, 1, 10): (12.3, 21.5), dt.date(2025, 1, 12): (0.0, 18.0)}


def _passos(horas, chuva_por_bloco, temp, rad):
    return [{"F": f, "temp": temp(f), "chuva": chuva_por_bloco if f % 6 == 0 else 0.5, "rad": rad(f)} for f in horas]


def test_gfs_soma_so_blocos_de_6_horas_e_exige_os_4_do_dia():
    # rodada às 00 UTC = 20h local de 09/01; o dia local 10/01 vai de F=4 a F=28 e tem os blocos que terminam em F=12, 18, 24 e 30
    criacao = dt.datetime(2025, 1, 10, 0, 0)
    passos = _passos(range(1, 49), 2.0, lambda f: 20 + (f % 24) / 2.0, lambda f: 400.0)
    r = c.gfs(criacao, passos)
    d = dt.date(2025, 1, 10)
    assert d in r
    tmin, tmax, mm, mj = r[d]
    assert mm == 8.0                    # 4 blocos de 6 h x 2 mm; os passos de 0,5 mm fora de múltiplo de 6 não entram
    assert abs(mj - 400.0 * 86400 / 1e6) < 0.01
    assert tmin <= tmax
    assert dt.date(2025, 1, 9) not in r and dt.date(2025, 1, 11) not in r  # só 1 e 3 blocos


def test_gfs_dia_incompleto_fica_de_fora():
    criacao = dt.datetime(2025, 1, 10, 0, 0)
    passos = _passos(range(1, 13), 2.0, lambda f: 25.0, lambda f: 300.0)   # só 12 h de previsão
    assert c.gfs(criacao, passos) == {}


def test_montar_real_vence_previsao_e_marca_faltas():
    real = {dt.date(2025, 1, 10): (5.0, 20.0), dt.date(2025, 1, 11): (0.0, 21.0)}
    prev = {dt.date(2025, 1, 11): (20.0, 30.0, 99.0, 99.0), dt.date(2025, 1, 13): (21.0, 31.0, 7.0, 19.0)}
    serie, resumo = c.montar(real, prev, dt.date(2025, 1, 10), dt.date(2025, 1, 14))
    assert serie["2025-01-11"] == [0.0, 21.0, "real"]
    assert serie["2025-01-13"] == [7.0, 19.0, "previsao"]
    assert "2025-01-12" not in serie and "2025-01-14" not in serie
    assert resumo == {"dias": 5, "real": 2, "previsao": 1, "faltam": 2, "falta_ini": "2025-01-12", "falta_fim": "2025-01-14"}
