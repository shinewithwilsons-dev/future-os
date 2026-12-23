"""Future Write: the Future Office word processor.

Layout: quick-access bar, ribbon tabs (File, Home, Insert, Design, Layout,
References, Review, View), real paginated pages on a grey desk, and a status
bar with page, word count and zoom.  Native format: .mydoc (see mydoc.py).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QBuffer, QByteArray, QDateTime, QIODevice, QMarginsF, QRectF, QSize, QSizeF, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QBrush, QDesktopServices, QColor, QFont, QFontDatabase, QIcon, QImage, QKeySequence,
                           QPageLayout, QPageSize, QPainter, QPen, QTextBlockFormat,
                           QTextCharFormat, QTextCursor, QTextDocument, QTextDocumentWriter,
                           QTextFormat, QTextFrameFormat, QTextImageFormat, QTextLength,
                           QTextListFormat, QTextTableFormat)
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrintPreviewDialog
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QDockWidget, QFileDialog, QFontComboBox, QFormLayout, QFrame,
                               QGraphicsScene, QGraphicsTextItem, QGraphicsView, QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QSlider, QSpinBox, QStatusBar, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

from . import mailmerge, mydoc, spell, track

APP = "Future Write"
ACCENT = "#f26b3a"          # Future OS sunset orange-red
MM = 96 / 25.4              # pixels per millimetre at 96 dpi
PAGE_SIZES = {"A4": (210, 297), "Letter": (215.9, 279.4), "A5": (148, 210), "Legal": (215.9, 355.6)}
MARGINS = {"Normal": 25.4, "Narrow": 12.7, "Moderate": 19.05, "Wide": 50.8}
FILTERS = ("Future Write document (*.mydoc);;OpenDocument text (*.odt);;Word document (*.docx);;"
           "Web page (*.html *.htm);;Markdown (*.md);;Plain text (*.txt)")
OPEN_FILTERS = ("All documents (*.mydoc *.odt *.docx *.doc *.rtf *.html *.htm *.md *.txt);;" + FILTERS)

# name -> (block format kwargs, char format kwargs, heading level)
STYLES = {
    "Normal":     dict(size=11, bold=False, italic=False, color="#000000", before=0, after=8, level=0),
    "No Spacing": dict(size=11, bold=False, italic=False, color="#000000", before=0, after=0, level=0),
    "Heading 1":  dict(size=16, bold=False, italic=False, color="#2f5496", before=12, after=4, level=1),
    "Heading 2":  dict(size=13, bold=False, italic=False, color="#2f5496", before=6, after=2, level=2),
    "Heading 3":  dict(size=12, bold=False, italic=False, color="#1f3763", before=4, after=2, level=3),
    "Title":      dict(size=28, bold=False, italic=False, color="#000000", before=0, after=6, level=0),
    "Subtitle":   dict(size=13, bold=False, italic=False, color="#5a5a5a", before=0, after=8, level=0),
    "Quote":      dict(size=11, bold=False, italic=True, color="#404040", before=10, after=10, level=0),
}
STYLE_PROP = QTextFormat.UserProperty + 1


def icon(*names: str) -> QIcon:
    for n in names:
        ic = QIcon.fromTheme(n)
        if not ic.isNull():
            return ic
    return QIcon()


# ---------------------------------------------------------------------------
# Editor item: track-changes typing and spelling suggestions
# ---------------------------------------------------------------------------
class EditorItem(QGraphicsTextItem):
    writer: "Writer | None" = None

    def paint(self, painter, option, widget=None) -> None:
        from PySide6.QtWidgets import QStyle
        option.state &= ~(QStyle.State_HasFocus | QStyle.State_Selected)   # no dashed focus box
        super().paint(painter, option, widget)

    def _anchor_at(self, pos) -> str:
        p = self.document().documentLayout().hitTest(pos, Qt.ExactHit)
        if p < 0:
            return ""
        c = QTextCursor(self.document())
        c.setPosition(p)
        c.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
        href = c.charFormat().anchorHref()
        return href if href.lower().startswith(("http://", "https://", "mailto:")) else ""

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and e.modifiers() & Qt.ControlModifier:
            href = self._anchor_at(e.pos())
            if href:
                QDesktopServices.openUrl(QUrl(href))
                return
        super().mousePressEvent(e)

    def hoverMoveEvent(self, e) -> None:
        href = self._anchor_at(e.pos())
        if href and self.writer is not None:
            self.writer.statusBar().showMessage(f"{href}   (Ctrl+click to follow)", 2000)
        self.setCursor(Qt.PointingHandCursor if href and e.modifiers() & Qt.ControlModifier else Qt.IBeamCursor)
        super().hoverMoveEvent(e)

    def keyPressEvent(self, e) -> None:
        w = self.writer
        if (w is not None and e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & ~Qt.KeypadModifier
                and self.textCursor().atBlockEnd() and not self.textCursor().hasSelection()
                and self.textCursor().blockFormat().property(STYLE_PROP) in ("Title", "Subtitle", "Heading 1", "Heading 2", "Heading 3")):
            super().keyPressEvent(e)
            w.apply_style("Normal")
            return
        if w is None or not w.tracking or not (self.textInteractionFlags() & Qt.TextEditable):
            return super().keyPressEvent(e)
        c = self.textCursor()
        key, text = e.key(), e.text()
        ctrl = e.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)
        if key in (Qt.Key_Backspace, Qt.Key_Delete) and not ctrl:
            if not c.hasSelection():
                c.movePosition(QTextCursor.PreviousCharacter if key == Qt.Key_Backspace else QTextCursor.NextCharacter,
                               QTextCursor.KeepAnchor)
            if c.hasSelection():
                pos = track.mark_deleted(c, w.author)
                c = QTextCursor(self.document())
                c.setPosition(pos if key == Qt.Key_Backspace else min(pos + 1, self.document().characterCount() - 1))
                self.setTextCursor(c)
            return
        if text and text.isprintable() and not ctrl:
            if c.hasSelection():
                end = c.selectionEnd()
                track.mark_deleted(c, w.author)
                c = QTextCursor(self.document())
                c.setPosition(end)
            c.insertText(text, track.ins_format(c.charFormat(), w.author))
            self.setTextCursor(c)
            return
        super().keyPressEvent(e)

    def contextMenuEvent(self, e) -> None:
        w = self.writer
        if w is None:
            return super().contextMenuEvent(e)
        m = QMenu()
        pos = self.document().documentLayout().hitTest(e.pos(), Qt.FuzzyHit)
        if pos >= 0 and w.speller.enabled:
            c = QTextCursor(self.document())
            c.setPosition(pos)
            c.select(QTextCursor.WordUnderCursor)
            word = c.selectedText()
            if word and not w.checker.ok(word):
                for sug in w.checker.suggest(word) or []:
                    a = m.addAction(sug)
                    f = a.font(); f.setBold(True); a.setFont(f)
                    a.triggered.connect(lambda _=False, cc=QTextCursor(c), sg=sug: cc.insertText(sg))
                if m.isEmpty():
                    m.addAction("(no suggestions)").setEnabled(False)
                m.addAction("Ignore All", lambda wd=word: (w.checker.ignore(wd), w.speller.rehighlight()))
                m.addAction("Add to Dictionary", lambda wd=word: (w.checker.add(wd), w.speller.rehighlight()))
                m.addSeparator()
        m.addAction("Cut", w.cut)
        m.addAction("Copy", w.copy)
        m.addAction("Paste", w.paste)
        m.addSeparator()
        m.addAction("New Comment", w.add_comment)
        m.addAction("Link…", w.insert_link)
        m.exec(e.screenPos())


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
class PageView(QGraphicsView):
    """Shows the document as real pages on a grey desk; scaling = zoom."""

    GAP = 0

    def __init__(self, doc: QTextDocument) -> None:
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor(_look.col("#e6e6e6")))
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.setFrameShape(QFrame.NoFrame)
        self.item = EditorItem()
        self.item.setDocument(doc)
        self.item.setTextInteractionFlags(Qt.TextEditorInteraction)
        self.item.setOpenExternalLinks(False)
        self.scene().addItem(self.item)
        self.zoom = 1.0
        self.page_w = self.page_h = 0.0
        self.dark = False
        self.header_footer = None      # callable(painter, page_index, page_rect)
        doc.documentLayout().documentSizeChanged.connect(lambda *_: self.relayout())

    @property
    def doc(self) -> QTextDocument:
        return self.item.document()

    def set_page(self, w_mm: float, h_mm: float, margin_mm: float) -> None:
        self.page_w, self.page_h = w_mm * MM, h_mm * MM
        self.doc.setPageSize(QSizeF(self.page_w, self.page_h))
        fmt = self.doc.rootFrame().frameFormat()
        m = margin_mm * MM
        fmt.setLeftMargin(m); fmt.setRightMargin(m); fmt.setTopMargin(m); fmt.setBottomMargin(m)
        self.doc.setDocumentMargin(0)
        self.doc.rootFrame().setFrameFormat(fmt)
        self.relayout()

    def pages(self) -> int:
        return max(1, self.doc.pageCount())

    def relayout(self) -> None:
        n = self.pages()
        self.scene().setSceneRect(QRectF(-40, -30, self.page_w + 80, n * self.page_h + 60))
        self.viewport().update()

    def drawBackground(self, p: QPainter, rect: QRectF) -> None:
        super().drawBackground(p, rect)
        paper = QColor("#1e1e1e") if self.dark else QColor("white")
        for i in range(self.pages()):
            r = QRectF(0, i * self.page_h, self.page_w, self.page_h)
            p.fillRect(r.translated(3, 3), QColor(0, 0, 0, 40))
            p.fillRect(r, paper)
            p.setPen(QPen(QColor("#c8c8c8"), 1))
            p.drawRect(r)
            if self.header_footer:
                self.header_footer(p, i, r)

    def set_zoom(self, z: float) -> None:
        self.zoom = max(0.25, min(4.0, z))
        self.resetTransform()
        self.scale(self.zoom, self.zoom)

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier:
            self.window().set_zoom(self.zoom * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1))
        else:
            super().wheelEvent(e)

    def page_of_cursor(self) -> int:
        c = self.item.textCursor()
        layout = c.block().layout()
        y = self.doc.documentLayout().blockBoundingRect(c.block()).top()
        if layout is not None and layout.lineCount():
            line = layout.lineForTextPosition(c.positionInBlock())
            if line.isValid():
                y += line.y()
        return int(y // self.page_h) + 1 if self.page_h else 1


# ---------------------------------------------------------------------------
# Ribbon helpers
# ---------------------------------------------------------------------------
class Group(QFrame):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("group")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 0)
        outer.setSpacing(0)
        self.grid = QGridLayout()
        self.grid.setSpacing(2)
        outer.addLayout(self.grid, 1)
        lab = QLabel(title)
        lab.setAlignment(Qt.AlignCenter)
        lab.setObjectName("grouplabel")
        outer.addWidget(lab)


def big(text: str, ic: QIcon, slot, tip: str = "") -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setIcon(ic)
    b.setIconSize(QSize(32, 32))
    b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon if not ic.isNull() else Qt.ToolButtonTextOnly)
    b.setAutoRaise(True)
    b.setMinimumWidth(56)
    b.setToolTip(tip or text)
    if slot:
        b.clicked.connect(slot)
    return b


def small(text: str, slot=None, tip: str = "", checkable: bool = False, ic: QIcon | None = None,
          style: str = "") -> QToolButton:
    b = QToolButton()
    b.setText(text)
    if ic is not None and not ic.isNull():
        b.setIcon(ic)
        b.setToolButtonStyle(Qt.ToolButtonIconOnly)
    b.setAutoRaise(True)
    b.setCheckable(checkable)
    b.setToolTip(tip or text)
    b.setMinimumSize(max(26, 9 * len(text) + 8) if ic is None or ic.isNull() else 26, 24)
    if style:
        b.setStyleSheet(style)
    if slot:
        (b.toggled if checkable else b.clicked).connect(slot)
    return b


def row(*widgets) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(1)
    for x in widgets:
        lay.addWidget(x)
    lay.addStretch()
    return w


def tab_page(*groups: QWidget) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(2, 2, 2, 2)
    lay.setSpacing(0)
    for g in groups:
        lay.addWidget(g)
        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setObjectName("sep")
        lay.addWidget(sep)
    lay.addStretch()
    return w


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------
class FindReplace(QDialog):
    def __init__(self, win: "Writer", replace: bool) -> None:
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Find and Replace" if replace else "Find")
        f = QFormLayout(self)
        self.find = QLineEdit()
        self.repl = QLineEdit()
        self.case = QCheckBox("Match case")
        self.whole = QCheckBox("Whole words only")
        f.addRow("Find what:", self.find)
        if replace:
            f.addRow("Replace with:", self.repl)
        f.addRow(self.case)
        f.addRow(self.whole)
        self.msg = QLabel()
        f.addRow(self.msg)
        bb = QHBoxLayout()
        nxt = QPushButton("Find Next"); nxt.clicked.connect(self.next); nxt.setDefault(True)
        bb.addWidget(nxt)
        if replace:
            r1 = QPushButton("Replace"); r1.clicked.connect(self.replace_one); bb.addWidget(r1)
            ra = QPushButton("Replace All"); ra.clicked.connect(self.replace_all); bb.addWidget(ra)
        close = QPushButton("Close"); close.clicked.connect(self.close); bb.addWidget(close)
        f.addRow(bb)

    def flags(self) -> QTextDocument.FindFlag:
        fl = QTextDocument.FindFlag(0)
        if self.case.isChecked():
            fl |= QTextDocument.FindCaseSensitively
        if self.whole.isChecked():
            fl |= QTextDocument.FindWholeWords
        return fl

    def next(self) -> bool:
        text = self.find.text()
        if not text:
            return False
        doc, cur = self.win.doc, self.win.cursor()
        found = doc.find(text, cur, self.flags())
        if found.isNull():
            found = doc.find(text, 0, self.flags())
        if found.isNull():
            self.msg.setText("Not found")
            return False
        self.msg.setText("")
        self.win.set_cursor(found)
        return True

    def replace_one(self) -> None:
        cur = self.win.cursor()
        sel = cur.selectedText()
        match = sel == self.find.text() if self.case.isChecked() else sel.lower() == self.find.text().lower()
        if cur.hasSelection() and match:
            cur.insertText(self.repl.text())
        self.next()

    def replace_all(self) -> None:
        n = self.win.replace_all(self.find.text(), self.repl.text(), self.flags())
        self.msg.setText(f"Replaced {n} occurrence(s)")


class TableDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("Insert Table")
        f = QFormLayout(self)
        self.rows = QSpinBox(); self.rows.setRange(1, 500); self.rows.setValue(2)
        self.cols = QSpinBox(); self.cols.setRange(1, 63); self.cols.setValue(2)
        self.header = QCheckBox("Header row"); self.header.setChecked(True)
        f.addRow("Rows:", self.rows); f.addRow("Columns:", self.cols); f.addRow(self.header)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        f.addRow(bb)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class Writer(QMainWindow):
    count = 0

    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        Writer.count += 1
        self.path: Path | None = None
        self.untitled = f"Document{Writer.count}"
        self.page_name, self.orientation, self.margin_name = "A4", "Portrait", "Normal"
        self.meta: dict = {}
        self.doc = QTextDocument(self)
        self.doc.setDefaultFont(QFont(self._default_family(), 11))
        self.doc.setUndoRedoEnabled(True)
        self.view = PageView(self.doc)
        self.view.set_page(*PAGE_SIZES["A4"], MARGINS["Normal"])
        self._painter_fmt: QTextCharFormat | None = None
        self._updating = False
        self.tracking = False
        self.author = os.environ.get("USER", "Author").capitalize()
        self.checker = spell.Checker()
        self.speller = spell.SpellHighlighter(self.doc, self.checker)
        self.view.item.writer = self
        self.view.item.setAcceptHoverEvents(True)
        self._read_mode = False
        self.nav_dock: QDockWidget | None = None
        self.view.header_footer = self.draw_header_footer
        self.recipients: tuple[list[str], list[dict]] = ([], [])

        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._quick_bar())
        v.addWidget(self._ribbon())
        v.addWidget(self.view, 1)
        self.setCentralWidget(central)
        self._status()
        self._shortcuts()
        self._style()

        self.doc.contentsChanged.connect(self._changed)
        self.doc.modificationChanged.connect(lambda _m: self._title())
        self.view.item.document().documentLayout().documentSizeChanged.connect(lambda *_: self._update_status())
        self.cursor_timer = QTimer(self, interval=150, timeout=self._sync_ui)
        self.cursor_timer.start()
        self.autosave = QTimer(self, interval=120_000, timeout=self._autosave)
        self.autosave.start()
        self.resize(1200, 760)
        if path:
            self.open_path(Path(path))
        else:
            self.apply_style("Normal")
            self.doc.setModified(False)
        self._title()
        self.view.item.setFocus()

    # ---- basics ----------------------------------------------------------
    @staticmethod
    def _default_family() -> str:
        fams = set(QFontDatabase.families())
        for f in ("Carlito", "Calibri", "Noto Sans", "Liberation Sans", "DejaVu Sans"):
            if f in fams:
                return f
        return QApplication.font().family()

    def cursor(self) -> QTextCursor:
        return self.view.item.textCursor()

    def set_cursor(self, c: QTextCursor) -> None:
        self.view.item.setTextCursor(c)
        self.view.item.setFocus()
        r = self.doc.documentLayout().blockBoundingRect(c.block())
        self.view.ensureVisible(r, 40, 80)

    def merge(self, fmt: QTextCharFormat) -> None:
        c = self.cursor()
        c.mergeCharFormat(fmt)
        self.view.item.setTextCursor(c)
        self.view.item.setFocus()

    def block(self, fn) -> None:
        c = self.cursor()
        bf = c.blockFormat()
        fn(bf)
        c.setBlockFormat(bf)
        self.view.item.setFocus()

    # ---- quick access & title -------------------------------------------
    def _quick_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("titlebar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(8, 2, 8, 2)
        logo = QLabel("W")
        logo.setObjectName("logo")
        logo.setFixedSize(22, 22)
        logo.setAlignment(Qt.AlignCenter)
        h.addWidget(logo)
        for text, ic, slot, tip in (("💾", icon("document-save"), self.save, "Save (Ctrl+S)"),
                                    ("↶", icon("edit-undo"), self.doc.undo, "Undo (Ctrl+Z)"),
                                    ("↷", icon("edit-redo"), self.doc.redo, "Redo (Ctrl+Y)")):
            h.addWidget(small(text, slot, tip, ic=ic))
        h.addStretch()
        self.title_lab = QLabel()
        self.title_lab.setObjectName("title")
        h.addWidget(self.title_lab)
        h.addStretch()
        h.addWidget(QLabel(os.environ.get("USER", "").capitalize()))
        return bar

    def _title(self) -> None:
        name = self.path.name if self.path else self.untitled
        mark = "*" if self.doc.isModified() else ""
        t = f"{name}{mark} - {APP}"
        self.setWindowTitle(t)
        if hasattr(self, "title_lab"):
            self.title_lab.setText(t)

    # ---- ribbon ----------------------------------------------------------
    def _ribbon(self) -> QWidget:
        self.tabs = QTabWidget()
        self.tabs.setObjectName("ribbon")
        self.tabs.setDocumentMode(True)
        self.tabs.setFixedHeight(128)
        file_btn = QPushButton("FILE")
        file_btn.setObjectName("filebtn")
        file_btn.setMenu(self._file_menu())
        self.tabs.setCornerWidget(file_btn, Qt.TopLeftCorner)
        self.tabs.addTab(self._home(), "HOME")
        self.tabs.addTab(self._insert(), "INSERT")
        self.tabs.addTab(self._design(), "DESIGN")
        self.tabs.addTab(self._layout(), "LAYOUT")
        self.tabs.addTab(self._references(), "REFERENCES")
        self.tabs.addTab(self._mailings(), "MAILINGS")
        self.tabs.addTab(self._review(), "REVIEW")
        self.tabs.addTab(self._view_tab(), "VIEW")
        return self.tabs

    def _file_menu(self) -> QMenu:
        m = QMenu(self)
        for text, key, slot in (("New", QKeySequence.New, self.new),
                                ("Open…", QKeySequence.Open, self.open),
                                ("Save", QKeySequence.Save, self.save),
                                ("Save As…", QKeySequence("Ctrl+Shift+S"), self.save_as),
                                (None, None, None),
                                ("Export as PDF…", QKeySequence("Ctrl+Shift+E"), self.export_pdf),
                                ("Print…", QKeySequence.Print, self.print_doc),
                                (None, None, None),
                                ("Properties…", None, self.properties),
                                ("Close", QKeySequence.Close, self.close)):
            if text is None:
                m.addSeparator()
                continue
            a = m.addAction(text, slot)
            if key is not None:
                a.setShortcut(key)
                self.addAction(a)
        return m

    def _home(self) -> QWidget:
        clip = Group("Clipboard")
        clip.grid.addWidget(big("Paste", icon("edit-paste"), self.paste), 0, 0, 3, 1)
        clip.grid.addWidget(small("✂", self.cut, "Cut (Ctrl+X)", ic=icon("edit-cut")), 0, 1)
        clip.grid.addWidget(small("⎘", self.copy, "Copy (Ctrl+C)", ic=icon("edit-copy")), 1, 1)
        clip.grid.addWidget(small("🖌", self.format_painter, "Format Painter: copy formatting, then select text to apply"), 2, 1)

        font = Group("Font")
        self.font_box = QFontComboBox()
        self.font_box.setFixedWidth(150)
        self.font_box.currentFontChanged.connect(lambda f: self._ui_guard(lambda: self.set_family(f.family())))
        self.size_box = QComboBox()
        self.size_box.setEditable(True)
        self.size_box.setFixedWidth(52)
        self.size_box.addItems([str(s) for s in (8, 9, 10, 11, 12, 14, 16, 18, 20, 22, 24, 26, 28, 36, 48, 72)])
        self.size_box.textActivated.connect(lambda t: self._ui_guard(lambda: self.set_size(t)))
        self.size_box.lineEdit().returnPressed.connect(lambda: self.set_size(self.size_box.currentText()))
        font.grid.addWidget(row(self.font_box, self.size_box,
                                small("A⁺", lambda: self.grow(1), "Grow Font (Ctrl+])"),
                                small("A⁻", lambda: self.grow(-1), "Shrink Font (Ctrl+[)"),
                                self._case_button(),
                                small("⌫", self.clear_format, "Clear All Formatting")), 0, 0)
        self.b_bold = small("B", lambda on: self.char(weight=on), "Bold (Ctrl+B)", True, style="font-weight:bold")
        self.b_ital = small("I", lambda on: self.char(italic=on), "Italic (Ctrl+I)", True, style="font-style:italic")
        self.b_under = small("U", lambda on: self.char(underline=on), "Underline (Ctrl+U)", True, style="text-decoration:underline")
        self.b_strike = small("abc", lambda on: self.char(strike=on), "Strikethrough", True, style="text-decoration:line-through")
        self.b_sub = small("x₂", lambda on: self.char(valign=QTextCharFormat.AlignSubScript if on else QTextCharFormat.AlignNormal), "Subscript (Ctrl+=)", True)
        self.b_sup = small("x²", lambda on: self.char(valign=QTextCharFormat.AlignSuperScript if on else QTextCharFormat.AlignNormal), "Superscript (Ctrl+Shift+=)", True)
        self.hl_btn = small("ab▮", self.highlight, "Text Highlight Colour", style="color:#000; background:#ffff00")
        self.col_btn = small("A", self.text_colour, "Font Colour", style="color:#c00000; font-weight:bold; border-bottom:3px solid #c00000")
        font.grid.addWidget(row(self.b_bold, self.b_ital, self.b_under, self.b_strike, self.b_sub, self.b_sup,
                                small("A✦", self.text_effects, "Text Effects: outline / shadow"),
                                self.hl_btn, self.col_btn), 1, 0)

        para = Group("Paragraph")
        para.grid.addWidget(row(
            small("•≡", lambda: self.list_style(QTextListFormat.ListDisc), "Bullets"),
            small("1≡", lambda: self.list_style(QTextListFormat.ListDecimal), "Numbering"),
            small("a≡", lambda: self.list_style(QTextListFormat.ListLowerAlpha), "Lettered list"),
            small("⇤", lambda: self.indent(-1), "Decrease Indent"),
            small("⇥", lambda: self.indent(1), "Increase Indent"),
            small("A↓Z", self.sort_lines, "Sort selected paragraphs"),
            small("¶", self.toggle_marks, "Show/Hide formatting marks", True)), 0, 0)
        self.align_btns = {}
        for sym, al, tip in (("⫷", Qt.AlignLeft, "Align Left (Ctrl+L)"), ("☰", Qt.AlignHCenter, "Center (Ctrl+E)"),
                             ("⫸", Qt.AlignRight, "Align Right (Ctrl+R)"), ("▤", Qt.AlignJustify, "Justify (Ctrl+J)")):
            b = small(sym, None, tip, True, ic=icon({Qt.AlignLeft: "format-justify-left", Qt.AlignHCenter: "format-justify-center",
                                                     Qt.AlignRight: "format-justify-right", Qt.AlignJustify: "format-justify-fill"}[al]))
            b.clicked.connect(lambda _=False, a=al: self.align(a))
            self.align_btns[al] = b
        spacing = QToolButton(); spacing.setText("↕"); spacing.setToolTip("Line and Paragraph Spacing")
        spacing.setPopupMode(QToolButton.InstantPopup); spacing.setAutoRaise(True)
        sm = QMenu(spacing)
        for s in (1.0, 1.15, 1.5, 2.0, 2.5, 3.0):
            sm.addAction(f"{s:g}", lambda s=s: self.line_spacing(s))
        sm.addSeparator()
        sm.addAction("Add space before paragraph", lambda: self.block(lambda bf: bf.setTopMargin(bf.topMargin() + 12)))
        sm.addAction("Remove space after paragraph", lambda: self.block(lambda bf: bf.setBottomMargin(0)))
        spacing.setMenu(sm)
        para.grid.addWidget(row(*self.align_btns.values(), spacing,
                                small("▦", self.shading, "Shading (paragraph background)"),
                                small("▭", self.border_para, "Borders: box around paragraph")), 1, 0)

        styles = Group("Styles")
        self.style_buttons: dict[str, QToolButton] = {}
        for i, name in enumerate(STYLES):
            s = STYLES[name]
            b = QToolButton()
            b.setText(f"AaBbCc\n{name}")
            b.setCheckable(True)
            b.setFixedSize(78, 52)
            b.setAutoRaise(True)
            fam = self._default_family()
            b.setStyleSheet(f"font-family:'{fam}'; color:{s['color']}; font-style:{'italic' if s['italic'] else 'normal'};")
            b.clicked.connect(lambda _=False, n=name: self.apply_style(n))
            self.style_buttons[name] = b
            styles.grid.addWidget(b, 0, i)

        edit = Group("Editing")
        for i, (t, fn, tip, ic) in enumerate((("Find", lambda: self.find_dialog(False), "Find (Ctrl+F)", "edit-find"),
                                              ("Replace", lambda: self.find_dialog(True), "Replace (Ctrl+H)", "edit-find-replace"),
                                              ("Select all", self.select_all, "Select All (Ctrl+A)", "edit-select-all"))):
            b = small(t, fn, tip)
            b.setIcon(icon(ic))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setMinimumWidth(96)
            edit.grid.addWidget(b, i, 0)
        return tab_page(clip, font, para, styles, edit)

    def _case_button(self) -> QToolButton:
        b = QToolButton(); b.setText("Aa"); b.setToolTip("Change Case")
        b.setPopupMode(QToolButton.InstantPopup); b.setAutoRaise(True)
        m = QMenu(b)
        m.addAction("Sentence case.", lambda: self.change_case("sentence"))
        m.addAction("lowercase", lambda: self.change_case("lower"))
        m.addAction("UPPERCASE", lambda: self.change_case("upper"))
        m.addAction("Capitalize Each Word", lambda: self.change_case("title"))
        m.addAction("tOGGLE cASE", lambda: self.change_case("swap"))
        b.setMenu(m)
        return b

    def _insert(self) -> QWidget:
        pages = Group("Pages")
        pages.grid.addWidget(big("Page Break", icon("insert-page-break", "document-new"), self.page_break, "Page Break (Ctrl+Enter)"), 0, 0)
        pages.grid.addWidget(big("Cover\nTitle", QIcon(), lambda: self.apply_style("Title")), 0, 1)
        tables = Group("Tables")
        tables.grid.addWidget(big("Table", icon("insert-table", "x-office-spreadsheet"), self.insert_table), 0, 0)
        ill = Group("Illustrations")
        ill.grid.addWidget(big("Pictures", icon("insert-image", "image-x-generic"), self.insert_picture), 0, 0)
        ill.grid.addWidget(big("Line", QIcon(), self.insert_rule, "Horizontal line"), 0, 1)
        links = Group("Links")
        links.grid.addWidget(big("Link", icon("insert-link", "emblem-symbolic-link"), self.insert_link, "Hyperlink (Ctrl+K)"), 0, 0)
        text = Group("Text")
        text.grid.addWidget(big("Date &&\nTime", icon("x-office-calendar"), self.insert_date), 0, 0)
        text.grid.addWidget(big("Text Box", QIcon(), self.insert_textbox), 0, 1)
        sym = Group("Symbols")
        sb = QToolButton(); sb.setText("Ω\nSymbol"); sb.setPopupMode(QToolButton.InstantPopup); sb.setAutoRaise(True)
        sb.setMinimumWidth(56)
        m = QMenu(sb)
        for ch in "©®™€£¥§¶°±×÷≈≠≤≥∞√πΩµ←→↑↓✓✗•…–—«»":
            m.addAction(ch, lambda ch=ch: self.cursor().insertText(ch))
        sb.setMenu(m)
        sym.grid.addWidget(sb, 0, 0)
        hf = Group("Header && Footer")
        hf.grid.addWidget(big("Header", QIcon(), lambda: self.edit_hf("header")), 0, 0)
        hf.grid.addWidget(big("Footer", QIcon(), lambda: self.edit_hf("footer")), 0, 1)
        hf.grid.addWidget(big("Page\nNumber", QIcon(), self.page_numbers), 0, 2)
        return tab_page(pages, tables, ill, links, hf, text, sym)

    def _design(self) -> QWidget:
        themes = Group("Document Formatting")
        for i, (name, col) in enumerate((("Classic", "#2f5496"), ("Sunset", ACCENT), ("Forest", "#2e7d32"), ("Mono", "#000000"))):
            b = big(name, QIcon(), lambda _=False, c=col: self.theme_headings(c))
            b.setStyleSheet(f"color:{col}; font-weight:bold")
            themes.grid.addWidget(b, 0, i)
        bg = Group("Page Background")
        bg.grid.addWidget(big("Page\nColour", QIcon(), self.page_colour), 0, 0)
        bg.grid.addWidget(big("Water-\nmark", QIcon(), self.watermark), 0, 1)
        return tab_page(themes, bg)

    def _layout(self) -> QWidget:
        setup = Group("Page Setup")
        for i, (label, items, slot) in enumerate((("Margins", list(MARGINS), self.set_margins),
                                                   ("Orientation", ["Portrait", "Landscape"], self.set_orientation),
                                                   ("Size", list(PAGE_SIZES), self.set_page_size))):
            b = QToolButton(); b.setText(label); b.setPopupMode(QToolButton.InstantPopup); b.setAutoRaise(True)
            b.setMinimumWidth(70)
            m = QMenu(b)
            for it in items:
                m.addAction(it, lambda it=it, slot=slot: slot(it))
            b.setMenu(m)
            setup.grid.addWidget(b, 0, i)
        setup.grid.addWidget(big("Breaks", QIcon(), self.page_break), 0, 3)
        colb = QToolButton(); colb.setText("Columns"); colb.setPopupMode(QToolButton.InstantPopup); colb.setAutoRaise(True)
        colb.setMinimumWidth(70)
        cm = QMenu(colb)
        for n in (1, 2, 3):
            cm.addAction(["One", "Two", "Three"][n - 1], lambda n=n: self.columns(n))
        colb.setMenu(cm)
        setup.grid.addWidget(colb, 0, 4)
        para = Group("Paragraph")
        self.indent_left = QSpinBox(); self.indent_left.setRange(0, 200); self.indent_left.setSuffix(" mm")
        self.indent_left.valueChanged.connect(lambda v: self._ui_guard(lambda: self.block(lambda bf: bf.setLeftMargin(v * MM))))
        self.space_after = QSpinBox(); self.space_after.setRange(0, 72); self.space_after.setSuffix(" pt")
        self.space_after.valueChanged.connect(lambda v: self._ui_guard(lambda: self.block(lambda bf: bf.setBottomMargin(v * 96 / 72))))
        para.grid.addWidget(QLabel("Indent left:"), 0, 0); para.grid.addWidget(self.indent_left, 0, 1)
        para.grid.addWidget(QLabel("Spacing after:"), 1, 0); para.grid.addWidget(self.space_after, 1, 1)
        tbl = Group("Table")
        tbl.grid.addWidget(small("+ Row", lambda: self.table_op("row"), "Insert row below"), 0, 0)
        tbl.grid.addWidget(small("+ Column", lambda: self.table_op("col"), "Insert column right"), 1, 0)
        tbl.grid.addWidget(small("− Row", lambda: self.table_op("delrow"), "Delete row"), 0, 1)
        tbl.grid.addWidget(small("− Column", lambda: self.table_op("delcol"), "Delete column"), 1, 1)
        tbl.grid.addWidget(small("Merge", lambda: self.table_op("merge"), "Merge selected cells"), 2, 0)
        return tab_page(setup, para, tbl)

    def _references(self) -> QWidget:
        toc = Group("Table of Contents")
        toc.grid.addWidget(big("Table of\nContents", QIcon(), self.insert_toc), 0, 0)
        fn = Group("Footnotes")
        fn.grid.addWidget(big("Insert\nFootnote", QIcon(), self.insert_footnote), 0, 0)
        return tab_page(toc, fn)

    def _review(self) -> QWidget:
        proof = Group("Proofing")
        proof.grid.addWidget(big("Word\nCount", QIcon(), self.word_count_dialog), 0, 0)
        proof.grid.addWidget(big("Read\nAloud", icon("audio-speakers", "audio-volume-high"), self.read_aloud), 0, 1)
        com = Group("Comments")
        com.grid.addWidget(big("New\nComment", QIcon(), self.add_comment), 0, 0)
        self.spell_box = QCheckBox("Check spelling as you type")
        self.spell_box.setChecked(self.speller.enabled)
        self.spell_box.setEnabled(self.checker.available)
        self.spell_box.toggled.connect(self.speller.set_enabled)
        proof.grid.addWidget(big("Spelling", icon("tools-check-spelling"), self.next_spelling, "Go to the next spelling mistake (F7)"), 0, 2)
        proof.grid.addWidget(self.spell_box, 0, 3)
        trk = Group("Tracking")
        self.track_btn = big("Track\nChanges", QIcon(), None, "Record insertions and deletions (Ctrl+Shift+T)")
        self.track_btn.setCheckable(True)
        self.track_btn.toggled.connect(self.set_tracking)
        trk.grid.addWidget(self.track_btn, 0, 0)
        chg = Group("Changes")
        chg.grid.addWidget(big("Accept\nAll", QIcon(), self.accept_changes), 0, 0)
        chg.grid.addWidget(big("Reject\nAll", QIcon(), self.reject_changes), 0, 1)
        prot = Group("Protect")
        self.lock_btn = big("Restrict\nEditing", icon("object-locked", "changes-prevent"), None)
        self.lock_btn.setCheckable(True)
        self.lock_btn.toggled.connect(self.set_read_only)
        prot.grid.addWidget(self.lock_btn, 0, 0)
        return tab_page(proof, trk, chg, com, prot)

    def _mailings(self) -> QWidget:
        start = Group("Start Mail Merge")
        start.grid.addWidget(big("Select\nRecipients", icon("x-office-address-book", "contact-new"), self.select_recipients,
                                 "Choose a CSV file (save your spreadsheet as CSV)"), 0, 0)
        fields = Group("Write && Insert Fields")
        self.field_btn = QToolButton(); self.field_btn.setText("Insert Merge\nField")
        self.field_btn.setPopupMode(QToolButton.InstantPopup); self.field_btn.setAutoRaise(True)
        self.field_btn.setMinimumWidth(80)
        self.field_btn.setMenu(QMenu(self.field_btn))
        fields.grid.addWidget(self.field_btn, 0, 0)
        fin = Group("Finish")
        fin.grid.addWidget(big("Preview\nResults", QIcon(), lambda: self.do_merge(preview=True)), 0, 0)
        fin.grid.addWidget(big("Finish &&\nMerge", QIcon(), lambda: self.do_merge()), 0, 1)
        fin.grid.addWidget(big("Merge to\nPDF", QIcon(), lambda: self.do_merge(pdf=True)), 0, 2)
        self.merge_lab = QLabel("No recipients chosen")
        fin.grid.addWidget(self.merge_lab, 1, 0, 1, 3)
        return tab_page(start, fields, fin)

    def _view_tab(self) -> QWidget:
        views = Group("Views")
        views.grid.addWidget(big("Read\nMode", icon("document-preview"), self.read_mode, "Read Mode (Esc to leave)"), 0, 0)
        views.grid.addWidget(big("Print\nPreview", icon("document-print-preview"), self.print_preview), 0, 1)
        views.grid.addWidget(big("Full\nScreen", icon("view-fullscreen"), self.full_screen, "Full screen (F11)"), 0, 2)
        zoom = Group("Zoom")
        zoom.grid.addWidget(big("Zoom", icon("zoom-in"), lambda: self.zoom_dialog()), 0, 0)
        zoom.grid.addWidget(big("100%", icon("zoom-original"), lambda: self.set_zoom(1.0)), 0, 1)
        zoom.grid.addWidget(big("Page\nWidth", icon("zoom-fit-width"), self.fit_width), 0, 2)
        show = Group("Show")
        dark = QCheckBox("Dark page")
        dark.toggled.connect(self.set_dark)
        show.grid.addWidget(dark, 0, 0)
        focus = QCheckBox("Focus mode (hide ribbon)")
        focus.toggled.connect(lambda on: self.tabs.setFixedHeight(28 if on else 128))
        show.grid.addWidget(focus, 1, 0)
        self.nav_box = QCheckBox("Navigation pane")
        self.nav_box.toggled.connect(self.toggle_nav)
        show.grid.addWidget(self.nav_box, 2, 0)
        return tab_page(views, zoom, show)

    # ---- navigation pane & reading views ---------------------------------
    def toggle_nav(self, on: bool) -> None:
        if self.nav_dock is None:
            self.nav_dock = QDockWidget("Navigation", self)
            self.nav_list = QListWidget()
            self.nav_list.itemClicked.connect(self._nav_jump)
            self.nav_dock.setWidget(self.nav_list)
            self.addDockWidget(Qt.LeftDockWidgetArea, self.nav_dock)
            self.nav_dock.visibilityChanged.connect(lambda v: self.isMinimized() or self.nav_box.setChecked(v))
            self._nav_timer = QTimer(self, singleShot=True, interval=600, timeout=self._fill_nav)
            self.doc.contentsChanged.connect(lambda: self.nav_dock.isVisible() and self._nav_timer.start())
        self.nav_dock.setVisible(on)
        if on:
            self._fill_nav()

    def headings(self) -> list[tuple[int, str, int]]:
        out, b = [], self.doc.begin()
        while b.isValid():
            lvl = b.blockFormat().headingLevel()
            if lvl and b.text().strip():
                out.append((lvl, b.text().strip(), b.position()))
            b = b.next()
        return out

    def _fill_nav(self) -> None:
        from PySide6.QtWidgets import QListWidgetItem
        self.nav_list.clear()
        for lvl, text, pos in self.headings():
            it = QListWidgetItem("    " * (lvl - 1) + text)
            it.setData(Qt.UserRole, pos)
            self.nav_list.addItem(it)
        if not self.nav_list.count():
            self.nav_list.addItem("(add headings to see them here)")

    def _nav_jump(self, it) -> None:
        pos = it.data(Qt.UserRole)
        if pos is None:
            return
        c = QTextCursor(self.doc)
        c.setPosition(pos)
        self.view.item.setTextCursor(c)
        self.view.item.setFocus()
        self.view.ensureVisible(self.view.item.mapRectToScene(self.view.item.document().documentLayout().blockBoundingRect(c.block())))

    def read_mode(self) -> None:
        self._read_mode = True
        self.tabs.hide()
        self.view.item.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.statusBar().showMessage("Read Mode: press Esc to go back to editing", 5000)

    def leave_read_mode(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        if self._read_mode:
            self._read_mode = False
            self.tabs.show()
            self.view.item.setTextInteractionFlags(Qt.TextEditorInteraction)

    def full_screen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def print_preview(self) -> None:
        printer = QPrinter(QPrinter.HighResolution)
        self._printer(printer)
        dlg = QPrintPreviewDialog(printer, self)
        dlg.setWindowTitle("Print Preview")
        dlg.paintRequested.connect(self.render_pages)
        dlg.exec()

    # ---- status bar ------------------------------------------------------
    def _status(self) -> None:
        sb = QStatusBar()
        sb.setObjectName("status")
        self.page_lab = QLabel()
        self.words_lab = QLabel()
        self.words_lab.setCursor(Qt.PointingHandCursor)
        self.words_lab.mousePressEvent = lambda _e: self.word_count_dialog()
        sb.addWidget(self.page_lab)
        sb.addWidget(self.words_lab)
        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(25, 400)
        self.zoom_slider.setValue(100)
        self.zoom_slider.setFixedWidth(140)
        self.zoom_slider.valueChanged.connect(lambda v: self._ui_guard(lambda: self.set_zoom(v / 100)))
        self.zoom_lab = QLabel("100 %")
        sb.addPermanentWidget(small("−", lambda: self.set_zoom(self.view.zoom - 0.1), "Zoom out"))
        sb.addPermanentWidget(self.zoom_slider)
        sb.addPermanentWidget(small("+", lambda: self.set_zoom(self.view.zoom + 0.1), "Zoom in"))
        sb.addPermanentWidget(self.zoom_lab)
        self.setStatusBar(sb)
        self._update_status()

    def _update_status(self) -> None:
        if not hasattr(self, "page_lab"):
            return
        self.page_lab.setText(f"PAGE {self.view.page_of_cursor()} OF {self.view.pages()}")
        c = self.cursor()
        words = mydoc.count_words(self.doc.toPlainText())
        if c.hasSelection():
            sel = mydoc.count_words(c.selection().toPlainText())
            self.words_lab.setText(f"{sel} OF {words} WORDS")
        else:
            self.words_lab.setText(f"{words} WORD{'S' if words != 1 else ''}")

    # ---- shortcuts & style ----------------------------------------------
    def _shortcuts(self) -> None:
        for key, fn in (("Ctrl+B", lambda: self.b_bold.click()), ("Ctrl+I", lambda: self.b_ital.click()),
                        ("Ctrl+U", lambda: self.b_under.click()), ("Ctrl+=", lambda: self.b_sub.click()),
                        ("Ctrl+Shift+=", lambda: self.b_sup.click()),
                        ("Ctrl+L", lambda: self.align(Qt.AlignLeft)), ("Ctrl+E", lambda: self.align(Qt.AlignHCenter)),
                        ("Ctrl+R", lambda: self.align(Qt.AlignRight)), ("Ctrl+J", lambda: self.align(Qt.AlignJustify)),
                        ("Ctrl+]", lambda: self.grow(1)), ("Ctrl+[", lambda: self.grow(-1)),
                        ("Ctrl+Return", self.page_break), ("Ctrl+K", self.insert_link),
                        ("Ctrl+F", lambda: self.find_dialog(False)), ("Ctrl+H", lambda: self.find_dialog(True)),
                        ("Ctrl+Y", self.doc.redo), ("Ctrl+Alt+1", lambda: self.apply_style("Heading 1")),
                        ("Ctrl+Alt+2", lambda: self.apply_style("Heading 2")),
                        ("Ctrl+Alt+3", lambda: self.apply_style("Heading 3")),
                        ("Ctrl+Shift+N", lambda: self.apply_style("Normal")),
                        ("Ctrl+Space", self.clear_format), ("F7", lambda: self.next_spelling()),
                        ("Ctrl+Shift+T", lambda: self.track_btn.toggle()), ("Ctrl+0", lambda: self.set_zoom(1.0)),
                        ("Esc", self.leave_read_mode), ("F11", self.full_screen),
                        ("Ctrl+F1", lambda: self.nav_box.toggle())):
            a = QAction(self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(fn)
            self.addAction(a)

    def _style(self) -> None:
        self.setStyleSheet(f"""
            #titlebar {{ background: {ACCENT}; color: white; }}
            #titlebar QLabel, #titlebar QToolButton {{ color: white; }}
            #titlebar #logo {{ background: white; color: {ACCENT}; font-weight: bold; border-radius: 3px; }}
            #title {{ font-size: 13px; }}
            QTabWidget#ribbon::pane {{ border-top: 1px solid #d4d4d4; background: #ffffff; }}
            QTabWidget#ribbon QTabBar::tab {{ padding: 5px 14px; background: transparent; color: #444; border: none; }}
            QTabWidget#ribbon QTabBar::tab:selected {{ color: {ACCENT}; background: white;
                border: 1px solid #d4d4d4; border-bottom: none; }}
            #filebtn {{ background: {ACCENT}; color: white; border: none; padding: 5px 16px; font-weight: bold; }}
            #filebtn::menu-indicator {{ image: none; }}
            #grouplabel {{ color: #666; font-size: 11px; }}
            #sep {{ color: #e0e0e0; }}
            QToolButton:checked {{ background: #fde3d6; border: 1px solid {ACCENT}; border-radius: 2px; }}
            QToolButton:hover {{ background: #fbeee7; }}
            #status {{ background: {ACCENT}; color: white; }}
            #status QLabel, #status QToolButton {{ color: white; padding: 0 8px; }}
        """)

    # ---- UI sync ---------------------------------------------------------
    def _ui_guard(self, fn) -> None:
        if not self._updating:
            fn()

    def _sync_ui(self) -> None:
        c = self.cursor()
        f = c.charFormat()
        self._updating = True
        try:
            fam = f.fontFamilies()[0] if f.fontFamilies() else self.doc.defaultFont().family()
            if self.font_box.currentFont().family() != fam:
                self.font_box.setCurrentFont(QFont(fam))
            size = f.fontPointSize() or self.doc.defaultFont().pointSizeF()
            if not self.size_box.lineEdit().hasFocus():
                self.size_box.setEditText(f"{size:g}")
            self.b_bold.setChecked(f.fontWeight() >= QFont.Bold)
            self.b_ital.setChecked(f.fontItalic())
            self.b_under.setChecked(f.fontUnderline())
            self.b_strike.setChecked(f.fontStrikeOut())
            self.b_sub.setChecked(f.verticalAlignment() == QTextCharFormat.AlignSubScript)
            self.b_sup.setChecked(f.verticalAlignment() == QTextCharFormat.AlignSuperScript)
            al = c.blockFormat().alignment() & Qt.AlignHorizontal_Mask
            for a, b in self.align_btns.items():
                b.setChecked(al == a or (a == Qt.AlignLeft and al in (Qt.AlignLeading, 0)))
            st = c.blockFormat().property(STYLE_PROP) or "Normal"
            for n, b in self.style_buttons.items():
                b.setChecked(n == st)
            self.indent_left.setValue(round(c.blockFormat().leftMargin() / MM))
            self.space_after.setValue(round(c.blockFormat().bottomMargin() * 72 / 96))
            self.zoom_slider.setValue(round(self.view.zoom * 100))
        finally:
            self._updating = False
        self._update_status()
        if self._painter_fmt is not None and c.hasSelection() and not QApplication.mouseButtons():
            c.mergeCharFormat(self._painter_fmt)
            self._painter_fmt = None
            QApplication.restoreOverrideCursor()

    def _changed(self) -> None:
        self._title()

    # ---- formatting actions ---------------------------------------------
    def char(self, weight=None, italic=None, underline=None, strike=None, valign=None) -> None:
        f = QTextCharFormat()
        if weight is not None:
            f.setFontWeight(QFont.Bold if weight else QFont.Normal)
        if italic is not None:
            f.setFontItalic(italic)
        if underline is not None:
            f.setFontUnderline(underline)
        if strike is not None:
            f.setFontStrikeOut(strike)
        if valign is not None:
            f.setVerticalAlignment(valign)
        self.merge(f)

    def set_family(self, fam: str) -> None:
        f = QTextCharFormat(); f.setFontFamilies([fam]); self.merge(f)

    def set_size(self, text: str) -> None:
        try:
            s = float(text)
        except ValueError:
            return
        if 1 <= s <= 1638:
            f = QTextCharFormat(); f.setFontPointSize(s); self.merge(f)

    def grow(self, step: int) -> None:
        sizes = [8, 9, 10, 11, 12, 14, 16, 18, 20, 22, 24, 26, 28, 36, 48, 72]
        cur = self.cursor().charFormat().fontPointSize() or 11
        if step > 0:
            nxt = next((s for s in sizes if s > cur), cur + 10)
        else:
            nxt = next((s for s in reversed(sizes) if s < cur), max(1, cur - 1))
        self.set_size(str(nxt))

    def change_case(self, mode: str) -> None:
        c = self.cursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        t = c.selectedText()
        out = {"lower": t.lower(), "upper": t.upper(), "title": t.title(), "swap": t.swapcase(),
               "sentence": t[:1].upper() + t[1:].lower()}[mode]
        start, fmt = c.selectionStart(), c.charFormat()
        c.insertText(out, fmt)
        c.setPosition(start); c.setPosition(start + len(out), QTextCursor.KeepAnchor)
        self.view.item.setTextCursor(c)

    def clear_format(self) -> None:
        c = self.cursor()
        f = QTextCharFormat()
        f.setFontFamilies([self.doc.defaultFont().family()])
        f.setFontPointSize(11)
        c.setCharFormat(f)
        self.view.item.setTextCursor(c)

    def text_colour(self) -> None:
        col = QColorDialog.getColor(QColor("#c00000"), self, "Font Colour")
        if col.isValid():
            f = QTextCharFormat(); f.setForeground(col); self.merge(f)
            self.col_btn.setStyleSheet(f"color:{col.name()}; font-weight:bold; border-bottom:3px solid {col.name()}")

    def highlight(self) -> None:
        col = QColorDialog.getColor(QColor("#ffff00"), self, "Highlight Colour")
        if col.isValid():
            f = QTextCharFormat(); f.setBackground(col); self.merge(f)

    def text_effects(self) -> None:
        f = QTextCharFormat()
        on = self.cursor().charFormat().textOutline().style() == Qt.NoPen
        f.setTextOutline(QPen(QColor("#1f3763"), 1) if on else QPen(Qt.NoPen))
        self.merge(f)

    def format_painter(self) -> None:
        self._painter_fmt = self.cursor().charFormat()
        QApplication.setOverrideCursor(Qt.IBeamCursor)
        self.statusBar().showMessage("Format Painter: select the text to format", 4000)

    def align(self, a) -> None:
        self.block(lambda bf: bf.setAlignment(a))

    def line_spacing(self, s: float) -> None:
        kind = int(QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        self.block(lambda bf: bf.setLineHeight(s * 100, kind))

    def indent(self, d: int) -> None:
        c = self.cursor()
        lst = c.currentList()
        if lst is not None:
            lf = lst.format()
            lf.setIndent(max(1, lf.indent() + d))
            lst.setFormat(lf)
        else:
            self.block(lambda bf: bf.setIndent(max(0, bf.indent() + d)))

    def list_style(self, style) -> None:
        c = self.cursor()
        lst = c.currentList()
        if lst is not None and lst.format().style() == style:
            bf = QTextBlockFormat(); bf.setIndent(0)
            for i in reversed(range(lst.count())):
                b = lst.item(i)
                if c.selectionStart() <= b.position() + b.length() and b.position() <= max(c.selectionEnd(), c.position()):
                    lst.remove(b)
            c.mergeBlockFormat(bf)
            return
        lf = QTextListFormat(); lf.setStyle(style); lf.setIndent(1)
        c.createList(lf)
        self.view.item.setFocus()

    def sort_lines(self) -> None:
        c = self.cursor()
        if not c.hasSelection():
            return
        lines = c.selection().toPlainText().split("\n")
        c.insertText("\n".join(sorted(lines, key=str.lower)))

    def toggle_marks(self, on: bool) -> None:
        opt = self.doc.defaultTextOption()
        flags = opt.flags()
        flags = flags | opt.ShowTabsAndSpaces | opt.ShowLineAndParagraphSeparators if on else \
            flags & ~(opt.ShowTabsAndSpaces | opt.ShowLineAndParagraphSeparators)
        opt.setFlags(flags)
        self.doc.setDefaultTextOption(opt)

    def shading(self) -> None:
        col = QColorDialog.getColor(QColor("#fde3d6"), self, "Paragraph Shading")
        if col.isValid():
            self.block(lambda bf: bf.setBackground(col))

    def border_para(self) -> None:
        # Qt blocks have no borders; wrap the paragraph in a 1-cell bordered table.
        c = self.cursor()
        if not c.hasSelection():
            c.movePosition(QTextCursor.StartOfBlock)
            c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        html = c.selection().toHtml() if c.hasSelection() else ""
        c.removeSelectedText()
        tf = QTextTableFormat(); tf.setBorder(1); tf.setCellPadding(6); tf.setCellSpacing(0)
        tf.setBorderStyle(QTextFrameFormat.BorderStyle_Solid)
        tf.setWidth(QTextLength(QTextLength.PercentageLength, 100))
        t = c.insertTable(1, 1, tf)
        t.cellAt(0, 0).firstCursorPosition().insertHtml(html)

    def apply_style(self, name: str) -> None:
        s = STYLES[name]
        c = self.cursor()
        c.beginEditBlock()
        bf = c.blockFormat()
        bf.setProperty(STYLE_PROP, name)
        bf.setHeadingLevel(s["level"])
        bf.setTopMargin(s["before"] * 96 / 72)
        bf.setBottomMargin(s["after"] * 96 / 72)
        bf.setLeftMargin(28 if name == "Quote" else 0)
        c.setBlockFormat(bf)
        cf = QTextCharFormat()
        cf.setFontPointSize(s["size"])
        cf.setFontWeight(QFont.Bold if s["bold"] else QFont.Normal)
        cf.setFontItalic(s["italic"])
        cf.setForeground(QColor(s["color"]))
        cf.setTextOutline(QPen(Qt.NoPen))
        cf.setFontUnderline(False)
        fam = self.doc.defaultFont().family()
        if name in ("Title", "Heading 1", "Heading 2", "Heading 3"):
            fams = set(QFontDatabase.families())
            fam = next((f for f in ("Caladea", "Cambria", "Noto Serif", "DejaVu Serif") if f in fams), fam) \
                if name == "Title" else fam
        cf.setFontFamilies([fam])
        sel = QTextCursor(c)
        if not c.hasSelection():
            sel.movePosition(QTextCursor.StartOfBlock)
            sel.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        sel.mergeCharFormat(cf)
        c.mergeBlockCharFormat(cf)
        c.endEditBlock()
        self.view.item.setTextCursor(c)
        self.view.item.setFocus()

    def theme_headings(self, colour: str) -> None:
        b = self.doc.begin()
        c = QTextCursor(self.doc)
        c.beginEditBlock()
        while b.isValid():
            if b.blockFormat().headingLevel() > 0 or b.blockFormat().property(STYLE_PROP) == "Title":
                cc = QTextCursor(b)
                cc.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                f = QTextCharFormat(); f.setForeground(QColor(colour))
                cc.mergeCharFormat(f)
            b = b.next()
        c.endEditBlock()
        for n in ("Heading 1", "Heading 2"):
            STYLES[n]["color"] = colour

    def page_colour(self) -> None:
        col = QColorDialog.getColor(QColor("white"), self, "Page Colour")
        if col.isValid():
            fmt = self.doc.rootFrame().frameFormat()
            fmt.setBackground(col)
            self.doc.rootFrame().setFrameFormat(fmt)

    def watermark(self) -> None:
        text, ok = QInputDialog.getText(self, "Watermark", "Watermark text (shown at the top of the document):", text="DRAFT")
        if ok and text:
            c = QTextCursor(self.doc)
            c.movePosition(QTextCursor.Start)
            bf = QTextBlockFormat(); bf.setAlignment(Qt.AlignHCenter)
            cf = QTextCharFormat(); cf.setForeground(QColor(192, 192, 192)); cf.setFontPointSize(40)
            cf.setFontWeight(QFont.Bold)
            c.insertBlock(bf, cf)
            c.movePosition(QTextCursor.PreviousBlock)
            c.insertText(text, cf)

    # ---- insert ----------------------------------------------------------
    def page_break(self) -> None:
        c = self.cursor()
        bf = QTextBlockFormat()
        bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
        c.insertBlock(bf)
        self.view.item.setTextCursor(c)

    def insert_table(self) -> None:
        d = TableDialog(self)
        if d.exec() != QDialog.Accepted:
            return
        tf = QTextTableFormat()
        tf.setBorder(1)
        tf.setBorderBrush(QBrush(QColor("#a8d08d")))
        tf.setBorderStyle(QTextFrameFormat.BorderStyle_Solid)
        tf.setCellSpacing(0)
        tf.setCellPadding(4)
        tf.setWidth(QTextLength(QTextLength.PercentageLength, 100))
        if d.header.isChecked():
            tf.setHeaderRowCount(1)
        t = self.cursor().insertTable(d.rows.value(), d.cols.value(), tf)
        for r in range(t.rows()):
            for col in range(t.columns()):
                cf = t.cellAt(r, col).format().toTableCellFormat()
                if r % 2 == 1:
                    cf.setBackground(QColor("#e2efd9"))
                if r == 0 and d.header.isChecked():
                    cf.setFontWeight(QFont.Bold)
                    cf.setForeground(QColor("#538135"))
                t.cellAt(r, col).setFormat(cf)

    def table_op(self, op: str) -> None:
        c = self.cursor()
        t = c.currentTable()
        if t is None:
            self.statusBar().showMessage("Put the cursor inside a table first", 3000)
            return
        cell = t.cellAt(c)
        if op == "row":
            t.insertRows(cell.row() + 1, 1)
        elif op == "col":
            t.insertColumns(cell.column() + 1, 1)
        elif op == "delrow" and t.rows() > 1:
            t.removeRows(cell.row(), 1)
        elif op == "delcol" and t.columns() > 1:
            t.removeColumns(cell.column(), 1)
        elif op == "merge":
            t.mergeCells(c)

    def insert_picture(self, path: str | None = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Insert Picture", str(Path.home() / "Pictures"),
                                                  "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg)")
        if not path:
            return
        img = QImage(path)
        if img.isNull():
            QMessageBox.warning(self, APP, "That picture could not be opened.")
            return
        name = f"media/{uuid.uuid4().hex[:10]}.png"
        self.doc.addResource(QTextDocument.ImageResource, QUrl(name), img)
        fmt = QTextImageFormat()
        fmt.setName(name)
        maxw = self.view.page_w - 2 * MARGINS[self.margin_name] * MM
        w = min(img.width(), maxw)
        fmt.setWidth(w)
        fmt.setHeight(img.height() * w / img.width())
        self.cursor().insertImage(fmt)
        self._images = getattr(self, "_images", {})
        self._images[name] = img

    def insert_rule(self) -> None:
        self.cursor().insertHtml("<hr/>")

    def insert_link(self) -> None:
        c = self.cursor()
        text = c.selectedText()
        url, ok = QInputDialog.getText(self, "Insert Hyperlink", "Address:", text="https://")
        if not ok or not url.strip():
            return
        if not text:
            text, ok = QInputDialog.getText(self, "Insert Hyperlink", "Text to display:", text=url)
            if not ok:
                return
        f = QTextCharFormat()
        f.setAnchor(True)
        f.setAnchorHref(url.strip())
        f.setForeground(QColor("#0563c1"))
        f.setFontUnderline(True)
        c.insertText(text, f)
        c.setCharFormat(QTextCharFormat())

    def insert_date(self) -> None:
        self.cursor().insertText(QDateTime.currentDateTime().toString("d MMMM yyyy, HH:mm"))

    def insert_textbox(self) -> None:
        ff = QTextFrameFormat()
        ff.setBorder(1)
        ff.setBorderBrush(QColor("#7f7f7f"))
        ff.setPadding(8)
        ff.setWidth(QTextLength(QTextLength.PercentageLength, 50))
        ff.setPosition(QTextFrameFormat.FloatRight)
        self.cursor().insertFrame(ff).firstCursorPosition().insertText("Text box")

    def insert_toc(self) -> None:
        heads = []
        b = self.doc.begin()
        while b.isValid():
            lvl = b.blockFormat().headingLevel()
            if lvl and b.text().strip():
                heads.append((lvl, b.text().strip(), b.position()))
            b = b.next()
        if not heads:
            QMessageBox.information(self, APP, "Use Heading 1, 2 or 3 styles first; their text becomes the contents.")
            return
        c = self.cursor()
        c.beginEditBlock()
        title = QTextCharFormat(); title.setFontPointSize(16); title.setForeground(QColor("#2f5496"))
        c.insertBlock(QTextBlockFormat(), title)
        c.insertText("Contents", title)
        for lvl, text, _pos in heads:
            bf = QTextBlockFormat(); bf.setLeftMargin((lvl - 1) * 20)
            c.insertBlock(bf, QTextCharFormat())
            c.insertText(text)
        c.insertBlock(QTextBlockFormat(), QTextCharFormat())
        c.endEditBlock()

    def insert_footnote(self) -> None:
        text, ok = QInputDialog.getText(self, "Footnote", "Footnote text:")
        if not ok or not text:
            return
        self._fn = getattr(self, "_fn", 0) + 1
        sup = QTextCharFormat(); sup.setVerticalAlignment(QTextCharFormat.AlignSuperScript)
        c = self.cursor()
        c.insertText(str(self._fn), sup)
        c.setCharFormat(QTextCharFormat())
        end = QTextCursor(self.doc)
        end.movePosition(QTextCursor.End)
        small_f = QTextCharFormat(); small_f.setFontPointSize(9)
        end.insertBlock(QTextBlockFormat(), small_f)
        end.insertText(f"{self._fn} {text}", small_f)

    # ---- review ----------------------------------------------------------
    def word_count_dialog(self) -> None:
        text = self.doc.toPlainText()
        paras = sum(1 for p in text.split("\n") if p.strip())
        QMessageBox.information(self, "Word Count",
                                f"Pages\t\t{self.view.pages()}\n"
                                f"Words\t\t{mydoc.count_words(text)}\n"
                                f"Characters (no spaces)\t{len(''.join(text.split()))}\n"
                                f"Characters (with spaces)\t{len(text)}\n"
                                f"Paragraphs\t\t{paras}")

    def read_aloud(self) -> None:
        c = self.cursor()
        text = c.selectedText() if c.hasSelection() else self.doc.toPlainText()
        for cmd in (["spd-say", "--wait"], ["espeak-ng"], ["espeak"]):
            if shutil.which(cmd[0]):
                subprocess.Popen(cmd + [text[:5000]], start_new_session=True)
                return
        QMessageBox.information(self, APP, "Install speech-dispatcher or espeak-ng to use Read Aloud.")

    def add_comment(self) -> None:
        c = self.cursor()
        if not c.hasSelection():
            QMessageBox.information(self, APP, "Select the text you want to comment on first.")
            return
        text, ok = QInputDialog.getText(self, "New Comment", "Comment:")
        if ok and text:
            f = QTextCharFormat()
            f.setBackground(QColor("#ffe7a3"))
            f.setToolTip(f"{os.environ.get('USER', 'Comment')}: {text}")
            c.mergeCharFormat(f)

    def set_read_only(self, on: bool) -> None:
        self.view.item.setTextInteractionFlags(Qt.TextBrowserInteraction if on else Qt.TextEditorInteraction)
        self.statusBar().showMessage("Editing restricted (read-only)" if on else "Editing allowed", 3000)

    # ---- view ------------------------------------------------------------
    def set_zoom(self, z: float) -> None:
        self.view.set_zoom(z)
        self.zoom_lab.setText(f"{round(self.view.zoom * 100)} %")
        self._updating = True
        self.zoom_slider.setValue(round(self.view.zoom * 100))
        self._updating = False

    def zoom_dialog(self) -> None:
        v, ok = QInputDialog.getInt(self, "Zoom", "Percent:", round(self.view.zoom * 100), 25, 400)
        if ok:
            self.set_zoom(v / 100)

    def fit_width(self) -> None:
        self.set_zoom((self.view.viewport().width() - 40) / (self.view.page_w + 80))

    def set_dark(self, on: bool) -> None:
        self.view.dark = on
        self.view.item.setDefaultTextColor(QColor("#e8e8e8") if on else QColor("black"))
        self.view.viewport().update()

    # ---- page setup ------------------------------------------------------
    def _apply_page(self) -> None:
        w, h = PAGE_SIZES[self.page_name]
        if self.orientation == "Landscape":
            w, h = h, w
        self.view.set_page(w, h, MARGINS[self.margin_name])

    def set_margins(self, name: str) -> None:
        self.margin_name = name; self._apply_page()

    def set_orientation(self, name: str) -> None:
        self.orientation = name; self._apply_page()

    def set_page_size(self, name: str) -> None:
        self.page_name = name; self._apply_page()

    # ---- clipboard & find -----------------------------------------------
    def _key(self, seq) -> None:
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent
        self.view.item.setFocus()
        k = QKeySequence(seq)[0]
        ev = QKeyEvent(QEvent.KeyPress, k.key(), k.keyboardModifiers())
        QApplication.sendEvent(self.view.scene(), ev)

    def cut(self) -> None:
        self._key(QKeySequence.Cut)

    def copy(self) -> None:
        self._key(QKeySequence.Copy)

    def paste(self) -> None:
        self._key(QKeySequence.Paste)

    def select_all(self) -> None:
        c = self.cursor(); c.select(QTextCursor.Document); self.view.item.setTextCursor(c)

    def find_dialog(self, replace: bool) -> None:
        d = FindReplace(self, replace)
        sel = self.cursor().selectedText()
        if sel:
            d.find.setText(sel)
        d.show()

    def replace_all(self, find: str, repl: str, flags=QTextDocument.FindFlag(0)) -> int:
        if not find:
            return 0
        n = 0
        c = QTextCursor(self.doc)
        c.beginEditBlock()
        pos = 0
        while True:
            f = self.doc.find(find, pos, flags)
            if f.isNull():
                break
            f.insertText(repl)
            pos = f.position()
            n += 1
        c.endEditBlock()
        return n

    # ---- files -----------------------------------------------------------
    def new(self) -> None:
        w = Writer()
        w.show()
        _windows.append(w)

    def open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open", str(Path.home() / "Documents"), OPEN_FILTERS)
        if path:
            if self.path is None and not self.doc.isModified() and not self.doc.toPlainText().strip():
                self.open_path(Path(path))
            else:
                w = Writer(path)
                w.show()
                _windows.append(w)

    def open_path(self, path: Path) -> None:
        ext = path.suffix.lower()
        try:
            if ext == ".mydoc":
                d = mydoc.load(path)
                for name, data in d.media.items():
                    img = QImage.fromData(data)
                    self.doc.addResource(QTextDocument.ImageResource, QUrl(f"media/{name}"), img)
                    self._images = getattr(self, "_images", {})
                    self._images[f"media/{name}"] = img
                self.doc.setHtml(d.html)
                self.meta = d.meta
                track.import_marks(self.doc, d.meta.get("track", []))
                page = d.meta.get("page", {})
                self.page_name = page.get("size", "A4") if page.get("size") in PAGE_SIZES else "A4"
                self.orientation = page.get("orientation", "Portrait")
                self.margin_name = page.get("margins", "Normal") if page.get("margins") in MARGINS else "Normal"
                self._apply_page()
            elif ext in (".html", ".htm"):
                self.doc.setHtml(path.read_text(encoding="utf-8", errors="replace"))
            elif ext == ".md":
                self.doc.setMarkdown(path.read_text(encoding="utf-8", errors="replace"))
            elif ext == ".txt":
                self.doc.setPlainText(path.read_text(encoding="utf-8", errors="replace"))
            elif ext in (".odt", ".docx", ".doc", ".rtf"):
                self.doc.setHtml(self._convert_in(path))
            else:
                raise ValueError(f"Unsupported file type {ext}")
        except (mydoc.MyDocError, OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, APP, f"Could not open {path.name}:\n{exc}")
            return
        self.path = path if ext == ".mydoc" else None
        if ext != ".mydoc":
            self.untitled = path.stem
            self._apply_page()          # setHtml/setMarkdown reset the root frame margins
        self.doc.setModified(False)
        self._title()

    @staticmethod
    def _soffice() -> str:
        for c in ("soffice", "libreoffice"):
            if shutil.which(c):
                return c
        raise RuntimeError("Opening Word/OpenDocument files needs LibreOffice, which is not installed.")

    def _convert_in(self, path: Path) -> str:
        with tempfile.TemporaryDirectory() as td:
            subprocess.run([self._soffice(), "--headless", "--convert-to", "html:XHTML Writer File:UTF8",
                            "--outdir", td, str(path)], check=True, capture_output=True, timeout=120)
            out = next(Path(td).glob("*.html"), None) or next(Path(td).glob("*.xhtml"), None)
            if out is None:
                raise RuntimeError("Conversion failed")
            return out.read_text(encoding="utf-8", errors="replace")

    def save(self) -> bool:
        if self.path is None:
            return self.save_as()
        return self.write(self.path)

    def save_as(self) -> bool:
        start = str((Path.home() / "Documents" / (self.untitled + ".mydoc")) if self.path is None else self.path)
        path, flt = QFileDialog.getSaveFileName(self, "Save As", start, FILTERS)
        if not path:
            return False
        p = Path(path)
        if not p.suffix:
            p = p.with_suffix({"OpenDocument": ".odt", "Word": ".docx", "Web": ".html", "Markdown": ".md",
                               "Plain": ".txt"}.get(flt.split()[0], ".mydoc"))
        return self.write(p)

    def to_mydoc(self) -> mydoc.MyDoc:
        media = {}
        for name, img in getattr(self, "_images", {}).items():
            if name in self.doc.toHtml():
                buf = QBuffer(); buf.open(QIODevice.WriteOnly)
                img.save(buf, "PNG")
                media[name.split("/", 1)[1]] = bytes(buf.data())
        meta = {**self.meta, "title": self.meta.get("title") or (self.path.stem if self.path else self.untitled),
                "author": self.meta.get("author") or os.environ.get("USER", ""),
                "page": {"size": self.page_name, "orientation": self.orientation, "margins": self.margin_name},
                "words": mydoc.count_words(self.doc.toPlainText()),
                "track": track.export_marks(self.doc)}
        return mydoc.MyDoc(self.doc.toHtml(), meta, media)

    def write(self, p: Path) -> bool:
        ext = p.suffix.lower()
        try:
            if ext == ".mydoc":
                mydoc.save(p, self.to_mydoc())
                self.path = p
                self.doc.setModified(False)
            elif ext == ".odt":
                w = QTextDocumentWriter(str(p), QByteArray(b"odf"))
                if not w.write(self.doc):
                    raise OSError("Could not write OpenDocument file")
            elif ext == ".docx":
                with tempfile.TemporaryDirectory() as td:
                    odt = Path(td) / (p.stem + ".odt")
                    QTextDocumentWriter(str(odt), QByteArray(b"odf")).write(self.doc)
                    subprocess.run([self._soffice(), "--headless", "--convert-to", "docx", "--outdir", td, str(odt)],
                                   check=True, capture_output=True, timeout=120)
                    shutil.move(str(Path(td) / (p.stem + ".docx")), p)
            elif ext in (".html", ".htm"):
                p.write_text(self.doc.toHtml(), encoding="utf-8")
            elif ext == ".md":
                p.write_text(self.doc.toMarkdown(), encoding="utf-8")
            elif ext == ".txt":
                p.write_text(self.doc.toPlainText(), encoding="utf-8")
            elif ext == ".pdf":
                self._pdf(p)
            else:
                raise OSError(f"Unknown file type {ext}")
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            QMessageBox.warning(self, APP, f"Could not save {p.name}:\n{exc}")
            return False
        self.statusBar().showMessage(f"Saved {p}", 4000)
        self._title()
        return True

    def _printer(self, printer: QPrinter) -> None:
        w, h = PAGE_SIZES[self.page_name]
        printer.setPageSize(QPageSize(QSizeF(w, h), QPageSize.Millimeter))
        printer.setPageOrientation(QPageLayout.Landscape if self.orientation == "Landscape" else QPageLayout.Portrait)
        printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter)

    def _pdf(self, p: Path) -> None:
        printer = QPrinter(QPrinter.HighResolution)
        printer.setOutputFormat(QPrinter.PdfFormat)
        printer.setOutputFileName(str(p))
        self._printer(printer)
        self.render_pages(printer)

    def export_pdf(self) -> None:
        start = str(Path.home() / "Documents" / ((self.path.stem if self.path else self.untitled) + ".pdf"))
        path, _ = QFileDialog.getSaveFileName(self, "Export as PDF", start, "PDF (*.pdf)")
        if path:
            self.write(Path(path) if path.lower().endswith(".pdf") else Path(path + ".pdf"))

    def print_doc(self) -> None:
        printer = QPrinter(QPrinter.HighResolution)
        self._printer(printer)
        if QPrintDialog(printer, self).exec() == QDialog.Accepted:
            self.render_pages(printer)

    def properties(self) -> None:
        d = QDialog(self)
        d.setWindowTitle("Document Properties")
        f = QFormLayout(d)
        title = QLineEdit(self.meta.get("title", "")); author = QLineEdit(self.meta.get("author", os.environ.get("USER", "")))
        f.addRow("Title:", title); f.addRow("Author:", author)
        f.addRow("Created:", QLabel(self.meta.get("created", "not saved yet")))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept); bb.rejected.connect(d.reject); f.addRow(bb)
        if d.exec() == QDialog.Accepted:
            self.meta["title"], self.meta["author"] = title.text(), author.text()
            self.doc.setModified(True)

    def _autosave(self) -> None:
        if not self.doc.isModified():
            return
        rec = recovery_dir()
        rec.mkdir(parents=True, exist_ok=True)
        try:
            mydoc.save(rec / f"{(self.path.stem if self.path else self.untitled)}.mydoc", self.to_mydoc())
        except OSError:
            pass

    # ---- headers & footers ----------------------------------------------
    def _hf_text(self, template: str, page: int) -> str:
        return (template.replace("{page}", str(page)).replace("{pages}", str(self.view.pages()))
                .replace("{date}", QDateTime.currentDateTime().toString("d MMMM yyyy"))
                .replace("{title}", self.meta.get("title") or (self.path.stem if self.path else self.untitled)))

    def draw_header_footer(self, p: QPainter, i: int, r: QRectF) -> None:
        m = MARGINS[self.margin_name] * MM
        f = QFont(self.doc.defaultFont())
        f.setPixelSize(12)              # 9 pt at 96 dpi; works on screen and on the scaled printer
        p.save()
        p.setFont(f)
        p.setPen(QColor("#bbbbbb") if self.view.dark else QColor("#555555"))
        band = min(m, 48)
        for key, y in (("header", r.top() + (m - band) / 2), ("footer", r.bottom() - m + (m - band) / 2)):
            t = self.meta.get(key, "")
            if not t:
                continue
            parts = (t.split("|") + ["", ""])[:3] if "|" in t else ["", t, ""]
            box = QRectF(r.left() + m, y, r.width() - 2 * m, band)
            for txt, al in zip(parts, (Qt.AlignLeft, Qt.AlignHCenter, Qt.AlignRight)):
                if txt:
                    p.drawText(box, al | Qt.AlignVCenter, self._hf_text(txt.strip(), i + 1))
        p.restore()

    def edit_hf(self, which: str) -> None:
        text, ok = QInputDialog.getText(
            self, which.capitalize(),
            f"{which.capitalize()} text. Use | to split into left | centre | right.\n"
            "Fields: {page}, {pages}, {date}, {title}", text=self.meta.get(which, ""))
        if ok:
            self.meta[which] = text
            self.doc.setModified(True)
            self.view.viewport().update()

    def page_numbers(self) -> None:
        self.meta["footer"] = "Page {page} of {pages}"
        self.doc.setModified(True)
        self.view.viewport().update()

    def render_pages(self, printer: QPrinter) -> None:
        """Print/PDF page by page so headers and footers are included."""
        spelling = self.speller.enabled
        self.speller.set_enabled(False)          # no red squiggles on paper
        try:
            painter = QPainter(printer)
            scale = printer.resolution() / 96
            painter.scale(scale, scale)
            pw, ph = self.view.page_w, self.view.page_h
            for i in range(self.view.pages()):
                if i:
                    printer.newPage()
                painter.save()
                painter.translate(0, -i * ph)
                self.doc.drawContents(painter, QRectF(0, i * ph, pw, ph))
                painter.restore()
                self.draw_header_footer(painter, i, QRectF(0, 0, pw, ph))
            painter.end()
        finally:
            self.speller.set_enabled(spelling)

    # ---- columns ---------------------------------------------------------
    def columns(self, n: int) -> None:
        """Side-by-side column block (a borderless table). Text does not flow
        from one column into the next yet."""
        if n == 1:
            return
        c = self.cursor()
        moved = c.selection() if c.hasSelection() else None
        if moved is not None:
            c.removeSelectedText()
        tf = QTextTableFormat()
        tf.setBorder(0)
        tf.setBorderStyle(QTextFrameFormat.BorderStyle_None)
        tf.setCellSpacing(0)
        tf.setCellPadding(8)
        tf.setWidth(QTextLength(QTextLength.PercentageLength, 100))
        tf.setColumnWidthConstraints([QTextLength(QTextLength.PercentageLength, 100 / n)] * n)
        t = c.insertTable(1, n, tf)
        if moved is not None:
            t.cellAt(0, 0).firstCursorPosition().insertFragment(moved)
        self.set_cursor(t.cellAt(0, 0).firstCursorPosition())

    # ---- spelling --------------------------------------------------------
    def next_spelling(self) -> None:
        if not self.checker.available:
            QMessageBox.information(self, APP, "No spelling dictionary is installed (install hunspell-en-gb).")
            return
        b = self.cursor().block()
        start = self.cursor().positionInBlock()
        for _ in range(2):                       # wrap around once
            while b.isValid():
                for pos, length, _w in self.checker.misspelled(b.text()):
                    if pos >= start:
                        c = QTextCursor(b)
                        c.setPosition(b.position() + pos)
                        c.setPosition(b.position() + pos + length, QTextCursor.KeepAnchor)
                        self.set_cursor(c)
                        sug = ", ".join(self.checker.suggest(_w)) or "no suggestions"
                        self.statusBar().showMessage(f"Not in dictionary: {_w}  Suggestions: {sug}  (right-click to fix)", 8000)
                        return
                b, start = b.next(), 0
            b = self.doc.begin()
        self.statusBar().showMessage("Spelling check complete: no mistakes found", 4000)

    # ---- track changes ---------------------------------------------------
    def set_tracking(self, on: bool) -> None:
        self.tracking = on
        self.statusBar().showMessage("Track Changes is ON: edits are marked" if on else "Track Changes is off", 4000)

    def accept_changes(self) -> None:
        n = track.accept_all(self.doc)
        self.statusBar().showMessage(f"Accepted {n} change(s)", 4000)

    def reject_changes(self) -> None:
        n = track.reject_all(self.doc)
        self.statusBar().showMessage(f"Rejected {n} change(s)", 4000)

    # ---- mail merge ------------------------------------------------------
    def select_recipients(self, path: str | None = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Select Recipients", str(Path.home() / "Documents"),
                                                  "Recipient list (*.csv *.tsv *.txt)")
        if not path:
            return
        try:
            self.recipients = mailmerge.read_csv(path)
        except (OSError, UnicodeError) as exc:
            QMessageBox.warning(self, APP, f"Could not read {path}:\n{exc}")
            return
        headers, rows = self.recipients
        m = self.field_btn.menu()
        m.clear()
        for h in headers:
            m.addAction(h, lambda h=h: self.cursor().insertText(f"«{h}»"))
        self.merge_lab.setText(f"{len(rows)} recipients, {len(headers)} fields")

    def do_merge(self, preview: bool = False, pdf: bool = False) -> None:
        headers, rows = self.recipients
        if not rows:
            QMessageBox.information(self, APP, "Choose recipients first (Mailings > Select Recipients).")
            return
        rows = rows[:1] if preview else rows
        merged = mailmerge.merge(self.doc, rows)
        w = Writer()
        w.doc.setHtml(merged.toHtml())
        w.untitled = (self.path.stem if self.path else self.untitled) + (" (preview)" if preview else " (merged)")
        w.page_name, w.orientation, w.margin_name = self.page_name, self.orientation, self.margin_name
        w.meta.update({k: self.meta[k] for k in ("header", "footer") if k in self.meta})
        w._apply_page()
        w.doc.setModified(not preview)
        w._title()
        if pdf:
            start = str(Path.home() / "Documents" / (w.untitled + ".pdf"))
            path, _ = QFileDialog.getSaveFileName(self, "Merge to PDF", start, "PDF (*.pdf)")
            if path:
                w.write(Path(path))
            w.doc.setModified(False)
            w.deleteLater()
            return
        w.show()
        _windows.append(w)

    def closeEvent(self, e) -> None:
        if self.doc.isModified() and self.doc.toPlainText().strip():
            r = QMessageBox.question(self, APP, f"Save changes to {self.path.name if self.path else self.untitled}?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel or (r == QMessageBox.Save and not self.save()):
                e.ignore()
                return
        # normal close: the recovery copy is no longer needed
        (recovery_dir() / f"{(self.path.stem if self.path else self.untitled)}.mydoc").unlink(missing_ok=True)
        e.accept()


_windows: list[Writer] = []


def recovery_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "future-office" / "recovery"


def recovered_files() -> list[Path]:
    d = recovery_dir()
    return sorted(d.glob("*.mydoc")) if d.is_dir() else []


def restore_recovered(f: Path, dest_dir: Path | None = None) -> Path:
    """Move a recovery copy to Documents as '<name> (recovered).mydoc' and return the new path."""
    dest_dir = dest_dir or (Path.home() / "Documents")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{f.stem} (recovered).mydoc"
    n = 2
    while dest.exists():
        dest = dest_dir / f"{f.stem} (recovered {n}).mydoc"
        n += 1
    f.replace(dest)
    return dest


def _offer_recovery() -> list[Path]:
    files = recovered_files()
    if not files:
        return []
    names = "\n".join(f"  • {f.stem}" for f in files)
    r = QMessageBox.question(None, APP, f"Future Write closed unexpectedly last time.\n"
                             f"These documents were recovered:\n{names}\n\nRestore them to your Documents folder?",
                             QMessageBox.Yes | QMessageBox.Discard)
    if r == QMessageBox.Yes:
        return [restore_recovered(f) for f in files]
    for f in files:
        f.unlink(missing_ok=True)
    return []


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    _look.apply(app, ACCENT)
    app.setApplicationName(APP)
    app.setOrganizationName("Future OS")
    app.setDesktopFileName("future-write")
    files = [a for a in argv[1:] if not a.startswith("-")]
    if not files:
        files = [str(f) for f in _offer_recovery()]
    for f in files or [None]:
        w = Writer(f)
        w.show()
        _windows.append(w)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
