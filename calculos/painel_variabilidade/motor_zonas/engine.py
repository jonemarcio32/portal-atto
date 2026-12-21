# -*- coding: utf-8 -*-
"""
Motor de zonas de maturação (relativo, dentro do talhão).

Só depende de numpy (roda dentro do QGIS sem instalar nada).

Ideia
-----
O objetivo NÃO é prever a data de colheita, e sim ordenar o talhão no espaço:
quais zonas estão mais adiantadas na senescência (menos água / menos clorofila)
e portanto entram em ponto de colheita primeiro.

* Óptico (Sentinel-2): NDMI e NDRE de uma cena de referência. Valores baixos
  = planta mais seca / menos clorofila = mais adiantada.
* Radar (Sentinel-1): RVI normalizado pelo PICO do próprio pixel na safra
  (RVI_recente / RVI_pico). Isso remove a diferença de biomassa entre zonas:
  o que sobra é "quanto o pixel já regrediu desde o auge". Somado à tendência
  recente (queda entre as últimas passagens).
* O radar entra como NORMALIZADOR: onde o óptico não tem pixel limpo, o escore
  de radar é calibrado contra o óptico (mapeamento de quantis feito nos pixels
  em que os dois existem) e preenche a lacuna. Sem nenhum óptico utilizável,
  o talhão é classificado só pelo radar e isso fica sinalizado.
* Tudo é relativo ao talhão: percentis, não valores absolutos.
"""
import numpy as np

SRC_NONE = 0
SRC_OPT = 1        # pixel veio do óptico
SRC_RAD_CAL = 2    # pixel preenchido por radar calibrado contra o óptico
SRC_RAD_ONLY = 3   # radar puro (óptico ausente ou insuficiente para calibrar)
SRC_OPT_FILL = 4   # óptico de OUTRA data, calibrado contra a cena principal
SRC_RGB_CAL = 6    # índice RGB (preliminar) calibrado contra o óptico tratado
SRC_RGB = 7        # índice RGB (preliminar) puro: não havia nenhuma referência tratada
SRC_EMB = 5        # preenchido pelo prior de embedding (Google), calibrado contra o óptico

CLASS_NODATA = 0


# ----------------------------------------------------------------------------
# utilitários numéricos
# ----------------------------------------------------------------------------
def erode_mask(mask, px):
    """Tira px pixels da borda do talhão (pixels de borda misturam solo, estrada e vizinho)."""
    m = np.asarray(mask, bool)
    for _ in range(int(px)):
        p = np.pad(m, 1, constant_values=False)
        m = m & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return m


def talhao_stats(ndre, ndmi, valid, mask, ndvi=None):
    """Nível absoluto e dispersão interna dos índices na cena principal (pixels válidos).
    Servem para comparar talhões entre si (o mapa de zonas é só relativo) e para saber se o
    talhão é homogêneo (dispersão P90-P10 pequena = zonas pouco significativas)."""
    ok = np.asarray(valid, bool) & np.asarray(mask, bool)
    out = {}
    pares = [("ndmi", ndmi), ("ndre", ndre)]
    if ndvi is not None:
        pares.append(("ndvi", ndvi))       # informativo, nos mesmos pixels
    for name, a in pares:
        v = np.asarray(a)[ok & np.isfinite(a)]
        if v.size >= 30:
            out[name + "_med_talhao"] = round(float(np.median(v)), 3)
            out["spread_" + name] = round(float(np.percentile(v, 90) - np.percentile(v, 10)), 3)
    return out


def dilate_mask(mask, px):
    m = np.asarray(mask, bool)
    for _ in range(int(px)):
        p = np.pad(m, 1, constant_values=False)
        m = m | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
    return m


def thin_outliers(score, ok, hi=0.95, min_width=5):
    """Feições ESTREITAS no extremo 'mais adiantado' (estrada, trilha, carreador, linha de
    pivô): vegetação seca em mancha larga é preservada; o que some numa abertura morfológica de
    ~min_width pixels (50 m) é descartado. Devolve máscara (já alargada em 1 px)."""
    ok = np.asarray(ok, bool)
    ext = ok & (np.nan_to_num(score, nan=0.0) >= hi)
    r = max(int(min_width) // 2, 1)
    opened = dilate_mask(erode_mask(ext, r), r)
    thin = ext & ~opened
    # linha de verdade tem vizinhos na própria linha; ruído isolado do extremo não: exige >= 2
    p = np.pad(thin, 1, constant_values=False)
    nb = sum(p[1 + dy:p.shape[0] - 1 + dy, 1 + dx:p.shape[1] - 1 + dx].astype(np.uint8)
             for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0))
    thin &= nb >= 2
    return dilate_mask(thin, 1) & ok


def extend_to_edge(res, mask, px):
    """Devolve a faixa de borda ao resultado: cada pixel de borda herda classe, escore e fonte do
    vizinho classificado mais próximo (para o polígono cobrir o talhão inteiro)."""
    cls, M, src = res["cls"].copy(), res["M"].copy(), res["src"].copy()
    todo = np.asarray(mask, bool) & (cls == 0)
    for _ in range(int(px) + 1):
        if not todo.any():
            break
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            sh = np.roll(np.roll(cls, dy, 0), dx, 1)
            shM = np.roll(np.roll(M, dy, 0), dx, 1)
            shS = np.roll(np.roll(src, dy, 0), dx, 1)
            take = todo & (cls == 0) & (sh > 0)
            cls[take], M[take], src[take] = sh[take], shM[take], shS[take]
        todo = np.asarray(mask, bool) & (cls == 0)
    out = dict(res)
    out.update(cls=cls, M=M, src=src)
    return out


def rank01(x, mask):
    """Posto percentual em [0, 1] de x dentro de `mask` (empates = posto médio).
    Retorna float32 com NaN fora da máscara."""
    out = np.full(x.shape, np.nan, dtype=np.float32)
    v = x[mask]
    n = v.size
    if n == 0:
        return out
    if n == 1:
        out[mask] = 0.5
        return out
    _, inv, cnt = np.unique(v, return_inverse=True, return_counts=True)
    cum = np.cumsum(cnt) - cnt
    avg = cum + (cnt - 1) / 2.0
    out[mask] = (avg[inv] / (n - 1)).astype(np.float32)
    return out


def box_nanmean(a, k):
    """Média em janela k x k ignorando NaN (integral image). k ímpar."""
    if k is None or k <= 1:
        return a.astype(np.float32, copy=True)
    r = k // 2
    finite = np.isfinite(a)
    v = np.where(finite, a, 0.0).astype(np.float64)
    c = finite.astype(np.float64)

    def _sum(z):
        zp = np.pad(z, ((r + 1, r), (r + 1, r)), mode="constant")
        ii = zp.cumsum(0).cumsum(1)
        h, w = z.shape
        return (ii[k:k + h, k:k + w] - ii[0:h, k:k + w]
                - ii[k:k + h, 0:w] + ii[0:h, 0:w])

    s = _sum(v)
    n = _sum(c)
    with np.errstate(invalid="ignore", divide="ignore"):
        m = s / n
    m[n < 0.5] = np.nan
    return m.astype(np.float32)


def spearman(a, b):
    """Correlação de postos entre dois vetores finitos (sem scipy)."""
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 30:
        return np.nan
    ra = rank01(a, ok)[ok]
    rb = rank01(b, ok)[ok]
    if np.std(ra) == 0 or np.std(rb) == 0:
        return np.nan
    return float(np.corrcoef(ra, rb)[0, 1])


