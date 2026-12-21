# -*- coding: utf-8 -*-
"""Clima da planilha (radiação solar, umidade, vento) para o ET0 do estresse hídrico (0.11.1).

Ordem de preferência, DIA A DIA e variável por variável:
  1. valor medido no talhão (planilha);  2. interpolado entre os talhões mais perto que mediram naquele dia;
  3. estimado (radiação por Hargreaves, umidade pelo ponto de orvalho ≈ Tmin − 2 °C, vento 2 m/s).
A chuva da planilha NÃO é lida (decisão do Márcio: incoerente); a chuva vem do CSV de "Importar chuva".
Temperatura mínima e máxima continuam vindo do ERA5-Land (ou do CSV de temperatura)."""
import datetime as dt
import math
import re

from .tabela import normalizar

ALTITUDE_PADRAO = 800.0      # m, Alto Garças; só entra na pressão e no céu limpo
VIZINHOS = 3                 # doadores da interpolação
LIMITES = {"rad": (0.0, 800.0), "umid": (0.0, 100.0), "vento": (0.0, 80.0)}   # fora disso o valor é descartado
_VARIAVEIS = (("radiacao", "rad"), ("umidade", "umid"), ("velocidadedovento", "vento"))


def _declinacao_ws(d, lat):
    phi = math.radians(lat)
    j = d.timetuple().tm_yday
    dr = 1 + 0.033 * math.cos(2 * math.pi * j / 365)
    delta = 0.409 * math.sin(2 * math.pi * j / 365 - 1.39)
    ws = math.acos(max(-1.0, min(1.0, -math.tan(phi) * math.tan(delta))))
    return phi, dr, delta, ws


def ra_mj(d, lat):
    """Radiação extraterrestre diária (MJ/m²/dia), FAO-56."""
    phi, dr, delta, ws = _declinacao_ws(d, lat)
    return (24 * 60 / math.pi) * 0.0820 * dr * (ws * math.sin(phi) * math.sin(delta)
                                                 + math.cos(phi) * math.cos(delta) * math.sin(ws))


def horas_de_sol(d, lat):
    return 24 * _declinacao_ws(d, lat)[3] / math.pi


def rs_mj(w_m2, d, lat):
    """A planilha traz a média em W/m² das HORAS DE SOL (em 91 de 216 dias a média de 24 h passaria do céu limpo,
    o que é impossível; como média das horas de sol nunca passa). Radiação do dia em MJ/m²: W × horas de sol × 0,0036."""
    return w_m2 * horas_de_sol(d, lat) * 0.0036


# ---- leitura -------------------------------------------------------------------------------------------------
def de_linhas(linhas):
    """Linhas da planilha exportada: 1ª linha com a data (um bloco de colunas por dia), 2ª com a variável, depois um
    talhão por linha ('FAZENDA - zona - 4512 = 111HA'). Devolve {talhão: {"rad": {data: W/m²}, "umid": {...}, "vento": {...}}}."""
    if len(linhas) < 3:
        raise ValueError("A planilha de clima precisa de duas linhas de cabeçalho (data e variável) e uma linha por talhão.")
    datas, nomes = linhas[0], linhas[1]
    colunas = []
    for j in range(1, len(nomes)):
        d = datas[j] if j < len(datas) else None
        if isinstance(d, dt.datetime):
            d = d.date()
        if not isinstance(d, dt.date):
            continue                                              # colunas "Total"
        n = normalizar(nomes[j])
        for prefixo, chave in _VARIAVEIS:
            if n.startswith(prefixo):
                colunas.append((j, d, chave))
    if not colunas:
        raise ValueError("Não achei colunas de radiação solar, umidade ou vento na planilha de clima.")
    saida = {}
    for r in linhas[2:]:
        if not r or not r[0]:
            continue
        m = re.search(r"-\s*(\d+)\s*=", str(r[0]))
        if not m:
            continue                                              # 'Total', 'Filtros aplicados' e linhas sem talhão
        alvo = saida.setdefault(m.group(1), {"rad": {}, "umid": {}, "vento": {}})
        for j, d, chave in colunas:
            v = r[j] if j < len(r) else None
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            lo, hi = LIMITES[chave]
            if (v > lo or (chave != "umid" and v >= lo)) and v <= hi:
                alvo[chave][d] = v
    return saida


def ler_meteo(caminho):
    """Lê o .xlsx (ou um CSV/TSV com o mesmo desenho) e devolve o mesmo que de_linhas."""
    if caminho.lower().endswith((".xlsx", ".xlsm")):
        try:
            import openpyxl
        except ImportError:
            raise ValueError("openpyxl não está disponível neste QGIS. Salve a planilha como CSV e importe de novo.")
        wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
        linhas = [list(r) for r in wb.active.iter_rows(values_only=True)]
        wb.close()
    else:
        import csv
        import io
        with open(caminho, "rb") as f:
            bruto = f.read()
        try:
            texto = bruto.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = bruto.decode("cp1252")
        sep = max(["\t", ";", ","], key=texto.split("\n", 1)[0].count)
        linhas = list(csv.reader(io.StringIO(texto, newline=""), delimiter=sep))
        from .tabela import ler_data
        for j, v in enumerate(linhas[0] if linhas else []):
            try:
                linhas[0][j] = dt.datetime.combine(ler_data(v), dt.time())
            except (ValueError, TypeError):
                pass
    return de_linhas(linhas)


