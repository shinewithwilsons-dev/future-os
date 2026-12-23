"""Future PDF: read, mark up, sign, fill in and rearrange PDF files."""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import (QAction, QActionGroup, QColor, QFont, QIcon, QImage, QKeySequence, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtPdf import QPdfDocument, QPdfDocumentRenderOptions
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGraphicsItem, QGraphicsPathItem,
                               QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem,
                               QGraphicsTextItem, QGraphicsView, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
                               QSplitter, QTabWidget, QToolBar, QVBoxLayout, QWidget)

from . import pdfcore as P

APP = "Future PDF"
ACCENT = "#f26b3a"
GAP = 18          # points between pages
RENDER = 2.0      # pixels per point for page pictures

TOOLS = [  # key, label, tip
    ("select", "➤ Select", "Select, move and delete your marks (Delete key)"),
    ("highlight", "▮ Highlight", "Drag over text to highlight it"),
    ("note", "🗨 Note", "Click to add a sticky note"),
    ("text", "T Add text", "Drag a box, then type"),
    ("edit", "✏ Edit text", "Click a line of the page's own text to change it"),
    ("redact", "⬛ Redact", "Drag over anything private: it is removed from the file for good when you save"),
    ("ink", "〰 Draw", "Draw freehand"),
    ("sign", "✍ Sign", "Draw or type your signature, then click where it goes"),
    ("picture", "🖼 Picture", "Place a picture, then click where it goes"),
]


def png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba.data())


def render_page(doc: QPdfDocument, i: int, scale: float) -> QImage:
    """Page i on white paper, with its notes and highlights, at scale pixels per point."""
    s = doc.pagePointSize(i)
    size = QSize(max(1, round(s.width() * scale)), max(1, round(s.height() * scale)))
    opts = QPdfDocumentRenderOptions()
    opts.setRenderFlags(QPdfDocumentRenderOptions.RenderFlag.Annotations)
    img = doc.render(i, size, opts)
    out = QImage(size, QImage.Format_RGB32)
    out.fill(QColor("white"))
    if not img.isNull():
        p = QPainter(out)
        p.drawImage(0, 0, img)
        p.end()
    return out


