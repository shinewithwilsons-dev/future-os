"""Future Layout: page layout for brochures, magazines, flyers, posters and cards (.mylayout)."""
from __future__ import annotations

import sys
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QPointF, QRectF, QSize, QSizeF, Qt, QTimer
from PySide6.QtGui import (QAction, QActionGroup, QColor, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDockWidget, QDoubleSpinBox, QFileDialog, QFontComboBox, QFormLayout,
                               QGraphicsItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QPushButton, QSpinBox, QTextEdit, QToolBar, QToolButton, QVBoxLayout,
                               QWidget)

from . import layoutdoc as L

APP = "Future Layout"
ACCENT = "#f26b3a"
GAP = 40.0          # between spreads, pt
SNAP = 5.0          # snap distance, pt
TOOLS = [("select", "➤", "V", "Select and move (V)"), ("text", "T", "T", "Text frame (T)"),
         ("image", "🖼", "F", "Picture frame (F)"), ("rect", "▭", "M", "Rectangle (M)"),
         ("ellipse", "◯", "L", "Ellipse (L)"), ("line", "╲", "\\", "Line (\\)"),
         ("link", "⛓", "K", "Link text frames (K): click the first frame, then the frame the text continues in")]
TEMPLATES = [("flyer", "Flyer", "A4, two columns"), ("brochure", "Tri-fold brochure", "A4 landscape, three panels"),
             ("magazine", "Magazine", "A4 facing pages, page numbers"), ("poster", "Poster", "A3"),
             ("card", "Business card", "85 × 55 mm"), ("blank", "Blank A4", "Start from nothing")]


# ---------------------------------------------------------------- canvas items
class Handle(QGraphicsRectItem):
    def __init__(self, owner: "FrameItem", corner: int) -> None:
        super().__init__(-4, -4, 8, 8, owner)
        self.owner, self.corner = owner, corner
        self.setBrush(QColor("white"))
        self.setPen(QPen(QColor(ACCENT), 1))
        self.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        self.setCursor(Qt.SizeFDiagCursor if corner in (0, 3) else Qt.SizeBDiagCursor)
        self.setZValue(100)
        self.start = None

    def mousePressEvent(self, e) -> None:
        self.start = (e.scenePos(), QRectF(self.owner.item.rect))
        e.accept()

    def mouseMoveEvent(self, e) -> None:
        if not self.start:
            return
        p0, r0 = self.start
        d = e.scenePos() - p0
        r = QRectF(r0)
        if self.corner in (0, 2):
            r.setLeft(min(r0.right() - 4, r0.left() + d.x()))
        else:
            r.setRight(max(r0.left() + 4, r0.right() + d.x()))
        if self.corner in (0, 1):
            r.setTop(min(r0.bottom() - 4, r0.top() + d.y()))
        else:
            r.setBottom(max(r0.top() + 4, r0.bottom() + d.y()))
        if e.modifiers() & Qt.ShiftModifier and r0.height():
            r.setHeight(r.width() * r0.height() / r0.width())
        it = self.owner.item
        it.x, it.y, it.w, it.h = r.x(), r.y(), r.width(), r.height()
        self.owner.sync()
        self.owner.win.reflow(it, live=True)

    def mouseReleaseEvent(self, e) -> None:
        if self.start:
            self.start = None
            self.owner.win.changed("Resize")


class FrameItem(QGraphicsRectItem):
    """One frame on a page. Paints itself with the shared Renderer; model coordinates are page points."""

    def __init__(self, win: "LayoutWindow", item: L.Item, page_idx: int, parent) -> None:
        super().__init__(parent)
        self.win, self.item, self.page_idx = win, item, page_idx
        self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable |
                      QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.handles = [Handle(self, i) for i in range(4)]
        self.moving = False
        self.sync()

    def sync(self) -> None:
        it = self.item
        self.prepareGeometryChange()
        self.setRect(0, 0, it.w, it.h)
        self.setPos(it.x, it.y)
        for h, (x, y) in zip(self.handles, ((0, 0), (it.w, 0), (0, it.h), (it.w, it.h))):
            h.setPos(x, y)
            h.setVisible(self.isSelected())
        self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(-2, -2, self.item.w + 16, self.item.h + 16)

    def paint(self, p: QPainter, opt, w=None) -> None:
        it = self.item
        p.save()
        p.translate(-it.x, -it.y)
        self.win.renderer.draw_item(p, it, self.page_idx)
        p.restore()
        if self.win.preview:
            return
        r = QRectF(0, 0, it.w, it.h)
        if it.kind == "text":
            empty = not self.win.lay.story_doc(it.story).toPlainText().strip() if it.story else True
            p.setPen(QPen(QColor(ACCENT) if self.isSelected() else QColor(120, 150, 200, 160), 0, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            if empty:
                p.setPen(QColor(140, 140, 140))
                f = QFont("Inter")
                f.setPointSizeF(max(6.0, min(10.0, it.h / 4)))
                p.setFont(f)
                p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, "Double-click to type")
            frames = self.win.lay.frames_of(it.story)
            if frames and frames[-1][1] is it and self.win.renderer.overset(it.story):
                box = QRectF(it.w - 9, it.h - 9, 9, 9)
                p.fillRect(box, QColor("#d32f2f"))
                p.setPen(QPen(QColor("white"), 1.2))
                p.drawLine(box.center() - QPointF(3, 0), box.center() + QPointF(3, 0))
                p.drawLine(box.center() - QPointF(0, 3), box.center() + QPointF(0, 3))
            if self.isSelected() and len(frames) > 1:
                n = next(i for i, (_, f) in enumerate(frames) if f is it) + 1
                p.setPen(QColor(ACCENT))
                f = QFont("Inter")
                f.setPointSizeF(7)
                p.setFont(f)
                p.drawText(QRectF(2, -11, 120, 10), Qt.AlignLeft, f"Linked frame {n} of {len(frames)}")
        elif it.kind == "image" and not it.image:
            p.setPen(QPen(QColor(150, 150, 150), 0))
            p.setBrush(QColor(235, 238, 242))
            p.drawRect(r)
            p.drawLine(r.topLeft(), r.bottomRight())
            p.drawLine(r.topRight(), r.bottomLeft())
            p.setPen(QColor(110, 110, 110))
            p.drawText(r, Qt.AlignCenter, "Double-click to place a picture")
        if self.isSelected():
            p.setPen(QPen(QColor(ACCENT), 0))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSelectedHasChanged:
            for h in self.handles:
                h.setVisible(bool(value))
            self.win.selection_changed()
        elif change == QGraphicsItem.ItemPositionChange and self.scene() and self.moving:
            return self.win.snap(self, value)
        return super().itemChange(change, value)

    def mousePressEvent(self, e) -> None:
        if self.win.tool == "link" and self.item.kind == "text":
            self.win.link_click(self.item)
            e.accept()
            return
        self.moving = True
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        if self.moving:
            self.moving = False
            if abs(self.pos().x() - self.item.x) > 0.01 or abs(self.pos().y() - self.item.y) > 0.01:
                self.item.x, self.item.y = self.pos().x(), self.pos().y()
                self.win.changed("Move")

    def mouseMoveEvent(self, e) -> None:
        super().mouseMoveEvent(e)
        if self.item.kind == "text":
            self.item.x, self.item.y = self.pos().x(), self.pos().y()
            self.win.reflow(self.item, live=True)

    def mouseDoubleClickEvent(self, e) -> None:
        if self.item.kind == "text":
            self.win.edit_story(self.item)
        elif self.item.kind == "image":
            self.win.place_picture(self.item)


class PageItem(QGraphicsRectItem):
    def __init__(self, win: "LayoutWindow", idx: int, master: str | None = None) -> None:
        lay = win.lay
        super().__init__(0, 0, lay.width, lay.height)
        self.win, self.idx, self.master = win, idx, master
        self.setBrush(QColor("white"))
        self.setPen(Qt.NoPen)

    def boundingRect(self) -> QRectF:
        b = self.win.lay.bleed + 2
        return self.rect().adjusted(-b, -b, b, b)

    def paint(self, p: QPainter, opt, w=None) -> None:
        lay = self.win.lay
        if not self.win.preview:
            b = lay.bleed
            p.setPen(QPen(QColor(220, 60, 60, 120), 0, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(-b, -b, lay.width + 2 * b, lay.height + 2 * b))
        p.fillRect(self.rect(), QColor("white"))
        if self.master is None:
            # master items under the page's own frames
            for it in lay.masters.get(lay.pages[self.idx].master, []):
                self.win.renderer.draw_item(p, it, self.idx, on_master=True)
        if not self.win.preview:
            self._guides(p)

    def _guides(self, p: QPainter) -> None:
        lay = self.win.lay
        idx = self.idx if self.master is None else 0
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(214, 64, 159, 170), 0))
        p.drawRect(lay.margin_rect(idx))
        p.setPen(QPen(QColor(110, 80, 220, 140), 0))
        cols = lay.column_guides(idx)
        for c in cols[1:]:
            p.drawLine(c.topLeft(), c.bottomLeft())
        for c in cols[:-1]:
            p.drawLine(c.topRight(), c.bottomRight())


