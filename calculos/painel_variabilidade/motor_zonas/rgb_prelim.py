# -*- coding: utf-8 -*-
"""Diretriz de ÚLTIMO RECURSO (0.28.0): talhão sem nenhuma referência tratada.

Quando óptico tratado, reserva, radar e embedding, cada um barrado pelos seus limites, deixam o talhão com menos da
metade dos pixels classificados, e existe uma imagem PRELIMINAR (Landsat RT/T1_TOA ou Sentinel-2 L1C, ainda sem a versão
tratada), as zonas são simuladas pelo índice de área foliar de RGB (GLI), como na última análise:
  - menos folha verde = mais adiantado (soja em maturação perde folha);
  - se há pixels tratados suficientes e o GLI concorda com eles (rho >= 0,30), o GLI só preenche as lacunas, calibrado
    por quantis (fonte SRC_RGB_CAL);
  - senão o talhão inteiro é classificado só pelo GLI (fonte SRC_RGB).
Nunca roda quando já há referência tratada. Resultado sempre sinalizado como preliminar. Parte pura (numpy)."""
import numpy as np

from . import engine

LIMIAR_SEM_REFERENCIA = 0.5     # fração do talhão classificada abaixo da qual não há referência
MIN_PIXELS_GLI = 30
MIN_CAL_PIXELS = 200
RHO_MIN = 0.30


def sem_referencia(src, mask, limiar=LIMIAR_SEM_REFERENCIA):
    mask = np.asarray(mask, bool)
    n = int(mask.sum())
    if n == 0:
        return False
    return float(((np.asarray(src) != engine.SRC_NONE) & mask).sum()) < limiar * n


def aplicar(res, mask, gli, ncls=3, majority_k=5, rho_min=RHO_MIN, min_cal=MIN_CAL_PIXELS):
    """res: dict do engine (M, cls, src, stats). gli: matriz do índice (NaN = sem pixel limpo). Devolve (res, info);
    info None quando não aplicou (pixels do GLI insuficientes)."""
    mask = np.asarray(mask, bool)
    gli = np.asarray(gli, np.float64)
    ok_g = np.isfinite(gli) & mask
    if int(ok_g.sum()) < MIN_PIXELS_GLI:
        return res, None
    adv = engine.rank01(-gli, ok_g)                       # 1 = menos folha = mais adiantado
    M = np.array(res["M"], dtype=np.float32, copy=True)
    src = np.array(res["src"], dtype=np.uint8, copy=True)
    ja = np.isfinite(M) & mask
    both = ja & ok_g
    rho = engine.spearman(M[both], adv[both]) if int(both.sum()) >= min_cal else np.nan
    if np.isfinite(rho) and rho >= rho_min:
        gap = ok_g & ~ja
        M[gap] = engine._quantile_map(adv[gap], adv[both], M[both]).astype(np.float32)
        src[gap] = engine.SRC_RGB_CAL
        modo, calibrado = "rgb_preliminar_calibrado", True
    else:
        M = np.where(ok_g, adv, np.nan).astype(np.float32)
        src = np.where(ok_g, engine.SRC_RGB, engine.SRC_NONE).astype(np.uint8)
        modo, calibrado = "rgb_preliminar", False
    final_ok = np.isfinite(M) & mask
    M = engine.rank01(np.where(final_ok, M, np.nan), final_ok)
    cls = np.zeros(M.shape, np.uint8)
    edges = np.linspace(0.0, 1.0, ncls + 1)[1:-1]
    k = np.digitize(M[final_ok], edges, right=False)
    cls[final_ok] = (ncls - k).astype(np.uint8)
    cls = engine.majority_filter(cls, final_ok, ncls, majority_k).astype(np.uint8)
    n = max(int(mask.sum()), 1)
    out = dict(res, M=M, cls=cls, src=src)
    st = dict(res["stats"])
    pct = lambda c: round(100.0 * float((src == c).sum()) / n, 1)
    st.update(pct_optico=pct(engine.SRC_OPT), pct_optico_preench=pct(engine.SRC_OPT_FILL),
              pct_radar_cal=pct(engine.SRC_RAD_CAL), pct_radar_puro=pct(engine.SRC_RAD_ONLY),
              pct_embedding=pct(engine.SRC_EMB))
    st.update(modo=modo, pct_rgb_prelim=round(100.0 * float((src >= engine.SRC_RGB_CAL).sum()) / n, 1),
              pct_sem_classe=round(100.0 * float(((src == engine.SRC_NONE) & mask).sum()) / n, 1),
              rgb_prelim_rho=None if not np.isfinite(rho) else round(float(rho), 3))
    st["avisos"] = list(st.get("avisos", [])) + [
        "PRELIMINAR: sem referência tratada; zonas simuladas pelo índice de área foliar de RGB (%s)"
        % ("preenche só as lacunas, calibrado contra os pixels tratados" if calibrado
           else "classifica o talhão inteiro; os poucos pixels tratados não foram usados")]
    out["stats"] = st
    return out, {"calibrado": calibrado, "rho": st["rgb_prelim_rho"], "n_gli": int(ok_g.sum())}


def rotular(res, mask):
    """0.28.2: o resultado do motor rodado com o GLI no lugar do óptico (o GLI vira a referência para validar radar e
    embedding). Os pixels do GLI passam a SRC_RGB; radar/embedding que passaram na validação ficam como estão."""
    mask = np.asarray(mask, bool)
    src = np.array(res["src"], dtype=np.uint8, copy=True)
    src[src == engine.SRC_OPT] = engine.SRC_RGB
    n = max(int(mask.sum()), 1)
    pct = lambda c: round(100.0 * float((src == c).sum()) / n, 1)
    st = dict(res["stats"])
    st.update(pct_rgb_prelim=pct(engine.SRC_RGB), pct_optico=0.0, pct_optico_preench=pct(engine.SRC_OPT_FILL),
              pct_radar_cal=pct(engine.SRC_RAD_CAL), pct_radar_puro=pct(engine.SRC_RAD_ONLY),
              pct_embedding=pct(engine.SRC_EMB),
              pct_sem_classe=round(100.0 * float(((src == engine.SRC_NONE) & mask).sum()) / n, 1))
    extra = []
    if st["pct_radar_cal"] or st["pct_radar_puro"]:
        extra.append("radar")
    if st["pct_embedding"]:
        extra.append("embedding")
    st["modo"] = "rgb_preliminar" + ("+" + "+".join(extra) if extra else "")
    st["avisos"] = list(st.get("avisos", [])) + [
        "PRELIMINAR: sem referência tratada; o índice de área foliar RGB (GLI) serviu de referência para as zonas e "
        "para validar radar e embedding%s" % ("; passaram: " + ", ".join(extra) if extra else "; nenhum passou")]
    return dict(res, src=src, stats=st)


B_MAX = 0.20     # azul TOA acima disso = nuvem/neblina que a máscara de qualidade deixou passar (lavoura fica < 0,10)


def limpar(arrs, b_max=B_MAX):
    """Tira da imagem preliminar os pixels claros demais (nuvem que escapou da máscara). Sem isso a nuvem branca tem GLI
    perto de zero e parece lavoura adiantada, e ainda estraga o realce do RGB."""
    ruim = ~np.isfinite(arrs["B"]) | (arrs["B"] > b_max) | (arrs["G"] > 0.4) | (arrs["R"] > 0.4)
    out = dict(arrs)
    for k in ("GLI", "R", "G", "B"):
        out[k] = np.where(ruim, np.nan, arrs[k]).astype(np.float32)
    return out
