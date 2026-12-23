""".myslides: Future Slides' presentation model and file formats.

A .myslides file is a ZIP archive holding:
  mimetype       "application/x-future-myslides" (stored first, uncompressed)
  meta.json      {"format": "myslides", "version": 1, title, author, created, modified}
  slides.json    {"size": [w, h], "theme": name, "slides": [slide, ...]}
  media/<name>   pictures used by the slides

Coordinates are pixels at 96 dpi: a 16:9 slide is 1280 x 720 (13.33 x 7.5 inches),
so 1 px = 9525 EMU in PowerPoint terms and font point sizes match PowerPoint's.

slide   = {"layout", "elements": [element], "notes", "bg" (colour or None), "transition"}
element = {"type": text|rect|round|ellipse|triangle|arrow|line|image,
           "x", "y", "w", "h", "rot", "fill", "line", "line_w", "html", "media", "role"}
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

MIMETYPE = "application/x-future-myslides"
VERSION = 1
MAX_MEMBER = 200 * 1024 * 1024
EMU = 9525                       # EMU per pixel at 96 dpi
SIZES = {"Widescreen (16:9)": (1280, 720), "Standard (4:3)": (960, 720)}
TRANSITIONS = ("None", "Fade", "Push", "Wipe")
SHAPES = ("rect", "round", "ellipse", "triangle", "arrow", "diamond", "hexagon", "star", "callout",
          "parallelogram", "line")

THEMES = {
    # name: background, title colour, body colour, accent, title font, body font, decoration
    "Clean":    dict(bg="#ffffff", title="#1f1f1f", body="#404040", accent="#c0603a",
                     tfont="Carlito", bfont="Carlito", deco="none"),
    "Sunset":   dict(bg="#fff8f3", title="#8a3517", body="#4a3b33", accent="#c0603a",
                     tfont="Caladea", bfont="Carlito", deco="band"),
    "Midnight": dict(bg="#14213d", title="#ffffff", body="#d9e1f2", accent="#fca311",
                     tfont="Carlito", bfont="Carlito", deco="line"),
    "Forest":   dict(bg="#f2f7f2", title="#1e5631", body="#2f3e2f", accent="#4c9a2a",
                     tfont="Caladea", bfont="Carlito", deco="side"),
    "Slate":    dict(bg="#2b2d42", title="#edf2f4", body="#c9ced6", accent="#ef233c",
                     tfont="Carlito", bfont="Carlito", deco="band"),
    "Paper":    dict(bg="#fbf7ee", title="#3d2c1e", body="#4b3f33", accent="#9c6644",
                     tfont="Caladea", bfont="Caladea", deco="line"),
}

LAYOUTS = ("Title Slide", "Title and Content", "Section Header", "Two Content", "Title Only", "Blank")


class DeckError(Exception):
    pass


def _text(html_body: str, size: int, colour: str, font: str, bold: bool = False, align: str = "left") -> str:
    weight = "700" if bold else "400"
    return (f'<p align="{align}" style="margin:0"><span style="font-family:\'{font}\'; font-size:{size}pt; '
            f'font-weight:{weight}; color:{colour};">{html_body}</span></p>')


def placeholder(role: str, layout: str, size: tuple[int, int], theme: str) -> dict:
    """A text element for a layout's title/subtitle/body box, styled for the theme."""
    w, h = size
    t = THEMES.get(theme, THEMES["Clean"])
    m = 64 * w // 1280
    if role == "title" and layout == "Title Slide":
        box, html = (m, h * 0.30, w - 2 * m, 140), _text("Click to add title", 48, t["title"], t["tfont"], True, "center")
    elif role == "subtitle":
        box, html = (m, h * 0.30 + 160, w - 2 * m, 80), _text("Click to add subtitle", 24, t["body"], t["bfont"], False, "center")
    elif role == "title" and layout == "Section Header":
        box, html = (m, h * 0.40, w - 2 * m, 120), _text("Section title", 44, t["title"], t["tfont"], True)
    elif role == "title":
        box, html = (m, 36, w - 2 * m, 100), _text("Click to add title", 36, t["title"], t["tfont"], True)
    elif role == "left":
        box, html = (m, 160, (w - 3 * m) / 2, h - 220), _bullets("Click to add text", 22, t)
    elif role == "right":
        box, html = (2 * m + (w - 3 * m) / 2, 160, (w - 3 * m) / 2, h - 220), _bullets("Click to add text", 22, t)
    else:  # body
        box, html = (m, 160, w - 2 * m, h - 220), _bullets("Click to add text", 24, t)
    x, y, bw, bh = box
    return new_element("text", x, y, bw, bh, html=html, role=role, hint=True)


