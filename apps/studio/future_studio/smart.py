"""Future Photo smart tools: select subject, quick selection, spot healing, healing brush, content-aware fill.

Uses OpenCV (GrabCut, inpainting, contours) when it is installed, with plainer numpy fallbacks so the editor still
works without it. All functions take and return numpy arrays: RGBA uint8 (h, w, 4) pictures and bool masks.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainterPath, QPolygonF

try:
    import cv2
    HAVE_CV = True
except ImportError:          # pragma: no cover - the ISO ships OpenCV
    cv2 = None
    HAVE_CV = False

WORK = 640          # longest side GrabCut works at (then the mask is scaled back up and smoothed)


def _scale_for(w: int, h: int, limit: int = WORK) -> float:
    return min(1.0, limit / max(w, h))


def _resize(a: np.ndarray, w: int, h: int, nearest: bool = False) -> np.ndarray:
    if HAVE_CV:
        return cv2.resize(a, (w, h), interpolation=cv2.INTER_NEAREST if nearest else cv2.INTER_AREA)
    ys = (np.arange(h) * a.shape[0] / h).astype(int)
    xs = (np.arange(w) * a.shape[1] / w).astype(int)
    return a[ys][:, xs]


def _upscale_mask(m: np.ndarray, w: int, h: int) -> np.ndarray:
    """Scale a small 0/1 mask up smoothly (blur then threshold) so edges aren't blocky."""
    f = m.astype(np.float32)
    if HAVE_CV:
        big = cv2.resize(f, (w, h), interpolation=cv2.INTER_LINEAR)
        k = max(3, int(round(max(w, h) / WORK)) | 1)
        big = cv2.GaussianBlur(big, (k, k), 0)
    else:
        big = _resize(f, w, h)
    return big >= 0.5


def _bgr(rgba: np.ndarray) -> np.ndarray:
    """Colour on a white background (transparent parts count as white) in OpenCV's BGR order."""
    al = rgba[..., 3:4].astype(np.float32) / 255
    rgb = rgba[..., :3].astype(np.float32) * al + 255 * (1 - al)
    return np.ascontiguousarray(rgb[..., ::-1].round().astype(np.uint8))


def _grabcut(rgba: np.ndarray, init: np.ndarray, iters: int = 5) -> np.ndarray:
    """init: GrabCut labels (0 bg, 1 fg, 2 probable bg, 3 probable fg). Returns a bool foreground mask."""
    h, w = init.shape
    s = _scale_for(w, h)
    sw, sh = max(1, int(w * s)), max(1, int(h * s))
    img = _resize(_bgr(rgba), sw, sh)
    lab = _resize(init.astype(np.uint8), sw, sh, nearest=True)
    if not ((lab == 1) | (lab == 3)).any() or not ((lab == 0) | (lab == 2)).any():
        return init.astype(bool) & ((init == 1) | (init == 3))
    if HAVE_CV:
        bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
        cv2.grabCut(img, lab, None, bgd, fgd, iters, cv2.GC_INIT_WITH_MASK)
        fg = (lab == 1) | (lab == 3)
    else:
        fg = _colour_model_cut(img, lab)
    fg = _clean(fg)
    return _upscale_mask(fg, w, h)


def _colour_model_cut(img: np.ndarray, lab: np.ndarray) -> np.ndarray:
    """Fallback without OpenCV: give each pixel the label of the closer colour average (fg vs bg)."""
    x = img.reshape(-1, 3).astype(np.float32)
    lf = lab.reshape(-1)
    fg_mean = x[(lf == 1) | (lf == 3)].mean(0)
    bg_mean = x[(lf == 0) | (lf == 2)].mean(0)
    near_fg = ((x - fg_mean) ** 2).sum(1) < ((x - bg_mean) ** 2).sum(1)
    out = np.where(lf == 1, True, np.where(lf == 0, False, near_fg))
    return out.reshape(lab.shape)


def _clean(m: np.ndarray) -> np.ndarray:
    """Drop specks and fill pinholes; keep only pieces at least 2 % the size of the biggest."""
    if not HAVE_CV or not m.any():
        return m
    u = m.astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    u = cv2.morphologyEx(u, cv2.MORPH_CLOSE, k)
    u = cv2.morphologyEx(u, cv2.MORPH_OPEN, k)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(u, 8)
    if n > 2:
        areas = stats[1:, cv2.CC_STAT_AREA]
        keep = np.flatnonzero(areas >= areas.max() * 0.02) + 1
        u = np.isin(labels, keep).astype(np.uint8)
    return u.astype(bool)


