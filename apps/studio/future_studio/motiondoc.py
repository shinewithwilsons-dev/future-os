"""Future Motion model: compositions of animated layers, keyframes with easing, frame rendering and export.

.mymotion is a ZIP archive: mimetype, motion.json and media/<key> (pictures used by image layers).
Times are in seconds, positions in composition pixels (the layer's centre), scale in %, rotation in degrees,
opacity and reveal in %.
"""
from __future__ import annotations

import copy
import json
import math
import shutil
import subprocess
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPolygonF)

MIME = "application/x-future-mymotion"
PROPS = ["x", "y", "scale", "rotation", "opacity", "reveal", "blur"]
PROP_LABELS = {"x": "Position X", "y": "Position Y", "scale": "Scale %", "rotation": "Rotation °",
               "opacity": "Opacity %", "reveal": "Reveal %", "blur": "Blur px"}
EASES = ["Linear", "Ease in", "Ease out", "Ease in and out", "Overshoot", "Bounce", "Hold"]
KINDS = ["text", "rect", "ellipse", "star", "image", "solid"]
EXPORTS = {   # suffix: (label, ffmpeg output args, keeps transparency)
    ".mp4": ("MP4 video (H.264)", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium",
                                   "-movflags", "+faststart"], False),
    ".webm": ("WebM with transparency (VP9)", ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0",
                                               "-crf", "30", "-row-mt", "1"], True),
    ".mov": ("QuickTime with transparency (ProRes 4444)", ["-c:v", "prores_ks", "-profile:v", "4",
                                                           "-pix_fmt", "yuva444p10le"], True),
    ".gif": ("Animated GIF", [], True),
}


class MotionError(Exception):
    pass


def _id() -> str:
    return uuid.uuid4().hex[:10]


# ---------------------------------------------------------------- easing
def ease(kind: str, u: float) -> float:
    u = min(max(u, 0.0), 1.0)
    if kind == "Ease in":
        return u ** 3
    if kind == "Ease out":
        return 1 - (1 - u) ** 3
    if kind == "Ease in and out":
        return 4 * u ** 3 if u < 0.5 else 1 - (-2 * u + 2) ** 3 / 2
    if kind == "Overshoot":
        c1 = 1.70158 * 1.2
        c3 = c1 + 1
        return 1 + c3 * (u - 1) ** 3 + c1 * (u - 1) ** 2
    if kind == "Bounce":
        n, d = 7.5625, 2.75
        if u < 1 / d:
            return n * u * u
        if u < 2 / d:
            u -= 1.5 / d
            return n * u * u + 0.75
        if u < 2.5 / d:
            u -= 2.25 / d
            return n * u * u + 0.9375
        u -= 2.625 / d
        return n * u * u + 0.984375
    if kind == "Hold":
        return 0.0 if u < 1 else 1.0
    return u


@dataclass
class Prop:
    value: float = 0.0
    keys: list[list] = field(default_factory=list)      # [time, value, ease-into-next]

    @property
    def animated(self) -> bool:
        return bool(self.keys)

    def at(self, t: float) -> float:
        k = self.keys
        if not k:
            return self.value
        if t <= k[0][0]:
            return k[0][1]
        if t >= k[-1][0]:
            return k[-1][1]
        for a, b in zip(k, k[1:]):
            if a[0] <= t <= b[0]:
                span = b[0] - a[0]
                u = (t - a[0]) / span if span > 0 else 1.0
                return a[1] + (b[1] - a[1]) * ease(a[2], u)
        return k[-1][1]

    def key_index(self, t: float, tol: float = 1e-3) -> int:
        for i, k in enumerate(self.keys):
            if abs(k[0] - t) <= tol:
                return i
        return -1

    def set(self, t: float, v: float, ease_kind: str | None = None) -> None:
        """Set the value at time t: a keyframe when animated, otherwise the fixed value."""
        if not self.keys:
            self.value = v
            return
        i = self.key_index(t)
        if i >= 0:
            self.keys[i][1] = v
            if ease_kind:
                self.keys[i][2] = ease_kind
        else:
            self.keys.append([t, v, ease_kind or "Ease in and out"])
            self.keys.sort(key=lambda k: k[0])

    def add_key(self, t: float, v: float | None = None, ease_kind: str = "Ease in and out") -> None:
        v = self.at(t) if v is None else v
        i = self.key_index(t)
        if i >= 0:
            self.keys[i][1] = v
            self.keys[i][2] = ease_kind
        else:
            self.keys.append([t, v, ease_kind])
            self.keys.sort(key=lambda k: k[0])

    def remove_key(self, t: float) -> None:
        i = self.key_index(t)
        if i >= 0:
            v = self.keys[i][1]
            del self.keys[i]
            if not self.keys:
                self.value = v


