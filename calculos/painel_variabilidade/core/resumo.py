# -*- coding: utf-8 -*-
"""Resumo do dia, frase "o que puxa a data" e "como vimos o talhão" (0.19.0).

Só apresentação: lê números que o cálculo já salvou (alerta, ajuste de graus-dia, sinal da imagem, estresse,
imagens) e os transforma em frases e contagens. Nada aqui muda o número, a ordem, a confiança nem as zonas.
A regra de "olhar hoje" é proposta e ainda sem validação em campo."""
import datetime as dt

from . import adiantamento

JANELA_VIMOS = 30        # dias de imagens que o bloco "como vimos o talhão" resume
HORIZONTE_OLHAR = 21     # dias: "para olhar hoje" só para talhão cuja entrada prevista cai até esse prazo (ou já passou)
JANELA_RECENTE = 14      # sem imagem válida nesse prazo = "sem imagem recente"

MOTIVOS = {"verificar_campo": "verificar no campo", "imagem_diverge": "a imagem e a data de alerta discordam",
           "estresse_provavel": "estresse hídrico provável"}


# Frases completas (singular, plural) para a linha "Por quê" da aba HOJE. A tela (painel.html, motivoTexto) repete.
_FRASE_MOTIVO = {"verificar_campo": ("talhão para verificar no campo", "talhões para verificar no campo"),
                 "imagem_diverge": ("talhão em que a imagem e a data de alerta discordam",
                                    "talhões em que a imagem e a data de alerta discordam"),
                 "estresse_provavel": ("talhão com estresse hídrico provável",
                                       "talhões com estresse hídrico provável")}


def texto_motivo(motivo, n):
    """'7 talhões para verificar no campo'. Só apresentação. A tela usa o espelho em JS (motivoTexto no painel.html);
    esta versão em Python serve ao CSV/relatórios e ao teste que garante frases iguais."""
    f = _FRASE_MOTIVO.get(motivo)
    if not f:
        return "%d talhões: %s" % (n, motivo)
    return "%d %s" % (n, f[0] if n == 1 else f[1])


def _dia(iso):
    return dt.date.fromisoformat(iso)


def br(iso):
    """2025-01-05 -> 05/01/25."""
    return "%s/%s/%s" % (iso[8:10], iso[5:7], iso[2:4])


def _dias(n):
    return "%d dia%s" % (n, "" if n == 1 else "s")


def _imagens(n):
    return "%d imagem" % n if n == 1 else "%d imagens" % n


def como_vimos(r, janela=JANELA_VIMOS):
    """Quantas imagens o talhão teve nos últimos `janela` dias até o limite dele, e como foi a última válida."""
    ate = r.get("dados_ate")
    if not ate:
        return None
    ini = _dia(ate) - dt.timedelta(days=janela)
    na_janela = [m for m in r.get("cenas", []) if ini <= _dia(m["data"]) <= _dia(ate)]
    validas = [m for m in na_janela if m.get("valida")]
    retiradas = [m for m in na_janela if not m.get("valida") and m.get("suspeita")]
    pouco = [m for m in na_janela if not m.get("valida") and not m.get("suspeita")]
    ultima = None
    if validas:
        u = max(validas, key=lambda m: m["data"])
        ultima = {"data": u["data"], "idade": (_dia(ate) - _dia(u["data"])).days, "pct_obs": u.get("pct_obs"),
                  "sensor": u.get("sensor")}
    if not validas:
        t = "Até %s não houve nenhuma imagem válida nos últimos %d dias" % (br(ate), janela)
    else:
        t = "Até %s houve %s válida%s nos últimos %d dias" % (br(ate), _imagens(len(validas)),
                                                              "" if len(validas) == 1 else "s", janela)
        t = t.replace("imagens válida ", "imagens válidas ").replace("imagem válidas", "imagem válida")
        quando = "no próprio dia" if ultima["idade"] == 0 else "há " + _dias(ultima["idade"])
        t += ". A última foi em %s, %s" % (br(ultima["data"]), quando)
        if ultima["pct_obs"] is not None:
            t += ", com %d%% do talhão visto" % round(ultima["pct_obs"])
        if ultima["sensor"] == "L8/9":
            t += " (Landsat 8/9, 30 m)"
    if retiradas:
        t += ". %d retirada%s por regra de qualidade (nuvem ou queda de NDVI)" % (len(retiradas), "" if len(retiradas) == 1 else "s")
    if pouco:
        t += ". %d não serviu%s por ser pouco observada" % (len(pouco), "" if len(pouco) == 1 else "ram")
    return {"janela": janela, "ate": ate, "validas": len(validas), "retiradas": len(retiradas),
            "pouco_observadas": len(pouco), "ultima": ultima, "texto": t + "."}


