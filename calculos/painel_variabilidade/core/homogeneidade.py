# -*- coding: utf-8 -*-
"""Parte 5: homogeneidade do talhão em MODO DE CALIBRAÇÃO (aprovado em 01/12).
Mede o tamanho da variação (P90 − P10) do NDRE na imagem ou composição do número (sem NDRE, o NDMI, identificado).
A porcentagem (amplitude ÷ referência fixa por índice e cultura) só é ativada depois que você aprovar as referências
('homog_ativa' e 'homog_referencias'); a classe (Muito homogêneo … Muito heterogêneo) ainda não existe: um valor único
não define as cinco classes. Os 15% são só uma referência inicial de comparação ('homog_comparacao'), não uma classe.
Cobertura abaixo do mínimo do número: sem classificação, com o motivo; a medida parcial continua visível.
Não validado em campo."""

# Uniformidade = amplitude (P90−P10) do índice dentro do talhão: quanto MENOR, mais uniforme. As cinco classes só
# acompanham essa amplitude (NDRE, imagem do número); não dependem da fase nem da data estimada (0.25.1).
# Cortes = quintis de 175 talhões das 6 regiões (S2 com 90% ou mais de cobertura, 3 a 12 dias antes da entrada real).
# Não validadas contra a duração da colheita; a amplitude cresce quando o talhão está mais longe da maturação.
CORTES_NDRE = [0.058, 0.074, 0.094, 0.125]
NOMES_CLASSE = ["Muito uniforme", "Uniforme", "Intermediário", "Desuniforme", "Muito desuniforme"]

AVISO_ZONAS = "separação ainda não validada: o mapa mantém a divisão atual das zonas durante a calibração"
CABECALHO_CALIBRACAO = ["talhao", "safra", "cultura", "cultivar", "indice", "estado", "cobertura", "composicao", "datas",
                        "p10", "mediana", "p90", "amplitude", "referencia", "pct", "classe_codigo", "classe", "motivo"]


def _br(x):
    return ("%.0f" % x) if x == int(x) else ("%.1f" % x).replace(".", ",")


def avaliar(cena, sem_numero, p, cultura):
    """cena: a cena do número (ou None); sem_numero: explicação quando não há número; p: parâmetros; cultura: texto."""
    base = {"estado": "sem_numero", "indice": None, "p10": None, "mediana": None, "p90": None, "amplitude": None,
            "cobertura": None, "composicao": False, "datas": [], "referencia": None, "pct": None, "classe": None,
            "acima_comparacao": None, "motivo": "", "classe_codigo": None, "classe_nota": ""}
    if not cena:
        base["motivo"] = "sem número: %s" % ((sem_numero or {}).get("motivo") or "sem imagem suficiente")
        return base
    idx = "ndre" if cena.get("amp_ndre") is not None else "ndmi"
    h = dict(base, indice=idx, p10=cena.get(idx + "_p10"), mediana=cena.get(idx + "_med"), p90=cena.get(idx + "_p90"),
             amplitude=cena.get("amp_" + idx), cobertura=cena.get("pct_obs"),
             composicao=bool(cena.get("composicao")), datas=list(cena.get("datas") or [cena["data"]]))
    nota = " (sem NDRE nesta imagem: usa o NDMI)" if idx == "ndmi" else ""
    if (cena.get("pct_obs") or 0) < p["min_numero"]:
        h["estado"] = "sem_classificacao"
        h["motivo"] = "sem classificação de homogeneidade: cobertura de %s%%, abaixo de %s%%; medida parcial apenas%s" % (
            _br(cena.get("pct_obs") or 0), _br(p["min_numero"]), nota)
        return h
    if idx != "ndre":
        h["classe_nota"] = "sem classe: esta imagem não tem NDRE e os cortes são do NDRE"
    else:
        cortes = p.get("homog_cortes_ndre") or CORTES_NDRE
        cod = 1 + sum(1 for c in cortes if h["amplitude"] >= c)
        h["classe_codigo"], h["classe"] = cod, NOMES_CLASSE[cod - 1]
        h["classe_nota"] = ("classe pela amplitude do NDRE dentro do talhão (menor = mais uniforme); cortes por quintis de talhões "
                            "de soja das 6 regiões; não validada com a duração da colheita")
    ref = ((p.get("homog_referencias") or {}).get(idx) or {}).get(cultura)
    if p.get("homog_ativa") and ref:
        h["estado"], h["referencia"] = "ativa", ref
        h["pct"] = round(100.0 * h["amplitude"] / ref, 1)
        h["acima_comparacao"] = h["pct"] > p.get("homog_comparacao", 15.0)
        h["motivo"] = "porcentagem sobre a referência fixa de %s para %s%s" % (str(ref).replace(".", ","), cultura or "a cultura", nota)
        return h
    h["estado"] = "calibracao"
    h["motivo"] = "em calibração: porcentagem e classe só são ativadas depois que você aprovar as referências" + \
        ("" if not p.get("homog_ativa") else " (falta a referência de %s para %s)" % (idx.upper(), cultura or "a cultura")) + nota
    return h


