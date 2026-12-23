"""Future Photo adjustments and filters. Each takes and returns a QImage (premultiplied ARGB32).

apply(img, fn, mask) runs fn on the picture and keeps the result only inside the selection mask.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from PySide6.QtGui import QImage

from .doc import FMT


def to_array(img: QImage) -> np.ndarray:
    """RGBA uint8 array (straight alpha), shape (h, w, 4)."""
    im = img.convertToFormat(QImage.Format_RGBA8888)
    w, h, bpl = im.width(), im.height(), im.bytesPerLine()
    a = np.frombuffer(im.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)[:, :w * 4]
    return a.reshape(h, w, 4).copy()


def from_array(a: np.ndarray) -> QImage:
    a = np.ascontiguousarray(a, dtype=np.uint8)
    h, w = a.shape[:2]
    return QImage(a.data, w, h, w * 4, QImage.Format_RGBA8888).copy().convertToFormat(FMT)


def mask_array(mask: QImage | None) -> np.ndarray | None:
    if mask is None:
        return None
    m = mask.convertToFormat(QImage.Format_Grayscale8)
    w, h, bpl = m.width(), m.height(), m.bytesPerLine()
    return np.frombuffer(m.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)[:, :w].astype(np.float32) / 255


def apply(img: QImage, fn, mask: QImage | None = None, **kw) -> QImage:
    src = to_array(img)
    out = fn(src.copy(), **kw)
    m = mask_array(mask)
    if m is not None:
        m = m[..., None]
        out = (out.astype(np.float32) * m + src.astype(np.float32) * (1 - m)).round()
    return from_array(np.clip(out, 0, 255).astype(np.uint8))


# ---- helpers ----------------------------------------------------------------
def _rgb(a):
    return a[..., :3].astype(np.float32)


def _put(a, rgb):
    a[..., :3] = np.clip(rgb, 0, 255).round().astype(np.uint8)
    return a


def _pil(a: np.ndarray, op) -> np.ndarray:
    """Run a Pillow filter on the colour (premultiplied so edges don't get dark fringes)."""
    al = a[..., 3:4].astype(np.float32) / 255
    pre = np.concatenate([_rgb(a) * al, a[..., 3:4].astype(np.float32)], axis=2).round().astype(np.uint8)
    res = np.asarray(op(Image.fromarray(pre, "RGBA"))).astype(np.float32)
    alpha = res[..., 3:4]
    rgb = np.where(alpha > 0, res[..., :3] * 255 / np.maximum(alpha, 1), 0)
    return np.concatenate([rgb, alpha], axis=2)


# ---- adjustments --------------------------------------------------------
def brightness_contrast(a, brightness: float = 0, contrast: float = 0):
    """brightness, contrast in -100..100"""
    rgb = _rgb(a) + brightness * 2.55
    f = (259 * (contrast * 2.55 + 255)) / (255 * (259 - contrast * 2.55))
    return _put(a, f * (rgb - 128) + 128)


def levels(a, black: float = 0, white: float = 255, gamma: float = 100):
    """Input levels: black and white points, midtone gamma in % (100 = unchanged, higher = lighter)."""
    lo, hi = float(min(black, white - 1)), float(max(white, black + 1))
    x = np.clip((_rgb(a) - lo) / (hi - lo), 0, 1)
    return _put(a, 255 * x ** (100.0 / max(gamma, 1)))


def curves(a, shadows: float = 0, midtones: float = 0, highlights: float = 0):
    """Tone curve through points at 25 %, 50 % and 75 % moved up or down (smooth, via a lookup table)."""
    xs = np.array([0, 64, 128, 192, 255], np.float64)
    ys = np.array([0, 64 + shadows * 0.64, 128 + midtones * 0.64, 192 + highlights * 0.64, 255], np.float64)
    ys = np.clip(ys, 0, 255)
    t = np.arange(256, dtype=np.float64)
    # monotone cubic (Fritsch-Carlson) so the curve never folds back
    d = np.diff(ys) / np.diff(xs)
    m = np.concatenate([[d[0]], (d[:-1] + d[1:]) / 2, [d[-1]]])
    for k in range(len(d)):
        if d[k] == 0:
            m[k] = m[k + 1] = 0
        else:
            al, be = m[k] / d[k], m[k + 1] / d[k]
            r = al * al + be * be
            if r > 9:
                tau = 3 / np.sqrt(r)
                m[k], m[k + 1] = tau * al * d[k], tau * be * d[k]
    idx = np.clip(np.searchsorted(xs, t, side="right") - 1, 0, len(xs) - 2)
    h = xs[idx + 1] - xs[idx]
    u = (t - xs[idx]) / h
    h00, h10, h01, h11 = 2 * u ** 3 - 3 * u ** 2 + 1, u ** 3 - 2 * u ** 2 + u, -2 * u ** 3 + 3 * u ** 2, u ** 3 - u ** 2
    lut = np.clip(h00 * ys[idx] + h10 * h * m[idx] + h01 * ys[idx + 1] + h11 * h * m[idx + 1], 0, 255)
    rgb = a[..., :3]
    a[..., :3] = lut.round().astype(np.uint8)[rgb]
    return a


def exposure(a, stops: float = 0, offset: float = 0):
    """Exposure in tenths of a stop, done in linear light so highlights roll off naturally."""
    lin = (_rgb(a) / 255) ** 2.2 * 2 ** (stops / 10)
    lin = np.clip(lin + offset / 1000, 0, 1)
    return _put(a, 255 * lin ** (1 / 2.2))


def photo_filter(a, warmth: float = 25, density: float = 25):
    """Warm (orange) or cool (blue) photo filter."""
    tint = np.array([255, 140, 0] if warmth >= 0 else [0, 110, 255], np.float32)
    k = abs(warmth) / 100 * density / 100
    rgb = _rgb(a)
    lum = rgb.mean(-1, keepdims=True)
    out = rgb * (1 - k) + (rgb * tint / 255) * k * 2
    out *= np.maximum(lum, 1) / np.maximum(out.mean(-1, keepdims=True), 1)   # keep brightness
    return _put(a, out)


def rgb_to_hsv(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx, mn = rgb.max(-1), rgb.min(-1)
    d = mx - mn
    h = np.zeros_like(mx)
    nz = d > 1e-6
    rm = nz & (mx == r)
    gm = nz & (mx == g) & ~rm
    bm = nz & ~rm & ~gm
    h[rm] = ((g - b)[rm] / d[rm]) % 6
    h[gm] = (b - r)[gm] / d[gm] + 2
    h[bm] = (r - g)[bm] / d[bm] + 4
    s = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0)
    return h * 60, s, mx


def hsv_to_rgb(h, s, v):
    h = (h % 360) / 60
    i = np.floor(h).astype(int) % 6
    f = h - np.floor(h)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    choices = [np.stack(c, -1) for c in ((v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q))]
    out = np.zeros(h.shape + (3,), np.float32)
    for k in range(6):
        out[i == k] = choices[k][i == k]
    return out


def hue_saturation(a, hue: float = 0, saturation: float = 0, lightness: float = 0):
    """hue in degrees -180..180, saturation and lightness -100..100"""
    h, s, v = rgb_to_hsv(_rgb(a) / 255)
    s = np.clip(s * (1 + saturation / 100), 0, 1)
    rgb = hsv_to_rgb(h + hue, s, v) * 255
    if lightness > 0:
        rgb = rgb + (255 - rgb) * lightness / 100
    elif lightness < 0:
        rgb = rgb * (1 + lightness / 100)
    return _put(a, rgb)


def grayscale(a):
    y = _rgb(a) @ np.array([0.299, 0.587, 0.114], np.float32)
    return _put(a, np.repeat(y[..., None], 3, -1))


def invert(a):
    return _put(a, 255 - _rgb(a))


def sepia(a):
    m = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]], np.float32)
    return _put(a, _rgb(a) @ m.T)