def majority_filter(cls, mask, ncls, k=5):
    """Filtro de maioria k x k (remove manchas de 1-2 pixels). 0 = nodata."""
    if k is None or k <= 1:
        return cls
    best = np.zeros(cls.shape, dtype=np.float32)
    out = np.zeros(cls.shape, dtype=cls.dtype)
    for c in range(1, ncls + 1):
        score = box_nanmean(np.where(cls == c, 1.0, 0.0).astype(np.float32), k)
        better = score > best
        out[better] = c
        best[better] = score[better]
    out[~mask] = CLASS_NODATA
    # onde nada ganhou (borda minúscula), mantém o original
    keep = (out == 0) & mask
    out[keep] = cls[keep]
    return out


# ----------------------------------------------------------------------------
# escores
# ----------------------------------------------------------------------------
def optical_score(ndre, ndmi, valid, w_ndmi=0.5):
    """Escore de senescência óptica em [0,1] (maior = mais adiantado).
    Média ponderada dos postos de (-NDMI) e (-NDRE) entre os pixels válidos.
    Cena sem NDRE (Landsat não tem borda do vermelho): usa só o NDMI."""
    valid = np.asarray(valid, bool)
    has_ndre = bool(valid.any() and np.isfinite(ndre[valid]).any())
    if has_ndre:
        ok = valid & np.isfinite(ndre) & np.isfinite(ndmi)
        sc = None
    else:
        ok = valid & np.isfinite(ndmi)
        sc = rank01(-ndmi, ok)
    if sc is None:
        r_ndmi = rank01(-ndmi, ok)
        r_ndre = rank01(-ndre, ok)
        w = float(min(max(w_ndmi, 0.0), 1.0))
        sc = w * r_ndmi + (1.0 - w) * r_ndre
    sc = np.array(sc, dtype=np.float32)
    sc[~ok] = np.nan
    return sc, ok


def radar_score(rvi_peak, rvi_recent, rvi_prior, mask, w_loss=0.7, speckle_k=3):
    """Escore de senescência por radar (maior = mais adiantado), NÃO em [0,1].

    loss    = 1 - RVI_recente / RVI_pico      (quanto já regrediu do auge)
    decline = (RVI_anterior - RVI_recente) / RVI_pico   (queda recente)
    """
    with np.errstate(invalid="ignore", divide="ignore"):
        peak_ok = np.isfinite(rvi_peak) & (rvi_peak > 1e-6) & mask
        loss = 1.0 - rvi_recent / rvi_peak
        decline = (rvi_prior - rvi_recent) / rvi_peak
    loss = np.where(peak_ok, np.clip(loss, -0.5, 1.0), np.nan)
    decline = np.where(peak_ok, np.clip(decline, -0.5, 1.0), np.nan)
    w_loss = float(min(max(w_loss, 0.0), 1.0))
    sc = w_loss * loss + (1.0 - w_loss) * decline
    # speckle: suavização espacial curta
    sc = box_nanmean(sc.astype(np.float32), speckle_k)
    sc[~mask] = np.nan
    return sc


def radar_reliability(rvi_recent, rvi_prior, mask, k=9):
    """Reprodutibilidade espacial do radar entre cenas independentes.

    Compara o padrão espacial das passagens recentes com o das anteriores (ruído de speckle
    é diferente a cada data; só estrutura real se repete), após agregar k x k pixels
    (k=9 -> 90 m). Devolve (rho, motivo): rho = nan se não dá para medir; motivo explica."""
    a = np.where(mask, rvi_recent, np.nan)
    b = np.where(mask, rvi_prior, np.nan)
    both = np.isfinite(a) & np.isfinite(b)
    if both.sum() < 30:
        return np.nan, "poucos pixels"
    if float(np.nanmax(np.abs(a[both] - b[both]))) < 1e-9:
        return np.nan, "sem passagens independentes (anterior = recente)"
    return spearman(box_nanmean(a, k), box_nanmean(b, k)), ""


def _block_mean(a, ok, b, min_cover=0.8):
    """Média por blocos b x b (não sobrepostos) só sobre pixels ok; NaN se cobertura < min_cover."""
    H, W = a.shape
    nr, nc = H // b, W // b
    if nr == 0 or nc == 0:
        return np.full((0, 0), np.nan)
    a4 = np.where(ok, a, 0.0)[:nr * b, :nc * b].reshape(nr, b, nc, b).astype(np.float64)
    o4 = ok[:nr * b, :nc * b].reshape(nr, b, nc, b).astype(np.float64)
    n = o4.sum(axis=(1, 3))
    with np.errstate(invalid="ignore", divide="ignore"):
        m = a4.sum(axis=(1, 3)) / n
    m[n < min_cover * b * b] = np.nan
    return m


