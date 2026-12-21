# -*- coding: utf-8 -*-
"""Regras que olham a mudança no tempo, depois da máscara por pixel (que retira os pixels com nuvem,
sombra ou valores impossíveis; ver gee.py). Retiram a imagem inteira daquele talhão. Nada some escondido:
a imagem retirada fica na lista, com o motivo. Só usa imagens que já passaram pelo limite de datas e que têm
cobertura mínima (50%). Limites ajustáveis no Avançado (0 desliga). Não validados em campo.

Regras (parte 3A):
- queda de NDVI de 'queda_brusca' (0,35) ou mais em até 15 dias: retira e sinaliza;
- imagens seguintes que continuam baixas ficam fora; pode voltar a que ficar até 'volta_queda' (0,15) abaixo
  do último valor válido antes da queda (a imagem da queda continua fora);
- caiu e voltou ('volta_queda' abaixo da anterior e da seguinte, até 15 dias em cada intervalo): retira;
- intervalo maior que 15 dias: a queda só gera aviso."""
import datetime as dt

DIAS_QUEDA = 15   # distância máxima, em dias, para as regras de queda e de "caiu e voltou"


def _n(v):
    return ("%.2f" % v).replace(".", ",")


def _dias(a, b):
    return (dt.date.fromisoformat(b["data"]) - dt.date.fromisoformat(a["data"])).days


def _usavel(m):
    """Imagem que entra nas regras de queda: válida no índice, ou Landsat ajustado que só serve para ver queda de NDVI."""
    return m["valida"] or m.get("so_queda", False)


def marcar(medidas, p, liberadas=(), faixa_ini=None):
    """medidas em ordem de data, já com 'valida' (cobertura). Acrescenta 'suspeita' (motivo; a imagem sai do
    cálculo), 'motivo_tipo' (queda, continua_baixa ou caiu_e_voltou) e 'alerta_img' (só avisa).
    liberadas: datas que o usuário mandou manter no cálculo depois de verificar (botão "manter no cálculo").
    Uma imagem mantida não é retirada por nenhuma regra de queda, tira o bloqueio que ela causaria nas seguintes
    e passa a ser a referência da comparação seguinte. Não vale para imagem pouco observada.
    faixa_ini: início da faixa ideal. Daí em diante, queda forte do NDVI é o sinal esperado de maturação (não nuvem):
    a regra de queda brusca só avisa ('alerta_img', 'maturacao') e a imagem fica. Desliga com p['queda_na_faixa']=False."""
    faixa_ini = faixa_ini.isoformat() if hasattr(faixa_ini, "isoformat") else faixa_ini
    lib = set(liberadas or ())
    for m in medidas:
        m["suspeita"] = m["alerta_img"] = m["motivo_tipo"] = None
        m["mantida"] = False

    def limpas():
        return [m for m in medidas if _usavel(m) and not m["suspeita"] and m.get("ndvi_med") is not None]

    def retirar(m, tipo, motivo):
        m["suspeita"], m["motivo_tipo"] = motivo, tipo

    volta = p["volta_queda"]
    if volta:
        v = limpas()
        achadas = []
        for a, x, c in zip(v, v[1:], v[2:]):
            if _dias(a, x) <= DIAS_QUEDA and _dias(x, c) <= DIAS_QUEDA and \
                    round(min(a["ndvi_med"], c["ndvi_med"]) - x["ndvi_med"], 4) >= volta:
                achadas.append((x, "o índice caiu e voltou em seguida (NDVI %s → %s → %s); provável nuvem, névoa "
                                   "ou sombra" % (_n(a["ndvi_med"]), _n(x["ndvi_med"]), _n(c["ndvi_med"]))))
        for x, motivo in achadas:
            if x["data"] not in lib:
                retirar(x, "caiu_e_voltou", motivo)
    queda = p["queda_brusca"]
    if queda:
        ultimo = ref = None  # ultimo: última imagem válida; ref: NDVI dela antes de uma queda (bloqueio ativo)
        # imagens retiradas por "caiu e voltou" também contam como queda para bloquear a seguinte (valor de antes)
        for x in [m for m in medidas if _usavel(m) and m.get("ndvi_med") is not None
                  and (not m["suspeita"] or m["motivo_tipo"] == "caiu_e_voltou")]:
            if x["motivo_tipo"] == "caiu_e_voltou":
                if ref is None and ultimo is not None and round(ultimo["ndvi_med"] - x["ndvi_med"], 4) >= queda \
                        and _dias(ultimo, x) <= DIAS_QUEDA:
                    ref = ultimo["ndvi_med"]
                continue
            if x["data"] in lib:  # verificada pelo usuário: vira a referência e tira o bloqueio
                x["mantida"] = True
                ref, ultimo = None, x
                continue
            if ultimo is None:
                ultimo = x
                continue
            if ref is not None:  # depois de uma queda: só volta quem ficar perto do valor de antes
                if round(ref - x["ndvi_med"], 4) <= volta:
                    ref, ultimo = None, x
                else:
                    retirar(x, "continua_baixa", "o índice continua baixo depois da queda de NDVI (%s; antes da queda: %s)"
                            % (_n(x["ndvi_med"]), _n(ref)))
                continue
            caiu = round(ultimo["ndvi_med"] - x["ndvi_med"], 4)
            if caiu >= queda and _dias(ultimo, x) <= DIAS_QUEDA and faixa_ini and x["data"] >= faixa_ini \
                    and p.get("queda_na_faixa", True):
                x["alerta_img"] = ("queda de NDVI de %s para %s em %d dias dentro da faixa ideal: compatível com maturação, "
                                   "a imagem fica no cálculo; confira no campo que não é névoa" % (
                                       _n(ultimo["ndvi_med"]), _n(x["ndvi_med"]), _dias(ultimo, x)))
                x["maturacao"] = True
                ultimo = x
                continue
            if caiu >= queda and _dias(ultimo, x) <= DIAS_QUEDA:
                retirar(x, "queda", "queda de NDVI em %d dias (%s → %s)" % (
                    _dias(ultimo, x), _n(ultimo["ndvi_med"]), _n(x["ndvi_med"])))
                ref = ultimo["ndvi_med"]
                continue
            if caiu >= queda:  # intervalo maior que 15 dias: só aviso
                x["alerta_img"] = ("queda de NDVI de %s para %s em %d dias (intervalo grande): confira a imagem; pode ser "
                                   "maturação, dessecação, colheita ou névoa" % (_n(ultimo["ndvi_med"]), _n(x["ndvi_med"]),
                                                                                  _dias(ultimo, x)))
            ultimo = x
    for m in medidas:
        if m["suspeita"]:
            m["valida"] = False
            m["so_queda"] = False
    return medidas
