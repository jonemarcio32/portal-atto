# -*- coding: utf-8 -*-
"""Parte 3B-2: número do painel por composição de imagens.

Quando nenhuma imagem sozinha mostra 90% do talhão, o painel combina imagens pixel a pixel:
- a primeira da lista é a âncora (a mais perto do limite normal); as outras entram na ordem dada, e a soma das áreas
  vistas para assim que chega a 90%;
- imagem que não concorda com a composição (correlação de postos abaixo de 0,35, o mesmo tipo de teste das zonas) fica
  fora, e a que não tem pixels em comum suficientes para o teste também (2% do talhão, piso 30, teto 200);
- os valores são ajustados entre imagens pela diferença das medianas nos pixels em comum (adaptação minha: o método
  final deve ser escolhido pela comparação das emendas);
- cada pixel vale a mediana com peso: exp(-dias até o limite normal ÷ constante) vezes um peso que cai a zero nos
  6 pixels junto à nuvem. Constante padrão 14 dias; com comparar_tau também sai 7 e 21.
Só numpy. As imagens chegam como matrizes (o download no Earth Engine fica em gee.py)."""
import base64
import datetime as dt
import io
import json
import zlib

import numpy as np


TAUS_COMPARACAO = (7.0, 14.0, 21.0)
MIN_CALIBRAR = 30


def _postos(x, ok):
    """Posto percentual em [0, 1] dentro de ok (empates = posto médio); NaN fora."""
    out = np.full(x.shape, np.nan, np.float32)
    v = x[ok]
    if v.size == 0:
        return out
    if v.size == 1:
        out[ok] = 0.5
        return out
    _, inv, cnt = np.unique(v, return_inverse=True, return_counts=True)
    ini = np.cumsum(cnt) - cnt
    out[ok] = ((ini + (cnt - 1) / 2.0)[inv] / (v.size - 1)).astype(np.float32)
    return out


def _spearman(a, b):
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 30:
        return float("nan")
    ra, rb = _postos(a, ok)[ok], _postos(b, ok)[ok]
    if np.std(ra) == 0 or np.std(rb) == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def _escore(ndre, ndmi, valido):
    """Escore de senescência em [0,1], como o das zonas: média dos postos de -NDMI e -NDRE entre os pixels válidos."""
    ok = valido & np.isfinite(ndre) & np.isfinite(ndmi)
    sc = 0.5 * _postos(-ndmi, ok) + 0.5 * _postos(-ndre, ok)
    sc[~ok] = np.nan
    return sc, ok


def _dist(fonte, cap):
    """Distância (xadrez, em pixels) ao pixel True mais próximo, limitada a cap + 1."""
    d = np.full(fonte.shape, float(cap + 1), np.float32)
    cur = np.asarray(fonte, bool).copy()
    d[cur] = 0.0
    for k in range(1, int(cap) + 1):
        c = cur.copy()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy or dx:
                    c |= np.roll(np.roll(cur, dy, 0), dx, 1) & _sem_volta(cur.shape, dy, dx)
        d[c & ~cur] = float(k)
        cur = c
    return d


def _sem_volta(forma, dy, dx):
    """Máscara que impede o np.roll de dar a volta pela borda da matriz."""
    m = np.ones(forma, bool)
    if dy > 0:
        m[:dy] = False
    elif dy < 0:
        m[dy:] = False
    if dx > 0:
        m[:, :dx] = False
    elif dx < 0:
        m[:, dx:] = False
    return m


def _data(d):
    return dt.date.fromisoformat(d) if isinstance(d, str) else d


def peso_data(data, ref, tau):
    """Peso pela distância em dias até o limite normal, antes ou depois."""
    return float(np.exp(-abs((_data(data) - _data(ref)).days) / float(tau)))


def peso_borda(valido, feather=6):
    """0 no pixel ruim, cresce até 1 a partir de feather pixels de distância dele."""
    d = _dist(~np.asarray(valido, bool), int(feather))
    return np.clip(d / float(feather + 1), 0.0, 1.0).astype(np.float64)