# ---- marks shown on the page ----------------------------------------------------------------
class MarkItem(QGraphicsRectItem):
    """A pending change (not yet saved into the file). Its rect is in page points."""

    def __init__(self, mark: P.Mark, page_item: "PageItem") -> None:
        x, y, w, h = mark.rect
        super().__init__(0, 0, w, h, page_item)
        self.mark = mark
        self.setPos(x, y)
        self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable)
        self.setZValue(5)
        self.parts = []      # keep child items alive (PySide drops children made inside __init__ otherwise)
        k = mark.kind
        if k == "highlight":
            c = QColor(mark.colour)
            c.setAlpha(110)
            self.setBrush(c)
            self.setPen(Qt.NoPen)
        elif k in ("whiteout", "edit"):
            self.setBrush(QColor("#ffffff") if k == "edit" else QColor(mark.colour or "#ffffff"))
            self.setPen(QPen(QColor("#9e9e9e") if k == "whiteout" else QColor(ACCENT), 0.6, Qt.DashLine))
        elif k == "redact":
            self.setBrush(QColor(mark.colour or "#000000"))
            self.setPen(QPen(QColor("#e53935"), 1.0, Qt.DashLine))
            self.setToolTip("Redacted: everything under this box is removed when you save")
        elif k == "note":
            self.setBrush(QColor(mark.colour))
            self.setPen(QPen(QColor("#5d4b00"), 0.8))
            self.setToolTip(mark.text)
            t = QGraphicsSimpleTextItem("🗨", self)
            t.setPos(3, 1)
            self.parts.append(t)
        else:
            self.setPen(QPen(QColor(ACCENT), 0.6, Qt.DashLine) if k in ("text", "image") else Qt.NoPen)
        if k in ("text", "whiteout", "edit", "redact") and mark.text:
            t = QGraphicsTextItem(self)
            if k == "redact":
                ink = "#000000" if QColor(mark.colour or "#000000").lightness() > 128 else "#ffffff"
            else:
                ink = mark.colour if k in ("text", "edit") else "#000000"
            t.setDefaultTextColor(QColor(ink))
            f = QFont({"Sans": "Helvetica", "Serif": "Times", "Mono": "Courier"}.get(mark.font, "Helvetica"))
            f.setPixelSize(max(1, round(mark.size)))
            f.setBold(mark.bold)
            f.setItalic(mark.italic)
            t.setFont(f)
            t.document().setDocumentMargin(0)
            t.setTextWidth(w if k != "edit" else max(w, page_item.size.width() - x - 18))
            t.setPlainText(mark.text)
            t.setPos(1, -mark.size * 0.15)
            self.parts.append(t)
        if k == "image" and mark.image:
            pm = QPixmap()
            pm.loadFromData(mark.image)
            pi = QGraphicsPixmapItem(pm.scaled(QSize(round(w * RENDER), round(h * RENDER)), Qt.KeepAspectRatio,
                                               Qt.SmoothTransformation), self)
            pi.setScale(1 / RENDER)
            pi.setPos((w - pi.boundingRect().width() / RENDER) / 2, (h - pi.boundingRect().height() / RENDER) / 2)
            self.parts.append(pi)
        if k == "ink":
            path = QPainterPath()
            for stroke in mark.points:
                if stroke:
                    path.moveTo(stroke[0][0] - x, stroke[0][1] - y)
                    for px, py in stroke[1:]:
                        path.lineTo(px - x, py - y)
            pi = QGraphicsPathItem(path, self)
            pi.setPen(QPen(QColor(mark.colour), mark.size, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            self.parts.append(pi)

    def current(self) -> P.Mark:
        """The mark with its moved position."""
        m = self.mark
        x0, y0 = m.rect[0], m.rect[1]
        dx, dy = self.pos().x() - x0, self.pos().y() - y0
        pts = [[(px + dx, py + dy) for px, py in s] for s in m.points]
        return P.Mark(m.kind, m.page, (self.pos().x(), self.pos().y(), m.rect[2], m.rect[3]), m.text, m.colour,
                      m.size, m.font, m.image, pts)

    def paint(self, p, opt, w=None) -> None:
        super().paint(p, opt, w)
        if self.isSelected():
            p.setPen(QPen(QColor(ACCENT), 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(self.rect())


class PageItem(QGraphicsRectItem):
    """One page, in points. The page picture is a child drawn at RENDER pixels per point."""

    def __init__(self, index: int, size: QSizeF) -> None:
        super().__init__(0, 0, size.width(), size.height())
        self.index = index
        self.size = size
        self.setPen(Qt.NoPen)
        self.setBrush(QColor("white"))
        self.picture = QGraphicsPixmapItem(self)   # kept as an attribute so it stays alive
        self.picture.setScale(1 / RENDER)
        self.picture.setTransformationMode(Qt.SmoothTransformation)

    def setPixmap(self, pm: QPixmap) -> None:
        self.picture.setPixmap(pm)

    def page_rect(self) -> QRectF:
        return QRectF(self.pos(), self.size)


# ---- the page view ----------------------------------------------------------------------------
class PageView(QGraphicsView):
    marked = Signal(object)          # MarkItem added
    page_changed = Signal(int)

    def __init__(self, win: "PdfWindow") -> None:
        super().__init__()
        self.win = win
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        self.setBackgroundBrush(QColor("#3a3a3a"))
        self.setDragMode(QGraphicsView.NoDrag)
        self.pages: list[PageItem] = []
        self.zoom = 1.0
        self.drag_start: QPointF | None = None
        self.rubber: QGraphicsRectItem | None = None
        self.stroke: list | None = None
        self.stroke_item: QGraphicsPathItem | None = None
        self.verticalScrollBar().valueChanged.connect(lambda _: self.page_changed.emit(self.current_page()))

    # layout and rendering
    def load(self, doc: QPdfDocument) -> None:
        self.scene().clear()
        self.pages = []
        y = GAP
        width = max((doc.pagePointSize(i).width() for i in range(doc.pageCount())), default=595)
        for i in range(doc.pageCount()):
            size = doc.pagePointSize(i)
            item = PageItem(i, size)
            item.setPixmap(QPixmap.fromImage(render_page(doc, i, RENDER)))
            item.setPos((width - size.width()) / 2, y)
            shadow = self.scene().addRect(QRectF(item.pos() + QPointF(2, 3), size), Qt.NoPen, QColor(0, 0, 0, 80))
            shadow.setZValue(-1)
            self.scene().addItem(item)
            self.pages.append(item)
            y += size.height() + GAP
        self.scene().setSceneRect(QRectF(-GAP, 0, width + GAP * 2, y))

    def set_zoom(self, z: float) -> None:
        self.zoom = max(0.2, min(5.0, z))
        self.resetTransform()
        self.scale(self.zoom, self.zoom)

    def fit_width(self) -> None:
        w = self.scene().sceneRect().width()
        if w > 0:
            self.set_zoom((self.viewport().width() - 24) / w)

    def current_page(self) -> int:
        centre = self.mapToScene(self.viewport().rect().center())
        for p in self.pages:
            if p.y() + p.size.height() + GAP / 2 >= centre.y():
                return p.index
        return max(0, len(self.pages) - 1)

    def go_to(self, index: int) -> None:
        if 0 <= index < len(self.pages):
            p = self.pages[index]
            self.verticalScrollBar().setValue(round(self.mapFromScene(QPointF(0, p.y() - GAP / 2)).y()
                                                    + self.verticalScrollBar().value()))

    def page_at(self, pt: QPointF) -> PageItem | None:
        for p in self.pages:
            if p.page_rect().contains(pt):
                return p
        return None

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15))
            self.win.update_status()
        else:
            super().wheelEvent(e)

    # tools
    def mousePressEvent(self, e) -> None:
        tool = self.win.tool
        pt = self.mapToScene(e.position().toPoint())
        page = self.page_at(pt)
        if tool == "select" or e.button() != Qt.LeftButton or page is None:
            super().mousePressEvent(e)
            return
        local = pt - page.pos()
        if tool in ("note", "sign", "picture", "edit"):
            self.win.place(tool, page, local)
            return
        self.drag_start = pt
        if tool == "ink":
            self.stroke = [(local.x(), local.y())]
            self.stroke_item = self.scene().addPath(QPainterPath(pt), QPen(QColor(self.win.colour("ink")),
                                                                         self.win.ink_size.value(), Qt.SolidLine,
                                                                         Qt.RoundCap, Qt.RoundJoin))
            self.stroke_item.setZValue(10)
            self.stroke_page = page
            return
        self.rubber = self.scene().addRect(QRectF(pt, pt), QPen(QColor(ACCENT), 0.8, Qt.DashLine),
                                           QColor(242, 107, 58, 40))
        self.rubber.setZValue(10)
        self.rubber_page = page

    def mouseMoveEvent(self, e) -> None:
        pt = self.mapToScene(e.position().toPoint())
        if self.stroke is not None:
            page = self.stroke_page
            r = page.page_rect()
            pt = QPointF(min(max(pt.x(), r.left()), r.right()), min(max(pt.y(), r.top()), r.bottom()))
            local = pt - page.pos()
            self.stroke.append((local.x(), local.y()))
            path = self.stroke_item.path()
            path.lineTo(pt)
            self.stroke_item.setPath(path)
            return
        if self.rubber is not None:
            r = self.rubber_page.page_rect()
            pt = QPointF(min(max(pt.x(), r.left()), r.right()), min(max(pt.y(), r.top()), r.bottom()))
            self.rubber.setRect(QRectF(self.drag_start, pt).normalized())
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self.stroke is not None:
            pts, page = self.stroke, self.stroke_page
            self.scene().removeItem(self.stroke_item)
            self.stroke, self.stroke_item = None, None
            if len(pts) > 1:
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                m = P.Mark("ink", page.index, (min(xs), min(ys), max(1, max(xs) - min(xs)), max(1, max(ys) - min(ys))),
                           colour=self.win.colour("ink"), size=self.win.ink_size.value(), points=[pts])
                self.win.add_mark(m)
            return
        if self.rubber is not None:
            r = self.rubber.rect()
            page = self.rubber_page
            self.scene().removeItem(self.rubber)
            self.rubber = None
            local = QRectF(r.topLeft() - page.pos(), r.size())
            self.win.drag_done(self.win.tool, page, local)
            return
        super().mouseReleaseEvent(e)


# ---- dialogs --------------------------------------------------------------------------------
class SignaturePad(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(520, 180)
        self.strokes: list[list[QPointF]] = []
        self.setCursor(Qt.CrossCursor)

    def clear(self) -> None:
        self.strokes = []
        self.update()

    def mousePressEvent(self, e) -> None:
        self.strokes.append([e.position()])

    def mouseMoveEvent(self, e) -> None:
        if self.strokes:
            self.strokes[-1].append(e.position())
            self.update()

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("white"))
        p.setPen(QPen(QColor("#bbbbbb"), 1, Qt.DashLine))
        p.drawLine(20, self.height() - 40, self.width() - 20, self.height() - 40)
        self.draw(p, QColor("#1e3a8a"))

    def draw(self, p: QPainter, colour: QColor) -> None:
        p.setPen(QPen(colour, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for s in self.strokes:
            for a, b in zip(s, s[1:]):
                p.drawLine(a, b)

    def image(self) -> QImage | None:
        if not any(len(s) > 1 for s in self.strokes):
            return None
        img = QImage(self.size() * 2, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(2, 2)
        self.draw(p, QColor("#1e3a8a"))
        p.end()
        return crop(img)


def crop(img: QImage) -> QImage:
    """Trim transparent edges."""
    w, h = img.width(), img.height()
    xs, ys = [], []
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            if img.pixelColor(x, y).alpha() > 0:
                xs.append(x)
                ys.append(y)
    if not xs:
        return img
    return img.copy(max(0, min(xs) - 6), max(0, min(ys) - 6), max(xs) - min(xs) + 12, max(ys) - min(ys) + 12)


def typed_signature(name: str) -> QImage:
    f = QFont("URW Chancery L")
    if not QFont(f).exactMatch():
        f = QFont("Z003")
    f.setItalic(True)
    f.setPixelSize(96)
    img = QImage(1100, 200, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setFont(f)
    p.setPen(QColor("#1e3a8a"))
    p.drawText(QRectF(10, 0, 1080, 200), Qt.AlignVCenter | Qt.AlignLeft, name)
    p.end()
    return crop(img)


class SignDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Your signature")
        v = QVBoxLayout(self)
        tabs = QTabWidget()
        draw = QWidget()
        dv = QVBoxLayout(draw)
        self.pad = SignaturePad()
        dv.addWidget(QLabel("Sign with your mouse, touchpad or pen:"))
        dv.addWidget(self.pad)
        clear = QPushButton("Clear")
        clear.clicked.connect(self.pad.clear)
        dv.addWidget(clear, 0, Qt.AlignLeft)
        typed = QWidget()
        tv = QFormLayout(typed)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Your full name")
        tv.addRow("Name", self.name)
        tabs.addTab(draw, "Draw")
        tabs.addTab(typed, "Type")
        self.tabs = tabs
        v.addWidget(tabs)
        note = QLabel("This adds a picture of your signature. It is not a certified digital signature.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#aaa;")
        v.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def image(self) -> QImage | None:
        if self.tabs.currentIndex() == 0:
            return self.pad.image()
        return typed_signature(self.name.text().strip()) if self.name.text().strip() else None


class TextDialog(QDialog):
    def __init__(self, parent, title: str, text: str = "", size: float = 12, colour: str = "#000000",
                 font: str = "Sans", show_style: bool = True) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        f = QFormLayout(self)
        self.text = QPlainTextEdit(text)
        self.text.setMinimumSize(360, 110)
        f.addRow("Text", self.text)
        self.font = QComboBox()
        self.font.addItems(list(P.FONTS))
        self.font.setCurrentText(font)
        self.size = QDoubleSpinBox()
        self.size.setRange(4, 96)
        self.size.setValue(size)
        self.colour = colour
        self.col_btn = QPushButton()
        self.col_btn.clicked.connect(self.pick)
        self._show_col()
        if show_style:
            f.addRow("Font", self.font)
            f.addRow("Size", self.size)
            f.addRow("Colour", self.col_btn)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _show_col(self) -> None:
        self.col_btn.setText(self.colour)
        self.col_btn.setStyleSheet(f"background:{self.colour}; color:{'#000' if QColor(self.colour).lightness() > 140 else '#fff'};")

    def pick(self) -> None:
        c = QColorDialog.getColor(QColor(self.colour), self)
        if c.isValid():
            self.colour = c.name()
            self._show_col()


class FormDialog(QDialog):
    def __init__(self, parent, fields: list[P.FormField]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Fill in form")
        v = QVBoxLayout(self)
        form = QFormLayout()
        self.widgets = {}
        for fld in fields:
            if fld.kind == "text":
                w = QLineEdit(fld.value)
            elif fld.kind == "check":
                w = QCheckBox()
                w.setChecked(fld.value not in ("", "Off"))
                w.on_value = fld.options[0] if fld.options else "Yes"
            elif fld.kind in ("choice", "radio"):
                w = QComboBox()
                w.addItems([""] + fld.options)
                w.setCurrentText(fld.value if fld.value != "Off" else "")
            else:
                continue
            self.widgets[fld.name] = w
            form.addRow(fld.name, w)
        if not self.widgets:
            form.addRow(QLabel("This PDF has no fields to fill in."))
        v.addLayout(form)
        self.flatten = QCheckBox("Lock the answers in (flatten), so they can't be changed")
        v.addWidget(self.flatten)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def values(self) -> dict[str, str]:
        out = {}
        for k, w in self.widgets.items():
            if isinstance(w, QLineEdit):
                out[k] = w.text()
            elif isinstance(w, QCheckBox):
                out[k] = w.on_value if w.isChecked() else "Off"
            else:
                out[k] = w.currentText() or "Off"
        return out


class RedactDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("Redact")
        f = QFormLayout(self)
        info = QLabel("Everything under the box (words, pictures) is removed from the file when you save, "
                      "so it can't be copied, searched or uncovered.")
        info.setWordWrap(True)
        f.addRow(info)
        self.colour = QComboBox()
        self.colour.addItems(["Black box", "White box"])
        f.addRow("Box", self.colour)
        self.text = QLineEdit()
        self.text.setPlaceholderText("Optional, e.g. REDACTED or new words")
        f.addRow("Write on it", self.text)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def fill(self) -> str:
        return "#000000" if self.colour.currentIndex() == 0 else "#ffffff"


class ProtectDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("Protect with a password")
        f = QFormLayout(self)
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        self.print_ok = QCheckBox("Allow printing")
        self.print_ok.setChecked(True)
        self.copy_ok = QCheckBox("Allow copying text")
        f.addRow("Password", self.pw)
        f.addRow("Again", self.pw2)
        f.addRow(self.print_ok)
        f.addRow(self.copy_ok)
        f.addRow(QLabel("Uses AES-256. If the password is lost, the file can't be opened."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.check)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def check(self) -> None:
        if self.pw.text() != self.pw2.text():
            QMessageBox.warning(self, APP, "The two passwords are different.")
        elif len(self.pw.text()) < 4:
            QMessageBox.warning(self, APP, "Use at least 4 characters.")
        else:
            self.accept()


# ---- main window -----------------------------------------------------------------------------
class PdfWindow(QMainWindow):
    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        self.tmp = Path(tempfile.mkdtemp(prefix="future-pdf-"))
        self.path: Path | None = None       # the user's file
        self.work: Path | None = None       # working copy (all structural edits)
        self.password = ""
        self.history: list[Path] = []       # earlier working copies, for undo
        self.marks: list[MarkItem] = []
        self.modified = False
        self.colours = {"highlight": "#ffeb3b", "ink": "#1e3a8a", "text": "#000000", "note": "#ffd54f"}
        self.pending: tuple | None = None   # (kind, png) waiting for a click to place
        self.tool = "select"
        self.doc = QPdfDocument(self)
        self.setWindowTitle(APP)
        self.setAcceptDrops(True)
        self._build()
        self._style()
        self.resize(1280, 860)
        if path:
            self.open_file(path)
        else:
            self.show_empty()

    # ---- UI ----
    def _build(self) -> None:
        mb = self.menuBar()
        fm = mb.addMenu("&File")
        self._act(fm, "Open…", self.open_dialog, QKeySequence.Open)
        self._act(fm, "Save", self.save, QKeySequence.Save)
        self._act(fm, "Save as…", self.save_as, QKeySequence.SaveAs)
        fm.addSeparator()
        self._act(fm, "Combine PDFs…", self.combine)
        self._act(fm, "Pictures to PDF…", self.pictures_to_pdf)
        self._act(fm, "Export page as picture…", self.export_png)
        self._act(fm, "Print…", self.print_pdf, QKeySequence.Print)
        fm.addSeparator()
        self._act(fm, "Document details…", self.details)
        self._act(fm, "Close", self.close, QKeySequence.Close)
        em = mb.addMenu("&Edit")
        self._act(em, "Undo", self.undo, QKeySequence.Undo)
        self._act(em, "Delete selected mark", self.delete_selected, QKeySequence.Delete)
        self._act(em, "Find…", lambda: self.find_box.setFocus(), QKeySequence.Find)
        pm = mb.addMenu("&Pages")
        self._act(pm, "Rotate right", lambda: self.rotate(90), "Ctrl+R")
        self._act(pm, "Rotate left", lambda: self.rotate(-90), "Ctrl+Shift+R")
        self._act(pm, "Move up", lambda: self.move_page(-1))
        self._act(pm, "Move down", lambda: self.move_page(1))
        self._act(pm, "Delete page", self.delete_pages)
        pm.addSeparator()
        self._act(pm, "Extract pages…", self.extract_pages)
        self._act(pm, "Split into files…", self.split_file)
        tm = mb.addMenu("&Tools")
        self._act(tm, "Fill in form…", self.fill_form)
        self._act(tm, "Make scanned pages searchable (OCR)…", self.run_ocr)
        self._act(tm, "Protect with password…", self.protect)
        self._act(tm, "Remove password…", self.remove_password)
        self._act(tm, "Make file smaller…", self.make_smaller)
        vm = mb.addMenu("&View")
        self._act(vm, "Zoom in", lambda: self.zoom_by(1.2), QKeySequence.ZoomIn)
        self._act(vm, "Zoom out", lambda: self.zoom_by(1 / 1.2), QKeySequence.ZoomOut)
        self._act(vm, "Fit width", self.fit, "Ctrl+0")
        self._act(vm, "Actual size", lambda: self.set_zoom(1.0), "Ctrl+1")

        tb = QToolBar("Tools")
        tb.setObjectName("tools")
        tb.setMovable(False)
        group = QActionGroup(self)
        self.tool_actions = {}
        for key, label, tip in TOOLS:
            a = QAction(label, self, checkable=True)
            a.setToolTip(tip)
            a.triggered.connect(lambda _=False, k=key: self.set_tool(k))
            group.addAction(a)
            tb.addAction(a)
            self.tool_actions[key] = a
        self.tool_actions["select"].setChecked(True)
        tb.addSeparator()
        self.col_btn = QPushButton("Colour")
        self.col_btn.clicked.connect(self.pick_colour)
        tb.addWidget(self.col_btn)
        self.ink_size = QDoubleSpinBox()
        self.ink_size.setRange(0.5, 12)
        self.ink_size.setValue(2)
        self.ink_size.setPrefix("Pen ")
        self.ink_size.setSuffix(" pt")
        tb.addWidget(self.ink_size)
        tb.addSeparator()
        save = QPushButton("Save")
        save.setObjectName("primary")
        save.clicked.connect(self.save)
        tb.addWidget(save)
        self.addToolBar(tb)

        split = QSplitter()
        side = QWidget()
        sv = QVBoxLayout(side)
        sv.setContentsMargins(6, 6, 6, 6)
        self.find_box = QLineEdit()
        self.find_box.setPlaceholderText("Find in document (Ctrl+F)")
        self.find_box.returnPressed.connect(self.find)
        sv.addWidget(self.find_box)
        self.results = QListWidget()
        self.results.setMaximumHeight(140)
        self.results.hide()
        self.results.itemActivated.connect(lambda it: self.view.go_to(it.data(Qt.UserRole)))
        self.results.itemClicked.connect(lambda it: self.view.go_to(it.data(Qt.UserRole)))
        sv.addWidget(self.results)
        self.thumbs = QListWidget()
        self.thumbs.setViewMode(QListWidget.IconMode)
        self.thumbs.setFlow(QListWidget.TopToBottom)
        self.thumbs.setWrapping(False)
        self.thumbs.setIconSize(QSize(150, 200))
        self.thumbs.setSpacing(6)
        self.thumbs.setSelectionMode(QListWidget.ExtendedSelection)
        self.thumbs.setMovement(QListWidget.Static)
        self.thumbs.itemClicked.connect(lambda it: self.view.go_to(it.data(Qt.UserRole)))
        sv.addWidget(self.thumbs, 1)
        row = QHBoxLayout()
        for label, tip, fn in (("⟳", "Rotate right", lambda: self.rotate(90)), ("↑", "Move up", lambda: self.move_page(-1)),
                               ("↓", "Move down", lambda: self.move_page(1)), ("🗑", "Delete page", self.delete_pages)):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        sv.addLayout(row)
        side.setMinimumWidth(190)
        side.setMaximumWidth(260)
        self.view = PageView(self)
        self.view.page_changed.connect(self.on_page_changed)
        split.addWidget(side)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        self.setCentralWidget(split)
        sb = self.statusBar()
        self.page_lab = QLabel()
        self.zoom_lab = QLabel()
        self.hint = QLabel()
        sb.addWidget(self.hint, 1)
        sb.addPermanentWidget(self.page_lab)
        sb.addPermanentWidget(self.zoom_lab)
        self.set_tool("select")

    def _act(self, menu, text, fn, key=None) -> QAction:
        a = menu.addAction(text)
        a.triggered.connect(lambda *_: fn())
        if key:
            a.setShortcut(QKeySequence(key))
        return a

    def _style(self) -> None:
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background: #2b2b2b; color: #e6e6e6; }}
            QMenuBar {{ background: #232323; }} QMenuBar::item:selected {{ background: {ACCENT}; }}
            QMenu {{ background: #2f2f2f; border: 1px solid #444; }} QMenu::item:selected {{ background: {ACCENT}; }}
            QToolBar {{ background: #262626; border: none; spacing: 3px; padding: 4px; }}
            QToolBar QToolButton {{ padding: 5px 9px; border-radius: 5px; }}
            QToolButton:checked {{ background: {ACCENT}; color: white; }}
            QToolButton:hover {{ background: #444; }}
            QListWidget {{ background: #333; border: 1px solid #444; border-radius: 6px; }}
            QListWidget::item:selected {{ background: #5a4038; border-radius: 4px; }}
            QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox, QPlainTextEdit {{ background: #3a3a3a; border: 1px solid #555; border-radius: 5px; padding: 4px; }}
            QLineEdit:focus {{ border-color: {ACCENT}; }}
            QPushButton {{ background: #3f3f3f; border: 1px solid #555; border-radius: 5px; padding: 5px 10px; }}
            QPushButton:hover {{ border-color: {ACCENT}; }}
            QPushButton#primary {{ background: {ACCENT}; color: white; border: none; font-weight: 600; padding: 5px 16px; }}
            QStatusBar {{ background: #232323; }}
            QTabWidget::pane {{ border: 1px solid #444; }}
        """)

    # ---- state ----
    def show_empty(self) -> None:
        self.view.scene().clear()
        self.view.pages = []
        t = self.view.scene().addText("Open a PDF (Ctrl+O) or drop one here.")
        t.setDefaultTextColor(QColor("#cccccc"))
        f = QFont()
        f.setPixelSize(20)
        t.setFont(f)
        self.thumbs.clear()
        self.update_status()

    def update_status(self) -> None:
        n = self.doc.pageCount() if self.work else 0
        self.page_lab.setText(f"  Page {self.view.current_page() + 1} of {n}  " if n else "")
        self.zoom_lab.setText(f"  {round(self.view.zoom * 100)} %  ")
        name = self.path.name if self.path else APP
        self.setWindowTitle(f"{name}{' *' if self.modified else ''} - {APP}" if self.path else APP)

    def on_page_changed(self, i: int) -> None:
        self.update_status()
        it = self.thumbs.item(i)
        if it and not it.isSelected() and len(self.thumbs.selectedItems()) <= 1:
            self.thumbs.blockSignals(True)
            self.thumbs.setCurrentItem(it)
            self.thumbs.blockSignals(False)

    def set_tool(self, key: str) -> None:
        self.tool = key
        self.tool_actions[key].setChecked(True)
        self.hint.setText("  " + next(t[2] for t in TOOLS if t[0] == key))
        self.view.setDragMode(QGraphicsView.RubberBandDrag if key == "select" else QGraphicsView.NoDrag)
        self.view.viewport().setCursor(Qt.ArrowCursor if key == "select" else
                                       Qt.IBeamCursor if key in ("text", "highlight", "edit") else Qt.CrossCursor)
        for m in self.marks:
            m.setFlag(QGraphicsItem.ItemIsMovable, key == "select")
        if key == "sign":
            dlg = SignDialog(self)
            if dlg.exec() and (img := dlg.image()) is not None:
                self.pending = ("sign", png_bytes(img), img.width() / img.height())
                self.hint.setText("  Click where your signature goes")
            else:
                self.set_tool("select")
        elif key == "picture":
            path, _ = QFileDialog.getOpenFileName(self, "Picture", str(Path.home() / "Pictures"),
                                                  "Pictures (*.png *.jpg *.jpeg *.webp *.bmp)")
            img = QImage(path) if path else QImage()
            if img.isNull():
                self.set_tool("select")
            else:
                if img.width() > 2000:
                    img = img.scaledToWidth(2000, Qt.SmoothTransformation)
                self.pending = ("picture", png_bytes(img), img.width() / img.height())
                self.hint.setText("  Click where the picture goes")

    def colour(self, kind: str) -> str:
        return self.colours.get(kind, "#000000")

    def pick_colour(self) -> None:
        kind = self.tool if self.tool in self.colours else "highlight"
        c = QColorDialog.getColor(QColor(self.colours[kind]), self, f"Colour for {kind}")
        if c.isValid():
            self.colours[kind] = c.name()
            self.col_btn.setStyleSheet(f"border-bottom: 3px solid {c.name()};")

    # ---- files ----
    def open_dialog(self) -> None:
        if not self.ok_to_leave():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open PDF", str(Path.home() / "Documents"), "PDF files (*.pdf)")
        if path:
            self.open_file(path)

    def open_file(self, path: str | Path) -> bool:
        path = Path(path)
        password = ""
        if P.needs_password(path):
            password, ok = QInputDialog.getText(self, APP, f"{path.name} is protected. Password:", QLineEdit.Password)
            if not ok:
                return False
        try:
            P.open_pdf(path, password)
        except P.PdfError as e:
            QMessageBox.warning(self, APP, str(e))
            return False
        self.path, self.password = path, password
        self.history = []
        self.marks = []
        self.work = self._next_work()
        if password:
            P.unlock(path, password, self.work)
        else:
            shutil.copyfile(path, self.work)
        self.modified = False
        self.reload()
        self.fit()
        scanned = P.pages_without_text(self.work)
        if scanned:
            self.statusBar().showMessage(f"{len(scanned)} page(s) look scanned. Tools > Make scanned pages searchable "
                                         "lets you search, copy and edit their text.", 10000)
        return True

    def _next_work(self) -> Path:
        return self.tmp / f"work-{len(list(self.tmp.iterdir()))}.pdf"

    def reload(self, keep_page: int | None = None) -> None:
        self.doc.close()
        self.doc.load(str(self.work))
        self.view.load(self.doc)
        self.marks = []
        self.thumbs.clear()
        for i in range(self.doc.pageCount()):
            img = render_page(self.doc, i, 0.25)
            it = QListWidgetItem(QIcon(QPixmap.fromImage(img)), str(i + 1))
            it.setData(Qt.UserRole, i)
            it.setTextAlignment(Qt.AlignHCenter)
            self.thumbs.addItem(it)
        if keep_page is not None:
            self.view.go_to(min(keep_page, self.doc.pageCount() - 1))
        self.update_status()

    def step(self, fn, keep_page: int | None = None) -> bool:
        """Run a change that writes a new working copy (keeping the old one for Undo)."""
        if not self.work:
            return False
        self.commit_marks()
        new = self._next_work()
        try:
            fn(self.work, new)
        except P.PdfError as e:
            QMessageBox.warning(self, APP, str(e))
            return False
        self.history.append(self.work)
        self.work = new
        self.modified = True
        self.reload(self.view.current_page() if keep_page is None else keep_page)
        return True

    def commit_marks(self) -> None:
        if self.marks and self.work:
            marks = [m.current() for m in self.marks]
            new = self._next_work()
            P.apply_marks(self.work, marks, new)
            self.history.append(self.work)
            self.work = new
            self.marks = []

    def save(self) -> bool:
        if not self.work:
            return False
        if not self.path:
            return self.save_as()
        return self.write_to(self.path)

    def save_as(self) -> bool:
        if not self.work:
            return False
        start = str(self.path or Path.home() / "Documents" / "document.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Save PDF", start, "PDF files (*.pdf)")
        if not path:
            return False
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        return self.write_to(Path(path))

    def write_to(self, target: Path) -> bool:
        page = self.view.current_page()
        try:
            self.commit_marks()
            if self.password:
                P.protect(self.work, target, self.password)
            else:
                tmp = target.with_name(target.name + ".part")
                shutil.copyfile(self.work, tmp)
                tmp.replace(target)
        except (P.PdfError, OSError) as e:
            QMessageBox.warning(self, APP, f"Could not save: {e}")
            return False
        self.path = target
        self.modified = False
        self.reload(page)
        self.statusBar().showMessage(f"Saved {target.name}", 4000)
        return True

    def ok_to_leave(self) -> bool:
        if not (self.modified or self.marks):
            return True
        r = QMessageBox.question(self, APP, "Save your changes first?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def closeEvent(self, e) -> None:
        if self.ok_to_leave():
            self.doc.close()
            shutil.rmtree(self.tmp, ignore_errors=True)
            e.accept()
        else:
            e.ignore()

    def dragEnterEvent(self, e) -> None:
        if any(u.toLocalFile().lower().endswith(".pdf") for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith(".pdf")]
        if not files:
            return
        if self.work and QMessageBox.question(self, APP, "Add these PDFs to the end of this one?") == QMessageBox.Yes:
            self.step(lambda src, out: P.merge([src, *files], out))
        elif self.ok_to_leave():
            self.open_file(files[0])

    # ---- marks ----
    def add_mark(self, mark: P.Mark) -> MarkItem:
        item = MarkItem(mark, self.view.pages[mark.page])
        item.setFlag(QGraphicsItem.ItemIsMovable, self.tool == "select")
        self.marks.append(item)
        self.modified = True
        self.update_status()
        return item

    def drag_done(self, tool: str, page: PageItem, r: QRectF) -> None:
        rect = (r.x(), r.y(), r.width(), r.height())
        if tool == "highlight":
            if r.width() < 3 or r.height() < 3:
                return
            self.add_mark(P.Mark("highlight", page.index, rect, colour=self.colour("highlight")))
        elif tool == "text":
            if r.width() < 20 or r.height() < 8:
                rect = (r.x(), r.y(), 240, 40)
            dlg = TextDialog(self, "Add text", size=12, colour=self.colour("text"), show_style=True)
            if not dlg.exec() or not dlg.text.toPlainText().strip():
                return
            self.colours["text"] = dlg.colour
            self.add_mark(P.Mark("text", page.index, rect, dlg.text.toPlainText(), dlg.colour, dlg.size.value(),
                                 dlg.font.currentText()))
        elif tool == "redact":
            if r.width() < 3 or r.height() < 3:
                return
            dlg = RedactDialog(self)
            if dlg.exec():
                self.add_mark(P.Mark("redact", page.index, rect, dlg.text.text().strip(), dlg.fill(),
                                     min(12.0, max(6.0, r.height() * 0.7))))
                self.hint.setText("  Redacted areas are removed for good when you save. Undo (Ctrl+Z) to take one back.")

    def place(self, tool: str, page: PageItem, at: QPointF) -> None:
        if tool == "edit":
            self.edit_text_at(page, at)
            return
        if tool == "note":
            text, ok = QInputDialog.getMultiLineText(self, "Sticky note", "Note:")
            if ok and text.strip():
                self.add_mark(P.Mark("note", page.index, (at.x(), at.y(), 22, 22), text, self.colour("note")))
        elif self.pending:
            _, png, ratio = self.pending
            w = 180.0 if tool == "sign" else min(300.0, page.size.width() / 2)
            h = w / ratio if ratio else w / 3
            x = min(max(0, at.x() - w / 2), page.size.width() - w)
            y = min(max(0, at.y() - h / 2), page.size.height() - h)
            self.add_mark(P.Mark("image", page.index, (x, y, w, h), image=png))
            self.pending = None
            self.set_tool("select")

    def edit_text_at(self, page: PageItem, at: QPointF) -> None:
        try:
            line = P.text_at(self.work, page.index, at.x(), at.y())
        except P.PdfError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        if not line:
            msg = "There is no text there."
            if page.index in P.pages_without_text(self.work):
                msg += " This page looks scanned: use Tools > Make scanned pages searchable first."
            self.statusBar().showMessage(msg, 6000)
            return
        dlg = TextDialog(self, "Edit text", line["text"], line["size"], line["colour"], line["font"])
        dlg.bold = QCheckBox("Bold")
        dlg.bold.setChecked(line["bold"])
        dlg.italic = QCheckBox("Italic")
        dlg.italic.setChecked(line["italic"])
        row = QHBoxLayout()
        row.addWidget(dlg.bold)
        row.addWidget(dlg.italic)
        dlg.layout().insertRow(dlg.layout().rowCount() - 1, "Style", row)
        if dlg.exec():
            text = dlg.text.toPlainText().replace("\n", " ").strip()
            if text != line["text"] or dlg.size.value() != line["size"] or dlg.colour != line["colour"]:
                self.add_mark(P.Mark("edit", page.index, line["rect"], text, dlg.colour, dlg.size.value(),
                                     dlg.font.currentText(), bold=dlg.bold.isChecked(), italic=dlg.italic.isChecked()))

    def delete_selected(self) -> None:
        for m in [m for m in self.marks if m.isSelected()]:
            self.marks.remove(m)
            self.view.scene().removeItem(m)

    def undo(self) -> None:
        if self.marks:
            m = self.marks.pop()
            self.view.scene().removeItem(m)
        elif self.history:
            self.work = self.history.pop()
            self.reload(self.view.current_page())
        self.modified = bool(self.history or self.marks)
        self.update_status()

    # ---- pages ----
    def selected_pages(self) -> list[int]:
        sel = sorted(it.data(Qt.UserRole) for it in self.thumbs.selectedItems())
        return sel or [self.view.current_page()]

    def rotate(self, turn: int) -> None:
        pages = self.selected_pages()
        n = self.doc.pageCount()
        self.step(lambda src, out: P.arrange(src, list(range(n)), out, {i: turn for i in pages}))

    def move_page(self, d: int) -> None:
        pages = self.selected_pages()
        n = self.doc.pageCount()
        order = list(range(n))
        for i in (pages if d < 0 else reversed(pages)):
            j = order.index(i)
            k = j + d
            if 0 <= k < n:
                order[j], order[k] = order[k], order[j]
        if order != list(range(n)):
            self.step(lambda src, out: P.arrange(src, order, out), keep_page=order.index(pages[0]))

    def delete_pages(self) -> None:
        pages = self.selected_pages()
        n = self.doc.pageCount()
        if len(pages) >= n:
            QMessageBox.information(self, APP, "A PDF needs at least one page.")
            return
        if QMessageBox.question(self, APP, f"Delete {len(pages)} page{'s' if len(pages) > 1 else ''}?") != QMessageBox.Yes:
            return
        self.step(lambda src, out: P.arrange(src, [i for i in range(n) if i not in pages], out))

    def extract_pages(self) -> None:
        if not self.work:
            return
        n = self.doc.pageCount()
        default = ",".join(str(i + 1) for i in self.selected_pages())
        text, ok = QInputDialog.getText(self, "Extract pages", f"Pages to copy into a new PDF (1-{n}):", text=default)
        if not ok:
            return
        try:
            pages = P.parse_ranges(text, n)
        except P.PdfError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        out, _ = QFileDialog.getSaveFileName(self, "Save pages as", str(self._beside("pages")), "PDF files (*.pdf)")
        if out:
            self.commit_marks()
            P.extract(self.work, pages, out)
            self.statusBar().showMessage(f"Saved {len(pages)} pages to {Path(out).name}", 5000)

    def split_file(self) -> None:
        if not self.work:
            return
        every, ok = QInputDialog.getInt(self, "Split into files", "Pages in each file:", 1, 1, max(1, self.doc.pageCount()))
        if not ok:
            return
        folder = QFileDialog.getExistingDirectory(self, "Folder for the new files", str(self._beside("").parent))
        if folder:
            self.commit_marks()
            outs = P.split(self.work, folder, every)
            QMessageBox.information(self, APP, f"Made {len(outs)} files in {folder}.")

    def _beside(self, suffix: str) -> Path:
        base = self.path or Path.home() / "Documents" / "document.pdf"
        return base.with_name(f"{base.stem}-{suffix}.pdf" if suffix else base.name)

    # ---- tools ----
    def find(self) -> None:
        if not self.work:
            return
        hits = P.search(self.work, self.find_box.text())
        self.results.clear()
        for i, snip in hits:
            it = QListWidgetItem(f"Page {i + 1}: {snip}")
            it.setData(Qt.UserRole, i)
            self.results.addItem(it)
        if not hits and self.find_box.text().strip():
            it = QListWidgetItem("Not found")
            it.setFlags(Qt.NoItemFlags)
            self.results.addItem(it)
        self.results.setVisible(bool(self.find_box.text().strip()))
        if hits:
            self.view.go_to(hits[0][0])

    def fill_form(self) -> None:
        if not self.work:
            return
        self.commit_marks()
        fields = P.form_fields(self.work)
        if not fields:
            QMessageBox.information(self, APP, "This PDF has no form fields. Use Add text to type on it instead.")
            return
        dlg = FormDialog(self, fields)
        if dlg.exec():
            vals, flat = dlg.values(), dlg.flatten.isChecked()
            self.step(lambda src, out: P.fill_form(src, vals, out, flatten=flat))

    def protect(self) -> None:
        if not self.work:
            return
        dlg = ProtectDialog(self)
        if dlg.exec():
            self.password = dlg.pw.text()
            self.modified = True
            self.save()
            self.statusBar().showMessage("Saved with a password", 5000)

    def remove_password(self) -> None:
        if not self.password:
            QMessageBox.information(self, APP, "This PDF has no password.")
            return
        if QMessageBox.question(self, APP, "Save this PDF without its password?") == QMessageBox.Yes:
            self.password = ""
            self.modified = True
            self.save()

    def make_smaller(self) -> None:
        if not self.work:
            return
        before = self.work.stat().st_size
        if self.step(lambda src, out: P.compress(src, out)):
            after = self.work.stat().st_size
            QMessageBox.information(self, APP, f"{before / 1024:.0f} KB → {after / 1024:.0f} KB. Save to keep it.")

    def combine(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "PDFs to add at the end", str(Path.home() / "Documents"),
                                                "PDF files (*.pdf)")
        if not files:
            return
        if self.work:
            self.step(lambda src, out: P.merge([src, *files], out))
        else:
            out, _ = QFileDialog.getSaveFileName(self, "Save combined PDF", str(Path.home() / "Documents" / "combined.pdf"),
                                                 "PDF files (*.pdf)")
            if out:
                try:
                    P.merge(files, out)
                except P.PdfError as e:
                    QMessageBox.warning(self, APP, str(e))
                    return
                self.open_file(out)

    def pictures_to_pdf(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Pictures or scans", str(Path.home() / "Pictures"),
                                                "Pictures (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)")
        if not files:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Save as PDF", str(Path.home() / "Documents" / "scan.pdf"),
                                             "PDF files (*.pdf)")
        if out and self.ok_to_leave():
            try:
                P.images_to_pdf(files, out)
            except Exception as e:  # Pillow errors
                QMessageBox.warning(self, APP, f"Could not make the PDF: {e}")
                return
            self.open_file(out)

    def export_png(self) -> None:
        if not self.work:
            return
        i = self.view.current_page()
        out, _ = QFileDialog.getSaveFileName(self, "Save page as picture",
                                             str(self._beside(f"page-{i + 1}").with_suffix(".png")), "PNG (*.png)")
        if out:
            render_page(self.doc, i, 150 / 72).save(out)

    def details(self) -> None:
        if not self.work:
            return
        self.commit_marks()
        inf = P.info(self.work)
        dlg = QDialog(self)
        dlg.setWindowTitle("Document details")
        f = QFormLayout(dlg)
        title, author = QLineEdit(inf.title), QLineEdit(inf.author)
        f.addRow("Title", title)
        f.addRow("Author", author)
        f.addRow("Pages", QLabel(str(inf.pages)))
        f.addRow("Size", QLabel(f"{self.work.stat().st_size / 1024:.0f} KB"))
        f.addRow("Form", QLabel("Yes" if inf.has_form else "No"))
        f.addRow("Password", QLabel("Yes" if self.password else "No"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        if dlg.exec() and (title.text() != inf.title or author.text() != inf.author):
            t, a = title.text(), author.text()
            self.step(lambda src, out: P.set_info(src, out, t, a))

    def run_ocr(self) -> None:
        if not self.work:
            return
        self.commit_marks()
        empty = P.pages_without_text(self.work)
        if not empty:
            QMessageBox.information(self, APP, "Every page already has text you can search and copy.")
            return
        langs = P.ocr_languages() or ["eng"]
        names = {"eng": "English", "fra": "French", "deu": "German", "spa": "Spanish", "ita": "Italian",
                 "por": "Portuguese", "nld": "Dutch", "pol": "Polish", "cym": "Welsh", "gle": "Irish"}
        labels = [f"{names.get(code, code)} ({code})" for code in langs]
        start = langs.index("eng") if "eng" in langs else 0
        choice, ok = QInputDialog.getItem(self, "Make searchable",
                                          f"{len(empty)} page{'s' if len(empty) > 1 else ''} look scanned. Language:",
                                          labels, start, False)
        if not ok:
            return
        lang = langs[labels.index(choice)]
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.statusBar().showMessage("Reading the text on scanned pages… this can take a minute.")
        QApplication.processEvents()
        try:
            done = self.step(lambda src, out: P.ocr(src, out, lang))
        finally:
            QApplication.restoreOverrideCursor()
        if done:
            left = P.pages_without_text(self.work)
            self.statusBar().showMessage(f"Done: {len(empty) - len(left)} page(s) now have searchable text. "
                                         "Save to keep it.", 8000)

    def print_pdf(self) -> None:
        if not self.work:
            return
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        self.commit_marks()
        if self.doc.status() != QPdfDocument.Status.Ready:
            self.reload(self.view.current_page())
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(self.path.name if self.path else APP)
        printer.setFromTo(1, self.doc.pageCount())
        dlg = QPrintDialog(printer, self)
        dlg.setMinMax(1, self.doc.pageCount())
        if dlg.exec() != QDialog.Accepted:
            return
        self.print_to(printer)

    def print_to(self, printer) -> int:
        """Print pages (all, or the chosen range) to a QPrinter. Returns the number printed."""
        n = self.doc.pageCount()
        first, last = printer.fromPage() or 1, printer.toPage() or n
        painter = QPainter()
        if not painter.begin(printer):
            QMessageBox.warning(self, APP, "The printer could not be started.")
            return 0
        dpi = min(printer.resolution(), 300)
        count = 0
        for i in range(first - 1, min(last, n)):
            if count:
                printer.newPage()
            img = render_page(self.doc, i, dpi / 72)
            area = painter.viewport()
            size = img.size().scaled(area.size(), Qt.KeepAspectRatio)
            painter.setViewport(area.x() + (area.width() - size.width()) // 2,
                                area.y() + (area.height() - size.height()) // 2, size.width(), size.height())
            painter.setWindow(img.rect())
            painter.drawImage(0, 0, img)
            painter.setViewport(area)
            painter.setWindow(area)
            count += 1
        painter.end()
        return count

    # ---- zoom ----
    def set_zoom(self, z: float) -> None:
        self.view.set_zoom(z)
        self.update_status()

    def zoom_by(self, f: float) -> None:
        self.set_zoom(self.view.zoom * f)

    def fit(self) -> None:
        self.view.fit_width()
        self.update_status()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    _look.apply(app, ACCENT, dark=True)
    app.setApplicationName(APP)
    app.setOrganizationName("Future OS")
    app.setDesktopFileName("future-pdf")
    files = [a for a in argv[1:] if not a.startswith("-")]
    w = PdfWindow(files[0] if files else None)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
