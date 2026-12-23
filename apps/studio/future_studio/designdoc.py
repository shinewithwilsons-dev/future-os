"""Future Design model: screens (artboards) of shapes, text and pictures, reusable components, and
clickable prototype links between screens.

.mydesign is a ZIP archive: mimetype, design.json and media/<key> (pictures). Positions are in canvas pixels:
a screen has its own place on the canvas, and its elements are placed relative to the screen's top-left corner.
A component is a screen marked as a component; an instance shows that screen's contents, scaled to the
instance's box, with optional text overrides.
"""
from __future__ import annotations

import copy
import json
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QImage, QLinearGradient, QPageSize, QPainter, QPainterPath,
                           QPdfWriter, QPen, QTextOption)

MIME = "application/x-future-mydesign"
KINDS = ["rect", "ellipse", "text", "line", "image", "instance"]
TRANSITIONS = ["Instant", "Dissolve", "Slide left", "Slide right", "Push up", "Push down"]
DEVICES = {  # name: (width, height)
    "Phone (393 × 852)": (393, 852),
    "Large phone (430 × 932)": (430, 932),
    "Android (412 × 915)": (412, 915),
    "Tablet (820 × 1180)": (820, 1180),
    "Laptop (1440 × 900)": (1440, 900),
    "Desktop (1920 × 1080)": (1920, 1080),
    "Web page (1280 × 2000)": (1280, 2000),
    "Watch (198 × 242)": (198, 242),
}
GAP = 120          # space between screens on the canvas


class DesignError(Exception):
    pass


def _id() -> str:
    return uuid.uuid4().hex[:10]


@dataclass
class Element:
    kind: str
    x: float = 0.0
    y: float = 0.0
    w: float = 100.0
    h: float = 100.0
    id: str = field(default_factory=_id)
    name: str = ""
    fill: str = "#e0e0e0"
    fill2: str = ""                 # gradient end colour (top to bottom)
    stroke: str = ""
    stroke_w: float = 0.0
    radius: float = 0.0
    opacity: float = 100.0
    shadow: bool = False
    text: str = ""
    font: str = "Inter"
    size: float = 16.0
    bold: bool = False
    italic: bool = False
    colour: str = "#1b1b1f"
    align: str = "left"             # left | centre | right
    valign: str = "top"             # top | middle | bottom
    image: str = ""                 # media key
    fit: str = "cover"              # cover | contain | stretch
    component: str = ""             # screen id of the component this instance shows
    overrides: dict = field(default_factory=dict)   # element id in the component -> text
    link: str = ""                  # screen id to go to on click ("back" = previous screen)
    transition: str = "Dissolve"
    visible: bool = True
    locked: bool = False

    def rect(self) -> QRectF:
        return QRectF(self.x, self.y, self.w, self.h)


@dataclass
class Screen:
    name: str = "Screen"
    x: float = 0.0
    y: float = 0.0
    w: float = 393.0
    h: float = 852.0
    id: str = field(default_factory=_id)
    fill: str = "#ffffff"
    elements: list = field(default_factory=list)
    is_component: bool = False

    def rect(self) -> QRectF:
        return QRectF(self.x, self.y, self.w, self.h)

    def find(self, eid: str) -> Element | None:
        return next((e for e in self.elements if e.id == eid), None)


