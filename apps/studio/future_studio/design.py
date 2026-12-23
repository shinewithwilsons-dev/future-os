"""Future Design: screens for apps and websites, reusable components and clickable prototypes (.mydesign)."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

from . import designdoc as D
from . import look as _look
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import (QAction, QActionGroup, QColor, QFont, QIcon, QImage, QKeySequence, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDockWidget, QDoubleSpinBox, QFileDialog, QFontComboBox, QFormLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QSizePolicy, QSpinBox, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

APP = "Future Design"
ACCENT = "#5b5bd6"
LINK = "#00b0ff"
TITLE_H = 22          # screen name strip above each screen (in view pixels)
HANDLE = 4.5
GRID = 8
TOOLS = [("select", "➤", "Select and move (V)", "V"), ("rect", "▭", "Rectangle (R)", "R"),
         ("ellipse", "◯", "Ellipse (O)", "O"), ("text", "T", "Text (T)", "T"), ("line", "╱", "Line (L)", "L"),
         ("screen", "▯", "New screen: drag to draw one (A)", "A")]


# ---------------------------------------------------------------- canvas
class Canvas(QWidget):
    """All screens on one big board. Zoom with Ctrl+wheel, pan with the wheel or by dragging with the middle button."""

    def __init__(self, win: "DesignWindow") -> None:
        super().__init__()
        self.win = win
        self.zoom = 0.75
        self.off = QPointF(60, 80)           # view position of canvas (0, 0)
        self.drag = None
        self.hover_link = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(500, 400)

    # ---- coordinates
    def to_canvas(self, p: QPointF) -> QPointF:
        return (p - self.off) / self.zoom

    def to_view(self, p: QPointF) -> QPointF:
        return p * self.zoom + self.off

    def view_rect(self, r: QRectF) -> QRectF:
        return QRectF(self.to_view(r.topLeft()), r.size() * self.zoom)

    def abs_rect(self, s: D.Screen, e: D.Element) -> QRectF:
        return e.rect().translated(s.x, s.y)

    def fit(self, screens: list[D.Screen] | None = None) -> None:
        screens = screens or self.win.doc.screens
        if not screens:
            return
        box = screens[0].rect()
        for s in screens[1:]:
            box = box.united(s.rect())
        box.adjust(-40, -60, 40, 40)
        self.zoom = max(0.05, min(4.0, min(self.width() / box.width(), self.height() / box.height())))
        self.off = QPointF(self.width() / 2, self.height() / 2) - box.center() * self.zoom
        self.update()
        self.win.update_zoom()

    def zoom_at(self, factor: float, at: QPointF | None = None) -> None:
        at = at if at is not None else QPointF(self.width() / 2, self.height() / 2)
        c = self.to_canvas(at)
        self.zoom = max(0.05, min(8.0, self.zoom * factor))
        self.off = at - c * self.zoom
        self.update()
        self.win.update_zoom()

    # ---- painting
    def paintEvent(self, ev) -> None:
        w = self.win
        d = w.doc
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#26262c"))
        f = QFont(self.font())
        f.setPixelSize(12)
        for s in d.screens:
            vr = self.view_rect(s.rect())
            if not vr.intersects(QRectF(self.rect()).adjusted(-50, -50, 50, 50)):
                continue
            p.setFont(f)
            sel_screen = s is w.screen() and not w.sel
            p.setPen(QColor(ACCENT if sel_screen else ("#b39ddb" if s.is_component else "#9e9ea8")))
            name = ("◆ " if s.is_component else ("▶ " if s.id == d.home else "")) + s.name
            p.drawText(QRectF(vr.x(), vr.y() - TITLE_H, max(vr.width(), 300), TITLE_H - 4),
                       Qt.AlignLeft | Qt.AlignBottom, name)
            if s.is_component and not s.fill:
                p.fillRect(vr, QColor("#3a3a44"))
            p.save()
            p.translate(vr.topLeft())
            p.scale(self.zoom, self.zoom)
            d.paint_screen(p, s)
            p.restore()
            p.setBrush(Qt.NoBrush)
            if sel_screen:
                p.setPen(QPen(QColor(ACCENT), 2))
                p.drawRect(vr)
            elif s.is_component:
                p.setPen(QPen(QColor("#b39ddb"), 1, Qt.DashLine))
                p.drawRect(vr)
        s = w.screen()
        # selection
        if s and w.sel:
            box = None
            for e in w.selected():
                r = self.view_rect(self.abs_rect(s, e))
                p.setPen(QPen(QColor("#b39ddb" if e.kind == "instance" else ACCENT), 1.5))
                p.setBrush(Qt.NoBrush)
                if e.kind == "line":
                    p.drawLine(r.topLeft(), r.bottomRight())
                else:
                    p.drawRect(r)
                box = r if box is None else box.united(r)
            if box is not None and len(w.sel) == 1:
                p.setBrush(QColor("#ffffff"))
                p.setPen(QPen(QColor(ACCENT), 1.2))
                for _k, pt in self.handles(box, w.selected()[0].kind == "line"):
                    p.drawRect(QRectF(pt.x() - HANDLE, pt.y() - HANDLE, HANDLE * 2, HANDLE * 2))
                e = w.selected()[0]
                p.setPen(QColor("#cfcfd6"))
                p.setFont(f)
                p.drawText(QRectF(box.x(), box.bottom() + 4, max(box.width(), 120), 16), Qt.AlignHCenter,
                           f"{e.w:g} × {e.h:g}")
        # prototype links
        if w.proto:
            self.paint_links(p)
        # rubber band / new shape preview
        dr = self.drag
        if dr and dr.get("kind") in ("create", "band"):
            p.setPen(QPen(QColor(ACCENT), 1, Qt.DashLine))
            p.setBrush(QColor(91, 91, 214, 30))
            p.drawRect(QRectF(dr["v0"], dr["v1"]).normalized())
        if dr and dr.get("kind") == "link":
            p.setPen(QPen(QColor(LINK), 2))
            p.drawLine(dr["v0"], dr["v1"])
            tgt = d.screen_at(self.to_canvas(dr["v1"]))
            if tgt and not tgt.is_component:
                p.setPen(QPen(QColor(LINK), 3))
                p.setBrush(Qt.NoBrush)
                p.drawRect(self.view_rect(tgt.rect()))

    def handles(self, r: QRectF, line: bool = False):
        if line:
            return [("tl", r.topLeft()), ("br", r.bottomRight())]
        c = r.center()
        return [("tl", r.topLeft()), ("t", QPointF(c.x(), r.top())), ("tr", r.topRight()),
                ("r", QPointF(r.right(), c.y())), ("br", r.bottomRight()), ("b", QPointF(c.x(), r.bottom())),
                ("bl", r.bottomLeft()), ("l", QPointF(r.left(), c.y()))]

    def link_handle(self) -> QPointF | None:
        w = self.win
        s = w.screen()
        if not (w.proto and s and len(w.sel) == 1 and not s.is_component):
            return None
        r = self.view_rect(self.abs_rect(s, w.selected()[0]))
        return QPointF(r.right() + 12, r.center().y())

    def paint_links(self, p: QPainter) -> None:
        d = self.win.doc
        p.save()
        for s, e, tgt in d.links():
            r = self.view_rect(self.abs_rect(s, e))
            p.setPen(QPen(QColor(LINK), 1.5))
            p.setBrush(QColor(0, 176, 255, 28))
            p.drawRect(r)
            a = QPointF(r.right(), r.center().y())
            if tgt is None:              # back
                p.setPen(QColor(LINK))
                p.drawText(QRectF(a.x() + 4, a.y() - 9, 60, 18), Qt.AlignVCenter, "↩ back")
                continue
            tr = self.view_rect(tgt.rect())
            b = QPointF(tr.left(), tr.top() + min(40, tr.height() / 2)) if tgt.x > s.x + e.x else \
                QPointF(tr.right(), tr.top() + min(40, tr.height() / 2))
            path = QPainterPath(a)
            dx = max(40.0, abs(b.x() - a.x()) / 2)
            path.cubicTo(a + QPointF(dx, 0), b + QPointF(-dx if b.x() > a.x() else dx, 0), b)
            p.setPen(QPen(QColor(LINK), 2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            p.setBrush(QColor(LINK))
            p.drawEllipse(b, 4, 4)
        lh = self.link_handle()
        if lh is not None:
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.setBrush(QColor(LINK))
            p.drawEllipse(lh, 8, 8)
            p.setPen(QColor("#ffffff"))
            p.drawText(QRectF(lh.x() - 8, lh.y() - 8, 16, 16), Qt.AlignCenter, "→")
        p.restore()

    # ---- hit testing
    def element_at(self, s: D.Screen, cp: QPointF) -> D.Element | None:
        local = cp - QPointF(s.x, s.y)
        for e in reversed(s.elements):
            if not e.visible or e.locked:
                continue
            r = e.rect()
            if e.kind == "line":
                if _near_line(local, r.topLeft(), r.bottomRight(), 6 / self.zoom):
                    return e
            elif r.normalized().adjusted(-2, -2, 2, 2).contains(local):
                return e
        return None

    def title_at(self, vp: QPointF) -> D.Screen | None:
        for s in reversed(self.win.doc.screens):
            vr = self.view_rect(s.rect())
            if QRectF(vr.x(), vr.y() - TITLE_H, max(vr.width(), 120), TITLE_H).contains(vp):
                return s
        return None

    def handle_at(self, vp: QPointF) -> str | None:
        w = self.win
        s = w.screen()
        if not s or len(w.sel) != 1:
            return None
        e = w.selected()[0]
        for k, pt in self.handles(self.view_rect(self.abs_rect(s, e)), e.kind == "line"):
            if abs(vp.x() - pt.x()) <= HANDLE + 2 and abs(vp.y() - pt.y()) <= HANDLE + 2:
                return k
        return None

    def snap(self, v: float, extra=()) -> float:
        if not self.win.snap_act.isChecked():
            return round(v)
        for x in extra:
            if abs(v - x) < 6 / self.zoom:
                return x
        return round(v / GRID) * GRID

    # ---- mouse
    def mousePressEvent(self, ev) -> None:
        vp = ev.position()
        w = self.win
        self.setFocus()
        if ev.button() == Qt.MiddleButton or (ev.button() == Qt.LeftButton and w.space_down):
            self.drag = {"kind": "pan", "v": vp, "off": QPointF(self.off)}
            self.setCursor(Qt.ClosedHandCursor)
            return
        if ev.button() == Qt.RightButton:
            self.context_menu(ev)
            return
        if ev.button() != Qt.LeftButton:
            return
        cp = self.to_canvas(vp)
        lh = self.link_handle()
        if lh is not None and (vp - lh).manhattanLength() < 14:
            self.drag = {"kind": "link", "v0": lh, "v1": vp}
            return
        tool = w.tool
        if tool in ("rect", "ellipse", "text", "line", "screen"):
            s = w.doc.screen_at(cp)
            if tool != "screen" and not s:
                w.statusBar().showMessage("Draw inside a screen. Make one with the ▯ tool or Screen ▸ New screen.", 4000)
                return
            self.drag = {"kind": "create", "tool": tool, "screen": s, "c0": cp, "v0": vp, "v1": vp}
            return
        h = self.handle_at(vp)
        if h:
            e = w.selected()[0]
            self.drag = {"kind": "resize", "handle": h, "orig": copy.deepcopy(e), "c0": cp, "moved": False}
            return
        ts = self.title_at(vp)
        if ts:
            w.select_screen(ts)
            self.drag = {"kind": "move_screen", "screen": ts, "c0": cp, "x": ts.x, "y": ts.y, "moved": False}
            return
        s = w.doc.screen_at(cp)
        if not s:
            w.select_screen(None)
            self.drag = {"kind": "band", "v0": vp, "v1": vp, "screen": None}
            return
        e = self.element_at(s, cp)
        if ev.modifiers() & (Qt.ControlModifier | Qt.MetaModifier) and e is None:
            e = None
        if e is None:
            w.select_screen(s)
            self.drag = {"kind": "band", "v0": vp, "v1": vp, "screen": s}
            return
        if ev.modifiers() & Qt.ShiftModifier and w.screen() is s:
            if e.id in w.sel:
                w.sel.remove(e.id)
            else:
                w.sel.append(e.id)
            w.selection_changed()
        elif e.id not in w.sel or w.screen() is not s:
            w.select_elements(s, [e])
        self.drag = {"kind": "move", "c0": cp, "orig": {x.id: (x.x, x.y) for x in w.selected()}, "moved": False,
                     "dup": bool(ev.modifiers() & Qt.AltModifier)}

    def mouseMoveEvent(self, ev) -> None:
        vp = ev.position()
        w = self.win
        dr = self.drag
        cp = self.to_canvas(vp)
        if not dr:
            if self.handle_at(vp):
                k = self.handle_at(vp)
                self.setCursor({"tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "tr": Qt.SizeBDiagCursor,
                                "bl": Qt.SizeBDiagCursor, "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
                                "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor}[k])
            elif w.tool != "select":
                self.setCursor(Qt.CrossCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
            return
        k = dr["kind"]
        if k == "pan":
            self.off = dr["off"] + (vp - dr["v"])
            self.update()
            return
        if k in ("create", "band", "link"):
            dr["v1"] = vp
            self.update()
            return
        s = w.screen()
        delta = cp - dr["c0"]
        if k == "move_screen":
            s = dr["screen"]
            s.x, s.y = self.snap(dr["x"] + delta.x()), self.snap(dr["y"] + delta.y())
            dr["moved"] = True
        elif k == "move" and s:
            if dr.get("dup") and not dr["moved"] and delta.manhattanLength() > 3:
                copies = []
                for e in w.selected():
                    n = copy.deepcopy(e)
                    n.id = D._id()
                    s.elements.append(n)
                    copies.append(n)
                    dr["orig"][n.id] = (e.x, e.y)
                w.sel = [n.id for n in copies]
            sel = w.selected()
            if not sel:
                return
            first = sel[0]
            ox, oy = dr["orig"][first.id]
            nx = self.snap(ox + delta.x(), (0, s.w - first.w, (s.w - first.w) / 2))
            ny = self.snap(oy + delta.y(), (0, s.h - first.h, (s.h - first.h) / 2))
            dx, dy = nx - ox, ny - oy
            for e in sel:
                ex, ey = dr["orig"][e.id]
                e.x, e.y = ex + dx, ey + dy
            dr["moved"] = dr["moved"] or delta.manhattanLength() > 1
        elif k == "resize" and s:
            e, o = w.selected()[0], dr["orig"]
            h = dr["handle"]
            lx, ly = self.snap(cp.x() - s.x), self.snap(cp.y() - s.y)
            x0, y0, x1, y1 = o.x, o.y, o.x + o.w, o.y + o.h
            if e.kind == "line":
                if h == "tl":
                    x0, y0 = lx, ly
                else:
                    x1, y1 = lx, ly
                e.x, e.y, e.w, e.h = x0, y0, x1 - x0, y1 - y0
            else:
                if "l" in h:
                    x0 = min(lx, x1 - 1)
                if "r" in h:
                    x1 = max(lx, x0 + 1)
                if h.startswith("t") or h == "t":
                    y0 = min(ly, y1 - 1)
                if h.startswith("b") or h == "b":
                    y1 = max(ly, y0 + 1)
                if ev.modifiers() & Qt.ShiftModifier and o.w and o.h and len(h) == 2:      # keep proportions
                    k_ = max((x1 - x0) / o.w, (y1 - y0) / o.h)
                    if "l" in h:
                        x0 = x1 - o.w * k_
                    else:
                        x1 = x0 + o.w * k_
                    if h.startswith("t"):
                        y0 = y1 - o.h * k_
                    else:
                        y1 = y0 + o.h * k_
                e.x, e.y, e.w, e.h = x0, y0, x1 - x0, y1 - y0
            dr["moved"] = True
        self.update()
        w.load_props(light=True)

    def mouseReleaseEvent(self, ev) -> None:
        dr, self.drag = self.drag, None
        w = self.win
        if not dr:
            return
        k = dr["kind"]
        self.setCursor(Qt.ArrowCursor)
        if k == "pan":
            return
        if k == "create":
            self.finish_create(dr)
        elif k == "band":
            r = QRectF(self.to_canvas(dr["v0"]), self.to_canvas(dr["v1"])).normalized()
            s = dr["screen"] or w.doc.screen_at(r.center())
            if s and r.width() * self.zoom > 4 and r.height() * self.zoom > 4:
                inside = [e for e in s.elements if e.visible and not e.locked
                          and r.intersects(self.abs_rect(s, e).normalized())]
                w.select_elements(s, inside)
            self.update()
        elif k == "link":
            s = w.screen()
            tgt = w.doc.screen_at(self.to_canvas(dr["v1"]))
            e = w.selected()[0] if w.sel else None
            if e and tgt and not tgt.is_component and tgt is not s:
                e.link = tgt.id
                w.changed("Link")
            elif e and tgt is None:
                e.link = ""
                w.changed("Remove link")
            w.load_props()
            self.update()
        elif dr.get("moved"):
            w.changed({"move": "Move", "resize": "Resize", "move_screen": "Move screen"}[k])
            w.load_props()

    def finish_create(self, dr) -> None:
        w = self.win
        d = w.doc
        c0, c1 = dr["c0"], self.to_canvas(dr["v1"])
        tool = dr["tool"]
        if tool == "screen":
            r = QRectF(c0, c1).normalized()
            if r.width() < 40 or r.height() < 40:
                ref = w.screen() or (d.screens_only()[-1] if d.screens_only() else None)
                sw, sh = (ref.w, ref.h) if ref else D.DEVICES["Phone (393 × 852)"]
                s = d.add_screen("", sw, sh, self.snap(c0.x()), self.snap(c0.y()))
            else:
                s = d.add_screen("", round(r.width()), round(r.height()), self.snap(r.x()), self.snap(r.y()))
            w.changed("New screen")
            w.select_screen(s)
            w.set_tool("select")
            return
        s = dr["screen"]
        a = QPointF(self.snap(c0.x() - s.x), self.snap(c0.y() - s.y))
        b = QPointF(self.snap(c1.x() - s.x), self.snap(c1.y() - s.y))
        if tool == "line":
            if (b - a).manhattanLength() < 4:
                b = a + QPointF(120, 0)
            e = d.add(s, "line", x=a.x(), y=a.y(), w=b.x() - a.x(), h=b.y() - a.y())
        else:
            r = QRectF(a, b).normalized()
            small = r.width() < 4 or r.height() < 4
            if tool == "text":
                if small:
                    r = QRectF(a, a + QPointF(200, 32))
                e = d.add(s, "text", x=r.x(), y=r.y(), w=r.width(), h=r.height(), text="Text", size=20)
            else:
                if small:
                    r = QRectF(a, a + QPointF(120, 120 if tool == "ellipse" else 80))
                e = d.add(s, tool, x=r.x(), y=r.y(), w=r.width(), h=r.height(),
                          fill="#c5cae9" if tool == "rect" else "#ffcc80", radius=8 if tool == "rect" else 0)
        w.changed("Add " + e.kind)
        w.select_elements(s, [e])
        if not w.keep_tool:
            w.set_tool("select")
        if e.kind == "text":
            w.text_edit.setFocus()
            w.text_edit.selectAll()

    def mouseDoubleClickEvent(self, ev) -> None:
        w = self.win
        cp = self.to_canvas(ev.position())
        ts = self.title_at(ev.position())
        if ts:
            w.rename_screen()
            return
        s = w.doc.screen_at(cp)
        e = self.element_at(s, cp) if s else None
        if e and e.kind == "text":
            w.select_elements(s, [e])
            w.text_edit.setFocus()
            w.text_edit.selectAll()
        elif e and e.kind == "instance":
            c = w.doc.screen(e.component)
            if c:
                w.select_screen(c)
                self.fit([c])
                w.statusBar().showMessage("Editing the main component: changes show in every copy.", 5000)

    def wheelEvent(self, ev) -> None:
        if ev.modifiers() & Qt.ControlModifier:
            self.zoom_at(1.0015 ** ev.angleDelta().y(), ev.position())
        else:
            d = ev.angleDelta()
            if ev.modifiers() & Qt.ShiftModifier:
                d = QPointF(d.y(), d.x())
            self.off += QPointF(d.x(), d.y()) * 0.6
            self.update()

    def context_menu(self, ev) -> None:
        w = self.win
        cp = self.to_canvas(ev.position())
        s = w.doc.screen_at(cp)
        e = self.element_at(s, cp) if s else None
        if e and e.id not in w.sel:
            w.select_elements(s, [e])
        elif s and not e:
            w.select_screen(s)
        m = QMenu(self)
        if w.sel:
            m.addAction("Duplicate", w.duplicate)
            m.addAction("Delete", w.delete)
            m.addSeparator()
            m.addAction("Bring to front", lambda: w.restack("front"))
            m.addAction("Send to back", lambda: w.restack("back"))
            m.addSeparator()
            m.addAction("Make component", w.make_component)
            if len(w.sel) == 1 and w.selected()[0].kind == "instance":
                m.addAction("Detach from component", w.detach)
        elif s:
            m.addAction("Rename screen…", w.rename_screen)
            m.addAction("Duplicate screen", w.duplicate_screen)
            if not s.is_component:
                m.addAction("Start the prototype here", w.set_home)
            m.addAction("Delete screen", w.delete_screen)
        else:
            m.addAction("New screen here", lambda: w.new_screen_at(cp))
        m.exec(ev.globalPosition().toPoint())


def _near_line(p: QPointF, a: QPointF, b: QPointF, tol: float) -> bool:
    ab = b - a
    L = ab.x() ** 2 + ab.y() ** 2
    if L == 0:
        return (p - a).manhattanLength() <= tol
    t = max(0.0, min(1.0, ((p - a).x() * ab.x() + (p - a).y() * ab.y()) / L))
    q = a + ab * t
    return ((p - q).x() ** 2 + (p - q).y() ** 2) ** 0.5 <= tol


# ---------------------------------------------------------------- preview
class Player(QWidget):
    """Shows one screen of the prototype, scaled to fit; clicking a hotspot goes to its screen with a transition."""

    def __init__(self, doc: D.Design, start: str) -> None:
        super().__init__()
        self.doc = doc
        self.cur = doc.screen(start) or (doc.screens_only()[0] if doc.screens_only() else None)
        self.history: list[str] = []
        self.img = doc.render(self.cur, 2) if self.cur else QImage()
        self.old: QImage | None = None
        self.kind = "Instant"
        self.k = 1.0
        self.flash = 0
        self.anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=320)
        self.anim.valueChanged.connect(self._step)
        self.flash_timer = QTimer(self, singleShot=True, interval=500, timeout=self._unflash)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(260, 360)

    def frame(self) -> QRectF:
        if not self.cur:
            return QRectF()
        s = min((self.width() - 20) / self.cur.w, (self.height() - 20) / self.cur.h, 1.5)
        w, h = self.cur.w * s, self.cur.h * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _step(self, v) -> None:
        self.k = float(v)
        self.update()

    def _unflash(self) -> None:
        self.flash = 0
        self.update()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#1d1d22"))
        r = self.frame()
        if r.isEmpty():
            p.setPen(QColor("#ccc"))
            p.drawText(self.rect(), Qt.AlignCenter, "There are no screens yet.")
            return
        p.save()
        path = QPainterPath()
        path.addRoundedRect(r, 6, 6)
        p.setClipPath(path)
        k = self.k
        ease = 1 - (1 - k) ** 3
        if self.old is not None and k < 1:
            W, H = r.width(), r.height()
            moves = {"Slide left": (QPointF(0, 0), QPointF(W * (1 - ease), 0)),
                     "Slide right": (QPointF(0, 0), QPointF(-W * (1 - ease), 0)),
                     "Push up": (QPointF(0, -H * ease), QPointF(0, H * (1 - ease))),
                     "Push down": (QPointF(0, H * ease), QPointF(0, -H * (1 - ease)))}
            if self.kind in moves:
                a, b = moves[self.kind]
                p.drawImage(r.translated(a), self.old)
                if self.kind.startswith("Slide"):
                    p.fillRect(r, QColor(0, 0, 0, int(60 * ease)))
                p.drawImage(r.translated(b), self.img)
            else:   # dissolve
                p.drawImage(r, self.old)
                p.setOpacity(ease)
                p.drawImage(r, self.img)
                p.setOpacity(1)
        else:
            p.drawImage(r, self.img)
        p.restore()
        if self.flash:
            s = r.width() / self.cur.w
            p.setPen(QPen(QColor(LINK), 2))
            p.setBrush(QColor(0, 176, 255, 50))
            for hr, _t, _tr in self.doc.hotspots(self.cur):
                p.drawRect(QRectF(r.x() + hr.x() * s, r.y() + hr.y() * s, hr.width() * s, hr.height() * s))

    def hotspot_at(self, pos: QPointF):
        r = self.frame()
        if not self.cur or not r.contains(pos):
            return None
        s = r.width() / self.cur.w
        local = (pos - r.topLeft()) / s
        for hr, t, tr in self.doc.hotspots(self.cur):
            if hr.contains(local):
                return t, tr
        return None

    def mouseMoveEvent(self, ev) -> None:
        self.setCursor(Qt.PointingHandCursor if self.hotspot_at(ev.position()) else Qt.ArrowCursor)

    def mousePressEvent(self, ev) -> None:
        hit = self.hotspot_at(ev.position())
        if hit:
            self.go(*hit)
        else:                       # show where the clickable parts are
            self.flash = 1
            self.flash_timer.start()
            self.update()

    def go(self, target: str, transition: str = "Dissolve") -> bool:
        if target == "back":
            if not self.history:
                return False
            target = self.history.pop()
            back = True
        else:
            back = False
        s = self.doc.screen(target)
        if not s:
            return False
        if not back:
            self.history.append(self.cur.id)
        self.old = self.img.scaled(self.img.size()) if self.cur and (self.cur.w, self.cur.h) == (s.w, s.h) else None
        self.cur = s
        self.img = self.doc.render(s, 2)
        self.kind = transition
        if transition == "Instant" or self.old is None:
            self.k = 1.0
            self.update()
        else:
            self.k = 0.0
            self.anim.stop()
            self.anim.start()
        self.window().setWindowTitle(f"{s.name} — Preview — {APP}")
        return True

    def restart(self, start: str) -> None:
        self.history.clear()
        s = self.doc.screen(start)
        if s:
            self.cur = s
            self.img = self.doc.render(s, 2)
            self.old = None
            self.k = 1.0
            self.update()

    def keyPressEvent(self, ev) -> None:
        if ev.key() in (Qt.Key_Backspace, Qt.Key_Left):
            self.go("back", "Slide right")
        elif ev.key() == Qt.Key_Home:
            self.restart(self.doc.home)
        elif ev.key() == Qt.Key_Escape:
            self.window().close()
        else:
            super().keyPressEvent(ev)


class PreviewWindow(QDialog):
    def __init__(self, parent, doc: D.Design, start: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Preview — {APP}")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.player = Player(copy.deepcopy(doc), start)
        self.player.doc.media = doc.media
        v.addWidget(self.player, 1)
        bar = QHBoxLayout()
        bar.setContentsMargins(10, 6, 10, 8)
        back = QPushButton("‹ Back")
        back.clicked.connect(lambda: self.player.go("back", "Slide right"))
        again = QPushButton("⟲ Start again")
        again.clicked.connect(lambda: self.player.restart(doc.home))
        hint = QLabel("Click the design to use it. Click anywhere else to see what's clickable.")
        hint.setStyleSheet("color:#9e9ea8")
        bar.addWidget(back)
        bar.addWidget(again)
        bar.addWidget(hint, 1)
        v.addLayout(bar)
        s = self.player.cur
        h = min(900, int((s.h if s else 800) * min(1.0, 860 / max(1, s.h if s else 800)))) + 60
        w = min(1400, int((s.w if s else 400) * (h - 60) / max(1, s.h if s else 800))) + 40
        self.resize(max(360, w), h)
        self.player.setFocus()


# ---------------------------------------------------------------- dialogs
class NewDialog(QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("New design")
        v = QVBoxLayout(self)
        self.buttons = []
        for key, label in D.TEMPLATES.items():
            b = QRadioButton(label)
            b.setProperty("key", key)
            v.addWidget(b)
            self.buttons.append(b)
        self.buttons[0].setChecked(True)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def doc(self) -> D.Design:
        key = next(b.property("key") for b in self.buttons if b.isChecked())
        return D.template(key)


class ExportDialog(QDialog):
    def __init__(self, parent, has_selection: bool) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export")
        f = QFormLayout(self)
        self.which = QComboBox()
        self.which.addItems((["This screen"] if has_selection else []) + ["All screens", "All screens and components"])
        f.addRow("What", self.which)
        self.fmt = QComboBox()
        self.fmt.addItems(["PNG 1×", "PNG 2× (sharp on phones)", "PNG 3×", "SVG (for the web)",
                           "PDF (one page per screen)"])
        self.fmt.setCurrentIndex(1)
        f.addRow("As", self.fmt)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Export…")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


def _swatch(btn: QPushButton, colour: str, label: str) -> None:
    if colour:
        fg = "#000" if QColor(colour).lightness() > 150 else "#fff"
        btn.setStyleSheet(f"background:{colour}; color:{fg}; border:1px solid #555; border-radius:4px; padding:3px")
        btn.setText(colour)
    else:
        btn.setStyleSheet("")
        btn.setText(label)


# ---------------------------------------------------------------- main window
class DesignWindow(QMainWindow):
    def __init__(self, path: str | None = None, template: str = "app") -> None:
        super().__init__()
        self.doc = D.template(template)
        self.path: Path | None = None
        self.modified = False
        self.sel_screen: str | None = None
        self.sel: list[str] = []
        self.tool = "select"
        self.keep_tool = False
        self.proto = False
        self.space_down = False
        self.clip: list[D.Element] = []
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self._loading = False
        self.canvas = Canvas(self)
        self.setCentralWidget(self.canvas)
        self._build()
        self.resize(1500, 920)
        if path:
            self.open_file(path)
        else:
            self.undo_stack = [self.doc.snapshot()]
            self.refresh_lists()
            QTimer.singleShot(0, self.canvas.fit)
        self.update_title()

    # ---------------------------------------------------------------- UI
    def _build(self) -> None:
        mb = self.menuBar()
        mb.setStyleSheet("QMenuBar { background:#1f1f24; color:#e0e0e0; } QMenuBar::item:selected { background:#33333b; }")
        fm = mb.addMenu("&File")
        self._act(fm, "New…", self.new_dialog, QKeySequence.New)
        self._act(fm, "Open…", self.open_dialog, QKeySequence.Open)
        self._act(fm, "Save", self.save, QKeySequence.Save)
        self._act(fm, "Save as…", self.save_as, QKeySequence.SaveAs)
        fm.addSeparator()
        self._act(fm, "Export…", self.export_dialog, "Ctrl+E")
        fm.addSeparator()
        self._act(fm, "Close", self.close, QKeySequence.Close)
        em = mb.addMenu("&Edit")
        self._act(em, "Undo", self.undo, QKeySequence.Undo)
        self._act(em, "Redo", self.redo, QKeySequence.Redo)
        em.addSeparator()
        self._act(em, "Copy", self.copy, QKeySequence.Copy)
        self._act(em, "Paste", self.paste, QKeySequence.Paste)
        self._act(em, "Duplicate", self.duplicate, "Ctrl+D")
        self._act(em, "Delete", self.delete, QKeySequence.Delete)
        self._act(em, "Select all on this screen", self.select_all, QKeySequence.SelectAll)
        am = mb.addMenu("&Arrange")
        self._act(am, "Bring to front", lambda: self.restack("front"), "Ctrl+Shift+]")
        self._act(am, "Bring forward", lambda: self.restack("up"), "Ctrl+]")
        self._act(am, "Send backward", lambda: self.restack("down"), "Ctrl+[")
        self._act(am, "Send to back", lambda: self.restack("back"), "Ctrl+Shift+[")
        am.addSeparator()
        for label, how in (("Align left", "left"), ("Align centres", "hcentre"), ("Align right", "right"),
                           ("Align tops", "top"), ("Align middles", "vcentre"), ("Align bottoms", "bottom")):
            self._act(am, label, lambda h=how: self.align(h))
        am.addSeparator()
        self._act(am, "Spread out across", lambda: self.distribute("x"))
        self._act(am, "Spread out down", lambda: self.distribute("y"))
        cm = mb.addMenu("&Components")
        self._act(cm, "Make component", self.make_component, "Ctrl+Alt+K")
        self._act(cm, "Detach from component", self.detach)
        self._act(cm, "Edit main component", self.edit_main)
        sm = mb.addMenu("&Screen")
        dm = sm.addMenu("New screen")
        for name, (w, h) in D.DEVICES.items():
            self._act(dm, name, lambda w=w, h=h, n=name: self.new_screen(w, h, n.split(" (")[0]))
        self._act(sm, "Duplicate screen", self.duplicate_screen)
        self._act(sm, "Rename screen…", self.rename_screen, "F2")
        self._act(sm, "Delete screen", self.delete_screen)
        self._act(sm, "Start the prototype here", self.set_home)
        vm = mb.addMenu("&View")
        self._act(vm, "Zoom in", lambda: self.canvas.zoom_at(1.25), QKeySequence.ZoomIn)
        self._act(vm, "Zoom out", lambda: self.canvas.zoom_at(0.8), QKeySequence.ZoomOut)
        self._act(vm, "Show everything", self.canvas.fit, "Ctrl+0")
        self._act(vm, "Zoom to this screen", lambda: self.canvas.fit([self.screen()] if self.screen() else None), "Ctrl+2")
        self._act(vm, "Actual size", lambda: self.canvas.zoom_at(1 / self.canvas.zoom), "Ctrl+1")
        vm.addSeparator()
        self.snap_act = self._act(vm, "Snap to grid and edges", lambda: None)
        self.snap_act.setCheckable(True)
        self.snap_act.setChecked(True)
        pm = mb.addMenu("&Prototype")
        self.proto_act = self._act(pm, "Show links", self.toggle_proto, "Ctrl+Shift+P")
        self.proto_act.setCheckable(True)
        self._act(pm, "Preview", self.preview, "Ctrl+Return")
        self._act(pm, "Preview from this screen", lambda: self.preview(self.sel_screen))

        tb = self.addToolBar("Tools")
        tb.setMovable(False)
        tb.setStyleSheet("QToolBar { background:#1f1f24; border:none; spacing:3px; padding:4px; } "
                         "QToolButton { color:#e8e8ee; font-size:16px; min-width:30px; min-height:28px; border-radius:5px; } "
                         f"QToolButton:checked {{ background:{ACCENT}; }} QToolButton:hover {{ background:#33333b; }}")
        self.tool_group = QActionGroup(self)
        self.tool_acts = {}
        for key, icon, tip, sc in TOOLS:
            a = QAction(icon, self)
            a.setToolTip(tip)
            a.setCheckable(True)
            a.setShortcut(sc)
            a.triggered.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addAction(a)
            tb.addAction(a)
            self.tool_acts[key] = a
        self.tool_acts["select"].setChecked(True)
        a = tb.addAction("🖼", self.add_picture)
        a.setToolTip("Picture (Shift+Ctrl+I)")
        a.setShortcut("Shift+Ctrl+I")
        tb.addSeparator()
        a = tb.addAction("◆", self.make_component)
        a.setToolTip("Make component (Ctrl+Alt+K)")
        tb.addSeparator()
        tb.addAction(self.proto_act)
        self.proto_act.setText("⇢ Prototype")
        tb.addSeparator()
        self.zoom_label = QLabel("75%")
        self.zoom_label.setStyleSheet("color:#bdbdc6; padding: 0 8px")
        tb.addWidget(self.zoom_label)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        play = QToolButton()
        play.setText("▶ Preview")
        play.setStyleSheet(f"QToolButton {{ background:{ACCENT}; color:white; font-weight:600; padding:4px 12px; "
                           "font-size:13px; border-radius:6px; }")
        play.clicked.connect(lambda: self.preview())
        tb.addWidget(play)
        exp = QToolButton()
        exp.setText("Export…")
        exp.setStyleSheet("QToolButton { color:white; padding:4px 10px; font-size:13px; }")
        exp.clicked.connect(self.export_dialog)
        tb.addWidget(exp)

        # right dock: properties / layers / components
        dock = QDockWidget("", self)
        dock.setTitleBarWidget(QWidget())
        dock.setFeatures(QDockWidget.NoDockWidgetFeatures)
        tabs = QTabWidget()
        tabs.setMinimumWidth(320)
        dock.setWidget(tabs)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)

        props = QWidget()
        pv = QVBoxLayout(props)
        form = QWidget()
        pv.addWidget(form)
        pv.addStretch(1)
        pf = QFormLayout(form)
        pf.setLabelAlignment(Qt.AlignRight)
        self.what = QLabel()
        self.what.setStyleSheet("font-weight:600; font-size:14px")
        pf.addRow(self.what)
        self.name_edit = QLineEdit()
        self.name_edit.editingFinished.connect(lambda: self.set_field("name", self.name_edit.text().strip() or "Layer"))
        pf.addRow("Name", self.name_edit)
        self.geo = {}
        row = QHBoxLayout()
        row2 = QHBoxLayout()
        for key, lay in (("x", row), ("y", row), ("w", row2), ("h", row2)):
            sp = QDoubleSpinBox()
            sp.setRange(-99999 if key in "xy" else 0, 99999)
            sp.setDecimals(0)
            sp.setPrefix({"x": "X ", "y": "Y ", "w": "W ", "h": "H "}[key])
            sp.editingFinished.connect(lambda k=key: self.set_geo(k))
            lay.addWidget(sp)
            self.geo[key] = sp
        pf.addRow("Position", row)
        pf.addRow("Size", row2)
        self.device = QComboBox()
        self.device.addItem("Choose a size…")
        self.device.addItems(list(D.DEVICES))
        self.device.activated.connect(self.set_device)
        pf.addRow("Screen size", self.device)
        crow = QHBoxLayout()
        self.fill_btn = QPushButton()
        self.fill_btn.clicked.connect(lambda: self.pick_colour("fill"))
        self.fill2_btn = QPushButton()
        self.fill2_btn.clicked.connect(lambda: self.pick_colour("fill2"))
        crow.addWidget(self.fill_btn)
        crow.addWidget(self.fill2_btn)
        pf.addRow("Fill", crow)
        srow = QHBoxLayout()
        self.stroke_btn = QPushButton()
        self.stroke_btn.clicked.connect(lambda: self.pick_colour("stroke"))
        self.stroke_w = QDoubleSpinBox()
        self.stroke_w.setRange(0, 100)
        self.stroke_w.setDecimals(1)
        self.stroke_w.setSuffix(" px")
        self.stroke_w.valueChanged.connect(lambda v: self.set_field("stroke_w", v))
        srow.addWidget(self.stroke_btn)
        srow.addWidget(self.stroke_w)
        pf.addRow("Outline", srow)
        orow = QHBoxLayout()
        self.radius = QSpinBox()
        self.radius.setRange(0, 999)
        self.radius.setPrefix("Corners ")
        self.radius.valueChanged.connect(lambda v: self.set_field("radius", float(v)))
        self.opacity = QSpinBox()
        self.opacity.setRange(0, 100)
        self.opacity.setSuffix(" %")
        self.opacity.valueChanged.connect(lambda v: self.set_field("opacity", float(v)))
        orow.addWidget(self.radius)
        orow.addWidget(self.opacity)
        pf.addRow("", orow)
        self.shadow = QCheckBox("Drop shadow")
        self.shadow.toggled.connect(lambda v: self.set_field("shadow", v))
        pf.addRow("", self.shadow)
        self.text_edit = QPlainTextEdit()
        self.text_edit.setMaximumHeight(80)
        self.text_edit.textChanged.connect(self.text_changed)
        pf.addRow("Text", self.text_edit)
        self.font_box = QFontComboBox()
        self.font_box.currentFontChanged.connect(lambda f: self.set_field("font", f.family()))
        pf.addRow("Font", self.font_box)
        trow = QHBoxLayout()
        self.size_spin = QSpinBox()
        self.size_spin.setRange(4, 400)
        self.size_spin.setSuffix(" px")
        self.size_spin.valueChanged.connect(lambda v: self.set_field("size", float(v)))
        self.bold = QCheckBox("Bold")
        self.bold.toggled.connect(lambda v: self.set_field("bold", v))
        self.italic = QCheckBox("Italic")
        self.italic.toggled.connect(lambda v: self.set_field("italic", v))
        self.colour_btn = QPushButton()
        self.colour_btn.clicked.connect(lambda: self.pick_colour("colour"))
        trow.addWidget(self.size_spin)
        trow.addWidget(self.bold)
        trow.addWidget(self.italic)
        pf.addRow("", trow)
        arow = QHBoxLayout()
        self.align = QComboBox()
        self.align.addItems(["left", "centre", "right"])
        self.align.currentTextChanged.connect(lambda v: self.set_field("align", v))
        self.valign = QComboBox()
        self.valign.addItems(["top", "middle", "bottom"])
        self.valign.currentTextChanged.connect(lambda v: self.set_field("valign", v))
        arow.addWidget(self.align)
        arow.addWidget(self.valign)
        arow.addWidget(self.colour_btn)
        pf.addRow("Align", arow)
        self.fit_box = QComboBox()
        self.fit_box.addItems(["cover", "contain", "stretch"])
        self.fit_box.currentTextChanged.connect(lambda v: self.set_field("fit", v))
        pf.addRow("Picture", self.fit_box)
        self.over_box = QWidget()
        self.over_lay = QFormLayout(self.over_box)
        self.over_lay.setContentsMargins(0, 0, 0, 0)
        pf.addRow(self.over_box)
        sep = QLabel("Prototype")
        sep.setStyleSheet(f"font-weight:600; color:{LINK}; padding-top:8px")
        pf.addRow(sep)
        self.link_box = QComboBox()
        self.link_box.activated.connect(self.set_link)
        pf.addRow("On click go to", self.link_box)
        self.trans_box = QComboBox()
        self.trans_box.addItems(D.TRANSITIONS)
        self.trans_box.currentTextChanged.connect(lambda v: self.set_field("transition", v))
        pf.addRow("Animation", self.trans_box)
        self.home_box = QCheckBox("Prototype starts on this screen")
        self.home_box.toggled.connect(lambda v: v and self.set_home())
        pf.addRow("", self.home_box)
        tabs.addTab(props, "Design")

        layers = QWidget()
        lv = QVBoxLayout(layers)
        self.layer_list = QListWidget()
        self.layer_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.layer_list.itemSelectionChanged.connect(self._layers_picked)
        self.layer_list.itemDoubleClicked.connect(lambda it: self.rename_layer())
        lv.addWidget(self.layer_list)
        lrow = QHBoxLayout()
        for text, fn in (("👁", self.toggle_visible), ("🔒", self.toggle_lock), ("▲", lambda: self.restack("up")),
                         ("▼", lambda: self.restack("down"))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            lrow.addWidget(b)
        lv.addLayout(lrow)
        tabs.addTab(layers, "Layers")

        comps = QWidget()
        cv = QVBoxLayout(comps)
        cv.addWidget(QLabel("Components: pick one and press Insert (or double-click it)."))
        self.comp_list = QListWidget()
        self.comp_list.setIconSize(QSize(72, 40))
        self.comp_list.itemDoubleClicked.connect(lambda it: self.insert_component(it.data(Qt.UserRole)))
        cv.addWidget(self.comp_list)
        crow2 = QHBoxLayout()
        ins = QPushButton("Insert")
        ins.clicked.connect(lambda: self.comp_list.currentItem() and
                            self.insert_component(self.comp_list.currentItem().data(Qt.UserRole)))
        ed = QPushButton("Edit main")
        ed.clicked.connect(lambda: self.comp_list.currentItem() and
                           self.edit_main(self.comp_list.currentItem().data(Qt.UserRole)))
        crow2.addWidget(ins)
        crow2.addWidget(ed)
        cv.addLayout(crow2)
        cv.addWidget(QLabel("Screens"))
        self.screen_list = QListWidget()
        self.screen_list.itemClicked.connect(lambda it: self._screen_picked(it.data(Qt.UserRole)))
        cv.addWidget(self.screen_list)
        tabs.addTab(comps, "Components")
        self.tabs = tabs

        self.statusBar().showMessage("Draw with the tools above. Drag a screen by its name. Space+drag or the middle "
                                     "button moves around; Ctrl+wheel zooms.")
        self.load_props()

    def _act(self, menu, text, fn, key=None) -> QAction:
        a = QAction(text, self)
        a.triggered.connect(lambda _=False: fn())
        if key:
            a.setShortcut(QKeySequence(key))
        menu.addAction(a)
        return a

    # ---------------------------------------------------------------- selection
    def screen(self) -> D.Screen | None:
        return self.doc.screen(self.sel_screen) if self.sel_screen else None

    def selected(self) -> list[D.Element]:
        s = self.screen()
        if not s:
            return []
        return [e for e in s.elements if e.id in self.sel]

    def select_screen(self, s: D.Screen | None) -> None:
        self.sel_screen = s.id if s else None
        self.sel = []
        self.selection_changed()

    def select_elements(self, s: D.Screen, els: list[D.Element]) -> None:
        self.sel_screen = s.id
        self.sel = [e.id for e in els]
        self.selection_changed()

    def select_all(self) -> None:
        s = self.screen()
        if s:
            self.select_elements(s, [e for e in s.elements if not e.locked and e.visible])

    def selection_changed(self) -> None:
        self.refresh_layers()
        self.load_props()
        self.canvas.update()

    def set_tool(self, key: str) -> None:
        self.tool = key
        self.tool_acts[key].setChecked(True)
        self.canvas.setCursor(Qt.ArrowCursor if key == "select" else Qt.CrossCursor)

    def toggle_proto(self) -> None:
        self.proto = self.proto_act.isChecked()
        self.canvas.update()

    def update_zoom(self) -> None:
        self.zoom_label.setText(f"{round(self.canvas.zoom * 100)}%")

    # ---------------------------------------------------------------- lists
    def refresh_lists(self) -> None:
        self.comp_list.clear()
        for c in self.doc.components():
            it = QListWidgetItem("◆ " + c.name)
            it.setData(Qt.UserRole, c.id)
            img = self.doc.render(c, min(1.0, 140 / max(c.w, c.h, 1)))
            it.setIcon(QIcon(QPixmap.fromImage(img)))
            self.comp_list.addItem(it)
        self.screen_list.clear()
        for s in self.doc.screens_only():
            it = QListWidgetItem(("▶ " if s.id == self.doc.home else "") + s.name)
            it.setData(Qt.UserRole, s.id)
            self.screen_list.addItem(it)
        self.refresh_layers()

    def refresh_layers(self) -> None:
        self.layer_list.blockSignals(True)
        self.layer_list.clear()
        s = self.screen()
        if s:
            for e in reversed(s.elements):
                icon = {"rect": "▭", "ellipse": "◯", "text": "T", "line": "╱", "image": "🖼", "instance": "◆"}[e.kind]
                flags = ("" if e.visible else " (hidden)") + (" 🔒" if e.locked else "") + (" ⇢" if e.link else "")
                it = QListWidgetItem(f"{icon}  {e.name}{flags}")
                it.setData(Qt.UserRole, e.id)
                self.layer_list.addItem(it)
                if e.id in self.sel:
                    it.setSelected(True)
        self.layer_list.blockSignals(False)

    def _layers_picked(self) -> None:
        s = self.screen()
        if s:
            self.sel = [it.data(Qt.UserRole) for it in self.layer_list.selectedItems()]
            self.load_props()
            self.canvas.update()

    def _screen_picked(self, sid: str) -> None:
        s = self.doc.screen(sid)
        if s:
            self.select_screen(s)
            self.canvas.fit([s])

    # ---------------------------------------------------------------- properties
    def load_props(self, light: bool = False) -> None:
        self._loading = True
        s = self.screen()
        sel = self.selected()
        e = sel[0] if len(sel) == 1 else None
        target = e or (s if s and not sel else None)
        for k, sp in self.geo.items():
            sp.setEnabled(target is not None)
            if target is not None:
                sp.setValue(getattr(target, k))
        if light:
            self._loading = False
            return
        if e:
            self.what.setText({"rect": "Rectangle", "ellipse": "Ellipse", "text": "Text", "line": "Line",
                               "image": "Picture", "instance": "Component copy"}[e.kind])
        elif sel:
            self.what.setText(f"{len(sel)} selected")
        elif s:
            self.what.setText("Component" if s.is_component else "Screen")
        else:
            self.what.setText("Nothing selected")
        self.name_edit.setEnabled(target is not None)
        self.name_edit.setText(target.name if target is not None else "")
        self.device.setEnabled(e is None and s is not None and not sel)
        is_text = bool(e and e.kind == "text")
        shape = bool(e and e.kind in ("rect", "ellipse", "text", "image"))
        self.fill_btn.setEnabled(bool(e and e.kind in ("rect", "ellipse", "text")) or (s is not None and not sel))
        fill = e.fill if e else (s.fill if s and not sel else "")
        _swatch(self.fill_btn, fill, "No fill")
        self.fill2_btn.setEnabled(bool(e and e.kind in ("rect", "ellipse", "text")))
        _swatch(self.fill2_btn, e.fill2 if e else "", "+ Gradient")
        self.stroke_btn.setEnabled(bool(e and e.kind != "instance"))
        _swatch(self.stroke_btn, e.stroke if e else "", "No outline")
        self.stroke_w.setEnabled(bool(e and e.kind != "instance"))
        self.stroke_w.setValue(e.stroke_w if e else 0)
        self.radius.setEnabled(bool(e and e.kind in ("rect", "image", "text")))
        self.radius.setValue(int(e.radius) if e else 0)
        self.opacity.setEnabled(e is not None)
        self.opacity.setValue(int(e.opacity) if e else 100)
        self.shadow.setEnabled(shape)
        self.shadow.setChecked(bool(e and e.shadow))
        for wdg in (self.text_edit, self.font_box, self.size_spin, self.bold, self.italic, self.align, self.valign,
                    self.colour_btn):
            wdg.setEnabled(is_text)
        if self.text_edit.toPlainText() != (e.text if is_text else ""):
            self.text_edit.setPlainText(e.text if is_text else "")
        if is_text:
            self.font_box.setCurrentFont(QFont(e.font))
            self.size_spin.setValue(int(e.size))
            self.bold.setChecked(e.bold)
            self.italic.setChecked(e.italic)
            self.align.setCurrentText(e.align)
            self.valign.setCurrentText(e.valign)
        _swatch(self.colour_btn, e.colour if is_text else "", "Colour")
        self.fit_box.setEnabled(bool(e and e.kind == "image"))
        if e and e.kind == "image":
            self.fit_box.setCurrentText(e.fit)
        # text overrides for a component copy
        while self.over_lay.rowCount():
            self.over_lay.removeRow(0)
        if e and e.kind == "instance":
            c = self.doc.screen(e.component)
            for ce in (c.elements if c else []):
                if ce.kind == "text":
                    le = QLineEdit(e.overrides.get(ce.id, ce.text))
                    le.editingFinished.connect(lambda ce=ce, le=le: self.set_override(ce, le.text()))
                    self.over_lay.addRow(ce.name, le)
        self.over_box.setVisible(bool(e and e.kind == "instance"))
        # prototype
        self.link_box.clear()
        self.link_box.addItem("Nothing", "")
        self.link_box.addItem("Back to the previous screen", "back")
        for o in self.doc.screens_only():
            if not s or o.id != s.id:
                self.link_box.addItem(o.name, o.id)
        can_link = bool(e) and s is not None
        self.link_box.setEnabled(can_link)
        self.trans_box.setEnabled(can_link and bool(e.link))
        if e:
            i = self.link_box.findData(e.link)
            self.link_box.setCurrentIndex(max(0, i))
            self.trans_box.setCurrentText(e.transition)
        self.home_box.setEnabled(bool(s and not s.is_component and not sel))
        self.home_box.setChecked(bool(s and s.id == self.doc.home))
        self._loading = False

    def set_field(self, key: str, value) -> None:
        if self._loading:
            return
        sel = self.selected()
        s = self.screen()
        if key in ("fill", "name") and not sel and s:
            if getattr(s, key) != value:
                setattr(s, key, value)
                self.changed(key)
                self.refresh_lists()
            return
        changed = False
        for e in sel:
            if hasattr(e, key) and getattr(e, key) != value:
                setattr(e, key, value)
                changed = True
        if changed:
            self.changed(key)
            if key == "name":
                self.refresh_layers()

    def set_geo(self, key: str) -> None:
        if self._loading:
            return
        v = self.geo[key].value()
        sel = self.selected()
        s = self.screen()
        if len(sel) == 1:
            setattr(sel[0], key, v)
        elif s and not sel:
            setattr(s, key, max(1, v) if key in "wh" else v)
        else:
            return
        self.changed("Size")

    def set_device(self, i: int) -> None:
        s = self.screen()
        if i <= 0 or not s:
            return
        s.w, s.h = D.DEVICES[self.device.itemText(i)]
        self.device.setCurrentIndex(0)
        self.changed("Screen size")
        self.load_props()

    def pick_colour(self, key: str) -> None:
        sel = self.selected()
        s = self.screen()
        cur = getattr(sel[0], key) if sel else (s.fill if s else "")
        dlg = QColorDialog(QColor(cur or "#ffffff"), self)
        dlg.setOption(QColorDialog.ShowAlphaChannel, False)
        bb = dlg.findChild(QDialogButtonBox)
        cleared = []
        if bb and key != "colour":
            b = bb.addButton("None", QDialogButtonBox.ResetRole)
            b.clicked.connect(lambda: (cleared.append(1), dlg.accept()))
        if dlg.exec():
            val = "" if cleared else dlg.currentColor().name()
            if key == "stroke" and val:
                for e in sel:
                    if e.stroke_w == 0:
                        e.stroke_w = 1
            self.set_field(key, val)
            self.load_props()

    def text_changed(self) -> None:
        if self._loading:
            return
        sel = self.selected()
        if len(sel) == 1 and sel[0].kind == "text":
            sel[0].text = self.text_edit.toPlainText()
            self.modified = True
            self.canvas.update()
            self._text_timer = getattr(self, "_text_timer", None) or QTimer(self, singleShot=True, interval=600,
                                                                            timeout=lambda: self.changed("Text"))
            self._text_timer.start()

    def set_override(self, ce: D.Element, text: str) -> None:
        sel = self.selected()
        if len(sel) == 1 and sel[0].kind == "instance":
            e = sel[0]
            if text == ce.text:
                e.overrides.pop(ce.id, None)
            else:
                e.overrides[ce.id] = text
            self.changed("Text")

    def set_link(self, i: int) -> None:
        sel = self.selected()
        if len(sel) == 1:
            sel[0].link = self.link_box.itemData(i) or ""
            if sel[0].link and not self.proto:
                self.proto_act.setChecked(True)
                self.toggle_proto()
            self.changed("Link")
            self.load_props()

    def set_home(self) -> None:
        s = self.screen()
        if s and not s.is_component and self.doc.home != s.id:
            self.doc.home = s.id
            self.changed("Start screen")
            self.refresh_lists()

    # ---------------------------------------------------------------- editing
    def changed(self, what: str = "") -> None:
        self.modified = True
        self.undo_stack.append(self.doc.snapshot())
        del self.undo_stack[:-100]
        self.redo_stack.clear()
        if what in ("New screen", "Make component", "Delete screen", "Rename", "Duplicate screen", "Detach", "Open"):
            self.refresh_lists()
        elif what in ("Move", "Resize", "Add rect", "Add ellipse", "Add text", "Add line", "Add image",
                      "Add instance", "Delete", "Order", "Paste", "Duplicate", "Show/hide", "Lock", "Link"):
            self.refresh_layers()
        if self.screen() and self.screen().is_component:
            self.refresh_lists()
        self.canvas.update()
        self.update_title()

    def _restore(self, snap: dict) -> None:
        self.doc.restore(snap)
        if not self.screen():
            self.sel_screen = None
        self.sel = [i for i in self.sel if self.screen() and self.screen().find(i)]
        self.modified = True
        self.refresh_lists()
        self.load_props()
        self.canvas.update()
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

    def delete(self) -> None:
        s = self.screen()
        if s and self.sel:
            s.elements = [e for e in s.elements if e.id not in self.sel]
            self.sel = []
            self.changed("Delete")
            self.load_props()
        elif s:
            self.delete_screen()

    def copy(self) -> None:
        self.clip = [copy.deepcopy(e) for e in self.selected()]

    def paste(self) -> None:
        s = self.screen()
        if not s or not self.clip:
            return
        new = []
        for e in self.clip:
            n = copy.deepcopy(e)
            n.id = D._id()
            if any(o.x == n.x and o.y == n.y for o in s.elements):
                n.x += 16
                n.y += 16
            s.elements.append(n)
            new.append(n)
        self.clip = [copy.deepcopy(n) for n in new]
        self.sel = [n.id for n in new]
        self.changed("Paste")
        self.selection_changed()

    def duplicate(self) -> None:
        if self.sel:
            self.copy()
            self.paste()
        elif self.screen():
            self.duplicate_screen()

    def restack(self, how: str) -> None:
        s = self.screen()
        if not s or not self.sel:
            return
        sel = [e for e in s.elements if e.id in self.sel]
        rest = [e for e in s.elements if e.id not in self.sel]
        if how == "front":
            s.elements = rest + sel
        elif how == "back":
            s.elements = sel + rest
        else:
            els = s.elements
            idx = sorted(els.index(e) for e in sel)
            if how == "up":
                for i in reversed(idx):
                    if i + 1 < len(els) and els[i + 1].id not in self.sel:
                        els[i], els[i + 1] = els[i + 1], els[i]
            else:
                for i in idx:
                    if i > 0 and els[i - 1].id not in self.sel:
                        els[i], els[i - 1] = els[i - 1], els[i]
        self.changed("Order")

    def align(self, how: str) -> None:
        s = self.screen()
        sel = self.selected()
        if not s or not sel:
            return
        if len(sel) == 1:
            box = QRectF(0, 0, s.w, s.h)             # one thing: align to the screen
        else:
            box = sel[0].rect()
            for e in sel[1:]:
                box = box.united(e.rect())
        for e in sel:
            if how == "left":
                e.x = box.left()
            elif how == "right":
                e.x = box.right() - e.w
            elif how == "hcentre":
                e.x = box.center().x() - e.w / 2
            elif how == "top":
                e.y = box.top()
            elif how == "bottom":
                e.y = box.bottom() - e.h
            elif how == "vcentre":
                e.y = box.center().y() - e.h / 2
        self.changed("Align")
        self.load_props()

    def distribute(self, axis: str) -> None:
        sel = sorted(self.selected(), key=lambda e: getattr(e, axis))
        if len(sel) < 3:
            return
        size = "w" if axis == "x" else "h"
        start = getattr(sel[0], axis)
        end = getattr(sel[-1], axis) + getattr(sel[-1], size)
        gap = (end - start - sum(getattr(e, size) for e in sel)) / (len(sel) - 1)
        pos = start
        for e in sel:
            setattr(e, axis, pos)
            pos += getattr(e, size) + gap
        self.changed("Distribute")

    def toggle_visible(self) -> None:
        for e in self.selected():
            e.visible = not e.visible
        self.changed("Show/hide")

    def toggle_lock(self) -> None:
        for e in self.selected():
            e.locked = not e.locked
        self.changed("Lock")

    def rename_layer(self) -> None:
        sel = self.selected()
        if len(sel) == 1:
            name, ok = QInputDialog.getText(self, "Rename", "Name", text=sel[0].name)
            if ok and name.strip():
                sel[0].name = name.strip()
                self.changed("Rename")

    def add_picture(self, path: str | None = None) -> D.Element | None:
        s = self.screen()
        if not s:
            QMessageBox.information(self, APP, "Pick a screen first.")
            return None
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Add picture", str(Path.home() / "Pictures"),
                                                  "Pictures (*.png *.jpg *.jpeg *.webp *.svg *.bmp *.gif)")
            if not path:
                return None
        try:
            key = self.doc.add_media(path)
        except (D.DesignError, OSError) as e:
            QMessageBox.warning(self, APP, str(e))
            return None
        img = self.doc.image(key)
        k = min(1.0, s.w * 0.8 / img.width(), s.h * 0.5 / img.height())
        w, h = round(img.width() * k), round(img.height() * k)
        e = self.doc.add(s, "image", image=key, x=round((s.w - w) / 2), y=round((s.h - h) / 2), w=w, h=h, fill="",
                         name=Path(path).stem[:30])
        self.changed("Add image")
        self.select_elements(s, [e])
        return e

    # ---------------------------------------------------------------- components
    def make_component(self) -> None:
        s = self.screen()
        sel = self.selected()
        if not s or not sel:
            QMessageBox.information(self, APP, "Select the parts that make up the component first.")
            return
        name = sel[0].name if len(sel) == 1 else "Component"
        try:
            comp, inst = self.doc.make_component(s, sel, name)
        except D.DesignError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self.changed("Make component")
        self.select_elements(s, [inst])
        self.tabs.setCurrentIndex(2)
        self.statusBar().showMessage(f"Made the component \"{comp.name}\". Change its main copy and every copy "
                                     "follows.", 6000)

    def insert_component(self, cid: str) -> None:
        s = self.screen()
        c = self.doc.screen(cid)
        if not c:
            return
        if not s or s.is_component and self.doc._uses(cid, s.id):
            targets = self.doc.screens_only()
            if not targets:
                return
            s = targets[0]
        e = self.doc.add(s, "instance", component=cid, x=round((s.w - c.w) / 2), y=round((s.h - c.h) / 2),
                         w=c.w, h=c.h)
        self.changed("Add instance")
        self.select_elements(s, [e])

    def detach(self) -> None:
        s = self.screen()
        sel = self.selected()
        if s and len(sel) == 1 and sel[0].kind == "instance":
            out = self.doc.detach(s, sel[0])
            self.changed("Detach")
            self.select_elements(s, out)

    def edit_main(self, cid: str | None = None) -> None:
        if cid is None:
            sel = self.selected()
            cid = sel[0].component if len(sel) == 1 and sel[0].kind == "instance" else None
        c = self.doc.screen(cid) if cid else None
        if c:
            self.select_screen(c)
            self.canvas.fit([c])

    # ---------------------------------------------------------------- screens
    def new_screen(self, w: float, h: float, name: str = "") -> D.Screen:
        n = sum(1 for s in self.doc.screens_only() if s.name.startswith(name)) + 1 if name else 0
        s = self.doc.add_screen(f"{name} {n}" if name else "", w, h)
        self.changed("New screen")
        self.select_screen(s)
        self.canvas.fit([s])
        return s

    def new_screen_at(self, cp: QPointF) -> None:
        ref = self.doc.screens_only()[-1] if self.doc.screens_only() else None
        w, h = (ref.w, ref.h) if ref else D.DEVICES["Phone (393 × 852)"]
        s = self.doc.add_screen("", w, h, round(cp.x()), round(cp.y()))
        self.changed("New screen")
        self.select_screen(s)

    def duplicate_screen(self) -> None:
        s = self.screen()
        if s:
            n = self.doc.duplicate_screen(s)
            self.changed("Duplicate screen")
            self.select_screen(n)

    def rename_screen(self) -> None:
        s = self.screen()
        if not s:
            return
        name, ok = QInputDialog.getText(self, "Rename screen", "Name", text=s.name)
        if ok and name.strip():
            s.name = name.strip()
            self.changed("Rename")
            self.load_props()

    def delete_screen(self) -> None:
        s = self.screen()
        if not s:
            return
        used = sum(1 for o in self.doc.screens for e in o.elements if e.component == s.id or e.link == s.id)
        if used and QMessageBox.question(self, APP, f"\"{s.name}\" is used {used} time(s) (copies or links). "
                                         "Delete it anyway?") != QMessageBox.Yes:
            return
        self.doc.remove_screen(s)
        self.select_screen(None)
        self.changed("Delete screen")

    # ---------------------------------------------------------------- preview
    def preview(self, start: str | None = None) -> PreviewWindow | None:
        start = start or self.doc.home
        s = self.doc.screen(start)
        if not s or s.is_component:
            start = self.doc.home
        if not self.doc.screen(start):
            QMessageBox.information(self, APP, "Make a screen first.")
            return None
        dlg = PreviewWindow(self, self.doc, start)
        dlg.setModal(False)
        dlg.show()
        self._preview = dlg
        return dlg

    # ---------------------------------------------------------------- keys
    def keyPressEvent(self, ev) -> None:
        k = ev.key()
        if k == Qt.Key_Space and not ev.isAutoRepeat():
            self.space_down = True
            self.canvas.setCursor(Qt.OpenHandCursor)
            return
        if k == Qt.Key_Escape:
            if self.tool != "select":
                self.set_tool("select")
            else:
                self.sel = []
                self.selection_changed()
            return
        if k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.sel:
            step = 10 if ev.modifiers() & Qt.ShiftModifier else 1
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0)
            dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(k, 0)
            for e in self.selected():
                e.x += dx
                e.y += dy
            self.changed("Nudge")
            self.load_props(light=True)
            return
        if k == Qt.Key_Backspace and self.sel:
            self.delete()
            return
        super().keyPressEvent(ev)

    def keyReleaseEvent(self, ev) -> None:
        if ev.key() == Qt.Key_Space and not ev.isAutoRepeat():
            self.space_down = False
            self.canvas.setCursor(Qt.ArrowCursor)
        super().keyReleaseEvent(ev)

    # ---------------------------------------------------------------- files
    def update_title(self) -> None:
        name = self.path.name if self.path else "Untitled"
        self.setWindowTitle(f"{'• ' if self.modified else ''}{name} — {APP}")

    def ok_to_leave(self) -> bool:
        if not self.modified:
            return True
        r = QMessageBox.question(self, APP, "Save changes first?", QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def set_doc(self, d: D.Design, path: Path | None) -> None:
        self.doc = d
        self.path = path
        self.sel_screen = None
        self.sel = []
        self.undo_stack = [d.snapshot()]
        self.redo_stack = []
        self.modified = False
        self.refresh_lists()
        self.load_props()
        self.canvas.fit()
        self.update_title()

    def new_dialog(self) -> None:
        if not self.ok_to_leave():
            return
        dlg = NewDialog(self)
        if dlg.exec():
            self.set_doc(dlg.doc(), None)

    def open_dialog(self) -> None:
        if not self.ok_to_leave():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open", str(Path.home() / "Documents"), "Future Design (*.mydesign)")
        if path:
            self.open_file(path)

    def open_file(self, path: str | Path) -> bool:
        try:
            self.set_doc(D.Design.load(path), Path(path))
        except (D.DesignError, OSError) as e:
            QMessageBox.warning(self, APP, str(e))
            return False
        return True

    def save(self) -> bool:
        return self.write(self.path) if self.path else self.save_as()

    def save_as(self) -> bool:
        stem = self.path.stem if self.path else "Design"
        path, _ = QFileDialog.getSaveFileName(self, "Save as", str(Path.home() / "Documents" / (stem + ".mydesign")),
                                              "Future Design (*.mydesign)")
        if not path:
            return False
        if not path.endswith(".mydesign"):
            path += ".mydesign"
        return self.write(Path(path))

    def write(self, path: Path) -> bool:
        try:
            self.doc.save(path)
        except OSError as e:
            QMessageBox.warning(self, APP, f"Couldn't save: {e}")
            return False
        self.path = path
        self.modified = False
        self.update_title()
        self.statusBar().showMessage(f"Saved {path.name}", 4000)
        return True

    def export_dialog(self) -> None:
        s = self.screen()
        dlg = ExportDialog(self, s is not None)
        if not dlg.exec():
            return
        which = dlg.which.currentText()
        screens = [s] if which == "This screen" else (self.doc.screens_only() if which == "All screens"
                                                      else list(self.doc.screens))
        fmt = dlg.fmt.currentIndex()
        if fmt == 4:
            path, _ = QFileDialog.getSaveFileName(self, "Export PDF", str(Path.home() / "Documents" /
                                                  ((self.path.stem if self.path else "Design") + ".pdf")), "PDF (*.pdf)")
            if path:
                self.export_to(path, screens, "pdf")
            return
        folder = QFileDialog.getExistingDirectory(self, "Export into this folder", str(Path.home() / "Pictures"))
        if folder:
            self.export_to(folder, screens, ["png1", "png2", "png3", "svg"][fmt])

    def export_to(self, where: str, screens: list[D.Screen], fmt: str) -> list[Path]:
        out = []
        try:
            if fmt == "pdf":
                out = [self.doc.export_pdf(where, screens)]
            else:
                folder = Path(where)
                folder.mkdir(parents=True, exist_ok=True)
                used = set()
                for s in screens:
                    base = "".join(c if c.isalnum() or c in " -_" else "_" for c in s.name).strip() or "Screen"
                    name, i = base, 2
                    while name in used:
                        name, i = f"{base} {i}", i + 1
                    used.add(name)
                    if fmt == "svg":
                        out.append(self.doc.export_svg(s, folder / f"{name}.svg"))
                    else:
                        k = int(fmt[-1])
                        out.append(self.doc.export_png(s, folder / (f"{name}@{k}x.png" if k > 1 else f"{name}.png"), k))
        except (D.DesignError, OSError) as e:
            QMessageBox.warning(self, APP, f"Couldn't export: {e}")
            return []
        self.statusBar().showMessage(f"Exported {len(out)} file{'s' if len(out) != 1 else ''}", 6000)
        return out

    def closeEvent(self, e) -> None:
        if self.ok_to_leave():
            e.accept()
        else:
            e.ignore()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP)
    app.setDesktopFileName("future-design")
    _look.apply(app, ACCENT, dark=True)
    w = DesignWindow(argv[1] if len(argv) > 1 else None)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
