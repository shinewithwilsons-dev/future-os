"""Future Motion: animated titles, lower thirds, logo reveals and motion graphics (.mymotion)."""
from __future__ import annotations

import sys
import time
from pathlib import Path

from . import look as _look
from . import motiondoc as M
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QKeySequence, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDockWidget, QDoubleSpinBox, QFileDialog, QFontComboBox, QFormLayout, QGridLayout,
                               QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressDialog, QPushButton, QSpinBox, QToolBar, QToolButton,
                               QVBoxLayout, QWidget)

APP = "Future Motion"
ACCENT = "#7c4dff"
ROW_H = 26
NAME_W = 190


def _checker(p: QPainter, r: QRectF) -> None:
    p.fillRect(r, QColor("#9a9a9a"))
    s = 12
    y = r.top()
    row = 0
    while y < r.bottom():
        x = r.left() + (s if row % 2 else 0)
        while x < r.right():
            p.fillRect(QRectF(x, y, s, s).intersected(r), QColor("#b8b8b8"))
            x += 2 * s
        y += s
        row += 1


# ---------------------------------------------------------------- preview
class Viewer(QWidget):
    """The composition at the playhead; drag the selected layer to move it."""

    def __init__(self, win: "MotionWindow") -> None:
        super().__init__()
        self.win = win
        self.drag = None
        self.guides = True
        self.setMinimumSize(480, 270)
        self.setMouseTracking(True)

    def frame_rect(self) -> QRectF:
        c = self.win.comp
        s = min((self.width() - 24) / c.w, (self.height() - 24) / c.h)
        w, h = c.w * s, c.h * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def scale(self) -> float:
        return self.frame_rect().width() / self.win.comp.w

    def to_comp(self, pt: QPointF) -> QPointF:
        r = self.frame_rect()
        return (pt - r.topLeft()) / self.scale()

    def paintEvent(self, e) -> None:
        w = self.win
        c = w.comp
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#1a1a1f"))
        r = self.frame_rect()
        if not c.bg:
            _checker(p, r)
        dpr = self.devicePixelRatioF()
        img = c.render(w.t, self.scale() * dpr)
        img.setDevicePixelRatio(dpr)
        p.drawImage(r.topLeft(), img)
        p.setRenderHint(QPainter.Antialiasing)
        if self.guides and not w.playing:
            p.setPen(QPen(QColor(255, 255, 255, 50), 1, Qt.DashLine))
            for k in (0.05, 0.1):              # title-safe and action-safe areas
                p.drawRect(r.adjusted(r.width() * k, r.height() * k, -r.width() * k, -r.height() * k))
        L = w.selected()
        if L and L.visible and L.start <= w.t <= L.end and not w.playing:
            b = c.layer_bounds(L, w.t)
            s = self.scale()
            vr = QRectF(r.x() + b.x() * s, r.y() + b.y() * s, b.width() * s, b.height() * s)
            p.save()
            p.translate(vr.center())
            p.rotate(L.value("rotation", w.t))
            p.translate(-vr.center())
            p.setPen(QPen(QColor(ACCENT), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRect(vr)
            p.restore()
        # motion path of the selected layer
        if L and (L.props["x"].animated or L.props["y"].animated) and not w.playing:
            pts = []
            for i in range(61):
                t = L.start + (min(L.end, c.duration) - L.start) * i / 60
                pts.append(r.topLeft() + QPointF(L.value("x", t), L.value("y", t)) * self.scale())
            p.setPen(QPen(QColor(124, 77, 255, 150), 1, Qt.DotLine))
            p.drawPolyline(QPolygonF(pts))
            for kt in L.key_times():
                pt = r.topLeft() + QPointF(L.value("x", kt), L.value("y", kt)) * self.scale()
                p.setBrush(QColor(ACCENT))
                p.drawEllipse(pt, 3, 3)
        p.setPen(QColor("#888"))
        p.drawText(QRectF(r.x(), r.bottom() + 2, r.width(), 18), Qt.AlignRight,
                   f"{c.w} × {c.h} · {c.fps} fps" + ("" if c.bg else " · transparent"))

    def hit(self, pt: QPointF) -> M.MLayer | None:
        w = self.win
        cp = self.to_comp(pt)
        for L in reversed(w.comp.layers):
            if L.visible and L.kind != "solid" and L.start <= w.t <= L.end and w.comp.layer_bounds(L, w.t).contains(cp):
                return L
        return None

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return
        L = self.hit(e.position())
        sel = self.win.selected()
        if sel and sel.visible and self.win.comp.layer_bounds(sel, self.win.t).contains(self.to_comp(e.position())):
            L = sel
        self.win.select(L)
        if L:
            self.drag = {"layer": L, "start": self.to_comp(e.position()), "x": L.value("x", self.win.t),
                         "y": L.value("y", self.win.t), "moved": False}

    def mouseMoveEvent(self, e) -> None:
        d = self.drag
        if not d:
            self.setCursor(Qt.SizeAllCursor if self.hit(e.position()) else Qt.ArrowCursor)
            return
        delta = self.to_comp(e.position()) - d["start"]
        nx, ny = d["x"] + delta.x(), d["y"] + delta.y()
        c = self.win.comp
        if not e.modifiers() & Qt.AltModifier:          # snap to the centre lines
            if abs(nx - c.w / 2) < 8 / self.scale():
                nx = c.w / 2
            if abs(ny - c.h / 2) < 8 / self.scale():
                ny = c.h / 2
        L = d["layer"]
        L.props["x"].set(self.win.t, round(nx, 1))
        L.props["y"].set(self.win.t, round(ny, 1))
        d["moved"] = True
        self.update()
        self.win.timeline.update()

    def mouseReleaseEvent(self, e) -> None:
        d, self.drag = self.drag, None
        if d and d["moved"]:
            self.win.changed("Move")
            self.win.load_props()

    def mouseDoubleClickEvent(self, e) -> None:
        L = self.hit(e.position())
        if L and L.kind == "text":
            self.win.text_edit.setFocus()
            self.win.text_edit.selectAll()


# ---------------------------------------------------------------- timeline
class Timeline(QWidget):
    """Layer bars and keyframe diamonds. Drag a bar to move it in time, its ends to trim, diamonds to retime."""

    def __init__(self, win: "MotionWindow") -> None:
        super().__init__()
        self.win = win
        self.drag = None
        self.sel_key: tuple[str, float] | None = None
        self.setMinimumHeight(170)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)

    def pps(self) -> float:
        return max(10.0, (self.width() - NAME_W - 16) / max(self.win.comp.duration, 0.5))

    def x_of(self, t: float) -> float:
        return NAME_W + 8 + t * self.pps()

    def t_of(self, x: float) -> float:
        return max(0.0, min(self.win.comp.duration, (x - NAME_W - 8) / self.pps()))

    def rows(self) -> list[M.MLayer]:
        return list(reversed(self.win.comp.layers))     # top layer first

    def sizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(800, 30 + ROW_H * max(4, len(self.win.comp.layers)))

    def paintEvent(self, e) -> None:
        w = self.win
        c = w.comp
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#1e1e24"))
        # ruler
        p.fillRect(QRectF(0, 0, self.width(), 24), QColor("#26262e"))
        step = next(s for s in (0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60) if s * self.pps() >= 50)
        t = 0.0
        p.setPen(QColor("#9e9e9e"))
        f = p.font()
        f.setPointSizeF(7.5)
        p.setFont(f)
        while t <= c.duration + 1e-6:
            x = self.x_of(t)
            p.setPen(QColor("#4a4a55"))
            p.drawLine(QPointF(x, 16), QPointF(x, self.height()))
            p.setPen(QColor("#9e9e9e"))
            p.drawText(QPointF(x + 3, 13), f"{t:g}s")
            t += step
        for i, L in enumerate(self.rows()):
            y = 24 + i * ROW_H
            selected = L is w.selected()
            p.fillRect(QRectF(0, y, self.width(), ROW_H), QColor("#2c2a3a" if selected else ("#22222a" if i % 2 else "#202027")))
            p.setPen(QColor("#e0e0e0" if L.visible else "#666"))
            p.drawText(QRectF(26, y, NAME_W - 30, ROW_H), Qt.AlignVCenter, L.name)
            p.drawText(QRectF(6, y, 18, ROW_H), Qt.AlignCenter, "●" if L.visible else "○")
            bar = QRectF(self.x_of(L.start), y + 5, self.x_of(min(L.end, c.duration)) - self.x_of(L.start), ROW_H - 10)
            col = QColor(ACCENT if selected else "#5c4a8f")
            col.setAlpha(200 if L.visible else 80)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(bar, 3, 3)
            for kt in L.key_times():
                kx = self.x_of(kt)
                on = self.sel_key == (L.id, kt)
                p.setBrush(QColor("#ffd54f" if on else "#ffffff"))
                p.setPen(QPen(QColor("#111"), 1))
                p.drawPolygon(QPolygonF([QPointF(kx, y + 6), QPointF(kx + 6, y + ROW_H / 2), QPointF(kx, y + ROW_H - 6),
                                         QPointF(kx - 6, y + ROW_H / 2)]))
        x = self.x_of(w.t)
        p.setPen(QPen(QColor("#ff5252"), 2))
        p.drawLine(QPointF(x, 0), QPointF(x, self.height()))

    def at(self, pos: QPointF):
        if pos.y() < 24:
            return "ruler", None, None
        i = int((pos.y() - 24) // ROW_H)
        rows = self.rows()
        if not 0 <= i < len(rows):
            return "empty", None, None
        L = rows[i]
        if pos.x() < 24:
            return "eye", L, None
        if pos.x() < NAME_W:
            return "name", L, None
        for kt in L.key_times():
            if abs(pos.x() - self.x_of(kt)) <= 6:
                return "key", L, kt
        if abs(pos.x() - self.x_of(L.start)) <= 5:
            return "start", L, None
        if abs(pos.x() - self.x_of(min(L.end, self.win.comp.duration))) <= 5:
            return "end", L, None
        if self.x_of(L.start) < pos.x() < self.x_of(L.end):
            return "bar", L, None
        return "lane", L, None

    def mousePressEvent(self, e) -> None:
        pos = e.position()
        kind, L, kt = self.at(pos)
        w = self.win
        self.sel_key = None
        if kind == "ruler" or kind == "lane" or kind == "empty":
            w.seek(self.t_of(pos.x()))
            if L:
                w.select(L)
            self.drag = {"kind": "scrub"}
            return
        w.select(L)
        if kind == "eye":
            L.visible = not L.visible
            w.changed("Show/hide")
            return
        if kind == "key":
            self.sel_key = (L.id, kt)
            w.seek(kt)
        self.drag = {"kind": kind, "layer": L, "x": pos.x(), "key": kt, "start": L.start, "end": L.end,
                     "keys": {n: [list(k) for k in p.keys] for n, p in L.props.items()}, "moved": False}
        self.update()

    def mouseMoveEvent(self, e) -> None:
        pos = e.position()
        d = self.drag
        if not d:
            kind = self.at(pos)[0]
            self.setCursor({"start": Qt.SizeHorCursor, "end": Qt.SizeHorCursor, "bar": Qt.OpenHandCursor,
                            "key": Qt.PointingHandCursor}.get(kind, Qt.ArrowCursor))
            return
        w = self.win
        if d["kind"] == "scrub":
            w.seek(self.t_of(pos.x()))
            return
        dt = (pos.x() - d["x"]) / self.pps()
        fps = w.comp.fps
        dt = round(dt * fps) / fps                              # whole frames
        L = d["layer"]
        dur = w.comp.duration
        if d["kind"] == "bar":
            dt = max(-d["start"], min(dt, dur - min(d["end"], dur)))
            L.start, L.end = d["start"] + dt, d["end"] + dt
            for n, keys in d["keys"].items():                   # keyframes travel with the bar
                L.props[n].keys = [[k[0] + dt, k[1], k[2]] for k in keys]
        elif d["kind"] == "start":
            L.start = max(0.0, min(d["start"] + dt, L.end - 1 / fps))
        elif d["kind"] == "end":
            L.end = max(L.start + 1 / fps, min(d["end"] + dt, dur))
        elif d["kind"] == "key":
            nt = max(0.0, min(dur, d["key"] + dt))
            for n, keys in d["keys"].items():
                L.props[n].keys = sorted([[nt if abs(k[0] - d["key"]) < 1e-6 else k[0], k[1], k[2]] for k in keys],
                                         key=lambda k: k[0])
            self.sel_key = (L.id, nt)
            w.t = nt
        d["moved"] = d["moved"] or abs(pos.x() - d["x"]) > 2
        w.viewer.update()
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        d, self.drag = self.drag, None
        if d and d.get("moved"):
            self.win.changed("Retime")
            self.win.load_props()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.sel_key:
            L = self.win.comp.find(self.sel_key[0])
            if L:
                for p in L.props.values():
                    p.remove_key(self.sel_key[1])
                self.sel_key = None
                self.win.changed("Delete keyframe")
                self.win.load_props()
            return
        super().keyPressEvent(e)


# ---------------------------------------------------------------- dialogs
class NewDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("New animation")
        f = QFormLayout(self)
        self.tpl = QComboBox()
        for k, label in M.TEMPLATES.items():
            self.tpl.addItem(label, k)
        f.addRow("Start from", self.tpl)
        self.size = QComboBox()
        for label, wh in (("Full HD 1920 × 1080", (1920, 1080)), ("4K 3840 × 2160", (3840, 2160)),
                          ("HD 1280 × 720", (1280, 720)), ("Square 1080 × 1080", (1080, 1080)),
                          ("Vertical 1080 × 1920", (1080, 1920))):
            self.size.addItem(label, wh)
        f.addRow("Size (blank only)", self.size)
        self.fps = QComboBox()
        self.fps.addItems(["24", "25", "30", "50", "60"])
        self.fps.setCurrentText("30")
        f.addRow("Frames per second", self.fps)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def comp(self) -> M.Comp:
        k = self.tpl.currentData()
        c = M.template(k)
        if k == "blank":
            c.w, c.h = self.size.currentData()
        c.fps = int(self.fps.currentText())
        return c


# ---------------------------------------------------------------- main window
class MotionWindow(QMainWindow):
    def __init__(self, path: str | None = None, template: str = "title") -> None:
        super().__init__()
        self.comp = M.template(template)
        self.path: Path | None = None
        self.modified = False
        self.t = 0.0
        self.sel_id: str | None = None
        self.playing = False
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self._loading = False
        self.play_timer = QTimer(self)
        self.play_timer.setInterval(15)
        self.play_timer.timeout.connect(self.tick)
        self.viewer = Viewer(self)
        self.timeline = Timeline(self)
        self.setCentralWidget(self.viewer)
        self._build()
        self.resize(1500, 920)
        if path:
            self.open_file(path)
        else:
            self.undo_stack = [self.comp.snapshot()]
            if self.comp.layers:
                self.select(self.comp.layers[-1])
            self.seek(min(1.5, self.comp.duration))
        self.update_title()

    # ---------------------------------------------------------------- UI
    def _build(self) -> None:
        mb = self.menuBar()
        fm = mb.addMenu("&File")
        self._act(fm, "New…", self.new_dialog, QKeySequence.New)
        self._act(fm, "Open…", self.open_dialog, QKeySequence.Open)
        self._act(fm, "Save", self.save, QKeySequence.Save)
        self._act(fm, "Save as…", self.save_as, QKeySequence.SaveAs)
        fm.addSeparator()
        self._act(fm, "Export video…", self.export_dialog, "Ctrl+M")
        self._act(fm, "Export this frame as PNG…", self.export_frame)
        fm.addSeparator()
        self._act(fm, "Animation settings…", self.settings_dialog, "Ctrl+K")
        em = mb.addMenu("&Edit")
        self._act(em, "Undo", self.undo, QKeySequence.Undo)
        self._act(em, "Redo", self.redo, QKeySequence.Redo)
        em.addSeparator()
        self._act(em, "Duplicate layer", self.duplicate, "Ctrl+D")
        self._act(em, "Delete layer", self.delete_layer, "Ctrl+Delete")
        self._act(em, "Bring forward", lambda: self.restack(1), "Ctrl+]")
        self._act(em, "Send backward", lambda: self.restack(-1), "Ctrl+[")
        self._act(em, "Split layer at playhead", self.split_layer, "Ctrl+Shift+D")
        lm = mb.addMenu("&Layer")
        for label, kind in (("Text", "text"), ("Rectangle", "rect"), ("Ellipse", "ellipse"), ("Star", "star"),
                            ("Background colour", "solid")):
            self._act(lm, f"New {label.lower()}", lambda k=kind: self.add_layer(k))
        self._act(lm, "New picture…", self.add_picture)
        am = mb.addMenu("&Animate")
        inm = am.addMenu("Animate in (at the playhead)")
        for n in M.PRESETS_IN:
            self._act(inm, n, lambda n=n: self.preset(n))
        outm = am.addMenu("Animate out (ending at the playhead)")
        for n in M.PRESETS_OUT:
            self._act(outm, n, lambda n=n: self.preset(n))
        am.addSeparator()
        self._act(am, "Keyframe everything at the playhead", self.key_all, "K")
        self._act(am, "Remove all animation from layer", self.clear_animation)
        self._act(am, "Previous keyframe", lambda: self.jump_key(-1), "J")
        self._act(am, "Next keyframe", lambda: self.jump_key(1), "L")
        vm = mb.addMenu("&View")
        g = self._act(vm, "Safe-area guides", self.toggle_guides)
        g.setCheckable(True)
        g.setChecked(True)

        tb = QToolBar("Main")
        tb.setMovable(False)
        self.addToolBar(tb)
        for label, tip, fn in (("T", "Add text", lambda: self.add_layer("text")),
                               ("▭", "Add rectangle", lambda: self.add_layer("rect")),
                               ("◯", "Add ellipse", lambda: self.add_layer("ellipse")),
                               ("★", "Add star", lambda: self.add_layer("star")),
                               ("🖼", "Add picture", self.add_picture)):
            a = QAction(label, self)
            a.setToolTip(tip)
            a.triggered.connect(fn)
            tb.addAction(a)
        tb.addSeparator()
        self.preset_btn = QToolButton()
        self.preset_btn.setText("✦ Animate")
        self.preset_btn.setPopupMode(QToolButton.InstantPopup)
        self.preset_btn.setMenu(am)
        tb.addWidget(self.preset_btn)
        tb.addSeparator()
        self._tb(tb, "⏮", "Start (Home)", lambda: self.seek(0), "Home")
        self._tb(tb, "◀|", "Back one frame (,)", lambda: self.seek(self.t - 1 / self.comp.fps), ",")
        self.play_act = self._tb(tb, "▶", "Play / pause (Space)", self.toggle_play, "Space")
        self._tb(tb, "|▶", "Forward one frame (.)", lambda: self.seek(self.t + 1 / self.comp.fps), ".")
        self._tb(tb, "⏭", "End (End)", lambda: self.seek(self.comp.duration), "End")
        self.loop = QCheckBox("Loop")
        self.loop.setChecked(True)
        tb.addWidget(self.loop)
        self.clock = QLabel()
        self.clock.setObjectName("clock")
        tb.addWidget(self.clock)
        sp = QWidget()
        sp.setSizePolicy(sp.sizePolicy().horizontalPolicy().Expanding, sp.sizePolicy().verticalPolicy())
        tb.addWidget(sp)
        exp = QPushButton("Export video…")
        exp.setObjectName("primary")
        exp.clicked.connect(self.export_dialog)
        tb.addWidget(exp)

        tl = QDockWidget("Timeline", self)
        tl.setObjectName("timeline")
        tl.setWidget(self.timeline)
        tl.setFeatures(QDockWidget.DockWidgetMovable)
        self.addDockWidget(Qt.BottomDockWidgetArea, tl)

        # properties
        pw = QWidget()
        pv = QVBoxLayout(pw)
        pv.setContentsMargins(8, 8, 8, 8)
        self.layer_list = QListWidget()
        self.layer_list.setMaximumHeight(150)
        self.layer_list.currentRowChanged.connect(self._list_pick)
        pv.addWidget(QLabel("Layers (top first)"))
        pv.addWidget(self.layer_list)
        form = QFormLayout()
        self.name_edit = QPlainTextEdit()
        self.text_edit = QPlainTextEdit()
        self.text_edit.setMaximumHeight(64)
        self.text_edit.textChanged.connect(lambda: self.set_field("text", self.text_edit.toPlainText()))
        form.addRow("Text", self.text_edit)
        self.font_box = QFontComboBox()
        self.font_box.currentFontChanged.connect(lambda f: self.set_field("font", f.family()))
        form.addRow("Font", self.font_box)
        row = QHBoxLayout()
        self.size_spin = QSpinBox()
        self.size_spin.setRange(4, 2000)
        self.size_spin.valueChanged.connect(lambda v: self.set_field("size", float(v)))
        self.bold = QCheckBox("Bold")
        self.bold.toggled.connect(lambda on: self.set_field("bold", on))
        self.italic = QCheckBox("Italic")
        self.italic.toggled.connect(lambda on: self.set_field("italic", on))
        row.addWidget(self.size_spin)
        row.addWidget(self.bold)
        row.addWidget(self.italic)
        form.addRow("Size", row)
        self.align = QComboBox()
        self.align.addItems(["left", "centre", "right"])
        self.align.currentTextChanged.connect(lambda v: self.set_field("align", v))
        form.addRow("Align", self.align)
        row = QHBoxLayout()
        self.wspin, self.hspin = QSpinBox(), QSpinBox()
        for s, key in ((self.wspin, "w"), (self.hspin, "h")):
            s.setRange(1, 8000)
            s.valueChanged.connect(lambda v, k=key: self.set_field(k, float(v)))
            row.addWidget(s)
        form.addRow("Width × height", row)
        self.radius = QSpinBox()
        self.radius.setRange(0, 2000)
        self.radius.valueChanged.connect(lambda v: self.set_field("radius", float(v)))
        form.addRow("Corner radius", self.radius)
        self.points = QSpinBox()
        self.points.setRange(3, 24)
        self.points.valueChanged.connect(lambda v: self.set_field("points", v))
        form.addRow("Star points", self.points)
        self.colour_btns = {}
        crow = QGridLayout()
        for i, (key, label) in enumerate((("colour", "Text colour"), ("fill", "Fill"), ("fill2", "Gradient to"),
                                          ("stroke", "Outline"))):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=key: self.pick_colour(k))
            self.colour_btns[key] = b
            crow.addWidget(b, i // 2, i % 2)
        form.addRow("Colours", crow)
        row = QHBoxLayout()
        self.stroke_w = QDoubleSpinBox()
        self.stroke_w.setRange(0, 200)
        self.stroke_w.valueChanged.connect(lambda v: self.set_field("stroke_w", v))
        self.shadow = QCheckBox("Shadow")
        self.shadow.toggled.connect(lambda on: self.set_field("shadow", on))
        row.addWidget(QLabel("Outline width"))
        row.addWidget(self.stroke_w)
        row.addWidget(self.shadow)
        form.addRow("", row)
        row = QHBoxLayout()
        self.start_spin, self.end_spin = QDoubleSpinBox(), QDoubleSpinBox()
        for s, key in ((self.start_spin, "start"), (self.end_spin, "end")):
            s.setRange(0, 3600)
            s.setDecimals(2)
            s.setSuffix(" s")
            s.setSingleStep(0.1)
            s.valueChanged.connect(lambda v, k=key: self.set_field(k, v))
            row.addWidget(s)
        form.addRow("Shown from / to", row)
        pv.addLayout(form)
        pv.addWidget(QLabel("Animation — ◆ adds a keyframe here; after that, changes make keyframes"))
        grid = QGridLayout()
        self.prop_spins: dict[str, QDoubleSpinBox] = {}
        self.key_btns: dict[str, QToolButton] = {}
        for i, name in enumerate(M.PROPS):
            kb = QToolButton()
            kb.setText("◇")
            kb.setCheckable(True)
            kb.setToolTip("Keyframe at the playhead (click again to remove it)")
            kb.clicked.connect(lambda _=False, n=name: self.toggle_key(n))
            sp = QDoubleSpinBox()
            sp.setRange(-100000, 100000)
            sp.setDecimals(1)
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(lambda v, n=name: self.prop_edited(n, v))
            grid.addWidget(kb, i, 0)
            grid.addWidget(QLabel(M.PROP_LABELS[name]), i, 1)
            grid.addWidget(sp, i, 2)
            self.prop_spins[name] = sp
            self.key_btns[name] = kb
        pv.addLayout(grid)
        row = QHBoxLayout()
        row.addWidget(QLabel("Easing after this keyframe"))
        self.ease_box = QComboBox()
        self.ease_box.addItems(M.EASES)
        self.ease_box.activated.connect(lambda _: self.set_ease(self.ease_box.currentText()))
        row.addWidget(self.ease_box, 1)
        pv.addLayout(row)
        pv.addStretch(1)
        dock = QDockWidget("Layer", self)
        dock.setObjectName("props")
        dock.setWidget(pw)
        dock.setFeatures(QDockWidget.DockWidgetMovable)
        dock.setMinimumWidth(340)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background:#202027; color:#e6e6e6; }}
            QMenuBar {{ background:#18181d; }} QMenuBar::item:selected, QMenu::item:selected {{ background:{ACCENT}; }}
            QMenu {{ background:#26262e; border:1px solid #3a3a44; }}
            QToolBar {{ background:#18181d; border:0; padding:4px; spacing:4px; }}
            QToolBar QToolButton {{ min-width:28px; min-height:26px; font-size:13pt; border-radius:4px; }}
            QToolButton:hover {{ background:#33333d; }} QToolButton:checked {{ background:{ACCENT}; color:#fff; }}
            QDockWidget::title {{ background:#18181d; padding:5px; }}
            QListWidget, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QFontComboBox {{
                background:#2b2b34; border:1px solid #3d3d48; border-radius:3px; padding:2px; }}
            QListWidget::item:selected {{ background:{ACCENT}; }}
            QPushButton {{ background:#2f2f39; border:1px solid #43434f; border-radius:4px; padding:5px 10px; }}
            QPushButton#primary {{ background:{ACCENT}; border:0; font-weight:600; }}
            #clock {{ font-family:'JetBrains Mono','DejaVu Sans Mono',monospace; font-size:13pt; color:#b39dff;
                      background:#111; padding:2px 10px; border-radius:4px; }}
        """)

    def _act(self, menu, text, fn, key=None) -> QAction:
        a = QAction(text, self)
        if key:
            a.setShortcut(QKeySequence(key))
        a.triggered.connect(fn)
        menu.addAction(a)
        return a

    def _tb(self, tb, text, tip, fn, key=None) -> QAction:
        a = QAction(text, self)
        a.setToolTip(tip)
        if key:
            a.setShortcut(QKeySequence(key))
        a.triggered.connect(fn)
        tb.addAction(a)
        return a

    # ---------------------------------------------------------------- state
    def selected(self) -> M.MLayer | None:
        return self.comp.find(self.sel_id) if self.sel_id else None

    def select(self, L: M.MLayer | None) -> None:
        self.sel_id = L.id if L else None
        self.refresh_list()
        self.load_props()
        self.viewer.update()
        self.timeline.update()

    def refresh_list(self) -> None:
        self.layer_list.blockSignals(True)
        self.layer_list.clear()
        for L in reversed(self.comp.layers):
            it = QListWidgetItem(("" if L.visible else "◌ ") + L.name)
            it.setData(Qt.UserRole, L.id)
            self.layer_list.addItem(it)
            if L.id == self.sel_id:
                self.layer_list.setCurrentItem(it)
        self.layer_list.blockSignals(False)
        self.timeline.setMinimumHeight(30 + ROW_H * max(4, len(self.comp.layers)))

    def _list_pick(self, row: int) -> None:
        if row >= 0:
            self.select(self.comp.find(self.layer_list.item(row).data(Qt.UserRole)))

    def load_props(self) -> None:
        L = self.selected()
        self._loading = True
        widgets = [self.text_edit, self.font_box, self.size_spin, self.bold, self.italic, self.align, self.wspin,
                   self.hspin, self.radius, self.points, self.stroke_w, self.shadow, self.start_spin, self.end_spin,
                   self.ease_box, *self.prop_spins.values(), *self.key_btns.values(), *self.colour_btns.values()]
        for wdg in widgets:
            wdg.setEnabled(L is not None)
        if L:
            is_text = L.kind == "text"
            shown = L.text if is_text else ""
            if self.text_edit.toPlainText() != shown:
                self.text_edit.setPlainText(shown)
            for wdg in (self.text_edit, self.font_box, self.size_spin, self.bold, self.italic, self.align):
                wdg.setEnabled(is_text)
            self.colour_btns["colour"].setEnabled(is_text)
            self.colour_btns["fill"].setEnabled(not is_text and L.kind != "image")
            self.font_box.setCurrentFont(M.Comp.font_for(L))
            self.size_spin.setValue(int(L.size))
            self.bold.setChecked(L.bold)
            self.italic.setChecked(L.italic)
            self.align.setCurrentText(L.align)
            self.wspin.setValue(int(L.w))
            self.hspin.setValue(int(L.h))
            for wdg in (self.wspin, self.hspin):
                wdg.setEnabled(not is_text)
            self.radius.setValue(int(L.radius))
            self.radius.setEnabled(L.kind in ("rect", "solid"))
            self.points.setValue(L.points)
            self.points.setEnabled(L.kind == "star")
            self.stroke_w.setValue(L.stroke_w)
            self.shadow.setChecked(L.shadow)
            self.start_spin.setValue(L.start)
            self.end_spin.setValue(L.end)
            for key, b in self.colour_btns.items():
                col = getattr(L, key)
                b.setStyleSheet(f"background:{col}; color:{'#000' if col and QColor(col).lightness() > 140 else '#fff'};"
                                if col else "")
            ease = None
            for name in M.PROPS:
                pr = L.props[name]
                self.prop_spins[name].setValue(pr.at(self.t))
                k = pr.key_index(self.t)
                self.key_btns[name].setChecked(k >= 0)
                self.key_btns[name].setText("◆" if k >= 0 else ("◈" if pr.animated else "◇"))
                if k >= 0 and ease is None:
                    ease = pr.keys[k][2]
            self.ease_box.setEnabled(ease is not None)
            if ease:
                self.ease_box.setCurrentText(ease)
        self._loading = False

    def update_clock(self) -> None:
        f = int(round(self.t * self.comp.fps))
        self.clock.setText(f"{self.t:05.2f} s  ·  frame {f}")

    def seek(self, t: float) -> None:
        self.t = max(0.0, min(self.comp.duration, round(t * self.comp.fps) / self.comp.fps))
        self.update_clock()
        if not self.playing:
            self.load_props()
        self.viewer.update()
        self.timeline.update()

    def changed(self, what: str = "") -> None:
        self.modified = True
        self.undo_stack.append(self.comp.snapshot())
        del self.undo_stack[:-80]
        self.redo_stack.clear()
        self.refresh_list()
        self.viewer.update()
        self.timeline.update()
        self.update_title()

    def _restore(self, snap: dict) -> None:
        self.comp.restore(snap)
        if not self.selected():
            self.sel_id = None
        self.modified = True
        self.refresh_list()
        self.load_props()
        self.viewer.update()
        self.timeline.update()
        self.update_title()

    def undo(self) -> None:
        if len(self.undo_stack) > 1:
            self.redo_stack.append(self.undo_stack.pop())
            self._restore(self.undo_stack[-1])

    def redo(self) -> None:
        if self.redo_stack:
            snap = self.redo_stack.pop()
            self.undo_stack.append(snap)
            self._restore(snap)

    def update_title(self) -> None:
        name = self.path.name if self.path else "Untitled"
        self.setWindowTitle(f"{'• ' if self.modified else ''}{name} — {APP}")

    # ---------------------------------------------------------------- editing
    def set_field(self, key: str, value) -> None:
        L = self.selected()
        if self._loading or not L or getattr(L, key) == value:
            return
        setattr(L, key, value)
        if key in ("start", "end") and L.end <= L.start:
            L.end = L.start + 1 / self.comp.fps
        if key == "text":
            L.name = (value.split("\n")[0][:24] or "Text")
            self.modified = True
            self.refresh_list()
            self.viewer.update()
            self.timeline.update()
            self._text_timer = getattr(self, "_text_timer", None) or QTimer(self, singleShot=True, interval=600,
                                                                            timeout=lambda: self.changed("Text"))
            self._text_timer.start()
            return
        self.changed(key)

    def pick_colour(self, key: str) -> None:
        L = self.selected()
        if not L:
            return
        dlg = QColorDialog(QColor(getattr(L, key) or "#ffffff"), self)
        bb = dlg.findChild(QDialogButtonBox)
        cleared = []
        if bb and key in ("fill", "fill2", "stroke"):
            b = bb.addButton("None", QDialogButtonBox.ResetRole)
            b.clicked.connect(lambda: (cleared.append(1), dlg.accept()))
        if dlg.exec():
            setattr(L, key, "" if cleared else dlg.currentColor().name())
            if key == "stroke" and not cleared and L.stroke_w == 0:
                L.stroke_w = 4
            self.changed("Colour")
            self.load_props()

    def prop_edited(self, name: str, v: float) -> None:
        L = self.selected()
        if self._loading or not L:
            return
        L.props[name].set(self.t, v)
        self.changed(name)
        self.load_props()

    def toggle_key(self, name: str) -> None:
        L = self.selected()
        if not L:
            return
        pr = L.props[name]
        if pr.key_index(self.t) >= 0:
            pr.remove_key(self.t)
        else:
            pr.add_key(self.t)
        self.changed("Keyframe")
        self.load_props()

    def key_all(self) -> None:
        L = self.selected()
        if L:
            for pr in L.props.values():
                pr.add_key(self.t)
            self.changed("Keyframe")
            self.load_props()

    def set_ease(self, kind: str) -> None:
        L = self.selected()
        if not L:
            return
        for pr in L.props.values():
            i = pr.key_index(self.t)
            if i >= 0:
                pr.keys[i][2] = kind
        self.changed("Easing")

    def clear_animation(self) -> None:
        L = self.selected()
        if L:
            for pr in L.props.values():
                if pr.keys:
                    pr.value = pr.at(self.t)
                    pr.keys = []
            self.changed("Remove animation")
            self.load_props()

    def jump_key(self, d: int) -> None:
        L = self.selected()
        times = L.key_times() if L else sorted({t for x in self.comp.layers for t in x.key_times()})
        if d < 0:
            prev = [t for t in times if t < self.t - 1e-6]
            if prev:
                self.seek(prev[-1])
        else:
            nxt = [t for t in times if t > self.t + 1e-6]
            if nxt:
                self.seek(nxt[0])

    def preset(self, name: str) -> None:
        L = self.selected()
        if not L:
            QMessageBox.information(self, APP, "Pick a layer first.")
            return
        t = self.t
        if name in M.PRESETS_OUT and t < 0.2:
            t = min(L.end, self.comp.duration)
        t = max(L.start, min(t, min(L.end, self.comp.duration)))     # keep the animation inside the layer
        M.apply_preset(self.comp, L, name, t)
        self.changed(name)
        self.load_props()

    def add_layer(self, kind: str) -> M.MLayer:
        c = self.comp
        kw = {}
        if kind == "text":
            kw = {"text": "Your text", "size": round(c.h / 10)}
        elif kind in ("rect", "ellipse", "star"):
            s = round(min(c.w, c.h) / 3)
            kw = {"w": s * (1.6 if kind == "rect" else 1), "h": s, "fill": ACCENT if kind != "star" else "#ffb74d"}
        elif kind == "solid":
            kw = {"fill": "#14161c"}
        L = c.add(kind, start=self.t if self.t < c.duration - 0.5 else 0.0, **kw)
        self.changed("Add " + kind)
        self.select(L)
        if kind == "text":
            self.text_edit.setFocus()
            self.text_edit.selectAll()
        return L

    def add_picture(self, path: str | None = None) -> M.MLayer | None:
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Add picture", str(Path.home() / "Pictures"),
                                                  "Pictures (*.png *.jpg *.jpeg *.webp *.svg *.bmp *.gif)")
            if not path:
                return None
        try:
            key = self.comp.add_media(path)
        except (M.MotionError, OSError) as e:
            QMessageBox.warning(self, APP, str(e))
            return None
        img = self.comp.image(key)
        c = self.comp
        s = min(1.0, c.w * 0.6 / img.width(), c.h * 0.6 / img.height())
        L = c.add("image", image=key, w=round(img.width() * s), h=round(img.height() * s), name=Path(path).stem[:24])
        self.changed("Add picture")
        self.select(L)
        return L

    def duplicate(self) -> None:
        L = self.selected()
        if L:
            n = M.duplicate_layer(self.comp, L)
            n.props["x"].set(self.t, n.value("x", self.t) + 30)
            n.props["y"].set(self.t, n.value("y", self.t) + 30)
            self.changed("Duplicate")
            self.select(n)

    def delete_layer(self) -> None:
        L = self.selected()
        if L:
            self.comp.layers.remove(L)
            self.sel_id = None
            self.changed("Delete")
            self.load_props()

    def restack(self, d: int) -> None:
        L = self.selected()
        if not L:
            return
        ls = self.comp.layers
        i = ls.index(L)
        j = max(0, min(len(ls) - 1, i + d))
        if i != j:
            ls[i], ls[j] = ls[j], ls[i]
            self.changed("Order")

    def split_layer(self) -> None:
        L = self.selected()
        if L and L.start < self.t < L.end:
            n = M.duplicate_layer(self.comp, L)
            n.name = L.name
            L.end = self.t
            n.start = self.t
            self.changed("Split")

    def toggle_guides(self) -> None:
        self.viewer.guides = not self.viewer.guides
        self.viewer.update()

    def settings_dialog(self) -> None:
        c = self.comp
        dlg = QDialog(self)
        dlg.setWindowTitle("Animation settings")
        f = QFormLayout(dlg)
        w, h = QSpinBox(), QSpinBox()
        for s, v in ((w, c.w), (h, c.h)):
            s.setRange(16, 8192)
            s.setValue(v)
        row = QHBoxLayout()
        row.addWidget(w)
        row.addWidget(h)
        f.addRow("Size (px)", row)
        fps = QComboBox()
        fps.addItems(["24", "25", "30", "50", "60"])
        fps.setCurrentText(str(c.fps))
        f.addRow("Frames per second", fps)
        dur = QDoubleSpinBox()
        dur.setRange(0.5, 600)
        dur.setValue(c.duration)
        dur.setSuffix(" s")
        f.addRow("Length", dur)
        transparent = QCheckBox("Transparent background (for overlays)")
        transparent.setChecked(not c.bg)
        f.addRow("", transparent)
        bg_btn = QPushButton(c.bg or "#000000")
        chosen = [c.bg or "#14161c"]

        def pick():
            col = QColorDialog.getColor(QColor(chosen[0]), dlg)
            if col.isValid():
                chosen[0] = col.name()
                bg_btn.setText(chosen[0])
        bg_btn.clicked.connect(pick)
        f.addRow("Background colour", bg_btn)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        if dlg.exec():
            old_d = c.duration
            c.w, c.h, c.fps = w.value(), h.value(), int(fps.currentText())
            c.duration = dur.value()
            c.bg = "" if transparent.isChecked() else chosen[0]
            for L in c.layers:
                if abs(L.end - old_d) < 1e-6 or L.end > c.duration:
                    L.end = c.duration
            self.changed("Settings")
            self.seek(min(self.t, c.duration))

    # ---------------------------------------------------------------- playback
    def toggle_play(self) -> None:
        if self.playing:
            self.playing = False
            self.play_timer.stop()
            self.play_act.setText("▶")
            self.load_props()
            self.viewer.update()
            return
        if self.t >= self.comp.duration - 1e-6:
            self.t = 0.0
        self.playing = True
        self._t0 = self.t
        self._wall = time.monotonic()
        self.play_act.setText("⏸")
        self.play_timer.start()

    def tick(self) -> None:
        t = self._t0 + time.monotonic() - self._wall
        if t >= self.comp.duration:
            if self.loop.isChecked():
                self._t0, self._wall = 0.0, time.monotonic()
                t = 0.0
            else:
                self.t = self.comp.duration
                self.toggle_play()
                return
        self.t = t
        self.update_clock()
        self.viewer.update()
        self.timeline.update()

    # ---------------------------------------------------------------- files
    def ok_to_leave(self) -> bool:
        if not self.modified:
            return True
        r = QMessageBox.question(self, APP, "Save changes first?", QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def set_comp(self, c: M.Comp, path: Path | None) -> None:
        if self.playing:
            self.toggle_play()
        self.comp = c
        self.path = path
        self.sel_id = c.layers[-1].id if c.layers else None
        self.undo_stack = [c.snapshot()]
        self.redo_stack = []
        self.modified = False
        self.refresh_list()
        self.seek(0.0)
        self.update_title()

    def new_dialog(self) -> None:
        if not self.ok_to_leave():
            return
        dlg = NewDialog(self)
        if dlg.exec():
            self.set_comp(dlg.comp(), None)
            self.seek(min(1.5, self.comp.duration))

    def open_dialog(self) -> None:
        if not self.ok_to_leave():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open", str(Path.home() / "Videos"), "Future Motion (*.mymotion)")
        if path:
            self.open_file(path)

    def open_file(self, path: str | Path) -> bool:
        try:
            self.set_comp(M.Comp.load(path), Path(path))
        except (M.MotionError, OSError, ValueError, KeyError) as e:
            QMessageBox.warning(self, APP, str(e))
            return False
        return True

    def save(self) -> bool:
        return self.write(self.path) if self.path else self.save_as()

    def save_as(self) -> bool:
        start = str(self.path or Path.home() / "Videos" / "Untitled.mymotion")
        path, _ = QFileDialog.getSaveFileName(self, "Save", start, "Future Motion (*.mymotion)")
        if not path:
            return False
        if not path.endswith(".mymotion"):
            path += ".mymotion"
        return self.write(Path(path))

    def write(self, path: Path) -> bool:
        try:
            self.comp.save(path)
        except OSError as e:
            QMessageBox.warning(self, APP, f"Couldn't save: {e}")
            return False
        self.path = path
        self.modified = False
        self.update_title()
        self.statusBar().showMessage(f"Saved {path.name}", 4000)
        return True

    def export_dialog(self) -> None:
        filters = ";;".join(f"{label} (*{suf})" for suf, (label, _a, _b) in M.EXPORTS.items())
        filters += ";;PNG picture sequence (*.png)"
        stem = self.path.stem if self.path else "Animation"
        default = ".webm" if not self.comp.bg else ".mp4"
        path, chosen = QFileDialog.getSaveFileName(self, "Export video", str(Path.home() / "Videos" / (stem + default)),
                                                   filters)
        if not path:
            return
        suf = chosen.rsplit("*", 1)[-1].rstrip(")")
        if not path.lower().endswith(suf):
            path += suf
        self.export_to(path)

    def export_to(self, path: str) -> bool:
        if self.playing:
            self.toggle_play()
        prog = QProgressDialog("Making the video…", "Cancel", 0, self.comp.frames(), self)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(400)

        def step(i, n):
            prog.setMaximum(n)
            prog.setValue(i)
            QApplication.processEvents()
            return not prog.wasCanceled()
        try:
            M.export(self.comp, path, step)
        except M.MotionError as e:
            prog.close()
            if "cancelled" not in str(e):
                QMessageBox.warning(self, APP, str(e))
            return False
        prog.close()
        self.statusBar().showMessage(f"Exported {Path(path).name}", 6000)
        return True

    def export_frame(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export frame", str(Path.home() / "Pictures" / "frame.png"),
                                              "PNG (*.png)")
        if path:
            self.comp.render(self.t, transparent=not self.comp.bg).save(path)

    def closeEvent(self, e) -> None:
        if self.ok_to_leave():
            self.play_timer.stop()
            e.accept()
        else:
            e.ignore()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP)
    app.setDesktopFileName("future-motion")
    _look.apply(app, ACCENT, dark=True)
    w = MotionWindow(argv[1] if len(argv) > 1 else None)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
