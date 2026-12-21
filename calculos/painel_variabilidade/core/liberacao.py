# -*- coding: utf-8 -*-
"""Quando as regiões de colheita (R1, R2, R3) fazem sentido.
Enquanto a lavoura ainda acumula massa (NDRE subindo) ou está parada no pico, e a entrada está longe, o que separa
R1 de R3 é diferença de VIGOR, não de maturação. A regra é só um aviso (não bloqueia a geração):
  liberada = a fase já caiu do pico (começando a cair ou maturando) OU a Sentinela está em 2 ou mais (entrada em até 10 dias).
Critério provisório, não validado em campo."""


def avaliar(fase, sentinela):
    f = (fase or {}).get("codigo")
    s = (sentinela or {}).get("codigo") or 0
    dias = (sentinela or {}).get("dias")
    if f in ("inicio_queda", "maturando"):
        return {"liberada": True, "codigo": "ok",
                "texto": "A lavoura já caiu do pico: as regiões passam a indicar maturação."}
    if s >= 2:
        return {"liberada": True, "codigo": "ok",
                "texto": "Entrada em %s dias: as regiões podem ser usadas." % (dias if dias is not None else "até 10")}
    quando = (" A entrada prevista é em %d dias." % dias) if dias is not None else ""
    if f in ("acumulando", "plato"):
        txt = ("Ainda %s: as regiões mostram diferença de vigor, não de maturação.%s Use só quando a fase mudar ou a entrada "
               "estiver a 10 dias ou menos." % ("acumulando massa" if f == "acumulando" else "no pico", quando))
    else:
        txt = ("Sem imagens suficientes para saber a fase da lavoura: não dá para dizer se as regiões indicam maturação.%s" % quando)
    return {"liberada": False, "codigo": "aguardar", "texto": txt}