def sem_imagem_recente(r, dias=JANELA_RECENTE):
    ate = r.get("dados_ate")
    if not ate:
        return True
    v = [m for m in r.get("cenas", []) if m.get("valida") and m["data"] <= ate]
    if not v:
        return True
    return (_dia(ate) - _dia(max(m["data"] for m in v))).days > dias


def _motivos(r, o):
    m = []
    if o.get("verificar"):
        m.append("verificar_campo")
    if o.get("diverge"):
        m.append("imagem_diverge")
    if (r.get("estresse") or {}).get("nivel") == "provavel":
        m.append("estresse_provavel")
    return m


def frase_data(r, o):
    """{texto, atencao, motivos}. `o` é a linha do talhão em adiantamento.ordem(). Só usa o que já foi calculado."""
    p = []
    aj = r.get("ajuste_gd")
    d = o["deslocamento"]
    if aj:
        if d == 0:
            p.append("Alerta em %s, igual ao calendário" % br(o["alerta"]))
        else:
            t = "Alerta em %s, %s %s do calendário por causa do clima" % (
                br(o["alerta"]), _dias(abs(d)), "antes" if d < 0 else "depois")
            if aj.get("limitado"):
                t += " (limite de %d dias; sem o limite seriam %s)" % (aj["teto_dias"], _dias(abs(aj["bruto"])))
            p.append(t)
    else:
        p.append("Alerta em %s, pelo calendário (sem normal climática calculada)" % br(o["alerta"]))
    if o.get("verificar"):
        p.append("A imagem indica maturação antes do previsto: confira no campo")
    elif o.get("diverge") == "mais":
        p.append("A imagem põe este talhão mais adiantado do que a data indica")
    elif o.get("diverge") == "menos":
        p.append("A imagem põe este talhão menos adiantado do que a data indica")
    elif o.get("sinal") and o.get("posicao_imagem") is not None:
        p.append("A imagem concorda com a data" if o["imagem_de"] >= 3
                 else "Poucos talhões com imagem recente para comparar com a data")
    elif o.get("sinal"):
        p.append("A imagem é antiga demais para comparar com a data")
    else:
        p.append("Sem imagens suficientes para comparar com a data")
    nivel = (r.get("estresse") or {}).get("nivel")
    if nivel == "provavel":
        p.append("Estresse hídrico provável")
    elif nivel == "possivel":
        p.append("Estresse hídrico possível")
    if r.get("confianca") == "sem":
        p.append("Este talhão está sem número de variabilidade (cobertura insuficiente na janela)")
    motivos = _motivos(r, o)
    return {"texto": ". ".join(p) + ".", "atencao": bool(motivos), "motivos": motivos}


def perto_da_colheita(r, o, horizonte):
    """True se a entrada prevista (colheita) cai em até `horizonte` dias do dia dos dados do talhão, ou já passou.
    Sem entrada calculada usa a data de alerta. horizonte None = não filtra."""
    if horizonte is None:
        return True
    ref = (r.get("entrada") or {}).get("data") or o.get("alerta") or (r.get("calendario") or {}).get("referencia")
    ate = r.get("dados_ate")
    if not ref or not ate:
        return True
    return (_dia(ref) - _dia(ate)).days <= horizonte


def para_olhar(resultados, indice="ndre", idade_max=35, ordem=None, horizonte=HORIZONTE_OLHAR):
    """talhao -> motivos (verificar_campo, imagem_diverge, estresse_provavel). Só entra quem tem algum motivo E está
    perto da colheita (0.28.5): talhão com entrada prevista a mais de `horizonte` dias não pede olhar hoje."""
    o = ordem if ordem is not None else adiantamento.ordem(resultados, indice, idade_max)
    saida = {}
    for t in sorted(resultados):
        if not perto_da_colheita(resultados[t], o[t], horizonte):
            continue
        m = _motivos(resultados[t], o[t])
        if m:
            saida[t] = m
    return saida