def select_subject(rgba: np.ndarray, within: np.ndarray | None = None) -> np.ndarray:
    """Find the main subject. `within` (bool) limits the search to an area, e.g. a rough selection."""
    h, w = rgba.shape[:2]
    init = np.full((h, w), 2, np.uint8)          # probable background
    if within is not None and within.any():
        init[within] = 3
        ys, xs = np.nonzero(within)
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        outside = np.ones((h, w), bool)
        outside[y0:y1, x0:x1] = False
        init[outside] = 0
    else:
        # assume the subject is roughly in the middle and doesn't fill the whole frame
        my, mx = int(h * 0.04) + 1, int(w * 0.04) + 1
        init[my:h - my, mx:w - mx] = 3
        init[:my, :] = init[h - my:, :] = 0
        init[:, :mx] = init[:, w - mx:] = 0
        # transparent pixels are certainly background
    init[rgba[..., 3] < 8] = 0
    return _grabcut(rgba, init)


def quick_select(rgba: np.ndarray, strokes: np.ndarray, current: np.ndarray | None, subtract: bool) -> np.ndarray:
    """Grow a selection from painted strokes, following edges. Returns the new whole selection mask."""
    h, w = strokes.shape
    if not strokes.any():
        return current if current is not None else np.zeros((h, w), bool)
    if subtract:
        if current is None or not current.any():
            return np.zeros((h, w), bool)
        init = np.where(current, 3, 2).astype(np.uint8)
        init[strokes] = 0
        res = _grabcut(rgba, init, 4)
        # what the strokes rule out: the connected part of (current minus result) they touch
        gone = _touching(current & ~res, strokes) | strokes
        return current & ~gone
    # let the colour model see the whole picture, then keep only the pieces the strokes touch
    init = np.full((h, w), 2, np.uint8)
    if current is not None:
        init[current] = 3
    init[strokes] = 1
    res = _grabcut(rgba, init, 4)
    res = _touching(res, strokes)
    out = np.zeros((h, w), bool) if current is None else current.copy()
    return out | res | strokes


