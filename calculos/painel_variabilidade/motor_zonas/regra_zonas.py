# -*- coding: utf-8 -*-
"""Regras das zonas que o painel muda em relação ao Zonas de Colheita 1.3.6, sem mexer no motor copiado (engine.py).

Imagem discordante da imagem principal fica fora das zonas, também como último recurso: onde nenhuma imagem aceita
enxerga o pixel, ele continua sem classe e o radar e o embedding podem preenchê-lo."""
import contextlib

import numpy as np

from . import engine


def _sem_ultimo(res):
    u = res.get("ultimo")
    if u is None or not np.asarray(u).any():
        return res
    u = np.asarray(u, bool)
    res = dict(res)
    res["score"] = np.where(u, np.nan, res["score"]).astype(np.float32)
    res["age"] = np.where(u, np.nan, res["age"]).astype(np.float32)
    res["ok"] = np.asarray(res["ok"], bool) & ~u
    res["fraca"] = np.asarray(res["fraca"], bool) & ~u
    dom = np.array(res["dom"], copy=True)
    dom[u] = -1
    res["dom"] = dom
    res["ultimo"] = np.zeros_like(u)
    return res


@contextlib.contextmanager
def sem_ultimo_recurso(ativo=True):
    """Enquanto vale, engine.serie_composite não devolve pixels vindos de imagem discordante."""
    if not ativo:
        yield
        return
    original = engine.serie_composite

    def serie_composite(*a, **k):
        return _sem_ultimo(original(*a, **k))

    engine.serie_composite = serie_composite
    try:
        yield
    finally:
        engine.serie_composite = original


class OrdemFontes:
    """Guarda o que o preenchimento fez, para devolver a origem certa de cada pixel no resultado e descrever
    quais imagens entraram e quais ficaram de fora."""

    def __init__(self, ativa=True):
        self.ativa = ativa   # regra antiga: o resultado do motor não é tocado
        self.emb_so = None   # pixels que só o embedding preencheu (o radar não os enxergava)
        self.n_tot = 0
        self.mask = None
        self.usadas = []
        self.fora = []       # [{"imagem", "motivo"}]
        self.retiradas = []  # rótulos retirados pela queda de NDVI (parte 3A)
        self.fim_dia = None  # último dia da janela normal; cenas depois dele são reserva
        self.min_ancora = None   # % mínima de pixels limpos da âncora (a imagem mais recente que a atinge)
        self.ancora_sem_minimo = False
        self.ancora_data = None          # AAAA-MM-DD escolhida pelo usuário; vazio = a regra de sempre
        self.ancora_usada = None         # a escolhida, quando existia entre as imagens
        self.ancora_data_ausente = False  # escolhida, mas sem imagem nessa data: voltou à regra de sempre
        self.compostos = None    # {"ndre", "ndmi"} das imagens usadas, para gravar junto das zonas

    def anotar_composicao(self, mask, comp):
        self.mask = np.asarray(mask, bool)
        self.n_tot = int(self.mask.sum())
        self.usadas = [u["label"] for u in comp.get("used", [])]
        fora = []
        for txt in comp.get("discordantes", []):
            rot, _, resto = txt.partition(" (")
            fora.append({"imagem": rot, "motivo": "discorda das demais (%s" % resto if resto else "discorda das demais"})
        for txt in comp.get("descartadas", []):
            rot = txt.split(" (")[0]
            fora.append({"imagem": rot, "motivo": "sem pixels em comum com as outras imagens"})
        self.fora = fora

    def ajustar(self, res, mask=None):
        if not self.ativa:
            return res
        if self.mask is None and mask is not None:
            self.mask = np.asarray(mask, bool)
            self.n_tot = int(self.mask.sum())
        src, st = res["src"], res["stats"]
        em = self.emb_so
        if em is not None and np.asarray(em).any():
            rad = (src == engine.SRC_RAD_CAL) | (src == engine.SRC_RAD_ONLY)
            src[rad & np.asarray(em, bool)] = engine.SRC_EMB
        n = max(int(self.n_tot) or int(self.mask.sum() if self.mask is not None else 0) or src.size, 1)
        if em is not None and np.asarray(em).any():
            st["pct_embedding"] = round(100.0 * float((src == engine.SRC_EMB).sum()) / n, 1)
            st["pct_radar_cal"] = round(100.0 * float((src == engine.SRC_RAD_CAL).sum()) / n, 1)
            st["pct_radar_puro"] = round(100.0 * float((src == engine.SRC_RAD_ONLY).sum()) / n, 1)
            st["modo"] = {"optico+radar": "optico+radar+embedding", "radar": "radar+embedding"}.get(st.get("modo"),
                                                                                                   st.get("modo"))
        if self.mask is not None:
            st["pct_sem_classe"] = round(100.0 * float(((src == engine.SRC_NONE) & self.mask).sum()) / n, 1)
        st["ordem_fontes"] = "optico > reserva > radar > embedding"
        if self.ancora_sem_minimo:
            st["ancora_sem_minimo"] = True
        if self.ancora_usada:
            st["ancora_escolhida"] = self.ancora_usada
        if self.ancora_data_ausente:
            st["ancora_escolhida_ausente"] = self.ancora_data
        st["imagens_usadas"] = list(self.usadas)
        st["imagens_fora"] = list(self.fora) + [
            {"imagem": r, "motivo": "retirada por queda de NDVI"} for r in self.retiradas]
        return res