def csv_calibracao(resultados):
    """(cabeçalho, linhas) só com medidas dos sensores (imagem e composição); sem campos de anotação manual."""
    linhas = []
    for t, r in sorted(resultados.items()):
        h = r.get("homogeneidade") or {}
        linhas.append([t, r.get("safra", ""), r.get("cultura", ""), r.get("cultivar", ""), h.get("indice") or "",
                       h.get("estado") or "", h.get("cobertura"), "sim" if h.get("composicao") else "não",
                       " | ".join(h.get("datas") or []), h.get("p10"), h.get("mediana"), h.get("p90"), h.get("amplitude"),
                       h.get("referencia"), h.get("pct"), h.get("classe_codigo") or "", h.get("classe") or "",
                       h.get("motivo") or ""])
    return CABECALHO_CALIBRACAO, linhas


# ---------------------------------------------------------------- ranking e "precisa de regiões?" (0.26.0)
# Critério PROVISÓRIO, sem validação com a duração real da colheita (esse dado não existe; só há a 1ª entrada):
#   desuniforme (classe 4 ou 5) + área de pelo menos 2 regiões mínimas (2 × 20 ha) + entrada em até 14 dias → "sim".
#   Desuniforme em talhão pequeno → "não" (cada região ficaria abaixo do mínimo). Entrada longe → "talvez" (a amplitude
#   cresce quando o talhão está longe da maturação: reavaliar perto da colheita). Classe 3 ou sem área → "talvez".
DIAS_PERTO = 14


def _regioes(h, area, dias, p):
    from . import regioes as R
    min_ha = p.get("regioes_area_min", R.MIN_HA)
    max_ha = p.get("regioes_area_max", R.MAX_HA)
    cod = h.get("classe_codigo")
    if not cod:
        return {"codigo": "sem_dado", "n": None, "texto": "sem classe de uniformidade: " + (h.get("motivo") or h.get("classe_nota") or "sem dado")}
    if cod <= 2:
        return {"codigo": "nao", "n": None, "texto": "talhão uniforme: colher inteiro"}
    if cod == 3:
        return {"codigo": "talvez", "n": None, "texto": "uniformidade intermediária: olhe o mapa de regiões antes de decidir"}
    if not area:
        return {"codigo": "talvez", "n": None, "texto": "desuniforme, mas a área do talhão não está disponível para decidir"}
    if area < 2 * min_ha:
        return {"codigo": "nao", "n": None,
                "texto": "desuniforme, mas com %s ha cada região ficaria abaixo de %s ha: colher inteiro" % (
                    ("%.0f" % area), ("%.0f" % min_ha))}
    n = R.n_regioes(area, min_ha, max_ha)
    if dias is not None and dias > p.get("regioes_dias_max", DIAS_PERTO):
        return {"codigo": "talvez", "n": n,
                "texto": "desuniforme, mas a entrada é em %d dias: a amplitude cresce longe da maturação; reavalie perto da colheita" % dias}
    return {"codigo": "sim", "n": n, "texto": "desuniforme e grande (%s ha): vale dividir em %d regiões" % (("%.0f" % area), n)}


def variacao_pct(amp, mediana, indice):
    """Variação relativa em %: amplitude (P90−P10) ÷ base positiva do índice. NDRE e NDVI: a própria mediana (nula se < 0,1).
    NDMI: mediana + 1, porque ele vai de −1 a 1 e fica perto de zero no começo do ciclo, o que fazia a % passar de 100%."""
    if amp is None or mediana is None:
        return None
    base = (mediana + 1.0) if indice == "ndmi" else mediana
    if base < (0.5 if indice == "ndmi" else 0.1):
        return None
    return round(100.0 * amp / base, 1)


def ranking(resultados, areas, p=None):
    """Lista ordenada do talhão MAIS desuniforme (1º, maior amplitude do NDRE) ao MAIS uniforme (último), a mesma orientação da fila "Hoje".
    Talhões sem classe (cobertura baixa, sem NDRE, sem número) vêm no fim, sem posição."""
    p = dict(p or {})
    p.setdefault("min_numero", 90)
    linhas = []
    for t, r in (resultados or {}).items():
        h = r.get("homogeneidade") or {}
        cena = r.get("cena") or {}
        dias = (r.get("entrada") or {}).get("dias_restantes")
        area = (areas or {}).get(t)
        tem = bool(h.get("classe_codigo"))
        linhas.append({
            "talhao": t, "fazenda": r.get("fazenda", ""), "cultura": r.get("cultura", ""), "area_ha": area,
            "amp_ndre": cena.get("amp_ndre") if cena.get("amp_ndre") is not None else (h.get("amplitude") if h.get("indice") == "ndre" else None),
            "amp_ndmi": cena.get("amp_ndmi"), "classe_codigo": h.get("classe_codigo"), "classe": h.get("classe"),
            "cobertura": h.get("cobertura"), "data_imagem": (h.get("datas") or [None])[-1], "dias_entrada": dias,
            "pct_ndre": variacao_pct(cena.get("amp_ndre"), cena.get("ndre_med"), "ndre"),
            "pct_ndmi": variacao_pct(cena.get("amp_ndmi"), cena.get("ndmi_med"), "ndmi"),
            "regioes": _regioes(h, area, dias, p), "_tem": tem})
    com = sorted([x for x in linhas if x["_tem"]], key=lambda x: (-x["amp_ndre"], x["talhao"]))
    sem = sorted([x for x in linhas if not x["_tem"]], key=lambda x: x["talhao"])
    for i, x in enumerate(com, 1):
        x["posicao"], x["de"] = i, len(com)
    for x in sem:
        x["posicao"], x["de"] = None, len(com)
    for x in com + sem:
        x.pop("_tem")
    return com + sem