class Canvas(QGraphicsView):
    def __init__(self, win: "LayoutWindow") -> None:
        super().__init__()
        self.win = win
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setBackgroundBrush(QColor("#3a3a3a"))
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.zoom = 1.0
        self.start: QPointF | None = None
        self.rubber = None

    def set_zoom(self, z: float) -> None:
        self.zoom = max(0.1, min(8.0, z))
        self.resetTransform()
        self.scale(self.zoom, self.zoom)
        self.win.update_status()

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15))
        else:
            super().wheelEvent(e)

    def page_at(self, pt: QPointF) -> PageItem | None:
        for it in self.scene().items(pt):
            if isinstance(it, PageItem):
                return it
            if isinstance(it, FrameItem):
                return it.parentItem()
        return None

    def mousePressEvent(self, e) -> None:
        tool = self.win.tool
        if tool in ("select", "link") or e.button() != Qt.LeftButton:
            super().mousePressEvent(e)
            return
        pt = self.mapToScene(e.position().toPoint())
        page = self.page_at(pt)
        if not page:
            return
        self.start = (page, page.mapFromScene(pt))
        self.rubber = self.scene().addRect(QRectF(pt, pt), QPen(QColor(ACCENT), 0, Qt.DashLine), QColor(242, 107, 58, 30))
        self.rubber.setZValue(1000)

    def mouseMoveEvent(self, e) -> None:
        if self.rubber is not None:
            page, p0 = self.start
            p1 = page.mapFromScene(self.mapToScene(e.position().toPoint()))
            if self.win.tool != "line" and e.modifiers() & Qt.ShiftModifier:
                d = max(abs(p1.x() - p0.x()), abs(p1.y() - p0.y()))
                p1 = QPointF(p0.x() + d * (1 if p1.x() >= p0.x() else -1), p0.y() + d * (1 if p1.y() >= p0.y() else -1))
            self.rubber.setRect(QRectF(page.mapToScene(p0), page.mapToScene(p1)).normalized())
            self.end = p1
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self.rubber is not None:
            page, p0 = self.start
            p1 = getattr(self, "end", p0)
            self.scene().removeItem(self.rubber)
            self.rubber = None
            self.end = p0
            if self.win.tool == "line":
                r = QRectF(p0, p1)
            else:
                r = QRectF(p0, p1).normalized()
                if r.width() < 6 or r.height() < 6:
                    r = QRectF(p0, QSizeF(L.mm(60), L.mm(40)))
            self.win.create(self.win.tool, page, r)
            return
        super().mouseReleaseEvent(e)