def radar_proxy_model(feats, target, train_ok, mask, k=9, ridge=1.0, r2_min=0.30,
                      min_blocks=25, group=6, max_folds=6):
    """Radar como PROXY DE BIOMASSA do óptico: prevê o escore óptico a partir do radar.

    O ruído de speckle é tratado agregando (blocos/janela de k pixels = 90 m com k=9) e o
    modelo (regressão ridge com poucas variáveis) é aprendido nos blocos onde o óptico existe.
    Só é usado se a previsão funcionar FORA da amostra: validação cruzada espacial
    (blocos vizinhos ficam juntos no mesmo grupo), R² >= r2_min.

    feats: dict nome -> matriz (RVI/VH/razão VH-VV do radar). target: escore óptico 0..1.
    Devolve dict(ok, r2, rho, n_blocks, features, pred, motivo); pred = previsão por pixel
    (janela k x k) ou None.
    """
    out = {"ok": False, "r2": None, "rho": None, "n_blocks": 0, "features": [],
           "pred": None, "motivo": ""}
    names, cols_b, cols_s = [], [], []
    seen = []
    for n, a in feats.items():
        a = np.where(mask, np.asarray(a, np.float64), np.nan)
        fin = np.isfinite(a)
        if fin.sum() < 30 or np.nanstd(a) < 1e-9:
            continue
        if any(np.array_equal(a[fin], b[fin]) for b in seen if np.array_equal(fin, np.isfinite(b))):
            continue            # variável idêntica a outra (ex.: RVI pico = recente com 1 passagem)
        seen.append(a)
        names.append(n)
        cols_b.append(_block_mean(a, fin, k, 0.8))
        cols_s.append(box_nanmean(a, k))
    if not names:
        out["motivo"] = "sem variáveis de radar utilizáveis"
        return out
    ty = _block_mean(np.asarray(target, np.float64), train_ok & np.isfinite(target), k, 0.8)
    good = np.isfinite(ty)
    for c in cols_b:
        good &= np.isfinite(c)
    nb = int(good.sum())
    out["n_blocks"] = nb
    if nb < min_blocks:
        out["motivo"] = "poucos blocos de %d m com óptico e radar (%d < %d)" % (k * 10, nb, min_blocks)
        return out
    X = np.stack([c[good] for c in cols_b], axis=1)
    y = ty[good]
    rr, cc = np.nonzero(good)
    gid = (rr // group) * 1000 + (cc // group)
    mu, sd = X.mean(0), X.std(0)
    sd[sd < 1e-12] = 1.0

    def fit(Xt, yt):
        Z = (Xt - mu) / sd
        A = Z.T @ Z + ridge * len(yt) / 10.0 * np.eye(Z.shape[1])
        beta = np.linalg.solve(A, Z.T @ (yt - yt.mean()))
        return beta, yt.mean()

    def pred_fn(Xp, beta, b0):
        return ((Xp - mu) / sd) @ beta + b0

    ug = np.unique(gid)
    if len(ug) < 4:
        out["motivo"] = "área pequena demais para validação espacial"
        return out
    nf = min(max_folds, len(ug))
    fold_of = {g: i % nf for i, g in enumerate(ug)}
    fold = np.array([fold_of[g] for g in gid])
    cv = np.full(len(y), np.nan)
    for f in range(nf):
        te = fold == f
        tr = ~te
        if tr.sum() < 10 or te.sum() == 0:
            continue
        beta, b0 = fit(X[tr], y[tr])
        cv[te] = pred_fn(X[te], beta, b0)
    okc = np.isfinite(cv)
    sst = float(((y[okc] - y[okc].mean()) ** 2).sum())
    r2 = 1.0 - float(((y[okc] - cv[okc]) ** 2).sum()) / sst if sst > 0 else np.nan
    rho = spearman(cv[okc], y[okc])
    out.update(r2=None if not np.isfinite(r2) else round(float(r2), 3),
               rho=None if not np.isfinite(rho) else round(float(rho), 3), features=names)
    if not np.isfinite(r2) or r2 < r2_min:
        out["motivo"] = ("o radar não prevê o óptico fora da amostra (R² validação espacial "
                         "= %.2f < %.2f)" % (r2 if np.isfinite(r2) else float("nan"), r2_min))
        return out
    beta, b0 = fit(X, y)
    S = np.stack(cols_s, axis=2)
    okp = np.isfinite(S).all(axis=2) & mask
    pred = np.full(mask.shape, np.nan, np.float32)
    pred[okp] = pred_fn(S[okp], beta, b0).astype(np.float32)
    out.update(ok=True, pred=pred)
    return out


def pooled_model_skill(pred, opt_sc, opt_ok, mask, k=9, rho_min=0.30, min_blocks=25):
    """Habilidade do modelo treinado NESTE talhão: correlação de postos, em blocos de k pixels,
    entre a previsão de radar e o escore óptico limpo. Devolve (ok, rho, n_blocos, motivo)."""
    fin = np.isfinite(pred) & mask
    both = fin & opt_ok & np.isfinite(opt_sc)
    pb = _block_mean(np.asarray(pred, np.float64), both, k, 0.8)
    ob = _block_mean(np.asarray(opt_sc, np.float64), both, k, 0.8)
    good = np.isfinite(pb) & np.isfinite(ob)
    nb = int(good.sum())
    if nb < min_blocks:
        return False, np.nan, nb, "poucos blocos com óptico e previsão (%d < %d)" % (nb, min_blocks)
    rho = spearman(pb[good], ob[good])
    if not np.isfinite(rho) or rho < rho_min:
        return False, rho, nb, ("a previsão não ordena o óptico limpo do talhão (rho=%.2f < %.2f)"
                                % (rho if np.isfinite(rho) else float("nan"), rho_min))
    return True, float(rho), nb, ""


def _shift_or(a, dy, dx):
    out = np.zeros_like(a)
    h, w = a.shape
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = a[ys, xs]
    return out


def dist_cap(src_bool, cap):
    """Distância (xadrez, em pixels) ao pixel True mais próximo, limitada a cap+1 (sem scipy)."""
    d = np.full(src_bool.shape, float(cap + 1), np.float32)
    cur = np.asarray(src_bool, bool).copy()
    d[cur] = 0.0
    for k in range(1, int(cap) + 1):
        grown = cur.copy()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy or dx:
                    grown |= _shift_or(cur, dy, dx)
        new = grown & ~cur
        d[new] = float(k)
        cur = grown
    return d


def _box_sum(a, r):
    """Soma em janela (2r+1)x(2r+1) via imagem integral."""
    r = int(r)
    p = np.pad(a.astype(np.float64), ((r + 1, r), (r + 1, r)))
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k])[:a.shape[0], :a.shape[1]]


def blend_gap_edges(obs_sc, obs_ok, fill_sc, fill_ok, mask, r=6):
    """Remove o degrau entre o escore observado e o escore previsto (radar/embedding).

    O preenchimento já foi calibrado por quantis, mas pode ficar em média acima/abaixo do observado
    junto à fronteira. Mede-se o resíduo (observado - previsto) numa faixa de r px do lado observado,
    suaviza-se e propaga-se para dentro da lacuna com decaimento linear até zero em r px.
    Longe da fronteira o preenchimento fica intacto. Devolve o escore previsto corrigido."""
    gap = fill_ok & ~obs_ok & mask
    out = np.where(fill_ok, fill_sc, np.nan).astype(np.float32)
    if not gap.any() or not (obs_ok & fill_ok).any():
        return out
    d_gap = dist_cap(gap, r)
    band = obs_ok & fill_ok & (d_gap <= r)
    if int(band.sum()) < 10:
        return out
    resid = np.where(band, obs_sc - fill_sc, 0.0)
    num = _box_sum(resid, r)
    den = _box_sum(band.astype(np.float32), r)
    sm = np.where(den > 0, num / np.maximum(den, 1e-9), 0.0)
    d_obs = dist_cap(obs_ok & mask, r)
    decay = np.clip(1.0 - (d_obs - 1.0) / float(r), 0.0, 1.0)
    decay[d_obs > r] = 0.0
    corr = np.where(gap & (den > 0), sm * decay, 0.0)
    out[gap] = (fill_sc[gap] + corr[gap]).astype(np.float32)
    return out


def _has_ndre(sc, mask):
    v = np.asarray(sc["valid"], bool) & mask
    return bool(v.any() and np.isfinite(sc["ndre"][v]).any())


def _pair_scores(sa, sb, mask, w_ndmi):
    """Escores de duas cenas NA MESMA DEFINIÇÃO. Se uma delas não tem NDRE (Landsat), as duas
    usam só o NDMI: comparar um escore NDMI+NDRE com um só-NDMI mistura índices diferentes."""
    if not (_has_ndre(sa, mask) and _has_ndre(sb, mask)):
        w_ndmi = 1.0
    va, oa = optical_score(sa["ndre"], sa["ndmi"], np.asarray(sa["valid"], bool) & mask, w_ndmi)
    vb, ob = optical_score(sb["ndre"], sb["ndmi"], np.asarray(sb["valid"], bool) & mask, w_ndmi)
    return va, oa, vb, ob


def pair_rho(sa, sb, mask, w_ndmi=0.5, min_overlap=100):
    """rho de postos entre duas cenas nos pixels limpos em comum (None se pouca sobreposição)."""
    va, oa, vb, ob = _pair_scores(sa, sb, mask, w_ndmi)
    ov = oa & ob
    if int(ov.sum()) < min_overlap:
        return None
    r = spearman(va[ov], vb[ov])
    return float(r) if np.isfinite(r) else None


