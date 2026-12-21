# -*- coding: utf-8 -*-
"""Variabilidade, vizinhos comparáveis e montagem do resultado de uma data de corte."""
import datetime as dt
import math

from . import calendario as cal_mod
from . import composicao
from . import entrada as entrada_mod
from . import entrada_clima
from . import preliminar
from . import sentinela as sentinela_mod
from . import estresse
from . import grausdia
from . import homogeneidade
from . import normal as normal_mod
from . import vazias as vazias_mod
from . import qualidade
from . import satelites
from .fazendas import chave as chave_fazenda

PADRAO = {
    "ciclo_desde": "emergencia", "dias_emerg": 5, "antecedencia": 10, "faixa": 5, "previa": 7,
    "bloqueio": 10, "margem_antes": 15, "margem_depois": 3,
    "raio_passo": 5, "raio_max": 20, "min_vizinhos": 1, "alvo_vizinhos": 5, "fazendas": [], "tol_gd": 100.0,
    "tbase": 10.0, "tteto": None, "max_falhas_clima": 5, "dias_max_vizinho": 35,
    "min_obs": 50.0, "min_numero": 90.0, "min_pixels": 30, "idade_max": 40,
    "indice": "ndre", "ignorar_cultivar": False,
    # filtros de nuvem (0 desliga)
    # regra 2: nuvem, sombra e pixels iguais aos das zonas; cálculo sem "regra_nuvem" é da regra antiga
    "regra_nuvem": 2, "cloud_prob": 40,
    # regra 2 das zonas (3B-1): janela de 35 dias até ciclo − 15, reserva até ciclo − 7; cálculo sem a chave usa a antiga
    "regra_zonas": 2,
    # constante do peso por data nas zonas (dias); enquanto comparar_tau, as zonas também saem com 7 e 21 para comparar
    "tau_zonas": 14.0, "comparar_tau": False,
    "cs_min": 0.60, "nuvem_ndvi": 0.20, "nuvem_ndmi": 0.40, "volta_queda": 0.15, "queda_brusca": 0.35, "queda_na_faixa": True,
    # parte 3B-2: composição de imagens do número
    "borda_px": 6, "concordancia_min": 0.35,
    # parte 4: Landsat 8/9 (NDMI e NDVI, 30 m) ajustado ao Sentinel-2; só no índice NDMI e na detecção de queda
    "usar_landsat": True,
    "buscar_preliminar": True,
}


def distancia_km(a, b):
    """Haversine entre (lon, lat)."""
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def amplitude(m, indice):
    a, b = m.get(indice + "_p90"), m.get(indice + "_p10")
    return None if a is None or b is None else round(a - b, 4)


def medida_valida(m, p):
    if satelites.sensor(m) == satelites.LANDSAT and not m.get("ajustada"):
        return False                      # Landsat sem par com o Sentinel-2: sem ajuste, não entra em nada
    return (m.get("pct_obs", 0) >= p["min_obs"] and m.get("n_pix", 0) >= p["min_pixels"]
            and amplitude(m, p["indice"]) is not None)


def confianca(cena, cal):
    """Aprovada em 01/12. Alta: imagem única entre ciclo − 22 e ciclo − 15 (a faixa ideal, 'previa' dias antes do
    limite normal). Média: todos os outros casos com número, inclusive reserva e imagem fora da faixa. Baixa só
    existe quando radar, embedding e área sem classificação passam de 30% (zonas, parte 3B); o número do painel
    por uma imagem não usa essas fontes. Temperatura, avisos e validação manual não mudam o nível."""
    if not cena:
        return "sem"
    if cena.get("composicao"):   # número por composição: nunca Alta (Alta é imagem única)
        return "media"
    if satelites.sensor(cena) == satelites.LANDSAT:   # Landsat: 30 m e ajustado ao Sentinel-2, nunca Alta
        return "media"
    if cal["previa"].isoformat() <= cena["data"] <= cal["referencia"].isoformat():
        return "alta"
    return "media"


