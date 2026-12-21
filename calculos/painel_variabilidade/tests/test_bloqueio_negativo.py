# -*- coding: utf-8 -*-
import sys, os, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from painel_variabilidade.core import calendario as C

def test_bloqueio_negativo_estende_o_limite_depois_do_fim_do_ciclo():
    reg = {"plantio": dt.date(2024, 10, 10), "emergencia_informada": dt.date(2024, 10, 17), "ciclo": 100}
    c = C.calendario(reg, "emergencia", bloqueio=-30)
    assert c["limite_dados"] == c["fim_ciclo"] + dt.timedelta(days=30)

def test_bloqueio_padrao_continua_igual():
    reg = {"plantio": dt.date(2024, 10, 10), "emergencia_informada": dt.date(2024, 10, 17), "ciclo": 100}
    c = C.calendario(reg, "emergencia", bloqueio=10)
    assert c["limite_dados"] == c["fim_ciclo"] - dt.timedelta(days=10)

if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); print("ok", k)