def serie_composite(scenes, ref_day, mask, tau=7.0, w_min=0.12, w_ndmi=0.5, min_clear_px=30,
                    skip=None, min_overlap=200, feather_px=6, max_age=35.0, anchor=None, merge_rho=0.35):
    """Escore de senescência por SÉRIE TEMPORAL de cenas ópticas (modo série).

    1. Cada cena vira um escore relativo (posto de -NDMI e -NDRE entre os pixels limpos DELA;
       só NDMI se a cena não tem NDRE).
    2. Âncora = a cena de maior QUALIDADE = fração limpa x exp(-|dias até ref_day| / tau)
       (ref_day = centro do tempo: data da cena principal). Nem "a mais recente" nem "a mais completa".
    3. Concordância: rho de postos entre TODOS os pares de cenas (índice comum dos dois lados:
       NDMI+NDRE se ambas têm NDRE, senão só NDMI), nos pixels limpos em comum. Duas cenas
       "concordam" se rho >= merge_rho. Ficam as cenas CONECTADAS à âncora por uma cadeia de
       concordâncias (direta ou via outra cena aceita). Cena que só concorda com cenas antigas e
       discorda da âncora (ordem do talhão mudou: fase verde x senescência) é DESCARTADA, não
       calibrada: calibrar uma ordem diferente só empurra ruído para o mapa. A decisão não depende
       da ordem de entrada e uma cena ruidosa sozinha não derruba as demais.
    4. As aceitas são calibradas ao composto (mapeamento de quantis nos pixels comuns) e combinadas
       pixel a pixel com peso exp(-dt/tau) x afinamento de borda (o peso cai a zero nos feather_px
       pixels junto à nuvem, sem degraus nas emendas).
    O pixel é pontuado se alguma cena aceita, até max_age dias da referência, o enxerga; peso total
    < w_min = "fraca" (visto só por cenas antigas).

    scenes: [{'day','ndre','ndmi','valid','label'}]; skip = índice a ignorar (validação).
    Devolve dict(score, ok, age, used, descartadas, discordantes, dom, fraca, anchor)."""
    shape = mask.shape
    n_mask = max(int(mask.sum()), 1)
    num = np.zeros(shape, np.float64)
    den = np.zeros(shape, np.float64)          # peso bruto (cobertura)
    denf = np.zeros(shape, np.float64)         # peso afinado (média do escore)
    agew = np.zeros(shape, np.float64)
    wbest = np.zeros(shape, np.float64)
    dom = np.full(shape, -1, np.int16)         # índice da cena de maior peso em cada pixel
    used, dropped, discord, rejected = [], [], [], []
    cand = {}
    for i, s in enumerate(scenes):
        if skip is not None and i == skip:
            continue
        if abs(s["day"] - ref_day) > max_age:
            continue                                         # velha demais: não entra
        v = np.asarray(s["valid"], bool) & mask
        sc, ok = optical_score(s["ndre"], s["ndmi"], v, w_ndmi)
        if int(ok.sum()) < min_clear_px:
            continue
        scn, _ = optical_score(s["ndre"], s["ndmi"], v, 1.0)         # só NDMI (índice comum)
        has = _has_ndre(s, mask)
        q = (int(ok.sum()) / float(n_mask)) * float(np.exp(-abs(s["day"] - ref_day) / float(tau)))
        cand[i] = {"q": q, "sc": sc, "scn": scn, "ok": ok, "ndre": has}
    if not cand:
        return {"score": np.full(shape, np.nan, np.float32), "ok": np.zeros(shape, bool),
                "age": np.full(shape, np.nan, np.float32), "used": [], "descartadas": [],
                "discordantes": [], "dom": dom, "fraca": np.zeros(shape, bool),
                "ultimo": np.zeros(shape, bool), "anchor": None}
    min_ov = min(min_overlap, max(30, int(0.02 * int(mask.sum()))))
    ids = sorted(cand, key=lambda i: (-cand[i]["q"], i))
    if anchor is not None and anchor in cand:
        ids.remove(anchor)
        ids.insert(0, anchor)
    rho = {}                                                 # (i, j) -> rho | None

    def _rho(i, j):
        k = (i, j) if i < j else (j, i)
        if k not in rho:
            a_, b_ = cand[i], cand[j]
            both = a_["ok"] & b_["ok"]
            if int(both.sum()) < min_ov:
                rho[k] = None
            else:
                x, y = (a_["sc"], b_["sc"]) if (a_["ndre"] and b_["ndre"]) else (a_["scn"], b_["scn"])
                r = spearman(x[both], y[both])
                rho[k] = float(r) if np.isfinite(r) else None
        return rho[k]

    # grafo de concordância: busca em largura a partir da âncora (ordem de descoberta = ordem de
    # entrada no composto, e toda cena aceita tem sobreposição suficiente com uma já aceita)
    order, queue = [ids[0]], [ids[0]]
    while queue:
        cur = queue.pop(0)
        for j in ids:
            if j in order:
                continue
            r = _rho(cur, j)
            if r is not None and r >= merge_rho:
                order.append(j)
                queue.append(j)
    for j in ids:
        if j in order:
            continue
        rs = [_rho(j, i) for i in ids if i != j]
        rs = [r for r in rs if r is not None]
        label = scenes[j].get("label", str(j))
        if rs:
            rejected.append(j)
            discord.append("%s (rho=%.2f)" % (label, _rho(j, ids[0]) if _rho(j, ids[0]) is not None
                                              else max(rs)))
        else:
            dropped.append(label)                            # sem sobreposição com nenhuma outra
    for n_, i in enumerate(order):
        s = scenes[i]
        sc, ok = cand[i]["sc"], cand[i]["ok"]
        dt = float(abs(s["day"] - ref_day))
        w = float(np.exp(-dt / float(tau)))
        if n_ == 0:
            cal = sc
        else:
            have = denf > 0
            ref_sc = np.where(have, num / np.where(have, denf, 1.0), np.nan)
            ov = ok & have
            if int(ov.sum()) < 30:
                dropped.append(s.get("label", str(i)))
                continue
            cal = np.full(shape, np.nan, np.float32)
            cal[ok] = _quantile_map(sc[ok], sc[ov], ref_sc[ov]).astype(np.float32)
        if feather_px and feather_px > 0:
            cloud = mask & ~ok
            taper = np.clip(dist_cap(cloud, feather_px) / float(feather_px), 0.0, 1.0) \
                if cloud.any() else np.ones(shape, np.float32)
        else:
            taper = np.ones(shape, np.float32)
        wf = (w * taper[ok]).astype(np.float64)
        num[ok] += wf * cal[ok]
        denf[ok] += wf
        den[ok] += w
        agew[ok] += wf * dt
        better = np.zeros(shape, bool)
        better[ok] = wf > wbest[ok]
        wbest[better] = (w * taper)[better]
        dom[better] = i
        used.append({"label": s.get("label", str(i)), "w": w, "dt": dt, "idx": i})
    okc = (denf > 0) & mask
    fraca = okc & (den < w_min)
    score = np.full(shape, np.nan, np.float32)
    age = np.full(shape, np.nan, np.float32)
    score[okc] = (num[okc] / denf[okc]).astype(np.float32)
    age[okc] = (agew[okc] / denf[okc]).astype(np.float32)
    # ÚLTIMO RECURSO: pixels que NENHUMA cena aceita enxerga mas uma cena descartada por discordar
    # enxerga. Um pixel com ordem menos certa vale mais que um pixel sem classe (em campo, a
    # lacuna vira área sem decisão). Entram por qualidade, marcados em `ultimo` e tratados como
    # "fracos" (embedding/radar com habilidade têm prioridade sobre eles).
    ultimo = np.zeros(shape, bool)
    for j in sorted(rejected, key=lambda i: (-cand[i]["q"], i)):
        sc, ok = cand[j]["sc"], cand[j]["ok"]
        take = ok & mask & ~okc & ~ultimo
        if not take.any():
            continue
        have = okc & ok
        if int(have.sum()) >= 30 and np.isfinite(score[have]).any():
            cal = _quantile_map(sc[ok], sc[have], score[have])
            val = np.full(shape, np.nan, np.float32)
            val[ok] = cal
        else:
            val = sc
        score[take] = val[take]
        age[take] = float(abs(scenes[j]["day"] - ref_day))
        dom[take] = j
        ultimo |= take
    okc = okc | ultimo
    fraca = fraca | ultimo
    return {"score": score, "ok": okc, "age": age, "used": used, "descartadas": dropped,
            "discordantes": discord, "dom": dom, "fraca": fraca, "ultimo": ultimo,
            "anchor": used[0]["idx"] if used else None}


