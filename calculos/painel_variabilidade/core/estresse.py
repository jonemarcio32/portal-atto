# -*- coding: utf-8 -*-
"""Sinal de estresse hídrico no meio da janela (0.11.0).

A = balanço chuva x demanda (precisa da chuva importada, talhão não irrigado)
B = queda do NDMI do talhão contra o grupo (safra + cultura + cultivar)
C = os dois juntos: "provável" quando A e B apontam, "possível" quando só um aponta.
Sem chuva importada (ou irrigado) vale só o B, no máximo "possível".
Limiares tirados da literatura da soja: pico de consumo 7–8 mm/dia em R5–R6, sensível de R3 a R6."""
import datetime as dt
import math
import statistics

# parâmetros (ficam aqui, num lugar só, para ajustar com dados reais)
JANELA_DIAS = 7            # chuva e demanda somadas em janelas móveis de 7 dias
RAZAO_ALERTA = 0.5         # chuva < 50% da demanda numa janela de 7 dias
SECA_ALERTA = 10           # 10 dias seguidos sem chuva útil
CHUVA_UTIL_MM = 2.0        # abaixo disso o dia conta como seco
KC_MEIO, KC_FIM = 1.15, 0.5   # FAO-56, soja: meio de ciclo e fim
DIAS_KC = 30               # o Kc cai linearmente nos últimos 30 dias do ciclo
MIN_GRUPO = 4              # imagens com inclinação para julgar o grupo
Z_ALERTA = -2.0
PISO_DISPERSAO = 0.0005    # NDMI/dia: dispersão mínima do grupo (≈ 0,015 em 30 dias)
MIN_VAO_DIAS = 7           # as duas imagens precisam estar a pelo menos uma semana


def _dia(d):
    return dt.date.fromisoformat(d) if isinstance(d, str) else d


def et0_hargreaves(tmin, tmax, lat, data):
    """ET0 de Hargreaves-Samani (mm/dia) com a radiação extraterrestre de FAO-56."""
    if tmax <= tmin:
        return 0.0
    phi = math.radians(lat)
    j = data.timetuple().tm_yday
    dr = 1 + 0.033 * math.cos(2 * math.pi * j / 365)
    delta = 0.409 * math.sin(2 * math.pi * j / 365 - 1.39)
    x = max(-1.0, min(1.0, -math.tan(phi) * math.tan(delta)))
    ws = math.acos(x)
    ra = (24 * 60 / math.pi) * 0.0820 * dr * (ws * math.sin(phi) * math.sin(delta)
                                               + math.cos(phi) * math.cos(delta) * math.sin(ws))
    return round(max(0.0, 0.0023 * ((tmin + tmax) / 2 + 17.8) * math.sqrt(tmax - tmin) * ra * 0.408), 3)


def kc(dias_para_fim):
    """Kc da soja: cai de 1,15 para 0,5 nos últimos 30 dias do ciclo."""
    f = min(max(dias_para_fim, 0), DIAS_KC) / float(DIAS_KC)
    return round(KC_FIM + (KC_MEIO - KC_FIM) * f, 4)


def balanco(chuva, temp, lat, ini, fim, fim_ciclo, et0=None):
    """chuva: {data: mm}; temp: {data: (tmin, tmax)}. Janelas móveis de 7 dias entre ini e fim.
    et0: {data: mm} já calculado com radiação, umidade e vento (core.meteo); o dia que não está lá usa Hargreaves.
    Devolve {razao_min, seca_max, janela, dias, dias_sem_temperatura} ou None sem nenhum dia com chuva e temperatura."""
    dias, sem_temp, seca, seca_max = [], 0, 0, 0
    d = ini
    while d <= fim:
        if d in chuva:
            seca = seca + 1 if chuva[d] < CHUVA_UTIL_MM else 0
            seca_max = max(seca_max, seca)
            if d in temp:
                ref = (et0 or {}).get(d)
                if ref is None:
                    ref = et0_hargreaves(temp[d][0], temp[d][1], lat, d)
                demanda = ref * kc((fim_ciclo - d).days)
                dias.append((d, chuva[d], demanda))
            else:
                sem_temp += 1
        else:
            seca = 0
        d += dt.timedelta(days=1)
    if not dias:
        return None
    n = min(JANELA_DIAS, len(dias))
    pior = None
    for i in range(len(dias) - n + 1):
        w = dias[i:i + n]
        dem = sum(x[2] for x in w)
        if dem <= 0:
            continue
        r = sum(x[1] for x in w) / dem
        if pior is None or r < pior[0]:
            pior = (r, w[0][0], w[-1][0])
    if pior is None:
        return None
    return {"razao_min": round(pior[0], 3), "seca_max": seca_max, "janela": [pior[1].isoformat(), pior[2].isoformat()],
            "dias": len(dias), "dias_sem_temperatura": sem_temp}