def mediana_ponderada(valores, pesos):
    """Mediana com peso ao longo do eixo 0. NaN onde nenhum peso. No empate exato de meio, média dos dois vizinhos."""
    v = np.asarray(valores, np.float64)
    w = np.asarray(pesos, np.float64)
    w = np.where(np.isfinite(v) & np.isfinite(w) & (w > 0), w, 0.0)
    ordem = np.argsort(np.where(w > 0, v, np.inf), axis=0, kind="stable")
    vs = np.take_along_axis(v, ordem, 0)
    ws = np.take_along_axis(w, ordem, 0)
    cum = np.cumsum(ws, axis=0)
    total = cum[-1]
    meio = total / 2.0
    idx = np.argmax(cum >= meio - 1e-12, axis=0)
    pos = idx[None]
    sel = np.take_along_axis(vs, pos, 0)[0]
    cum_sel = np.take_along_axis(cum, pos, 0)[0]
    prox = np.minimum(idx + 1, v.shape[0] - 1)[None]
    viz = np.take_along_axis(vs, prox, 0)[0]
    w_viz = np.take_along_axis(ws, prox, 0)[0]
    empate = (np.abs(cum_sel - meio) < 1e-9) & (w_viz > 0)
    saida = np.where(empate, (sel + viz) / 2.0, sel)
    return np.where(total > 0, saida, np.nan)


def _estatisticas(ndre, ndmi, mask):
    n_mask = max(int(mask.sum()), 1)
    ok = mask & np.isfinite(ndre) & np.isfinite(ndmi)
    s = {"n_pix": int(ok.sum()), "pct_obs": round(min(100.0, 100.0 * ok.sum() / n_mask), 1)}
    for nome, a in (("ndre", ndre), ("ndmi", ndmi)):
        x = a[ok]
        if x.size:
            p10, med, p90 = (float(np.percentile(x, q)) for q in (10, 50, 90))
            s.update({"p10_" + nome: round(p10, 4), "med_" + nome: round(med, 4), "p90_" + nome: round(p90, 4),
                      "amp_" + nome: round(p90 - p10, 4)})
    return s


def _combinar(itens, mask, ref, tau, feather):
    """itens: [{'data','ndre','ndmi','valido'}] já calibrados. Mediana com peso, por pixel."""
    pesos = []
    for it in itens:
        v = it["valido"]
        pesos.append(peso_data(it["data"], ref, tau) * peso_borda(v | ~mask, feather) * v)
    w = np.stack(pesos)
    return (mediana_ponderada(np.stack([it["ndre"] for it in itens]), w),
            mediana_ponderada(np.stack([it["ndmi"] for it in itens]), w))


def _calibrar(img, alvo_ndre, alvo_ndmi, mask):
    """Soma a diferença das medianas nos pixels em comum com a composição até agora. Devolve (ndre, ndmi, ajuste)."""
    comum = img["valido"] & mask & np.isfinite(alvo_ndre) & np.isfinite(alvo_ndmi)
    if int(comum.sum()) < MIN_CALIBRAR:
        return img["ndre"], img["ndmi"], {"ndre": None, "ndmi": None}
    aj = {"ndre": float(np.median(alvo_ndre[comum]) - np.median(img["ndre"][comum])),
          "ndmi": float(np.median(alvo_ndmi[comum]) - np.median(img["ndmi"][comum]))}
    return img["ndre"] + aj["ndre"], img["ndmi"] + aj["ndmi"], {k: round(x, 4) for k, x in aj.items()}