# ---------------------------------------------------------------- dialogs
class TemplateDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("New layout")
        self.choice = "blank"
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Start from:"))
        g = QGridLayout()
        for i, (key, name, desc) in enumerate(TEMPLATES):
            b = QToolButton()
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            lay = L.template(key)
            img = L.Renderer(lay).page_image(0, 24 * 72 / max(lay.width, lay.height) * 6)
            b.setIcon(QIcon(QPixmap.fromImage(img)))
            b.setIconSize(QSize(150, 150))
            b.setText(f"{name}\n{desc}")
            b.setFixedSize(190, 210)
            b.clicked.connect(lambda _=False, k=key: self.pick(k))
            g.addWidget(b, i // 3, i % 3)
        v.addLayout(g)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def pick(self, key: str) -> None:
        self.choice = key
        self.accept()


class SetupDialog(QDialog):
    def __init__(self, parent, lay: L.Layout) -> None:
        super().__init__(parent)
        self.setWindowTitle("Document setup")
        f = QFormLayout(self)

        def spin(val, lo=0.0, hi=2000.0, suffix=" mm", dec=1):
            s = QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setSuffix(suffix)
            s.setValue(val)
            return s
        self.size = QComboBox()
        self.size.addItems(list(L.PAGE_SIZES) + ["Custom"])
        self.w, self.h = spin(L.to_mm(lay.width), 20), spin(L.to_mm(lay.height), 20)
        match = next((k for k, (a, b) in L.PAGE_SIZES.items() if abs(a - L.to_mm(lay.width)) < 0.5
                      and abs(b - L.to_mm(lay.height)) < 0.5), "Custom")
        self.size.setCurrentText(match)
        self.size.currentTextChanged.connect(self.size_changed)
        self.landscape = QCheckBox("Landscape")
        self.landscape.setChecked(lay.width > lay.height)
        self.landscape.toggled.connect(lambda _: self.size_changed(self.size.currentText()))
        self.facing = QCheckBox("Facing pages (left and right, like a magazine)")
        self.facing.setChecked(lay.facing)
        t, o, b, i = (L.to_mm(x) for x in lay.margins)
        self.mt, self.mo, self.mb, self.mi = spin(t), spin(o), spin(b), spin(i)
        self.cols = QSpinBox()
        self.cols.setRange(1, 12)
        self.cols.setValue(lay.columns)
        self.gut = spin(L.to_mm(lay.gutter))
        self.bleed = spin(L.to_mm(lay.bleed), 0, 20)
        f.addRow("Page size", self.size)
        f.addRow("Width", self.w)
        f.addRow("Height", self.h)
        f.addRow(self.landscape)
        f.addRow(self.facing)
        f.addRow("Margin top", self.mt)
        f.addRow("Margin bottom", self.mb)
        f.addRow("Margin inside / left", self.mi)
        f.addRow("Margin outside / right", self.mo)
        f.addRow("Columns", self.cols)
        f.addRow("Gap between columns", self.gut)
        f.addRow("Bleed (for printing to the edge)", self.bleed)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def size_changed(self, name: str) -> None:
        if name in L.PAGE_SIZES:
            a, b = L.PAGE_SIZES[name]
            if self.landscape.isChecked():
                a, b = max(a, b), min(a, b)
            else:
                a, b = min(a, b), max(a, b)
            self.w.setValue(a)
            self.h.setValue(b)

    def apply(self, lay: L.Layout) -> None:
        lay.width, lay.height = L.mm(self.w.value()), L.mm(self.h.value())
        lay.facing = self.facing.isChecked()
        lay.margins = [L.mm(x.value()) for x in (self.mt, self.mo, self.mb, self.mi)]
        lay.columns = self.cols.value()
        lay.gutter = L.mm(self.gut.value())
        lay.bleed = L.mm(self.bleed.value())


class StyleDialog(QDialog):
    def __init__(self, parent, st: L.ParaStyle, new: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle("New paragraph style" if new else f"Edit style: {st.name}")
        self.st = st
        f = QFormLayout(self)
        self.name = QLineEdit(st.name)
        self.name.setEnabled(new)
        self.font = QFontComboBox()
        self.font.setCurrentFont(QFont(st.font))
        self.size = QDoubleSpinBox()
        self.size.setRange(4, 200)
        self.size.setValue(st.size)
        self.size.setSuffix(" pt")
        self.bold, self.italic, self.caps = QCheckBox("Bold"), QCheckBox("Italic"), QCheckBox("All capitals")
        self.bold.setChecked(st.bold)
        self.italic.setChecked(st.italic)
        self.caps.setChecked(st.caps)
        self.align = QComboBox()
        self.align.addItems(["left", "centre", "right", "justify"])
        self.align.setCurrentText(st.align)
        self.before, self.after, self.indent = QDoubleSpinBox(), QDoubleSpinBox(), QDoubleSpinBox()
        for s, v in ((self.before, st.before), (self.after, st.after), (self.indent, st.indent)):
            s.setRange(0, 200)
            s.setSuffix(" pt")
            s.setValue(v)
        self.leading = QSpinBox()
        self.leading.setRange(70, 300)
        self.leading.setSuffix(" %")
        self.leading.setValue(st.leading)
        self.colour = st.colour
        self.col_btn = QPushButton(st.colour)
        self.col_btn.clicked.connect(self.pick)
        self._col()
        row = QHBoxLayout()
        for w in (self.bold, self.italic, self.caps):
            row.addWidget(w)
        f.addRow("Name", self.name)
        f.addRow("Font", self.font)
        f.addRow("Size", self.size)
        f.addRow("", row)
        f.addRow("Colour", self.col_btn)
        f.addRow("Alignment", self.align)
        f.addRow("Line height", self.leading)
        f.addRow("Space above", self.before)
        f.addRow("Space below", self.after)
        f.addRow("First-line indent", self.indent)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _col(self) -> None:
        self.col_btn.setText(self.colour)
        self.col_btn.setStyleSheet(f"background:{self.colour}; color:{'#000' if QColor(self.colour).lightness() > 140 else '#fff'};")

    def pick(self) -> None:
        c = QColorDialog.getColor(QColor(self.colour), self)
        if c.isValid():
            self.colour = c.name()
            self._col()

    def result_style(self) -> L.ParaStyle:
        return L.ParaStyle(self.name.text().strip() or self.st.name, self.font.currentFont().family(), self.size.value(),
                           self.bold.isChecked(), self.italic.isChecked(), self.colour, self.align.currentText(),
                           self.before.value(), self.after.value(), self.leading.value(), self.caps.isChecked(),
                           self.indent.value())


class ExportDialog(QDialog):
    def __init__(self, parent, has_bleed: bool) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export PDF")
        f = QFormLayout(self)
        self.kind = QComboBox()
        self.kind.addItems(["For printing (bleed and crop marks)", "For screen and email"])
        if not has_bleed:
            self.kind.setCurrentIndex(1)
        self.pages = QLineEdit()
        self.pages.setPlaceholderText("All pages (or e.g. 1-3, 5)")
        f.addRow("PDF", self.kind)
        f.addRow("Pages", self.pages)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


# ---------------------------------------------------------------- main window
class LayoutWindow(QMainWindow):
    def __init__(self, path: str | None = None, template: str = "blank") -> None:
        super().__init__()
        self.lay = L.template(template)
        self.renderer = L.Renderer(self.lay)
        self.path: Path | None = None
        self.modified = False
        self.tool = "select"
        self.preview = False
        self.master_mode: str | None = None
        self.link_from: L.Item | None = None
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self.story_sid: str | None = None
        self.frame_items: dict[str, FrameItem] = {}
        self.page_items: list[PageItem] = []
        self.reflow_timer = QTimer(self)
        self.reflow_timer.setSingleShot(True)
        self.reflow_timer.setInterval(120)
        self.reflow_timer.timeout.connect(self.refresh_frames)
        self._building = False
        self.canvas = Canvas(self)
        self.setCentralWidget(self.canvas)
        self._build()
        self._style()
        self.resize(1440, 900)
        if path:
            self.open_file(path)
        else:
            self.rebuild()
            self.undo_stack = [self.lay.snapshot()]
            QTimer.singleShot(0, self.fit)

    # ---------------------------------------------------------------- UI
    def _build(self) -> None:
        mb = self.menuBar()
        fm = mb.addMenu("&File")
        self._act(fm, "New…", self.new_dialog, QKeySequence.New)
        self._act(fm, "Open…", self.open_dialog, QKeySequence.Open)
        self._act(fm, "Save", self.save, QKeySequence.Save)
        self._act(fm, "Save as…", self.save_as, QKeySequence.SaveAs)
        fm.addSeparator()
        self._act(fm, "Place picture…", lambda: self.place_picture(None), "Ctrl+D")
        self._act(fm, "Import text into story…", self.import_text)
        fm.addSeparator()
        self._act(fm, "Export PDF…", self.export_pdf, "Ctrl+E")
        self._act(fm, "Export pages as pictures…", self.export_png)
        fm.addSeparator()
        self._act(fm, "Close", self.close, QKeySequence.Close)
        em = mb.addMenu("&Edit")
        self._act(em, "Undo", self.undo, QKeySequence.Undo)
        self._act(em, "Redo", self.redo, QKeySequence.Redo)
        em.addSeparator()
        self._act(em, "Duplicate", self.duplicate, "Ctrl+J")
        self._act(em, "Delete", self.delete_selected, QKeySequence.Delete)
        self._act(em, "Bring to front", lambda: self.restack(True), "Ctrl+Shift+]")
        self._act(em, "Send to back", lambda: self.restack(False), "Ctrl+Shift+[")
        self._act(em, "Unlink text frame", self.unlink)
        lm = mb.addMenu("&Layout")
        self._act(lm, "Add page", self.add_page, "Ctrl+Shift+P")
        self._act(lm, "Delete page", self.delete_page)
        self._act(lm, "Flow text onto new pages", self.autoflow)
        lm.addSeparator()
        self._act(lm, "Edit master page", lambda: self.edit_master("A"))
        self._act(lm, "Back to pages", lambda: self.edit_master(None))
        self._act(lm, "Insert page number on master", self.insert_page_number)
        lm.addSeparator()
        self._act(lm, "Document setup…", self.setup, "Ctrl+Alt+P")
        vm = mb.addMenu("&View")
        self._act(vm, "Zoom in", lambda: self.canvas.set_zoom(self.canvas.zoom * 1.25), QKeySequence.ZoomIn)
        self._act(vm, "Zoom out", lambda: self.canvas.set_zoom(self.canvas.zoom / 1.25), QKeySequence.ZoomOut)
        self._act(vm, "Fit", self.fit, "Ctrl+0")
        self._act(vm, "Actual size", lambda: self.canvas.set_zoom(96 / 72), "Ctrl+1")
        self._act(vm, "Preview (hide guides and frames)", self.toggle_preview, "W")

        tb = QToolBar("Tools")
        tb.setObjectName("tools")
        tb.setOrientation(Qt.Vertical)
        tb.setMovable(False)
        group = QActionGroup(self)
        self.tool_actions = {}
        for key, icon, sc, tip in TOOLS:
            a = QAction(icon, self, checkable=True)
            a.setToolTip(tip)
            a.setShortcut(QKeySequence(sc))
            a.triggered.connect(lambda _=False, k=key: self.set_tool(k))
            group.addAction(a)
            tb.addAction(a)
            self.tool_actions[key] = a
        self.tool_actions["select"].setChecked(True)
        self.addToolBar(Qt.LeftToolBarArea, tb)

        # pages
        self.pages_list = QListWidget()
        self.pages_list.setIconSize(QSize(90, 120))
        self.pages_list.setViewMode(QListWidget.IconMode)
        self.pages_list.setFlow(QListWidget.LeftToRight)
        self.pages_list.setWrapping(True)
        self.pages_list.setResizeMode(QListWidget.Adjust)
        self.pages_list.setMovement(QListWidget.Static)
        self.pages_list.itemClicked.connect(lambda it: self.go_to_page(it.data(Qt.UserRole)))
        pw = QWidget()
        pv = QVBoxLayout(pw)
        pv.setContentsMargins(4, 4, 4, 4)
        self.master_btn = QPushButton("Master page A")
        self.master_btn.setCheckable(True)
        self.master_btn.toggled.connect(lambda on: self.edit_master("A" if on else None))
        pv.addWidget(self.master_btn)
        pv.addWidget(self.pages_list, 1)
        row = QHBoxLayout()
        for text, tip, fn in (("+", "Add page", self.add_page), ("−", "Delete page", self.delete_page),
                              ("◀", "Move page earlier", lambda: self.move_page(-1)),
                              ("▶", "Move page later", lambda: self.move_page(1))):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda *_, f=fn: f())
            row.addWidget(b)
        pv.addLayout(row)
        self.master_for_page = QComboBox()
        self.master_for_page.addItems(["A", "None"])
        self.master_for_page.activated.connect(self.set_page_master)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Master:"))
        r2.addWidget(self.master_for_page, 1)
        pv.addLayout(r2)
        self._dock("Pages", pw, Qt.RightDockWidgetArea)

        # properties
        props = QWidget()
        self.props = QFormLayout(props)
        self.p_fields = {}

        def dspin(key, lo=-5000, hi=5000, suffix=" mm", dec=1, step=1.0):
            s = QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setSuffix(suffix)
            s.setSingleStep(step)
            s.setKeyboardTracking(False)
            s.valueChanged.connect(lambda v, k=key: self.prop_changed(k, v))
            self.p_fields[key] = s
            return s
        for key, label in (("x", "X"), ("y", "Y"), ("w", "Width"), ("h", "Height")):
            self.props.addRow(label, dspin(key, 0 if key in "wh" else -5000))
        self.props.addRow("Rotation", dspin("rotation", -360, 360, "°", 1, 5))
        cols = QSpinBox()
        cols.setRange(1, 12)
        cols.valueChanged.connect(lambda v: self.prop_changed("columns", v))
        self.p_fields["columns"] = cols
        self.props.addRow("Columns", cols)
        self.props.addRow("Column gap", dspin("gutter", 0, 200))
        self.props.addRow("Inset", dspin("inset", 0, 200))
        fit = QComboBox()
        fit.addItems(["fill", "fit", "stretch"])
        fit.activated.connect(lambda i: self.prop_changed("fit", fit.itemText(i)))
        self.p_fields["fit"] = fit
        self.props.addRow("Picture", fit)
        for key, label in (("fill", "Fill"), ("stroke", "Outline")):
            b = QPushButton("None")
            b.clicked.connect(lambda _=False, k=key: self.pick_colour(k))
            self.p_fields[key] = b
            self.props.addRow(label, b)
        self.props.addRow("Outline width", dspin("stroke_w", 0, 50, " pt", 2, 0.25))
        self.props.addRow("Corner radius", dspin("radius", 0, 500))
        self.props.addRow("Opacity", dspin("opacity", 0, 100, " %", 0, 5))
        self.no_sel = QLabel("Select a frame to change it.")
        self.props.addRow(self.no_sel)
        self._dock("Properties", props, Qt.RightDockWidgetArea)

        # story editor and styles
        sw = QWidget()
        sv = QVBoxLayout(sw)
        sv.setContentsMargins(4, 4, 4, 4)
        self.style_box = QComboBox()
        self.style_box.activated.connect(lambda i: self.apply_style(self.style_box.itemText(i)))
        srow = QHBoxLayout()
        srow.addWidget(QLabel("Paragraph style"))
        srow.addWidget(self.style_box, 1)
        for text, tip, fn in (("✎", "Edit this style (updates every paragraph that uses it)", self.edit_style),
                              ("+", "New style from these settings", self.new_style)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFixedWidth(30)
            b.clicked.connect(lambda *_, f=fn: f())
            srow.addWidget(b)
        sv.addLayout(srow)
        self.editor = QTextEdit()
        self.editor.setAcceptRichText(True)
        for keys, fn in (("Ctrl+B", self._toggle_bold), ("Ctrl+I", self._toggle_italic)):
            a = QAction(self.editor)
            a.setShortcut(QKeySequence(keys))
            a.setShortcutContext(Qt.WidgetShortcut)
            a.triggered.connect(fn)
            self.editor.addAction(a)
        self.editor.setPlaceholderText("Double-click a text frame to write its story here. "
                                       "Text flows through linked frames.")
        self.editor.cursorPositionChanged.connect(self.sync_style_box)
        sv.addWidget(self.editor, 1)
        self.story_info = QLabel("")
        sv.addWidget(self.story_info)
        self.story_dock = self._dock("Story", sw, Qt.BottomDockWidgetArea)
        self.refresh_styles()

        sb = self.statusBar()
        self.pos_lab = QLabel()
        sb.addPermanentWidget(self.pos_lab)

    def _dock(self, title: str, w: QWidget, area) -> QDockWidget:
        d = QDockWidget(title, self)
        d.setObjectName(title)
        d.setWidget(w)
        d.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.addDockWidget(area, d)
        return d

    def _act(self, menu, text, fn, key=None) -> QAction:
        a = menu.addAction(text)
        a.triggered.connect(lambda *_: fn())
        if key:
            a.setShortcut(QKeySequence(key))
        return a

    def _style(self) -> None:
        self.setStyleSheet(f"""
            QMainWindow, QDockWidget, QWidget {{ background: #2b2b2b; color: #e6e6e6; }}
            QMenuBar {{ background: #232323; }} QMenuBar::item:selected {{ background: {ACCENT}; }}
            QMenu {{ background: #2f2f2f; border: 1px solid #444; }} QMenu::item:selected {{ background: {ACCENT}; }}
            QToolBar {{ background: #262626; border: none; padding: 4px; spacing: 2px; }}
            QToolBar#tools QToolButton {{ font-size: 17px; min-width: 34px; min-height: 32px; border-radius: 5px; }}
            QToolButton:checked {{ background: {ACCENT}; color: white; }}
            QToolButton:hover {{ background: #444; }}
            QDockWidget::title {{ background: #232323; padding: 5px; }}
            QListWidget {{ background: #333; border: 1px solid #444; }}
            QListWidget::item:selected {{ background: #5a4038; }}
            QTextEdit {{ background: #fdfdfd; color: #1a1a1a; border: 1px solid #444; }}
            QSpinBox, QDoubleSpinBox, QComboBox, QLineEdit, QFontComboBox {{ background: #3a3a3a; border: 1px solid #555; padding: 2px; }}
            QPushButton {{ background: #3f3f3f; border: 1px solid #555; padding: 4px 8px; border-radius: 4px; }}
            QPushButton:checked {{ background: {ACCENT}; color: white; }}
            QStatusBar {{ background: #232323; }}
        """)

    # ---------------------------------------------------------------- scene
    def rebuild(self) -> None:
        """Recreate the canvas from the model (pages laid out as spreads, top to bottom)."""
        self._building = True
        sel_ids = {f.item.id for f in self.frame_items.values() if f.scene() and f.isSelected()}
        sc = self.canvas.scene()
        sc.clear()
        self.frame_items = {}
        self.page_items = []
        self.renderer.invalidate()
        lay = self.lay
        if self.master_mode:
            page = PageItem(self, 0, self.master_mode)
            sc.addItem(page)
            self.page_items.append(page)
            for it in lay.masters.get(self.master_mode, []):
                fi = FrameItem(self, it, 0, page)
                self.frame_items[it.id] = fi
            sc.setSceneRect(QRectF(-GAP, -GAP, lay.width + 2 * GAP, lay.height + 2 * GAP))
            label = sc.addText(f"Master page {self.master_mode}: everything here shows on every page that uses it")
            label.setDefaultTextColor(QColor("#dddddd"))
            label.setPos(0, -28)
        else:
            y = 0.0
            spreads: list[list[int]] = []
            if lay.facing:
                spreads.append([0])
                i = 1
                while i < len(lay.pages):
                    spreads.append([i, i + 1] if i + 1 < len(lay.pages) else [i])
                    i += 2
            else:
                spreads = [[i] for i in range(len(lay.pages))]
            for sp in spreads:
                x = lay.width if (lay.facing and sp[0] % 2 == 0) else 0.0
                for idx in sp:
                    page = PageItem(self, idx)
                    page.setPos(x, y)
                    sc.addItem(page)
                    self.page_items.append(page)
                    shadow = sc.addRect(QRectF(x + 3, y + 4, lay.width, lay.height), Qt.NoPen, QColor(0, 0, 0, 90))
                    shadow.setZValue(-2)
                    num = sc.addText(str(idx + 1))
                    num.setDefaultTextColor(QColor("#bbbbbb"))
                    num.setPos(x + lay.width / 2 - 6, y + lay.height + 4)
                    for it in lay.pages[idx].items:
                        self.frame_items[it.id] = FrameItem(self, it, idx, page)
                    x += lay.width
                y += lay.height + GAP
            self.page_items.sort(key=lambda p: p.idx)
            for pg in self.page_items:
                pg.setFlag(QGraphicsItem.ItemClipsChildrenToShape, self.preview)
            w = lay.width * (2 if lay.facing else 1)
            sc.setSceneRect(QRectF(-GAP, -GAP, w + 2 * GAP, y + GAP))
        for fid in sel_ids:
            if fid in self.frame_items:
                self.frame_items[fid].setSelected(True)
        self._building = False
        self.refresh_pages()
        self.selection_changed()
        self.update_status()

    def refresh_frames(self) -> None:
        self.renderer.invalidate()
        for f in self.frame_items.values():
            f.update()
        for p in self.page_items:
            p.update()
        self.update_story_info()

    def reflow(self, item: L.Item | None = None, live: bool = False) -> None:
        if item is not None and item.kind == "text":
            self.renderer.invalidate(item.story)
        else:
            self.renderer.invalidate()
        if live:
            for f in self.frame_items.values():
                f.update()
        else:
            self.reflow_timer.start()

    def refresh_pages(self) -> None:
        cur = self.pages_list.currentRow()
        self.pages_list.clear()
        for i in range(len(self.lay.pages)):
            img = self.renderer.page_image(i, 120 * 72 / max(self.lay.width, self.lay.height))
            it = QListWidgetItem(QIcon(QPixmap.fromImage(img)), f"{i + 1}  ({self.lay.pages[i].master})")
            it.setData(Qt.UserRole, i)
            self.pages_list.addItem(it)
        if 0 <= cur < self.pages_list.count():
            self.pages_list.setCurrentRow(cur)

    def update_status(self) -> None:
        name = self.path.name if self.path else "Untitled"
        self.setWindowTitle(f"{name}{' *' if self.modified else ''} - {APP}")
        self.pos_lab.setText(f"  {len(self.lay.pages)} page{'s' if len(self.lay.pages) != 1 else ''}  ·  "
                             f"{L.to_mm(self.lay.width):.0f} × {L.to_mm(self.lay.height):.0f} mm  ·  "
                             f"{round(self.canvas.zoom * 100)} %  ")

    def fit(self) -> None:
        r = self.canvas.scene().sceneRect()
        if r.width() <= 0:
            return
        z = min((self.canvas.viewport().width() - 30) / r.width(),
                (self.canvas.viewport().height() - 30) / min(r.height(), self.lay.height + 2 * GAP))
        self.canvas.set_zoom(z)
        self.canvas.centerOn(r.center().x(), r.top() + self.lay.height / 2)

    def toggle_preview(self) -> None:
        self.preview = not self.preview
        for pg in self.page_items:
            pg.setFlag(QGraphicsItem.ItemClipsChildrenToShape, self.preview)
        for f in self.frame_items.values():
            for h in f.handles:
                h.setVisible(f.isSelected() and not self.preview)
        self.refresh_frames()

    def go_to_page(self, idx: int) -> None:
        if self.master_mode:
            self.edit_master(None)
        if 0 <= idx < len(self.page_items):
            p = self.page_items[idx]
            self.canvas.centerOn(p.mapToScene(p.rect().center()))
            self.master_for_page.setCurrentText(self.lay.pages[idx].master)

    def current_page(self) -> int:
        row = self.pages_list.currentRow()
        if row >= 0:
            return row
        c = self.canvas.mapToScene(self.canvas.viewport().rect().center())
        best = min(self.page_items, key=lambda p: (p.mapToScene(p.rect().center()) - c).manhattanLength(), default=None)
        return best.idx if best else 0

    # ---------------------------------------------------------------- tools and selection
    def set_tool(self, key: str) -> None:
        self.tool = key
        self.tool_actions[key].setChecked(True)
        self.link_from = None
        self.canvas.setDragMode(QGraphicsView.RubberBandDrag if key == "select" else QGraphicsView.NoDrag)
        self.canvas.viewport().setCursor(Qt.ArrowCursor if key in ("select", "link") else Qt.CrossCursor)
        tips = {"link": "Click the text frame the story starts in, then the frame it should continue in."}
        self.statusBar().showMessage(tips.get(key, ""), 6000)

    def selected(self) -> list[L.Item]:
        return [f.item for f in self.frame_items.values() if f.scene() and f.isSelected()]

    def selection_changed(self) -> None:
        if self._building:
            return
        sel = self.selected()
        it = sel[0] if len(sel) == 1 else None
        self.no_sel.setVisible(it is None)
        for k, w in self.p_fields.items():
            w.blockSignals(True)
            w.setEnabled(it is not None)
        if it:
            for k in ("x", "y", "w", "h", "gutter", "inset", "radius"):
                self.p_fields[k].setValue(L.to_mm(getattr(it, k)))
            self.p_fields["rotation"].setValue(it.rotation)
            self.p_fields["stroke_w"].setValue(it.stroke_w)
            self.p_fields["opacity"].setValue(it.opacity * 100)
            self.p_fields["columns"].setValue(it.columns)
            self.p_fields["columns"].setEnabled(it.kind == "text")
            self.p_fields["gutter"].setEnabled(it.kind == "text")
            self.p_fields["inset"].setEnabled(it.kind == "text")
            self.p_fields["fit"].setEnabled(it.kind == "image")
            self.p_fields["fit"].setCurrentText(it.fit)
            for k in ("fill", "stroke"):
                c = getattr(it, k)
                self.p_fields[k].setText(c or "None")
                ink = "#000000" if c and QColor(c).lightness() > 140 else "#ffffff"
                self.p_fields[k].setStyleSheet(f"background:{c}; color:{ink};" if c else "")
            if it.kind == "text" and it.story:
                self.edit_story(it, focus=False)
        for w in self.p_fields.values():
            w.blockSignals(False)

    def prop_changed(self, key: str, value) -> None:
        sel = self.selected()
        if len(sel) != 1:
            return
        it = sel[0]
        if key in ("x", "y", "w", "h", "gutter", "inset", "radius"):
            value = L.mm(value)
            if key in ("w", "h"):
                value = max(2.0, value)
        elif key == "opacity":
            value = value / 100
        setattr(it, key, value)
        if it.id in self.frame_items:
            self.frame_items[it.id].sync()
        self.reflow(it)
        self.changed(key)

    def pick_colour(self, key: str) -> None:
        sel = self.selected()
        if len(sel) != 1:
            return
        it = sel[0]
        old = getattr(it, key)
        dlg = QColorDialog(QColor(old or "#ffffff"), self)
        dlg.setOption(QColorDialog.ShowAlphaChannel, False)
        none = dlg.findChild(QDialogButtonBox)
        clear = none.addButton("No colour", QDialogButtonBox.ResetRole) if none else None
        cleared = []
        if clear:
            clear.clicked.connect(lambda: (cleared.append(1), dlg.accept()))
        if dlg.exec():
            setattr(it, key, "" if cleared else dlg.currentColor().name())
            self.frame_items[it.id].update()
            self.selection_changed()
            self.changed(key)

    def snap(self, fi: FrameItem, pos: QPointF) -> QPointF:
        lay = self.lay
        idx = fi.page_idx if not self.master_mode else 0
        xs = [0.0, lay.width] + [x for c in lay.column_guides(idx) for x in (c.left(), c.right())]
        ys = [0.0, lay.height, lay.margin_rect(idx).top(), lay.margin_rect(idx).bottom()]
        w, h = fi.item.w, fi.item.h
        x, y = pos.x(), pos.y()
        for gx in xs:
            if abs(x - gx) < SNAP:
                x = gx
            elif abs(x + w - gx) < SNAP:
                x = gx - w
        for gy in ys:
            if abs(y - gy) < SNAP:
                y = gy
            elif abs(y + h - gy) < SNAP:
                y = gy - h
        return QPointF(x, y)

    # ---------------------------------------------------------------- creating and editing
    def target_list(self, page: PageItem) -> list:
        return self.lay.masters[self.master_mode] if self.master_mode else self.lay.pages[page.idx].items

    def create(self, tool: str, page: PageItem, r: QRectF) -> None:
        kind = {"text": "text", "image": "image", "rect": "rect", "ellipse": "ellipse", "line": "line"}[tool]
        it = L.Item(kind, r.x(), r.y(), r.width(), r.height())
        if kind in ("rect", "ellipse"):
            it.fill = "#cfd8dc"
        if kind == "line":
            it.stroke, it.stroke_w = "#1a1a1a", 1.0
        if kind == "text":
            it.story = self.lay.new_story("", "Body").id
        self.target_list(page).append(it)
        fi = FrameItem(self, it, page.idx, page)
        self.frame_items[it.id] = fi
        self.canvas.scene().clearSelection()
        fi.setSelected(True)
        self.set_tool("select")
        self.changed("Add frame")
        if kind == "text":
            self.edit_story(it)
        elif kind == "image":
            self.place_picture(it)

    def edit_story(self, it: L.Item, focus: bool = True) -> None:
        sid = it.story
        if not sid:
            return
        if self.story_sid != sid:
            if self.story_sid:
                try:
                    self.lay.story_doc(self.story_sid).contentsChanged.disconnect(self.story_changed)
                except (RuntimeError, TypeError):
                    pass
            self.story_sid = sid
            doc = self.lay.story_doc(sid)
            self.editor.setDocument(doc)
            doc.contentsChanged.connect(self.story_changed)
        self.update_story_info()
        if focus:
            self.story_dock.raise_()
            self.editor.setFocus()
            if not self.editor.toPlainText():
                apply_cur = self.editor.textCursor()
                L.apply_style(apply_cur, self.lay.styles["Body"])

    def _toggle_bold(self) -> None:
        f = self.editor.currentCharFormat()
        self.editor.setFontWeight(QFont.Normal if f.fontWeight() > QFont.Normal else QFont.Bold)

    def _toggle_italic(self) -> None:
        self.editor.setFontItalic(not self.editor.fontItalic())

    def story_changed(self) -> None:
        if self.story_sid:
            self.renderer.invalidate(self.story_sid)
            self.modified = True
            self.reflow_timer.start()

    def update_story_info(self) -> None:
        sid = self.story_sid
        if not sid or sid not in self.lay.stories:
            self.story_info.setText("")
            return
        frames = self.lay.frames_of(sid)
        words = len(self.lay.story_doc(sid).toPlainText().split())
        over = self.renderer.overset(sid)
        self.story_info.setText(f"{words} words · {len(frames)} frame{'s' if len(frames) != 1 else ''}"
                                + ("  ·  ⚠ More text than fits: make a frame bigger, link another frame, or "
                                   "Layout > Flow text onto new pages" if over else ""))
        self.story_info.setStyleSheet("color:#ff8a65;" if over else "color:#aaa;")

    def link_click(self, it: L.Item) -> None:
        if self.link_from is None:
            self.link_from = it
            self.statusBar().showMessage("Now click the frame the text should continue in.", 8000)
            return
        try:
            self.lay.link(self.link_from, it)
        except L.LayoutError as e:
            QMessageBox.information(self, APP, str(e))
            return
        self.link_from = None
        self.set_tool("select")
        self.renderer.invalidate()
        self.changed("Link frames")
        self.refresh_frames()

    def unlink(self) -> None:
        for it in self.selected():
            if it.kind == "text":
                self.lay.unlink(it)
        self.changed("Unlink")
        self.refresh_frames()

    def place_picture(self, it: L.Item | None) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Place picture", str(Path.home() / "Pictures"),
                                              "Pictures (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.gif)")
        if not path:
            return
        try:
            name = self.lay.add_media(path)
        except (L.LayoutError, OSError) as e:
            QMessageBox.warning(self, APP, str(e))
            return
        if it is None:
            sel = [s for s in self.selected() if s.kind == "image"]
            if sel:
                it = sel[0]
            else:
                idx = self.current_page()
                img = self.lay.image(name)
                m = self.lay.margin_rect(idx)
                w = m.width() / 2
                h = w * img.height() / max(1, img.width())
                it = L.Item("image", m.x(), m.y(), w, h)
                self.lay.pages[idx].items.append(it)
        it.image = name
        self.changed("Place picture")
        self.rebuild()

    def import_text(self) -> None:
        sel = [s for s in self.selected() if s.kind == "text"]
        if not sel:
            QMessageBox.information(self, APP, "Select a text frame first.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import text", str(Path.home() / "Documents"),
                                              "Text (*.txt *.md *.html *.htm *.mydoc)")
        if path:
            L.import_text_file(self.lay, sel[0].story, path)
            self.renderer.invalidate(sel[0].story)
            self.changed("Import text")
            self.refresh_frames()

    def delete_selected(self) -> None:
        if self.editor.hasFocus():
            self.editor.textCursor().deleteChar()
            return
        sel = self.selected()
        if not sel:
            return
        for it in sel:
            for lst in [p.items for p in self.lay.pages] + list(self.lay.masters.values()):
                if it in lst:
                    lst.remove(it)
        self.changed("Delete")
        self.rebuild()

    def duplicate(self) -> None:
        import dataclasses
        new = []
        for it in self.selected():
            for lst in [p.items for p in self.lay.pages] + list(self.lay.masters.values()):
                if it in lst:
                    c = dataclasses.replace(it, id=L.new_id(), x=it.x + 10, y=it.y + 10)
                    if c.kind == "text":
                        c.story = self.lay.new_story("").id
                        L.QTextCursor(self.lay.story_doc(c.story)).insertFragment(
                            L._fragment(self.lay.story_doc(it.story)))
                    lst.append(c)
                    new.append(c.id)
        if new:
            self.changed("Duplicate")
            self.rebuild()
            self.canvas.scene().clearSelection()
            for i in new:
                self.frame_items[i].setSelected(True)

    def restack(self, front: bool) -> None:
        for it in self.selected():
            for lst in [p.items for p in self.lay.pages] + list(self.lay.masters.values()):
                if it in lst:
                    lst.remove(it)
                    lst.append(it) if front else lst.insert(0, it)
        self.changed("Arrange")
        self.rebuild()

    # ---------------------------------------------------------------- styles
    def refresh_styles(self) -> None:
        self.style_box.blockSignals(True)
        self.style_box.clear()
        self.style_box.addItems(list(self.lay.styles))
        self.style_box.blockSignals(False)

    def sync_style_box(self) -> None:
        name = self.editor.textCursor().blockFormat().property(L.STYLE_PROP)
        if name:
            self.style_box.blockSignals(True)
            self.style_box.setCurrentText(name)
            self.style_box.blockSignals(False)

    def apply_style(self, name: str) -> None:
        st = self.lay.styles.get(name)
        if st and self.story_sid:
            L.apply_style(self.editor.textCursor(), st)
            self.editor.setFocus()

    def edit_style(self) -> None:
        name = self.style_box.currentText()
        st = self.lay.styles.get(name)
        if not st:
            return
        dlg = StyleDialog(self, st)
        if dlg.exec():
            new = dlg.result_style()
            self.lay.styles[name] = new
            n = sum(L.restyle(self.lay.story_doc(sid), new) for sid in list(self.lay.stories))
            self.statusBar().showMessage(f"Updated {n} paragraph{'s' if n != 1 else ''}", 5000)
            self.changed("Edit style")
            self.refresh_frames()

    def new_style(self) -> None:
        base = self.lay.styles.get(self.style_box.currentText()) or self.lay.styles["Body"]
        import dataclasses
        dlg = StyleDialog(self, dataclasses.replace(base, name=f"{base.name} copy"), new=True)
        if dlg.exec():
            st = dlg.result_style()
            self.lay.styles[st.name] = st
            self.refresh_styles()
            self.style_box.setCurrentText(st.name)
            self.changed("New style")

    # ---------------------------------------------------------------- pages and masters
    def add_page(self) -> None:
        idx = self.lay.add_page(self.current_page())
        self.changed("Add page")
        self.rebuild()
        self.pages_list.setCurrentRow(idx)
        self.go_to_page(idx)

    def delete_page(self) -> None:
        idx = self.current_page()
        if self.lay.pages[idx].items and QMessageBox.question(
                self, APP, f"Delete page {idx + 1} and everything on it?") != QMessageBox.Yes:
            return
        try:
            self.lay.remove_page(idx)
        except L.LayoutError as e:
            QMessageBox.information(self, APP, str(e))
            return
        self.changed("Delete page")
        self.rebuild()

    def move_page(self, d: int) -> None:
        i = self.current_page()
        j = i + d
        if 0 <= j < len(self.lay.pages):
            self.lay.pages[i], self.lay.pages[j] = self.lay.pages[j], self.lay.pages[i]
            self.changed("Move page")
            self.rebuild()
            self.pages_list.setCurrentRow(j)

    def set_page_master(self, i: int) -> None:
        idx = self.current_page()
        self.lay.pages[idx].master = self.master_for_page.itemText(i)
        self.changed("Master")
        self.rebuild()

    def edit_master(self, name: str | None) -> None:
        self.master_mode = name
        self.master_btn.blockSignals(True)
        self.master_btn.setChecked(bool(name))
        self.master_btn.blockSignals(False)
        self.rebuild()
        self.fit()

    def insert_page_number(self) -> None:
        if not self.master_mode:
            self.edit_master("A")
        m = self.lay.margin_rect(0)
        st = self.lay.new_story(L.TOKEN_PAGE, "Footer")
        it = L.Item("text", m.x(), self.lay.height - self.lay.margins[2] + L.mm(5), m.width(), L.mm(6), story=st.id)
        self.lay.masters[self.master_mode].append(it)
        self.changed("Page number")
        self.rebuild()

    def autoflow(self) -> None:
        sel = [s for s in self.selected() if s.kind == "text"] or \
              [it for _, it in self.lay.all_items() if it.kind == "text" and self.renderer.overset(it.story)]
        if not sel:
            QMessageBox.information(self, APP, "All the text already fits.")
            return
        sid = sel[0].story
        added = 0
        while self.renderer.overset(sid) and added < 200:
            idx = self.lay.add_page()
            m = self.lay.margin_rect(idx)
            last = self.lay.frames_of(sid)[-1][1]
            it = L.Item("text", m.x(), m.y(), m.width(), m.height(), story=sid, columns=self.lay.columns,
                        gutter=self.lay.gutter)
            self.lay.pages[idx].items.append(it)
            self.lay.link(last, it)
            self.renderer.invalidate(sid)
            added += 1
        self.changed("Flow text")
        self.rebuild()
        self.statusBar().showMessage(f"Added {added} page{'s' if added != 1 else ''}", 5000)

    def setup(self) -> None:
        dlg = SetupDialog(self, self.lay)
        if dlg.exec():
            dlg.apply(self.lay)
            self.changed("Document setup")
            self.rebuild()
            self.fit()

    # ---------------------------------------------------------------- undo
    def changed(self, what: str = "") -> None:
        self.modified = True
        self.undo_stack.append(self.lay.snapshot())
        del self.undo_stack[:-60]
        self.redo_stack.clear()
        self.update_status()
        QTimer.singleShot(0, self.refresh_pages)

    def undo(self) -> None:
        if self.editor.hasFocus():
            self.editor.undo()
            return
        if len(self.undo_stack) > 1:
            self.redo_stack.append(self.undo_stack.pop())
            self._restore(self.undo_stack[-1])

    def redo(self) -> None:
        if self.editor.hasFocus():
            self.editor.redo()
            return
        if self.redo_stack:
            snap = self.redo_stack.pop()
            self.undo_stack.append(snap)
            self._restore(snap)

    def _blank_doc(self):
        """A parked document for the story editor while no story is open (owned by the window)."""
        from PySide6.QtGui import QTextDocument
        doc = QTextDocument(self)
        self._parked = doc
        return doc

    def _restore(self, snap: dict) -> None:
        self.story_sid = None
        self.editor.setDocument(self._blank_doc())
        self.lay.restore(snap)
        self.renderer = L.Renderer(self.lay)
        self.refresh_styles()
        self.rebuild()
        self.modified = True
        self.update_status()

    # ---------------------------------------------------------------- files
    def ok_to_leave(self) -> bool:
        if not self.modified:
            return True
        r = QMessageBox.question(self, APP, "Save changes first?", QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def new_dialog(self) -> None:
        if not self.ok_to_leave():
            return
        dlg = TemplateDialog(self)
        if dlg.exec():
            self.load_layout(L.template(dlg.choice), None)

    def load_layout(self, lay: L.Layout, path: Path | None) -> None:
        self.lay = lay
        self.renderer = L.Renderer(lay)
        self.path = path
        self.story_sid = None
        self.editor.setDocument(self._blank_doc())
        self.master_mode = None
        self.refresh_styles()
        self.rebuild()
        self.undo_stack = [lay.snapshot()]
        self.redo_stack = []
        self.modified = False
        self.update_status()
        QTimer.singleShot(0, self.fit)

    def open_dialog(self) -> None:
        if not self.ok_to_leave():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open", str(Path.home() / "Documents"), "Future Layout (*.mylayout)")
        if path:
            self.open_file(path)

    def open_file(self, path: str | Path) -> bool:
        try:
            lay = L.Layout.load(path)
        except L.LayoutError as e:
            QMessageBox.warning(self, APP, str(e))
            return False
        self.load_layout(lay, Path(path))
        return True

    def save(self) -> bool:
        if not self.path:
            return self.save_as()
        return self.write(self.path)

    def save_as(self) -> bool:
        start = str(self.path or Path.home() / "Documents" / "Untitled.mylayout")
        path, _ = QFileDialog.getSaveFileName(self, "Save", start, "Future Layout (*.mylayout)")
        if not path:
            return False
        if not path.endswith(".mylayout"):
            path += ".mylayout"
        return self.write(Path(path))

    def write(self, path: Path) -> bool:
        try:
            self.lay.save(path)
        except OSError as e:
            QMessageBox.warning(self, APP, f"Couldn't save: {e}")
            return False
        self.path = path
        self.modified = False
        self.update_status()
        self.statusBar().showMessage(f"Saved {path.name}", 4000)
        return True

    def export_pdf(self, path: str | None = None, printing: bool | None = None) -> bool:
        pages = None
        if path is None:
            dlg = ExportDialog(self, self.lay.bleed > 0)
            if not dlg.exec():
                return False
            printing = dlg.kind.currentIndex() == 0
            if dlg.pages.text().strip():
                try:
                    from .pdfcore import PdfError, parse_ranges
                    pages = parse_ranges(dlg.pages.text(), len(self.lay.pages))
                except PdfError as e:
                    QMessageBox.warning(self, APP, str(e))
                    return False
            start = str((self.path or Path.home() / "Documents" / "Untitled").with_suffix(".pdf"))
            path, _ = QFileDialog.getSaveFileName(self, "Export PDF", start, "PDF (*.pdf)")
            if not path:
                return False
        try:
            self.renderer.export_pdf(path, bleed=bool(printing), marks=bool(printing), pages=pages)
        except L.LayoutError as e:
            QMessageBox.warning(self, APP, str(e))
            return False
        self.statusBar().showMessage(f"Exported {Path(path).name}", 5000)
        return True

    def export_png(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Folder for the pictures", str(Path.home() / "Pictures"))
        if not folder:
            return
        stem = self.path.stem if self.path else "page"
        for i in range(len(self.lay.pages)):
            self.renderer.page_image(i, 200).save(str(Path(folder) / f"{stem}-{i + 1}.png"))
        self.statusBar().showMessage(f"Saved {len(self.lay.pages)} pictures", 5000)

    def closeEvent(self, e) -> None:
        if self.ok_to_leave():
            e.accept()
        else:
            e.ignore()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    _look.apply(app, ACCENT, dark=True)
    app.setApplicationName(APP)
    app.setOrganizationName("Future OS")
    app.setDesktopFileName("future-layout")
    files = [a for a in argv[1:] if not a.startswith("-")]
    if files:
        w = LayoutWindow(files[0])
    else:
        w = LayoutWindow(template="flyer")
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
