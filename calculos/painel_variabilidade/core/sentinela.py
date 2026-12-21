# -*- coding: utf-8 -*-
"""Sentinela (0.24.0, teste): os 5 estados e o histórico das reestimativas da primeira entrada.

Estados (pela data estimada da primeira entrada, de core.entrada, contra o dia da análise):
  1 Acompanhar              faltam mais de 10 dias
  2 Preparar                faltam de 10 a 4 dias: avaliar no campo
  3 Estudar logística       faltam de 3 a 1 dia: colheita iminente
  4 Entrar                  chegou o dia estimado e ainda está dentro da faixa
  5 Risco de passar do ponto  o dia de análise passou o fim da faixa estimada
Os limites (10, 4, 1) são do desenho de 03/12; o de 3 dias é escolha de implementação, para não deixar buraco entre
os estados 2 e 3. Alerta e apoio à decisão: não substitui a avaliação de campo nem a umidade medida."""
import datetime as dt

from . import entrada as entrada_mod

ESTADOS = {
    1: ("Acompanhar", "Ainda longe. Sem ação."),
    2: ("Preparar", "Avaliar no campo (umidade do grão, estádio) e organizar a colheita."),
    3: ("Estudar logística", "Colheita iminente: posicionar as máquinas."),
    4: ("Entrar", "Ponto de colheita: confirmar no campo (grão com 25% de umidade ou menos) e entrar."),
    5: ("Risco de passar do ponto", "Passou da faixa estimada: conferir no campo já."),
}


def estado(entrada, corte):
    """entrada: dict de core.entrada.estimar; corte: date do dia da análise."""
    data = dt.date.fromisoformat(entrada["data"])
    fim = dt.date.fromisoformat(entrada["faixa_fim"])
    dias = (data - corte).days
    if corte > fim:
        cod = 5
    elif dias <= 0:
        cod = 4
    elif dias <= 3:
        cod = 3
    elif dias <= 10:
        cod = 2
    else:
        cod = 1
    nome, acao = ESTADOS[cod]
    return {"codigo": cod, "nome": nome, "acao": acao, "dias": dias, "confiavel": entrada.get("base") == "imagem"}


def _br(iso):
    return dt.date.fromisoformat(iso).strftime("%d/%m")


def _n(v):
    return ("%.2f" % v).replace(".", ",") if v is not None else None


def motivo(mudou_dias, imagem, anterior=None):
    """Frase curta: qual imagem entrou, como mudaram NDVI/NDMI e quanto a estimativa andou. Só fatos medidos."""
    partes = ["Imagem %s de %s" % (imagem.get("sensor") or "S2", _br(imagem["data"]))]
    vals = []
    for k, nome in (("ndvi", "NDVI"), ("ndmi", "NDMI")):
        a, b = imagem.get(k), (anterior or {}).get(k)
        if a is not None:
            vals.append("%s %s%s" % (nome, _n(a), (" (antes %s)" % _n(b)) if b is not None else ""))
    if vals:
        partes.append(": " + ", ".join(vals))
    txt = "".join(partes[:1]) + (partes[1] if len(partes) > 1 else "") + ". "
    if mudou_dias is None:
        return txt + "Primeira estimativa."
    if mudou_dias == 0:
        return txt + "Estimativa manteve a data."
    return txt + "Estimativa %s %d dia(s)." % ("adiantou" if mudou_dias < 0 else "atrasou", abs(mudou_dias))


def historico(cenas, emergencia, cultivar, corte, modelo=None, min_obs=entrada_mod.MIN_OBS, ciclo=None):
    """Uma linha por data de imagem útil (até o corte): a estimativa que o painel teria dado naquele dia, usando só
    imagens até ali, e o que mudou desde a linha anterior."""
    datas = sorted({c["data"] for c in cenas if c.get("pct_obs", 0) >= min_obs and c.get("ndvi_med") is not None
                    and emergencia <= dt.date.fromisoformat(c["data"]) <= corte})
    saida, ant_est, ant_img = [], None, None
    for d in datas:
        est = entrada_mod.estimar(cenas, emergencia, cultivar, dt.date.fromisoformat(d), modelo, min_obs, ciclo)
        cedo = est.get("base") == "calendario"          # imagem cedo demais no ciclo: a data vem do calendário
        dia = d if cedo else est["imagem_data"]
        usada = next((c for c in cenas if c["data"] == dia
                      and (cedo or (c.get("sensor") or "S2") == est["imagem_sensor"])), {})
        img = {"data": dia, "sensor": usada.get("sensor") if cedo else est["imagem_sensor"], "ndvi": usada.get("ndvi_med"),
               "ndmi": usada.get("ndmi_med")}
        mudou = None if ant_est is None else (dt.date.fromisoformat(est["data"]) - dt.date.fromisoformat(ant_est)).days
        txt = motivo(mudou, img, ant_img)
        if cedo:
            txt = txt.rstrip() + " Imagem cedo demais no ciclo: data pelo calendário da cultivar."
        saida.append({"imagem_data": dia, "imagem_sensor": img["sensor"] or "S2", "estimativa": est["data"],
                      "faixa_ini": est["faixa_ini"], "faixa_fim": est["faixa_fim"], "mudou_dias": mudou,
                      "motivo": txt})
        ant_est, ant_img = est["data"], img
    return saida