def _prior_radar_primeiro(original, ordem):
    def stage_prior(emb, pk, rc, pr, extra, pred, opt_sc, opt_ok, mask, opt_frac, n_opt, mcp, er2, ek, eg, rk, r2, prho,
                    stats, avisos):
        args = (opt_sc, opt_ok, mask, opt_frac, n_opt, mcp, er2, ek, eg, rk, r2, prho)
        if emb is None:
            return original(None, pk, rc, pr, extra, pred, *args, stats, avisos)
        # 1) radar sozinho; 2) embedding sozinho (radar zerado); o embedding só entra onde o radar não chega
        rad_sc, rad_ok = original(None, pk, rc, pr, extra, pred, *args, stats, avisos)
        nan = np.full(np.shape(pk), np.nan, np.float32)
        st_e, av_e = {}, []
        emb_sc, emb_ok = original(emb, nan, nan, nan, None, None, *args, st_e, av_e)
        usa_emb = st_e.get("radar_origem") == "embedding"
        for k, v in st_e.items():
            if k.startswith("emb_"):
                stats[k] = v
        avisos.extend(a for a in av_e if a.startswith("embedding"))
        if not usa_emb:
            return rad_sc, rad_ok
        falta = np.asarray(mask, bool) & ~np.asarray(rad_ok, bool) & np.isfinite(emb_sc)
        ordem.n_tot = int(np.asarray(mask).sum())
        if not rad_ok.any():                          # só embedding: como na 1.3.6
            stats["radar_origem"] = "embedding"
            return emb_sc, np.isfinite(emb_sc) & mask
        comb = np.where(falta, emb_sc, rad_sc).astype(np.float32)
        ordem.emb_so = falta
        return comb, np.isfinite(comb) & mask
    return stage_prior


def escolher_ancora(cenas, mask, w_ndmi, minimo):
    """Âncora = a imagem mais recente com 'minimo'% ou mais do talhão limpo, preferindo Sentinel-2 (o Landsat só tem
    NDMI); sem Sentinel-2 que chegue, vale a mais recente de qualquer sensor. Se nenhuma chega, a mais limpa
    (desempate: a mais recente). Devolve (índice, sem_minimo)."""
    n = max(int(np.asarray(mask).sum()), 1)
    fr = []
    for i, c in enumerate(cenas):
        v = np.asarray(c["valid"], bool) & np.asarray(mask, bool)
        _, ok = engine.optical_score(c["ndre"], c["ndmi"], v, w_ndmi)
        fr.append((100.0 * int(ok.sum()) / n, c["day"], i))
    boas = [x for x in fr if x[0] >= minimo]
    if boas:
        s2 = [x for x in boas if "Landsat" not in str(cenas[x[2]].get("label", ""))]   # Sentinel-2 tem NDRE e NDMI
        return max(s2 or boas, key=lambda x: (x[1], -x[2]))[2], False
    return max(fr, key=lambda x: (x[0], x[1]))[2], True


