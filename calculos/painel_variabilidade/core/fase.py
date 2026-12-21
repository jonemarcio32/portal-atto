# -*- coding: utf-8 -*-
"""Em que fase a lavoura está: ainda acumulando massa (índice subindo) ou já maturando (índice caindo desde o pico).
Lê a MEDIANA do NDRE do talhão nas imagens válidas (NDMI só acompanha, para dizer se a folha perde água).
Isto é outra coisa que a amplitude (P90−P10): a amplitude diz o quanto o talhão é desigual por dentro; a fase diz para onde
a lavoura anda no tempo. Limiares provisórios, não validados em campo."""
import datetime as dt

QUEDA_INICIO = 3.0      # % de queda desde o pico para falar em "começando a cair"
QUEDA_MATURA = 8.0      # % de queda desde o pico para falar em "maturando"
SUBIDA_DIA = 0.002      # alta mínima do NDRE por dia para falar em "acumulando massa"

NOMES = {"acumulando": "Acumulando massa (índice ainda subindo)", "plato": "Perto do pico (índice parado)",
         "inicio_queda": "Começando a cair do pico", "maturando": "Maturando (índice caindo desde o pico)",
         "sem_dado": "Sem imagens suficientes para dizer a fase"}


def _br(x, n=3):
    return ("%.*f" % (n, x)).replace(".", ",")


def avaliar(cenas, ate=None, min_obs=50.0):
    """cenas: lista de medidas do talhão (dicts com data, ndre_med, ndmi_med, pct_obs, valida). ate: 'AAAA-MM-DD'."""
    u = [m for m in (cenas or []) if m.get("valida", True) and m.get("ndre_med") is not None
         and (m.get("pct_obs") or 0) >= min_obs and (not ate or m["data"] <= ate)]
    u.sort(key=lambda m: m["data"])
    if len(u) < 2:
        return {"codigo": "sem_dado", "nome": NOMES["sem_dado"],
                "texto": "Precisa de pelo menos 2 imagens válidas com NDRE para dizer se o índice sobe ou cai."}
    ult, ant = u[-1], u[-2]
    pico = max(u, key=lambda m: m["ndre_med"])
    dias = (dt.date.fromisoformat(ult["data"]) - dt.date.fromisoformat(ant["data"])).days
    queda = max(0.0, (pico["ndre_med"] - ult["ndre_med"]) / pico["ndre_med"] * 100.0) if pico["ndre_med"] > 0 else 0.0
    queda = int(queda * 10 + 0.5) / 10.0
    taxa = (ult["ndre_med"] - ant["ndre_med"]) / max(dias, 1)
    if queda >= QUEDA_MATURA:
        cod = "maturando"
    elif queda >= QUEDA_INICIO:
        cod = "inicio_queda"
    elif taxa > SUBIDA_DIA:
        cod = "acumulando"
    else:
        cod = "plato"
    nd = None
    if ult.get("ndmi_med") is not None and ant.get("ndmi_med") is not None:
        nd = round(ult["ndmi_med"] - ant["ndmi_med"], 3)
    t = "NDRE mediano %s (%s) → %s (%s), %d dias; pico até aqui %s em %s; queda desde o pico %s%%." % (
        _br(ant["ndre_med"], 2), ant["data"][8:] + "/" + ant["data"][5:7], _br(ult["ndre_med"], 2),
        ult["data"][8:] + "/" + ult["data"][5:7], dias, _br(pico["ndre_med"], 2), pico["data"][8:] + "/" + pico["data"][5:7],
        _br(queda, 1))
    if cod == "acumulando":
        t += " Ainda ganhando vigor: não está maturando."
    elif cod == "plato":
        t += " Índice parado perto do pico: a lavoura pode estar no ponto mais alto, ainda sem sinal de maturação."
    elif cod == "inicio_queda":
        t += " Primeiro sinal de queda; confirme na próxima imagem."
    else:
        t += " Já está perdendo clorofila: é maturação, não crescimento."
    if nd is not None:
        t += " NDMI %s %s: %s." % ("subiu" if nd > 0 else "caiu" if nd < 0 else "estável", _br(abs(nd)),
                                  "a folha tem mais água" if nd > 0 else "a folha perde água" if nd < 0 else "sem mudança de água na folha")
    return {"codigo": cod, "nome": NOMES[cod], "texto": t, "data_ult": ult["data"], "data_ant": ant["data"], "dias": dias,
            "ndre_ult": ult["ndre_med"], "ndre_ant": ant["ndre_med"], "pico": pico["ndre_med"], "data_pico": pico["data"],
            "queda_pct": queda, "ndmi_delta": nd, "taxa_dia": round(taxa, 4)}
