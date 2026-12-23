"""Future Layout documents: pages, master pages, frames, threaded stories and paragraph styles.

Units are PostScript points (1/72 inch). A .mylayout file is a ZIP: mimetype, layout.json,
stories/<id>.html and media/<name>. Text flows through linked text frames (and their columns) in order,
using Qt's text layout one line at a time, so different frame widths and heights work.
"""
from __future__ import annotations

import copy
import json
import re
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import (QColor, QFont, QImage, QPageLayout, QPageSize, QPainter, QPainterPath, QPdfWriter,
                           QPen, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument, QTextOption)

MIME = "application/x-future-mylayout"
MM = 72 / 25.4
PAGE_SIZES = {"A4": (210, 297), "A5": (148, 210), "A3": (297, 420), "Letter": (215.9, 279.4),
              "DL leaflet": (99, 210), "Business card": (85, 55), "Square": (210, 210)}
TOKEN_PAGE = "{page}"
TOKEN_PAGES = "{pages}"


class LayoutError(Exception):
    pass


def mm(v: float) -> float:
    return v * MM


def to_mm(pt: float) -> float:
    return pt / MM


def new_id() -> str:
    return uuid.uuid4().hex[:10]


# ---------------------------------------------------------------- styles
@dataclass
class ParaStyle:
    name: str
    font: str = "Noto Serif"
    size: float = 10.5
    bold: bool = False
    italic: bool = False
    colour: str = "#1a1a1a"
    align: str = "left"           # left | centre | right | justify
    before: float = 0.0           # space above, pt
    after: float = 6.0            # space below, pt
    leading: int = 130            # line height, % of the font size
    caps: bool = False
    indent: float = 0.0           # first-line indent, pt

    def char_format(self) -> QTextCharFormat:
        f = QTextCharFormat()
        font = QFont(self.font)
        font.setPointSizeF(self.size)
        font.setBold(self.bold)
        font.setItalic(self.italic)
        if self.caps:
            font.setCapitalization(QFont.AllUppercase)
        f.setFont(font, QTextCharFormat.FontPropertiesAll)
        f.setForeground(QColor(self.colour))
        return f

    def block_format(self) -> QTextBlockFormat:
        b = QTextBlockFormat()
        b.setAlignment({"left": Qt.AlignLeft, "centre": Qt.AlignHCenter, "right": Qt.AlignRight,
                        "justify": Qt.AlignJustify}.get(self.align, Qt.AlignLeft))
        b.setTopMargin(self.before)
        b.setBottomMargin(self.after)
        b.setLineHeight(self.leading, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        b.setTextIndent(self.indent)
        b.setProperty(STYLE_PROP, self.name)
        return b


STYLE_PROP = QTextBlockFormat.UserProperty + 1


def default_styles() -> dict[str, ParaStyle]:
    s = [ParaStyle("Body"),
         ParaStyle("Title", "Inter", 34, bold=True, after=10, leading=110),
         ParaStyle("Heading 1", "Inter", 20, bold=True, before=8, after=6, leading=115),
         ParaStyle("Heading 2", "Inter", 13, bold=True, before=6, after=3, leading=120),
         ParaStyle("Intro", "Noto Serif", 13, italic=True, after=8, leading=135),
         ParaStyle("Quote", "Noto Serif", 16, italic=True, colour="#c0392b", align="centre", before=6, after=6),
         ParaStyle("Caption", "Inter", 8, colour="#555555", after=2),
         ParaStyle("Footer", "Inter", 8, colour="#666666", align="centre", after=0)]
    return {x.name: x for x in s}


# ---------------------------------------------------------------- model
@dataclass
class Item:
    kind: str                       # text | image | rect | ellipse | line
    x: float
    y: float
    w: float
    h: float
    id: str = field(default_factory=new_id)
    story: str = ""                 # text frames: the story that flows through them
    columns: int = 1
    gutter: float = 12.0
    inset: float = 0.0
    image: str = ""                 # media name
    fit: str = "fill"               # fill (crop to frame) | fit (whole picture) | stretch
    fill: str = ""                  # "" = none
    stroke: str = ""
    stroke_w: float = 1.0
    radius: float = 0.0
    opacity: float = 1.0
    rotation: float = 0.0

    @property
    def rect(self) -> QRectF:
        return QRectF(self.x, self.y, self.w, self.h)

    def column_rects(self) -> list[QRectF]:
        r = self.rect.adjusted(self.inset, self.inset, -self.inset, -self.inset)
        n = max(1, self.columns)
        cw = (r.width() - self.gutter * (n - 1)) / n
        return [QRectF(r.x() + i * (cw + self.gutter), r.y(), max(1.0, cw), max(1.0, r.height())) for i in range(n)]


@dataclass
class Page:
    master: str = "A"
    items: list = field(default_factory=list)


@dataclass
class Story:
    id: str
    html: str = ""
    styles: list = field(default_factory=list)    # paragraph style name per paragraph


class Layout:
    def __init__(self, size=(mm(210), mm(297)), facing: bool = False) -> None:
        self.width, self.height = size
        self.facing = facing
        self.margins = [mm(15)] * 4            # top, right (outside), bottom, left (inside)
        self.columns = 1
        self.gutter = mm(5)
        self.bleed = mm(3)
        self.masters: dict[str, list[Item]] = {"A": [], "None": []}
        self.pages: list[Page] = [Page()]
        self.stories: dict[str, Story] = {}
        self.styles: dict[str, ParaStyle] = default_styles()
        self.media: dict[str, bytes] = {}
        self.title = ""
        self._docs: dict[str, QTextDocument] = {}       # live story documents
        self._images: dict[str, QImage] = {}

    # ---- stories
    def new_story(self, text: str = "", style: str = "Body") -> Story:
        st = Story(new_id())
        self.stories[st.id] = st
        doc = self._blank_doc()
        cur = QTextCursor(doc)
        for i, para in enumerate(text.split("\n")):
            if i:
                cur.insertBlock()
            apply_style(cur, self.styles.get(style) or self.styles["Body"])
            cur.insertText(para, self.styles.get(style, self.styles["Body"]).char_format())
        self._docs[st.id] = doc
        return st

    def _blank_doc(self) -> QTextDocument:
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        body = self.styles.get("Body") or ParaStyle("Body")
        f = QFont(body.font)
        f.setPointSizeF(body.size)
        doc.setDefaultFont(f)
        return doc

    def story_doc(self, sid: str) -> QTextDocument:
        if sid not in self._docs:
            doc = self._blank_doc()
            st = self.stories.get(sid)
            if st and st.html:
                doc.setHtml(st.html)
                b = doc.begin()
                for name in st.styles:
                    if not b.isValid():
                        break
                    if name:
                        cur = QTextCursor(b)
                        bf = cur.blockFormat()
                        bf.setProperty(STYLE_PROP, name)
                        cur.setBlockFormat(bf)
                    b = b.next()
            self._docs[sid] = doc
        return self._docs[sid]

    def frames_of(self, sid: str) -> list[tuple[int, Item]]:
        """Text frames of a story in reading order: page by page, then the order they were linked."""
        order = self.stories[sid].__dict__.get("order") if sid in self.stories else None
        found = []
        for pi, page in enumerate(self.pages):
            for it in page.items:
                if it.kind == "text" and it.story == sid:
                    found.append((pi, it))
        if order:
            rank = {fid: i for i, fid in enumerate(order)}
            found.sort(key=lambda t: (rank.get(t[1].id, 10 ** 6), t[0]))
        return found

    def link(self, first: Item, second: Item) -> None:
        """Make `second` continue the story of `first` (its own text, if any, is added to the end)."""
        if first.kind != "text" or second.kind != "text" or first is second:
            raise LayoutError("Link two different text frames.")
        sid = first.story
        old = second.story
        if old == sid:
            return
        if old and old in self.stories:
            other = self.story_doc(old)
            if other.toPlainText().strip():
                cur = QTextCursor(self.story_doc(sid))
                cur.movePosition(QTextCursor.End)
                cur.insertBlock()
                cur.insertFragment(_fragment(other))
            if not any(it.story == old for p in self.pages for it in p.items if it is not second):
                self.stories.pop(old, None)
                self._docs.pop(old, None)
        second.story = sid
        order = [it.id for _, it in self.frames_of(sid) if it is not second]
        idx = order.index(first.id) + 1 if first.id in order else len(order)
        order.insert(idx, second.id)
        self.stories[sid].__dict__["order"] = order

    def unlink(self, item: Item) -> None:
        if item.kind == "text" and item.story:
            item.story = self.new_story("").id

    # ---- pages
    def add_page(self, after: int | None = None, master: str = "A") -> int:
        idx = len(self.pages) if after is None else after + 1
        page = Page(master)
        self.pages.insert(idx, page)
        return idx

    def remove_page(self, idx: int) -> None:
        if len(self.pages) <= 1:
            raise LayoutError("A document needs at least one page.")
        self.pages.pop(idx)

    def is_left(self, idx: int) -> bool:
        return self.facing and idx % 2 == 1

    def margin_rect(self, idx: int) -> QRectF:
        t, outside, b, inside = self.margins
        left, right = (outside, inside) if self.is_left(idx) else (inside, outside)
        if not self.facing:
            left, right = inside, outside
        return QRectF(left, t, self.width - left - right, self.height - t - b)

    def column_guides(self, idx: int) -> list[QRectF]:
        r = self.margin_rect(idx)
        n = max(1, self.columns)
        cw = (r.width() - self.gutter * (n - 1)) / n
        return [QRectF(r.x() + i * (cw + self.gutter), r.y(), cw, r.height()) for i in range(n)]

    def all_items(self):
        for pi, p in enumerate(self.pages):
            for it in p.items:
                yield pi, it

    # ---- images
    def add_media(self, path: str | Path) -> str:
        p = Path(path)
        data = p.read_bytes()
        if QImage.fromData(data).isNull():
            raise LayoutError(f"{p.name} isn't a picture Future Layout can read.")
        base = re.sub(r"[^\w.-]", "_", p.stem)[:40] or "image"
        name = f"{base}{p.suffix.lower()}"
        n = 1
        while name in self.media and self.media[name] != data:
            n += 1
            name = f"{base}-{n}{p.suffix.lower()}"
        self.media[name] = data
        return name

    def image(self, name: str) -> QImage:
        if name not in self._images:
            self._images[name] = QImage.fromData(self.media.get(name, b""))
        return self._images[name]

    # ---- save / load
    def sync_stories(self) -> None:
        for sid, doc in self._docs.items():
            if sid in self.stories:
                self.stories[sid].html = doc.toHtml()
                names, b = [], doc.begin()
                while b.isValid():
                    names.append(b.blockFormat().property(STYLE_PROP) or "")
                    b = b.next()
                self.stories[sid].styles = names

    def to_json(self) -> dict:
        self.sync_stories()
        return {"format": "mylayout", "version": 1, "title": self.title, "width": self.width, "height": self.height,
                "facing": self.facing, "margins": self.margins, "columns": self.columns, "gutter": self.gutter,
                "bleed": self.bleed,
                "masters": {k: [asdict(i) for i in v] for k, v in self.masters.items()},
                "pages": [{"master": p.master, "items": [asdict(i) for i in p.items]} for p in self.pages],
                "stories": [{"id": s.id, "styles": s.styles, "order": s.__dict__.get("order", [])}
                            for s in self.stories.values()],
                "styles": [asdict(s) for s in self.styles.values()]}

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        data = self.to_json()
        tmp = path.with_name(path.name + ".part")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(zipfile.ZipInfo("mimetype"), MIME, compress_type=zipfile.ZIP_STORED)
            z.writestr("layout.json", json.dumps(data, indent=1))
            for s in self.stories.values():
                z.writestr(f"stories/{s.id}.html", s.html)
            for name, blob in self.media.items():
                z.writestr(f"media/{name}", blob, compress_type=zipfile.ZIP_STORED)
        tmp.replace(path)
        return path

    @classmethod
    def load(cls, path: str | Path) -> "Layout":
        try:
            with zipfile.ZipFile(path) as z:
                if z.read("mimetype").decode().strip() != MIME:
                    raise LayoutError("This isn't a Future Layout file.")
                d = json.loads(z.read("layout.json"))
                lay = cls.from_json(d)
                for s in lay.stories.values():
                    s.html = z.read(f"stories/{s.id}.html").decode("utf-8")
                for n in z.namelist():
                    if n.startswith("media/") and len(n) > 6:
                        lay.media[n[6:]] = z.read(n)
        except (KeyError, zipfile.BadZipFile, ValueError, OSError) as e:
            raise LayoutError(f"Could not open the file ({e}).") from e
        return lay

    @classmethod
    def from_json(cls, d: dict) -> "Layout":
        lay = cls((d["width"], d["height"]), d.get("facing", False))
        lay.title = d.get("title", "")
        lay.margins = d.get("margins", lay.margins)
        lay.columns = d.get("columns", 1)
        lay.gutter = d.get("gutter", lay.gutter)
        lay.bleed = d.get("bleed", lay.bleed)
        fields = set(Item.__dataclass_fields__)
        mk = lambda x: Item(**{k: v for k, v in x.items() if k in fields})  # noqa: E731
        lay.masters = {k: [mk(i) for i in v] for k, v in d.get("masters", {}).items()} or {"A": [], "None": []}
        lay.pages = [Page(p.get("master", "A"), [mk(i) for i in p.get("items", [])]) for p in d.get("pages", [])] or [Page()]
        lay.stories = {}
        for s in d.get("stories", []):
            st = Story(s["id"], "", s.get("styles", []))
            if s.get("order"):
                st.__dict__["order"] = s["order"]
            lay.stories[st.id] = st
        sf = set(ParaStyle.__dataclass_fields__)
        lay.styles = {s["name"]: ParaStyle(**{k: v for k, v in s.items() if k in sf}) for s in d.get("styles", [])} \
            or default_styles()
        return lay

    def snapshot(self) -> dict:
        """For undo: the whole document as data (media are shared, not copied)."""
        return {"json": copy.deepcopy(self.to_json()), "html": {k: s.html for k, s in self.stories.items()}}

    def restore(self, snap: dict) -> None:
        other = Layout.from_json(snap["json"])
        for k, s in other.stories.items():
            s.html = snap["html"].get(k, "")
        media = self.media
        self.__dict__.update(other.__dict__)
        self.media = media
        self._docs = {}
        self._images = {}


def _fragment(doc: QTextDocument):
    cur = QTextCursor(doc)
    cur.select(QTextCursor.Document)
    return cur.selection()


def apply_style(cursor: QTextCursor, style: ParaStyle, whole_paragraphs: bool = True) -> None:
    """Give the paragraph(s) under the cursor a paragraph style (spacing, alignment and text look)."""
    cursor.beginEditBlock()
    cursor.setBlockFormat(style.block_format())
    if whole_paragraphs:
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        c = QTextCursor(cursor.document())
        c.setPosition(start)
        c.movePosition(QTextCursor.StartOfBlock)
        c.setPosition(end, QTextCursor.KeepAnchor)
        c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        c.setCharFormat(style.char_format())
        c.setBlockFormat(style.block_format())
    cursor.setCharFormat(style.char_format())
    cursor.endEditBlock()


def restyle(doc: QTextDocument, style: ParaStyle) -> int:
    """After a style changes, update every paragraph that uses it. Returns how many changed."""
    n = 0
    b = doc.begin()
    while b.isValid():
        if b.blockFormat().property(STYLE_PROP) == style.name:
            c = QTextCursor(b)
            c.movePosition(QTextCursor.StartOfBlock)
            c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
            c.setBlockFormat(style.block_format())
            c.setCharFormat(style.char_format())
            n += 1
        b = b.next()
    return n


# ---------------------------------------------------------------- text flow
@dataclass
class Placed:
    layout: object      # QTextLayout
    line: int
    pos: QPointF        # where the line's top-left goes on the page


@dataclass
class Flow:
    frames: dict = field(default_factory=dict)    # item id -> list[Placed]
    overset: bool = False
    docs: list = field(default_factory=list)      # keep cloned documents alive


def flow_story(lay: Layout, sid: str, replace: dict | None = None,
               frames: list[Item] | None = None) -> Flow:
    """Lay the story's lines out through its frames' columns in order."""
    src = lay.story_doc(sid)
    doc = src.clone()
    doc.setDocumentMargin(0)
    if replace:
        for k, v in replace.items():
            cur = doc.find(k)
            while not cur.isNull():
                cur.insertText(v)
                cur = doc.find(k, cur)
    frames = frames if frames is not None else [it for _, it in lay.frames_of(sid)]
    cols: list[tuple[str, QRectF]] = [(f.id, r) for f in frames for r in f.column_rects()]
    out = Flow(docs=[doc])
    for f in frames:
        out.frames[f.id] = []
    if not cols:
        out.overset = bool(doc.toPlainText().strip())
        return out
    ci = 0
    y = cols[0][1].top()
    first_in_col = True
    block = doc.begin()
    while block.isValid():
        bf = block.blockFormat()
        layout = block.layout()
        opt = QTextOption(bf.alignment() or Qt.AlignLeft)
        opt.setWrapMode(QTextOption.WordWrap)
        opt.setTextDirection(block.textDirection())
        layout.setTextOption(opt)
        if not first_in_col:
            y += bf.topMargin()
        layout.beginLayout()
        indent_first = bf.textIndent()
        n = 0
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            while True:
                fid, col = cols[ci]
                indent = indent_first if n == 0 else 0
                line.setLineWidth(max(1.0, col.width() - indent))
                h = _line_height(line, bf)
                if y + h <= col.bottom() + 0.01 or first_in_col and y + h <= col.bottom() + h * 0.5 and col.height() < h:
                    break
                ci += 1
                if ci >= len(cols):
                    layout.endLayout()
                    out.overset = True
                    return out
                y = cols[ci][1].top()
                first_in_col = True
            line.setPosition(QPointF(0, 0))
            out.frames[fid].append(Placed(layout, line.lineNumber(), QPointF(col.left() + indent, y)))
            y += h
            first_in_col = False
            n += 1
        layout.endLayout()
        y += bf.bottomMargin()
        block = block.next()
    return out


def _line_height(line, bf: QTextBlockFormat) -> float:
    natural = line.ascent() + line.descent()
    if bf.lineHeightType() == QTextBlockFormat.LineHeightTypes.ProportionalHeight.value and bf.lineHeight() > 0:
        return natural * bf.lineHeight() / 100.0
    return natural + max(0.0, line.leading())


def draw_lines(p: QPainter, placed: list[Placed]) -> None:
    for pl in placed:
        line = pl.layout.lineAt(pl.line)
        # shift so the extra leading sits above the text, like print layout programs
        line.draw(p, pl.pos)


# ---------------------------------------------------------------- drawing a page
class Renderer:
    """Draws pages for the screen, PDF and pictures. Flows are cached until invalidate()."""

    def __init__(self, lay: Layout) -> None:
        self.lay = lay
        self.cache: dict[str, Flow] = {}

    def invalidate(self, sid: str | None = None) -> None:
        if sid:
            self.cache.pop(sid, None)
        else:
            self.cache.clear()

    def flow(self, sid: str) -> Flow:
        if sid not in self.cache:
            self.cache[sid] = flow_story(self.lay, sid)
        return self.cache[sid]

    def overset(self, sid: str) -> bool:
        """True when the story has more text than its frames hold (stories only on master pages don't count)."""
        return sid in self.lay.stories and bool(self.lay.frames_of(sid)) and self.flow(sid).overset

    def draw_page(self, p: QPainter, idx: int, guides: bool = False, master_only: bool = False) -> None:
        lay = self.lay
        page = lay.pages[idx]
        for it in lay.masters.get(page.master, []):
            self.draw_item(p, it, idx, on_master=True)
        if not master_only:
            for it in page.items:
                self.draw_item(p, it, idx)
        if guides:
            p.save()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(214, 64, 159), 0))
            p.drawRect(lay.margin_rect(idx))
            p.setPen(QPen(QColor(110, 80, 220), 0))
            for c in lay.column_guides(idx)[1:]:
                p.drawLine(c.topLeft(), c.bottomLeft())
            for c in lay.column_guides(idx)[:-1]:
                p.drawLine(c.topRight(), c.bottomRight())
            p.restore()

    def draw_item(self, p: QPainter, it: Item, page_idx: int, on_master: bool = False) -> None:
        lay = self.lay
        p.save()
        p.setOpacity(it.opacity)
        if it.rotation:
            c = it.rect.center()
            p.translate(c)
            p.rotate(it.rotation)
            p.translate(-c)
        r = it.rect
        if it.kind in ("rect", "ellipse", "text", "image") and it.fill:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(it.fill))
            if it.kind == "ellipse":
                p.drawEllipse(r)
            else:
                p.drawRoundedRect(r, it.radius, it.radius)
        if it.kind == "image" and it.image:
            img = lay.image(it.image)
            if not img.isNull():
                p.save()
                path = QPainterPath()
                path.addRoundedRect(r, it.radius, it.radius)
                p.setClipPath(path)
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawImage(fit_rect(img.size().toSizeF(), r, it.fit), img)
                p.restore()
        if it.kind == "text" and it.story in lay.stories:
            if on_master:
                fl = flow_story(lay, it.story, {TOKEN_PAGE: str(page_idx + 1), TOKEN_PAGES: str(len(lay.pages))},
                                frames=[it])
            else:
                fl = self.flow(it.story)
            draw_lines(p, fl.frames.get(it.id, []))
        if it.stroke and it.stroke_w > 0:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(it.stroke), it.stroke_w))
            if it.kind == "ellipse":
                p.drawEllipse(r)
            elif it.kind == "line":
                p.drawLine(r.topLeft(), r.bottomRight())
            else:
                p.drawRoundedRect(r, it.radius, it.radius)
        elif it.kind == "line":
            p.setPen(QPen(QColor(it.stroke or "#000000"), it.stroke_w))
            p.drawLine(r.topLeft(), r.bottomRight())
        p.restore()

    # ---- output
    def export_pdf(self, path: str | Path, bleed: bool = True, marks: bool = True, pages: list[int] | None = None) -> Path:
        lay = self.lay
        b = lay.bleed if bleed else 0.0
        slug = 18.0 if marks and b else 0.0
        off = b + slug
        size = QSizeF(lay.width + 2 * off, lay.height + 2 * off)
        w = QPdfWriter(str(path))
        w.setResolution(72)
        w.setCreator("Future Layout (Future OS)")
        w.setTitle(lay.title or Path(path).stem)
        w.setPageLayout(QPageLayout(QPageSize(size, QPageSize.Point, "", QPageSize.ExactMatch), QPageLayout.Portrait,
                                    QMarginsF(0, 0, 0, 0)))
        p = QPainter()
        if not p.begin(w):
            raise LayoutError(f"Could not write {Path(path).name}.")
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        for n, idx in enumerate(pages if pages is not None else range(len(lay.pages))):
            if n:
                w.newPage()
            p.save()
            p.translate(off, off)
            p.setClipRect(QRectF(-b, -b, lay.width + 2 * b, lay.height + 2 * b))
            self.draw_page(p, idx)
            p.restore()
            if marks and b:
                draw_crop_marks(p, off, lay.width, lay.height, b)
        p.end()
        if off:
            _set_print_boxes(Path(path), off, b, lay.width, lay.height)
        return Path(path)

    def page_image(self, idx: int, dpi: float = 150) -> QImage:
        lay = self.lay
        s = dpi / 72
        img = QImage(round(lay.width * s), round(lay.height * s), QImage.Format_RGB32)
        img.fill(QColor("white"))
        p = QPainter(img)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        p.scale(s, s)
        self.draw_page(p, idx)
        p.end()
        return img