def preparar_medidas(medidas, cal, serie, corte, p, liberadas=()):
    """Corta pelo futuro e anexa idade, graus-dia e amplitudes."""
    saida = []
    medidas = vazias_mod.sem_vazias(medidas)   # imagem sem pixel (nuvem) não é medida: só aparece na lista da Ficha
    # o ajuste entre satélites só usa imagens até a data de corte (nada do futuro entra, nem como par)
    medidas = [m for m in medidas if cal["emergencia"] <= dt.date.fromisoformat(m["data"]) <= corte]
    if p.get("usar_landsat", True):
        medidas = satelites.ajustar(medidas, p["min_obs"])
    else:
        medidas = [m for m in medidas if satelites.sensor(m) != satelites.LANDSAT]
    for m in sorted(medidas, key=lambda x: (x["data"], satelites.sensor(x))):
        d = dt.date.fromisoformat(m["data"])
        if d > corte or d < cal["emergencia"]:
            continue
        gd, falhas = grausdia.acumulado(serie, cal["emergencia"], d, p["tbase"], p["tteto"], p["max_falhas_clima"])
        x = dict(m)
        x.update({"idade": (corte - d).days, "dae": (d - cal["emergencia"]).days, "gd": gd,
                  "gd_falhas": falhas, "amp_ndre": amplitude(m, "ndre"), "amp_ndmi": amplitude(m, "ndmi"),
                  "amp_ndvi": amplitude(m, "ndvi")})  # NDVI: só comparação
        x["valida"] = medida_valida(x, p)
        # Landsat com ajuste fora do NDRE (que ele não tem): não entra no número, mas a mediana de NDVI dele
        # ajuda a ver queda (regra de queda, parte 4)
        x["so_queda"] = (not x["valida"] and satelites.sensor(x) == satelites.LANDSAT and bool(x.get("ajustada"))
                         and x.get("pct_obs", 0) >= p["min_obs"] and x.get("ndvi_med") is not None)
        saida.append(x)
    return qualidade.marcar(saida, p, liberadas, faixa_ini=cal.get("previa"))


def _br(d):
    d = dt.date.fromisoformat(d) if isinstance(d, str) else d
    return d.strftime("%d/%m")


def datas_para_composicao(medidas, p, cal):
    """Datas das imagens que vale baixar em pixels: só há composição quando nenhuma imagem da janela mostra sozinha o
    mínimo do número. Devolve as datas com cobertura de uso (min_obs) entre o início da janela e o limite final."""
    ini, ref = cal["janela_ini"].isoformat(), cal["referencia"].isoformat()
    ate = cal["limite_dados"].isoformat()
    # o Landsat só dispensa a composição no NDMI e não tem pixels baixados (a composição é só do Sentinel-2)
    serve = [m for m in medidas if satelites.sensor(m) == satelites.SENTINEL or p.get("indice") == "ndmi"]
    if any(ini <= m["data"] <= ref and m["pct_obs"] >= p["min_numero"] for m in serve):
        return []
    return [m["data"] for m in medidas if satelites.sensor(m) == satelites.SENTINEL
            and ini <= m["data"] <= ate and m["pct_obs"] >= p["min_obs"]]


def _compor_numero(medidas, p, cal, pix, depois):
    """Compõe as imagens aceitas pelas regras de qualidade: da mais perto do limite normal para trás (janela) e,
    com depois=True, seguidas das posteriores ao limite em ordem de data. Devolve o resultado da composição ou None."""
    mask, imagens = pix
    validas = {m["data"]: m for m in medidas if m.get("valida")}
    ini, ref = cal["janela_ini"].isoformat(), cal["referencia"].isoformat()
    ate = cal["limite_dados"].isoformat()
    janela = sorted((i for i in imagens if i["data"] in validas and ini <= i["data"] <= ref), key=lambda i: i["data"],
                    reverse=True)
    pos = sorted((i for i in imagens if i["data"] in validas and ref < i["data"] <= ate), key=lambda i: i["data"])
    ordem = janela + (pos if depois else [])
    if not ordem:
        return None
    return composicao.compor(ordem, mask, cal["referencia"], p)