def default_props(x: float, y: float) -> dict[str, Prop]:
    return {"x": Prop(x), "y": Prop(y), "scale": Prop(100.0), "rotation": Prop(0.0), "opacity": Prop(100.0),
            "reveal": Prop(100.0), "blur": Prop(0.0)}


@dataclass
class MLayer:
    kind: str
    name: str = ""
    start: float = 0.0
    end: float = 5.0
    props: dict = field(default_factory=dict)
    w: float = 400.0
    h: float = 200.0
    text: str = "Title"
    font: str = "Inter"
    size: float = 96.0
    bold: bool = True
    italic: bool = False
    align: str = "centre"
    colour: str = "#ffffff"
    fill: str = "#f26b3a"
    fill2: str = ""                  # gradient end colour (empty = flat)
    stroke: str = ""
    stroke_w: float = 0.0
    radius: float = 0.0
    points: int = 5                  # star points
    image: str = ""
    shadow: bool = False
    visible: bool = True
    id: str = field(default_factory=_id)

    def prop(self, name: str) -> Prop:
        return self.props[name]

    def value(self, name: str, t: float) -> float:
        return self.props[name].at(t)

    def key_times(self) -> list[float]:
        return sorted({k[0] for p in self.props.values() for k in p.keys})


class Comp:
    def __init__(self, w: int = 1920, h: int = 1080, fps: int = 30, duration: float = 5.0,
                 bg: str = "#14161c") -> None:
        self.w, self.h, self.fps, self.duration = w, h, fps, duration
        self.bg = bg                   # "" = transparent
        self.layers: list[MLayer] = []
        self.media: dict[str, bytes] = {}
        self._images: dict[str, QImage] = {}
        self.title = ""

    # ---- layers
    def add(self, kind: str, **kw) -> MLayer:
        kw.setdefault("end", self.duration)
        L = MLayer(kind, **kw)
        if not L.props:
            L.props = default_props(self.w / 2, self.h / 2)
        if not L.name:
            n = sum(1 for o in self.layers if o.kind == kind) + 1
            L.name = {"text": "Text", "rect": "Rectangle", "ellipse": "Ellipse", "star": "Star", "image": "Picture",
                      "solid": "Background"}[kind] + f" {n}"
        if kind == "solid":
            L.w, L.h = self.w, self.h
            self.layers.insert(0, L)
        else:
            self.layers.append(L)
        return L

    def add_media(self, path: str | Path) -> str:
        data = Path(path).read_bytes()
        img = QImage()
        if not img.loadFromData(data):
            raise MotionError(f"{Path(path).name} isn't a picture Future Motion can read.")
        key = _id() + Path(path).suffix.lower()
        self.media[key] = data
        return key

    def image(self, key: str) -> QImage | None:
        if key not in self._images and key in self.media:
            img = QImage()
            img.loadFromData(self.media[key])
            self._images[key] = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        return self._images.get(key)

    def find(self, lid: str) -> MLayer | None:
        return next((L for L in self.layers if L.id == lid), None)

    def frames(self) -> int:
        return max(1, int(round(self.duration * self.fps)))

    # ---- drawing
    def layer_size(self, L: MLayer) -> QSize:
        if L.kind == "text":
            f = self.font_for(L)
            fm = QFontMetricsF(f)
            lines = L.text.split("\n") or [""]
            w = max(fm.horizontalAdvance(s) for s in lines)
            return QSize(int(w) + 2, int(fm.lineSpacing() * len(lines)) + 2)
        if L.kind == "image":
            img = self.image(L.image)
            if img is not None and (L.w <= 0 or L.h <= 0):
                return img.size()
        return QSize(int(L.w), int(L.h))

    @staticmethod
    def font_for(L: MLayer) -> QFont:
        f = QFont(L.font)
        f.setPixelSize(max(1, int(L.size)))
        f.setBold(L.bold)
        f.setItalic(L.italic)
        return f

    def layer_bounds(self, L: MLayer, t: float) -> QRectF:
        """Where the layer is on screen at time t (without rotation), for hit-testing and handles."""
        sz = self.layer_size(L)
        s = L.value("scale", t) / 100
        w, h = sz.width() * s, sz.height() * s
        return QRectF(L.value("x", t) - w / 2, L.value("y", t) - h / 2, w, h)

    def render(self, t: float, scale: float = 1.0, transparent: bool = False) -> QImage:
        img = QImage(max(1, int(self.w * scale)), max(1, int(self.h * scale)), QImage.Format_ARGB32_Premultiplied)
        if transparent or not self.bg:
            img.fill(Qt.transparent)
        else:
            img.fill(QColor(self.bg))
        p = QPainter(img)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        p.scale(scale, scale)
        for L in self.layers:
            if L.visible and L.start <= t < L.end + 1e-9:
                self.draw_layer(p, L, t, scale)
        p.end()
        return img

    def draw_layer(self, p: QPainter, L: MLayer, t: float, scale: float = 1.0) -> None:
        op = max(0.0, min(1.0, L.value("opacity", t) / 100))
        if op <= 0:
            return
        blur = max(0.0, L.value("blur", t))
        if blur >= 0.5:
            # draw the layer alone at its own scale, blur it, then put it in place
            pad = int(blur * 3) + 2
            src = QImage(max(1, int(self.w * scale)) + 0, max(1, int(self.h * scale)), QImage.Format_ARGB32_Premultiplied)
            src.fill(Qt.transparent)
            q = QPainter(src)
            q.setRenderHints(p.renderHints())
            q.scale(scale, scale)
            self._draw_plain(q, L, t)
            q.end()
            src = _blur(src, blur * scale, pad)
            p.save()
            p.resetTransform()
            p.setOpacity(op)
            p.drawImage(0, 0, src)
            p.restore()
            return
        p.save()
        p.setOpacity(op)
        self._draw_plain(p, L, t)
        p.restore()

    def _draw_plain(self, p: QPainter, L: MLayer, t: float) -> None:
        sz = self.layer_size(L)
        w, h = float(sz.width()), float(sz.height())
        p.translate(L.value("x", t), L.value("y", t))
        p.rotate(L.value("rotation", t))
        s = L.value("scale", t) / 100
        p.scale(s, s)
        r = QRectF(-w / 2, -h / 2, w, h)
        reveal = max(0.0, min(1.0, L.value("reveal", t) / 100))
        if L.kind == "text":
            self._draw_text(p, L, r, reveal)
            return
        if reveal < 1:                 # shapes and pictures wipe in from the left
            p.setClipRect(QRectF(r.x(), r.y() - 2, r.width() * reveal, r.height() + 4))
        if L.shadow:
            p.save()
            p.translate(w * 0.02 + 6, h * 0.02 + 6)
            self._shape(p, L, r, shadow=True)
            p.restore()
        self._shape(p, L, r)

    def _brush(self, L: MLayer, r: QRectF) -> QBrush:
        if L.fill2:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, QColor(L.fill))
            g.setColorAt(1, QColor(L.fill2))
            return QBrush(g)
        return QBrush(QColor(L.fill)) if L.fill else QBrush(Qt.NoBrush)

    def _shape(self, p: QPainter, L: MLayer, r: QRectF, shadow: bool = False) -> None:
        if L.kind == "image":
            img = self.image(L.image)
            if img is None:
                p.fillRect(r, QColor("#555"))
                return
            if shadow:
                p.fillRect(r, QColor(0, 0, 0, 90))
                return
            p.drawImage(r, img)
            return
        pen = QPen(QColor(L.stroke), L.stroke_w) if L.stroke and L.stroke_w > 0 and not shadow else QPen(Qt.NoPen)
        p.setPen(pen)
        p.setBrush(QColor(0, 0, 0, 90) if shadow else self._brush(L, r))
        if L.kind in ("rect", "solid"):
            if L.radius > 0:
                p.drawRoundedRect(r, L.radius, L.radius)
            else:
                p.drawRect(r)
        elif L.kind == "ellipse":
            p.drawEllipse(r)
        elif L.kind == "star":
            p.drawPolygon(star_polygon(r, max(3, L.points)))

    def _draw_text(self, p: QPainter, L: MLayer, r: QRectF, reveal: float) -> None:
        text = L.text
        n = len(text)
        shown = text[: int(math.ceil(n * reveal - 1e-9))] if reveal < 1 else text
        f = self.font_for(L)
        p.setFont(f)
        fm = QFontMetricsF(f)
        lines = shown.split("\n")
        full_lines = text.split("\n")
        y = r.y() + fm.ascent()
        for i, line in enumerate(lines):
            full = full_lines[i] if i < len(full_lines) else line
            fw = fm.horizontalAdvance(full)
            x = {"left": r.x(), "right": r.right() - fw}.get(L.align, r.x() + (r.width() - fw) / 2)
            path = QPainterPath()
            path.addText(QPointF(x, y), f, line)
            if L.shadow:
                p.fillPath(path.translated(L.size * 0.04 + 2, L.size * 0.05 + 2), QColor(0, 0, 0, 120))
            if L.stroke and L.stroke_w > 0:
                p.strokePath(path, QPen(QColor(L.stroke), L.stroke_w * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if L.fill2:
                g = QLinearGradient(QPointF(0, r.top()), QPointF(0, r.bottom()))
                g.setColorAt(0, QColor(L.colour))
                g.setColorAt(1, QColor(L.fill2))
                p.fillPath(path, QBrush(g))
            else:
                p.fillPath(path, QColor(L.colour))
            y += fm.lineSpacing()

    # ---- undo and files
    def snapshot(self) -> dict:
        return {"json": self.to_json(), "media": dict(self.media)}

    def restore(self, snap: dict) -> None:
        other = Comp.from_json(snap["json"])
        self.__dict__.update({k: v for k, v in other.__dict__.items() if k not in ("media", "_images")})
        self.media = dict(snap["media"])

    def to_json(self) -> dict:
        layers = []
        for L in self.layers:
            d = asdict(L)
            d["props"] = {k: {"value": p.value, "keys": [list(k_) for k_ in p.keys]} for k, p in L.props.items()}
            layers.append(d)
        return {"format": "mymotion", "version": 1, "w": self.w, "h": self.h, "fps": self.fps,
                "duration": self.duration, "bg": self.bg, "title": self.title, "layers": layers}

    @classmethod
    def from_json(cls, d: dict) -> "Comp":
        c = cls(int(d["w"]), int(d["h"]), int(d.get("fps", 30)), float(d.get("duration", 5)), d.get("bg", "#000000"))
        c.title = d.get("title", "")
        allowed = set(MLayer.__dataclass_fields__)
        for ld in d.get("layers", []):
            ld = {k: v for k, v in ld.items() if k in allowed}
            props = ld.pop("props", {})
            if ld.get("kind") not in KINDS:
                continue
            L = MLayer(**ld)
            L.props = default_props(c.w / 2, c.h / 2)
            for k, pd in props.items():
                if k in L.props:
                    L.props[k] = Prop(float(pd.get("value", 0)),
                                      [[float(a), float(b), e if e in EASES else "Linear"] for a, b, e in pd.get("keys", [])])
            c.layers.append(L)
        return c

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        used = {L.image for L in self.layers if L.kind == "image" and L.image}
        tmp = path.with_name(path.name + ".part")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(zipfile.ZipInfo("mimetype"), MIME, compress_type=zipfile.ZIP_STORED)
            z.writestr("motion.json", json.dumps(self.to_json(), indent=1))
            for k in used:
                if k in self.media:
                    z.writestr(f"media/{k}", self.media[k], compress_type=zipfile.ZIP_STORED)
        tmp.replace(path)
        return path

    @classmethod
    def load(cls, path: str | Path) -> "Comp":
        path = Path(path)
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise MotionError(f"{path.name} isn't a Future Motion file ({e}).") from e
        with z:
            names = set(z.namelist())
            if "mimetype" not in names or z.read("mimetype").decode(errors="replace").strip() != MIME:
                raise MotionError(f"{path.name} isn't a Future Motion file.")
            c = cls.from_json(json.loads(z.read("motion.json")))
            for n in names:
                if n.startswith("media/") and "/" not in n[6:] and ".." not in n:
                    c.media[n[6:]] = z.read(n)
        return c


def star_polygon(r: QRectF, points: int, inner: float = 0.45) -> QPolygonF:
    cx, cy = r.center().x(), r.center().y()
    rx, ry = r.width() / 2, r.height() / 2
    pts = []
    for i in range(points * 2):
        a = -math.pi / 2 + i * math.pi / points
        k = 1.0 if i % 2 == 0 else inner
        pts.append(QPointF(cx + math.cos(a) * rx * k, cy + math.sin(a) * ry * k))
    return QPolygonF(pts)


def _blur(img: QImage, radius: float, pad: int) -> QImage:
    from PIL import Image, ImageFilter
    w, h = img.width(), img.height()
    rgba = img.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    im = Image.frombuffer("RGBA", (w, h), bytes(rgba.constBits())[: rgba.bytesPerLine() * h], "raw", "RGBA",
                          rgba.bytesPerLine(), 1)
    im = im.filter(ImageFilter.GaussianBlur(radius))
    out = QImage(im.tobytes(), w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).copy()
    return out.convertToFormat(QImage.Format_ARGB32_Premultiplied)


# ---------------------------------------------------------------- animation presets
def _put(prop: Prop, keys: list) -> None:
    """Merge a preset's keys into a property, replacing only keys inside the preset's own time span,
    so an 'in' and an 'out' animation on the same property live side by side."""
    lo, hi = min(k[0] for k in keys) - 1e-6, max(k[0] for k in keys) + 1e-6
    kept = [k for k in prop.keys if not lo <= k[0] <= hi]
    prop.keys = sorted(kept + [[max(0.0, round(k[0], 4)), k[1], k[2]] for k in keys], key=lambda k: k[0])


def apply_preset(c: Comp, L: MLayer, name: str, t: float, dur: float = 0.8) -> None:
    """Add keyframes for a ready-made animation starting (in) or ending (out) at time t."""
    ref = t - dur if name in PRESETS_OUT else t + dur * 1.4    # the resting values, outside this animation
    x, y = L.value("x", ref), L.value("y", ref)
    sc, op = L.value("scale", ref) or 100, L.value("opacity", ref) or 100
    P = L.props
    if name == "Fade in":
        _put(P["opacity"], [[t, 0, "Ease out"], [t + dur, op, "Linear"]])
    elif name == "Fade out":
        _put(P["opacity"], [[t - dur, op, "Ease in"], [t, 0, "Linear"]])
    elif name in ("Slide in from left", "Slide in from right"):
        off = -(c.w * 0.6) if "left" in name else c.w * 0.6
        _put(P["x"], [[t, x + off, "Ease out"], [t + dur, x, "Linear"]])
        _put(P["opacity"], [[t, 0, "Ease out"], [t + dur * 0.6, op, "Linear"]])
    elif name == "Rise up":
        _put(P["y"], [[t, y + c.h * 0.12, "Ease out"], [t + dur, y, "Linear"]])
        _put(P["opacity"], [[t, 0, "Ease out"], [t + dur * 0.7, op, "Linear"]])
    elif name == "Drop in":
        _put(P["y"], [[t, -c.h * 0.3, "Bounce"], [t + dur * 1.4, y, "Linear"]])
    elif name == "Pop in":
        _put(P["scale"], [[t, 0, "Overshoot"], [t + dur, sc, "Linear"]])
        _put(P["opacity"], [[t, 0, "Linear"], [t + dur * 0.3, op, "Linear"]])
    elif name == "Spin in":
        _put(P["rotation"], [[t, -180, "Ease out"], [t + dur, 0, "Linear"]])
        _put(P["scale"], [[t, 20, "Ease out"], [t + dur, sc, "Linear"]])
        _put(P["opacity"], [[t, 0, "Linear"], [t + dur * 0.5, op, "Linear"]])
    elif name == "Typewriter":
        n = max(1, len(L.text)) if L.kind == "text" else 20
        _put(P["reveal"], [[t, 0, "Linear"], [t + max(dur, n * 0.05), 100, "Linear"]])
    elif name == "Wipe in":
        _put(P["reveal"], [[t, 0, "Ease in and out"], [t + dur, 100, "Linear"]])
    elif name == "Focus in (blur)":
        _put(P["blur"], [[t, 30, "Ease out"], [t + dur, 0, "Linear"]])
        _put(P["opacity"], [[t, 0, "Ease out"], [t + dur * 0.6, op, "Linear"]])
    elif name == "Pulse":
        _put(P["scale"], [[t, sc, "Ease in and out"], [t + dur / 2, sc * 1.12, "Ease in and out"], [t + dur, sc, "Linear"]])
    elif name == "Slide out to right":
        _put(P["x"], [[t - dur, x, "Ease in"], [t, x + c.w * 0.6, "Linear"]])
    elif name == "Shrink out":
        _put(P["scale"], [[t - dur, sc, "Ease in"], [t, 0, "Linear"]])
        _put(P["opacity"], [[t - dur * 0.3, op, "Linear"], [t, 0, "Linear"]])
    else:
        raise MotionError(f"Unknown animation {name}")


PRESETS_IN = ["Fade in", "Slide in from left", "Slide in from right", "Rise up", "Drop in", "Pop in", "Spin in",
              "Typewriter", "Wipe in", "Focus in (blur)", "Pulse"]
PRESETS_OUT = ["Fade out", "Slide out to right", "Shrink out"]


# ---------------------------------------------------------------- templates
def template(kind: str) -> Comp:
    c = Comp()
    if kind == "blank":
        return c
    if kind == "title":
        c.bg = "#101216"
        c.duration = 5.0
        bar = c.add("rect", w=900, h=10, fill="#f26b3a", fill2="#ffb74d")
        bar.props["y"].value = c.h / 2 + 90
        apply_preset(c, bar, "Wipe in", 0.4, 0.7)
        t = c.add("text", text="Future OS", size=150)
        t.props["y"].value = c.h / 2 - 20
        apply_preset(c, t, "Rise up", 0.0, 0.9)
        s = c.add("text", text="Better. Faster. Yours.", size=54, bold=False, colour="#cfd8dc")
        s.props["y"].value = c.h / 2 + 160
        apply_preset(c, s, "Fade in", 1.0, 0.8)
        for L in (t, s, bar):
            apply_preset(c, L, "Fade out", c.duration, 0.6)
    elif kind == "lower third":
        c.bg = ""
        c.duration = 6.0
        box = c.add("rect", w=760, h=150, fill="#f26b3a", radius=10)
        box.props["x"].value, box.props["y"].value = 120 + 380, c.h - 210
        apply_preset(c, box, "Wipe in", 0.0, 0.6)
        name = c.add("text", text="Sam Taylor", size=64, align="left")
        name.props["x"].value, name.props["y"].value = 160 + 170, c.h - 240
        apply_preset(c, name, "Slide in from left", 0.3, 0.7)
        role = c.add("text", text="Designer, Future OS", size=36, bold=False, colour="#ffe0d2", align="left")
        role.props["x"].value, role.props["y"].value = 160 + 170, c.h - 175
        apply_preset(c, role, "Fade in", 0.7, 0.6)
        for L in (box, name, role):
            apply_preset(c, L, "Fade out", c.duration, 0.5)
    elif kind == "logo":
        c.bg = "#0b0d12"
        c.duration = 4.0
        ring = c.add("ellipse", w=360, h=360, fill="", stroke="#f26b3a", stroke_w=18)
        ring.props["y"].value = c.h / 2 - 60
        apply_preset(c, ring, "Pop in", 0.0, 0.8)
        star = c.add("star", w=200, h=200, fill="#ffb74d", points=5)
        star.props["y"].value = c.h / 2 - 60
        apply_preset(c, star, "Spin in", 0.4, 0.9)
        word = c.add("text", text="FUTURE", size=110)
        word.props["y"].value = c.h / 2 + 230
        apply_preset(c, word, "Focus in (blur)", 1.0, 0.8)
    elif kind == "countdown":
        c.bg = "#14161c"
        c.duration = 3.0
        for i, n in enumerate(("3", "2", "1")):
            L = c.add("text", text=n, size=420, start=float(i), end=float(i + 1))
            L.props["y"].value = c.h / 2
            apply_preset(c, L, "Pop in", float(i), 0.5)
            apply_preset(c, L, "Fade out", float(i + 1), 0.25)
    elif kind == "social":
        c.w, c.h = 1080, 1080
        c.bg = "#1b1f2a"
        c.duration = 5.0
        bg = c.add("rect", w=900, h=900, fill="#f26b3a", fill2="#7e57c2", radius=60)
        bg.props["x"].value = bg.props["y"].value = 540
        apply_preset(c, bg, "Pop in", 0.0, 0.7)
        t = c.add("text", text="New post!", size=130)
        t.props["x"].value, t.props["y"].value = 540, 470
        apply_preset(c, t, "Typewriter", 0.6, 0.6)
        s = c.add("text", text="Tap to see more", size=56, bold=False, colour="#ffe0d2")
        s.props["x"].value, s.props["y"].value = 540, 620
        apply_preset(c, s, "Rise up", 1.4, 0.7)
    else:
        raise MotionError(f"Unknown template {kind}")
    return c


TEMPLATES = {"blank": "Blank 1920 × 1080", "title": "Title card", "lower third": "Lower third (transparent)",
             "logo": "Logo reveal", "countdown": "Countdown 3-2-1", "social": "Square social post"}


# ---------------------------------------------------------------- export
def export(c: Comp, path: str | Path, progress=None, start: float = 0.0, end: float | None = None) -> Path:
    """Render every frame and encode with ffmpeg (or write numbered PNGs when the suffix is .png)."""
    path = Path(path)
    end = c.duration if end is None else end
    n = max(1, int(round((end - start) * c.fps)))
    suffix = path.suffix.lower()
    if suffix == ".png":
        stem = path.with_suffix("")
        for i in range(n):
            c.render(start + i / c.fps, transparent=not c.bg).save(f"{stem}_{i + 1:05d}.png")
            if progress and not progress(i + 1, n):
                raise MotionError("Export cancelled.")
        return path
    if suffix not in EXPORTS:
        raise MotionError(f"Can't export {suffix}; use " + ", ".join(list(EXPORTS) + [".png"]) + ".")
    exe = shutil.which("ffmpeg")
    if not exe:
        raise MotionError("ffmpeg is missing, so videos can't be made.")
    _label, args, alpha = EXPORTS[suffix]
    w, h = c.w - c.w % 2, c.h - c.h % 2
    tmp = path.with_name(path.stem + ".part" + suffix)
    cmd = [exe, "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{w}x{h}",
           "-r", str(c.fps), "-i", "-"]
    if suffix == ".gif":
        gw = min(w, 960)
        cmd += ["-filter_complex", f"[0:v]fps={min(c.fps, 25)},scale={gw}:-1:flags=lanczos,split[a][b];"
                                   "[a]palettegen=reserve_transparent=1[p];[b][p]paletteuse=dither=bayer", str(tmp)]
    else:
        cmd += args + [str(tmp)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(n):
            img = c.render(start + i / c.fps, transparent=alpha and not c.bg)
            if not alpha or c.bg:
                img = img.convertToFormat(QImage.Format_ARGB32)
            else:
                img = img.convertToFormat(QImage.Format_ARGB32)     # straight alpha for the encoder
            if img.width() != w or img.height() != h:
                img = img.copy(0, 0, w, h)
            proc.stdin.write(bytes(img.constBits())[: w * h * 4] if img.bytesPerLine() == w * 4 else
                             b"".join(bytes(img.constScanLine(y))[: w * 4] for y in range(h)))
            if progress and not progress(i + 1, n):
                proc.kill()
                raise MotionError("Export cancelled.")
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise MotionError(f"Couldn't make the video: {err.strip().splitlines()[-1] if err.strip() else 'ffmpeg failed'}")
    except BrokenPipeError:
        err = proc.stderr.read().decode(errors="replace")
        proc.wait()
        raise MotionError(f"Couldn't make the video: {err.strip()[-300:]}")
    finally:
        if proc.poll() is None:
            proc.kill()
    tmp.replace(path)
    return path


def duplicate_layer(c: Comp, L: MLayer) -> MLayer:
    n = copy.deepcopy(L)
    n.id = _id()
    n.name = L.name + " copy"
    c.layers.insert(c.layers.index(L) + 1, n)
    return n