def compor(imagens, mask, ref, p, minimo=None):
    """imagens: na ordem em que devem entrar (a primeira é a âncora). ref: limite normal (data). Devolve dict com
    ok, cobertura (%), usadas, descartadas, nao_testadas, motivo, stats e tau; comp_ndre / comp_ndmi são as matrizes."""
    mask = np.asarray(mask, bool)
    minimo = float(p.get("min_numero", 90.0) if minimo is None else minimo)
    feather = int(p.get("borda_px", 6))
    rmin = float(p.get("concordancia_min", 0.35))
    tau0 = float(p.get("tau_zonas", 14.0))
    n_mask = max(int(mask.sum()), 1)
    min_ov = min(200, max(30, int(0.02 * n_mask)))
    aceitas, usadas, descartadas, scores = [], [], [], []
    comp_ndre = comp_ndmi = None
    cobertura = 0.0
    nao_testadas = []
    for pos, im in enumerate(imagens):
        if cobertura >= minimo:
            nao_testadas.append(im["data"])
            continue
        v = np.asarray(im["valido"], bool) & mask & np.isfinite(im["ndre"]) & np.isfinite(im["ndmi"])
        item = {"data": im["data"], "ndre": np.asarray(im["ndre"], np.float64), "ndmi": np.asarray(im["ndmi"], np.float64),
                "valido": v}
        if int(v.sum()) < MIN_CALIBRAR:
            descartadas.append({"data": im["data"], "motivo": "poucos pixels válidos (%d)" % int(v.sum()),
                                "rho": None, "pixels_comuns": 0})
            continue
        sc, ok = _escore(item["ndre"], item["ndmi"], v)
        rho_ref, melhor = None, None
        if aceitas:
            rhos, sem_comum = [], True
            for j, (sj, okj) in enumerate(scores):
                both = ok & okj
                if int(both.sum()) < min_ov:
                    continue
                sem_comum = False
                r = _spearman(sc[both], sj[both])
                rhos.append(r)
                if np.isfinite(r) and r >= rmin and (rho_ref is None or r > rho_ref):
                    rho_ref, melhor = r, (aceitas[j]["data"], int(both.sum()))
            if rho_ref is None:
                validos = [r for r in rhos if np.isfinite(r)]
                rr = max(validos) if validos else None
                if sem_comum:
                    motivo = "sem pixels em comum suficientes para comparar (mínimo %d)" % min_ov
                elif rr is None:
                    motivo = "concordância não conclusiva (pouca variação nos pixels em comum)"
                else:
                    motivo = "discorda da composição (correlação %.2f, mínimo %.2f)" % (rr, rmin)
                descartadas.append({"data": im["data"], "motivo": motivo,
                                    "rho": None if rr is None else round(float(rr), 3), "pixels_comuns": 0})
                continue
            nd, nm, aj = _calibrar(item, comp_ndre, comp_ndmi, mask)
            item = dict(item, ndre=nd, ndmi=nm)
        else:
            aj = {"ndre": None, "ndmi": None}
        aceitas.append(item)
        scores.append((sc, ok))
        usadas.append({"data": im["data"], "peso": round(peso_data(im["data"], ref, tau0), 3),
                       "cobertura": round(100.0 * int(v.sum()) / n_mask, 1),
                       "rho": None if rho_ref is None else round(float(rho_ref), 3),
                       "pixels_comuns": 0 if melhor is None else melhor[1], "ajuste": aj})
        comp_ndre, comp_ndmi = _combinar(aceitas, mask, ref, tau0, feather)
        cobertura = round(100.0 * int((mask & np.isfinite(comp_ndre) & np.isfinite(comp_ndmi)).sum()) / n_mask, 1)
    res = {"ok": cobertura >= minimo and bool(aceitas), "cobertura": cobertura, "usadas": usadas,
           "descartadas": descartadas, "nao_testadas": nao_testadas, "minimo": minimo, "motivo": None,
           "stats": None, "tau": {}, "comp_ndre": comp_ndre, "comp_ndmi": comp_ndmi}
    if not res["ok"]:
        res["motivo"] = "cobertura combinada de %g%% fica abaixo do mínimo de %g%%" % (cobertura, minimo)
        return res
    res["stats"] = _estatisticas(comp_ndre, comp_ndmi, mask)
    taus = {tau0} | (set(TAUS_COMPARACAO) if p.get("comparar_tau") else set())
    for t in sorted(taus):
        if t == tau0:
            res["tau"][t] = {"amp_ndre": res["stats"].get("amp_ndre"), "amp_ndmi": res["stats"].get("amp_ndmi")}
            continue
        a, b = _combinar(aceitas, mask, ref, t, feather)
        s = _estatisticas(a, b, mask)
        res["tau"][t] = {"amp_ndre": s.get("amp_ndre"), "amp_ndmi": s.get("amp_ndmi")}
    return res


def resumo(r):
    """O que fica salvo e vai para a tela: sem as matrizes."""
    s = {k: r[k] for k in ("ok", "cobertura", "usadas", "descartadas", "nao_testadas", "minimo", "motivo", "stats")}
    s["tau"] = {str(int(k)): v for k, v in (r.get("tau") or {}).items()}
    return s


def codificar(imagens, mask):
    """Texto compacto (zlib + base64) com a máscara e as imagens; índices em meia precisão (erro < 0,002)."""
    mask = np.asarray(mask, bool)
    buf = io.BytesIO()
    d = {"mask": np.packbits(mask), "forma": np.array(mask.shape)}
    meta = []
    for i, im in enumerate(imagens):
        v = np.asarray(im["valido"], bool)
        d["ndre%d" % i] = np.where(v, im["ndre"], np.nan).astype(np.float16)
        d["ndmi%d" % i] = np.where(v, im["ndmi"], np.nan).astype(np.float16)
        meta.append(im["data"])
    d["meta"] = np.array(json.dumps(meta))
    np.savez_compressed(buf, **d)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def decodificar(texto):
    z = np.load(io.BytesIO(base64.b64decode(texto)), allow_pickle=False)
    forma = tuple(int(x) for x in z["forma"])
    mask = np.unpackbits(z["mask"])[: forma[0] * forma[1]].reshape(forma).astype(bool)
    imagens = []
    for i, data in enumerate(json.loads(str(z["meta"]))):
        a, b = z["ndre%d" % i].astype(np.float64), z["ndmi%d" % i].astype(np.float64)
        imagens.append({"data": data, "ndre": a, "ndmi": b, "valido": np.isfinite(a) & np.isfinite(b)})
    return mask, imagens
