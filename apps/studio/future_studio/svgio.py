"""SVG reading and writing for Future Vector.

Future Vector keeps drawings as plain SVG, so every file opens in browsers, Inkscape and other
illustration apps. The reader understands the parts of SVG that drawings normally use:
path (all commands, arcs included), rect, circle, ellipse, line, polyline, polygon, text/tspan,
image (embedded data: pictures only, never files or web addresses), g, nested svg, transforms,
style attributes, and linear and radial gradients (with stop opacity, href inheritance, both gradient
unit systems and gradientTransform). Gradients are kept in the shape's own box (0..1), like SVG's default.
"""
from __future__ import annotations

import base64
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QGradient, QLinearGradient, QPainterPath, QRadialGradient, QTransform

SVG_NS = "http://www.w3.org/2000/svg"
XLINK = "{http://www.w3.org/1999/xlink}href"
MAX_BYTES = 50 * 1024 * 1024


class SvgError(Exception):
    pass


@dataclass
class Gradient:
    """A gradient fill in the shape's bounding-box units (0..1)."""
    kind: str = "linear"                                  # linear | radial
    stops: list = field(default_factory=lambda: [(0.0, "#ffffff", 1.0), (1.0, "#000000", 1.0)])
    x1: float = 0.0
    y1: float = 0.0
    x2: float = 1.0
    y2: float = 0.0
    cx: float = 0.5
    cy: float = 0.5
    r: float = 0.5
    fx: float = 0.5
    fy: float = 0.5

    @classmethod
    def linear(cls, c1: str, c2: str, angle: float = 0.0, mid: str | None = None) -> "Gradient":
        a = math.radians(angle)
        dx, dy = math.cos(a) / 2, math.sin(a) / 2
        stops = [(0.0, c1, 1.0)] + ([(0.5, mid, 1.0)] if mid else []) + [(1.0, c2, 1.0)]
        return cls("linear", stops, 0.5 - dx, 0.5 - dy, 0.5 + dx, 0.5 + dy)

    @classmethod
    def radial(cls, c1: str, c2: str, mid: str | None = None) -> "Gradient":
        stops = [(0.0, c1, 1.0)] + ([(0.5, mid, 1.0)] if mid else []) + [(1.0, c2, 1.0)]
        return cls("radial", stops)

    @property
    def angle(self) -> float:
        return math.degrees(math.atan2(self.y2 - self.y1, self.x2 - self.x1))

    def first(self) -> str:
        return self.stops[0][1] if self.stops else "#000000"

    def last(self) -> str:
        return self.stops[-1][1] if self.stops else "#000000"

    def qgradient(self) -> QGradient:
        if self.kind == "radial":
            g = QRadialGradient(QPointF(self.cx, self.cy), self.r, QPointF(self.fx, self.fy))
        else:
            g = QLinearGradient(QPointF(self.x1, self.y1), QPointF(self.x2, self.y2))
        g.setCoordinateMode(QGradient.ObjectBoundingMode)
        for off, col, op in self.stops:
            c = QColor(col)
            c.setAlphaF(max(0.0, min(1.0, op)))
            g.setColorAt(max(0.0, min(1.0, off)), c)
        return g

    def brush(self) -> QBrush:
        return QBrush(self.qgradient())

    def css(self) -> str:
        """A Qt style-sheet gradient for swatches."""
        if self.kind == "radial":
            head = "qradialgradient(cx:0.5,cy:0.5,radius:0.6,fx:0.5,fy:0.5"
        else:
            head = f"qlineargradient(x1:{self.x1:.2f},y1:{self.y1:.2f},x2:{self.x2:.2f},y2:{self.y2:.2f}"
        return head + "".join(f",stop:{o:.3f} {c}" for o, c, _ in self.stops) + ")"


def fill_brush(fill) -> QBrush:
    if isinstance(fill, Gradient):
        return fill.brush()
    return QBrush(QColor(fill)) if fill else QBrush()


def solid(fill) -> str | None:
    """A plain colour for places that cannot show a gradient (text, strokes)."""
    return fill.first() if isinstance(fill, Gradient) else fill


