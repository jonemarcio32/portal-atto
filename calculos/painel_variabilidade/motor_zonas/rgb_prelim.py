# -*- coding: utf-8 -*-
"""Diretriz de ÚLTIMO RECURSO (0.28.0): talhão sem nenhuma referência tratada.

Quando óptico tratado, reserva, radar e embedding, cada um barrado pelos seus limites, deixam o talhão com menos da
metade dos pixels classificados, e existe uma imagem PRELIMINAR (Landsat RT/T1_TOA ou Sentinel-2 L1C, ainda sem a versão
tratada), as zonas são simuladas pelo índice de área foliar de RGB (NGRDI; o canal chama-se GLI por dentro), como na última análise:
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
        "PRELIMINAR: sem referência tratada; o índice de área foliar RGB (NGRDI) serviu de referência para as zonas e "
        "para validar radar e embedding%s" % ("; passaram: " + ", ".join(extra) if extra else "; nenhum passou")]
    return dict(res, src=src, stats=st)


B_MAX = 0.20     # azul TOA acima disso = nuvem/neblina que a máscara de qualidade deixou passar (lavoura fica < 0,10)


def limpar(arrs, b_max=B_MAX):
    """Tira da imagem preliminar os pixels claros demais (nuvem que escapou da máscara). Sem isso a nuvem branca tem GLI
    perto de zero e parece lavoura adiantada, e ainda estraga o realce do RGB."""
    ruim = ~np.isfinite(arrs["B"]) | (arrs["B"] > b_max) | (arrs["G"] > 0.4) | (arrs["R"] > 0.4)
    out = dict(arrs)
    for k in ("GLI", "R", "G", "B", "NDMI", "NDVI", "NDRE"):
        if k in arrs:
            out[k] = np.where(ruim, np.nan, arrs[k]).astype(np.float32)
    return out


INDICES_TIF = (("GLI", "ngrdi_prelim"), ("NDMI", "ndmi_prelim"), ("NDVI", "ndvi_prelim"), ("NDRE", "ndre_prelim"))


def nomes_tifs(arrs, mask, tid):
    """0.29.3: nomes dos .tif de índice da imagem preliminar que têm algum pixel válido no talhão (o Landsat não tem NDRE)."""
    return ["%s_%s.tif" % (tid, nome) for k, nome in INDICES_TIF
            if k in arrs and np.isfinite(arrs[k][mask]).any()]


def ultima_tratada(meta):
    """Data (ISO) da imagem tratada mais recente que o motor viu: a maior entre a principal e toda a série
    (0.29.2: a principal pode ser mais antiga que a âncora). None se não há nenhuma."""
    datas = [meta.get("data_optico")] + [str(x)[:10] for x in meta.get("serie_datas") or []]
    datas = [d for d in datas if d]
    return max(datas) if datas else None


def _iso_dia(v):
    import datetime as _dt
    return (_dt.date(1970, 1, 1) + _dt.timedelta(days=int(v))).isoformat()


def cena_serie(prelim, mask, min_px=200):
    """0.29.4: a imagem preliminar vira uma CENA da série óptica (NDMI e, no Sentinel-2, NDRE), sinalizada com "!" no rótulo.
    Valores TOA, sem correção atmosférica: a série compara cenas por posto dentro do talhão, então a escala não pesa, e a regra
    de concordância já existente descarta a cena que contraria as demais. None se a preliminar não tem NDMI ou tem poucos pixels."""
    if not prelim or "NDMI" not in prelim or "DIA" not in prelim:
        return None
    nd = np.where(mask, prelim["NDMI"], np.nan).astype(np.float32)
    ok = np.isfinite(nd)
    indice = "Preliminar"
    if int(ok.sum()) < min_px and prelim.get("fonte") and "NDVI" in prelim:
        # 0.30.0: CBERS não tem SWIR (sem NDMI): o NDVI ocupa o lugar do NDMI na série (os dois caem com a senescência)
        nd = np.where(mask, prelim["NDVI"], np.nan).astype(np.float32)
        ok = np.isfinite(nd)
        indice = "CBERS NDVI"
    if int(ok.sum()) < min_px:
        return None
    nr = prelim.get("NDRE")
    nr = np.full(nd.shape, np.nan, np.float32) if nr is None else np.where(ok, nr, np.nan).astype(np.float32)
    dia = prelim["DIA"][ok]
    dia = dia[np.isfinite(dia)]
    if not dia.size:
        return None
    iso = _iso_dia(dia.max())
    return {"day": None, "date": iso, "label": "! %s %s" % (iso, indice), "ndre": nr, "ndmi": nd, "valid": ok,
            "preliminar": True}


def sinalizar_no_indice(res, label, datas, usada):
    """0.29.4: avisa, com "!", que a preliminar entrou no índice (NDMI/NDRE) ou que foi descartada por discordar das outras cenas."""
    st = dict(res["stats"])
    quando = ", ".join(_br(d) for d in datas) if datas else "a mais recente"
    st["prelim_no_indice"] = bool(usada)
    st["prelim_datas"] = list(datas or [])
    st["avisos"] = list(st.get("avisos", [])) + [
        ("! IMAGEM PRELIMINAR USADA NO ÍNDICE (%s): NDMI/NDRE do Landsat tempo real ou Sentinel-2 L1C, sem correção "
         "atmosférica (preliminar)." % quando) if usada else
        ("imagem preliminar (%s) descartada: o padrão dela discorda das imagens tratadas do talhão." % quando)]
    return dict(res, stats=st)


RHO_CONCORDA = 0.30   # mesmo mínimo usado para o GLI preencher lacunas do mapa tratado


def concordancia(res, mask, gli, min_px=MIN_CAL_PIXELS):
    """0.29.0: o quanto o índice RGB (NGRDI) da imagem preliminar concorda com o mapa tratado, nos pixels que os dois têm.
    rho de postos entre o escore tratado (res['M'], alto = adiantado) e o adiantamento pelo GLI (GLI baixo = adiantado).
    Devolve (rho ou None, n de pixels comparados)."""
    mask = np.asarray(mask, bool)
    gli = np.asarray(gli, np.float64)
    ok_g = np.isfinite(gli) & mask
    M = np.asarray(res["M"], np.float64)
    both = np.isfinite(M) & ok_g
    n = int(both.sum())
    if n < min_px:
        return None, n
    adv = engine.rank01(-gli, ok_g)
    rho = engine.spearman(M[both], adv[both])
    return (round(float(rho), 3) if np.isfinite(rho) else None), n


def classe_concordancia(rho):
    """boa (>= 0,30), fraca (0 a 0,30), contraditória (< 0: o índice RGB diz o contrário do mapa tratado) ou sem medida."""
    if rho is None:
        return "sem medida"
    if rho >= RHO_CONCORDA:
        return "boa"
    return "fraca" if rho >= 0 else "contraditória"


def _br(iso):
    return "%s/%s" % (iso[8:10], iso[5:7])


def sinalizar_forcada(res, datas, rho, n):
    """0.29.0: a preliminar foi usada porque o usuário marcou no painel (mesmo com referência tratada). Marca o resultado
    com "!" e guarda a concordância com o mapa tratado (não altera o resultado, só o sinaliza)."""
    st = dict(res["stats"])
    datas = list(datas or [])
    st.update(prelim_forcada=True, prelim_datas=datas, rgb_prelim_concord=rho, rgb_prelim_concord_n=int(n))
    cls = classe_concordancia(rho)
    quando = ", ".join(_br(d) for d in datas) if datas else "a mais recente"
    st["avisos"] = list(st.get("avisos", [])) + [
        "! IMAGEM PRELIMINAR USADA (marcada no painel): %s. Índice de área foliar de RGB, relativo e sem correção "
        "atmosférica. Concordância com o mapa tratado: %s (%s, %d px)%s" % (
            quando, "sem medida" if rho is None else "rho=%.2f" % rho, cls, int(n),
            ". Atenção: o índice RGB contraria o mapa tratado neste talhão" if cls == "contraditória" else "")]
    return dict(res, stats=st)
