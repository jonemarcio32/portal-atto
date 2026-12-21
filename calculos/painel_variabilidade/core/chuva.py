# -*- coding: utf-8 -*-
"""Chuva diária por talhão, importada de um CSV (botão "Importar chuva")."""
import re

from .tabela import chave_talhao, ler_data, ler_tabela, normalizar

_SIM = {"sim", "s", "1", "true", "x", "irrigado", "yes", "y"}
_NOMES_CHUVA = ("chuva", "media", "mm", "precipitacao", "precip")


def _numero(v):
    try:
        return float(str(v).replace(",", ".").strip())
    except (ValueError, TypeError):
        return None


def ler_chuva_csv(caminho):
    """Colunas: 'talhao' ou 'nome' (estação, com o código do talhão no fim), 'data', chuva em mm ('chuva',
    'media', 'mm') e, opcional, 'irrigado' (sim/não). Sem essa coluna, estação com 'PIVO' no nome vale irrigada.
    Devolve {"chuva": {talhao: {data: mm}}, "irrigado": [talhao], "ignoradas": [nome], "periodo": (ini, fim)}."""
    colunas, linhas = ler_tabela(caminho)
    n = {normalizar(c): c for c in colunas if c}
    col_t = n.get("talhao") or n.get("nome")
    col_c = next((n[k] for k in _NOMES_CHUVA if k in n), None)
    if not col_t or "data" not in n or not col_c:
        raise ValueError("O arquivo de chuva precisa das colunas: talhao (ou nome), data e chuva (ou media).")
    col_i = n.get("irrigado")
    chuva, irrig, ignoradas, datas = {}, set(), [], []
    for linha in linhas:
        nome = str(linha.get(col_t) or "").strip()
        m = re.search(r"(\d+)\s*$", nome)
        if not m:
            if nome and nome not in ignoradas:
                ignoradas.append(nome)
            continue
        t = chave_talhao(m.group(1))
        mm = _numero(linha.get(col_c))
        try:
            d = ler_data(linha.get(n["data"]))
        except ValueError:
            d = None
        if mm is None or d is None or mm < 0:
            continue
        chuva.setdefault(t, {})[d] = mm
        datas.append(d)
        if col_i:
            if str(linha.get(col_i) or "").strip().lower() in _SIM:
                irrig.add(t)
        elif "pivo" in normalizar(nome):
            irrig.add(t)
    if not chuva:
        raise ValueError("Nenhuma linha de chuva válida no arquivo.")
    return {"chuva": chuva, "irrigado": sorted(irrig, key=lambda x: (len(x), x)), "ignoradas": ignoradas,
            "periodo": (min(datas), max(datas))}
