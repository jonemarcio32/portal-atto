#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pipeline do Portal ATTO — Painel de Variabilidade.

Reaproveita SEM ALTERAÇÕES os módulos originais em calculos/painel_variabilidade/core/:
- core/entrada.py (+ modelo_entrada.json)
- core/entrada_clima.py
- core/homogeneidade.py
- core/regioes.py
- core/ranking.py

Lê a planilha Datas_plantio.xlsx e (opcionalmente) MAPA GERAL 2027.geojson e cenas GEE,
e grava um arquivo JSON compacto para ser carregado no navegador pelo Portal ATTO.
"""
import argparse
import datetime as dt
import json
import os
import sys

import openpyxl

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, "calculos"))

from painel_variabilidade.core import entrada as E  # noqa: E402
from painel_variabilidade.core import homogeneidade as H  # noqa: E402
from painel_variabilidade.core import ranking as RK  # noqa: E402
from painel_variabilidade.core import regioes as RG  # noqa: E402


def _norm_txt(val):
    if val is None:
        return ""
    return str(val).strip()


def _parse_date(val):
    if val is None or val == "":
        return None
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, dt.date):
        return val
    s = str(val).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def _parse_float(val):
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(str(val).strip().replace(",", "."))
    except ValueError:
        return None


def ler_planilha_plantio(caminho_xlsx):
    wb = openpyxl.load_workbook(caminho_xlsx, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    header = [_norm_txt(h).upper() for h in rows[0]]

    def idx(*nomes):
        for n in nomes:
            for i, h in enumerate(header):
                if h == n.upper():
                    return i
        return None

    i_reg = idx("REGIÃO", "REGIAO")
    i_tal = idx("TALHÃO", "TALHAO")
    i_faz = idx("FAZENDA")
    i_prop = idx("PROPRIEDADE")
    i_area = idx("ÁREA", "AREA")
    i_man = idx("MANEJO")
    i_var = idx("VARIEDADE", "CULTIVAR")
    i_cic = idx("CICLO")
    i_pla = idx("DATA INICIO PLANTIO", "PLANTIO")
    i_eme = idx("DATA EMERGÊNCIA", "DATA EMERGENCIA", "EMERGENCIA")
    i_col = idx("DATA DE COLHEITA", "COLHEITA")

    registros = []
    for row in rows[1:]:
        if not row or i_tal is None or row[i_tal] is None:
            continue
        talhao = _norm_txt(row[i_tal])
        if not talhao:
            continue
        regiao = _norm_txt(row[i_reg]) if i_reg is not None else ""
        fazenda = _norm_txt(row[i_faz]) if i_faz is not None else ""
        propriedade = _norm_txt(row[i_prop]) if i_prop is not None else ""
        area = _parse_float(row[i_area]) if i_area is not None else None
        manejo = _norm_txt(row[i_man]) if i_man is not None else ""
        variedade = _norm_txt(row[i_var]) if i_var is not None else ""
        ciclo = _parse_float(row[i_cic]) if i_cic is not None else None
        plantio = _parse_date(row[i_pla]) if i_pla is not None else None
        emergencia = _parse_date(row[i_eme]) if i_eme is not None else None
        colheita = _parse_date(row[i_col]) if i_col is not None else None

        registros.append({
            "chave": f"{fazenda}|{talhao}".strip().upper(),
            "regiao_agronomica": regiao,
            "fazenda": fazenda,
            "talhao": talhao,
            "propriedade": propriedade,
            "area_ha": round(area, 2) if area is not None else None,
            "manejo": manejo,
            "cultura": "SOJA",
            "cultivar": variedade,
            "ciclo_dias": int(round(ciclo)) if ciclo is not None else None,
            "data_plantio": plantio.isoformat() if plantio else None,
            "data_emergencia": emergencia.isoformat() if emergencia else None,
            "data_colheita_planilha": colheita.isoformat() if colheita else None,
        })
    return registros


def carregar_geometrias_resumo(caminho_geojson):
    if not caminho_geojson or not os.path.exists(caminho_geojson):
        return {}, None
    with open(caminho_geojson, "r", encoding="utf-8") as f:
        gj = json.load(f)
    mapa = {}
    for feat in gj.get("features", []):
        props = feat.get("properties") or {}
        talhao = _norm_txt(props.get("TALHAO") or props.get("talhao") or "")
        desc = _norm_txt(props.get("description") or "")
        if not talhao:
            continue
        fazenda = ""
        if "Fazenda:" in desc:
            part = desc.split("Fazenda:", 1)[1].split("|", 1)[0]
            fazenda = part.strip()
        chave = f"{fazenda}|{talhao}".upper() if fazenda else talhao.upper()
        mapa[chave] = feat.get("geometry")
        mapa.setdefault(talhao.upper(), feat.get("geometry"))
    return mapa, gj.get("crs")


def variacao_relativa_pct(amplitude, mediana):
    """Regra do plugin (0.21.0): variação em % = amplitude (P90-P10) / mediana.
    Se |mediana| < 0.05 a % fica instável e retorna None."""
    if amplitude is None or mediana is None or abs(mediana) < 0.05:
        return None
    return round((amplitude / mediana) * 100.0, 1)


def classificar_homogeneidade_ndre(amp_ndre):
    """Usa os cortes originais de painel_variabilidade/core/homogeneidade.py."""
    if amp_ndre is None:
        return None
    cortes = getattr(H, "CORTES_NDRE", [0.058, 0.074, 0.094, 0.125])
    nomes = getattr(H, "NOMES", [
        "Muito homogêneo",
        "Homogêneo",
        "Intermediário",
        "Heterogêneo",
        "Muito heterogêneo",
    ])
    for i, c in enumerate(cortes):
        if amp_ndre <= c:
            return nomes[i]
    return nomes[-1]


def estimar_entrada_talhao(rec, cenas_talhao, modelo, data_corte):
    """Chama core/entrada.py quando há cenas e emergência; caso contrário usa referência da planilha."""
    em = dt.date.fromisoformat(rec["data_emergencia"]) if rec.get("data_emergencia") else None
    ciclo = rec.get("ciclo_dias") or 120

    if cenas_talhao and em:
        est = E.estimar(cenas_talhao, data_corte, em, ciclo, modelo=modelo)
        if est:
            return {
                "data": est.get("data"),
                "dias_restantes": est.get("dias_restantes"),
                "faixa_ini": est.get("faixa_ini"),
                "faixa_fim": est.get("faixa_fim"),
                "base": est.get("base", "imagem"),
                "imagem_data": est.get("imagem_data"),
                "aviso": est.get("aviso", ""),
            }

    # Sem cena GEE: usa data de colheita da planilha ou emergência + ciclo
    data_ref = None
    base = "planilha"
    if rec.get("data_colheita_planilha"):
        data_ref = dt.date.fromisoformat(rec["data_colheita_planilha"])
    elif em:
        data_ref = em + dt.timedelta(days=int(ciclo))
        base = "ciclo"
    if data_ref is None:
        return None
    return {
        "data": data_ref.isoformat(),
        "dias_restantes": (data_ref - data_corte).days,
        "faixa_ini": None,
        "faixa_fim": None,
        "base": base,
        "imagem_data": None,
        "aviso": "Sem imagem Sentinel-2 anexada; estimativa baseada em data de plantio/ciclo.",
    }


def gerar(args):
    data_corte = dt.date.fromisoformat(args.corte) if args.corte else dt.date.today()
    registros = ler_planilha_plantio(args.planilha)
    modelo = E.carregar_modelo()

    cenas_por_talhao = {}
    if args.cenas and os.path.exists(args.cenas):
        with open(args.cenas, "r", encoding="utf-8") as f:
            cenas_por_talhao = json.load(f)

    geom_map, _ = carregar_geometrias_resumo(args.geojson) if args.geojson else ({}, None)

    resultados_ranking = {}
    talhoes_saida = []

    for rec in registros:
        chave = rec["chave"]
        cenas = cenas_por_talhao.get(chave) or cenas_por_talhao.get(rec["talhao"]) or []
        ent = estimar_entrada_talhao(rec, cenas, modelo, data_corte)

        cena_ref = None
        if cenas:
            uteis = [c for c in cenas if (c.get("pct_obs") or 0) >= 50.0]
            uteis.sort(key=lambda c: c.get("data", ""))
            cena_ref = uteis[-1] if uteis else cenas[-1]

        amp_ndre = cena_ref.get("amp_ndre") if cena_ref else None
        med_ndre = cena_ref.get("ndre_med") if cena_ref else None
        amp_ndmi = cena_ref.get("amp_ndmi") if cena_ref else None
        med_ndmi = cena_ref.get("ndmi_med") if cena_ref else None

        area = rec.get("area_ha") or 0.0
        n_reg = RG.n_regioes(area)
        area_reg_media = round(area / n_reg, 1) if area and n_reg else None
        regioes_lista = [
            {
                "codigo": RG.nome(i),
                "rotulo": RG.rotulo(i, n_reg),
                "area_estimada_ha": area_reg_media,
                "aviso_area": RG.aviso_area(area_reg_media),
            }
            for i in range(1, n_reg + 1)
        ]

        resultados_ranking[chave] = {
            "safra": args.safra,
            "cultura": rec["cultura"],
            "cultivar": rec["cultivar"],
            "cena": cena_ref,
        }

        item = {
            **rec,
            "safra": args.safra,
            "entrada_prevista": ent,
            "homogeneidade": {
                "indice": "NDRE",
                "amp_ndre": amp_ndre,
                "med_ndre": med_ndre,
                "var_pct_ndre": variacao_relativa_pct(amp_ndre, med_ndre),
                "classe_ndre": classificar_homogeneidade_ndre(amp_ndre),
                "amp_ndmi": amp_ndmi,
                "med_ndmi": med_ndmi,
                "var_pct_ndmi": variacao_relativa_pct(amp_ndmi, med_ndmi),
                "data_imagem": cena_ref.get("data") if cena_ref else None,
                "pct_obs": cena_ref.get("pct_obs") if cena_ref else None,
            },
            "regioes": {
                "quantidade": n_reg,
                "min_ha": RG.MIN_HA,
                "max_ha": RG.MAX_HA,
                "itens": regioes_lista,
            },
            "ranking": None,
            "geometry": (
                geom_map.get(chave) or geom_map.get(rec["talhao"].upper())
                if args.incluir_geometria
                else None
            ),
        }
        talhoes_saida.append(item)

    rk_map = RK.lugares(resultados_ranking, indice="ndre")
    for item in talhoes_saida:
        item["ranking"] = rk_map.get(item["chave"])

    # Ordem padrão: Entrada prevista (mais próxima primeiro)
    talhoes_saida.sort(
        key=lambda x: (
            (x.get("entrada_prevista") or {}).get("data") or "9999-12-31",
            x.get("fazenda") or "",
            x.get("talhao") or "",
        )
    )

    payload = {
        "meta": {
            "portal": "Portal ATTO — Agricultura Digital",
            "plugin_origem": "Painel de Variabilidade v0.28.6",
            "safra": args.safra,
            "data_corte": data_corte.isoformat(),
            "gerado_em": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "total_talhoes": len(talhoes_saida),
            "com_imagem_gee": sum(1 for t in talhoes_saida if t["homogeneidade"]["amp_ndre"] is not None),
            "regra_variacao_pct": "amplitude (P90 − P10) ÷ mediana; oculta se |mediana| < 0,05",
            "regra_regioes_ha": f"{RG.MIN_HA:.0f} a {RG.MAX_HA:.0f} ha",
        },
        "talhoes": talhoes_saida,
    }

    os.makedirs(os.path.dirname(os.path.abspath(args.saida)), exist_ok=True)
    with open(args.saida, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print(f"Gerado: {args.saida} ({len(talhoes_saida)} talhões, corte {data_corte.isoformat()}).")


def main():
    p = argparse.ArgumentParser(description="Gera dados JSON para o Portal ATTO (Painel de Variabilidade).")
    p.add_argument("--planilha", default=os.path.join(RAIZ, "Datas_plantio.xlsx"))
    p.add_argument("--geojson", default=os.path.join(RAIZ, "MAPA GERAL 2027.geojson"))
    p.add_argument("--cenas", default="", help="JSON opcional com cenas coletadas do Google Earth Engine.")
    p.add_argument("--safra", default="2026/2027")
    p.add_argument("--corte", default="", help="Data de corte AAAA-MM-DD (padrão: hoje).")
    p.add_argument("--incluir-geometria", action="store_true", help="Inclui polígonos GeoJSON no arquivo de saída.")
    p.add_argument("--saida", default=os.path.join(RAIZ, "saida_variabilidade", "variabilidade_portal.json"))
    gerar(p.parse_args())


if __name__ == "__main__":
    main()