def ancora_por_data(cenas, data):
    """Índice da imagem cuja data (início do rótulo, AAAA-MM-DD) é `data`; None se não houver."""
    if not data:
        return None
    for i, c in enumerate(cenas):
        if str(c.get("date") or str(c.get("label", ""))[:10]) == data:
            return i
    return None


def compor_indices(cenas, usados, ref_day, tau):
    """NDRE e NDMI das imagens usadas no mapa: média com o mesmo peso do mapa, exp(-|dias até a referência|/tau),
    só onde cada imagem está limpa. Pixel que nenhuma enxerga fica NaN. (O NDRE do Landsat não existe.)"""
    out = {}
    for nome in ("ndre", "ndmi"):
        num = den = None
        for i in usados:
            if not 0 <= i < len(cenas):
                continue
            c = cenas[i]
            a = np.asarray(c[nome], np.float64)
            v = np.asarray(c["valid"], bool) & np.isfinite(a)
            w = np.where(v, float(np.exp(-abs(c["day"] - ref_day) / float(tau))), 0.0)
            if num is None:
                num, den = np.zeros(a.shape), np.zeros(a.shape)
            num += np.where(v, a, 0.0) * w
            den += w
        out[nome] = (np.where(den > 0, num / np.maximum(den, 1e-12), np.nan).astype(np.float32)
                     if num is not None else None)
    return out


def _remapear(comp, idx):
    """Índices da sublista de cenas voltam a ser os da lista completa."""
    ar = np.array(idx, np.int16)
    dom = np.asarray(comp["dom"])
    comp = dict(comp)
    comp["dom"] = np.where(dom >= 0, ar[np.clip(dom, 0, len(idx) - 1)], -1).astype(np.int16)
    comp["used"] = [dict(u, idx=idx[u["idx"]]) for u in comp["used"]]
    comp["anchor"] = idx[comp["anchor"]] if comp.get("anchor") is not None else None
    return comp


def _com_reserva(orig, fim_dia, scs, ref_day, mask, *rest, **k):
    """Regra nova: a janela é composta sozinha; a reserva (cenas depois de fim_dia) só entra nos pixels que a janela
    não viu, calibrada contra a janela, e nunca vira âncora. Sem fim_dia ou sem cenas de reserva, é o motor puro."""
    idx_r = [i for i, s in enumerate(scs) if fim_dia is not None and s["day"] > fim_dia]
    if not idx_r:
        return _sem_ultimo(orig(scs, ref_day, mask, *rest, **k))
    idx_w = [i for i in range(len(scs)) if i not in idx_r]
    skip = k.pop("skip", None)

    def sub(idx):
        kk = dict(k)
        if skip is not None and skip in idx:
            kk["skip"] = idx.index(skip)
        if kk.get("anchor") is not None:
            if kk["anchor"] in idx:
                kk["anchor"] = idx.index(kk["anchor"])
            else:
                kk.pop("anchor")
        return _remapear(_sem_ultimo(orig([scs[i] for i in idx], ref_day, mask, *rest, **kk)), idx)
    cr = sub(idx_r)
    if not idx_w:
        return cr
    cw = sub(idx_w)
    ok_w, ok_r = np.asarray(cw["ok"], bool), np.asarray(cr["ok"], bool)
    falta = np.asarray(mask, bool) & ~ok_w & ok_r
    sr = np.asarray(cr["score"], np.float32)
    ov = ok_w & ok_r
    if int(ov.sum()) >= 30 and np.isfinite(sr[ov]).any():
        cal = np.full(sr.shape, np.nan, np.float32)
        cal[ok_r] = engine._quantile_map(sr[ok_r], sr[ov], np.asarray(cw["score"])[ov])
    else:
        cal = sr
    out = dict(cw)
    out["score"] = np.where(falta, cal, cw["score"]).astype(np.float32)
    out["ok"] = ok_w | falta
    out["age"] = np.where(falta, cr["age"], cw["age"]).astype(np.float32)
    out["fraca"] = np.asarray(cw["fraca"], bool) | (falta & np.asarray(cr["fraca"], bool))
    out["dom"] = np.where(falta, cr["dom"], cw["dom"]).astype(np.int16)
    out["used"] = list(cw["used"]) + list(cr["used"])
    out["descartadas"] = list(cw["descartadas"]) + list(cr["descartadas"])
    out["discordantes"] = list(cw["discordantes"]) + list(cr["discordantes"])
    out["ultimo"] = np.zeros_like(falta)
    return out


