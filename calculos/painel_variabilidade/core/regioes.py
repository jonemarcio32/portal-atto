# -*- coding: utf-8 -*-
"""Regiões de colheita (antes "zonas"): nome R1, R2, R3…, quantidade pela área do talhão e aviso de área.

Regra de 03/12: depois de regionalizar, cada região fica entre 20 e 70 ha. O corte automático segue a maturação
(R1 = a mais adiantada); o ajuste final é à mão na camada editável, com o aviso de área como guia."""
import math

MIN_HA = 20.0
MAX_HA = 70.0
PADRAO = 3
MINIMO_MOTOR = 2
TETO_MOTOR = 5


def _br(x):
    return ("%.0f" % x) if abs(x - round(x)) < 1e-9 else ("%.1f" % x).replace(".", ",")


def n_regioes(area_ha, min_ha=MIN_HA, max_ha=MAX_HA, padrao=PADRAO):
    """Quantas regiões pedir ao motor: 3 por padrão; mais se 3 passariam do máximo; menos se ficariam abaixo do mínimo."""
    if not area_ha or area_ha <= 0:
        return padrao
    n = min(padrao, int(math.floor(area_ha / min_ha)))
    n = max(n, int(math.ceil(area_ha / max_ha)))
    return max(MINIMO_MOTOR, min(TETO_MOTOR, n))


def nome(c):
    return "R%d" % int(c)


def rotulo(c, n):
    if c == 1:
        return "%s · mais adiantada (colhe primeiro)" % nome(c)
    if c == n:
        return "%s · mais atrasada" % nome(c)
    return "%s · intermediária" % nome(c)


def aviso_area(area_ha, min_ha=MIN_HA, max_ha=MAX_HA):
    if area_ha is None:
        return ""
    if area_ha < min_ha:
        return "abaixo de %s ha (%s ha): junte com a região vizinha" % (_br(min_ha), _br(area_ha))
    if area_ha > max_ha:
        return "acima de %s ha (%s ha): divida a região à mão" % (_br(max_ha), _br(area_ha))
    return ""