def sinal_a(b):
    if not b:
        return {"alerta": False, "estado": "sem_chuva"}
    alerta = b["razao_min"] < RAZAO_ALERTA or b["seca_max"] >= SECA_ALERTA
    return {"alerta": alerta, "estado": "alerta" if alerta else "ok", "razao_min": b["razao_min"],
            "seca_max": b["seca_max"], "janela": b.get("janela")}


def inclinacao_ndmi(cenas, ini, fim):
    """Inclinação (NDMI por dia, mínimos quadrados) das imagens válidas entre ini e fim; None sem duas imagens
    a pelo menos uma semana uma da outra."""
    pts = [(_dia(c["data"]), c["ndmi_med"]) for c in cenas
           if c.get("valida") and c.get("ndmi_med") is not None and ini <= _dia(c["data"]) <= fim]
    if len(pts) < 2:
        return None
    pts.sort()
    if (pts[-1][0] - pts[0][0]).days < MIN_VAO_DIAS:
        return None
    x0 = pts[0][0]
    xs = [(d - x0).days for d, _v in pts]
    ys = [v for _d, v in pts]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)


def sinal_b(inclinacoes, grupos):
    """inclinacoes: talhão -> inclinação ou None; grupos: talhão -> chave do grupo.
    Marca quem cai bem mais que a mediana do grupo (z robusto < -2) e cai de fato (inclinação < 0)."""
    saida = {}
    for t, s in inclinacoes.items():
        if s is None:
            saida[t] = {"alerta": False, "estado": "sem_imagem"}
            continue
        pares = [v for k, v in inclinacoes.items() if v is not None and grupos.get(k) == grupos.get(t)]
        if len(pares) < MIN_GRUPO:
            saida[t] = {"alerta": False, "estado": "sem_grupo", "inclinacao": round(s, 5)}
            continue
        med = statistics.median(pares)
        mad = statistics.median([abs(v - med) for v in pares])
        z = (s - med) / max(1.4826 * mad, PISO_DISPERSAO)
        alerta = z < Z_ALERTA and s < 0
        saida[t] = {"alerta": alerta, "estado": "alerta" if alerta else "ok", "inclinacao": round(s, 5),
                    "mediana_grupo": round(med, 5), "z": round(z, 2)}
    return saida


def combinar(a, b):
    n = (1 if a.get("alerta") else 0) + (1 if b.get("alerta") else 0)
    return {"nivel": {2: "provavel", 1: "possivel"}.get(n), "a": a, "b": b}


# ---- colunas do CSV (estresse hídrico e influência dos graus-dia) ----
CABECALHO_CSV = ["estresse_nivel", "estresse_chuva", "chuva_pior_semana_pct_da_demanda", "chuva_maior_seca_dias",
                 "demanda_hidrica_metodo", "estresse_imagem", "ndmi_inclinacao_a_cada_30_dias",
                 "gd_ate_corte", "gd_referencia_normal", "anos_da_normal", "clima_limitado_ao_teto"]
_NIVEL = {"provavel": "provável", "possivel": "possível"}
_CHUVA = {"ok": "ok", "alerta": "alerta", "irrigado": "irrigado (não entra)", "sem_chuva": "chuva não importada"}
_IMAGEM = {"ok": "ok", "alerta": "alerta", "sem_imagem": "menos de 2 imagens úteis", "sem_grupo": "sem grupo comparável"}
_METODO = {"planilha": "Penman-Monteith", "hargreaves": "Hargreaves"}


def colunas_csv(r):
    """Valores na ordem de CABECALHO_CSV. Resultado antigo (sem estresse ou sem normal) deixa as colunas vazias."""
    e = r.get("estresse") or {}
    a, b = e.get("a") or {}, e.get("b") or {}
    g = r.get("ajuste_gd") or {}
    tem_chuva = a.get("estado") in ("ok", "alerta")
    razao = a.get("razao_min")
    inc = b.get("inclinacao")
    return [_NIVEL.get(e.get("nivel"), ""), _CHUVA.get(a.get("estado"), ""),
            round(razao * 100) if tem_chuva and razao is not None else "",
            a.get("seca_max") if tem_chuva and a.get("seca_max") is not None else "",
            _METODO.get(a.get("et0"), ""), _IMAGEM.get(b.get("estado"), ""),
            round(inc * 30, 3) if b.get("estado") in ("ok", "alerta") and inc is not None else "",
            g.get("gd_real_corte", ""), g.get("gd_alvo", ""), g.get("anos", ""),
            ("sim" if g.get("limitado") else "não") if g else ""]
