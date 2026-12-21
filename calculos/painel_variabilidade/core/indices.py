# -*- coding: utf-8 -*-
"""Tabela por data com NDVI, NDRE e NDMI lado a lado, só para comparação.
Os três são medidos nos mesmos pixels de cada data. Não entra no número, no ranking nem nas zonas."""

CAMPOS = ["%s_%s" % (i, s) for i in ("ndvi", "ndre", "ndmi") for s in ("p10", "med", "p90")]
CABECALHO = ["talhao", "safra", "cultivar", "dados_ate", "data", "dias_apos_emergencia", "graus_dia",
             "sensor", "pct_observado", "pixels", "valida", "cena_do_numero",
             "amp_ndvi", "amp_ndre", "amp_ndmi"] + CAMPOS + ["suspeita", "alerta_imagem", "cloud_score_mediano"]


def por_data(resultados):
    """(cabeçalho, linhas) com todas as cenas guardadas no cálculo."""
    linhas = []
    for t, r in sorted(resultados.items()):
        usada = (r.get("cena") or {}).get("data")
        for m in r.get("cenas", []):
            linhas.append([t, r.get("safra", ""), r.get("cultivar", ""), r.get("dados_ate", ""), m["data"],
                           m.get("dae"), m.get("gd"), "Landsat 8/9" if m.get("sensor") == "L8/9" else "Sentinel-2", m.get("pct_obs"), m.get("n_pix"),
                           "sim" if m.get("valida") else "nao", "sim" if m["data"] == usada else "nao",
                           m.get("amp_ndvi"), m.get("amp_ndre"), m.get("amp_ndmi")] + [m.get(c) for c in CAMPOS]
                          + [m.get("suspeita") or "", m.get("alerta_img") or "", m.get("cs_med")])
    return CABECALHO, linhas