def serie_pair_rhos(scenes, mask, w_ndmi=0.5, min_overlap=100):
    """Correlação de postos entre todas as cenas da série, nos pixels limpos em comum (mesmo índice
    dos dois lados). Mostra se a ordem do talhão é estável no tempo ou se alguma cena destoa."""
    n = len(scenes)
    mat = [[None] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            r = pair_rho(scenes[i], scenes[j], mask, w_ndmi, min_overlap)
            if r is not None:
                mat[i][j] = mat[j][i] = round(r, 2)
    return {"cenas": [s.get("label", "?") for s in scenes], "rho": mat}


def serie_validation(scenes, ref_index, mask, tau=7.0, w_min=0.12, w_ndmi=0.5, feather_px=6):
    """Teste de esconder uma cena (a âncora): monta a série SEM ela e mede, nos pixels em que ela
    está limpa, a correlação de postos com o escore dela. Compara com a melhor cena vizinha isolada.
    Se a cena escondida não tem NDRE, tudo é pontuado só por NDMI (mesmo índice dos dois lados).
    Devolve dict(rho, rho_cena_unica, n_pixels, n_cenas, idade_med)."""
    out = {"rho": None, "rho_cena_unica": None, "n_pixels": 0, "n_cenas": 0, "idade_med": None}
    if ref_index is None or not (0 <= ref_index < len(scenes)):
        return out
    r = scenes[ref_index]
    if not _has_ndre(r, mask):
        w_ndmi = 1.0
    sr, okr = optical_score(r["ndre"], r["ndmi"], np.asarray(r["valid"], bool) & mask, w_ndmi)
    if int(okr.sum()) < 30:
        return out
    comp = serie_composite(scenes, r["day"], mask, tau, w_min, w_ndmi, skip=ref_index,
                           feather_px=feather_px)
    both = comp["ok"] & okr
    out["n_cenas"] = len(comp["used"])
    out["n_pixels"] = int(both.sum())
    rho = spearman(comp["score"][both], sr[both]) if both.any() else np.nan
    if np.isfinite(rho):
        out["rho"] = round(float(rho), 3)
        out["idade_med"] = round(float(np.nanmedian(comp["age"][both])), 1)
    best = None
    for i, s in enumerate(scenes):
        if i == ref_index:
            continue
        va, oa, vb, ob = _pair_scores(r, s, mask, w_ndmi)
        b = oa & ob
        if int(b.sum()) < 0.3 * int(okr.sum()):
            continue
        d = abs(s["day"] - r["day"])
        if best is None or d < best[0]:
            best = (d, spearman(va[b], vb[b]))
    if best is not None and np.isfinite(best[1]):
        out["rho_cena_unica"] = round(float(best[1]), 3)
    return out


def embedding_components(emb, mask, n_pc=6):
    """Reduz as 64 bandas do embedding a poucos componentes principais DENTRO do talhão
    (o que varia entre pixels do mesmo talhão cabe em poucas direções; 64 variáveis sobre poucas
    centenas de blocos seriam sobreajuste). emb: dict banda -> matriz ou array (64,H,W).
    Devolve (dict 'PC1'.. -> matriz, fração de variância explicada)."""
    arrs = list(emb.values()) if isinstance(emb, dict) else list(emb)
    A = np.stack([np.asarray(a, np.float64) for a in arrs], axis=-1)
    ok = np.asarray(mask, bool) & np.isfinite(A).all(axis=-1)
    if int(ok.sum()) < 50:
        return {}, 0.0
    X = A[ok]
    X = X - X.mean(axis=0)
    cov = (X.T @ X) / max(len(X) - 1, 1)
    w, V = np.linalg.eigh(cov)
    order = np.argsort(w)[::-1][:max(1, int(n_pc))]
    w, V = w[order], V[:, order]
    tot = float(np.trace(cov))
    Z = X @ V
    out = {}
    for j in range(Z.shape[1]):
        m = np.full(ok.shape, np.nan, np.float32)
        m[ok] = Z[:, j].astype(np.float32)
        out["PC%d" % (j + 1)] = m
    return out, (float(w.sum()) / tot if tot > 0 else 0.0)


def _quantile_map(src_all, src_ref, dst_ref):
    """Mapeia valores de `src_all` para a distribuição `dst_ref` usando o CDF
    empírico de `src_ref` (mapeamento de quantis)."""
    s = np.sort(src_ref)
    n = s.size
    lo = np.searchsorted(s, src_all, side="left")
    hi = np.searchsorted(s, src_all, side="right")
    q = ((lo + hi) / 2.0) / n
    q = np.clip(q, 0.0, 1.0)
    return np.quantile(dst_ref, q)


# ----------------------------------------------------------------------------
# função principal
# ----------------------------------------------------------------------------
def _stage_series(scs, serie, mask, w_ndmi, feather_px, avisos, stats):
    """Etapa 1 (modo série): monta o escore óptico a partir de várias cenas.
    Devolve dict(opt_sc, opt_ok, weak_ok, weak_sc, fill_mask, serie_used) ou None se nenhuma cena
    tem pixels limpos suficientes."""
    n_tot = int(mask.sum())
    tau, w_min = serie.get("tau", 7.0), serie.get("w_min", 0.12)
    # Centro do tempo = data da cena principal (a melhor observação perto da janela); sem ela, a
    # cena de referência do seletor. NÃO é o fim da janela: a janela costuma ficar dias à frente de
    # toda cena disponível, e medir a idade a partir dela derruba o peso de TODAS as cenas (cena de
    # 17 dias atrás pesa 0,09 < w_min) e marca o talhão inteiro como "visto só por cenas antigas".
    ref_day = serie.get("center_day") or serie["ref_day"]
    comp = serie_composite(scs, ref_day, mask, tau, w_min, w_ndmi, feather_px=feather_px)
    if not comp["ok"].any():
        return None
    anchor = comp["anchor"]
    stats["serie_ref_usada"] = scs[anchor].get("label")
    opt_sc, opt_ok = comp["score"], comp["ok"]
    # Pixels vistos só por cenas antigas (peso < w_min) ficam por último: radar/embedding com
    # habilidade comprovada têm prioridade; sem eles o escore antigo é usado e avisado.
    weak_ok, weak_sc = comp["fraca"].copy(), opt_sc.copy()
    if weak_ok.any():
        opt_ok = opt_ok & ~weak_ok
        opt_sc = np.where(opt_ok, opt_sc, np.nan).astype(np.float32)
    n_ult = int(comp["ultimo"].sum()) if comp.get("ultimo") is not None else 0
    if n_ult:
        avisos.append("%.0f%% do talhão só é visto por cenas descartadas por discordância: entram como "
                      "último recurso (ordem menos certa, melhor que pixel sem classe)"
                      % (100.0 * n_ult / n_tot))
        stats["serie_pct_ultimo_recurso"] = round(100.0 * n_ult / n_tot, 1)
    if comp["discordantes"]:
        avisos.append("cenas descartadas por discordarem da âncora %s (ordem do talhão diferente): %s"
                      % (scs[anchor].get("label"), ", ".join(comp["discordantes"])))
    top = sorted(comp["used"], key=lambda u: -u["w"])
    ages = comp["age"][opt_ok]
    if ages.size:
        stats.update(serie_cenas=len(comp["used"]),
                     serie_idade_med_dias=round(float(np.median(ages)), 1),
                     serie_idade_p90_dias=round(float(np.percentile(ages, 90)), 1))
    n_fraca = int(comp["fraca"].sum())
    stats["serie_pct_fraca"] = round(100.0 * n_fraca / n_tot, 1)
    if n_fraca > 0.10 * n_tot:
        avisos.append("%.0f%% do talhão só é visto por cenas antigas (peso < %.2f): a ordem ali é "
                      "menos confiável" % (100.0 * n_fraca / n_tot, w_min))
    try:
        pr = serie_pair_rhos(scs, mask, w_ndmi)
        vals = [x for row in pr["rho"] for x in row if x is not None]
        if vals:
            stats["serie_rho_pares"] = pr
            stats["serie_rho_pares_med"] = round(float(np.median(vals)), 2)
    except Exception:  # noqa: BLE001
        pass
    try:                                  # a âncora concorda com as demais, índice a índice?
        for nm, wv in (("ndmi", 1.0), ("ndre", 0.0)):
            rr = [pair_rho(scs[anchor], scs[j], mask, wv) for j in range(len(scs))
                  if j != anchor and (nm == "ndmi" or (_has_ndre(scs[anchor], mask)
                                                         and _has_ndre(scs[j], mask)))]
            rr = [x for x in rr if x is not None]
            if rr:
                stats["serie_ref_x_outras_" + nm] = round(float(np.median(rr)), 2)
    except Exception:  # noqa: BLE001
        pass
    v = serie_validation(scs, anchor, mask, tau, w_min, w_ndmi, feather_px=feather_px)
    stats.update(serie_val_rho=v["rho"], serie_val_rho_cena_unica=v["rho_cena_unica"],
                 serie_val_cenas=v["n_cenas"])
    if v["rho"] is not None and v["rho"] < 0.30:
        avisos.append("baixa estabilidade temporal: esconder a cena âncora e reconstruí-la pelas "
                      "vizinhas dá rho=%.2f < 0.30; a ordem das zonas neste talhão é pouco confiável"
                      % v["rho"])
    if len(comp["used"]) == 1 and len(scs) > 1:
        avisos.append("a série ficou reduzida a 1 cena (%s): sem confirmação por outras datas"
                      % scs[anchor].get("label"))
    return {"opt_sc": opt_sc, "opt_ok": opt_ok, "weak_ok": weak_ok, "weak_sc": weak_sc,
            "fill_mask": opt_ok & (comp["dom"] != anchor),
            "serie_used": [u["label"] for u in top if u["idx"] != anchor][:3]}


def _stage_extra_fills(fills, fill_labels, opt_sc, opt_ok, mask, w_ndmi, min_cal_pixels, rho_min,
                       avisos):
    """Etapa 1b (cena única): completa a lacuna da cena principal com cenas de OUTRAS datas,
    calibradas por quantis. Devolve (opt_sc, opt_ok, fill_mask, rótulos usados)."""
    shape = mask.shape
    n_tot = int(mask.sum())
    fill_mask = np.zeros(shape, bool)

    def _lab(i):
        return fill_labels[i] if fill_labels and i < len(fill_labels) else "cena extra %d" % (i + 1)

    cache = {}
    for i, f in enumerate(fills or []):
        cache[i] = optical_score(f["ndre"], f["ndmi"], np.asarray(f["valid"], bool) & mask, w_ndmi)
    pending, used = list(cache), []
    while pending and (mask & ~opt_ok).any():
        gap = mask & ~opt_ok
        best = None
        for i in pending:                       # escolhe a que MAIS cobre a lacuna restante
            fsc, fok = cache[i]
            take = gap & fok
            both_f = opt_ok & fok
            if int(both_f.sum()) < min_cal_pixels or not take.any():
                continue
            if best is None or int(take.sum()) > best[0]:
                best = (int(take.sum()), i, take, both_f)
        if best is None:
            break
        _, i, take, both_f = best
        fsc, fok = cache[i]
        rho_f = spearman(opt_sc[both_f], fsc[both_f])
        full = np.full(shape, np.nan, np.float32)
        full[fok] = _quantile_map(fsc[fok], fsc[both_f], opt_sc[both_f])
        opt_sc = np.where(take, full, opt_sc).astype(np.float32)
        opt_ok = opt_ok | take
        fill_mask |= take
        pending.remove(i)
        used.append(_lab(i))
        avisos.append("%.0f%% do talhão completado com a cena de %s (concordância com o já "
                      "composto rho=%.2f)" % (100.0 * take.sum() / n_tot, _lab(i), rho_f))
        if np.isfinite(rho_f) and rho_f < rho_min:
            avisos.append("completar com %s: baixa concordância (%.2f < %.2f)"
                          % (_lab(i), rho_f, rho_min))
    if (mask & ~opt_ok).any():
        for i in pending:
            avisos.append("cena de preenchimento %s ignorada: poucos pixels limpos em comum "
                          "com o já composto (mín. %d) ou nada novo a cobrir" % (_lab(i), min_cal_pixels))
    return opt_sc, opt_ok, fill_mask, used


def _stage_prior(emb, rvi_peak, rvi_recent, rvi_prior, rad_extra, rad_pred, opt_sc, opt_ok, mask,
                 opt_frac, n_opt, min_cal_pixels, emb_r2_min, emb_k, emb_group, rel_k, r2_min,
                 pred_rho_min, stats, avisos):
    """Etapa 2: prior para a lacuna do óptico. Ordem: embedding Google > modelo de radar treinado
    > ajuste de radar local. Cada um só entra se prevê o óptico FORA DA AMOSTRA (R² >= mínimo).
    Só roda quando há lacuna (óptico < 99.9%). Devolve (rad_sc, rad_ok)."""
    shape = mask.shape
    rad_sc = np.full(shape, np.nan, np.float32)
    n_rad = 0
    emb_ok, emb_pred = False, None
    if emb is not None:
        if n_opt >= min_cal_pixels:
            me = radar_proxy_model(emb, opt_sc, opt_ok, mask, k=emb_k, r2_min=emb_r2_min,
                                   group=emb_group)
            stats.update(emb_r2_cv=me["r2"], emb_rho_cv=me["rho"], emb_blocos=me["n_blocks"])
            emb_ok, emb_pred = bool(me["ok"]), me["pred"]
            if not emb_ok and opt_frac < 0.999:
                avisos.append("embedding descartado: %s" % me["motivo"])
        elif opt_frac < 0.999:
            avisos.append("embedding não avaliado: óptico limpo insuficiente para treinar")
    if not (opt_frac < 0.999 and n_opt > 0):
        return rad_sc, np.zeros(shape, bool)
    mdl = None
    if emb_ok:
        rad_sc = emb_pred
        n_rad = int((np.isfinite(rad_sc) & mask).sum())
        stats["radar_origem"] = "embedding"
        avisos.append("embedding Google como prior: prevê o óptico fora da amostra (R²=%.2f, rho=%s, "
                      "%d blocos de %d m)" % (stats["emb_r2_cv"], stats["emb_rho_cv"],
                                              stats["emb_blocos"], emb_k * 10))
    if n_rad == 0 and rad_pred is not None:
        ok_m, rho_m, nb_m, why_m = pooled_model_skill(rad_pred, opt_sc, opt_ok, mask,
                                                      k=rel_k, rho_min=pred_rho_min)
        stats["radar_modelo_rho"] = None if not np.isfinite(rho_m) else round(float(rho_m), 3)
        stats["radar_modelo_blocos"] = nb_m
        if ok_m:
            rad_sc = np.where(mask, rad_pred, np.nan).astype(np.float32)
            n_rad = int((np.isfinite(rad_sc) & mask).sum())
            stats["radar_origem"] = "modelo_treinado"
            avisos.append("radar: modelo treinado em todos os talhões, concordância com o óptico "
                          "limpo deste talhão rho=%.2f em %d blocos de %d m" % (rho_m, nb_m, rel_k * 10))
        else:
            avisos.append("modelo de radar treinado descartado neste talhão: %s" % why_m)
    if n_rad == 0:
        feats = {"RVI_RECENT": rvi_recent, "RVI_PEAK": rvi_peak, "RVI_PRIOR": rvi_prior}
        feats.update(rad_extra or {})
        mdl = radar_proxy_model(feats, opt_sc, opt_ok, mask, k=rel_k, r2_min=r2_min)
        stats["radar_r2_cv"], stats["radar_rho_cv"] = mdl["r2"], mdl["rho"]
        stats["radar_blocos"], stats["radar_origem"] = mdl["n_blocks"], "ridge_local"
        if mdl["ok"]:
            rad_sc = mdl["pred"]
            n_rad = int((np.isfinite(rad_sc) & mask).sum())
            avisos.append("radar como proxy de biomassa: previsão do óptico validada fora da amostra "
                          "(R²=%.2f, rho=%.2f, %d blocos de %d m)" % (
                              mdl["r2"], mdl["rho"] or float("nan"), mdl["n_blocks"], rel_k * 10))
        else:
            avisos.append("radar descartado: %s" % mdl["motivo"])
    return rad_sc, np.isfinite(rad_sc) & mask


def _legacy_radar(rvi_peak, rvi_recent, rvi_prior, mask, w_loss, speckle_k, rel_min, rel_k,
                  stats, avisos):
    """Radar NÃO supervisionado (RVI/pico). O plugin não usa mais (sempre radar_mode='proxy'); fica
    só para uso direto do motor e para os testes dessa lógica."""
    shape = mask.shape
    rad_sc = radar_score(rvi_peak, rvi_recent, rvi_prior, mask, w_loss, speckle_k)
    rad_ok = np.isfinite(rad_sc) & mask
    if rad_ok.any():
        v = rad_sc[rad_ok]
        if float(v.max() - v.min()) < 1e-6:
            avisos.append("radar descartado: escore constante (sem informação para ordenar pixels; "
                          "série Sentinel-1 insuficiente)")
            return rad_sc, np.zeros(shape, bool)
    if rad_ok.any() and rel_min > 0:
        rel, why = radar_reliability(rvi_recent, rvi_prior, mask, rel_k)
        stats["radar_reprodutibilidade"] = None if not np.isfinite(rel) else round(float(rel), 3)
        if not np.isfinite(rel):
            avisos.append("radar descartado: não foi possível medir a reprodutibilidade (%s)" % why)
            return rad_sc, np.zeros(shape, bool)
        if rel < rel_min:
            avisos.append("radar descartado: padrão espacial não se repete entre datas "
                          "(rho=%.2f < %.2f em %d m): é ruído de speckle, não estrutura do "
                          "talhão" % (rel, rel_min, rel_k * 10))
            return rad_sc, np.zeros(shape, bool)
    return rad_sc, rad_ok


def classify_talhao(ndre, ndmi, opt_valid,
                    rvi_peak, rvi_recent, rvi_prior,
                    mask,
                    ncls=3, w_ndmi=0.5, w_loss=0.7,
                    speckle_k=3, majority_k=5,
                    min_cal_frac=0.15, min_cal_pixels=200,
                    rho_min=0.30, fills=None, fill_labels=None, rel_min=0.0, rel_k=9,
                    radar_mode="legacy", r2_min=0.30, rad_extra=None,
                    rad_pred=None, pred_rho_min=0.30,
                    serie=None, emb=None, emb_r2_min=0.30, emb_k=3, emb_group=8,
                    feather_px=6, blend_px=6):
    """Classifica um talhão em `ncls` zonas relativas de maturação.

    Fluxo:  1) escore óptico (série de cenas, ou cena principal + preenchimentos de outras datas)
            2) prior para a lacuna restante (embedding / radar), validado fora da amostra
            3) montagem: óptico onde existe; prior calibrado por quantis no resto; cenas antigas por
               último; ranking uniforme 0..1; classes por tercis (ncls) + filtro de maioria.

    Todas as matrizes têm o mesmo shape. `mask` = pixels dentro do talhão; NaN = ausente.
    Retorna dict(M, cls, src, stats). M 0..1 (1 = mais adiantado); cls 1..ncls (1 = MAIS ADIANTADA);
    src = SRC_*; stats com métricas e avisos."""
    mask = np.asarray(mask, dtype=bool)
    shape = mask.shape
    n_tot = int(mask.sum())
    stats = {"n_pixels": n_tot}
    if n_tot == 0:
        return {"M": np.full(shape, np.nan, np.float32), "cls": np.zeros(shape, np.uint8),
                "src": np.zeros(shape, np.uint8),
                "stats": dict(stats, modo="vazio", avisos=["talhão sem pixels"])}

    avisos = []
    opt_sc, opt_ok = optical_score(ndre, ndmi, np.asarray(opt_valid, bool) & mask, w_ndmi)
    prim_ok = opt_ok.copy()                      # válidos na cena principal
    fill_mask = np.zeros(shape, bool)
    weak_ok = weak_sc = None
    serie_used = None

    # ---- 1. óptico -----------------------------------------------------------------------------
    st1 = None
    if serie is not None and serie.get("scenes"):
        st1 = _stage_series(serie["scenes"], serie, mask, w_ndmi, feather_px, avisos, stats)
        if st1 is None:
            avisos.append("modo série: nenhuma cena com pixels limpos suficientes; usando o modo "
                          "de cena única")
    if st1 is not None:
        opt_sc, opt_ok, fill_mask = st1["opt_sc"], st1["opt_ok"], st1["fill_mask"]
        weak_ok, weak_sc, serie_used = st1["weak_ok"], st1["weak_sc"], st1["serie_used"]
        used = []
    else:
        opt_sc, opt_ok, fill_mask, used = _stage_extra_fills(
            fills, fill_labels, opt_sc, opt_ok, mask, w_ndmi, min_cal_pixels, rho_min, avisos)
    stats["cenas_preenchimento"] = serie_used if serie_used is not None else used
    n_opt = int(opt_ok.sum())
    opt_frac = n_opt / n_tot

    # ---- 2. prior (embedding / radar) ----------------------------------------------------------
    if radar_mode == "proxy":
        rad_sc, rad_ok = _stage_prior(emb, rvi_peak, rvi_recent, rvi_prior, rad_extra, rad_pred,
                                      opt_sc, opt_ok, mask, opt_frac, n_opt, min_cal_pixels,
                                      emb_r2_min, emb_k, emb_group, rel_k, r2_min, pred_rho_min,
                                      stats, avisos)
    else:
        rad_sc, rad_ok = _legacy_radar(rvi_peak, rvi_recent, rvi_prior, mask, w_loss, speckle_k,
                                       rel_min, rel_k, stats, avisos)
    n_rad = int(rad_ok.sum())
    stats.update(opt_frac=round(opt_frac, 4), rad_frac=round(n_rad / n_tot, 4),
                 opt_frac_principal=round(float(prim_ok.sum()) / n_tot, 4))

    # ---- 3. montagem ---------------------------------------------------------------------------
    score = np.full(shape, np.nan, np.float32)
    src = np.zeros(shape, np.uint8)
    rho = np.nan
    modo = None
    only_weak = n_opt == 0 and n_rad == 0 and weak_ok is not None and bool(weak_ok.any())
    if n_opt == 0 and n_rad == 0 and not only_weak:
        stats.update(modo="sem_dados", rho=None, avisos=avisos + ["sem óptico nem radar utilizáveis"])
        return {"M": score, "cls": np.zeros(shape, np.uint8), "src": src, "stats": stats}

    both = opt_ok & rad_ok
    opt_covers_all = opt_frac >= 0.999
    no_radar = n_rad == 0
    if (opt_covers_all or no_radar) and n_opt > 0:
        score[opt_ok] = opt_sc[opt_ok]
        src[opt_ok] = SRC_OPT
        modo = "optico"
        rho = spearman(opt_sc[both], rad_sc[both]) if not no_radar else np.nan
        if np.isfinite(rho) and rho < rho_min:
            avisos.append("radar discorda do óptico (rho=%.2f < %.2f): não use o radar "
                          "deste talhão para preencher nuvem" % (rho, rho_min))
        if no_radar and not opt_covers_all:
            avisos.append("sem radar para preencher lacunas do óptico: pixels sem classe")
    elif (n_opt >= min_cal_pixels and opt_frac >= min_cal_frac
          and int(both.sum()) >= min_cal_pixels):
        rho = spearman(opt_sc[both], rad_sc[both])
        fill = np.full(shape, np.nan, np.float32)
        fill[rad_ok] = _quantile_map(rad_sc[rad_ok], rad_sc[both], opt_sc[both]).astype(np.float32)
        if blend_px and blend_px > 0:
            fill = blend_gap_edges(opt_sc, opt_ok, fill, rad_ok, mask, r=blend_px)
        score[opt_ok] = opt_sc[opt_ok]
        src[opt_ok] = SRC_OPT
        gap = rad_ok & ~opt_ok
        score[gap] = fill[gap]
        src[gap] = SRC_RAD_CAL
        modo = "optico+radar"
        if np.isfinite(rho) and rho < rho_min:
            avisos.append("%s fraco: correlação com o óptico %.2f < %.2f; preenchimento pouco "
                          "confiável" % ("embedding" if stats.get("radar_origem") == "embedding"
                                         else "radar", rho, rho_min))
        elif not np.isfinite(rho):
            avisos.append("não foi possível medir a concordância óptico×radar")
    if modo is None and only_weak:
        modo = "optico"          # tudo visto só por cenas antigas: o bloco "cenas antigas" abaixo preenche
    if modo is None:
        score[rad_ok] = rad_sc[rad_ok]
        src[rad_ok] = SRC_RAD_ONLY
        modo = "radar"
        if n_opt > 0:
            avisos.append("óptico limpo cobre só %.0f%% do talhão (mín. %.0f%% para calibrar): "
                          "classificado só por radar" % (100 * opt_frac, 100 * min_cal_frac))
        else:
            avisos.append("nenhuma cena óptica limpa: classificado só por radar "
                          "(ordenação relativa, sem calibração)")
    if weak_ok is not None and weak_ok.any():           # cenas antigas por último
        take = weak_ok & ~np.isfinite(score) & mask
        if take.any():
            score[take] = weak_sc[take]
            src[take] = SRC_OPT
            fill_mask |= take
            avisos.append("%.0f%% do talhão só foi visto por cenas antigas (sem radar/embedding com "
                          "habilidade para preencher): ordem menos confiável nessa parte"
                          % (100.0 * take.sum() / n_tot))
    final_ok = np.isfinite(score) & mask
    M = rank01(score, final_ok)          # uniforme 0..1 dentro do talhão
    cls = np.zeros(shape, np.uint8)
    if final_ok.any():
        edges = np.linspace(0.0, 1.0, ncls + 1)[1:-1]
        k = np.digitize(M[final_ok], edges, right=False)   # 0..ncls-1 (menor->maior)
        cls[final_ok] = (ncls - k).astype(np.uint8)         # classe 1 = maiores valores de M
        cls = majority_filter(cls, final_ok, ncls, majority_k).astype(np.uint8)
    if int(prim_ok.sum()) >= 30:         # variabilidade do talhão (P90-P10), só informativa
        stats["spread_ndmi_p90_p10"] = float(np.nanpercentile(ndmi[prim_ok], 90)
                                             - np.nanpercentile(ndmi[prim_ok], 10))
        stats["spread_ndre_p90_p10"] = float(np.nanpercentile(ndre[prim_ok], 90)
                                             - np.nanpercentile(ndre[prim_ok], 10))
    src[fill_mask & (src == SRC_OPT)] = SRC_OPT_FILL
    if stats.get("radar_origem") == "embedding":
        src[(src == SRC_RAD_CAL) | (src == SRC_RAD_ONLY)] = SRC_EMB
        modo = {"optico+radar": "optico+embedding", "radar": "embedding"}.get(modo, modo)
    stats["pct_embedding"] = round(100.0 * float((src == SRC_EMB).sum()) / n_tot, 1)
    stats.update(modo=modo, rho=None if not np.isfinite(rho) else round(float(rho), 3),
                 pct_optico_preench=round(100.0 * float((src == SRC_OPT_FILL).sum()) / n_tot, 1),
                 avisos=avisos,
                 pct_optico=round(100.0 * float((src == SRC_OPT).sum()) / n_tot, 1),
                 pct_radar_cal=round(100.0 * float((src == SRC_RAD_CAL).sum()) / n_tot, 1),
                 pct_radar_puro=round(100.0 * float((src == SRC_RAD_ONLY).sum()) / n_tot, 1))
    return {"M": M, "cls": cls, "src": src, "stats": stats}


def class_summary(res, ndre, ndmi, rvi_peak, rvi_recent, pixel_area_m2, ncls, ndvi=None):
    """Resumo por classe (área e médias) para os atributos do vetor."""
    out = {}
    cls = res["cls"]
    with np.errstate(invalid="ignore", divide="ignore"):
        frac = rvi_recent / rvi_peak
    for c in range(1, ncls + 1):
        m = cls == c
        n = int(m.sum())
        d = {"area_ha": n * pixel_area_m2 / 10000.0}
        for nome, arr in (("ndmi_med", ndmi), ("ndre_med", ndre), ("rvi_frac_med", frac)):
            sel_m = m & (res["src"] == SRC_OPT) if nome != "rvi_frac_med" else m
            v = arr[sel_m & np.isfinite(arr)]
            d[nome] = float(np.median(v)) if v.size else None
        v = ndvi[m & (res["src"] == SRC_OPT) & np.isfinite(ndvi)] if ndvi is not None else np.array([])
        d["ndvi_med"] = float(np.median(v)) if v.size else None
        d["pct_optico"] = (100.0 * float(((res["src"] == SRC_OPT) & m).sum()) / n) if n else None
        out[c] = d
    return out