def _bullets(first: str, size: int, t: dict) -> str:
    st = f'font-family:\'{t["bfont"]}\'; font-size:{size}pt; color:{t["body"]};'
    return f'<ul style="margin-left:0; -qt-list-indent:1"><li style="{st}"><span style="{st}">{first}</span></li></ul>'


LAYOUT_ROLES = {"Title Slide": ("title", "subtitle"), "Title and Content": ("title", "body"),
                "Section Header": ("title",), "Two Content": ("title", "left", "right"),
                "Title Only": ("title",), "Blank": ()}


def new_element(kind: str, x: float, y: float, w: float, h: float, **kw) -> dict:
    e = {"type": kind, "x": round(x), "y": round(y), "w": round(w), "h": round(h), "rot": 0,
         "fill": None, "line": None, "line_w": 2, "html": "", "media": None, "role": None, "hint": False}
    e.update(kw)
    return e


def new_slide(layout: str = "Title and Content", size: tuple[int, int] = (1280, 720), theme: str = "Clean") -> dict:
    return {"layout": layout, "notes": "", "bg": None, "transition": "None",
            "elements": [placeholder(r, layout, size, theme) for r in LAYOUT_ROLES.get(layout, ())]}


@dataclass
class Deck:
    MIME = MIMETYPE
    FORMAT = "myslides"
    NAME = "Future Slides"
    slides: list[dict] = field(default_factory=list)
    size: tuple[int, int] = (1280, 720)
    theme: str = "Clean"
    meta: dict = field(default_factory=dict)
    media: dict[str, bytes] = field(default_factory=dict)

    @classmethod
    def blank(cls) -> "Deck":
        d = cls()
        d.slides.append(new_slide("Title Slide", d.size, d.theme))
        return d

    def add_media(self, data: bytes, ext: str = "png") -> str:
        name = hashlib.sha1(data).hexdigest()[:16] + "." + (ext.lower().lstrip(".") or "png")
        self.media[name] = data
        return name

    def used_media(self) -> set[str]:
        return {e["media"] for s in self.slides for e in s["elements"] if e.get("media")}

    def to_json(self) -> dict:
        return {"size": list(self.size), "theme": self.theme, "slides": copy.deepcopy(self.slides)}

    def restore(self, state: dict) -> None:
        self.size = tuple(state["size"])
        self.theme = state["theme"]
        self.slides = copy.deepcopy(state["slides"])

    @staticmethod
    def plain_text_html(html: str) -> str:
        from PySide6.QtGui import QTextDocument
        d = QTextDocument()
        d.setHtml(html)
        return d.toPlainText()

    def plain_text(self, i: int) -> str:
        out = [self.plain_text_html(e["html"]) for e in self.slides[i]["elements"]
               if e.get("html") and not e.get("hint")]
        return "\n".join(t for t in out if t.strip())

    # ---- .myslides --------------------------------------------------------
    def save(self, path: str | Path) -> None:
        path = Path(path)
        meta = {"format": self.FORMAT, "version": VERSION, "created": _now(), **self.meta, "modified": _now()}
        used = self.used_media()
        tmp = path.with_suffix(path.suffix + ".tmp")
        with zipfile.ZipFile(tmp, "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), self.MIME, compress_type=zipfile.ZIP_STORED)
            z.writestr("meta.json", json.dumps(meta, indent=2), compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("slides.json", json.dumps(self.to_json(), indent=1), compress_type=zipfile.ZIP_DEFLATED)
            for name, data in self.media.items():
                if name in used:
                    z.writestr(f"media/{_safe(name)}", data, compress_type=zipfile.ZIP_DEFLATED)
        with open(tmp, "rb+") as fh:
            os.fsync(fh.fileno())
        tmp.replace(path)
        self.meta = meta

    @classmethod
    def load(cls, path: str | Path) -> "Deck":
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise DeckError(f"Not a .{cls.FORMAT} file: {exc}") from exc
        with z:
            names = set(z.namelist())
            if "mimetype" not in names or z.read("mimetype").decode(errors="replace") != cls.MIME:
                raise DeckError(f"Not a .{cls.FORMAT} file (missing or wrong mimetype)")
            for info in z.infolist():
                if info.file_size > MAX_MEMBER:
                    raise DeckError(f"{info.filename} is too large")
            meta = json.loads(z.read("meta.json")) if "meta.json" in names else {}
            if int(meta.get("version", 1)) > VERSION:
                raise DeckError(f"This file was made by a newer {cls.NAME}")
            data = json.loads(z.read("slides.json"))
            media = {_safe(n[6:]): z.read(n) for n in names if n.startswith("media/") and not n.endswith("/")}
        d = cls(meta=meta, media=media)
        d.restore({"size": data.get("size", [1280, 720]), "theme": data.get("theme", "Clean"),
                   "slides": data.get("slides", [])})
        for s in d.slides:
            s.setdefault("notes", ""); s.setdefault("bg", None); s.setdefault("transition", "None")
            s.setdefault("layout", "Blank")
            s["elements"] = [new_element(e.get("type", "rect"), e.get("x", 0), e.get("y", 0), e.get("w", 10),
                                         e.get("h", 10), **{k: v for k, v in e.items()
                                                            if k not in ("type", "x", "y", "w", "h")})
                             for e in s.get("elements", [])]
            for e in s["elements"]:
                if e.get("media") and e["media"] not in d.media:
                    e["media"] = None
        if not d.slides:
            d.slides.append(new_slide("Blank", d.size, d.theme))
        return d

    # ---- PowerPoint -------------------------------------------------------
    def save_pptx(self, path: str | Path) -> None:
        save_pptx(self, path)

    @classmethod
    def load_pptx(cls, path: str | Path) -> "Deck":
        return load_pptx(path)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _safe(name: str) -> str:
    base = PurePosixPath(name.replace("\\", "/")).name
    if not base or base in (".", ".."):
        raise DeckError(f"Bad media name {name!r}")
    return base


# ---------------------------------------------------------------------------
# .pptx export / import (python-pptx)
# ---------------------------------------------------------------------------
def _rgb(colour: str):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(colour.lstrip("#")[:6].upper())


def _html_paragraphs(html: str):
    """Yield (alignment, bullet, [(text, bold, italic, underline, size_pt, colour, font)]) per paragraph."""
    from PySide6.QtGui import QTextDocument
    d = QTextDocument()
    d.setHtml(html)
    b = d.begin()
    while b.isValid():
        al = b.blockFormat().alignment()
        align = "center" if al & 0x4 else "right" if al & 0x2 else "justify" if al & 0x8 else "left"
        runs = []
        it = b.begin()
        while not it.atEnd():
            f = it.fragment()
            if f.isValid():
                cf = f.charFormat()
                col = cf.foreground().color().name() if cf.foreground().style() else None
                fams = cf.fontFamilies() or []
                runs.append((f.text(), cf.fontWeight() >= 600, cf.fontItalic(), cf.fontUnderline(),
                             cf.fontPointSize() or None, col, fams[0] if fams else None))
            it += 1
        yield align, b.textList() is not None, runs
        b = b.next()


def save_pptx(deck: Deck, path: str | Path) -> None:
    import io
    from pptx import Presentation
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Emu, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(deck.size[0] * EMU), Emu(deck.size[1] * EMU)
    blank = prs.slide_layouts[6]
    theme = THEMES.get(deck.theme, THEMES["Clean"])
    kinds = {"rect": MSO_SHAPE.RECTANGLE, "round": MSO_SHAPE.ROUNDED_RECTANGLE, "ellipse": MSO_SHAPE.OVAL,
             "triangle": MSO_SHAPE.ISOSCELES_TRIANGLE, "arrow": MSO_SHAPE.RIGHT_ARROW, "diamond": MSO_SHAPE.DIAMOND,
             "hexagon": MSO_SHAPE.HEXAGON, "star": MSO_SHAPE.STAR_5_POINT,
             "callout": MSO_SHAPE.ROUNDED_RECTANGULAR_CALLOUT, "parallelogram": MSO_SHAPE.PARALLELOGRAM}
    aligns = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}
    for s in deck.slides:
        ps = prs.slides.add_slide(blank)
        bg = ps.background.fill
        bg.solid()
        bg.fore_color.rgb = _rgb(s.get("bg") or theme["bg"])
        for e in s["elements"]:
            if e.get("hint"):
                continue                 # untouched "Click to add…" boxes are not shown, as in a slide show
            x, y, w, h = (Emu(int(e[k] * EMU)) for k in ("x", "y", "w", "h"))
            t = e["type"]
            if t == "image" and e.get("media") in deck.media:
                shp = ps.shapes.add_picture(io.BytesIO(deck.media[e["media"]]), x, y, w, h)
            elif t == "line":
                shp = ps.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x, y, Emu(x + w), Emu(y + h))
                shp.line.color.rgb = _rgb(e.get("line") or theme["accent"])
                shp.line.width = Pt(e.get("line_w", 2) * 0.75)
                if e.get("dash"):
                    from pptx.enum.dml import MSO_LINE_DASH_STYLE
                    shp.line.dash_style = MSO_LINE_DASH_STYLE.DASH
                ln = shp.line._get_or_add_ln()
                from pptx.oxml.ns import qn
                for flag, tag in (("arrow_start", "a:headEnd"), ("arrow_end", "a:tailEnd")):
                    if e.get(flag):
                        ln.append(ln.makeelement(qn(tag), {"type": "triangle"}))
            else:
                shp = (ps.shapes.add_textbox(x, y, w, h) if t == "text"
                       else ps.shapes.add_shape(kinds.get(t, MSO_SHAPE.RECTANGLE), x, y, w, h))
                if t != "text" or e.get("fill"):
                    if e.get("fill"):
                        shp.fill.solid(); shp.fill.fore_color.rgb = _rgb(e["fill"])
                    else:
                        shp.fill.background()
                if e.get("line"):
                    shp.line.color.rgb = _rgb(e["line"]); shp.line.width = Pt(e.get("line_w", 2) * 0.75)
                elif t != "text":
                    shp.line.fill.background()
                if e.get("html"):
                    tf = shp.text_frame
                    tf.word_wrap = True
                    first = True
                    for align, bullet, runs in _html_paragraphs(e["html"]):
                        p = tf.paragraphs[0] if first else tf.add_paragraph()
                        first = False
                        p.alignment = aligns[align]
                        if bullet:
                            p.level = 0
                            pPr = p._p.get_or_add_pPr()
                            from pptx.oxml.ns import qn
                            bu = pPr.makeelement(qn("a:buChar"), {"char": "•"})
                            pPr.set("marL", "342900"); pPr.set("indent", "-342900")
                            pPr.append(bu)
                        for text, bold, ital, und, size, col, font in runs:
                            r = p.add_run()
                            r.text = text.replace("\u2028", "\n")
                            r.font.bold, r.font.italic, r.font.underline = bold, ital, und
                            if size:
                                r.font.size = Pt(size)
                            if col:
                                r.font.color.rgb = _rgb(col)
                            if font:
                                r.font.name = font
            if e.get("rot"):
                shp.rotation = float(e["rot"])
            if e.get("role") == "title":
                shp.name = "Title"
        if s.get("notes"):
            ps.notes_slide.notes_text_frame.text = s["notes"]
    prs.core_properties.title = deck.meta.get("title", "")
    prs.save(str(path))