def _set_print_boxes(path: Path, off: float, bleed: float, w: float, h: float) -> None:
    """Mark the trim and bleed areas so print shops' software finds them (PDF TrimBox / BleedBox)."""
    try:
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import RectangleObject
    except ImportError:
        return
    rd = PdfReader(str(path))
    wr = PdfWriter()
    for pg in rd.pages:
        top = float(pg.mediabox.height)
        pg.trimbox = RectangleObject([off, top - off - h, off + w, top - off])
        pg.bleedbox = RectangleObject([off - bleed, top - off - h - bleed, off + w + bleed, top - off + bleed])
        wr.add_page(pg)
    wr.add_metadata({k: v for k, v in (rd.metadata or {}).items()})
    tmp = path.with_suffix(".part")
    with open(tmp, "wb") as f:
        wr.write(f)
    tmp.replace(path)


def fit_rect(src: QSizeF, frame: QRectF, mode: str) -> QRectF:
    if mode == "stretch" or src.isEmpty():
        return QRectF(frame)
    sx, sy = frame.width() / src.width(), frame.height() / src.height()
    s = max(sx, sy) if mode == "fill" else min(sx, sy)
    w, h = src.width() * s, src.height() * s
    return QRectF(frame.center().x() - w / 2, frame.center().y() - h / 2, w, h)


