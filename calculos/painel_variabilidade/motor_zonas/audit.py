# -*- coding: utf-8 -*-
"""Produtos visuais de auditoria: RGB óptico composto, falsa-cor de radar e painel por talhão.

Os realces são RELATIVOS a cada talhão (percentis 2–98 dentro do talhão): servem para ver a
variação interna e conferir/calibrar o mapa, não para comparar cor absoluta entre talhões.
"""
import numpy as np


def _pct_stretch(x, valid, lo=2.0, hi=98.0):
    v = x[valid & np.isfinite(x)]
    if v.size < 10:
        return np.zeros_like(x, np.float32)
    a, b = np.percentile(v, [lo, hi])
    if b - a < 1e-9:
        b = a + 1e-9
    return np.clip((x - a) / (b - a), 0, 1).astype(np.float32)


def stretch_rgb(r, g, b, valid, gamma=0.9):
    """Cor verdadeira com realce relativo ao talhão: mesmo intervalo (percentis 2–98 do
    conjunto das três bandas) para R, G e B, o que preserva a tonalidade. Devolve
    (uint8 H×W×3, válido H×W)."""
    ok = valid & np.isfinite(r) & np.isfinite(g) & np.isfinite(b) & (r > -1) & (g > -1) & (b > -1)
    if ok.sum() < 10:
        return np.zeros(r.shape + (3,), np.uint8), np.zeros(r.shape, bool)
    stack = np.concatenate([r[ok], g[ok], b[ok]])
    lo, hi = np.percentile(stack, [2, 98])
    hi = max(hi, lo + 1e-6)
    out = np.zeros(r.shape + (3,), np.uint8)
    for i, band in enumerate((r, g, b)):
        z = np.clip((np.where(ok, band, lo) - lo) / (hi - lo), 0, 1) ** gamma
        out[..., i] = np.round(z * 255).astype(np.uint8)
    return out, ok


def radar_falsecolor(vh_db, cr_db, mask):
    """Falsa-cor de radar relativa ao talhão: R = VV, G = VH, B = VH−VV (dB), cada canal
    esticado entre os percentis 2–98. Devolve (uint8 H×W×3, válido)."""
    vv = vh_db - cr_db
    ok = mask & np.isfinite(vh_db) & np.isfinite(cr_db)
    out = np.zeros(vh_db.shape + (3,), np.uint8)
    if ok.sum() < 10:
        return out, np.zeros(vh_db.shape, bool)
    for i, band in enumerate((vv, vh_db, cr_db)):
        out[..., i] = np.round(_pct_stretch(band, ok) * 255).astype(np.uint8)
    out[~ok] = 0
    return out, ok


def hybrid_rgb(rgb_u8, rgb_ok, rad_u8, rad_ok, blend=0.0):
    """Óptico onde existe; falsa-cor de radar onde o óptico está sob nuvem. Devolve
    (uint8 H×W×3, origem: 1 = óptico, 2 = radar, 0 = nada)."""
    out = np.zeros_like(rgb_u8)
    origin = np.zeros(rgb_ok.shape, np.uint8)
    use_r = rad_ok & ~rgb_ok
    out[use_r] = rad_u8[use_r]
    origin[use_r] = 2
    out[rgb_ok] = rgb_u8[rgb_ok]
    origin[rgb_ok] = 1
    return out, origin