def _flags(resultados, indice, idade_max, horizonte=HORIZONTE_OLHAR):
    try:
        return para_olhar(resultados, indice, idade_max, horizonte=horizonte)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None   # cálculo antigo, sem os campos que a regra precisa


def resumo_do_dia(atual, anterior=None, indice="ndre", idade_max=35, indice_anterior=None, idade_max_anterior=None,
                  horizonte=HORIZONTE_OLHAR):
    """Contagens da primeira tela. `anterior` = resultados do cálculo anterior (ou None)."""
    hoje = para_olhar(atual, indice, idade_max, horizonte=horizonte)
    antes = None
    if anterior:
        antes = _flags(anterior, indice_anterior or indice, idade_max_anterior or idade_max, horizonte)
    novos = sorted(t for t in hoje if antes is not None and t not in antes)
    saiu = sorted(t for t in (antes or {}) if t not in hoje and t in atual)
    por_motivo = {}
    for ms in hoje.values():
        for m in ms:
            por_motivo[m] = por_motivo.get(m, 0) + 1
    return {"total": len(atual), "para_olhar": hoje, "por_motivo": por_motivo, "tem_anterior": antes is not None,
            "novos": novos, "saiu": saiu,
            "sem_imagem_recente": sorted(t for t, r in atual.items()
                                         if sem_imagem_recente(r) and perto_da_colheita(r, {}, horizonte)),
            "indice": indice, "janela_recente": JANELA_RECENTE, "horizonte": horizonte}


def frases_e_vimos(resultados, indice="ndre", idade_max=35):
    """Para a ficha: {talhao: frase}, {talhao: como vimos}. Cálculo antigo sem os campos: devolve só o que dá."""
    frases, vimos = {}, {}
    try:
        ordem = adiantamento.ordem(resultados, indice, idade_max)
    except (KeyError, TypeError, ValueError, AttributeError):
        ordem = {}
    try:
        pv = posicao_vizinhos(resultados, ordem)
    except (KeyError, TypeError, ValueError, AttributeError):
        pv = {}
    for t, r in resultados.items():
        if t in ordem:
            frases[t] = frase_data(r, ordem[t])
        try:
            v = como_vimos(r)
        except (KeyError, TypeError, ValueError):
            v = None
        if v:
            vimos[t] = v
    for t, x in pv.items():
        if t in frases:
            frases[t]["vizinhos"] = x
    return frases, vimos


MIN_VIZ_PERCENTIL = 3    # abaixo disso não se fala em percentil


def _mediana(v):
    v = sorted(v)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0


def posicao_vizinhos(resultados, ordem):
    """talhao -> {n, dias, percentil, texto}: a data de alerta do talhão contra a mediana dos vizinhos do cálculo.
    Estatística descritiva sobre datas já calculadas; não muda nada. Sem vizinhos com data: sem linha."""
    saida = {}
    for t, r in resultados.items():
        if t not in ordem:
            continue
        viz = [v.get("talhao") for v in ((r.get("grupo") or {}).get("vizinhos") or [])]
        datas = [_dia(ordem[v]["alerta"]) for v in viz if v in ordem and v != t]
        if not datas:
            continue
        eu = _dia(ordem[t]["alerta"])
        n = len(datas)
        dias = int(round((eu - dt.date.fromordinal(int(round(_mediana([d.toordinal() for d in datas]))))).days))
        if dias == 0:
            t1 = "Alerta na mesma data da mediana dos vizinhos"
        else:
            t1 = "Alerta %s %s da mediana dos vizinhos" % (_dias(abs(dias)), "depois" if dias > 0 else "antes")
        if n < MIN_VIZ_PERCENTIL:
            pct, t2 = None, "poucos vizinhos (n=%d) para dar percentil" % n
        else:
            pct = int(round(100.0 * sum(1 for d in datas if d < eu) / n))
            t2 = "P%d, n=%d" % (pct, n)
        saida[t] = {"n": n, "dias": dias, "percentil": pct, "texto": "%s; %s." % (t1, t2)}
    return saida