class Design:
    def __init__(self) -> None:
        self.screens: list[Screen] = []
        self.media: dict[str, bytes] = {}
        self._images: dict[str, QImage] = {}
        self.home = ""                       # first screen of the prototype

    # ---------------------------------------------------------------- screens
    def add_screen(self, name: str = "", w: float = 393, h: float = 852, x: float | None = None,
                   y: float | None = None, is_component: bool = False) -> Screen:
        if x is None or y is None:
            row = [s for s in self.screens if not s.is_component] if not is_component else \
                [s for s in self.screens if s.is_component]
            if row:
                x = max(s.x + s.w for s in row) + GAP
                y = row[0].y
            else:
                x = 0.0
                y = 0.0 if not is_component else (max((s.y + s.h for s in self.screens), default=0) + GAP * 2)
        if not name:
            n = sum(1 for s in self.screens if s.is_component == is_component) + 1
            name = f"{'Component' if is_component else 'Screen'} {n}"
        s = Screen(name, x, y, w, h, is_component=is_component, fill="#ffffff" if not is_component else "")
        self.screens.append(s)
        if not self.home and not is_component:
            self.home = s.id
        return s

    def screen(self, sid: str) -> Screen | None:
        return next((s for s in self.screens if s.id == sid), None)

    def screens_only(self) -> list[Screen]:
        return [s for s in self.screens if not s.is_component]

    def components(self) -> list[Screen]:
        return [s for s in self.screens if s.is_component]

    def owner(self, eid: str) -> tuple[Screen, Element] | tuple[None, None]:
        for s in self.screens:
            e = s.find(eid)
            if e:
                return s, e
        return None, None

    def screen_at(self, pt: QPointF) -> Screen | None:
        for s in reversed(self.screens):
            if s.rect().contains(pt):
                return s
        return None

    def remove_screen(self, s: Screen) -> None:
        self.screens.remove(s)
        for o in self.screens:
            o.elements = [e for e in o.elements if not (e.kind == "instance" and e.component == s.id)]
            for e in o.elements:
                if e.link == s.id:
                    e.link = ""
        if self.home == s.id:
            first = self.screens_only()
            self.home = first[0].id if first else ""

    def duplicate_screen(self, s: Screen) -> Screen:
        n = copy.deepcopy(s)
        n.id = _id()
        n.name = s.name + " copy"
        row = [o for o in self.screens if o.is_component == s.is_component]
        n.x = max(o.x + o.w for o in row) + GAP
        idmap = {}
        for e in n.elements:
            idmap[e.id] = _id()
            e.id = idmap[e.id]
        self.screens.append(n)
        return n

    # ---------------------------------------------------------------- elements
    def add(self, s: Screen, kind: str, **kw) -> Element:
        if kind not in KINDS:
            raise DesignError(f"Unknown element {kind}")
        e = Element(kind, **kw)
        if not e.name:
            n = sum(1 for o in s.elements if o.kind == kind) + 1
            e.name = {"rect": "Rectangle", "ellipse": "Ellipse", "text": "Text", "line": "Line", "image": "Picture",
                      "instance": (self.screen(e.component).name if self.screen(e.component) else "Component")}[kind]
            if kind != "instance":
                e.name += f" {n}"
        if kind == "text" and "fill" not in kw:
            e.fill = ""
        if kind == "line":
            e.fill = ""
            e.stroke = kw.get("stroke") or "#1b1b1f"
            e.stroke_w = kw.get("stroke_w") or 2
        s.elements.append(e)
        return e

    def add_media(self, path: str | Path) -> str:
        data = Path(path).read_bytes()
        img = QImage()
        if not img.loadFromData(data):
            raise DesignError(f"{Path(path).name} isn't a picture Future Design can read.")
        key = _id() + Path(path).suffix.lower()
        self.media[key] = data
        return key

    def image(self, key: str) -> QImage | None:
        if key not in self._images and key in self.media:
            img = QImage()
            img.loadFromData(self.media[key])
            self._images[key] = img
        return self._images.get(key)

    def make_component(self, s: Screen, elements: list[Element], name: str = "") -> tuple[Screen, Element]:
        """Turn elements into a component and put an instance of it where they were."""
        if not elements:
            raise DesignError("Select something first.")
        if any(e.kind == "instance" and self._uses(e.component, s.id) for e in elements):
            raise DesignError("A component can't contain itself.")
        box = elements[0].rect()
        for e in elements[1:]:
            box = box.united(e.rect())
        comp = self.add_screen(name or "Component", box.width(), box.height(), is_component=True)
        for e in elements:
            s.elements.remove(e)
            e.x -= box.x()
            e.y -= box.y()
            e.link = ""
            comp.elements.append(e)
        inst = self.add(s, "instance", x=box.x(), y=box.y(), w=box.width(), h=box.height(), component=comp.id)
        return comp, inst

    def _uses(self, comp_id: str, target: str, seen=None) -> bool:
        """Does component comp_id (directly or inside) show screen target?"""
        if comp_id == target:
            return True
        seen = seen or set()
        if comp_id in seen:
            return False
        seen.add(comp_id)
        c = self.screen(comp_id)
        return bool(c) and any(e.kind == "instance" and self._uses(e.component, target, seen) for e in c.elements)

    def detach(self, s: Screen, inst: Element) -> list[Element]:
        """Replace an instance by a plain copy of the component's contents."""
        c = self.screen(inst.component)
        if not c:
            return []
        sx, sy = inst.w / max(c.w, 1), inst.h / max(c.h, 1)
        out = []
        i = s.elements.index(inst)
        for ce in c.elements:
            e = copy.deepcopy(ce)
            e.id = _id()
            e.x, e.y, e.w, e.h = inst.x + ce.x * sx, inst.y + ce.y * sy, ce.w * sx, ce.h * sy
            if ce.id in inst.overrides:
                e.text = inst.overrides[ce.id]
            if not e.link:
                e.link, e.transition = inst.link, inst.transition
            out.append(e)
        s.elements[i:i + 1] = out
        return out

    # ---------------------------------------------------------------- prototype
    def links(self) -> list[tuple[Screen, Element, Screen | None]]:
        res = []
        for s in self.screens_only():
            for e in s.elements:
                if e.link:
                    res.append((s, e, None if e.link == "back" else self.screen(e.link)))
        return res

    def hotspots(self, s: Screen) -> list[tuple[QRectF, str, str]]:
        """Clickable areas of a screen (screen-relative), topmost first: (rect, target, transition).
        Links set inside a component work in every instance."""
        res = []
        for e in reversed(s.elements):
            if not e.visible:
                continue
            if e.link:
                res.append((e.rect(), e.link, e.transition))
            elif e.kind == "instance":
                c = self.screen(e.component)
                if c:
                    sx, sy = e.w / max(c.w, 1), e.h / max(c.h, 1)
                    for r, t, tr in self.hotspots(c):
                        res.append((QRectF(e.x + r.x() * sx, e.y + r.y() * sy, r.width() * sx, r.height() * sy),
                                    t, tr))
        return res

    # ---------------------------------------------------------------- drawing
    @staticmethod
    def font_for(e: Element) -> QFont:
        f = QFont(e.font)
        f.setPixelSize(max(1, int(round(e.size))))
        f.setBold(e.bold)
        f.setItalic(e.italic)
        return f

    def paint_screen(self, p: QPainter, s: Screen, depth: int = 0) -> None:
        """Paint a screen's background and elements at the painter's origin (screen-relative)."""
        if s.fill:
            p.fillRect(QRectF(0, 0, s.w, s.h), QColor(s.fill))
        p.save()
        p.setClipRect(QRectF(0, 0, s.w, s.h), Qt.IntersectClip)
        for e in s.elements:
            if e.visible:
                self.paint_element(p, e, depth)
        p.restore()

    def paint_element(self, p: QPainter, e: Element, depth: int = 0, override: str | None = None) -> None:
        p.save()
        p.setOpacity(p.opacity() * max(0.0, min(1.0, e.opacity / 100)))
        r = e.rect()
        if e.kind == "instance":
            c = self.screen(e.component)
            if c and depth < 6:
                p.translate(r.topLeft())
                p.scale(e.w / max(c.w, 1), e.h / max(c.h, 1))
                if c.fill:
                    p.fillRect(QRectF(0, 0, c.w, c.h), QColor(c.fill))
                for ce in c.elements:
                    if ce.visible:
                        self.paint_element(p, ce, depth + 1, e.overrides.get(ce.id))
            else:
                p.setPen(QPen(QColor("#e53935"), 1, Qt.DashLine))
                p.drawRect(r)
            p.restore()
            return
        if e.shadow and e.kind in ("rect", "ellipse", "image"):
            p.save()
            for i, a in ((10, 8), (6, 12), (3, 16)):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, a))
                sr = r.adjusted(-i / 2, i / 3, i / 2, i)
                if e.kind == "ellipse":
                    p.drawEllipse(sr)
                else:
                    p.drawRoundedRect(sr, e.radius + i / 2, e.radius + i / 2)
            p.restore()
        pen = QPen(QColor(e.stroke), e.stroke_w) if e.stroke and e.stroke_w > 0 else Qt.NoPen
        brush = self._brush(e, r)
        if e.kind == "rect":
            p.setPen(pen)
            p.setBrush(brush)
            p.drawRoundedRect(r, e.radius, e.radius)
        elif e.kind == "ellipse":
            p.setPen(pen)
            p.setBrush(brush)
            p.drawEllipse(r)
        elif e.kind == "line":
            p.setPen(QPen(QColor(e.stroke or "#1b1b1f"), max(0.5, e.stroke_w), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(r.topLeft(), r.bottomRight())
        elif e.kind == "image":
            img = self.image(e.image)
            path = QPainterPath()
            path.addRoundedRect(r, e.radius, e.radius)
            p.setClipPath(path, Qt.IntersectClip)
            if img is None or img.isNull():
                p.fillRect(r, QColor("#cfd8dc"))
                p.setPen(QColor("#78909c"))
                p.drawText(r, Qt.AlignCenter, "Picture")
            else:
                src = QRectF(img.rect())
                dst = QRectF(r)
                if e.fit == "cover":
                    k = max(r.width() / src.width(), r.height() / src.height())
                    cw, ch = r.width() / k, r.height() / k
                    src = QRectF((src.width() - cw) / 2, (src.height() - ch) / 2, cw, ch)
                elif e.fit == "contain":
                    k = min(r.width() / src.width(), r.height() / src.height())
                    dst = QRectF(0, 0, src.width() * k, src.height() * k)
                    dst.moveCenter(r.center())
                p.drawImage(dst, img, src)
            p.setClipping(False)
            if pen != Qt.NoPen:
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r, e.radius, e.radius)
        elif e.kind == "text":
            if e.fill:
                p.setPen(pen)
                p.setBrush(brush)
                p.drawRoundedRect(r, e.radius, e.radius)
            p.setFont(self.font_for(e))
            p.setPen(QColor(e.colour))
            h = {"left": Qt.AlignLeft, "centre": Qt.AlignHCenter, "right": Qt.AlignRight}.get(e.align, Qt.AlignLeft)
            v = {"top": Qt.AlignTop, "middle": Qt.AlignVCenter, "bottom": Qt.AlignBottom}.get(e.valign, Qt.AlignTop)
            opt = QTextOption(h | v)
            opt.setWrapMode(QTextOption.WordWrap)
            pad = 4 if e.fill else 0
            p.drawText(r.adjusted(pad, 0, -pad, 0), override if override is not None else e.text, opt)
        p.restore()

    @staticmethod
    def _brush(e: Element, r: QRectF):
        if not e.fill:
            return Qt.NoBrush
        if e.fill2:
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, QColor(e.fill))
            g.setColorAt(1, QColor(e.fill2))
            return QBrush(g)
        return QBrush(QColor(e.fill))

    def render(self, s: Screen, scale: float = 1.0) -> QImage:
        img = QImage(max(1, round(s.w * scale)), max(1, round(s.h * scale)), QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        p.scale(scale, scale)
        self.paint_screen(p, s)
        p.end()
        return img

    # ---------------------------------------------------------------- export
    def export_png(self, s: Screen, path: str | Path, scale: float = 1.0) -> Path:
        path = Path(path)
        if not self.render(s, scale).save(str(path), "PNG"):
            raise DesignError(f"Couldn't write {path.name}")
        return path

    def export_svg(self, s: Screen, path: str | Path) -> Path:
        from PySide6.QtSvg import QSvgGenerator
        path = Path(path)
        gen = QSvgGenerator()
        gen.setFileName(str(path))
        gen.setSize(QSizeF(s.w, s.h).toSize())
        gen.setViewBox(QRectF(0, 0, s.w, s.h))
        gen.setResolution(96)                         # 1 design px = 1 CSS px
        gen.setTitle(s.name)
        gen.setDescription("Made with Future Design")
        p = QPainter(gen)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.paint_screen(p, s)
        p.end()
        return path

    def export_pdf(self, path: str | Path, screens: list[Screen] | None = None) -> Path:
        """One page per screen, each page the size of its screen (1 px = 0.75 pt)."""
        path = Path(path)
        screens = screens or self.screens_only()
        if not screens:
            raise DesignError("There are no screens to export.")
        w = QPdfWriter(str(path))
        w.setTitle("Future Design")
        w.setCreator("Future Design")
        w.setResolution(96)

        def size_for(s):
            return QPageSize(QSizeF(s.w * 0.75, s.h * 0.75), QPageSize.Point, s.name, QPageSize.ExactMatch)
        w.setPageSize(size_for(screens[0]))
        w.setPageMargins(QMarginsF(0, 0, 0, 0))
        p = QPainter(w)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        for i, s in enumerate(screens):
            if i:
                w.setPageSize(size_for(s))
                w.newPage()
            p.save()
            k = w.width() / s.w
            p.scale(k, k)
            self.paint_screen(p, s)
            p.restore()
        p.end()
        return path

    # ---------------------------------------------------------------- files
    def snapshot(self) -> dict:
        return {"json": self.to_json(), "media": dict(self.media)}

    def restore(self, snap: dict) -> None:
        other = Design.from_json(snap["json"])
        self.screens, self.home = other.screens, other.home
        self.media = dict(snap["media"])

    def to_json(self) -> dict:
        return {"format": "mydesign", "version": 1, "home": self.home,
                "screens": [asdict(s) for s in self.screens]}

    @classmethod
    def from_json(cls, d: dict) -> "Design":
        if d.get("format") != "mydesign":
            raise DesignError("This isn't a Future Design document.")
        dz = cls()
        sf, ef = set(Screen.__dataclass_fields__), set(Element.__dataclass_fields__)
        for sd in d.get("screens", []):
            els = sd.get("elements", [])
            s = Screen(**{k: v for k, v in sd.items() if k in sf and k != "elements"})
            for ed in els:
                if ed.get("kind") in KINDS:
                    e = Element(**{k: v for k, v in ed.items() if k in ef})
                    if e.transition not in TRANSITIONS:
                        e.transition = "Dissolve"
                    s.elements.append(e)
            dz.screens.append(s)
        dz.home = d.get("home", "")
        if not dz.screen(dz.home):
            first = dz.screens_only()
            dz.home = first[0].id if first else ""
        return dz

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        used = {e.image for s in self.screens for e in s.elements if e.kind == "image" and e.image}
        tmp = path.with_name(path.name + ".part")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(zipfile.ZipInfo("mimetype"), MIME, compress_type=zipfile.ZIP_STORED)
            z.writestr("design.json", json.dumps(self.to_json(), indent=1))
            for k in used:
                if k in self.media:
                    z.writestr(f"media/{k}", self.media[k], compress_type=zipfile.ZIP_STORED)
        tmp.replace(path)
        return path

    @classmethod
    def load(cls, path: str | Path) -> "Design":
        path = Path(path)
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise DesignError(f"{path.name} isn't a Future Design file ({e}).") from e
        with z:
            names = set(z.namelist())
            if "mimetype" not in names or z.read("mimetype").decode(errors="replace").strip() != MIME:
                raise DesignError(f"{path.name} isn't a Future Design file.")
            try:
                d = cls.from_json(json.loads(z.read("design.json")))
            except (KeyError, ValueError, TypeError) as e:
                raise DesignError(f"{path.name} is damaged ({e}).") from e
            for n in names:
                if n.startswith("media/") and "/" not in n[6:] and ".." not in n:
                    d.media[n[6:]] = z.read(n)
        return d


# ---------------------------------------------------------------- starters
ACCENT = "#5b5bd6"


def _button(d: Design) -> Screen:
    b = d.add_screen("Button", 329, 52, is_component=True)
    d.add(b, "rect", x=0, y=0, w=329, h=52, fill=ACCENT, radius=14, name="Background")
    d.add(b, "text", x=0, y=0, w=329, h=52, text="Continue", size=17, bold=True, colour="#ffffff", align="centre",
          valign="middle", name="Label")
    return b


def template(kind: str = "app") -> Design:
    """Starting points: blank phone, app (3 linked screens + button component), website, or blank desktop."""
    d = Design()
    if kind == "blank phone":
        d.add_screen("Screen 1", *DEVICES["Phone (393 × 852)"])
        return d
    if kind == "blank desktop":
        d.add_screen("Screen 1", *DEVICES["Laptop (1440 × 900)"])
        return d
    if kind == "website":
        w, h = 1280, 900
        home = d.add_screen("Home", w, h)
        about = d.add_screen("About", w, h)
        for s in (home, about):
            d.add(s, "rect", x=0, y=0, w=w, h=72, fill="#ffffff", name="Top bar", shadow=True)
            d.add(s, "text", x=48, y=0, w=200, h=72, text="Future", size=24, bold=True, colour=ACCENT, valign="middle",
                  name="Logo")
            d.add(s, "text", x=w - 260, y=0, w=80, h=72, text="Home", size=16, valign="middle", name="Home link",
                  link=home.id, transition="Dissolve")
            d.add(s, "text", x=w - 160, y=0, w=80, h=72, text="About", size=16, valign="middle", name="About link",
                  link=about.id, transition="Dissolve")
        d.add(home, "rect", x=0, y=72, w=w, h=520, fill="#eef0ff", fill2="#dfe3ff", name="Hero")
        d.add(home, "text", x=120, y=200, w=640, h=150, text="Design faster.\nShip sooner.", size=56, bold=True,
              name="Headline")
        d.add(home, "text", x=120, y=370, w=560, h=60, text="Screens, components and clickable prototypes in one place.",
              size=20, colour="#555a66", name="Subhead")
        btn = _button(d)
        d.add(home, "instance", x=120, y=450, w=220, h=52, component=btn.id, link=about.id, transition="Slide left",
              overrides={btn.elements[1].id: "Learn more"})
        for i, t in enumerate(("Fast", "Simple", "Yours")):
            d.add(home, "rect", x=120 + i * 360, y=640, w=320, h=200, fill="#ffffff", radius=16, shadow=True,
                  name=f"Card {i + 1}")
            d.add(home, "text", x=150 + i * 360, y=670, w=260, h=40, text=t, size=24, bold=True, name=f"Card title {i + 1}")
        d.add(about, "text", x=120, y=160, w=900, h=80, text="About us", size=48, bold=True, name="Title")
        d.add(about, "text", x=120, y=250, w=760, h=200, size=20, colour="#555a66", name="Body",
              text="We make free software that is quick to learn and pleasant to use.")
        return d
    # app: sign-in, home list, details
    W, H = DEVICES["Phone (393 × 852)"]
    sign = d.add_screen("Sign in", W, H)
    home = d.add_screen("Home", W, H)
    det = d.add_screen("Details", W, H)
    btn = _button(d)
    label = btn.elements[1].id
    d.add(sign, "rect", x=0, y=0, w=W, h=360, fill=ACCENT, fill2="#8e8ef0", name="Header")
    d.add(sign, "text", x=32, y=200, w=W - 64, h=100, text="Welcome back", size=34, bold=True, colour="#ffffff",
          name="Title")
    for i, t in enumerate(("Email", "Password")):
        d.add(sign, "rect", x=32, y=400 + i * 76, w=W - 64, h=56, fill="#f3f4f8", radius=12, stroke="#d7d9e0",
              stroke_w=1, name=f"{t} box")
        d.add(sign, "text", x=48, y=400 + i * 76, w=W - 96, h=56, text=t, size=16, colour="#8a8f9c", valign="middle",
              name=f"{t} hint")
    d.add(sign, "instance", x=32, y=580, w=W - 64, h=52, component=btn.id, link=home.id, transition="Slide left",
          overrides={label: "Sign in"})
    d.add(home, "rect", x=0, y=0, w=W, h=120, fill="#ffffff", name="Top bar", shadow=True)
    d.add(home, "text", x=24, y=56, w=W - 48, h=50, text="Discover", size=30, bold=True, name="Title")
    colours = [("#ffb74d", "#ff8a65"), ("#4fc3f7", "#5b5bd6"), ("#81c784", "#26a69a")]
    for i, (a, b) in enumerate(colours):
        y = 148 + i * 200
        d.add(home, "rect", x=24, y=y, w=W - 48, h=180, fill=a, fill2=b, radius=20, name=f"Card {i + 1}",
              link=det.id if i == 0 else "", transition="Push up")
        d.add(home, "text", x=44, y=y + 120, w=W - 88, h=40, text=["Mountains", "Sea", "Forest"][i], size=24, bold=True,
              colour="#ffffff", name=f"Card title {i + 1}")
    d.add(home, "rect", x=0, y=H - 84, w=W, h=84, fill="#ffffff", stroke="#e6e7ec", stroke_w=1, name="Tab bar")
    for i, t in enumerate(("Home", "Search", "Saved", "Me")):
        d.add(home, "text", x=i * W / 4, y=H - 84, w=W / 4, h=60, text=t, size=13, align="centre", valign="middle",
              colour=ACCENT if i == 0 else "#8a8f9c", bold=i == 0, name=f"Tab {t}")
    d.add(det, "rect", x=0, y=0, w=W, h=420, fill="#ffb74d", fill2="#ff8a65", name="Picture")
    d.add(det, "text", x=20, y=56, w=60, h=40, text="‹ Back", size=17, colour="#ffffff", bold=True, name="Back",
          link="back", transition="Push down")
    d.add(det, "text", x=24, y=450, w=W - 48, h=50, text="Mountains", size=30, bold=True, name="Title")
    d.add(det, "text", x=24, y=505, w=W - 48, h=150, size=16, colour="#555a66", name="Body",
          text="Fresh air, long walks and big views. Save it to plan your next trip.")
    d.add(det, "instance", x=32, y=H - 100, w=W - 64, h=52, component=btn.id, overrides={label: "Save trip"})
    return d


TEMPLATES = {"app": "Phone app (3 linked screens)", "website": "Website (2 pages)", "blank phone": "Blank phone",
             "blank desktop": "Blank desktop"}