def make_panel(path, tid, rgb_u8, rgb_ok, rad_u8, rad_ok, M, cls, src, mask, ncls, info_lines, prelim=None, indices=None):
    """Painel PNG de auditoria. Devolve True se gravou (False se não há matplotlib).
    prelim (0.28.1): {"rgb_u8", "ok", "gli", "titulo"} da imagem PRELIMINAR; ganha uma linha de painéis própria.
    0.30.0: indices {"NDRE","NDMI","NDVI"} (composição do mapa) ganha uma linha; prelim com "controle" (CBERS: nuvem/névoa e
    razão azul/vermelho) ganha mais uma, para conferir aerossol e nuvem."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.colors import ListedColormap
    except Exception:  # noqa: BLE001
        return False
    H, W = mask.shape
    indices = {k: v for k, v in (indices or {}).items() if v is not None and np.isfinite(v[mask]).any()}
    controle = (prelim or {}).get("controle")
    linhas = 2 + (1 if indices else 0) + (1 if prelim else 0) + (1 if controle else 0)
    fig, axs = plt.subplots(linhas, 3, figsize=(15, 4.8 * linhas))
    axs = np.atleast_2d(axs)
    ax = axs.ravel()

    def show(a, img, title, cb=None, **kw):
        h = a.imshow(img, interpolation="nearest", **kw)
        a.set_title(title, fontsize=10, color=("#b2182b" if str(title).startswith("!") else "black"))
        a.set_xticks([]); a.set_yticks([])
        if cb:
            fig.colorbar(h, ax=a, fraction=0.046, pad=0.02, label=cb)

    bg = np.full((H, W, 3), 235, np.uint8)
    o = bg.copy()
    o[rgb_ok] = rgb_u8[rgb_ok]
    o[~mask] = 255
    show(ax[0], o, "RGB óptico composto (cinza = sem cena limpa)")

    r = bg.copy()
    r[rad_ok] = rad_u8[rad_ok]
    r[~mask] = 255
    show(ax[1], r, "Radar falsa-cor (R=VV G=VH B=VH−VV)")

    Mm = np.ma.masked_where(~mask | ~np.isfinite(M), M)
    show(ax[2], Mm, "Escore de maturação (1 = mais adiantado)\n(arquivo: <id>_maturacao.tif)", cb="escore 0–1",
         cmap="RdYlGn_r", vmin=0, vmax=1)

    base = ["#d73027", "#fc8d59", "#fee08b", "#91cf60", "#1a9850"]     # = estilo do plugin
    idx = [0, 4] if ncls == 2 else [int(round(i * 4.0 / (ncls - 1))) for i in range(ncls)]
    cm = ListedColormap([base[i] for i in idx])
    cc = np.ma.masked_where(cls == 0, cls)
    show(ax[3], cc, "Zonas (1 = mais adiantada)", cmap=cm, vmin=1, vmax=ncls)

    # códigos do motor: 1 óptico, 2 radar calibrado, 3 radar puro, 4 óptico de outra data,
    # 5 embedding calibrado
    scol = ["#1b7837", "#e08214", "#b2182b", "#762a83", "#2166ac", "#f4d03f", "#7f8c8d"]
    scm = ListedColormap(scol)
    ss = np.ma.masked_where(src == 0, src)
    show(ax[4], ss, "Fonte: verde=cena âncora, roxo=outra data, azul=embedding,\nlaranja=radar calibrado, vermelho=radar puro,\namarelo/cinza=RGB preliminar (calibrado/puro)",
         cmap=scm, vmin=1, vmax=7)

    ax[5].axis("off")
    ax[5].text(0.0, 1.0, "\n".join(info_lines), va="top", ha="left", fontsize=9, family="monospace",
               wrap=True)
    k = 6
    if indices:
        cfg = (("NDRE", "NDRE (composição do mapa)\n<id>_ndre_composto.tif / _principal.tif"),
               ("NDMI", "NDMI (composição do mapa)\n<id>_ndmi_composto.tif / _principal.tif"),
               ("NDVI", "NDVI da cena principal\n<id>_ndvi.tif"))
        for n, (nome, titulo) in enumerate(cfg):
            a = ax[k + n]
            v = indices.get(nome)
            if v is None:
                a.axis("off")
                continue
            vm = np.ma.masked_where(~mask | ~np.isfinite(v), v)
            lo, hi = np.nanpercentile(v[mask & np.isfinite(v)], [2, 98])
            show(a, vm, titulo, cb=nome, cmap="RdYlGn", vmin=lo, vmax=max(hi, lo + 1e-6))
        k += 3
    if prelim:
        p = bg.copy()
        p[prelim["ok"]] = prelim["rgb_u8"][prelim["ok"]]
        p[~mask] = 255
        show(ax[k], p, prelim.get("titulo") or "RGB da imagem PRELIMINAR (cinza = sem pixel limpo)")
        g = np.ma.masked_where(~mask | ~np.isfinite(prelim["gli"]), prelim["gli"])
        show(ax[k + 1], g, "NGRDI preliminar (escuro = mais folha = mais atrasado;\nclaro = menos folha = mais adiantado)",
             cb="NGRDI", cmap="YlGn")
        extra, nome = None, ""
        for kk in ("ndmi", "ndvi"):
            v = prelim.get(kk)
            if v is not None and np.isfinite(v[mask]).any():
                extra, nome = v, kk.upper()
                break
        if extra is not None:
            ev = np.ma.masked_where(~mask | ~np.isfinite(extra), extra)
            lo, hi = np.nanpercentile(extra[mask & np.isfinite(extra)], [2, 98])
            show(ax[k + 2], ev, "! %s preliminar (sem correção atmosférica)" % nome, cb=nome, cmap="RdYlGn",
                 vmin=lo, vmax=max(hi, lo + 1e-6))
        else:
            ax[k + 2].axis("off")
        k += 3
    if controle:
        raz = np.ma.masked_where(~mask | ~np.isfinite(controle["razao"]), controle["razao"])
        lo, hi = np.nanpercentile(controle["razao"][mask & np.isfinite(controle["razao"])], [2, 98])
        show(ax[k], raz, "Razão azul/vermelho (névoa/aerossol = alto)", cb="B/R", cmap="magma", vmin=lo, vmax=max(hi, lo + 1e-6))
        cm_ = np.where(controle["nuvem"], 1.0, np.nan)
        base_g = np.ma.masked_where(~mask, np.zeros((H, W)))
        show(ax[k + 1], base_g, "! Nuvem/névoa marcada (vermelho) — %s%% do talhão\n%s" % (controle.get("pct"), controle.get("fonte") or ""),
             cmap="Greys", vmin=0, vmax=1)
        ax[k + 1].imshow(np.ma.masked_invalid(cm_), cmap=ListedColormap(["#d73027"]), interpolation="nearest")
        ax[k + 2].axis("off")
        ax[k + 2].text(0.0, 1.0, "Conferência de nuvem e aerossol\n(heurística relativa ao talhão; os DN não são refletância):\n"
                       "- compare com <id>_rgb_cbers_completo.tif\n  (RGB inteiro, sem tirar os pixels marcados)\n"
                       "- <id>_cbers_nuvem.tif: 1 = marcado\n- <id>_cbers_razao_azul_vermelho.tif",
                       va="top", ha="left", fontsize=9, family="monospace")
    fig.suptitle("Talhão %s — auditoria" % tid, fontsize=13)
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)
    return True