def posterize(a, levels: int = 4):
    levels = max(2, int(levels))
    step = 255 / (levels - 1)
    return _put(a, np.round(_rgb(a) / step) * step)


def threshold(a, level: int = 128):
    y = _rgb(a) @ np.array([0.299, 0.587, 0.114], np.float32)
    return _put(a, np.repeat(np.where(y >= level, 255, 0)[..., None], 3, -1))


def auto_contrast(a, cutoff: float = 0.5):
    rgb = np.asarray(ImageOps.autocontrast(Image.fromarray(a[..., :3].copy(), "RGB"), cutoff=cutoff))
    return _put(a, rgb.astype(np.float32))


def colour_balance(a, red: float = 0, green: float = 0, blue: float = 0):
    """-100..100 shifts per channel"""
    return _put(a, _rgb(a) + np.array([red, green, blue], np.float32) * 1.275)


def vibrance(a, amount: float = 30):
    rgb = _rgb(a)
    mx, avg = rgb.max(-1, keepdims=True), rgb.mean(-1, keepdims=True)
    k = (mx - avg) / 255 * (-amount / 100 * 3)
    return _put(a, rgb + (mx - rgb) * k)


# ---- filters ------------------------------------------------------------
def blur(a, radius: float = 3):
    return _pil(a, lambda im: im.filter(ImageFilter.GaussianBlur(radius)))


def sharpen(a, amount: float = 100, radius: float = 2):
    return _pil(a, lambda im: im.filter(ImageFilter.UnsharpMask(radius=radius, percent=int(amount), threshold=2)))


def reduce_noise(a, size: int = 3):
    size = max(3, int(size) | 1)
    return _pil(a, lambda im: im.filter(ImageFilter.MedianFilter(size)))