def datas_antes(cenas, inicio):
    """Datas (ISO) de cenas anteriores ao início da janela: a busca olha alguns dias antes, e no ciclo curto isso
    chegaria antes da emergência."""
    return {c["date"] for c in cenas if c.get("date") and c["date"] < inicio}


@contextlib.contextmanager
def regra_nova(ativa=True):
    """Regra das zonas da parte 3B-1: imagem discordante fora (sem último recurso) e radar antes do embedding."""
    ordem = OrdemFontes(ativa)
    if not ativa:
        yield ordem
        return
    orig_prior, orig_serie = engine._stage_prior, engine.serie_composite
    engine._stage_prior = _prior_radar_primeiro(orig_prior, ordem)

    def serie(*a, **k):
        if (ordem.min_ancora is not None or ordem.ancora_data) and k.get("skip") is None and k.get("anchor") is None and len(a[0]):
            w_ndmi = a[5] if len(a) > 5 else k.get("w_ndmi", 0.5)
            escolhida = ancora_por_data(a[0], ordem.ancora_data)
            if escolhida is not None:                  # âncora escolhida pelo usuário
                k["anchor"], ordem.ancora_usada = escolhida, ordem.ancora_data
                n = max(int(np.asarray(a[2]).sum()), 1)
                v = np.asarray(a[0][escolhida]["valid"], bool) & np.asarray(a[2], bool)
                _, ok = engine.optical_score(a[0][escolhida]["ndre"], a[0][escolhida]["ndmi"], v, w_ndmi)
                ordem.ancora_sem_minimo = ordem.min_ancora is not None and 100.0 * int(ok.sum()) / n < ordem.min_ancora
            else:
                ordem.ancora_data_ausente = bool(ordem.ancora_data)
                if ordem.min_ancora is not None:
                    k["anchor"], sem = escolher_ancora(a[0], a[2], w_ndmi, ordem.min_ancora)
                    ordem.ancora_sem_minimo = sem
        comp = _com_reserva(orig_serie, ordem.fim_dia, *a, **k)
        if k.get("skip") is None:   # a validação do motor chama de novo, sem a âncora: não conta
            ordem.anotar_composicao(a[2], comp)
            tau = k.get("tau", a[3] if len(a) > 3 else 7.0)
            ordem.compostos = compor_indices(a[0], [u["idx"] for u in comp["used"]], a[1], tau)
        return comp
    engine.serie_composite = serie
    try:
        yield ordem
    finally:
        engine._stage_prior, engine.serie_composite = orig_prior, orig_serie


def filtrar_cenas(cenas, fora, ref_idx):
    """Tira da série as cenas das datas em 'fora' (inclui Landsat da mesma data). Devolve
    (cenas que ficam, novo índice da referência ou None, rótulos retirados)."""
    fora = set(fora or ())
    if not fora:
        return cenas, ref_idx, []
    novas, retiradas, novo_ri = [], [], None
    for i, c in enumerate(cenas):
        if c.get("date") in fora:
            retiradas.append(c.get("label") or c.get("date"))
            continue
        if i == ref_idx:
            novo_ri = len(novas)
        novas.append(c)
    return novas, novo_ri, retiradas