def _cena_composta(r, medidas, origem):
    """Cena do número quando ele vem da composição: copia a imagem mais recente usada e troca as medidas pelas da
    composição. 'data' é a mais recente (só para ordenar); todas as datas ficam em 'datas'."""
    datas = [u["data"] for u in r["usadas"]]
    ult = max(datas)
    base = [m for m in medidas if m["data"] == ult][0]
    st = r["stats"]
    c = dict(base)
    for k in ("ndvi_p10", "ndvi_med", "ndvi_p90", "evi2_med", "amp_ndvi"):
        c[k] = None
    for nome in ("ndre", "ndmi"):
        c[nome + "_p10"], c[nome + "_med"], c[nome + "_p90"] = st["p10_" + nome], st["med_" + nome], st["p90_" + nome]
        c["amp_" + nome] = st["amp_" + nome]
    c.update({"pct_obs": r["cobertura"], "n_pix": st["n_pix"], "origem_numero": origem, "datas": sorted(datas),
              "composicao": composicao.resumo(r), "alerta_img": None})
    return c


def cena_do_alerta(medidas, p, cal, pix=None):
    """Número do painel. Ordem aprovada: (1) a imagem mais recente da janela (35 dias até o limite normal) com pelo
    menos 'min_numero' % do talhão; (2) a composição das imagens da janela, da mais perto do limite para trás, até o
    mínimo; (3) a primeira imagem, em ordem de data, entre o limite normal e o limite final que sozinha tenha o mínimo;
    (4) a composição da janela completada com essas imagens. pix = (máscara, imagens) em pixels; sem ele, só 1 e 3.
    Devolve (cena ou None, explicação do que faltou)."""
    minimo = p["min_numero"]
    ini, ref = cal["janela_ini"].isoformat(), cal["referencia"].isoformat()
    ok = [m for m in medidas if m["valida"] and m["pct_obs"] >= minimo]
    na_janela = [m for m in ok if ini <= m["data"] <= ref]
    if na_janela:
        return dict(na_janela[-1], origem_numero="janela"), None
    tentativa = None
    if pix:
        tentativa = _compor_numero(medidas, p, cal, pix, False)
        if tentativa and tentativa["ok"]:
            return _cena_composta(tentativa, medidas, "composicao_janela"), None
    reserva = [m for m in ok if m["data"] > ref]
    if reserva:
        return dict(reserva[0], origem_numero="reserva"), None
    if pix:
        t2 = _compor_numero(medidas, p, cal, pix, True)
        if t2 and t2["ok"]:
            return _cena_composta(t2, medidas, "composicao_reserva"), None
        tentativa = t2 or tentativa
    ate = cal["limite_dados"].isoformat()
    vistas = [m for m in medidas if ini <= m["data"] <= ate and m.get("valida")]
    retiradas = [m for m in medidas if ini <= m["data"] <= ate and not m.get("valida") and m.get("suspeita")
                 and m.get("pct_obs", 0) >= minimo]
    extra = ""
    if retiradas:
        extra = "; imagens com %g%% ou mais retiradas por regra de queda de NDVI: %s (confira e use Manter no cálculo se " \
                "estiverem boas)" % (minimo, ", ".join("%s (%g%%)" % (_br(m["data"]), m["pct_obs"]) for m in retiradas))
    comp = {}
    if tentativa is not None:
        extra += "; composição de imagens tentada: %s" % tentativa["motivo"]
        comp = {"composicao": composicao.resumo(tentativa)}
    if not vistas:
        return None, dict({"motivo": ("nenhuma imagem entre %s e %s" % (_br(ini), _br(ate))) + extra, "cobertura_max": None,
                           "data": None}, **comp)
    melhor = max(vistas, key=lambda m: (m["pct_obs"], m["data"]))
    return None, dict({"motivo": "maior cobertura observada: %g%% em %s; o mínimo para o número é %g%%"
                       % (melhor["pct_obs"], _br(melhor["data"]), minimo) + extra,
                       "cobertura_max": melhor["pct_obs"], "data": melhor["data"]}, **comp)


