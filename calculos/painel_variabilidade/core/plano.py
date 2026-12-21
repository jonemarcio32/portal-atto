"""Plano de colheita: área do talhão, zonas lidas do arquivo e diferença estimada entre zonas, em dias."""
import datetime as dt
import math
import os
import sqlite3

from . import satelites

M_POR_GRAU = 111320.0
MAX_DIAS_ZONAS = 15.0
JANELA_QUEDA_DIAS = 15


def _anel_m2(anel, lat0):
    k = math.cos(math.radians(lat0))
    pts = [(p[0] * M_POR_GRAU * k, p[1] * M_POR_GRAU) for p in anel]
    s = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def _poligono_m2(aneis):
    if not aneis or not aneis[0]:
        return 0.0
    lat0 = sum(p[1] for p in aneis[0]) / len(aneis[0])
    return _anel_m2(aneis[0], lat0) - sum(_anel_m2(a, lat0) for a in aneis[1:])


def area_ha(geom):
    """Área em hectares de um Polygon/MultiPolygon em graus (aproximação plana local). None se não for polígono."""
    try:
        tipo = geom["type"]
        if tipo == "Polygon":
            return round(_poligono_m2(geom["coordinates"]) / 10000.0, 2)
        if tipo == "MultiPolygon":
            return round(sum(_poligono_m2(p) for p in geom["coordinates"]) / 10000.0, 2)
    except (TypeError, KeyError, IndexError):
        pass
    return None


def ler_zonas(caminho):
    """Zonas do gpkg, agrupadas por classe (1 = mais adiantada). Lista vazia se não der para ler."""
    if not caminho or not os.path.exists(caminho):
        return []
    try:
        c = sqlite3.connect("file:%s?mode=ro" % caminho, uri=True)
        try:
            tabela = c.execute("select table_name from gpkg_contents").fetchone()[0]
            linhas = c.execute('select CLASSE, ROTULO, AREA_HA, NDMI_MED, NDRE_MED from "%s"' % tabela).fetchall()
        finally:
            c.close()
    except Exception:  # noqa: BLE001 - arquivo ilegível: sem zonas
        return []
    grupos = {}
    for cl, rot, ha, ndmi, ndre in linhas:
        if cl is None or not ha:
            continue
        g = grupos.setdefault(int(cl), {"classe": int(cl), "rotulo": rot, "area_ha": 0.0, "_m": 0.0, "_e": 0.0})
        g["area_ha"] += float(ha)
        g["_m"] += float(ha) * float(ndmi if ndmi is not None else 0.0)
        g["_e"] += float(ha) * float(ndre if ndre is not None else 0.0)
    total = sum(g["area_ha"] for g in grupos.values())
    saida = []
    for cl in sorted(grupos):
        g = grupos[cl]
        ha = g["area_ha"]
        saida.append({"classe": cl, "rotulo": g["rotulo"], "area_ha": round(ha, 2),
                      "pct": round(100.0 * ha / total, 1) if total else 0.0,
                      "ndmi_med": round(g["_m"] / ha, 4), "ndre_med": round(g["_e"] / ha, 4)})
    return saida


def _dia(s):
    return dt.date.fromisoformat(s[:10]).toordinal()


def queda_diaria(cenas, indice="ndmi"):
    """Queda por dia do índice do talhão nas últimas imagens válidas (até 3, dentro de 15 dias). (queda, motivo)."""
    chave = indice + "_med"
    val = sorted([(_dia(m["data"]), float(m[chave])) for m in cenas or []
                  if m.get("valida") and m.get(chave) is not None])
    if val:
        val = [v for v in val if v[0] >= val[-1][0] - JANELA_QUEDA_DIAS][-3:]
    if len(val) < 2:
        return None, "Precisa de pelo menos 2 imagens válidas nos últimos %d dias." % JANELA_QUEDA_DIAS
    mx = sum(v[0] for v in val) / len(val)
    my = sum(v[1] for v in val) / len(val)
    den = sum((v[0] - mx) ** 2 for v in val)
    queda = -sum((v[0] - mx) * (v[1] - my) for v in val) / den if den else 0.0
    if queda <= 0:
        return None, "O %s ainda não está caindo; sem queda não há como estimar." % indice.upper()
    return queda, ""


def diferenca_dias(zonas, cenas, indice="ndmi"):
    """Estimativa (não validada): diferença do índice entre a primeira e a última zona ÷ queda diária do índice do talhão."""
    chave = indice + "_med"
    zs = sorted(zonas or [], key=lambda z: z["classe"])
    if len(zs) < 2:
        return {"dias": None, "motivo": "O talhão tem uma zona só."}
    queda, motivo = queda_diaria(cenas, indice)
    if queda is None:
        return {"dias": None, "motivo": motivo}
    dif = zs[-1][chave] - zs[0][chave]
    if dif <= 0:
        return {"dias": None, "motivo": "A ordem das classes não bate com o %s (a mais adiantada deveria ter valor menor)." % indice.upper()}
    dias = dif / queda
    if dias > MAX_DIAS_ZONAS:
        return {"dias": None, "queda_dia": round(queda, 4), "motivo": "Diferença de %.0f dias não é plausível; não use." % dias}
    return {"dias": round(dias, 1), "queda_dia": round(queda, 4), "indice": indice, "motivo": ""}


