"""Future Photo: the Future Studio photo and picture editor."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from . import look as _look
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QActionGroup, QBrush, QColor, QFont, QIcon, QImage, QKeySequence, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDockWidget, QFileDialog, QFontComboBox, QFormLayout, QHBoxLayout, QInputDialog,
                               QLabel, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
                               QSlider, QSpinBox, QToolBar, QToolButton, QVBoxLayout, QWidget)

from . import filters as F
from . import smart as SM
from .doc import (BLEND_MODES, FMT, Photo, PhotoError, blank, combine, ellipse_path, invert_mask, poly_path,
                  rect_path)

STROKE_TOOLS = ("brush", "eraser", "clone", "quick", "heal", "healbrush")

APP = "Future Photo"
ACCENT = "#f26b3a"
OPEN_FILTER = ("Pictures (*.myphoto *.ora *.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff *.svg);;"
               "Future Photo (*.myphoto);;OpenRaster (*.ora);;All files (*)")
SAVE_FILTER = "Future Photo picture with layers (*.myphoto);;OpenRaster for GIMP and Krita (*.ora)"
EXPORT_FILTER = "PNG (*.png);;JPEG (*.jpg);;WebP (*.webp);;BMP (*.bmp);;TIFF (*.tif)"

TOOLS = [  # key, label, shortcut, tip
    ("move", "✥", "V", "Move layer (V)"),
    ("rect", "⬚", "M", "Rectangle select (M). Shift adds, Alt takes away"),
    ("ellipse", "◌", "Shift+M", "Ellipse select (Shift+M)"),
    ("lasso", "➰", "L", "Lasso select (L): drag around an area"),
    ("wand", "✨", "W", "Magic wand (W): select similar colours"),
    ("quick", "⊛", "Shift+W", "Quick selection (Shift+W): paint over something to select it; edges are found for "
                              "you. Alt paints to take away"),
    ("crop", "⛶", "C", "Crop (C): drag, then press Enter"),
    ("brush", "🖌", "B", "Brush (B)"),
    ("eraser", "⌫", "E", "Eraser (E)"),
    ("clone", "⎘", "S", "Clone stamp (S): Alt+click the source, then paint"),
    ("heal", "✚", "J", "Spot healing brush (J): paint over spots, scratches or wires to remove them"),
    ("healbrush", "⊕", "Shift+J", "Healing brush (Shift+J): Alt+click the source, then paint; the copy takes on the "
                                  "colour and light where you paint"),
    ("fill", "🪣", "G", "Paint bucket (G)"),
    ("gradient", "▤", "Shift+G", "Gradient (Shift+G): drag from start to end"),
    ("text", "T", "T", "Text (T): click where the text should go"),
    ("shape", "▭", "U", "Rectangle shape (U), filled with the foreground colour"),
    ("picker", "💧", "I", "Eyedropper (I): Alt picks the background colour"),
    ("hand", "✋", "H", "Hand (H, or hold Space): move around"),
    ("zoom", "🔍", "Z", "Zoom (Z): click to zoom in, Alt+click to zoom out"),
]


def checker() -> QBrush:
    pm = QPixmap(16, 16)
    pm.fill(QColor("#ffffff"))
    p = QPainter(pm)
    p.fillRect(0, 0, 8, 8, QColor("#d9d9d9"))
    p.fillRect(8, 8, 8, 8, QColor("#d9d9d9"))
    p.end()
    return QBrush(pm)


# ---------------------------------------------------------------------------
# Canvas
# ---------------------------------------------------------------------------
class Canvas(QWidget):
    picked = Signal()

    def __init__(self, win: "PhotoWindow") -> None:
        super().__init__()
        self.win = win
        self.zoom = 1.0
        self.offset = QPointF(0, 0)
        self.cache: QImage | None = None
        self.preview: QImage | None = None      # adjustment preview of the whole picture
        self.drag: dict | None = None
        self.space = False
        self.ants = 0
        self.crop_rect: QRectF | None = None
        self.clone_src: QPointF | None = None
        self.clone_off: QPointF | None = None
        self.lasso: list[QPointF] = []
        self.cursor_pos: QPointF | None = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(300, 200)
        self._ants_timer = QTimer(self, interval=150, timeout=self._march)
        self._ants_timer.start()
        self.bg = checker()

    @property
    def doc(self) -> Photo:
        return self.win.doc

    def _march(self) -> None:
        if self.doc.selection is not None or self.drag or self.crop_rect:
            self.ants = (self.ants + 1) % 8
            self.update()

    # ---- coordinates ----------------------------------------------------
    def to_img(self, p) -> QPointF:
        return (QPointF(p) - self.offset) / self.zoom

    def to_view(self, p: QPointF) -> QPointF:
        return p * self.zoom + self.offset

    def fit(self) -> None:
        if self.width() < 10:
            return
        z = min((self.width() - 40) / self.doc.width, (self.height() - 40) / self.doc.height, 1.0)
        self.set_zoom(max(0.01, z))

    def set_zoom(self, z: float, anchor: QPointF | None = None) -> None:
        z = max(0.02, min(32.0, z))
        if anchor is None:
            self.zoom = z
            self.offset = QPointF((self.width() - self.doc.width * z) / 2, (self.height() - self.doc.height * z) / 2)
        else:
            ip = self.to_img(anchor)
            self.zoom = z
            self.offset = anchor - ip * z
        self.win.update_status()
        self.update()

    def invalidate(self) -> None:
        self.cache = None
        self.update()

    # ---- painting --------------------------------------------------------
    def image(self) -> QImage:
        if self.preview is not None:
            return self.preview
        d = self.drag
        if d and d.get("buffer") is not None and d.get("on_mask"):
            L = self.doc.layer
            saved = L.mask
            L.mask = self.win.mask_with_stroke(d)
            try:
                return self.doc.composite()
            finally:
                L.mask = saved
        if d and d.get("buffer") is not None:
            if d["tool"] == "eraser":
                L = self.doc.layer
                saved = L.image
                tmp = saved.copy()
                p = QPainter(tmp)
                p.setOpacity(d["opacity"])
                p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
                p.drawImage(0, 0, d["buffer"])
                p.end()
                L.image = tmp
                try:
                    return self.doc.composite()
                finally:
                    L.image = saved
            return self.doc.composite((self.doc.active, d["buffer"], d["opacity"],
                                       QPainter.CompositionMode_SourceOver))
        if self.cache is None:
            self.cache = self.doc.composite()
        return self.cache

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#3a3a3a"))
        target = QRectF(self.offset, QSize(self.doc.width, self.doc.height) * self.zoom)
        p.fillRect(target, self.bg)
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 1)
        p.drawImage(target, self.image())
        p.setPen(QPen(QColor("#1e1e1e"), 1))
        p.drawRect(target.adjusted(-1, -1, 0, 0))
        p.translate(self.offset)
        p.scale(self.zoom, self.zoom)
        ants = [QPen(QColor("black"), 0, Qt.SolidLine), QPen(QColor("white"), 0, Qt.CustomDashLine)]
        ants[1].setDashPattern([4, 4])
        ants[1].setDashOffset(self.ants)

        def outline(path: QPainterPath) -> None:
            for pen in ants:
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
        if self.doc.selection is not None:
            outline(self.doc.selection)
        d = self.drag
        if d and d["tool"] in ("rect", "ellipse", "crop", "shape"):
            r = QRectF(d["start"], d["now"]).normalized()
            outline(ellipse_path(r) if d["tool"] == "ellipse" else rect_path(r))
        if d and d["tool"] == "gradient":
            p.setPen(QPen(QColor("white"), 0))
            p.drawLine(d["start"], d["now"])
        if self.lasso:
            outline(poly_path(self.lasso))
        if self.crop_rect is not None:
            shade = QPainterPath()
            shade.addRect(self.doc.rect())
            shade.addRect(self.crop_rect)
            p.fillPath(shade, QColor(0, 0, 0, 120))
            outline(rect_path(self.crop_rect))
        if self.cursor_pos is not None and self.win.tool in STROKE_TOOLS:
            r = self.win.size_spin.value() / 2
            p.setPen(QPen(QColor(255, 255, 255, 200), 0))
            p.drawEllipse(self.cursor_pos, r, r)
            p.setPen(QPen(QColor(0, 0, 0, 160), 0, Qt.DotLine))
            p.drawEllipse(self.cursor_pos, r, r)
        if self.clone_src is not None and self.win.tool in ("clone", "healbrush"):
            p.setPen(QPen(QColor("#ff4040"), 0))
            c = self.clone_src
            p.drawLine(c - QPointF(6, 0), c + QPointF(6, 0))
            p.drawLine(c - QPointF(0, 6), c + QPointF(0, 6))
        p.end()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.zoom == 1.0 and self.offset == QPointF(0, 0):
            self.fit()

    # ---- painting tools --------------------------------------------------
    def _dab(self, buf: QImage, pt: QPointF, d: dict) -> None:
        size = d["size"]
        r = size / 2
        hard = d["hardness"]
        p = QPainter(buf)
        p.setRenderHint(QPainter.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode_Lighten if d["tool"] not in ("clone", "healbrush")
                             else QPainter.CompositionMode_SourceOver)
        if d["tool"] in ("clone", "healbrush"):
            s = int(math.ceil(size))
            dab = blank(s, s)
            q = QPainter(dab)
            src = pt + d["clone_off"]
            q.drawImage(0, 0, d["source"], int(src.x() - r), int(src.y() - r), s, s)
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            g = QRadialGradient(QPointF(r, r), r)
            g.setColorAt(0, QColor(0, 0, 0, 255))
            g.setColorAt(max(0.01, hard), QColor(0, 0, 0, 255))
            g.setColorAt(1, QColor(0, 0, 0, 0))
            q.fillRect(dab.rect(), g)
            q.end()
            p.drawImage(QPointF(pt.x() - r, pt.y() - r), dab)
        else:
            col = QColor(d["colour"])
            g = QRadialGradient(pt, max(r, 0.5))
            g.setColorAt(0, col)
            g.setColorAt(max(0.01, min(0.99, hard)), col)
            edge = QColor(col)
            edge.setAlpha(0)
            g.setColorAt(1, edge)
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawEllipse(pt, r, r)
        p.end()

    def _stroke_to(self, pt: QPointF) -> None:
        d = self.drag
        last = d["last"]
        dist = math.hypot(pt.x() - last.x(), pt.y() - last.y())
        step = max(1.0, d["size"] * 0.18)
        n = int(dist / step)
        for i in range(1, n + 1):
            t = i * step / dist
            self._dab(d["buffer"], QPointF(last.x() + (pt.x() - last.x()) * t,
                                           last.y() + (pt.y() - last.y()) * t), d)
        if n:
            d["last"] = QPointF(last.x() + (pt.x() - last.x()) * n * step / dist,
                                last.y() + (pt.y() - last.y()) * n * step / dist)

    def _commit_stroke(self) -> None:
        d = self.drag
        L = self.doc.layer
        if d.get("on_mask"):
            L.mask = self.win.mask_with_stroke(d)
            return
        if d["tool"] == "healbrush":
            self.win.heal_stroke(d)
            return
        img = L.image.copy()
        p = QPainter(img)
        self.doc.clip(p)
        p.setOpacity(d["opacity"])
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut if d["tool"] == "eraser"
                             else QPainter.CompositionMode_SourceOver)
        p.drawImage(0, 0, d["buffer"])
        p.end()
        L.image = img

    # ---- mouse ---------------------------------------------------------------
    def mousePressEvent(self, e) -> None:
        pt = self.to_img(e.position())
        tool = "hand" if (self.space or e.button() == Qt.MiddleButton) else self.win.tool
        mods = e.modifiers()
        if e.button() not in (Qt.LeftButton, Qt.MiddleButton):
            return
        w = self.win
        self.drag = {"tool": tool, "start": pt, "now": pt, "last": pt, "view": e.position(), "offset": self.offset}
        if tool in ("rect", "ellipse", "lasso", "wand"):
            self.drag["mode"] = ("add" if mods & Qt.ShiftModifier and not mods & Qt.AltModifier else
                                 "subtract" if mods & Qt.AltModifier and not mods & Qt.ShiftModifier else
                                 "intersect" if mods & Qt.ShiftModifier else "replace")
            if tool == "lasso":
                self.lasso = [pt]
        if tool in ("quick", "heal"):
            if tool == "heal" and self.doc.layer.adjust:
                self.drag = None
                w.statusBar().showMessage("Pick a picture layer to heal; this is an adjustment layer.", 4000)
                return
            self.drag.update(buffer=blank(self.doc.width, self.doc.height), size=w.size_spin.value(),
                             hardness=0.9, opacity=0.45,
                             colour=QColor("#00bfff") if tool == "quick" else QColor("#ff3d7f"),
                             subtract=bool(mods & Qt.AltModifier))
            self._dab(self.drag["buffer"], pt, self.drag)
            self.update()
            return
        if tool in ("brush", "eraser", "clone", "healbrush"):
            if tool in ("clone", "healbrush") and mods & Qt.AltModifier:
                self.clone_src = pt
                self.clone_off = None
                self.drag = None
                w.statusBar().showMessage("Clone source set. Now paint where you want the copy.", 4000)
                self.update()
                return
            if tool in ("clone", "healbrush") and self.clone_src is None:
                self.drag = None
                w.statusBar().showMessage("Alt+click to choose where to copy from first", 4000)
                return
            on_mask = w.painting_mask() and tool in ("brush", "eraser")
            if self.doc.layer.adjust and not on_mask:
                self.drag = None
                w.statusBar().showMessage("Adjustment layers have no pixels: paint on their mask with the brush "
                                          "(black hides the adjustment, white shows it).", 6000)
                return
            if not self.doc.layer.visible:
                self.drag = None
                w.statusBar().showMessage("This layer is hidden. Show it to paint on it.", 4000)
                return
            w.snapshot(("Mask " if on_mask else "") + {"brush": "Brush", "eraser": "Eraser", "clone": "Clone Stamp",
                                                     "healbrush": "Healing Brush"}[tool])
            colour = w.fg if tool != "eraser" else QColor("black")
            if on_mask:
                g = 255 if tool == "eraser" else round(0.299 * w.fg.red() + 0.587 * w.fg.green() + 0.114 * w.fg.blue())
                colour = QColor(g, g, g)
            self.drag.update(buffer=blank(self.doc.width, self.doc.height), size=w.size_spin.value(),
                             hardness=w.hard_spin.value() / 100, opacity=w.opac_spin.value() / 100,
                             colour=colour, on_mask=on_mask)
            if tool in ("clone", "healbrush"):
                if self.clone_off is None:           # aligned: the offset stays until a new source is chosen
                    self.clone_off = self.clone_src - pt
                self.drag.update(clone_off=self.clone_off, source=self.doc.composite() if w.sample_all.isChecked()
                                 else self.doc.layer.image.copy())
            self._dab(self.drag["buffer"], pt, self.drag)
            self.update()
        elif tool == "move":
            w.snapshot("Move")
        elif tool == "picker":
            c = self.image().pixelColor(int(pt.x()), int(pt.y())) if self.doc.rect().contains(pt) else None
            if c is not None:
                c.setAlpha(255)
                w.set_colour(c, background=bool(mods & Qt.AltModifier))
            self.drag = None
        elif tool == "fill":
            self.drag = None
            w.bucket(pt, contiguous=not mods & Qt.ShiftModifier)
        elif tool == "zoom":
            self.drag = None
            self.set_zoom(self.zoom * (0.5 if mods & Qt.AltModifier else 2), e.position())
        elif tool == "text":
            self.drag = None
            w.add_text(pt)
        elif tool == "crop" and self.crop_rect is not None and self.crop_rect.contains(pt):
            self.drag["tool"] = "crop-move"
            self.drag["orig"] = QRectF(self.crop_rect)

    def mouseMoveEvent(self, e) -> None:
        pt = self.to_img(e.position())
        self.cursor_pos = pt
        d = self.drag
        if not d:
            self.update()
            if self.doc.rect().contains(pt):
                self.win.pos_lab.setText(f"{int(pt.x())}, {int(pt.y())} px")
            return
        d["now"] = pt
        t = d["tool"]
        if t == "hand":
            self.offset = d["offset"] + (e.position() - d["view"])
        elif t in STROKE_TOOLS:
            self._stroke_to(pt)
        elif t == "move":
            L = self.doc.layer
            L.dx, L.dy = round(pt.x() - d["start"].x()), round(pt.y() - d["start"].y())
            self.cache = None
        elif t == "lasso":
            if not self.lasso or (pt - self.lasso[-1]).manhattanLength() > 2 / self.zoom:
                self.lasso.append(pt)
        elif t == "crop-move":
            self.crop_rect = d["orig"].translated(pt - d["start"])
        if t in ("rect", "ellipse", "crop", "shape") and e.modifiers() & Qt.ShiftModifier and t != "rect":
            dx, dy = pt.x() - d["start"].x(), pt.y() - d["start"].y()
            s = max(abs(dx), abs(dy))
            d["now"] = d["start"] + QPointF(math.copysign(s, dx), math.copysign(s, dy))
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        d = self.drag
        if not d:
            return
        self.drag = None
        w = self.win
        t = d["tool"]
        r = QRectF(d["start"], d["now"]).normalized()
        if t == "quick":
            w.quick_select_stroke(d["buffer"], d["subtract"])
        elif t == "heal":
            w.spot_heal(d["buffer"])
        elif t in ("brush", "eraser", "clone", "healbrush"):
            self.drag = d
            self._commit_stroke()
            self.drag = None
            w.changed()
        elif t == "move":
            self.doc.bake_offset(self.doc.layer)
            if self.doc.selection is not None:
                self.doc.selection = QPainterPath(self.doc.selection.translated(
                    round(d["now"].x() - d["start"].x()), round(d["now"].y() - d["start"].y())))
            w.changed()
        elif t in ("rect", "ellipse"):
            if r.width() < 2 or r.height() < 2:
                if d["mode"] == "replace":
                    self.doc.selection = None
            else:
                path = ellipse_path(r) if t == "ellipse" else rect_path(r)
                self.doc.selection = combine(self.doc.selection, path, d["mode"])
            w.update_status()
        elif t == "lasso":
            if len(self.lasso) > 2:
                self.doc.selection = combine(self.doc.selection, poly_path(self.lasso), d["mode"])
            self.lasso = []
        elif t == "wand":
            w.magic_wand(d["start"], d["mode"])
        elif t == "crop":
            if r.width() > 2 and r.height() > 2:
                self.crop_rect = r.intersected(self.doc.rect())
                w.statusBar().showMessage("Press Enter to crop, or Esc to cancel. Drag inside the box to move it.")
        elif t == "gradient":
            w.gradient(d["start"], d["now"])
        elif t == "shape":
            if r.width() > 1 and r.height() > 1:
                w.draw_shape(r)
        self.update()

    def mouseDoubleClickEvent(self, e) -> None:
        if self.win.tool == "crop" and self.crop_rect is not None:
            self.win.apply_crop()

    def leaveEvent(self, _e) -> None:
        self.cursor_pos = None
        self.update()

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier or self.win.tool == "zoom":
            self.set_zoom(self.zoom * (1.2 if e.angleDelta().y() > 0 else 1 / 1.2), e.position())
        else:
            dx = e.angleDelta().x() or (e.angleDelta().y() if e.modifiers() & Qt.ShiftModifier else 0)
            dy = 0 if e.modifiers() & Qt.ShiftModifier else e.angleDelta().y()
            self.offset += QPointF(dx, dy) / 2
            self.update()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self.space = True
            self.setCursor(Qt.OpenHandCursor)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.crop_rect is not None:
            self.win.apply_crop()
        elif e.key() == Qt.Key_Escape:
            self.crop_rect = None
            self.lasso = []
            self.update()
        elif e.key() == Qt.Key_BracketRight:
            self.win.size_spin.setValue(int(self.win.size_spin.value() * 1.2) + 1)
        elif e.key() == Qt.Key_BracketLeft:
            self.win.size_spin.setValue(max(1, int(self.win.size_spin.value() / 1.2)))
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e) -> None:
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self.space = False
            self.unsetCursor()
        super().keyReleaseEvent(e)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        for url in e.mimeData().urls():
            if url.isLocalFile():
                self.win.place_file(Path(url.toLocalFile()))


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------
class AdjustDialog(QDialog):
    """Sliders for an adjustment or filter, with a live preview on the canvas."""

    def __init__(self, win: "PhotoWindow", name: str, fn, params) -> None:
        super().__init__(win)
        self.win, self.fn = win, fn
        self.setWindowTitle(name.rstrip("…"))
        f = QFormLayout(self)
        self.sliders = {}
        for key, label, lo, hi, default in params:
            s = QSlider(Qt.Horizontal)
            s.setRange(lo, hi)
            s.setValue(default)
            val = QLabel(str(default))
            val.setMinimumWidth(36)
            s.valueChanged.connect(lambda v, lab=val: (lab.setText(str(v)), self._timer.start()))
            f.addRow(label, _row(s, val))
            self.sliders[key] = s
        self.prev = QCheckBox("Preview")
        self.prev.setChecked(True)
        self.prev.toggled.connect(lambda _: self.update_preview())
        f.addRow(self.prev)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self._timer = QTimer(self, singleShot=True, interval=120, timeout=self.update_preview)
        self.update_preview()

    def values(self) -> dict:
        return {k: s.value() for k, s in self.sliders.items()}

    def result_image(self) -> QImage:
        L = self.win.doc.layer
        return F.apply(L.image, self.fn, self.win.doc.mask(), **self.values())

    def update_preview(self) -> None:
        c = self.win.canvas
        if not self.prev.isChecked():
            c.preview = None
        else:
            L = self.win.doc.layer
            saved = L.image
            L.image = self.result_image()
            c.preview = self.win.doc.composite()
            L.image = saved
        c.update()

    def done(self, r: int) -> None:
        self.win.canvas.preview = None
        super().done(r)


class AdjLayerDialog(AdjustDialog):
    """Settings for an adjustment layer: the canvas shows the real result as the sliders move."""

    def __init__(self, win: "PhotoWindow", layer, params) -> None:
        self.layer = layer
        vals = layer.adjust["values"]
        params = [(k, label, lo, hi, int(round(vals.get(k, d)))) for k, label, lo, hi, d in params]
        super().__init__(win, layer.adjust["name"], F.ADJUSTMENTS[layer.adjust["name"]][0], params)
        self.prev.hide()

    def update_preview(self) -> None:
        self.layer.adjust["values"] = self.values()
        self.win.canvas.preview = None
        self.win.canvas.invalidate()


def _row(*ws) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    for x in ws:
        h.addWidget(x)
    return w


class NewDialog(QDialog):
    PRESETS = {"Full HD (1920 × 1080)": (1920, 1080), "4K (3840 × 2160)": (3840, 2160),
               "A4 at 300 dpi (2480 × 3508)": (2480, 3508), "Square post (1080 × 1080)": (1080, 1080),
               "Phone wallpaper (1080 × 2340)": (1080, 2340), "Web banner (1500 × 500)": (1500, 500),
               "Small (800 × 600)": (800, 600)}

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Picture")
        f = QFormLayout(self)
        self.preset = QComboBox()
        self.preset.addItems(list(self.PRESETS))
        self.w, self.h = QSpinBox(), QSpinBox()
        for s in (self.w, self.h):
            s.setRange(1, 20000)
            s.setSuffix(" px")
        self.preset.currentTextChanged.connect(lambda t: (self.w.setValue(self.PRESETS[t][0]),
                                                          self.h.setValue(self.PRESETS[t][1])))
        self.w.setValue(1920)
        self.h.setValue(1080)
        self.bg = QComboBox()
        self.bg.addItems(["White", "Transparent", "Black", "Background colour"])
        f.addRow("Preset:", self.preset)
        f.addRow("Width:", self.w)
        f.addRow("Height:", self.h)
        f.addRow("Background:", self.bg)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class PhotoWindow(QMainWindow):
    count = 0

    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        PhotoWindow.count += 1
        self.untitled = f"Untitled-{PhotoWindow.count}"
        self.path: Path | None = None
        self.doc = Photo.new(1920, 1080)
        self.modified = False
        self.undo_stack: list[tuple[str, dict]] = []
        self.redo_stack: list[tuple[str, dict]] = []
        self.fg, self.bg = QColor("#000000"), QColor("#ffffff")
        self.tool = "brush"
        self.clip_img: QImage | None = None
        self.mask_edit = False          # brush and eraser paint on the active layer's mask

        self.canvas = Canvas(self)
        self.canvas.setAcceptDrops(True)
        self.setCentralWidget(self.canvas)
        self._options_bar()
        self._toolbox()
        self._layers_dock()
        self._history_dock()
        self._menus()
        self.statusBar().setObjectName("status")
        self.pos_lab = QLabel()
        self.size_lab = QLabel()
        self.zoom_lab = QLabel()
        for w in (self.size_lab, self.pos_lab):
            self.statusBar().addPermanentWidget(w)
        self.statusBar().addPermanentWidget(self.zoom_lab)
        self._style()
        self.resize(1400, 860)
        if path:
            self.open_path(Path(path))
        self.set_tool("brush")
        self.refresh_layers()
        self._title()
        QTimer.singleShot(0, self.canvas.fit)

    # ---- chrome ----------------------------------------------------------
    def _options_bar(self) -> None:
        tb = QToolBar("Options")
        tb.setObjectName("options")
        tb.setMovable(False)
        self.addToolBar(Qt.TopToolBarArea, tb)
        self.tool_lab = QLabel()
        self.tool_lab.setMinimumWidth(130)
        tb.addWidget(self.tool_lab)
        self.size_spin = QSpinBox()
        self.size_spin.setRange(1, 2000)
        self.size_spin.setValue(30)
        self.size_spin.setSuffix(" px")
        self.hard_spin = QSpinBox()
        self.hard_spin.setRange(0, 100)
        self.hard_spin.setValue(60)
        self.hard_spin.setSuffix(" %")
        self.opac_spin = QSpinBox()
        self.opac_spin.setRange(1, 100)
        self.opac_spin.setValue(100)
        self.opac_spin.setSuffix(" %")
        self.tol_spin = QSpinBox()
        self.tol_spin.setRange(0, 255)
        self.tol_spin.setValue(32)
        self.sample_all = QCheckBox("Sample all layers")
        self.font_box = QFontComboBox()
        self.font_size = QSpinBox()
        self.font_size.setRange(4, 1000)
        self.font_size.setValue(72)
        self.font_size.setSuffix(" px")
        self.opt_widgets = {}
        for key, label, wdg in (("size", "Size", self.size_spin), ("hard", "Hardness", self.hard_spin),
                                ("opac", "Opacity", self.opac_spin), ("tol", "Tolerance", self.tol_spin),
                                ("sample", None, self.sample_all), ("font", "Font", self.font_box),
                                ("fsize", "Size", self.font_size)):
            box = _row(*( [QLabel(label + ":")] if label else []), wdg)
            box.layout().setContentsMargins(8, 0, 8, 0)
            self.opt_widgets[key] = tb.addWidget(box)
        self.size_spin.valueChanged.connect(lambda _: self.canvas.update())

    def _toolbox(self) -> None:
        tb = QToolBar("Tools")
        tb.setObjectName("tools")
        tb.setMovable(False)
        tb.setOrientation(Qt.Vertical)
        self.addToolBar(Qt.LeftToolBarArea, tb)
        self.tool_group = QActionGroup(self)
        self.tool_actions = {}
        for key, label, sc, tip in TOOLS:
            a = QAction(label, self)
            a.setCheckable(True)
            a.setToolTip(tip)
            a.setShortcut(QKeySequence(sc))
            a.triggered.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addAction(a)
            tb.addAction(a)
            self.tool_actions[key] = a
        tb.addSeparator()
        self.fg_btn = QToolButton()
        self.bg_btn = QToolButton()
        for b, bg in ((self.fg_btn, False), (self.bg_btn, True)):
            b.setFixedSize(30, 22)
            b.clicked.connect(lambda _=False, x=bg: self.choose_colour(x))
            tb.addWidget(b)
        b = QToolButton()
        b.setText("⇄")
        b.setToolTip("Swap colours (X)")
        b.clicked.connect(self.swap_colours)
        tb.addWidget(b)
        self._paint_swatches()

    def _paint_swatches(self) -> None:
        self.fg_btn.setStyleSheet(f"background:{self.fg.name()}; border:2px solid #ddd;")
        self.fg_btn.setToolTip(f"Foreground colour {self.fg.name()} (click to change)")
        self.bg_btn.setStyleSheet(f"background:{self.bg.name()}; border:2px solid #777;")
        self.bg_btn.setToolTip(f"Background colour {self.bg.name()} (click to change)")

    def _layers_dock(self) -> None:
        dock = QDockWidget("Layers", self)
        dock.setObjectName("layersdock")
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.blend_box = QComboBox()
        self.blend_box.addItems(list(BLEND_MODES))
        self.blend_box.activated.connect(lambda _i: self.set_layer_prop(blend=self.blend_box.currentText()))
        self.layer_opac = QSpinBox()
        self.layer_opac.setRange(0, 100)
        self.layer_opac.setSuffix(" %")
        self.layer_opac.editingFinished.connect(lambda: self.set_layer_prop(opacity=self.layer_opac.value() / 100))
        top.addWidget(self.blend_box, 1)
        top.addWidget(QLabel("Opacity"))
        top.addWidget(self.layer_opac)
        v.addLayout(top)
        self.layer_list = QListWidget()
        self.layer_list.setIconSize(QSize(100, 36))
        self.layer_list.currentRowChanged.connect(self._layer_selected)
        self.layer_list.itemChanged.connect(self._layer_item_changed)
        self.layer_list.itemDoubleClicked.connect(lambda _: self.edit_adjustment() if self.doc.layer.adjust
                                                  else self.rename_layer())
        v.addWidget(self.layer_list, 1)
        btns = QHBoxLayout()
        for text, tip, fn in (("+", "New layer (Ctrl+Shift+N)", self.new_layer), ("⧉", "Duplicate layer (Ctrl+J)", self.duplicate_layer),
                              ("▲", "Move layer up", lambda: self.move_layer(1)), ("▼", "Move layer down", lambda: self.move_layer(-1)),
                              ("⤓", "Merge down (Ctrl+E)", self.merge_down), ("◧", "Add a mask (from the selection, "
                                                                                    "if there is one)", self.add_mask_auto),
                              ("🗑", "Delete layer", self.delete_layer)):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            btns.addWidget(b)
        adj_btn = QToolButton()
        adj_btn.setText("◐")
        adj_btn.setToolTip("New adjustment layer: changes the layers below without touching their pixels")
        adj_btn.setPopupMode(QToolButton.InstantPopup)
        adj_btn.setMenu(self._adjust_layer_menu())
        btns.insertWidget(5, adj_btn)
        v.addLayout(btns)
        dock.setWidget(w)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)

    def _history_dock(self) -> None:
        dock = QDockWidget("History", self)
        dock.setObjectName("historydock")
        self.history_list = QListWidget()
        self.history_list.itemClicked.connect(self._history_clicked)
        dock.setWidget(self.history_list)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self.history_dock = dock

    def _menus(self) -> None:
        mb = self.menuBar()

        def add(menu, text, fn, key=None):
            a = menu.addAction(text, fn)
            if key:
                a.setShortcut(QKeySequence(key))
            return a
        m = mb.addMenu("&File")
        add(m, "New…", self.new, QKeySequence.New)
        add(m, "Open…", self.open, QKeySequence.Open)
        add(m, "Place picture as layer…", self.place)
        m.addSeparator()
        add(m, "Save", self.save, QKeySequence.Save)
        add(m, "Save As…", self.save_as, "Ctrl+Shift+S")
        add(m, "Export As…", self.export, "Ctrl+Alt+Shift+W")
        m.addSeparator()
        add(m, "Close", self.close, QKeySequence.Close)
        m = mb.addMenu("&Edit")
        add(m, "Undo", self.undo, QKeySequence.Undo)
        add(m, "Redo", self.redo, "Ctrl+Shift+Z")
        add(m, "Redo", self.redo, "Ctrl+Y").setVisible(False)
        m.addSeparator()
        add(m, "Cut", self.cut, QKeySequence.Cut)
        add(m, "Copy", self.copy, QKeySequence.Copy)
        add(m, "Copy Merged", lambda: self.copy(merged=True), "Ctrl+Shift+C")
        add(m, "Paste as New Layer", self.paste, QKeySequence.Paste)
        add(m, "Clear", self.clear, QKeySequence.Delete)
        m.addSeparator()
        add(m, "Fill with Foreground Colour", lambda: self.fill_selection(self.fg), "Alt+Backspace")
        add(m, "Fill with Background Colour", lambda: self.fill_selection(self.bg), "Ctrl+Backspace")
        add(m, "Stroke Selection…", self.stroke_selection)
        add(m, "Content-Aware Fill", self.content_aware_fill, "Shift+F5")
        m = mb.addMenu("&Image")
        adj = m.addMenu("Adjustments")
        for name in F.ADJUSTMENTS:
            add(adj, name, lambda n=name: self.run_adjust(n, F.ADJUSTMENTS))
        adj.actions()[0].setShortcut(QKeySequence("Ctrl+M"))
        adj.actions()[1].setShortcut(QKeySequence("Ctrl+U"))
        adj.actions()[[*F.ADJUSTMENTS].index("Invert")].setShortcut(QKeySequence("Ctrl+I"))
        adj.actions()[[*F.ADJUSTMENTS].index("Black and White")].setShortcut(QKeySequence("Ctrl+Shift+U"))
        m.addSeparator()
        add(m, "Image Size…", self.image_size, "Ctrl+Alt+I")
        add(m, "Canvas Size…", self.canvas_size_dialog, "Ctrl+Alt+C")
        add(m, "Crop to Selection", self.crop_to_selection)
        rot = m.addMenu("Rotate and Flip")
        add(rot, "Rotate 90° Clockwise", lambda: self.transform("Rotate", lambda: self.doc.rotate(90)))
        add(rot, "Rotate 90° Anticlockwise", lambda: self.transform("Rotate", lambda: self.doc.rotate(-90)))
        add(rot, "Rotate 180°", lambda: self.transform("Rotate", lambda: self.doc.rotate(180)))
        add(rot, "Flip Horizontal", lambda: self.transform("Flip", lambda: self.doc.flip(True)))
        add(rot, "Flip Vertical", lambda: self.transform("Flip", lambda: self.doc.flip(False)))
        m = mb.addMenu("&Layer")
        add(m, "New Layer", self.new_layer, "Ctrl+Shift+N")
        add(m, "Duplicate Layer", self.duplicate_layer, "Ctrl+J")
        add(m, "Delete Layer", self.delete_layer)
        add(m, "Rename Layer…", self.rename_layer)
        m.addSeparator()
        add(m, "Merge Down", self.merge_down, "Ctrl+E")
        add(m, "Flatten Image", self.flatten)
        m.addSeparator()
        m.addMenu(self._adjust_layer_menu("New Adjustment Layer"))
        mk = m.addMenu("Layer Mask")
        add(mk, "Reveal All", lambda: self.add_mask("reveal"))
        add(mk, "Hide All", lambda: self.add_mask("hide"))
        add(mk, "From Selection", lambda: self.add_mask("selection"))
        mk.addSeparator()
        self.mask_act = add(mk, "Paint on the Mask", self.toggle_mask_edit, "Ctrl+\\")
        self.mask_act.setCheckable(True)
        add(mk, "Turn Mask Off/On", self.toggle_mask_on)
        add(mk, "Invert Mask", self.invert_layer_mask)
        add(mk, "Apply Mask", self.apply_mask)
        add(mk, "Delete Mask", self.delete_mask)
        add(m, "Remove Background", self.remove_background)
        m.addSeparator()
        add(m, "Flip Layer Horizontally", lambda: self.layer_op("Flip Layer", lambda im: im.flipped(Qt.Horizontal)))
        add(m, "Flip Layer Vertically", lambda: self.layer_op("Flip Layer", lambda im: im.flipped(Qt.Vertical)))
        m = mb.addMenu("&Select")
        add(m, "All", self.select_all, QKeySequence.SelectAll)
        add(m, "Deselect", self.deselect, "Ctrl+D")
        add(m, "Inverse", self.invert_selection, "Ctrl+Shift+I")
        add(m, "Select Layer Content", self.select_layer_content)
        add(m, "Subject", self.select_subject, "Ctrl+Alt+S")
        m.addSeparator()
        add(m, "Smooth Edges…", self.smooth_selection)
        add(m, "Grow…", lambda: self.modify_selection(True))
        add(m, "Shrink…", lambda: self.modify_selection(False))
        m = mb.addMenu("Fil&ter")
        for name in F.FILTERS:
            add(m, name, lambda n=name: self.run_adjust(n, F.FILTERS))
        m = mb.addMenu("&View")
        add(m, "Zoom In", lambda: self.canvas.set_zoom(self.canvas.zoom * 1.25), QKeySequence.ZoomIn)
        add(m, "Zoom Out", lambda: self.canvas.set_zoom(self.canvas.zoom / 1.25), QKeySequence.ZoomOut)
        add(m, "Fit on Screen", self.canvas.fit, "Ctrl+0")
        add(m, "100%", lambda: self.canvas.set_zoom(1.0), "Ctrl+1")
        m.addSeparator()
        add(m, "Show History", lambda: self.history_dock.setVisible(not self.history_dock.isVisible()))
        for key, fn in (("X", self.swap_colours), ("D", self.reset_colours)):
            a = QAction(self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(fn)
            self.addAction(a)

    def _style(self) -> None:
        self.setStyleSheet(f"""
            QMainWindow, QDockWidget, QWidget {{ background: #2b2b2b; color: #e6e6e6; }}
            QMenuBar {{ background: #232323; }} QMenuBar::item:selected {{ background: {ACCENT}; }}
            QMenu {{ background: #2f2f2f; border: 1px solid #444; }} QMenu::item:selected {{ background: {ACCENT}; }}
            QToolBar {{ background: #262626; border: none; spacing: 2px; padding: 3px; }}
            QToolBar#tools QToolButton {{ font-size: 16px; min-width: 30px; min-height: 28px; border-radius: 4px; }}
            QToolButton:checked {{ background: {ACCENT}; }}
            QToolButton:hover {{ background: #444; }}
            QDockWidget::title {{ background: #232323; padding: 4px; }}
            QListWidget {{ background: #333; border: 1px solid #444; }}
            QListWidget::item:selected {{ background: #5a4038; }}
            QSpinBox, QComboBox, QFontComboBox, QLineEdit {{ background: #3a3a3a; border: 1px solid #555; padding: 2px; }}
            QPushButton {{ background: #3f3f3f; border: 1px solid #555; padding: 4px 10px; }}
            QStatusBar {{ background: #232323; }}
            QSlider::handle:horizontal {{ background: {ACCENT}; width: 12px; border-radius: 6px; }}
        """)

    # ---- state ---------------------------------------------------------------
    def _title(self) -> None:
        name = self.path.name if self.path else self.untitled
        self.setWindowTitle(f"{name}{'*' if self.modified else ''} @ {round(self.canvas.zoom * 100)}% - {APP}")

    def update_status(self) -> None:
        self.size_lab.setText(f"{self.doc.width} × {self.doc.height} px")
        self.zoom_lab.setText(f"{round(self.canvas.zoom * 100)} %")
        self._title()

    def set_tool(self, key: str) -> None:
        self.tool = key
        self.tool_actions[key].setChecked(True)
        label = next(t[3] for t in TOOLS if t[0] == key).split(" (")[0]
        self.tool_lab.setText(f"  {label}")
        show = {"size": key in STROKE_TOOLS, "hard": key in ("brush", "eraser", "clone", "healbrush"),
                "opac": key in ("brush", "eraser", "clone", "fill", "gradient"), "tol": key in ("fill", "wand"),
                "sample": key in ("clone", "healbrush"), "font": key == "text", "fsize": key == "text"}
        for k, a in self.opt_widgets.items():
            a.setVisible(show[k])
        cursors = {"hand": Qt.OpenHandCursor, "move": Qt.SizeAllCursor, "zoom": Qt.PointingHandCursor,
                   "text": Qt.IBeamCursor}
        self.canvas.setCursor(cursors.get(key, Qt.CrossCursor))
        if key != "crop":
            self.canvas.crop_rect = None
        self.canvas.update()

    def set_colour(self, c: QColor, background: bool = False) -> None:
        if background:
            self.bg = QColor(c)
        else:
            self.fg = QColor(c)
        self._paint_swatches()

    def choose_colour(self, background: bool) -> None:
        c = QColorDialog.getColor(self.bg if background else self.fg, self,
                                  "Background colour" if background else "Foreground colour")
        if c.isValid():
            self.set_colour(c, background)

    def swap_colours(self) -> None:
        self.fg, self.bg = self.bg, self.fg
        self._paint_swatches()

    def reset_colours(self) -> None:
        self.fg, self.bg = QColor("black"), QColor("white")
        self._paint_swatches()

    # ---- undo ------------------------------------------------------------
    def _state(self) -> dict:
        d = self.doc
        return {"w": d.width, "h": d.height, "active": d.active, "sel": QPainterPath(d.selection) if d.selection is not None else None,
                "layers": [L.copy() for L in d.layers]}

    def _set_state(self, st: dict) -> None:
        d = self.doc
        d.width, d.height, d.active = st["w"], st["h"], st["active"]
        d.selection = st["sel"]
        d.layers = [L.copy() for L in st["layers"]]

    def snapshot(self, label: str) -> None:
        self.undo_stack.append((label, self._state()))
        del self.undo_stack[:-40]
        self.redo_stack.clear()
        self._history()

    def changed(self) -> None:
        self.modified = True
        self.canvas.invalidate()
        self.refresh_layers()
        self.update_status()

    def undo(self) -> None:
        if not self.undo_stack:
            return
        label, st = self.undo_stack.pop()
        self.redo_stack.append((label, self._state()))
        self._set_state(st)
        self.changed()
        self._history()

    def redo(self) -> None:
        if not self.redo_stack:
            return
        label, st = self.redo_stack.pop()
        self.undo_stack.append((label, self._state()))
        self._set_state(st)
        self.changed()
        self._history()

    def _history(self) -> None:
        self.history_list.clear()
        self.history_list.addItem("Open" if self.path else "New")
        for label, _ in self.undo_stack:
            self.history_list.addItem(label)
        for label, _ in reversed(self.redo_stack):
            it = QListWidgetItem(label)
            it.setForeground(QColor("#777"))
            self.history_list.addItem(it)
        self.history_list.setCurrentRow(len(self.undo_stack))

    def _history_clicked(self, it) -> None:
        target = self.history_list.row(it)
        while len(self.undo_stack) > target:
            self.undo()
        while len(self.undo_stack) < target and self.redo_stack:
            self.redo()

    # ---- layers panel -----------------------------------------------------
    def refresh_layers(self) -> None:
        lw = self.layer_list
        lw.blockSignals(True)
        lw.clear()
        for i in range(len(self.doc.layers) - 1, -1, -1):     # top layer first, as in other editors
            L = self.doc.layers[i]
            pm = QPixmap(100, 36)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            if L.adjust:
                p.setRenderHint(QPainter.Antialiasing)
                p.setBrush(QColor("#dddddd"))
                p.setPen(Qt.NoPen)
                p.drawEllipse(QRectF(8, 2, 32, 32))
                p.setBrush(QColor("#333333"))
                p.drawPie(QRectF(8, 2, 32, 32), 90 * 16, 180 * 16)
            else:
                th = L.image.scaled(48, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                p.fillRect(QRectF((48 - th.width()) / 2, (36 - th.height()) / 2, th.width(), th.height()), checker())
                p.drawImage((48 - th.width()) // 2, (36 - th.height()) // 2, th)
            if L.mask is not None:
                mt = L.mask.scaled(46, 34, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                x = 52 + (46 - mt.width()) // 2
                p.drawImage(x, 1 + (34 - mt.height()) // 2, mt)
                editing = i == self.doc.active and self.painting_mask()
                p.setPen(QPen(QColor(ACCENT) if editing else QColor("#777"), 2 if editing else 1))
                p.setBrush(Qt.NoBrush)
                p.drawRect(QRectF(x - 1, (34 - mt.height()) / 2, mt.width() + 1, mt.height() + 1))
                if not L.mask_on:
                    p.setPen(QPen(QColor("#ff3d3d"), 2))
                    p.drawLine(52, 4, 96, 32)
            p.end()
            label = L.name + ("" if L.blend == "Normal" else f"  ({L.blend})")
            it = QListWidgetItem(QIcon(pm), label)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if L.visible else Qt.Unchecked)
            it.setData(Qt.UserRole, i)
            lw.addItem(it)
        lw.setCurrentRow(len(self.doc.layers) - 1 - self.doc.active)
        lw.blockSignals(False)
        self.blend_box.setCurrentText(self.doc.layer.blend)
        self.layer_opac.setValue(round(self.doc.layer.opacity * 100))

    def _layer_selected(self, row: int) -> None:
        if row >= 0:
            self.doc.active = self.layer_list.item(row).data(Qt.UserRole)
            if self.doc.layer.mask is None and self.mask_edit:
                self.mask_edit = False
                if hasattr(self, "mask_act"):
                    self.mask_act.setChecked(False)
            self.blend_box.setCurrentText(self.doc.layer.blend)
            self.layer_opac.setValue(round(self.doc.layer.opacity * 100))

    def _layer_item_changed(self, it) -> None:
        L = self.doc.layers[it.data(Qt.UserRole)]
        vis = it.checkState() == Qt.Checked
        if vis != L.visible:
            self.snapshot("Show Layer" if vis else "Hide Layer")
            L.visible = vis
            self.modified = True
            self.canvas.invalidate()

    def set_layer_prop(self, **kw) -> None:
        L = self.doc.layer
        if all(getattr(L, k) == v for k, v in kw.items()):
            return
        self.snapshot("Layer Properties")
        for k, v in kw.items():
            setattr(L, k, v)
        self.changed()

    def new_layer(self) -> None:
        self.snapshot("New Layer")
        self.doc.add_layer()
        self.changed()

    def duplicate_layer(self) -> None:
        self.snapshot("Duplicate Layer")
        if self.doc.selection is not None:
            self.doc.add_layer(self.doc.layer.name + " (part)", self._selected_full_layer())
        else:
            self.doc.duplicate_layer()
        self.changed()

    def _selected_full_layer(self) -> QImage:
        out = blank(self.doc.width, self.doc.height)
        p = QPainter(out)
        self.doc.clip(p)
        p.drawImage(0, 0, self.doc.layer.image)
        p.end()
        return out

    def delete_layer(self) -> None:
        if len(self.doc.layers) > 1:
            self.snapshot("Delete Layer")
            self.doc.delete_layer()
            self.changed()

    def move_layer(self, step: int) -> None:
        self.snapshot("Move Layer")
        self.doc.move_layer(step)
        self.changed()

    def merge_down(self) -> None:
        if self.doc.active > 0:
            self.snapshot("Merge Down")
            self.doc.merge_down()
            self.changed()

    def flatten(self) -> None:
        self.snapshot("Flatten Image")
        self.doc.flatten()
        self.changed()

    def rename_layer(self) -> None:
        name, ok = QInputDialog.getText(self, "Rename Layer", "Name:", text=self.doc.layer.name)
        if ok and name.strip():
            self.snapshot("Rename Layer")
            self.doc.layer.name = name.strip()
            self.changed()

    def layer_op(self, label: str, fn) -> None:
        self.snapshot(label)
        self.doc.layer.image = fn(self.doc.layer.image).convertToFormat(FMT)
        self.changed()

    # ---- selection ---------------------------------------------------------
    def select_all(self) -> None:
        self.doc.selection = rect_path(self.doc.rect())
        self.canvas.update()

    def deselect(self) -> None:
        self.doc.selection = None
        self.canvas.update()

    def invert_selection(self) -> None:
        self.doc.invert_selection()
        self.canvas.update()

    def select_layer_content(self) -> None:
        a = F.to_array(self.doc.layer.image)[..., 3] > 0
        self._mask_to_selection(a, "replace")

    def magic_wand(self, pt: QPointF, mode: str) -> None:
        x, y = int(pt.x()), int(pt.y())
        if not (0 <= x < self.doc.width and 0 <= y < self.doc.height):
            return
        src = self.doc.composite() if self.sample_all.isChecked() else self.doc.layer.image
        m = F.fill_region(F.to_array(src), x, y, self.tol_spin.value())
        self._mask_to_selection(m, mode)

    def _mask_to_selection(self, m: np.ndarray, mode: str) -> None:
        """Turn a boolean mask into a selection outline, one run of pixels at a time per row."""
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        for y in np.flatnonzero(m.any(1)):
            row = m[y].astype(np.int8)
            edges = np.flatnonzero(np.diff(np.concatenate(([0], row, [0]))))
            for x0, x1 in zip(edges[::2], edges[1::2]):
                path.addRect(QRectF(int(x0), int(y), int(x1 - x0), 1))
        path = path.simplified()
        self.doc.selection = combine(self.doc.selection, path, mode) if not path.isEmpty() else self.doc.selection
        self.canvas.update()

    def modify_selection(self, grow: bool) -> None:
        if self.doc.selection is None:
            return
        n, ok = QInputDialog.getInt(self, "Grow Selection" if grow else "Shrink Selection", "By (px):", 5, 1, 500)
        if not ok:
            return
        from PySide6.QtGui import QPainterPathStroker
        s = QPainterPathStroker()
        s.setWidth(n * 2)
        s.setJoinStyle(Qt.RoundJoin)
        band = s.createStroke(self.doc.selection)
        sel = self.doc.selection.united(band) if grow else self.doc.selection.subtracted(band)
        self.doc.selection = sel.simplified()
        self.canvas.update()

    # ---- smart selection and healing ------------------------------------------
    def _sel_array(self) -> np.ndarray | None:
        m = self.doc.mask()
        return None if m is None else F.mask_array(m) >= 0.5

    def _set_selection_mask(self, m: np.ndarray, mode: str = "replace") -> None:
        path = SM.mask_to_path(m)
        if path.isEmpty():
            if mode == "replace":
                self.doc.selection = None
        else:
            self.doc.selection = combine(self.doc.selection, path, mode)
        self.canvas.update()

    def _source_array(self) -> np.ndarray:
        img = self.doc.composite() if self.sample_all.isChecked() or self.doc.layer.adjust else self.doc.layer.image
        return F.to_array(img)

    def select_subject(self) -> None:
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            m = SM.select_subject(F.to_array(self.doc.composite()), self._sel_array())
        finally:
            QApplication.restoreOverrideCursor()
        if not m.any():
            self.statusBar().showMessage("No clear subject found. Try the Quick selection tool.", 5000)
            return
        self._set_selection_mask(m)
        self.statusBar().showMessage("Subject selected. Refine it with the Quick selection tool (Alt takes away).",
                                     6000)

    def quick_select_stroke(self, buf: QImage, subtract: bool) -> None:
        strokes = F.to_array(buf)[..., 3] > 20
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            m = SM.quick_select(F.to_array(self.doc.composite()), strokes, self._sel_array(), subtract)
        finally:
            QApplication.restoreOverrideCursor()
        self._set_selection_mask(m)

    def smooth_selection(self) -> None:
        cur = self._sel_array()
        if cur is None:
            return
        n, ok = QInputDialog.getInt(self, "Smooth Edges", "Smoothness (px):", 4, 1, 100)
        if ok:
            self._set_selection_mask(SM.smooth_mask(cur, n))

    def spot_heal(self, buf: QImage) -> None:
        hole = F.to_array(buf)[..., 3] > 20
        if not hole.any():
            return
        sel = self._sel_array()
        if sel is not None:
            hole &= sel
        self.snapshot("Spot Healing")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            L = self.doc.layer
            out = SM.inpaint(F.to_array(L.image), hole, max(3, self.size_spin.value() // 6))
            L.image = F.from_array(out)
        finally:
            QApplication.restoreOverrideCursor()
        self.changed()

    def heal_stroke(self, d: dict) -> None:
        """Healing brush commit: the cloned pixels, recoloured to match where they land."""
        L = self.doc.layer
        src = d["source"]
        moved = blank(self.doc.width, self.doc.height)
        p = QPainter(moved)
        p.drawImage(QPointF(-d["clone_off"].x(), -d["clone_off"].y()), src)   # moved[p] = source[p + offset]
        p.end()
        cloned = F.to_array(d["buffer"])
        cloned[..., 3] = (cloned[..., 3].astype(np.float32) * d["opacity"]).astype(np.uint8)
        sel = self._sel_array()
        if sel is not None:
            cloned[..., 3][~sel] = 0
        out = SM.heal(F.to_array(L.image), cloned, F.to_array(moved), d["size"])
        L.image = F.from_array(out)

    def content_aware_fill(self) -> None:
        sel = self._sel_array()
        if sel is None or not sel.any():
            QMessageBox.information(self, APP, "Select what to remove first (for example with the Lasso), then use "
                                               "Content-Aware Fill.")
            return
        if self.doc.layer.adjust:
            return
        self.snapshot("Content-Aware Fill")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            from PySide6.QtGui import QPainterPathStroker
            grow = QPainterPathStroker()
            grow.setWidth(4)
            path = self.doc.selection.united(grow.createStroke(self.doc.selection))
            m = QImage(self.doc.width, self.doc.height, QImage.Format_Grayscale8)
            m.fill(0)
            q = QPainter(m)
            q.fillPath(path, QColor("white"))
            q.end()
            hole = F.mask_array(m) > 0.5
            L = self.doc.layer
            L.image = F.from_array(SM.inpaint(F.to_array(L.image), hole, 8))
        finally:
            QApplication.restoreOverrideCursor()
        self.doc.selection = None
        self.changed()

    # ---- masks and adjustment layers -----------------------------------------
    def painting_mask(self) -> bool:
        L = self.doc.layer
        return L.mask is not None and (self.mask_edit or bool(L.adjust))

    def mask_with_stroke(self, d: dict) -> QImage:
        L = self.doc.layer
        m = L.mask.convertToFormat(FMT)
        p = QPainter(m)
        self.doc.clip(p)
        p.setOpacity(d["opacity"])
        p.drawImage(0, 0, d["buffer"])
        p.end()
        return m.convertToFormat(QImage.Format_Grayscale8)

    def set_mask_edit(self, on: bool) -> None:
        self.mask_edit = on and self.doc.layer.mask is not None
        if hasattr(self, "mask_act"):
            self.mask_act.setChecked(self.mask_edit)
        self.refresh_layers()
        if self.mask_edit:
            self.statusBar().showMessage("Painting on the mask: black hides, white shows, grey half-shows. "
                                         "Press Ctrl+\\ to paint on the picture again.", 8000)

    def toggle_mask_edit(self) -> None:
        if self.doc.layer.mask is None:
            self.add_mask("reveal")
        else:
            self.set_mask_edit(not self.mask_edit)

    def add_mask_auto(self) -> None:
        self.add_mask("selection" if self.doc.selection is not None else "reveal")

    def add_mask(self, how: str) -> None:
        if self.doc.layer.adjust and self.doc.layer.mask is not None and how != "selection":
            self.set_mask_edit(True)
            return
        self.snapshot("Add Layer Mask")
        self.doc.add_mask(how)
        if how == "selection":
            self.doc.selection = None
        self.changed()
        self.set_mask_edit(True)

    def toggle_mask_on(self) -> None:
        L = self.doc.layer
        if L.mask is not None:
            self.snapshot("Mask Off" if L.mask_on else "Mask On")
            L.mask_on = not L.mask_on
            self.changed()

    def invert_layer_mask(self) -> None:
        L = self.doc.layer
        if L.mask is not None:
            self.snapshot("Invert Mask")
            L.mask = invert_mask(L.mask)
            self.changed()

    def apply_mask(self) -> None:
        L = self.doc.layer
        if L.mask is not None and not L.adjust:
            self.snapshot("Apply Mask")
            self.doc.apply_layer_mask()
            self.set_mask_edit(False)
            self.changed()

    def delete_mask(self) -> None:
        L = self.doc.layer
        if L.mask is not None:
            self.snapshot("Delete Mask")
            L.mask = None
            self.set_mask_edit(False)
            self.changed()

    def remove_background(self) -> None:
        if self.doc.layer.adjust:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            m = SM.select_subject(F.to_array(self.doc.layer.image))
        finally:
            QApplication.restoreOverrideCursor()
        if not m.any():
            self.statusBar().showMessage("No clear subject found.", 5000)
            return
        self.snapshot("Remove Background")
        a = np.ascontiguousarray(SM.smooth_mask(m, 2).astype(np.uint8) * 255)
        self.doc.layer.mask = QImage(a.data, a.shape[1], a.shape[0], a.shape[1], QImage.Format_Grayscale8).copy()
        self.doc.layer.mask_on = True
        self.changed()
        self.set_mask_edit(True)
        self.statusBar().showMessage("Background hidden with a mask: paint white to bring parts back, black to "
                                     "hide more. Layer > Layer Mask > Apply Mask makes it permanent.", 9000)

    def _adjust_layer_menu(self, title: str = ""):
        from PySide6.QtWidgets import QMenu
        menu = QMenu(title, self)
        for name in F.ADJUSTMENTS:
            menu.addAction(name, lambda n=name: self.new_adjustment_layer(n))
        return menu

    def new_adjustment_layer(self, name: str, values: dict | None = None) -> bool:
        fn, params = F.ADJUSTMENTS[name]
        self.snapshot("New " + name.rstrip("…") + " Layer")
        L = self.doc.add_adjustment(name, values if values is not None else {k: d for k, _l, _a, _b, d in params})
        self.doc.selection = None
        self.changed()
        if params and values is None:
            dlg = AdjLayerDialog(self, L, params)
            if dlg.exec() != QDialog.Accepted:
                self.undo()
                self.redo_stack.clear()
                self._history()
                return False
            L.adjust["values"] = dlg.values()
            self.changed()
        return True

    def edit_adjustment(self) -> None:
        L = self.doc.layer
        if not L.adjust:
            return
        params = F.ADJUSTMENTS[L.adjust["name"]][1]
        if not params:
            return
        old = dict(L.adjust["values"])
        self.snapshot("Edit " + L.adjust["name"].rstrip("…"))
        dlg = AdjLayerDialog(self, L, params)
        if dlg.exec() != QDialog.Accepted:
            L.adjust["values"] = old
            self.undo_stack.pop()
            self._history()
        else:
            L.adjust["values"] = dlg.values()
        self.changed()

    # ---- editing -----------------------------------------------------------
    def copy(self, merged: bool = False) -> None:
        self.clip_img = self.doc.copy_selected(merged)
        QApplication.clipboard().setImage(self.clip_img)

    def cut(self) -> None:
        self.copy()
        self.clear("Cut")

    def clear(self, label: str = "Clear") -> None:
        self.snapshot(label)
        self.doc.clear_selected()
        self.changed()

    def paste(self) -> None:
        img = QApplication.clipboard().image()
        if img.isNull():
            img = self.clip_img
        if img is None or img.isNull():
            return
        self.snapshot("Paste")
        r = self.doc.selection_bounds() if self.doc.selection is not None else None
        layer = blank(self.doc.width, self.doc.height)
        p = QPainter(layer)
        if r is not None:
            p.drawImage(r.topLeft(), img)
        else:
            p.drawImage((self.doc.width - img.width()) // 2, (self.doc.height - img.height()) // 2, img)
        p.end()
        self.doc.add_layer("Pasted", layer)
        self.doc.selection = None
        self.changed()

    def fill_selection(self, colour: QColor) -> None:
        self.snapshot("Fill")
        img = self.doc.layer.image.copy()
        p = QPainter(img)
        if self.doc.selection is None:
            p.fillRect(img.rect(), colour)
        else:
            p.setRenderHint(QPainter.Antialiasing)
            p.fillPath(self.doc.selection, colour)
        p.end()
        self.doc.layer.image = img
        self.changed()

    def stroke_selection(self) -> None:
        if self.doc.selection is None:
            return
        n, ok = QInputDialog.getInt(self, "Stroke", "Width (px):", 4, 1, 500)
        if not ok:
            return
        self.snapshot("Stroke")
        img = self.doc.layer.image.copy()
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.strokePath(self.doc.selection, QPen(self.fg, n, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.end()
        self.doc.layer.image = img
        self.changed()

    def bucket(self, pt: QPointF, contiguous: bool = True) -> None:
        x, y = int(pt.x()), int(pt.y())
        if not (0 <= x < self.doc.width and 0 <= y < self.doc.height):
            return
        self.snapshot("Paint Bucket")
        src = self.doc.composite() if self.sample_all.isChecked() else self.doc.layer.image
        m = F.fill_region(F.to_array(src), x, y, self.tol_spin.value(), contiguous)
        sel = F.mask_array(self.doc.mask())
        if sel is not None:
            m &= sel > 0.5
        a = F.to_array(self.doc.layer.image).astype(np.float32)
        col = np.array([self.fg.red(), self.fg.green(), self.fg.blue(), 255], np.float32)
        k = (self.opac_spin.value() / 100) * m[..., None]
        sa = a[..., 3:4] / 255
        out_a = k + sa * (1 - k)
        rgb = (col[:3] * k + a[..., :3] * sa * (1 - k)) / np.maximum(out_a, 1e-6)
        out = np.concatenate([rgb, out_a * 255], -1)
        self.doc.layer.image = F.from_array(np.clip(out.round(), 0, 255).astype(np.uint8))
        self.changed()

    def gradient(self, a: QPointF, b: QPointF) -> None:
        if (b - a).manhattanLength() < 2:
            return
        self.snapshot("Gradient")
        g = QLinearGradient(a, b)
        g.setColorAt(0, self.fg)
        g.setColorAt(1, self.bg)
        img = self.doc.layer.image.copy()
        p = QPainter(img)
        self.doc.clip(p)
        p.setOpacity(self.opac_spin.value() / 100)
        p.fillRect(img.rect(), g)
        p.end()
        self.doc.layer.image = img
        self.changed()

    def draw_shape(self, r: QRectF) -> None:
        self.snapshot("Shape")
        img = blank(self.doc.width, self.doc.height)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(r, self.fg)
        p.end()
        self.doc.add_layer("Shape", img)
        self.changed()

    def add_text(self, pt: QPointF) -> None:
        d = QDialog(self)
        d.setWindowTitle("Add Text")
        v = QVBoxLayout(d)
        ed = QPlainTextEdit()
        ed.setPlaceholderText("Type your text")
        v.addWidget(ed)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        v.addWidget(bb)
        if d.exec() != QDialog.Accepted or not ed.toPlainText().strip():
            return
        self.place_text(pt, ed.toPlainText())

    def place_text(self, pt: QPointF, text: str) -> None:
        self.snapshot("Text")
        img = blank(self.doc.width, self.doc.height)
        p = QPainter(img)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(self.font_box.currentFont())
        f.setPixelSize(self.font_size.value())
        p.setFont(f)
        p.setPen(self.fg)
        p.drawText(QRectF(pt.x(), pt.y(), self.doc.width * 2, self.doc.height * 2), Qt.AlignLeft | Qt.AlignTop, text)
        p.end()
        self.doc.add_layer("Text: " + text.splitlines()[0][:24], img)
        self.changed()

    def run_adjust(self, name: str, table: dict, values: dict | None = None) -> bool:
        fn, params = table[name]
        if not self.doc.layer.visible:
            self.statusBar().showMessage("Show the layer first", 3000)
            return False
        if params and values is None:
            dlg = AdjustDialog(self, name, fn, params)
            if dlg.exec() != QDialog.Accepted:
                self.canvas.update()
                return False
            values = dlg.values()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.snapshot(name.rstrip("…"))
            self.doc.layer.image = F.apply(self.doc.layer.image, fn, self.doc.mask(), **(values or {}))
        finally:
            QApplication.restoreOverrideCursor()
        self.changed()
        return True

    # ---- picture size -------------------------------------------------------
    def transform(self, label: str, fn) -> None:
        self.snapshot(label)
        fn()
        self.changed()
        self.canvas.fit()

    def apply_crop(self) -> None:
        r = self.canvas.crop_rect
        self.canvas.crop_rect = None
        if r is not None and r.width() >= 1 and r.height() >= 1:
            self.transform("Crop", lambda: self.doc.crop(r))
        self.statusBar().clearMessage()

    def crop_to_selection(self) -> None:
        if self.doc.selection is not None:
            r = self.doc.selection_bounds()
            self.transform("Crop", lambda: self.doc.crop(r))

    def image_size(self) -> None:
        d = QDialog(self)
        d.setWindowTitle("Image Size")
        f = QFormLayout(d)
        w, h = QSpinBox(), QSpinBox()
        for s, v in ((w, self.doc.width), (h, self.doc.height)):
            s.setRange(1, 20000)
            s.setValue(v)
            s.setSuffix(" px")
        keep = QCheckBox("Keep proportions")
        keep.setChecked(True)
        ratio = self.doc.height / self.doc.width
        w.valueChanged.connect(lambda v: keep.isChecked() and (h.blockSignals(True), h.setValue(round(v * ratio)),
                                                               h.blockSignals(False)))
        h.valueChanged.connect(lambda v: keep.isChecked() and (w.blockSignals(True), w.setValue(round(v / ratio)),
                                                               w.blockSignals(False)))
        f.addRow("Width:", w)
        f.addRow("Height:", h)
        f.addRow(keep)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() == QDialog.Accepted:
            self.transform("Image Size", lambda: self.doc.resize(w.value(), h.value()))

    def canvas_size_dialog(self) -> None:
        w, ok = QInputDialog.getInt(self, "Canvas Size", "Width (px):", self.doc.width, 1, 20000)
        if not ok:
            return
        h, ok = QInputDialog.getInt(self, "Canvas Size", "Height (px):", self.doc.height, 1, 20000)
        if ok:
            self.transform("Canvas Size", lambda: self.doc.canvas_size(w, h))

    # ---- files -----------------------------------------------------------
    def new(self) -> None:
        d = NewDialog(self)
        if d.exec() != QDialog.Accepted:
            return
        bg = {"White": QColor("white"), "Transparent": None, "Black": QColor("black"),
              "Background colour": self.bg}[d.bg.currentText()]
        w = PhotoWindow()
        w.doc = Photo.new(d.w.value(), d.h.value(), bg)
        w.refresh_layers()
        w.show()
        QTimer.singleShot(0, w.canvas.fit)
        _windows.append(w)

    def open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open", str(Path.home() / "Pictures"), OPEN_FILTER)
        if not path:
            return
        if self.path is None and not self.modified and not self.undo_stack:
            self.open_path(Path(path))
            self.refresh_layers()
            self.canvas.fit()
        else:
            w = PhotoWindow(path)
            w.show()
            _windows.append(w)

    def open_path(self, p: Path) -> bool:
        try:
            self.doc = Photo.load(p)
        except (PhotoError, OSError, ValueError, KeyError) as exc:
            QMessageBox.warning(self, APP, f"Could not open {p.name}:\n{exc}")
            return False
        self.path = p if p.suffix.lower() in (".myphoto", ".ora") else None
        self.untitled = p.stem
        self.export_path = None if self.path else p
        self.modified = False
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.canvas.invalidate()
        self._history()
        self.update_status()
        return True

    def place(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Place picture", str(Path.home() / "Pictures"), OPEN_FILTER)
        if path:
            self.place_file(Path(path))

    def place_file(self, p: Path) -> None:
        try:
            other = Photo.load(p)
        except (PhotoError, OSError, ValueError) as exc:
            QMessageBox.warning(self, APP, f"Could not open {p.name}:\n{exc}")
            return
        img = other.composite()
        s = min(1.0, self.doc.width / img.width(), self.doc.height / img.height())
        if s < 1:
            img = img.scaled(round(img.width() * s), round(img.height() * s), Qt.KeepAspectRatio,
                             Qt.SmoothTransformation)
        self.snapshot("Place")
        layer = blank(self.doc.width, self.doc.height)
        q = QPainter(layer)
        q.drawImage((self.doc.width - img.width()) // 2, (self.doc.height - img.height()) // 2, img)
        q.end()
        self.doc.add_layer(p.stem, layer)
        self.changed()

    def save(self) -> bool:
        if self.path is None:
            return self.save_as()
        return self.write(self.path)

    def save_as(self) -> bool:
        start = str(self.path or Path.home() / "Pictures" / (self.untitled + ".myphoto"))
        path, flt = QFileDialog.getSaveFileName(self, "Save As", start, SAVE_FILTER)
        if not path:
            return False
        p = Path(path)
        if p.suffix.lower() not in (".myphoto", ".ora"):
            p = p.with_suffix(".ora" if "ora" in flt else ".myphoto")
        return self.write(p)

    def write(self, p: Path) -> bool:
        try:
            self.doc.save(p)
        except (OSError, PhotoError) as exc:
            QMessageBox.warning(self, APP, f"Could not save {p.name}:\n{exc}")
            return False
        self.path = p
        self.modified = False
        self.statusBar().showMessage(f"Saved {p}", 4000)
        self._title()
        return True

    def export(self, path: str | None = None, quality: int | None = None) -> bool:
        if not path:
            start = str(getattr(self, "export_path", None) or Path.home() / "Pictures" / (self.untitled + ".png"))
            path, flt = QFileDialog.getSaveFileName(self, "Export As", start, EXPORT_FILTER)
            if not path:
                return False
            if not Path(path).suffix:
                path += "." + flt.split("*.")[1].rstrip(")")
        p = Path(path)
        if quality is None and p.suffix.lower() in (".jpg", ".jpeg", ".webp"):
            quality, ok = QInputDialog.getInt(self, "Export", "Quality (1–100):", 90, 1, 100)
            if not ok:
                return False
        try:
            self.doc.export(p, quality or 90)
        except (OSError, PhotoError) as exc:
            QMessageBox.warning(self, APP, str(exc))
            return False
        self.export_path = p
        self.statusBar().showMessage(f"Exported {p}", 4000)
        return True

    def closeEvent(self, e) -> None:
        if self.modified:
            r = QMessageBox.question(self, APP, f"Save changes to {self.path.name if self.path else self.untitled}?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel or (r == QMessageBox.Save and not self.save()):
                e.ignore()
                return
        e.accept()


_windows: list[PhotoWindow] = []


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    _look.apply(app, ACCENT, dark=True)
    app.setApplicationName(APP)
    app.setOrganizationName("Future OS")
    app.setDesktopFileName("future-photo")
    files = [a for a in argv[1:] if not a.startswith("-")]
    for f in files or [None]:
        w = PhotoWindow(f)
        w.show()
        _windows.append(w)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