def buscar_vizinhos(alvo, base, p):
    """base: talhao -> {reg, ponto, medidas, cena}. Filtros fixos.
    Sem fazendas marcadas: raio de 5 em 5 km até reunir o número desejado (ou o raio máximo).
    Com fazendas marcadas: entram todos os comparáveis delas, sem limite de distância.
    Em ambos, a comparação vale a partir do mínimo (padrão 1)."""
    eu = base[alvo]
    cena = eu["cena"]
    if cena is None:
        return {"status": "sem_medida", "vizinhos": [], "raio": None}
    if eu.get("ponto") is None:
        return {"status": "sem_geometria", "vizinhos": [], "raio": None}
    filtros = ["safra", "cultura"] + ([] if p["ignorar_cultivar"] else ["cultivar"])
    falta = [f for f in filtros if not eu["reg"].get(f)]
    if falta:
        return {"status": "falta_cadastro", "falta": falta, "vizinhos": [], "raio": None}
    if eu["gd_ref"] is None:
        return {"status": "sem_graus_dia", "vizinhos": [], "raio": None}
    marcadas = {chave_fazenda(f) for f in p.get("fazendas") or []} - {""}
    minimo = max(1, p["min_vizinhos"])
    candidatos, sem_num = [], []
    for t, v in base.items():
        if t == alvo or v.get("ponto") is None:
            continue
        if any(v["reg"].get(f, "").strip().casefold() != eu["reg"][f].strip().casefold() for f in filtros):
            continue
        dist = distancia_km(eu["ponto"], v["ponto"])
        if marcadas:
            if chave_fazenda(v["reg"].get("fazenda")) not in marcadas:
                continue
        elif dist > p["raio_max"]:
            continue
        vc = v["cena"]
        # o vizinho entra com o número dele; sem número, não entra. A fase é a de cada talhão na sua data de referência
        if v["gd_ref"] is None or abs(v["gd_ref"] - eu["gd_ref"]) > p["tol_gd"]:
            continue
        if vc is None:
            sem_num.append(t)
            continue
        if vc["data"] > eu["dados_ate"].isoformat():  # nada posterior ao limite deste talhão
            continue
        if (eu["ref_data"] - v["ref_data"]).days > p["dias_max_vizinho"]:
            continue
        candidatos.append({"talhao": t, "dist_km": round(dist, 2), "data": vc["data"], "gd": v["gd_ref"],
                           "ref_data": v["ref_data"].isoformat(), "gd_falhas": v["gd_ref_falhas"],
                           "pct_obs": vc["pct_obs"], "amp_ndre": vc["amp_ndre"], "amp_ndmi": vc["amp_ndmi"],
                           "cultivar": v["reg"].get("cultivar", ""), "fazenda": v["reg"].get("fazenda", "")})
    if marcadas:
        r, escolhidos = None, list(candidatos)
    else:
        desejado = max(minimo, p.get("alvo_vizinhos", minimo))
        raio = p["raio_passo"]
        while True:
            r = min(raio, p["raio_max"])
            escolhidos = [c for c in candidatos if c["dist_km"] <= r]
            if len(escolhidos) >= desejado or r >= p["raio_max"]:
                break
            raio += p["raio_passo"]
    escolhidos.sort(key=lambda c: c["dist_km"])
    status = "ok" if len(escolhidos) >= minimo else "sem_grupo"
    return {"status": status, "vizinhos": escolhidos, "raio": r,
            "depois_do_limite": [], "parcial": bool(eu.get("parcial")), "sem_numero_vizinhos": sorted(sem_num),
            "modo": "fazendas" if marcadas else "raio"}


def posicao(valor, outros):
    """'Mais variável que X de N'. Empates não contam como 'mais que'."""
    outros = [o for o in outros if o is not None]
    if valor is None or not outros:
        return None
    return {"maior_que": sum(1 for o in outros if valor > o), "n": len(outros),
            "empates": sum(1 for o in outros if valor == o),
            "pct": round(100.0 * sum(1 for o in outros if valor > o) / len(outros), 1)}


def quantil(valores, q):
    v = sorted(valores)
    if not v:
        return None
    i = (len(v) - 1) * q
    a = int(i)
    b = min(a + 1, len(v) - 1)
    return v[a] + (v[b] - v[a]) * (i - a)


def _estresse(t, b, chuva, irrigado, sb, clima, meteo):
    """A (chuva x demanda) só com chuva importada e talhão não irrigado; B vem do grupo; C combina."""
    if t in irrigado:
        a = {"alerta": False, "estado": "irrigado"}
    elif not chuva.get(t) or not b["ponto"]:
        a = {"alerta": False, "estado": "sem_chuva"}
    else:
        temp = clima.get(t) or clima.get("*") or {}
        et0 = {dt.date.fromisoformat(k): v for k, v in ((meteo.get(t) or {}).get("et0") or {}).items()}
        bal = estresse.balanco(chuva[t], temp, b["ponto"][1], b["cal"]["janela_ini"], b["dados_ate"],
                               b["cal"]["fim_ciclo"], et0=et0)
        a = estresse.sinal_a(bal)
        a["et0"] = "planilha" if et0 else "hargreaves"
        if et0:
            a["origem_clima"] = (meteo.get(t) or {}).get("origem")
    r = estresse.combinar(a, sb)
    if r["nivel"] and a["estado"] != "alerta":
        r["nivel"] = "possivel"   # sem a chuva a favor, nunca passa de "possível"
    return r


