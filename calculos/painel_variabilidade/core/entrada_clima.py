# -*- coding: utf-8 -*-
"""Continua a data de entrada do modelo (imagem) com o clima que veio DEPOIS da imagem.

O modelo diz: na data da imagem faltavam N dias (data E0). Isso vira graus-dia necessários = graus-dia que o clima NORMAL
daria nesses N dias. Depois conta os graus-dia reais desde a imagem (temperatura observada até o corte), a previsão do
tempo logo depois e a normal no resto; a data em que a soma chega aos graus-dia necessários é a nova entrada.
Tempo mais quente que o normal adianta, mais frio atrasa. A chuva não muda a data (sem efeito validado): só é
informada. Puro (sem QGIS). Não validado com colheita real."""
import datetime as dt

from . import grausdia

HORIZONTE = 90


def _normal_do_dia(normal, d):
    return normal.get("02-28" if d.month == 2 and d.day == 29 else d.strftime("%m-%d"))


def _media_recente(serie, corte, n=15):
    ds = sorted(d for d in serie if d <= corte)[-n:]
    if not ds:
        return None
    return (sum(serie[d][0] for d in ds) / len(ds), sum(serie[d][1] for d in ds) / len(ds))


def continuar(ent, serie, normal, corte, previsao=None, chuva=None, base=10.0, teto=None):
    """ent: dict de entrada.estimar. serie {date:(tmin,tmax)} observada; normal {'MM-DD':(tmin,tmax)} (ou None);
    previsao {date:(tmin,tmax)} (ou None); chuva {date: mm} (ou None). Devolve uma cópia de ent com a data continuada,
    ou o próprio ent se não dá para calcular."""
    if not ent or ent.get("base") != "imagem" or not ent.get("imagem_data"):
        return ent
    d0 = dt.date.fromisoformat(ent["imagem_data"])
    e0 = dt.date.fromisoformat(ent["data"])
    if corte <= d0 or e0 <= d0:
        return ent
    serie, previsao, normal = serie or {}, previsao or {}, normal or {}
    fallback = _media_recente(serie, corte)

    def t_normal(d):
        return _normal_do_dia(normal, d) if normal else fallback

    # 1) graus-dia que o modelo "quis dizer": clima normal de d0+1 até E0
    need, d = 0.0, d0 + dt.timedelta(days=1)
    while d <= e0:
        t = t_normal(d)
        if t is None:
            return ent
        need += grausdia.gd_do_dia(t[0], t[1], base, teto)
        d += dt.timedelta(days=1)
    if need <= 0:
        return ent
    # 2) acumula o clima real/previsto/normal até chegar nesse valor
    cum, d, n_prev, n_real, gd_ate_corte = 0.0, d0 + dt.timedelta(days=1), 0, 0, 0.0
    fim = max(corte, e0) + dt.timedelta(days=HORIZONTE)
    e1 = None
    while d <= fim:
        if d <= corte and d in serie:
            t, n_real = serie[d], n_real + 1
        elif d > corte and d in previsao:
            t, n_prev = previsao[d], n_prev + 1
        else:
            t = t_normal(d)
        if t is not None:
            g = grausdia.gd_do_dia(t[0], t[1], base, teto)
            cum += g
            if d <= corte:
                gd_ate_corte = cum
        if cum >= need:
            e1 = d
            break
        d += dt.timedelta(days=1)
    if e1 is None:
        return ent
    desloc = (e1 - e0).days
    novo = dict(ent)
    novo["data"] = e1.isoformat()
    novo["faixa_ini"] = (dt.date.fromisoformat(ent["faixa_ini"]) + dt.timedelta(days=desloc)).isoformat()
    novo["faixa_fim"] = (dt.date.fromisoformat(ent["faixa_fim"]) + dt.timedelta(days=desloc)).isoformat()
    novo["dias_restantes"] = (e1 - corte).days
    mm = None
    if chuva:
        mm = round(sum(v for dia, v in chuva.items() if d0 < dia <= corte and v is not None), 1)
    novo["clima"] = {"data_modelo": e0.isoformat(), "deslocamento": desloc, "gd_necessarios": round(need, 1),
                     "gd_desde_imagem": round(gd_ate_corte, 1), "dias_reais": n_real, "dias_previsao": n_prev,
                     "chuva_mm_desde_imagem": mm}
    txt = "clima desde a imagem de %s: %s" % (
        d0.strftime("%d/%m"), "sem mudança na data" if desloc == 0 else "%d dia(s) %s" % (abs(desloc), "mais cedo" if desloc < 0 else "mais tarde"))
    novo["aviso"] = (ent.get("aviso") + "; " if ent.get("aviso") else "") + txt
    return novo