def _touching(m: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    """The connected parts of m that overlap the seed pixels."""
    if not m.any():
        return m
    if HAVE_CV:
        n, labels = cv2.connectedComponents(m.astype(np.uint8), connectivity=8)
    else:
        from scipy import ndimage
        labels, n = ndimage.label(m)
    hit = np.unique(labels[seeds & m])
    hit = hit[hit > 0]
    return np.isin(labels, hit)


def smooth_mask(m: np.ndarray, radius: int = 4) -> np.ndarray:
    if not HAVE_CV or radius < 1:
        return m
    k = radius * 2 + 1
    f = cv2.GaussianBlur(m.astype(np.float32), (k, k), 0)
    return f >= 0.5


def mask_to_path(m: np.ndarray) -> QPainterPath:
    """Outline of a bool mask as a painter path (holes kept)."""
    path = QPainterPath()
    path.setFillRule(Qt.OddEvenFill)
    if not m.any():
        return path
    if HAVE_CV:
        # trace at double size so the outline runs within a quarter pixel of the pixel edges
        k = 2 if m.size <= 16_000_000 else 1
        u = m.astype(np.uint8)
        if k == 2:
            u = np.repeat(np.repeat(u, 2, 0), 2, 1)
        contours, _ = cv2.findContours(u, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            if len(c) < 2:
                continue
            pts = (c.reshape(-1, 2).astype(np.float64) + 0.5) / k
            path.addPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
            path.closeSubpath()
        return path
    path.setFillRule(Qt.WindingFill)
    for y in np.flatnonzero(m.any(1)):
        row = m[y].astype(np.int8)
        edges = np.flatnonzero(np.diff(np.concatenate(([0], row, [0]))))
        for x0, x1 in zip(edges[::2], edges[1::2]):
            path.addRect(QRectF(int(x0), int(y), int(x1 - x0), 1))
    return path.simplified()


# ---------------------------------------------------------------- healing
def inpaint(rgba: np.ndarray, hole: np.ndarray, radius: int = 6) -> np.ndarray:
    """Fill the hole from its surroundings (spot healing and content-aware fill)."""
    if not hole.any():
        return rgba
    out = rgba.copy()
    ys, xs = np.nonzero(hole)
    pad = int(max(np.ptp(ys), np.ptp(xs)) * 0.75) + radius * 3 + 8
    y0, y1 = max(0, ys.min() - pad), min(rgba.shape[0], ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(rgba.shape[1], xs.max() + pad + 1)
    crop, m = rgba[y0:y1, x0:x1], hole[y0:y1, x0:x1]
    if HAVE_CV:
        mask8 = m.astype(np.uint8) * 255
        rgb = np.ascontiguousarray(crop[..., :3][..., ::-1])
        res = cv2.inpaint(rgb, mask8, radius, cv2.INPAINT_TELEA)[..., ::-1]
        alpha = cv2.inpaint(np.ascontiguousarray(crop[..., 3]), mask8, radius, cv2.INPAINT_TELEA)
        filled = np.dstack([res, alpha])
        filled = _add_grain(filled, crop, m)
    else:
        filled = _diffuse(crop, m)
    region = out[y0:y1, x0:x1]
    region[m] = filled[m]
    return out


def _add_grain(filled: np.ndarray, orig: np.ndarray, hole: np.ndarray) -> np.ndarray:
    """Inpainting is smooth; add back fine grain like the surroundings' so the patch doesn't look blurred."""
    ring = cv2.dilate(hole.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool) & ~hole
    if ring.sum() < 20:
        return filled
    rgb = orig[..., :3].astype(np.float32)
    detail = rgb - cv2.GaussianBlur(rgb, (0, 0), 1.5)
    sd = detail[ring].std(0)
    rng = np.random.default_rng(0)
    noise = rng.standard_normal(filled[..., :3].shape).astype(np.float32) * sd
    noise = cv2.GaussianBlur(noise, (0, 0), 0.6)
    out = filled.astype(np.float32)
    out[..., :3] += np.where(hole[..., None], noise, 0)
    return np.clip(out, 0, 255).round().astype(np.uint8)


def _diffuse(crop: np.ndarray, hole: np.ndarray, rounds: int = 400) -> np.ndarray:
    """Fallback inpainting: repeatedly average the neighbours into the hole."""
    x = crop.astype(np.float32)
    x[hole] = x[~hole].mean(0) if (~hole).any() else 0
    for _ in range(rounds):
        avg = (np.roll(x, 1, 0) + np.roll(x, -1, 0) + np.roll(x, 1, 1) + np.roll(x, -1, 1)) / 4
        x[hole] = avg[hole]
    return x.round().astype(np.uint8)


def heal(dest: np.ndarray, cloned: np.ndarray, src_full: np.ndarray, size: float) -> np.ndarray:
    """Healing brush: keep the texture of `cloned` (source pixels already moved into place, with their brush
    alpha) but take the colour and light of `dest` around it. src_full is the same source, unmasked, so its
    surroundings can be measured too."""
    a = cloned[..., 3:4].astype(np.float32) / 255
    if not (a > 0).any():
        return dest
    ys, xs = np.nonzero(a[..., 0] > 0)
    pad = int(size) + 4
    y0, y1 = max(0, ys.min() - pad), min(dest.shape[0], ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(dest.shape[1], xs.max() + pad + 1)
    sig = max(1.5, size / 3)
    d = dest[y0:y1, x0:x1, :3].astype(np.float32)
    s = src_full[y0:y1, x0:x1, :3].astype(np.float32)
    if HAVE_CV:
        blur = lambda im: cv2.GaussianBlur(im, (0, 0), sig)  # noqa: E731
    else:
        def blur(im):
            out = im.copy()
            for _ in range(int(sig)):
                out = (np.roll(out, 1, 0) + np.roll(out, -1, 0) + np.roll(out, 1, 1) + np.roll(out, -1, 1) + out) / 5
            return out
    fixed = s + (blur(d) - blur(s))
    out = dest.copy()
    aa = a[y0:y1, x0:x1]
    region = out[y0:y1, x0:x1].astype(np.float32)
    region[..., :3] = region[..., :3] * (1 - aa) + np.clip(fixed, 0, 255) * aa
    out[y0:y1, x0:x1] = region.round().astype(np.uint8)
    return out