def pixelate(a, size: int = 10):
    size = max(2, int(size))
    h, w = a.shape[:2]
    small = Image.fromarray(a, "RGBA").resize((max(1, w // size), max(1, h // size)), Image.BOX)
    return np.asarray(small.resize((w, h), Image.NEAREST)).copy()


def emboss(a):
    return _pil(a, lambda im: im.filter(ImageFilter.EMBOSS))


def find_edges(a):
    return _pil(a, lambda im: im.filter(ImageFilter.FIND_EDGES))


def vignette(a, strength: float = 50):
    h, w = a.shape[:2]
    y, x = np.ogrid[:h, :w]
    d = np.sqrt(((x - w / 2) / (w / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2) / np.sqrt(2)
    k = 1 - (strength / 100) * np.clip(d, 0, 1) ** 2
    return _put(a, _rgb(a) * k[..., None])


def add_noise(a, amount: float = 10):
    rng = np.random.default_rng(1)
    return _put(a, _rgb(a) + rng.normal(0, amount * 1.28, a.shape[:2] + (1,)))


# ---- flood fill (scanline, works on spans, so it stays fast) ---------------
def fill_region(a: np.ndarray, x: int, y: int, tolerance: int = 32, contiguous: bool = True) -> np.ndarray:
    """Boolean mask of pixels similar to (x, y); connected to it when contiguous."""
    seed = a[y, x].astype(np.int16)
    similar = (np.abs(a.astype(np.int16) - seed).max(-1) <= tolerance)
    if not contiguous:
        return similar
    h, w = similar.shape
    done = np.zeros_like(similar)
    stack = [(y, x)]
    while stack:
        cy, cx = stack.pop()
        if done[cy, cx] or not similar[cy, cx]:
            continue
        ok = similar[cy] & ~done[cy]
        stops = np.flatnonzero(~ok[:cx])
        left = int(stops[-1]) + 1 if stops.size else 0
        stops = np.flatnonzero(~ok[cx:])
        right = cx + int(stops[0]) - 1 if stops.size else w - 1
        done[cy, left:right + 1] = True
        for ny in (cy - 1, cy + 1):
            if 0 <= ny < h:
                seg = similar[ny, left:right + 1] & ~done[ny, left:right + 1]
                if seg.any():
                    # one seed at the start of every run of fillable pixels
                    starts = np.flatnonzero(seg & ~np.concatenate(([False], seg[:-1])))
                    stack.extend((ny, left + int(s)) for s in starts)
    return done


ADJUSTMENTS = {   # menu name: (function, [(param, label, min, max, default)])
    "Brightness/Contrast…": (brightness_contrast, [("brightness", "Brightness", -100, 100, 0),
                                                    ("contrast", "Contrast", -100, 100, 0)]),
    "Hue/Saturation…": (hue_saturation, [("hue", "Hue", -180, 180, 0), ("saturation", "Saturation", -100, 100, 0),
                                         ("lightness", "Lightness", -100, 100, 0)]),
    "Colour Balance…": (colour_balance, [("red", "Cyan ↔ Red", -100, 100, 0), ("green", "Magenta ↔ Green", -100, 100, 0),
                                         ("blue", "Yellow ↔ Blue", -100, 100, 0)]),
    "Vibrance…": (vibrance, [("amount", "Vibrance", -100, 100, 30)]),
    "Posterize…": (posterize, [("levels", "Levels", 2, 32, 4)]),
    "Threshold…": (threshold, [("level", "Level", 1, 255, 128)]),
    "Auto Contrast": (auto_contrast, []),
    "Black and White": (grayscale, []),
    "Sepia": (sepia, []),
    "Invert": (invert, []),
    "Levels…": (levels, [("black", "Black point", 0, 254, 0), ("white", "White point", 1, 255, 255),
                         ("gamma", "Midtones (%)", 10, 400, 100)]),
    "Curves…": (curves, [("shadows", "Shadows", -100, 100, 0), ("midtones", "Midtones", -100, 100, 0),
                         ("highlights", "Highlights", -100, 100, 0)]),
    "Exposure…": (exposure, [("stops", "Exposure (tenths of a stop)", -40, 40, 0),
                             ("offset", "Offset", -100, 100, 0)]),
    "Photo Filter…": (photo_filter, [("warmth", "Cool ↔ Warm", -100, 100, 25), ("density", "Density (%)", 1, 100, 25)]),
}

FILTERS = {
    "Gaussian Blur…": (blur, [("radius", "Radius (px)", 1, 100, 4)]),
    "Sharpen…": (sharpen, [("amount", "Amount (%)", 10, 300, 100), ("radius", "Radius (px)", 1, 20, 2)]),
    "Reduce Noise…": (reduce_noise, [("size", "Strength", 3, 9, 3)]),
    "Add Noise…": (add_noise, [("amount", "Amount", 1, 100, 10)]),
    "Pixelate…": (pixelate, [("size", "Cell size (px)", 2, 100, 10)]),
    "Vignette…": (vignette, [("strength", "Strength", 0, 100, 50)]),
    "Emboss": (emboss, []),
    "Find Edges": (find_edges, []),
}