def atraso_por_zona(series, ref, cenas_talhao, indice="ndmi", pct_min=70.0, n_datas=3):
    """Quantos dias cada zona está adiantada (+) ou atrasada (−) em relação ao conjunto das zonas.
    Só vale a diferença relativa na MESMA data e no MESMO satélite (o nível de cada satélite se cancela);
    a régua em dias é a queda diária do índice do talhão."""
    chave = indice + "_med"
    queda, motivo = queda_diaria(cenas_talhao, indice)
    vazio = {"zonas": [], "amplitude": None, "queda_dia": None, "curvas": {}, "motivo": motivo}
    if queda is None:
        return vazio

    def valido(m):
        return m.get(chave) is not None and (m.get("pct_obs") or 0) >= pct_min

    base = {(m["data"], m.get("sensor") or "S2"): float(m[chave]) for m in ref or [] if valido(m)}
    zonas, curvas = [], {}
    for classe in sorted(series, key=lambda c: int(c)):
        rel = sorted([(m["data"], float(m[chave]) - base[(m["data"], m.get("sensor") or "S2")], m.get("sensor") or "S2")
                      for m in series[classe] if valido(m) and (m["data"], m.get("sensor") or "S2") in base])
        curvas[str(classe)] = [[d, round(v, 4), s] for d, v, s in rel]
        ult = rel[-n_datas:]
        if not ult:
            zonas.append({"classe": int(classe), "dias": None, "n_datas": 0, "consistente": False})
            continue
        v = sorted(x[1] for x in ult)
        med = v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2.0
        dias = -med / queda
        cons = all(x[1] >= -0.003 for x in ult) or all(x[1] <= 0.003 for x in ult)
        ok = abs(dias) <= MAX_DIAS_ZONAS
        zonas.append({"classe": int(classe), "dias": round(dias, 1) if ok else None, "n_datas": len(ult), "consistente": cons})
    com = [z["dias"] for z in zonas if z["dias"] is not None]
    r = {"zonas": zonas, "amplitude": round(max(com) - min(com), 1) if len(com) >= 2 else None,
         "queda_dia": round(queda, 4), "curvas": curvas, "motivo": ""}
    if not any(z["n_datas"] for z in zonas):
        r["motivo"] = "Nenhuma zona tem imagem na mesma data e no mesmo satélite do talhão."
    elif r["amplitude"] is None:
        r["motivo"] = "Sem diferença plausível entre as zonas."
    return r


def resumo_zonas(pasta, cenas, indice="ndmi"):
    z = ler_zonas(os.path.join(pasta or "", "zonas.gpkg"))
    if not z:
        return None
    return {"zonas": z, "estimativa": diferenca_dias(z, cenas, indice)}


def areas(entradas):
    """Hectares por talhão, das geometrias salvas (ou, na falta, dos anéis dos polígonos)."""
    r = {}
    for t, g in (entradas.get("geometrias") or {}).items():
        a = area_ha((g or {}).get("geojson"))
        if a:
            r[t] = a
    for t, aneis in (entradas.get("poligonos") or {}).items():
        if t not in r:
            a = area_ha({"type": "Polygon", "coordinates": aneis})
            if a:
                r[t] = a
    return r


def _acha_pasta(pasta, base):
    """A pasta salva; se não existir (outro computador, pasta movida), procura o mesmo nome dentro da pasta dos mapas."""
    if pasta and os.path.isdir(pasta):
        return pasta
    if pasta and base:
        nome = str(pasta).replace("\\", "/").rstrip("/").split("/")[-1]
        cand = os.path.join(base, nome)
        if os.path.isdir(cand):
            return cand
    return None


def zonas_do_painel(conferencias, talhoes, indice="ndmi", base=None):
    """Zonas já geradas de cada talhão (ha, % e diferença estimada em dias), para o plano de colheita.
    Usa o resumo gravado no banco ao gerar as zonas; só lê o arquivo quando o banco é de antes disso."""
    r = {}
    for t, cf in (conferencias or {}).items():
        z = (cf or {}).get("zonas") or {}
        if z.get("situacao") != "geradas":
            continue
        cenas = ((talhoes or {}).get(t) or {}).get("cenas") or []
        if z.get("classes"):
            r[t] = {"zonas": z["classes"], "estimativa": diferenca_dias(z["classes"], cenas, indice)}
        else:
            achada = _acha_pasta(z.get("pasta"), base)
            resumo = resumo_zonas(achada, cenas, indice) if achada else None
            if resumo:
                r[t] = resumo
        if t in r and z.get("atraso"):
            r[t]["atraso"] = z["atraso"]
        if t in r and z.get("curvas_abs"):
            r[t]["curvas_abs"] = z["curvas_abs"]
    return r


def curvas_absolutas(series, ref, pct_min=50.0):
    """Curva de cada zona e do conjunto do talhão: [data, NDMI, NDRE, sensor], só com imagens de boa cobertura.
    O Landsat entra no NDMI deslocado como o do conjunto (diferença das medianas contra o Sentinel-2) e não tem NDRE."""
    ajustada = satelites.ajustar(list(ref or []), pct_min)
    desloc = next((m["ajuste_ndmi"] for m in ajustada if m.get("ajustada") and m.get("ajuste_ndmi") is not None), None)

    def linhas(medidas):
        s2 = {m["data"] for m in medidas if satelites.sensor(m) == satelites.SENTINEL}
        saida = []
        for m in medidas:
            if (m.get("pct_obs") or 0) < pct_min:
                continue
            if satelites.sensor(m) == satelites.SENTINEL:
                nd, ne = m.get("ndmi_med"), m.get("ndre_med")
            else:
                if desloc is None or m["data"] in s2 or m.get("ndmi_med") is None:
                    continue
                nd, ne = m["ndmi_med"] + desloc, None
            if nd is None and ne is None:
                continue
            saida.append([m["data"], None if nd is None else round(nd, 4), None if ne is None else round(ne, 4),
                          satelites.sensor(m)])
        return sorted(saida, key=lambda x: (x[0], x[3]))

    r = {str(k): linhas(v) for k, v in (series or {}).items()}
    r["todas"] = linhas(ref or [])
    return r