@dataclass
class Shape:
    kind: str = "path"                    # path | text | image | group
    path: QPainterPath = field(default_factory=QPainterPath)
    fill: "str | Gradient | None" = "#000000"
    stroke: "str | Gradient | None" = None
    width: float = 1.0
    opacity: float = 1.0
    name: str = ""
    text: str = ""
    font: str = "sans-serif"
    size: float = 16.0
    bold: bool = False
    italic: bool = False
    transform: QTransform = field(default_factory=QTransform)   # text and image placement
    image: bytes = b""
    w: float = 0
    h: float = 0
    children: list["Shape"] = field(default_factory=list)


@dataclass
class Drawing:
    width: float = 1000
    height: float = 700
    shapes: list[Shape] = field(default_factory=list)
    background: str | None = None


# ---------------------------------------------------------------------------
# Colours, numbers, transforms
# ---------------------------------------------------------------------------
_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def parse_colour(v: str | None, gradients: dict | None = None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    if not v or v == "none" or v == "transparent":
        return None
    m = re.match(r"url\(\s*#([^)\s]+)\s*\)", v)
    if m:
        g = (gradients or {}).get(m.group(1), "#808080")
        return g.first() if isinstance(g, Gradient) else g if isinstance(g, str) else _raw_first(g)
    m = re.match(r"rgba?\(([^)]*)\)", v)
    if m:
        parts = [p.strip() for p in m.group(1).split(",")]
        vals = [round(float(p[:-1]) * 2.55) if p.endswith("%") else int(float(p)) for p in parts[:3]]
        return QColor(*[max(0, min(255, x)) for x in vals]).name()
    if v == "currentColor":
        return "#000000"
    c = QColor(v)
    return c.name() if c.isValid() else "#000000"


def parse_length(v: str | None, default: float = 0.0, ref: float = 100.0) -> float:
    if v is None:
        return default
    m = re.match(r"\s*(" + _NUM + r")\s*(px|pt|mm|cm|in|%|em)?", v)
    if not m:
        return default
    n = float(m.group(1))
    unit = m.group(2) or "px"
    return n * {"px": 1, "pt": 4 / 3, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96, "em": 16}.get(unit, 1) \
        if unit != "%" else n * ref / 100


def parse_transform(v: str | None) -> QTransform:
    t = QTransform()
    if not v:
        return t
    for name, args in re.findall(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)", v):
        a = [float(x) for x in re.findall(_NUM, args)]
        if name == "matrix" and len(a) == 6:
            m = QTransform(a[0], a[1], a[2], a[3], a[4], a[5])
        elif name == "translate":
            m = QTransform.fromTranslate(a[0] if a else 0, a[1] if len(a) > 1 else 0)
        elif name == "scale":
            m = QTransform.fromScale(a[0] if a else 1, a[1] if len(a) > 1 else (a[0] if a else 1))
        elif name == "rotate":
            m = QTransform()
            if len(a) == 3:
                m.translate(a[1], a[2])
                m.rotate(a[0])
                m.translate(-a[1], -a[2])
            elif a:
                m.rotate(a[0])
        elif name == "skewX" and a:
            m = QTransform(1, 0, math.tan(math.radians(a[0])), 1, 0, 0)
        elif name == "skewY" and a:
            m = QTransform(1, math.tan(math.radians(a[0])), 0, 1, 0, 0)
        else:
            continue
        t = m * t          # SVG applies the right-most transform first
    return t


def _fmt(n: float) -> str:
    s = f"{n:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# ---------------------------------------------------------------------------
# Path data
# ---------------------------------------------------------------------------
def _arc(path: QPainterPath, p0: QPointF, rx: float, ry: float, phi: float, large: bool, sweep: bool,
         p1: QPointF) -> None:
    """SVG elliptical arc as cubic Béziers (endpoint to centre parameterisation, SVG spec F.6)."""
    if rx == 0 or ry == 0:
        path.lineTo(p1)
        return
    rx, ry = abs(rx), abs(ry)
    cp, sp = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (p0.x() - p1.x()) / 2, (p0.y() - p1.y()) / 2
    x1, y1 = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1 * x1) / (rx * rx) + (y1 * y1) / (ry * ry)
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        co = -co
    cx1, cy1 = co * rx * y1 / ry, -co * ry * x1 / rx
    cx = cp * cx1 - sp * cy1 + (p0.x() + p1.x()) / 2
    cy = sp * cx1 + cp * cy1 + (p0.y() + p1.y()) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a
    t1 = ang(1, 0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    dt = ang((x1 - cx1) / rx, (y1 - cy1) / ry, (-x1 - cx1) / rx, (-y1 - cy1) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(1, int(math.ceil(abs(dt) / (math.pi / 2) - 1e-9)))
    step = dt / n
    k = 4 / 3 * math.tan(step / 4)

    def pt(t, ddx=0.0, ddy=0.0):
        x, y = rx * math.cos(t), ry * math.sin(t)
        return QPointF(cx + cp * x - sp * y + ddx, cy + sp * x + cp * y + ddy)
    t = t1
    for _ in range(n):
        t2 = t + step
        e1 = (-rx * math.sin(t), ry * math.cos(t))
        e2 = (-rx * math.sin(t2), ry * math.cos(t2))
        a = pt(t)
        b = pt(t2)
        c1 = QPointF(a.x() + k * (cp * e1[0] - sp * e1[1]), a.y() + k * (sp * e1[0] + cp * e1[1]))
        c2 = QPointF(b.x() - k * (cp * e2[0] - sp * e2[1]), b.y() - k * (sp * e2[0] + cp * e2[1]))
        path.cubicTo(c1, c2, b)
        t = t2


def parse_path(d: str) -> QPainterPath:
    path = QPainterPath()
    toks = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|" + _NUM, d or "")
    i, cmd = 0, None
    cur = QPointF(0, 0)
    start = QPointF(0, 0)
    last_c: QPointF | None = None      # last cubic control point (for S)
    last_q: QPointF | None = None      # last quadratic control point (for T)

    def num():
        nonlocal i
        v = float(toks[i])
        i += 1
        return v

    def flag():
        # arc flags may be written without separators, e.g. "a1 1 0 01 10 10"
        nonlocal i
        t = toks[i]
        if t[0] in "01" and len(t) > 1 and t[1] != ".":
            toks[i] = t[1:]
            return t[0] == "1"
        i += 1
        return float(t) != 0
    while i < len(toks):
        if re.match(r"[A-Za-z]", toks[i]):
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                path.closeSubpath()
                cur = QPointF(start)
                last_c = last_q = None
                continue
        if cmd is None:
            break
        rel = cmd.islower()
        c = cmd.upper()
        base = cur if rel else QPointF(0, 0)
        try:
            if c == "M":
                cur = QPointF(base.x() + num(), base.y() + num())
                path.moveTo(cur)
                start = QPointF(cur)
                cmd = "l" if rel else "L"            # further pairs are line-tos
                last_c = last_q = None
            elif c == "L":
                cur = QPointF(base.x() + num(), base.y() + num())
                path.lineTo(cur)
                last_c = last_q = None
            elif c == "H":
                cur = QPointF((cur.x() if rel else 0) + num(), cur.y())
                path.lineTo(cur)
                last_c = last_q = None
            elif c == "V":
                cur = QPointF(cur.x(), (cur.y() if rel else 0) + num())
                path.lineTo(cur)
                last_c = last_q = None
            elif c == "C":
                c1 = QPointF(base.x() + num(), base.y() + num())
                c2 = QPointF(base.x() + num(), base.y() + num())
                cur = QPointF(base.x() + num(), base.y() + num())
                path.cubicTo(c1, c2, cur)
                last_c, last_q = c2, None
            elif c == "S":
                c1 = cur * 2 - last_c if last_c is not None else QPointF(cur)
                c2 = QPointF(base.x() + num(), base.y() + num())
                cur = QPointF(base.x() + num(), base.y() + num())
                path.cubicTo(c1, c2, cur)
                last_c, last_q = c2, None
            elif c == "Q":
                q = QPointF(base.x() + num(), base.y() + num())
                cur = QPointF(base.x() + num(), base.y() + num())
                path.quadTo(q, cur)
                last_q, last_c = q, None
            elif c == "T":
                q = cur * 2 - last_q if last_q is not None else QPointF(cur)
                cur = QPointF(base.x() + num(), base.y() + num())
                path.quadTo(q, cur)
                last_q, last_c = q, None
            elif c == "A":
                rx, ry, phi = num(), num(), num()
                large, sweep = flag(), flag()
                end = QPointF(base.x() + num(), base.y() + num())
                _arc(path, cur, rx, ry, phi, large, sweep, end)
                cur = end
                last_c = last_q = None
            else:
                i += 1
        except (IndexError, ValueError):
            break
    return path


def path_to_d(path: QPainterPath) -> str:
    out = []
    i, n = 0, path.elementCount()
    first = None
    while i < n:
        e = path.elementAt(i)
        if e.type == QPainterPath.MoveToElement:
            out.append(f"M{_fmt(e.x)} {_fmt(e.y)}")
            first = (e.x, e.y)
            i += 1
        elif e.type == QPainterPath.LineToElement:
            if first is not None and (e.x, e.y) == first and i + 1 < n and \
                    path.elementAt(i + 1).type == QPainterPath.MoveToElement:
                out.append("Z")
            elif first is not None and (e.x, e.y) == first and i + 1 == n:
                out.append("Z")
            else:
                out.append(f"L{_fmt(e.x)} {_fmt(e.y)}")
            i += 1
        elif e.type == QPainterPath.CurveToElement and i + 2 < n:
            c2, p = path.elementAt(i + 1), path.elementAt(i + 2)
            out.append(f"C{_fmt(e.x)} {_fmt(e.y)} {_fmt(c2.x)} {_fmt(c2.y)} {_fmt(p.x)} {_fmt(p.y)}")
            i += 3
        else:
            i += 1
    return " ".join(out)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def _tag(el) -> str:
    return el.tag.split("}")[-1] if isinstance(el.tag, str) else ""


def _style(el, inherited: dict) -> dict:
    st = dict(inherited)
    for k in ("fill", "stroke", "stroke-width", "opacity", "fill-opacity", "font-size", "font-family",
              "font-weight", "font-style", "fill-rule", "display", "visibility", "stop-color", "stop-opacity"):
        if el.get(k) is not None:
            st[k] = el.get(k)
    for part in (el.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            st[k.strip()] = v.strip()
    return st


def _apply(shape: Shape, st: dict, t: QTransform, grads: dict) -> Shape:
    shape.fill = _paint(shape, st.get("fill", "#000000"), t, grads)
    shape.stroke = _paint(shape, st.get("stroke"), t, grads)
    scale = math.sqrt(abs(t.determinant())) or 1
    shape.width = parse_length(st.get("stroke-width"), 1.0) * scale
    try:
        shape.opacity = float(st.get("opacity", 1)) * float(st.get("_group_opacity", 1))
    except ValueError:
        shape.opacity = 1.0
    if st.get("fill-opacity") not in (None, "1") and shape.fill:
        try:
            shape.opacity *= float(st["fill-opacity"]) if not shape.stroke else 1
        except ValueError:
            pass
    return shape


def _frac(v: str | None, default: float) -> float:
    if v is None:
        return default
    v = v.strip()
    try:
        return float(v[:-1]) / 100 if v.endswith("%") else float(v)
    except ValueError:
        return default


def _raw_first(raw: dict) -> str:
    return raw["stops"][0][1] if raw.get("stops") else "#808080"


def _read_gradients(root) -> dict:
    """id -> raw gradient dict (attributes resolved through href chains)."""
    els = {el.get("id"): el for el in root.iter() if _tag(el) in ("linearGradient", "radialGradient") and el.get("id")}
    out: dict = {}

    def resolve(gid: str, depth: int = 0) -> dict | None:
        if gid in out:
            return out[gid]
        el = els.get(gid)
        if el is None or depth > 10:
            return None
        href = (el.get(XLINK) or el.get("href") or "").strip()
        parent = resolve(href[1:], depth + 1) if href.startswith("#") else None
        raw = dict(parent) if parent else {"attrs": {}, "stops": []}
        raw["attrs"] = dict(raw.get("attrs", {}))
        raw["kind"] = "radial" if _tag(el) == "radialGradient" else "linear"
        for k in ("x1", "y1", "x2", "y2", "cx", "cy", "r", "fx", "fy", "gradientUnits", "gradientTransform"):
            if el.get(k) is not None:
                raw["attrs"][k] = el.get(k)
        stops = []
        for st_el in el:
            if _tag(st_el) != "stop":
                continue
            st = _style(st_el, {})
            col = parse_colour(st.get("stop-color", "#000000")) or "#000000"
            try:
                op = float(st.get("stop-opacity", 1))
            except ValueError:
                op = 1.0
            stops.append((min(1.0, max(0.0, _frac(st_el.get("offset"), 0.0))), col, op))
        if stops:
            raw["stops"] = stops
        out[gid] = raw
        return raw
    for gid in els:
        resolve(gid)
    return {k: v for k, v in out.items() if v and v.get("stops")}


def _make_gradient(raw: dict, box: QRectF, t: QTransform) -> Gradient:
    """Turn a raw SVG gradient into one in the shape's box units. `box` is the shape's final bounding box and
    `t` the transform from the shape's own coordinates to the drawing."""
    a = raw["attrs"]
    gt = parse_transform(a.get("gradientTransform"))
    user = a.get("gradientUnits") == "userSpaceOnUse"
    g = Gradient(raw["kind"], list(raw["stops"]))
    bw, bh = box.width() or 1.0, box.height() or 1.0

    def pt(xk: str, yk: str, dx: float, dy: float) -> tuple[float, float]:
        if user:
            p = (gt * t).map(QPointF(parse_length(a.get(xk), dx * bw), parse_length(a.get(yk), dy * bh)))
            return (p.x() - box.left()) / bw, (p.y() - box.top()) / bh
        p = gt.map(QPointF(_frac(a.get(xk), dx), _frac(a.get(yk), dy)))
        return p.x(), p.y()
    if g.kind == "linear":
        g.x1, g.y1 = pt("x1", "y1", 0.0, 0.0)
        g.x2, g.y2 = pt("x2", "y2", 1.0, 0.0)
    else:
        g.cx, g.cy = pt("cx", "cy", 0.5, 0.5)
        a.setdefault("fx", a.get("cx"))
        a.setdefault("fy", a.get("cy"))
        if a.get("fx") is None:
            g.fx, g.fy = g.cx, g.cy
        else:
            g.fx, g.fy = pt("fx", "fy", 0.5, 0.5)
        if user:
            scale = math.sqrt(abs((gt * t).determinant())) or 1
            g.r = parse_length(a.get("r"), 0.5 * (bw + bh) / 2) * scale / ((bw + bh) / 2)
        else:
            g.r = _frac(a.get("r"), 0.5) * (math.sqrt(abs(gt.determinant())) or 1)
    return g


def _paint(shape: Shape, value: str | None, t: QTransform, grads: dict):
    """A fill or stroke value: a colour, None, or a Gradient for url(#id)."""
    m = re.match(r"url\(\s*#([^)\s]+)\s*\)", (value or "").strip())
    if m and m.group(1) in grads:
        raw = grads[m.group(1)]
        if shape.kind == "path" and not shape.path.isEmpty():
            return _make_gradient(raw, shape.path.boundingRect(), t)
        if raw["attrs"].get("gradientUnits") != "userSpaceOnUse":      # text: box units need no box
            return _make_gradient(raw, QRectF(0, 0, 1, 1), QTransform())
    return parse_colour(value, grads)


def read_svg(data: bytes | str) -> Drawing:
    if isinstance(data, str):
        data = data.encode()
    if len(data) > MAX_BYTES:
        raise SvgError("That SVG file is too large")
    if b"<!ENTITY" in data:
        raise SvgError("SVG files with entity definitions are not opened, for safety")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise SvgError(f"Not a readable SVG file: {exc}") from exc
    if _tag(root) != "svg":
        raise SvgError("Not an SVG file")
    vb = [float(x) for x in re.findall(_NUM, root.get("viewBox") or "")]
    w = parse_length(root.get("width"), vb[2] if len(vb) == 4 else 1000)
    h = parse_length(root.get("height"), vb[3] if len(vb) == 4 else 700)
    base = QTransform()
    if len(vb) == 4 and vb[2] > 0 and vb[3] > 0:
        w, h = vb[2], vb[3]                       # draw in viewBox units
        base = QTransform.fromTranslate(-vb[0], -vb[1])
    grads = _read_gradients(root)
    d = Drawing(w, h)
    kids = list(root)
    first = next((k for k in kids if _tag(k) not in ("desc", "title", "metadata", "defs")), None)
    if first is not None and _tag(first) == "rect" and first.get("id") == "background":
        d.background = parse_colour(_style(first, {}).get("fill"))
        root.remove(first)
    d.shapes = _read_children(root, {"fill": "#000000"}, base, grads)
    return d


def _read_children(parent, st: dict, t: QTransform, grads: dict) -> list[Shape]:
    out = []
    for el in parent:
        s = _read_el(el, st, t, grads)
        if s is not None:
            out.append(s)
    return out


def _read_el(el, inherited: dict, parent_t: QTransform, grads: dict) -> Shape | None:
    tag = _tag(el)
    if tag in ("defs", "metadata", "title", "desc", "style", "script", "clipPath", "mask", "symbol", "pattern",
               "linearGradient", "radialGradient", "filter", "marker"):
        return None
    st = _style(el, inherited)
    if st.get("display") == "none" or st.get("visibility") == "hidden":
        return None
    t = parse_transform(el.get("transform")) * parent_t
    g = lambda k, dflt=0.0: parse_length(el.get(k), dflt)  # noqa: E731
    path = QPainterPath()
    if tag in ("g", "svg", "a", "switch"):
        if tag == "svg":
            t = QTransform.fromTranslate(g("x"), g("y")) * t
        child_st = dict(st)
        if "opacity" in st:
            child_st["_group_opacity"] = float(inherited.get("_group_opacity", 1)) * float(st["opacity"])
            child_st.pop("opacity")
        kids = _read_children(el, child_st, t, grads)
        if not kids:
            return None
        return Shape(kind="group", children=kids, name=el.get("id") or "")
    if tag == "path":
        path = parse_path(el.get("d", ""))
        if st.get("fill-rule") == "evenodd":
            path.setFillRule(Qt.OddEvenFill)
    elif tag == "rect":
        r = QRectF(g("x"), g("y"), g("width"), g("height"))
        rx = g("rx", -1)
        ry = g("ry", -1)
        rx, ry = (ry if rx < 0 else rx), (rx if ry < 0 else ry)
        if rx > 0:
            path.addRoundedRect(r, rx, max(ry, 0))
        else:
            path.addRect(r)
    elif tag == "circle":
        path.addEllipse(QPointF(g("cx"), g("cy")), g("r"), g("r"))
    elif tag == "ellipse":
        path.addEllipse(QPointF(g("cx"), g("cy")), g("rx"), g("ry"))
    elif tag == "line":
        path.moveTo(g("x1"), g("y1"))
        path.lineTo(g("x2"), g("y2"))
        st.setdefault("fill", "none")
        st["fill"] = "none"
    elif tag in ("polyline", "polygon"):
        pts = [float(x) for x in re.findall(_NUM, el.get("points", ""))]
        if len(pts) >= 4:
            path.moveTo(pts[0], pts[1])
            for k in range(2, len(pts) - 1, 2):
                path.lineTo(pts[k], pts[k + 1])
            if tag == "polygon":
                path.closeSubpath()
    elif tag == "text":
        text = "".join(el.itertext()).strip()
        if not text:
            return None
        x = g("x")
        y = g("y")
        first_t = next((c for c in el if _tag(c) == "tspan" and c.get("x") is not None), None)
        if first_t is not None and el.get("x") is None:
            x, y = parse_length(first_t.get("x")), parse_length(first_t.get("y"))
        size = parse_length(st.get("font-size"), 16)
        s = Shape(kind="text", text=text, size=size, font=(st.get("font-family") or "sans-serif").split(",")[0]
                  .strip().strip("'\""), bold=st.get("font-weight") in ("bold", "600", "700", "800", "900"),
                  italic=st.get("font-style") == "italic", transform=QTransform.fromTranslate(x, y - size) * t,
                  name=el.get("id") or "")
        return _apply(s, st, t, grads)
    elif tag == "image":
        href = el.get("href") or el.get(XLINK) or ""
        m = re.match(r"data:image/[\w.+-]+;base64,(.*)", href.strip(), re.S)
        if not m:
            return None                       # never fetch files or web addresses named in a picture
        try:
            blob = base64.b64decode(re.sub(r"\s+", "", m.group(1)), validate=False)
        except ValueError:
            return None
        return Shape(kind="image", image=blob, w=g("width"), h=g("height"),
                     transform=QTransform.fromTranslate(g("x"), g("y")) * t, fill=None, name=el.get("id") or "")
    else:
        return None
    if path.isEmpty():
        return None
    s = Shape(kind="path", path=t.map(path), name=el.get("id") or "")
    s.path.setFillRule(path.fillRule())
    return _apply(s, st, t, grads)


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def _matrix(t: QTransform) -> str:
    return "matrix(" + " ".join(_fmt(v) if abs(v) >= 0.005 or v == 0 else f"{v:.4f}"
                                for v in (t.m11(), t.m12(), t.m21(), t.m22(), t.dx(), t.dy())) + ")"


def _write_gradient(defs, g: Gradient) -> str:
    gid = f"gradient{len(defs) + 1}"
    if g.kind == "radial":
        el = ET.SubElement(defs, "radialGradient", id=gid, cx=_fmt(g.cx), cy=_fmt(g.cy), r=_fmt(g.r))
        if abs(g.fx - g.cx) > 1e-4 or abs(g.fy - g.cy) > 1e-4:
            el.set("fx", _fmt(g.fx))
            el.set("fy", _fmt(g.fy))
    else:
        el = ET.SubElement(defs, "linearGradient", id=gid, x1=_fmt(g.x1), y1=_fmt(g.y1), x2=_fmt(g.x2),
                           y2=_fmt(g.y2))
    for off, col, op in g.stops:
        stop = ET.SubElement(el, "stop", offset=_fmt(off))
        stop.set("stop-color", col)
        if op < 1:
            stop.set("stop-opacity", _fmt(op))
    return f"url(#{gid})"


def _fill_value(defs, fill) -> str:
    if isinstance(fill, Gradient):
        return _write_gradient(defs, fill)
    return fill or "none"


def _write_shape(parent, s: Shape, defs=None) -> None:
    if defs is None:
        defs = ET.Element("defs")
    if s.kind == "group":
        g = ET.SubElement(parent, "g")
        if s.name:
            g.set("id", s.name)
        for c in s.children:
            _write_shape(g, c, defs)
        return
    if s.kind == "path":
        el = ET.SubElement(parent, "path", d=path_to_d(s.path))
        el.set("fill", _fill_value(defs, s.fill))
        if s.path.fillRule() == Qt.OddEvenFill:
            el.set("fill-rule", "evenodd")
    elif s.kind == "text":
        el = ET.SubElement(parent, "text")
        el.set("transform", _matrix(QTransform.fromTranslate(0, s.size) * s.transform))
        el.set("font-family", s.font)
        el.set("font-size", _fmt(s.size))
        if s.bold:
            el.set("font-weight", "bold")
        if s.italic:
            el.set("font-style", "italic")
        el.set("fill", _fill_value(defs, s.fill))
        lines = s.text.split("\n")
        if len(lines) == 1:
            el.text = s.text
        else:
            for k, line in enumerate(lines):
                ts = ET.SubElement(el, "tspan", x="0", dy="0" if k == 0 else _fmt(s.size * 1.2))
                ts.text = line
    elif s.kind == "image":
        mime = "image/png" if s.image[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg" if s.image[:2] == b"\xff\xd8" \
            else "image/svg+xml" if b"<svg" in s.image[:512] else "image/png"
        el = ET.SubElement(parent, "image", width=_fmt(s.w), height=_fmt(s.h),
                           href=f"data:{mime};base64," + base64.b64encode(s.image).decode())
        el.set("transform", _matrix(s.transform))
        el.set("preserveAspectRatio", "none")
    else:
        return
    if s.name:
        el.set("id", s.name)
    if s.kind != "image":
        if s.stroke:
            el.set("stroke", _fill_value(defs, s.stroke))
            el.set("stroke-width", _fmt(s.width))
            el.set("stroke-linejoin", "round")
            el.set("stroke-linecap", "round")
    if s.opacity < 1:
        el.set("opacity", _fmt(s.opacity))


def write_svg(d: Drawing) -> str:
    ET.register_namespace("", SVG_NS)
    root = ET.Element("svg", xmlns=SVG_NS, version="1.1", width=_fmt(d.width), height=_fmt(d.height),
                      viewBox=f"0 0 {_fmt(d.width)} {_fmt(d.height)}")
    ET.SubElement(root, "desc").text = "Made with Future Vector"
    if d.background:
        ET.SubElement(root, "rect", width="100%", height="100%", fill=d.background, id="background")
    defs = ET.Element("defs")
    for s in d.shapes:
        _write_shape(root, s, defs)
    if len(defs):
        root.insert(1, defs)
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")
