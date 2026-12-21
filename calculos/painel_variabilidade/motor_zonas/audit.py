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


def make_panel(path, tid, rgb_u8, rgb_ok, rad_u8, rad_ok, M, cls, src, mask, ncls, info_lines, prelim=None):
    """Painel PNG de auditoria. Devolve True se gravou (False se não há matplotlib).
    prelim (0.28.1): {"rgb_u8", "ok", "gli", "titulo"} da imagem PRELIMINAR; ganha uma linha de painéis própria."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.colors import ListedColormap
    except Exception:  # noqa: BLE001
        return False
    H, W = mask.shape
    fig, axs = plt.subplots(3 if prelim else 2, 3, figsize=(15, 14.4 if prelim else 9.6))
    ax = axs.ravel()

    def show(a, img, title, **kw):
        a.imshow(img, interpolation="nearest", **kw)
        a.set_title(title, fontsize=10)
        a.set_xticks([]); a.set_yticks([])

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
    show(ax[2], Mm, "Escore de maturação (1 = mais adiantado)", cmap="RdYlGn_r", vmin=0, vmax=1)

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
    if prelim:
        p = bg.copy()
        p[prelim["ok"]] = prelim["rgb_u8"][prelim["ok"]]
        p[~mask] = 255
        show(ax[6], p, prelim.get("titulo") or "RGB da imagem PRELIMINAR (cinza = sem pixel limpo)")
        g = np.ma.masked_where(~mask | ~np.isfinite(prelim["gli"]), prelim["gli"])
        show(ax[7], g, "GLI preliminar (escuro = mais folha)", cmap="YlGn")
        ax[8].axis("off")
    fig.suptitle("Talhão %s — auditoria" % tid, fontsize=13)
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)
    return True
