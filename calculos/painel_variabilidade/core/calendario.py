# -*- coding: utf-8 -*-
"""Calendário do alerta (seção 5 do documento do projeto)."""
import datetime as dt

CICLO_DA_EMERGENCIA = "emergencia"
CICLO_DO_PLANTIO = "plantio"


def calendario(reg, ciclo_desde, dias_emerg=5, antecedencia=15, faixa=5, previa=7, bloqueio=7, janela=35):
    if ciclo_desde not in (CICLO_DA_EMERGENCIA, CICLO_DO_PLANTIO):
        raise ValueError("Informe se o ciclo conta do plantio ou da emergência.")
    d = lambda n: dt.timedelta(days=n)
    if reg.get("emergencia_informada"):
        emerg, origem = reg["emergencia_informada"], "informada"
    elif reg.get("plantio") is None:
        raise ValueError("Sem data de emergência nem plantio: não há como contar o ciclo.")
    else:
        emerg, origem = reg["plantio"] + d(dias_emerg), "estimada"
    if ciclo_desde == CICLO_DO_PLANTIO:
        base = reg.get("plantio")
        if base is None:  # nenhuma data é deduzida de outra neste sentido
            raise ValueError("Sem data de plantio: o ciclo conta do plantio.")
    else:
        base = emerg
    referencia = base + d(reg["ciclo"] - antecedencia)
    return {"emergencia": emerg, "emergencia_origem": origem, "referencia": referencia,
            "previa": referencia - d(previa), "janela_ini": referencia - d(janela), "faixa_ini": referencia - d(faixa),
            "faixa_fim": referencia + d(faixa), "fim_ciclo": base + d(reg["ciclo"]),
            # último dia que pode ser usado: depois disso pode haver efeito de dessecação
            "limite_dados": base + d(reg["ciclo"] - bloqueio),
            "aviso": ""}


def situacao(cal, corte):
    if corte < cal["emergencia"]:
        return "antes_emergencia"
    if corte < cal["previa"]:
        return "aguardando"
    if corte <= cal["referencia"]:
        return "na_janela"
    return "prazo_encerrado"