def load_pptx(path: str | Path) -> Deck:
    import html as H
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
    from pptx.exc import PackageNotFoundError

    try:
        prs = Presentation(str(path))
    except (PackageNotFoundError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        raise DeckError(f"Could not read the PowerPoint file: {exc}") from exc
    sw, sh = int(prs.slide_width or 12192000), int(prs.slide_height or 6858000)
    deck = Deck(size=(round(sw / EMU), round(sh / EMU)), theme="Clean",
                meta={"title": prs.core_properties.title or ""})
    shape_kind = {MSO_SHAPE.RECTANGLE: "rect", MSO_SHAPE.ROUNDED_RECTANGLE: "round", MSO_SHAPE.OVAL: "ellipse",
                  MSO_SHAPE.ISOSCELES_TRIANGLE: "triangle", MSO_SHAPE.RIGHT_ARROW: "arrow", MSO_SHAPE.DIAMOND: "diamond",
                  MSO_SHAPE.HEXAGON: "hexagon", MSO_SHAPE.STAR_5_POINT: "star",
                  MSO_SHAPE.ROUNDED_RECTANGULAR_CALLOUT: "callout", MSO_SHAPE.BALLOON: "callout",
                  MSO_SHAPE.PARALLELOGRAM: "parallelogram"}     # BALLOON shares wedgeRoundRectCallout

    def colour(fmt) -> str | None:
        try:
            if fmt.type is not None and fmt.rgb is not None:
                return "#" + str(fmt.rgb).lower()
        except (AttributeError, TypeError, ValueError):
            pass
        return None

    def fill_colour(shp) -> str | None:
        try:
            if shp.fill.type == 1:    # MSO_FILL.SOLID
                return colour(shp.fill.fore_color)
        except (AttributeError, TypeError, ValueError, NotImplementedError):
            pass
        return None

    def text_html(tf, is_title: bool) -> str:
        out = []
        for p in tf.paragraphs:
            al = {1: "left", 2: "center", 3: "right", 4: "justify"}.get(int(p.alignment) if p.alignment else 1, "left")
            spans = []
            for r in p.runs:
                st = []
                sz = r.font.size.pt if r.font.size else (36 if is_title else 20)
                st.append(f"font-size:{sz:g}pt")
                if r.font.bold:
                    st.append("font-weight:700")
                if r.font.italic:
                    st.append("font-style:italic")
                if r.font.underline:
                    st.append("text-decoration:underline")
                c = colour(r.font.color) if r.font.color is not None else None
                if c:
                    st.append(f"color:{c}")
                if r.font.name:
                    st.append(f"font-family:'{H.escape(r.font.name)}'")
                spans.append(f'<span style="{";".join(st)}">{H.escape(r.text)}</span>')
            bullet = p._p.pPr is not None and any(ch.tag.endswith("buChar") for ch in p._p.pPr)
            body = "".join(spans) or "&nbsp;"
            out.append(f"<ul><li>{body}</li></ul>" if bullet else f'<p align="{al}" style="margin:0">{body}</p>')
        return "".join(out)

    def walk(shapes, dx=0, dy=0):
        for shp in shapes:
            if shp.shape_type == MSO_SHAPE_TYPE.GROUP:
                yield from walk(shp.shapes, dx, dy)
                continue
            yield shp

    for ps in prs.slides:
        s = {"layout": "Blank", "notes": "", "bg": None, "transition": "None", "elements": []}
        try:
            if ps.background.fill.type == 1:
                s["bg"] = colour(ps.background.fill.fore_color)
        except (AttributeError, TypeError, ValueError, NotImplementedError):
            pass
        for shp in walk(ps.shapes):
            if shp.left is None or shp.width is None:
                continue
            x, y, w, h = (round(int(v) / EMU) for v in (shp.left, shp.top, shp.width, shp.height))
            kw = {"rot": float(getattr(shp, "rotation", 0) or 0)}
            is_title = shp.name == "Title" or (shp.is_placeholder and "title" in str(shp.placeholder_format.type).lower())
            if shp.shape_type == MSO_SHAPE_TYPE.PICTURE:
                try:
                    img = shp.image
                    kw["media"] = deck.add_media(img.blob, img.ext)
                except (AttributeError, ValueError, KeyError):
                    continue
                s["elements"].append(new_element("image", x, y, w, h, **kw))
                continue
            if shp.shape_type in (MSO_SHAPE_TYPE.LINE,) or shp.__class__.__name__ == "Connector":
                try:
                    lc = colour(shp.line.color)
                except (AttributeError, TypeError):
                    lc = None
                ln = shp._element.find(".//" + "{http://schemas.openxmlformats.org/drawingml/2006/main}ln")
                ends = {} if ln is None else {
                    "arrow_start": any(c.tag.endswith("headEnd") and c.get("type", "none") != "none" for c in ln),
                    "arrow_end": any(c.tag.endswith("tailEnd") and c.get("type", "none") != "none" for c in ln)}
                s["elements"].append(new_element("line", x, y, w, h, line=lc or "#404040", **ends, **kw))
                continue
            kind = "text"
            if shp.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
                try:
                    kind = shape_kind.get(shp.auto_shape_type, "rect")
                except (AttributeError, ValueError, NotImplementedError):
                    kind = "rect"
            kw["fill"] = fill_colour(shp)
            if kind != "text":
                try:
                    kw["line"] = colour(shp.line.color) if shp.line.fill.type == 1 else None
                except (AttributeError, TypeError, ValueError, NotImplementedError):
                    kw["line"] = None
            if shp.has_text_frame and shp.text_frame.text.strip():
                kw["html"] = text_html(shp.text_frame, is_title)
            elif kind == "text":
                continue
            kw["role"] = "title" if is_title else None
            s["elements"].append(new_element(kind, x, y, w, h, **kw))
        if ps.has_notes_slide:
            s["notes"] = ps.notes_slide.notes_text_frame.text
        deck.slides.append(s)
    if not deck.slides:
        deck.slides.append(new_slide("Blank", deck.size, deck.theme))
    return deck