def draw_crop_marks(p: QPainter, off: float, w: float, h: float, bleed: float) -> None:
    p.save()
    p.setPen(QPen(QColor("black"), 0.25))
    L = off - bleed - 2            # mark length, ending 2pt before the bleed
    for x in (off, off + w):
        for y0, y1 in ((0, L), (off + h + bleed + 2, off + h + off)):
            p.drawLine(QPointF(x, y0), QPointF(x, y1))
    for y in (off, off + h):
        for x0, x1 in ((0, L), (off + w + bleed + 2, off + w + off)):
            p.drawLine(QPointF(x0, y), QPointF(x1, y))
    p.restore()


# ---------------------------------------------------------------- templates
LOREM = ("Future Layout puts words and pictures on the page exactly where you want them. Text flows from frame "
         "to frame and from column to column, and styles keep every heading and paragraph consistent. "
         "Change a style once and every paragraph that uses it follows.")


def template(kind: str) -> Layout:
    """Starting points: flyer, brochure (tri-fold), magazine, poster, business card, blank."""
    if kind == "brochure":
        lay = Layout((mm(297), mm(210)))
        lay.columns, lay.gutter = 3, mm(20)
        lay.margins = [mm(10)] * 4
    elif kind == "magazine":
        lay = Layout((mm(210), mm(297)), facing=True)
        lay.columns, lay.gutter = 3, mm(4.5)
        lay.margins = [mm(18), mm(14), mm(22), mm(18)]
    elif kind == "poster":
        lay = Layout((mm(297), mm(420)))
        lay.margins = [mm(20)] * 4
    elif kind == "card":
        lay = Layout((mm(85), mm(55)))
        lay.margins = [mm(5)] * 4
        lay.bleed = mm(2)
    else:
        lay = Layout()
        lay.columns = 2 if kind == "flyer" else 1
    if kind == "blank":
        return lay
    if kind == "magazine":
        foot = lay.new_story(f"{TOKEN_PAGE}", "Footer")
        m = lay.margin_rect(0)
        lay.masters["A"].append(Item("text", m.x(), lay.height - lay.margins[2] + mm(6), m.width(), mm(6), story=foot.id))
    if kind == "card":
        lay.styles["Body"].size, lay.styles["Body"].after = 7.5, 2.0
        lay.styles["Heading 1"].size, lay.styles["Heading 1"].before = 13.0, 0.0
        st = lay.new_story("Sam Taylor\nDesigner\n07700 900123 · sam@example.com", "Body")
        doc = lay.story_doc(st.id)
        c = QTextCursor(doc.begin())
        apply_style(c, lay.styles["Heading 1"])
        m = lay.margin_rect(0)
        lay.pages[0].items += [Item("rect", -lay.bleed, -lay.bleed, mm(28) + lay.bleed, lay.height + 2 * lay.bleed,
                                    fill="#f26b3a"),
                               Item("text", mm(33), m.y() + mm(8), m.right() - mm(33), m.height() - mm(8), story=st.id)]
        return lay
    title = {"flyer": "Summer Fair", "brochure": "Visit the Valley", "magazine": "The Future Issue",
             "poster": "Open Day"}.get(kind, "Title")
    t = lay.new_story(title, "Title")
    body = lay.new_story("Heading\n" + "\n".join([LOREM] * {"flyer": 3, "brochure": 4, "poster": 3}.get(kind, 6)), "Body")
    doc = lay.story_doc(body.id)
    apply_style(QTextCursor(doc.begin()), lay.styles["Heading 1"])
    m = lay.margin_rect(0)
    hero_h = m.height() * (0.38 if kind != "brochure" else 0.5)
    if kind == "brochure":
        cols = lay.column_guides(0)
        lay.pages[0].items += [Item("rect", cols[0].x(), cols[0].y(), cols[0].width(), hero_h, fill="#e8eef5"),
                               Item("text", cols[0].x(), cols[0].y() + hero_h + mm(6), cols[0].width(), mm(45), story=t.id),
                               Item("text", cols[1].x(), cols[1].y(), cols[1].width(), cols[1].height(), story=body.id),
                               Item("text", cols[2].x(), cols[2].y(), cols[2].width(), cols[2].height(), story=body.id)]
        lay.stories[body.id].__dict__["order"] = [lay.pages[0].items[2].id, lay.pages[0].items[3].id]
        return lay
    lay.pages[0].items += [
        Item("rect", -lay.bleed, -lay.bleed, lay.width + 2 * lay.bleed, m.y() + hero_h + lay.bleed, fill="#e8eef5"),
        Item("text", m.x(), m.y() + hero_h + mm(6), m.width(), mm(18) if kind != "poster" else mm(40), story=t.id),
        Item("text", m.x(), m.y() + hero_h + mm(30) + (mm(20) if kind == "poster" else 0), m.width(),
             m.bottom() - (m.y() + hero_h + mm(30)) - (mm(20) if kind == "poster" else 0), story=body.id,
             columns=lay.columns, gutter=lay.gutter)]
    if kind == "magazine":
        lay.add_page()
        g = lay.margin_rect(1)
        lay.pages[1].items.append(Item("text", g.x(), g.y(), g.width(), g.height(), story=body.id, columns=3,
                                       gutter=lay.gutter))
    return lay