# ---- interpolação --------------------------------------------------------------------------------------------
def _km(a, b):
    kx = 111.32 * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((a[0] - b[0]) * kx, (a[1] - b[1]) * 110.57)


def interpolar(valores, pontos, t, d, k=VIZINHOS):
    """valores: talhão -> {data: v}. Devolve (valor, origem): o próprio ("tabela"), a média ponderada pelo inverso do
    quadrado da distância dos até k talhões mais perto que mediram no dia ("interpolado") ou (None, "estimado")."""
    proprio = (valores.get(t) or {}).get(d)
    if proprio is not None:
        return proprio, "tabela"
    if t not in pontos:
        return None, "estimado"
    doadores = sorted((_km(pontos[t], pontos[o]), v[d]) for o, v in valores.items()
                      if o != t and o in pontos and d in v)[:k]
    if not doadores:
        return None, "estimado"
    pesos = [1.0 / max(dist, 0.05) ** 2 for dist, _v in doadores]
    return sum(p * v for p, (_d, v) in zip(pesos, doadores)) / sum(pesos), "interpolado"


# ---- ET0 de Penman-Monteith (FAO-56) -------------------------------------------------------------------------
def _e0(t):
    return 0.6108 * math.exp(17.27 * t / (t + 237.3))


def _pm(tmin, tmax, rs, ea, u2, lat, d, alt):
    tm = (tmin + tmax) / 2.0
    es = (_e0(tmax) + _e0(tmin)) / 2.0
    delta = 4098 * _e0(tm) / (tm + 237.3) ** 2
    p = 101.3 * ((293 - 0.0065 * alt) / 293) ** 5.26
    gama = 0.000665 * p
    ra = ra_mj(d, lat)
    rso = (0.75 + 2e-5 * alt) * ra
    rns = 0.77 * rs
    rel = min(1.0, rs / rso) if rso > 0 else 0.5
    rnl = 4.903e-9 * ((tmax + 273.16) ** 4 + (tmin + 273.16) ** 4) / 2 * (0.34 - 0.14 * math.sqrt(max(ea, 0.0))) * (1.35 * rel - 0.35)
    rn = rns - rnl
    et0 = (0.408 * delta * rn + gama * 900.0 / (tm + 273.0) * u2 * (es - ea)) / (delta + gama * (1 + 0.34 * u2))
    return max(0.0, round(et0, 3))


def et0_penman_monteith(tmin, tmax, rs, umid, u2, lat, d, alt=ALTITUDE_PADRAO):
    """rs em MJ/m²/dia, umid = umidade relativa média (%), u2 = vento a 2 m em m/s."""
    ea = umid / 100.0 * (_e0(tmax) + _e0(tmin)) / 2.0
    return _pm(tmin, tmax, rs, ea, u2, lat, d, alt)


def et0_do_dia(tmin, tmax, lat, d, rad_w, umid, vento_kmh, alt=ALTITUDE_PADRAO):
    """ET0 do dia com o que houver. rad_w em W/m² (média das horas de sol), umid em %, vento em km/h (altura de 2 m,
    suposta). Devolve (mm, {"rad"|"umid"|"vento": "medido"|"estimado"})."""
    origem = {}
    ra = ra_mj(d, lat)
    if rad_w is not None:
        rs, origem["rad"] = rs_mj(rad_w, d, lat), "medido"
    else:
        rs, origem["rad"] = 0.16 * math.sqrt(max(tmax - tmin, 0.0)) * ra, "estimado"      # Hargreaves, interior
    rs = min(rs, (0.75 + 2e-5 * alt) * ra) if ra > 0 else rs
    if umid is not None:
        ea, origem["umid"] = umid / 100.0 * (_e0(tmax) + _e0(tmin)) / 2.0, "medido"
    else:
        ea, origem["umid"] = _e0(tmin - 2.0), "estimado"                                   # ponto de orvalho ≈ Tmin − 2
    if vento_kmh is not None:
        u2, origem["vento"] = vento_kmh / 3.6, "medido"
    else:
        u2, origem["vento"] = 2.0, "estimado"
    return _pm(tmin, tmax, rs, ea, u2, lat, d, alt), origem


def resolver(base, pontos, clima, ini, fim, alt=ALTITUDE_PADRAO):
    """base: saída de de_linhas; pontos: talhão -> (lon, lat) dos talhões da análise (só eles recebem série e só os que
    têm posição servem de doadores); clima: talhão ou '*' -> {data: (tmin, tmax)}.
    Devolve talhão -> {"et0": {data ISO: mm}, "origem": {variável: {"medido", "interpolado", "estimado": dias}}}."""
    por_var = {v: {t: x[v] for t, x in base.items() if t in pontos} for v in ("rad", "umid", "vento")}
    saida = {}
    for t, ponto in pontos.items():
        temp = clima.get(t) or clima.get("*") or {}
        et0 = {}
        cont = {v: {"medido": 0, "interpolado": 0, "estimado": 0} for v in ("rad", "umid", "vento")}
        d = ini
        while d <= fim:
            if d in temp:
                vals = {}
                for v in ("rad", "umid", "vento"):
                    x, o = interpolar(por_var[v], pontos, t, d)
                    vals[v] = x
                    cont[v]["medido" if o == "tabela" else o] += 1
                e, _o = et0_do_dia(temp[d][0], temp[d][1], ponto[1], d, vals["rad"], vals["umid"], vals["vento"], alt)
                et0[d.isoformat()] = e
            d += dt.timedelta(days=1)
        saida[t] = {"et0": et0, "origem": cont}
    return saida
