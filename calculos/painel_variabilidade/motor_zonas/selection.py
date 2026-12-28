# -*- coding: utf-8 -*-
"""Decisões client-side (sem GEE, sem QGIS): testáveis offline."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone


def day_str(ms):
    """epoch ms (system:time_start) -> 'YYYY-MM-DD' em UTC."""
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")


def next_day(d):
    return (datetime.strptime(d, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")


def parse_day(s):
    return datetime.strptime(s.strip(), "%Y-%m-%d").strftime("%Y-%m-%d")


def add_days(d, n):
    return (datetime.strptime(d, "%Y-%m-%d") + timedelta(days=n)).strftime("%Y-%m-%d")


def expand_window(start, end, before=0, after=0):
    """Faixa de busca = faixa de interesse + margem (dias) antes e depois."""
    return add_days(start, -int(before)), add_days(end, int(after))


def day_offset(date, start, end):
    """0 se a data está dentro da faixa; negativo = dias ANTES do início; positivo = dias
    DEPOIS do fim."""
    if date < start:
        return (datetime.strptime(date, "%Y-%m-%d") - datetime.strptime(start, "%Y-%m-%d")).days
    if date > end:
        return (datetime.strptime(date, "%Y-%m-%d") - datetime.strptime(end, "%Y-%m-%d")).days
    return 0


QUALIDADE_BOA = 0.90   # fração limpa a partir da qual uma imagem é "boa", de qualquer satélite (= MINANCORA padrão)


def choose_optical_scene(cands, min_frac, prefer="S2", start=None, end=None):
    """Escolhe a cena óptica principal de um talhão. 0.29.2: a QUALIDADE da imagem decide, não o satélite.

    cands: lista de {'date': 'YYYY-MM-DD', 'frac': fração limpa 0..1, 'sensor': 'S2'|'L8/9'}
    start/end: faixa de interesse; candidatas fora dela (na margem de busca) só entram se
    nenhuma dentro da faixa atinge o mínimo. Ordem de preferência, com todos os satélites juntos:
      1. dentro da faixa, frac >= max(0,90, min_frac) ("boa") -> a mais recente;
      2. dentro da faixa, frac >= min_frac -> a mais recente;
      3. fora da faixa, frac >= min_frac -> a mais PRÓXIMA da faixa (empate -> mais recente);
      4. nenhuma atinge min_frac -> a de maior frac (empate -> a mais próxima, depois a mais
         recente), desde que frac > 0. Sem candidato: None.
    O satélite só desempata (mesma data e mesma faixa de qualidade): fica o preferido (Sentinel-2, que
    tem NDRE e NDMI), depois a de maior frac. Imagem sem NDRE (Landsat) segue só com o NDMI."""
    def _off(c):
        if start is None or end is None:
            return 0
        return abs(day_offset(c["date"], start, end))

    def _recente(pool):
        return max(pool, key=lambda c: (c["date"], c.get("sensor", "S2") == prefer, c["frac"]))

    pool = [c for c in cands if c.get("frac") is not None]
    if not pool:
        return None
    boa = max(QUALIDADE_BOA, min_frac)
    em = [c for c in pool if _off(c) == 0]
    for lim in (boa, min_frac):
        ok = [c for c in em if c["frac"] >= lim]
        if ok:
            return _recente(ok)
    ok = [c for c in pool if c["frac"] >= min_frac]
    if ok:
        proxima = min(_off(c) for c in ok)
        return _recente([c for c in ok if _off(c) == proxima])
    best = max(pool, key=lambda c: (c["frac"], -_off(c), c["date"]))
    return best if best["frac"] > 0 else None


def choose_fill_scenes(cands, primary_date, min_frac=0.05, max_n=4, primary_sensor="S2",
                       start=None, end=None):
    """Cenas ópticas EXTRAS para completar a nuvem da cena principal.

    Qualquer sensor, exceto a própria principal. Pega as de maior fração limpa
    (empate -> mais recente); o motor depois escolhe, entre elas, a que mais
    cobre a lacuna que sobrou.
    """
    pool = [c for c in cands if c.get("frac") is not None and c["frac"] >= min_frac
            and not (c["date"] == primary_date and c.get("sensor", "S2") == primary_sensor)]
    def _off(c):
        if start is None or end is None:
            return 0
        return abs(day_offset(c["date"], start, end))

    pool.sort(key=lambda c: (c["frac"], -_off(c), c["date"]), reverse=True)
    return pool[:max_n]


def day_num(date):
    """'AAAA-MM-DD' -> nº de dias desde 2000-01-01 (só para diferenças entre datas)."""
    return (datetime.strptime(date, "%Y-%m-%d") - datetime(2000, 1, 1)).days


def choose_serie_scenes(cands, end, max_n=12, min_frac=0.05, tau=7.0, ref_min_frac=0.3):
    """Cenas da SÉRIE temporal e a data de referência.

    cands: [{'date','frac','sensor'}] já limitadas ao período da série. Descarta as com fração
    limpa < min_frac e, se sobrarem mais que max_n, fica com as de maior (frac x peso de
    proximidade ao fim da faixa). Referência = a cena mais recente com frac >= ref_min_frac
    (senão, a mais recente de todas). Devolve (lista ordenada por data, referência|None), em que
    a referência é o dict da cena."""
    pool = [dict(c) for c in cands if c.get("frac") is not None and c["frac"] >= min_frac]
    if not pool:
        return [], None
    if len(pool) > max_n:
        e = day_num(end)
        pool.sort(key=lambda c: c["frac"] * 2.718281828 ** (-abs(day_num(c["date"]) - e) / tau),
                  reverse=True)
        pool = pool[:max_n]
    pool.sort(key=lambda c: (c["date"], c.get("sensor", "S2")))
    boas = [c for c in pool if c["frac"] >= QUALIDADE_BOA]          # 0.29.2: qualidade antes de recência
    good = [c for c in pool if c["frac"] >= ref_min_frac]
    ref = max(boas or good or pool, key=lambda c: (c["date"], c["frac"]))
    return pool, ref


def choose_s1_orbit(recs):
    """Escolhe UMA geometria de órbita (órbita relativa + sentido) para o talhão.

    Comparar pixels de geometrias diferentes cria diferenças que parecem
    variabilidade espacial. Escolhe a com mais aquisições (empate -> a mais
    recente). recs: lista de {'id','t_ms','orbit','pass'}.
    """
    if not recs:
        return None, []
    groups = defaultdict(list)
    for r in recs:
        groups[(r["orbit"], r["pass"])].append(r)
    key = max(groups, key=lambda k: (len(groups[k]), max(x["t_ms"] for x in groups[k])))
    return key, sorted(groups[key], key=lambda r: r["t_ms"])


def split_recent_prior(series, n_recent=2, n_prior=2):
    """Divide a série (ordenada no tempo) em 'recente' e 'anterior'.

    Retorna (recent, prior, avisos). Se faltarem imagens, 'prior' vira cópia de
    'recent' (queda recente = 0) e um aviso é emitido.
    """
    avisos = []
    n = len(series)
    if n == 0:
        return [], [], ["sem imagens Sentinel-1"]
    recent = series[-n_recent:]
    prior = series[-(n_recent + n_prior):-n_recent] if n > n_recent else []
    if not prior:
        prior = recent
        avisos.append("série Sentinel-1 curta: sem passagens anteriores para medir a queda recente")
    if n < 4:
        avisos.append("apenas %d passagem(ns) Sentinel-1 na órbita escolhida: pico do RVI pouco robusto" % n)
    return recent, prior, avisos


def utm_epsg(lon, lat):
    zone = int((lon + 180.0) // 6.0) + 1
    return (32700 if lat < 0 else 32600) + zone


def choose_training_dates(cands, min_frac=0.85, min_gap_days=8, max_n=8):
    """Datas ópticas limpas para formar pares óptico×radar de treino: as de maior fração
    limpa primeiro, espaçadas de pelo menos min_gap_days entre si (evita pares quase
    idênticos). cands: [{'date','frac'}]. Devolve lista de datas ordenada no tempo."""
    pool = sorted((c for c in cands if c.get("frac") is not None and c["frac"] >= min_frac),
                  key=lambda c: (-c["frac"], c["date"]))
    chosen = []
    for c in pool:
        d = datetime.strptime(c["date"], "%Y-%m-%d")
        if all(abs((d - datetime.strptime(x, "%Y-%m-%d")).days) >= min_gap_days for x in chosen):
            chosen.append(c["date"])
        if len(chosen) >= max_n:
            break
    return sorted(chosen)


def parse_date_any(v):
    """Data de uma célula de tabela -> 'AAAA-MM-DD' ou None (vazio/NULL). Aceita texto
    AAAA-MM-DD, AAAA/MM/DD, DD/MM/AAAA, DD-MM-AAAA (formato brasileiro), datas com hora,
    date/datetime do Python e QDate/QDateTime. Levanta ValueError se não for data."""
    if v is None:
        return None
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    if hasattr(v, "toString") and not isinstance(v, str):
        t = str(v.toString("yyyy-MM-dd"))
        return t if t else None
    t = str(v).strip()
    if t == "" or t.upper() in ("NULL", "NONE", "NAN"):
        return None
    t = t[:10] if (len(t) > 10 and t[10] in "T ") else t
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(t, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    raise ValueError("data inválida: %r (use AAAA-MM-DD ou DD/MM/AAAA)" % (v,))


def norm_id(v):
    """Id de talhão normalizado como o plugin faz com o campo da camada (35.0 -> '35')."""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    t = str(v).strip()
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in t)


def resolve_dates(dates_by_id, tid, season, start, end):
    """Datas de um talhão: as da tabela onde preenchidas, as gerais onde vazias/ausentes.
    Devolve (plantio, inicio, fim, erro|None); erro se não vale plantio <= inicio <= fim."""
    pl, ini, fim = dates_by_id.get(tid, (None, None, None))
    pl, ini, fim = pl or season, ini or start, fim or end
    if pl is None or ini is None or fim is None:
        return pl, ini, fim, "sem data de início/fim da janela (nem na tabela, nem nas datas gerais)"
    if not (pl <= ini <= fim):
        return pl, ini, fim, ("datas incoerentes (plantio %s, janela %s a %s): exige plantio <= "
                              "início <= fim" % (pl, ini, fim))
    return pl, ini, fim, None
