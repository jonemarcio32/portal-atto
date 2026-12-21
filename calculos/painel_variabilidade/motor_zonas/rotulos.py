# -*- coding: utf-8 -*-
"""Rótulos em linguagem simples para o resumo por talhão. Sem dependência do QGIS; só apresentação."""
import re


def _br(iso):
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(iso or ""))
    return "%s/%s/%s" % (m.group(3), m.group(2), m.group(1)[2:]) if m else (str(iso) if iso else None)


def origem_numero(st, meta):
    """De qual imagem vêm NDRE/NDMI/NDVI do talhão no resumo: a imagem principal, só nos pixels válidos dela
    (talhao_stats), e não a composição dos mapas. None se não houver nada a dizer."""
    data, sensor = _br(meta.get("data_optico")), meta.get("sensor_optico")
    frac = st.get("opt_frac_principal")
    if not data and frac is None:
        return None
    if st.get("medias_origem") == "composicao":
        t = ("NDRE e NDMI do talhão: composição das imagens usadas no mapa, porque a imagem principal %s%s mostrou só %s do talhão "
             "(abaixo do mínimo); NDVI: imagem principal" % (data or "(data não registrada)", " (%s)" % sensor if sensor else "",
                                                          "%d%%" % round(100.0 * float(frac)) if frac is not None else "parte"))
        return t
    t = "NDRE, NDMI e NDVI do talhão: imagem principal %s" % (data or "(data não registrada)")
    if sensor:
        t += " (%s)" % sensor
    t += ", só os pixels sem nuvem dela"
    if frac is not None:
        t += " (%d%% do talhão)" % round(100.0 * float(frac))
    return t + "; não é a composição dos mapas"