def analisar(cadastro, pontos, medidas, clima, corte, parametros, chuva=None, irrigado=None, meteo=None, normal=None,
             pixels=None, previsao=None, preliminares=None):
    """cadastro: talhao->reg; pontos: talhao->(lon,lat); medidas: talhao->[cenas];
    clima: talhao ou '*' -> {date:(tmin,tmax)}. chuva: talhao -> {date: mm} (opcional); irrigado: lista de talhões
    que não entram no balanço de chuva; meteo: talhão -> {"et0": {data ISO: mm}} (core.meteo.resolver), a demanda com
    radiação, umidade e vento da planilha (sem ele, ET0 de Hargreaves); normal: talhão -> {"gd_alvo", "anos", "clima"}
    (core.normal.resolver), a normal climática dos graus-dia, que ajusta a data de alerta em até ±10% do ciclo. Devolve talhao -> resultado serializável."""
    p = dict(PADRAO)
    p.update(parametros or {})
    base = {}
    for t, reg in cadastro.items():
        cal = cal_mod.calendario(reg, p["ciclo_desde"], p["dias_emerg"], p["antecedencia"], p["faixa"], p["previa"],
                                 p["bloqueio"], p["idade_max"])
        ate = min(corte, cal["limite_dados"])  # nada posterior entra, de nenhuma fonte
        serie = clima.get(t) or clima.get("*") or {}
        serie = {d: v for d, v in serie.items() if d <= ate}
        ms = preparar_medidas(medidas.get(t, []), cal, serie, ate, p, (p.get("liberadas") or {}).get(t, []))
        gd_corte, falhas_corte = grausdia.acumulado(serie, cal["emergencia"], ate, p["tbase"], p["tteto"], p["max_falhas_clima"])
        # fase para comparar vizinhos: graus-dia da emergência até o meio da faixa ideal (ciclo − 19) ou até o dia da
        # análise, se ainda não chegou ao meio (comparação parcial quando nem a faixa ideal começou)
        meio = cal["referencia"] - dt.timedelta(days=(p["previa"] + 1) // 2)
        ref_data = min(meio, ate)
        gd_ref, falhas_ref = grausdia.acumulado(serie, cal["emergencia"], ref_data, p["tbase"], p["tteto"], p["max_falhas_clima"])
        recuou = False
        if gd_ref is None and ref_data > cal["emergencia"]:  # temperatura atrasada: usa o último dia com temperatura
            for k in range(1, 31):
                d = ref_data - dt.timedelta(days=k)
                if d <= cal["emergencia"]:
                    break
                g, f = grausdia.acumulado(serie, cal["emergencia"], d, p["tbase"], p["tteto"], p["max_falhas_clima"])
                if g is not None:
                    ref_data, gd_ref, falhas_ref, recuou = d, g, f, True
                    break
        pix = composicao.decodificar(pixels[t]) if (pixels or {}).get(t) else None
        cena, sem = cena_do_alerta(ms, p, cal, pix)
        if cena is not None and cena.get("composicao"):
            usadas = {u["data"]: u for u in cena["composicao"]["usadas"]}
            for m in ms:
                if m["data"] in usadas:
                    m["na_composicao"] = usadas[m["data"]]["peso"]
        ajuste = None
        if (normal or {}).get(t):
            ajuste = normal_mod.data_ajustada(serie, normal[t], cal["emergencia"], cal["referencia"], ate, reg["ciclo"],
                                              p["tbase"], p["tteto"])
        base[t] = {"ajuste_gd": ajuste, "reg": reg, "ponto": pontos.get(t), "medidas": ms, "cena": cena, "sem_numero": sem,
                   "cal": cal, "dados_ate": ate, "gd_corte": gd_corte, "ref_data": ref_data, "gd_ref": gd_ref,
                   "gd_ref_falhas": falhas_ref if gd_ref is not None else 0, "parcial": ref_data < meio, "recuou": recuou, "gd_estimados": falhas_corte if gd_corte is not None else 0}
    chuva, irrigado = chuva or {}, set(irrigado or [])
    incl = {t: estresse.inclinacao_ndmi(b["medidas"], b["cal"]["janela_ini"], b["dados_ate"]) for t, b in base.items()}
    grupos = {t: (b["reg"].get("safra", ""), b["reg"].get("cultura", ""), b["reg"].get("cultivar", ""))
              for t, b in base.items()}
    sinais_b = estresse.sinal_b(incl, grupos)
    saida = {}
    for t, b in base.items():
        g = buscar_vizinhos(t, base, p)
        cena, cal, reg = b["cena"], b["cal"], b["reg"]
        pos_ndre = pos_ndmi = None
        if g["status"] == "ok":
            pos_ndre = posicao(cena["amp_ndre"], [v["amp_ndre"] for v in g["vizinhos"]])
            pos_ndmi = posicao(cena["amp_ndmi"], [v["amp_ndmi"] for v in g["vizinhos"]])
        avisos = []
        if cal["aviso"]:
            avisos.append(cal["aviso"])
        if cal["emergencia_origem"] == "estimada":
            avisos.append("Emergência estimada (plantio + %d dias)." % p["dias_emerg"])
        for m in b["medidas"]:
            if m["suspeita"] and m.get("pct_obs", 0) >= p["min_obs"]:
                avisos.append("Imagem de %s/%s descartada: %s." % (m["data"][8:], m["data"][5:7], m["suspeita"]))
        for m in b["medidas"]:
            if m.get("maturacao") and m["valida"] and not (cena and cena["data"] == m["data"]):
                avisos.append("Imagem de %s/%s mantida: %s." % (m["data"][8:], m["data"][5:7], m["alerta_img"]))
        if cena and cena.get("composicao"):
            c = cena["composicao"]
            avisos.append("Número por composição de %d imagens (%s), com %g%% do talhão observado."
                          % (len(c["usadas"]), ", ".join(_br(d) for d in cena["datas"]), c["cobertura"]))
            for d in c["descartadas"]:
                avisos.append("Imagem de %s fora da composição: %s." % (_br(d["data"]), d["motivo"]))
        if cena and satelites.sensor(cena) == satelites.LANDSAT:
            avisos.append("Número do Landsat 8/9 de %s: pixel de 30 m e valores ajustados ao Sentinel-2 (deslocamento do "
                          "NDMI %s, %d par(es) de datas); a amplitude tende a sair menor que a de 20 m." % (
                              _br(cena["data"]), ("%+.3f" % (cena.get("ajuste_ndmi") or 0.0)).replace(".", ","),
                              cena.get("pares_ajuste") or 0))
        if cena and cena["alerta_img"]:
            avisos.append("Imagem do número com %s." % cena["alerta_img"])
        if cena and p["cs_min"] and "cs_med" in cena and cena["cs_med"] is None:
            avisos.append("Imagem do número sem nota do Cloud Score+: esse filtro de nuvem não atuou nela.")
        if cena is None:
            avisos.append("Sem número: %s (janela de %s a %s, até %s se precisar)." % (
                b["sem_numero"]["motivo"], _br(cal["janela_ini"]), _br(cal["referencia"]), _br(cal["limite_dados"])))
        if b["gd_ref"] is not None and b["gd_ref_falhas"]:
            avisos.append("Graus-dia com %d dia(s) de temperatura ESTIMADOS pela média dos dias anteriores." % b["gd_ref_falhas"])
        if b["gd_ref"] is not None and b["parcial"]:
            avisos.append("Comparação parcial, antes do meio da faixa ideal: usa os graus-dia acumulados até %s (%g), com "
                          "%g de tolerância para mais ou para menos." % (_br(b["ref_data"]), b["gd_ref"], p["tol_gd"]))
        if b["gd_ref"] is not None and b["recuou"]:
            avisos.append("Temperatura atrasada: os graus-dia usam a última data possível com temperatura (%s)." % _br(b["ref_data"]))
        if g.get("sem_numero_vizinhos"):
            avisos.append("%d vizinho(s) na mesma fase ficaram fora da comparação por estarem sem número: %s." % (
                len(g["sem_numero_vizinhos"]), ", ".join(g["sem_numero_vizinhos"])))
        if g["status"] == "ok" and len(g["vizinhos"]) < p.get("alvo_vizinhos", 0):
            avisos.append("Comparação com só %d vizinho(s) (desejado: %d). Com poucos vizinhos, a posição "
                          "\"mais desuniforme que\" é fraca como comparação de grupo."
                          % (len(g["vizinhos"]), p["alvo_vizinhos"]))
        if p["ignorar_cultivar"]:
            avisos.append("MODO TESTE: grupo sem filtro de cultivar (fora da regra do projeto).")
        # faixa dos vizinhos ao longo do ciclo (por graus-dia), para as curvas
        # pontos: [graus-dia, EVI2, amplitude do índice principal, amplitude NDVI, NDVI mediano, mediana do índice principal, NDMI mediano, NDRE mediano]
        curva_viz = [{"talhao": v["talhao"], "fazenda": v["fazenda"],
                      "pontos": [[m["gd"], m.get("evi2_med"), m["amp_" + p["indice"]], m.get("amp_ndvi"),
                                  m.get("ndvi_med"), m.get("%s_med" % p["indice"]), m.get("ndmi_med"), m.get("ndre_med")]
                                 for m in base[v["talhao"]]["medidas"] if m["valida"] and m["gd"] is not None
                                 and m["data"] <= b["dados_ate"].isoformat()]}
                     for v in g["vizinhos"]]
        ent_t = entrada_mod.estimar(medidas.get(t, []), cal["emergencia"], reg.get("cultivar", ""), b["dados_ate"], ciclo=reg.get("ciclo"))
        # continua a data do modelo com a temperatura desde a imagem, a previsão e a normal (chuva só informa)
        ent_t = entrada_clima.continuar(
            ent_t, clima.get(t) or clima.get("*") or {}, ((normal or {}).get(t) or {}).get("clima"), b["dados_ate"],
            ((previsao or {}).get(t) or (previsao or {}).get("*")), (chuva or {}).get(t), p["tbase"], p["tteto"])
        saida[t] = {
            "talhao": t, "safra": reg.get("safra", ""), "cultura": reg.get("cultura", ""),
            "cultivar": reg.get("cultivar", ""), "fazenda": reg.get("fazenda", ""), "ciclo": reg["ciclo"],
            "plantio": reg["plantio"].isoformat() if reg.get("plantio") else None,
            "calendario": {k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in cal.items()},
            "situacao": cal_mod.situacao(cal, corte), "dias_para_limite": (cal["referencia"] - corte).days,
            "ajuste_gd": b["ajuste_gd"],
            "entrada": ent_t,
            "imagens_vazias": vazias_mod.listar(medidas.get(t, []), cal["emergencia"], b["dados_ate"]),
            "preliminares": preliminar.efetivas((preliminares or {}).get(t), medidas.get(t, []), cal["emergencia"], corte),
            "sentinela": sentinela_mod.estado(ent_t, corte),
            "historico_entrada": sentinela_mod.historico(medidas.get(t, []), cal["emergencia"], reg.get("cultivar", ""),
                                                         b["dados_ate"], ciclo=reg.get("ciclo")),
            "alerta_ajustado": b["ajuste_gd"]["data"] if b["ajuste_gd"] else cal["referencia"].isoformat(),
            "dias_para_alerta": ((dt.date.fromisoformat(b["ajuste_gd"]["data"]) if b["ajuste_gd"] else cal["referencia"])
                                 - corte).days,
            "dados_ate": b["dados_ate"].isoformat(),
            "gd_corte": b["gd_corte"], "gd_corte_estimados": b["gd_estimados"],
            "gd_ref": b["gd_ref"], "ref_data": b["ref_data"].isoformat(), "ponto": list(b["ponto"]) if b["ponto"] else None,
            "cena": cena, "sem_numero": b["sem_numero"], "cenas": b["medidas"],
            "confianca": confianca(cena, cal),
            "homogeneidade": homogeneidade.avaliar(cena, b["sem_numero"], p, reg.get("cultura", "")),
            "grupo": g, "pos_ndre": pos_ndre, "pos_ndmi": pos_ndmi, "curva_vizinhos": curva_viz,
            "avisos": avisos, "estresse": _estresse(t, b, chuva, irrigado, sinais_b[t], clima, meteo or {}),
        }
    return saida