def text_to_story(lay: Layout, sid: str, text: str, style: str = "Body") -> None:
    doc = lay.story_doc(sid)
    cur = QTextCursor(doc)
    cur.movePosition(QTextCursor.End)
    st = lay.styles.get(style) or lay.styles["Body"]
    for i, para in enumerate(text.replace("\r\n", "\n").split("\n")):
        if i or doc.toPlainText():
            cur.insertBlock()
        cur.setBlockFormat(st.block_format())
        cur.insertText(para, st.char_format())


def import_text_file(lay: Layout, sid: str, path: str | Path) -> None:
    p = Path(path)
    if p.suffix.lower() in (".html", ".htm"):
        doc = lay.story_doc(sid)
        cur = QTextCursor(doc)
        cur.movePosition(QTextCursor.End)
        cur.insertHtml(p.read_text(errors="replace"))
    elif p.suffix.lower() == ".mydoc":
        with zipfile.ZipFile(p) as z:
            html = z.read("content.html").decode("utf-8", "replace")
        cur = QTextCursor(lay.story_doc(sid))
        cur.movePosition(QTextCursor.End)
        cur.insertHtml(html)
    else:
        text_to_story(lay, sid, p.read_text(errors="replace"))


def placeholder_image(w: int = 800, h: int = 500, colour: str = "#9fb3c8") -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(colour))
    ba = QByteArray()
    b = QBuffer(ba)
    b.open(QIODevice.WriteOnly)
    img.save(b, "PNG")
    return bytes(ba.data())
