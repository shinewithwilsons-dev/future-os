"""Future Vector: the Future Studio illustration app. Drawings are saved as plain SVG."""
from __future__ import annotations

import math
import sys
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt, QTimer
from PySide6.QtGui import (QAction, QActionGroup, QBrush, QColor, QFont, QFontMetricsF, QGradient, QImage,
                           QKeySequence, QTextCharFormat, QTextCursor,
                           QPageSize, QPainter, QPainterPath, QPainterPathStroker, QPen, QPixmap, QTransform)
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDockWidget, QDoubleSpinBox, QFileDialog, QFontComboBox, QFormLayout,
                               QGraphicsItem, QGraphicsItemGroup, QGraphicsPathItem, QGraphicsPixmapItem,
                               QGraphicsRectItem, QGraphicsScene, QGraphicsTextItem, QGraphicsView, QHBoxLayout,
                               QInputDialog, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QSlider, QSpinBox, QToolBar, QToolButton, QWidget)

from .svgio import Drawing, Gradient, Shape, SvgError, fill_brush, read_svg, solid, write_svg

APP = "Future Vector"
ACCENT = "#f26b3a"
HANDLE = 8
SHAPE_NAMES = {"rect": "Rectangle", "round": "Rounded rectangle", "ellipse": "Ellipse", "polygon": "Polygon",
               "star": "Star", "line": "Line"}
SIZES = {"A4 portrait (210 × 297 mm)": (794, 1123), "A4 landscape": (1123, 794), "Letter": (816, 1056),
         "Square logo (1000 × 1000)": (1000, 1000), "Full HD (1920 × 1080)": (1920, 1080),
         "Social post (1080 × 1080)": (1080, 1080), "Business card (85 × 55 mm)": (321, 208),
         "Icon (512 × 512)": (512, 512)}
TOOLS = [("select", "➤", "V", "Selection (V): move, resize with the handles, rotate with the round handle"),
         ("node", "⌖", "A", "Direct selection (A): drag the points of a path"),
         ("pen", "✒", "P", "Pen (P): click for corners, drag for curves, click the first point to close, Enter to finish"),
         ("pencil", "✎", "N", "Pencil (N): draw freehand, smoothed when you let go"),
         ("rect", "▭", "M", "Rectangle (M). Shift makes a square"),
         ("round", "▢", "Shift+M", "Rounded rectangle"),
         ("ellipse", "◯", "L", "Ellipse (L). Shift makes a circle"),
         ("polygon", "⬠", "Shift+L", "Polygon"),
         ("star", "★", "Shift+S", "Star"),
         ("line", "╱", "\\", "Line (\\)"),
         ("text", "T", "T", "Text (T): click and type"),
         ("picker", "💧", "I", "Eyedropper (I): copies an object's colours to the selection"),
         ("hand", "✋", "H", "Hand (H, or hold Space)"),
         ("zoom", "🔍", "Z", "Zoom (Z): click to zoom in, Alt+click to zoom out")]


# ---------------------------------------------------------------------------
# Drawing objects
# ---------------------------------------------------------------------------
def _pen(stroke, width: float) -> QPen:
    if not stroke or width <= 0:
        return QPen(Qt.NoPen)
    return QPen(fill_brush(stroke), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def _box_gradient(g: Gradient, r: QRectF) -> QGradient:
    """The gradient in absolute coordinates over rectangle r (lines have no height, so allow for that)."""
    q = g.qgradient()
    q.setCoordinateMode(QGradient.LogicalMode)
    w, h = max(r.width(), 1.0), max(r.height(), 1.0)
    x0, y0 = r.left(), r.top()
    if g.kind == "radial":
        q.setCenter(x0 + g.cx * w, y0 + g.cy * h)
        q.setFocalPoint(x0 + g.fx * w, y0 + g.fy * h)
        q.setRadius(g.r * max(w, h))
    else:
        q.setStart(x0 + g.x1 * w, y0 + g.y1 * h)
        q.setFinalStop(x0 + g.x2 * w, y0 + g.y2 * h)
    return q


class VPath(QGraphicsPathItem):
    def __init__(self, path: QPainterPath, fill: str | None, stroke: str | None, width: float, name: str = "") -> None:
        super().__init__(path)
        self.fill, self.stroke, self.width, self.name = fill, stroke, width, name
        self.restyle()
        _flags(self)

    def restyle(self) -> None:
        self.setBrush(fill_brush(self.fill) if self.fill else Qt.NoBrush)
        pen = _pen(self.stroke, self.width)
        if isinstance(self.stroke, Gradient) and self.width > 0:
            pen.setBrush(QBrush(_box_gradient(self.stroke, self.path().boundingRect())))
        self.setPen(pen)

    def setPath(self, path: QPainterPath) -> None:
        super().setPath(path)
        if isinstance(self.stroke, Gradient):        # an outline gradient follows the shape's box
            self.restyle()

    def paint(self, p, option, widget=None) -> None:
        from PySide6.QtWidgets import QStyle
        option.state &= ~QStyle.State_Selected
        super().paint(p, option, widget)


class VText(QGraphicsTextItem):
    def __init__(self, text: str, font: QFont, fill: str | None, name: str = "") -> None:
        super().__init__(text)
        self.fill, self.stroke, self.width, self.name = fill, None, 0, name
        self.setFont(font)
        self.document().setDocumentMargin(0)
        self._styling = False
        self.document().contentsChanged.connect(self._recolour)
        self.restyle()
        _flags(self)

    def restyle(self) -> None:
        self.setDefaultTextColor(QColor(solid(self.fill) or "#000000"))
        self._recolour()

    def _recolour(self) -> None:
        """Paint the letters with the fill; a gradient is stretched over the text's own box."""
        if self._styling:
            return
        self._styling = True
        try:
            if isinstance(self.fill, Gradient):
                brush = QBrush(_box_gradient(self.fill, QRectF(QPointF(0, 0), self.document().size())))
            else:
                brush = QBrush(QColor(solid(self.fill) or "#000000"))
            fmt = QTextCharFormat()
            fmt.setForeground(brush)
            cur = QTextCursor(self.document())
            cur.select(QTextCursor.Document)
            cur.mergeCharFormat(fmt)
        finally:
            self._styling = False

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        c = self.textCursor()
        c.clearSelection()
        self.setTextCursor(c)

    def paint(self, p, option, widget=None) -> None:
        from PySide6.QtWidgets import QStyle
        option.state &= ~(QStyle.State_Selected | QStyle.State_HasFocus)
        super().paint(p, option, widget)


class VImage(QGraphicsPixmapItem):
    def __init__(self, data: bytes, w: float, h: float, name: str = "") -> None:
        pm = QPixmap()
        pm.loadFromData(data)
        super().__init__(pm)
        self.data, self.name = data, name
        self.fill = self.stroke = None
        self.width = 0
        self.setTransformationMode(Qt.SmoothTransformation)
        self.base = QTransform.fromScale(w / max(1, pm.width()), h / max(1, pm.height())) if w and h else QTransform()
        _flags(self)

    def restyle(self) -> None:
        pass


class VGroup(QGraphicsItemGroup):
    def __init__(self, name: str = "") -> None:
        super().__init__()
        self.name = name
        self.fill = self.stroke = None
        self.width = 0
        _flags(self)

    def restyle(self) -> None:
        pass

    def paint(self, p, option, widget=None) -> None:
        pass


def _flags(item: QGraphicsItem) -> None:
    item.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable)


def _top(item) -> bool:
    # topLevelItem(), not parentItem(): in PySide6 6.12 calling parentItem() on a top-level item hands
    # ownership back to Python, and the item is deleted once the wrapper is garbage collected.
    return item.topLevelItem() is item


def is_obj(item) -> bool:
    return isinstance(item, (VPath, VText, VImage, VGroup))


def apply_transform(item, t: QTransform) -> None:
    """Apply a scene-space transform to an object for good (paths get new points)."""
    if isinstance(item, VPath):
        item.setPath(t.map(item.path()))
        item.width *= math.sqrt(abs(t.determinant())) or 1
        item.restyle()
    elif isinstance(item, VGroup):
        for c in item.childItems():
            apply_transform(c, t)
    else:
        item.setTransform(item.transform() * t)


def bake_pos(item) -> None:
    if item.pos() != QPointF(0, 0):
        t = QTransform.fromTranslate(item.pos().x(), item.pos().y())
        item.setPos(0, 0)
        apply_transform(item, t)


def geom(item):
    if isinstance(item, VPath):
        return (QPainterPath(item.path()), item.width)
    if isinstance(item, VGroup):
        return [geom(c) for c in item.childItems()]
    return QTransform(item.transform())


def set_geom(item, g) -> None:
    if isinstance(item, VPath):
        item.setPath(QPainterPath(g[0]))
        item.width = g[1]
        item.restyle()
    elif isinstance(item, VGroup):
        for c, cg in zip(item.childItems(), g):
            set_geom(c, cg)
    else:
        item.setTransform(g)


# ---- conversion between the scene and SVG shapes ---------------------------
def item_to_shape(item) -> Shape:
    op = item.opacity()
    if isinstance(item, VPath):
        return Shape("path", QPainterPath(item.path()), item.fill, item.stroke, item.width, op, item.name)
    if isinstance(item, VText):
        f = item.font()
        return Shape("text", fill=item.fill, opacity=op, name=item.name, text=item.toPlainText(), font=f.family(),
                     size=f.pixelSize() if f.pixelSize() > 0 else f.pointSizeF() * 4 / 3, bold=f.bold(),
                     italic=f.italic(), transform=QTransform(item.transform()))
    if isinstance(item, VImage):
        pm = item.pixmap()
        return Shape("image", fill=None, opacity=op, name=item.name, image=item.data, w=pm.width(), h=pm.height(),
                     transform=QTransform(item.transform()))
    return Shape("group", name=item.name, opacity=op,
                 children=[item_to_shape(c) for c in sorted(item.childItems(), key=lambda c: c.zValue())])


def shape_to_item(s: Shape):
    if s.kind == "path":
        it = VPath(s.path, s.fill, s.stroke, s.width, s.name)
    elif s.kind == "text":
        f = QFont(s.font)
        f.setPixelSize(max(1, round(s.size)))
        f.setBold(s.bold)
        f.setItalic(s.italic)
        it = VText(s.text, f, s.fill, s.name)
        it.setTransform(s.transform)
    elif s.kind == "image":
        it = VImage(s.image, s.w, s.h, s.name)
        it.setTransform(it.base * s.transform)
    else:
        it = VGroup(s.name)
        for z, c in enumerate(s.children):
            ci = shape_to_item(c)
            ci.setZValue(z)
            it.addToGroup(ci)
            ci.setFlag(QGraphicsItem.ItemIsSelectable, False)
            ci.setFlag(QGraphicsItem.ItemIsMovable, False)
    if s.opacity < 1:
        it.setOpacity(s.opacity)
    return it


# ---------------------------------------------------------------------------
# Shapes made by the tools
# ---------------------------------------------------------------------------
def make_shape(kind: str, r: QRectF, sides: int = 5, inner: float = 0.45, radius: float = 0.15) -> QPainterPath:
    p = QPainterPath()
    if kind == "rect":
        p.addRect(r)
    elif kind == "round":
        rr = min(r.width(), r.height()) * radius
        p.addRoundedRect(r, rr, rr)
    elif kind == "ellipse":
        p.addEllipse(r)
    elif kind in ("polygon", "star"):
        c = r.center()
        n = max(3, sides) * (2 if kind == "star" else 1)
        pts = []
        for k in range(n):
            a = -math.pi / 2 + k * 2 * math.pi / n
            f = inner if kind == "star" and k % 2 else 1.0
            pts.append(QPointF(c.x() + math.cos(a) * r.width() / 2 * f, c.y() + math.sin(a) * r.height() / 2 * f))
        p.moveTo(pts[0])
        for q in pts[1:]:
            p.lineTo(q)
        p.closeSubpath()
    return p


def simplify(pts: list[QPointF], tol: float) -> list[QPointF]:
    """Ramer–Douglas–Peucker."""
    if len(pts) < 3:
        return pts
    a, b = pts[0], pts[-1]
    dx, dy = b.x() - a.x(), b.y() - a.y()
    L = math.hypot(dx, dy) or 1e-9
    far, idx = -1.0, 0
    for i in range(1, len(pts) - 1):
        d = abs(dy * pts[i].x() - dx * pts[i].y() + b.x() * a.y() - b.y() * a.x()) / L
        if d > far:
            far, idx = d, i
    if far <= tol:
        return [a, b]
    return simplify(pts[:idx + 1], tol)[:-1] + simplify(pts[idx:], tol)


def smooth_path(pts: list[QPointF], closed: bool = False) -> QPainterPath:
    """Catmull-Rom spline through the points, written as cubic Béziers."""
    p = QPainterPath()
    if not pts:
        return p
    p.moveTo(pts[0])
    if len(pts) == 2:
        p.lineTo(pts[1])
        return p
    for i in range(len(pts) - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[i + 2] if i + 2 < len(pts) else p2
        p.cubicTo(p1 + (p2 - p0) / 6, p2 - (p3 - p1) / 6, p2)
    if closed:
        p.closeSubpath()
    return p


# ---------------------------------------------------------------------------
# Selection handles and node editing
# ---------------------------------------------------------------------------
class Handles(QGraphicsItem):
    """Bounding box around the selection: 8 resize handles and a round rotate handle."""

    def __init__(self, win: "VectorWindow") -> None:
        super().__init__()
        self.win = win
        self.setZValue(1e9)
        self.box = QRectF()
        self.drag = None
        self.setAcceptHoverEvents(True)

    def k(self) -> float:
        return 1 / max(0.01, self.win.view.transform().m11())

    def refresh(self) -> None:
        sel = self.win.selected()
        self.prepareGeometryChange()
        if sel and self.win.tool == "select":
            r = QRectF()
            for it in sel:
                r = r.united(it.sceneBoundingRect())
            self.box = r
        else:
            self.box = QRectF()
        self.update()

    def handles(self) -> dict[str, QRectF]:
        if self.box.isNull():
            return {}
        b, s = self.box, HANDLE * self.k()
        pts = {"tl": b.topLeft(), "t": QPointF(b.center().x(), b.top()), "tr": b.topRight(),
               "l": QPointF(b.left(), b.center().y()), "r": QPointF(b.right(), b.center().y()),
               "bl": b.bottomLeft(), "b": QPointF(b.center().x(), b.bottom()), "br": b.bottomRight(),
               "rot": QPointF(b.center().x(), b.top() - 26 * self.k())}
        return {n: QRectF(p.x() - s / 2, p.y() - s / 2, s, s) for n, p in pts.items()}

    def boundingRect(self) -> QRectF:
        if self.box.isNull():
            return QRectF()
        m = 40 * self.k()
        return self.box.adjusted(-m, -m, m, m)

    def shape(self) -> QPainterPath:
        p = QPainterPath()
        for r in self.handles().values():
            p.addRect(r.adjusted(-2 * self.k(), -2 * self.k(), 2 * self.k(), 2 * self.k()))
        return p

    def paint(self, p: QPainter, *_a) -> None:
        if self.box.isNull():
            return
        k = self.k()
        p.setPen(QPen(QColor("#2f80ed"), 0))
        p.setBrush(Qt.NoBrush)
        p.drawRect(self.box)
        hs = self.handles()
        p.drawLine(QPointF(self.box.center().x(), self.box.top()), hs["rot"].center())
        p.setBrush(QColor("white"))
        for n, r in hs.items():
            if n == "rot":
                p.drawEllipse(r)
            else:
                p.drawRect(r)
        _ = k

    def hit(self, pos: QPointF) -> str | None:
        for n, r in self.handles().items():
            if r.adjusted(-2 * self.k(), -2 * self.k(), 2 * self.k(), 2 * self.k()).contains(pos):
                return n
        return None

    def hoverMoveEvent(self, e) -> None:
        n = self.hit(e.pos())
        cur = {"tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "tr": Qt.SizeBDiagCursor,
               "bl": Qt.SizeBDiagCursor, "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor, "l": Qt.SizeHorCursor,
               "r": Qt.SizeHorCursor, "rot": Qt.CrossCursor}.get(n)
        self.setCursor(cur) if cur else self.unsetCursor()

    def mousePressEvent(self, e) -> None:
        n = self.hit(e.pos())
        if not n:
            e.ignore()
            return
        self.win.snapshot()
        sel = self.win.selected()
        self.drag = {"h": n, "start": e.scenePos(), "box": QRectF(self.box), "items": [(it, geom(it)) for it in sel]}
        e.accept()

    def mouseMoveEvent(self, e) -> None:
        d = self.drag
        if not d:
            return
        b, n, pos = d["box"], d["h"], e.scenePos()
        if n == "rot":
            c = b.center()
            a0 = math.degrees(math.atan2(d["start"].y() - c.y(), d["start"].x() - c.x()))
            a1 = math.degrees(math.atan2(pos.y() - c.y(), pos.x() - c.x()))
            ang = a1 - a0
            if e.modifiers() & Qt.ShiftModifier:
                ang = round(ang / 15) * 15
            t = QTransform().translate(c.x(), c.y()).rotate(ang).translate(-c.x(), -c.y())
            self.win.statusBar().showMessage(f"Rotate {ang:.0f}°")
        else:
            ax = b.right() if "l" in n else b.left() if "r" in n else b.center().x()
            ay = b.bottom() if "t" in n else b.top() if "b" in n else b.center().y()
            sx = (pos.x() - ax) / (d["start"].x() - ax) if "l" in n or "r" in n else 1.0
            sy = (pos.y() - ay) / (d["start"].y() - ay) if "t" in n or "b" in n else 1.0
            if abs(d["start"].x() - ax) < 1e-6:
                sx = 1.0
            if abs(d["start"].y() - ay) < 1e-6:
                sy = 1.0
            if e.modifiers() & Qt.ShiftModifier and len(n) == 2:
                s = max(abs(sx), abs(sy))
                sx, sy = math.copysign(s, sx), math.copysign(s, sy)
            sx = sx if abs(sx) > 0.01 else 0.01
            sy = sy if abs(sy) > 0.01 else 0.01
            t = QTransform().translate(ax, ay).scale(sx, sy).translate(-ax, -ay)
            self.win.statusBar().showMessage(f"W {b.width() * abs(sx):.0f}  H {b.height() * abs(sy):.0f}")
        for it, g in d["items"]:
            set_geom(it, g)
            apply_transform(it, t)
        self.refresh()

    def mouseReleaseEvent(self, e) -> None:
        if self.drag:
            self.drag = None
            self.win.changed()


class Nodes(QGraphicsItem):
    """The points of one path, for the Direct selection tool."""

    def __init__(self, win: "VectorWindow") -> None:
        super().__init__()
        self.win = win
        self.target: VPath | None = None
        self.drag = None
        self.setZValue(1e9 + 1)

    def k(self) -> float:
        return 1 / max(0.01, self.win.view.transform().m11())

    def set_target(self, item: VPath | None) -> None:
        self.prepareGeometryChange()
        self.target = item
        self.update()

    def points(self) -> list[tuple[int, QPointF, bool]]:
        """(element index, point, is a curve control point)."""
        out = []
        if self.target is None:
            return out
        path = self.target.path()
        i = 0
        while i < path.elementCount():
            e = path.elementAt(i)
            if e.type == QPainterPath.CurveToElement:
                out.append((i, QPointF(e.x, e.y), True))
                c2 = path.elementAt(i + 1)
                out.append((i + 1, QPointF(c2.x, c2.y), True))
                p = path.elementAt(i + 2)
                out.append((i + 2, QPointF(p.x, p.y), False))
                i += 3
            else:
                out.append((i, QPointF(e.x, e.y), False))
                i += 1
        return out

    def boundingRect(self) -> QRectF:
        if self.target is None:
            return QRectF()
        return self.target.path().controlPointRect().adjusted(-20, -20, 20, 20) | QRectF()

    def shape(self) -> QPainterPath:
        p = QPainterPath()
        p.setFillRule(Qt.WindingFill)        # a closed path repeats its first point
        s = 10 * self.k()
        for _, pt, _c in self.points():
            p.addRect(QRectF(pt.x() - s / 2, pt.y() - s / 2, s, s))
        return p

    def paint(self, p: QPainter, *_a) -> None:
        if self.target is None:
            return
        k = self.k()
        pts = self.points()
        p.setPen(QPen(QColor("#2f80ed"), 0))
        path = self.target.path()
        for i, pt, ctrl in pts:          # handle lines from curve points to their controls
            if ctrl:
                anchor = path.elementAt(i - 1) if path.elementAt(i).type == QPainterPath.CurveToElement else \
                    path.elementAt(i + 1)
                p.drawLine(pt, QPointF(anchor.x, anchor.y))
        for _i, pt, ctrl in pts:
            s = (6 if ctrl else 8) * k
            p.setBrush(QColor("white") if not ctrl else QColor("#2f80ed"))
            if ctrl:
                p.drawEllipse(pt, s / 2, s / 2)
            else:
                p.drawRect(QRectF(pt.x() - s / 2, pt.y() - s / 2, s, s))

    def mousePressEvent(self, e) -> None:
        s = 10 * self.k()
        for i, pt, ctrl in self.points():
            if QRectF(pt.x() - s / 2, pt.y() - s / 2, s, s).contains(e.pos()):
                self.win.snapshot()
                self.drag = (i, ctrl, e.pos())
                e.accept()
                return
        e.ignore()

    def mouseMoveEvent(self, e) -> None:
        if not self.drag or self.target is None:
            return
        i, ctrl, last = self.drag
        delta = e.pos() - last
        path = QPainterPath(self.target.path())
        n = path.elementCount()

        def move(j: int) -> None:
            if 0 <= j < n:
                el = path.elementAt(j)
                path.setElementPositionAt(j, el.x + delta.x(), el.y + delta.y())
        if ctrl:
            move(i)
        else:
            moved = {i}
            el0 = path.elementAt(i)
            # the same point may close the shape: move its twin too
            for j in range(n):
                ej = path.elementAt(j)
                if j != i and abs(ej.x - el0.x) < 1e-6 and abs(ej.y - el0.y) < 1e-6 and \
                        ej.type != QPainterPath.CurveToElement and \
                        not (ej.type == QPainterPath.CurveToDataElement and path.elementAt(j - 1).type ==
                             QPainterPath.CurveToElement and j + 1 < n and
                             path.elementAt(j + 1).type == QPainterPath.CurveToDataElement):
                    moved.add(j)
            for j in sorted(moved):
                move(j)
                if j - 1 >= 0 and path.elementAt(j).type == QPainterPath.CurveToDataElement and \
                        path.elementAt(j - 1).type == QPainterPath.CurveToDataElement:
                    move(j - 1)                       # incoming control
                if j + 1 < n and path.elementAt(j + 1).type == QPainterPath.CurveToElement:
                    move(j + 1)                       # outgoing control
        self.target.setPath(path)
        self.drag = (i, ctrl, e.pos())
        self.prepareGeometryChange()
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self.drag:
            self.drag = None
            self.win.changed()


# ---------------------------------------------------------------------------
# Canvas
# ---------------------------------------------------------------------------
class Board(QGraphicsRectItem):
    def __init__(self, w: float, h: float) -> None:
        super().__init__(0, 0, w, h)
        self.setZValue(-1e9)
        self.bg: str | None = "#ffffff"
        self.setPen(Qt.NoPen)

    def paint(self, p: QPainter, *_a) -> None:
        r = self.rect()
        p.fillRect(r.translated(4, 4), QColor(0, 0, 0, 60))
        if self.bg:
            p.fillRect(r, QColor(self.bg))
        else:
            pm = QPixmap(16, 16)
            pm.fill(QColor("white"))
            q = QPainter(pm)
            q.fillRect(0, 0, 8, 8, QColor("#e6e6e6"))
            q.fillRect(8, 8, 8, 8, QColor("#e6e6e6"))
            q.end()
            p.fillRect(r, QBrush(pm))


class View(QGraphicsView):
    def __init__(self, scene: QGraphicsScene, win: "VectorWindow") -> None:
        super().__init__(scene)
        self.win = win
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setBackgroundBrush(QColor("#3a3a3a"))
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.d = None
        self.pen_pts: list[list[QPointF]] = []     # [anchor, out-handle offset]
        self.pencil: list[QPointF] = []
        self.preview = QGraphicsPathItem()
        self.preview.setZValue(1e9 - 1)
        self.preview.setPen(QPen(QColor("#2f80ed"), 0))
        scene.addItem(self.preview)
        self.space = False

    def fit(self) -> None:
        self.fitInView(self.win.board.rect().adjusted(-40, -40, 40, 40), Qt.KeepAspectRatio)
        self.win.zoom_changed()

    def zoom_by(self, f: float) -> None:
        z = self.transform().m11() * f
        if 0.02 < z < 64:
            self.scale(f, f)
            self.win.zoom_changed()

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier:
            self.zoom_by(1.2 if e.angleDelta().y() > 0 else 1 / 1.2)
        else:
            super().wheelEvent(e)

    def snap(self, p: QPointF) -> QPointF:
        if self.win.snap_box.isChecked():
            g = self.win.grid
            return QPointF(round(p.x() / g) * g, round(p.y() / g) * g)
        return p

    def _pen_path(self, extra: QPointF | None = None) -> QPainterPath:
        pts = self.pen_pts + ([[extra, QPointF()]] if extra is not None else [])
        p = QPainterPath()
        if not pts:
            return p
        p.moveTo(pts[0][0])
        for (a, ao), (b, bo) in zip(pts, pts[1:]):
            if ao.isNull() and bo.isNull():
                p.lineTo(b)
            else:
                p.cubicTo(a + ao, b - bo, b)
        return p

    def finish_pen(self, close: bool = False) -> None:
        if len(self.pen_pts) >= 2:
            path = self._pen_path()
            if close:
                a, ao = self.pen_pts[-1]
                b, bo = self.pen_pts[0]
                if ao.isNull() and bo.isNull():
                    path.lineTo(b)
                else:
                    path.cubicTo(a + ao, b - bo, b)
                path.closeSubpath()
            self.win.add_path(path, closed=close, name="Pen path")
        self.pen_pts = []
        self.preview.setPath(QPainterPath())

    def mousePressEvent(self, e) -> None:
        tool = self.win.tool
        sp = self.mapToScene(e.position().toPoint())
        if self.space or e.button() == Qt.MiddleButton or tool == "hand":
            self.setDragMode(QGraphicsView.ScrollHandDrag)
            fake = e.__class__(e.type(), e.position(), e.globalPosition(), Qt.LeftButton, Qt.LeftButton, e.modifiers())
            super().mousePressEvent(fake)
            return
        if e.button() != Qt.LeftButton:
            return super().mousePressEvent(e)
        if tool in ("select", "node"):
            if tool == "node":
                hit = [i for i in self.items(e.position().toPoint()) if isinstance(i, (Nodes,))]
                if not hit:
                    it = self.win.top_obj_at(sp)
                    self.win.nodes.set_target(it if isinstance(it, VPath) else None)
                    self.scene().clearSelection()
                    if it is not None:
                        it.setSelected(True)
                    if not isinstance(it, VPath):
                        return
                return super().mousePressEvent(e)
            if self.win.handles.hit(sp):
                return super().mousePressEvent(e)
            it = self.win.top_obj_at(sp)
            if it is not None:
                self.win.snapshot()
                self.d = {"move": True, "start": sp}
            return super().mousePressEvent(e)
        if tool == "zoom":
            self.zoom_by(0.5 if e.modifiers() & Qt.AltModifier else 2)
            return
        if tool == "picker":
            self.win.pick_style(sp)
            return
        if tool == "text":
            self.win.add_text(self.snap(sp))
            return
        if tool == "pen":
            sp = self.snap(sp)
            if len(self.pen_pts) >= 2 and (sp - self.pen_pts[0][0]).manhattanLength() < 8 / self.transform().m11():
                self.finish_pen(close=True)
                return
            self.pen_pts.append([sp, QPointF()])
            self.d = {"pen": True, "start": sp}
            return
        if tool == "pencil":
            self.pencil = [sp]
            self.d = {"pencil": True}
            return
        self.d = {"shape": tool, "start": self.snap(sp), "now": self.snap(sp)}

    def mouseMoveEvent(self, e) -> None:
        sp = self.mapToScene(e.position().toPoint())
        self.win.pos_lab.setText(f"X {sp.x():.0f}  Y {sp.y():.0f}")
        d = self.d
        if d and "pen" in d:
            self.pen_pts[-1][1] = sp - d["start"]
            self.preview.setPath(self._pen_path())
            return
        if d and "pencil" in d:
            self.pencil.append(sp)
            p = QPainterPath(self.pencil[0])
            for q in self.pencil[1:]:
                p.lineTo(q)
            self.preview.setPath(p)
            return
        if d and "shape" in d:
            d["now"] = self.snap(sp)
            self.preview.setPath(self.win.shape_path(d["shape"], d["start"], d["now"],
                                                     bool(e.modifiers() & Qt.ShiftModifier)))
            return
        if self.win.tool == "pen" and self.pen_pts:
            self.preview.setPath(self._pen_path(self.snap(sp)))
        super().mouseMoveEvent(e)
        if d and d.get("move"):
            self.win.handles.refresh()

    def mouseReleaseEvent(self, e) -> None:
        d, self.d = self.d, None
        if self.dragMode() == QGraphicsView.ScrollHandDrag:
            super().mouseReleaseEvent(e)
            self.setDragMode(QGraphicsView.RubberBandDrag)
            return
        if d and "pen" in d:
            return
        if d and "pencil" in d:
            pts = simplify(self.pencil, 1.5 / self.transform().m11())
            self.preview.setPath(QPainterPath())
            if len(pts) >= 2:
                closed = len(pts) > 3 and (pts[0] - pts[-1]).manhattanLength() < 10 / self.transform().m11()
                self.win.add_path(smooth_path(pts[:-1] + [pts[0]] if closed else pts, closed), closed=closed,
                                  name="Pencil stroke")
            self.pencil = []
            return
        if d and "shape" in d:
            self.preview.setPath(QPainterPath())
            path = self.win.shape_path(d["shape"], d["start"], d["now"], bool(e.modifiers() & Qt.ShiftModifier))
            if path.boundingRect().width() + path.boundingRect().height() > 3:
                self.win.add_path(path, closed=d["shape"] != "line", name=SHAPE_NAMES.get(d["shape"], ""))
            return
        super().mouseReleaseEvent(e)
        if d and d.get("move"):
            moved = False
            for it in self.win.selected():
                if it.pos() != QPointF(0, 0):
                    if self.win.snap_box.isChecked():
                        r = it.sceneBoundingRect()
                        s = self.snap(r.topLeft())
                        it.moveBy(s.x() - r.left(), s.y() - r.top())
                    bake_pos(it)
                    moved = True
            if moved:
                self.win.changed()
            else:
                self.win.discard_snapshot()
        self.win.handles.refresh()

    def mouseDoubleClickEvent(self, e) -> None:
        if self.win.tool == "pen":
            self.pen_pts = self.pen_pts[:-1] if len(self.pen_pts) > 2 else self.pen_pts
            self.finish_pen()
            return
        sp = self.mapToScene(e.position().toPoint())
        it = self.win.top_obj_at(sp)
        if isinstance(it, VText):
            it.setTextInteractionFlags(Qt.TextEditorInteraction)
            it.setFocus()
            return
        if isinstance(it, VPath) and self.win.tool == "select":
            self.win.set_tool("node")
            self.win.nodes.set_target(it)
            return
        super().mouseDoubleClickEvent(e)

    def keyPressEvent(self, e) -> None:
        f = self.scene().focusItem()
        if isinstance(f, VText) and f.textInteractionFlags() & Qt.TextEditable:
            if e.key() == Qt.Key_Escape:
                f.clearFocus()
                self.win.changed()
                return
            return super().keyPressEvent(e)
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self.space = True
            self.viewport().setCursor(Qt.OpenHandCursor)
            return
        if self.win.tool == "pen" and e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
            self.finish_pen()
            return
        sel = self.win.selected()
        if sel and e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = 10 if e.modifiers() & Qt.ShiftModifier else 1
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(e.key(), 0)
            dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(e.key(), 0)
            self.win.snapshot()
            for it in sel:
                apply_transform(it, QTransform.fromTranslate(dx, dy))
            self.win.changed()
            return
        if sel and e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.win.delete()
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e) -> None:
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self.space = False
            self.viewport().unsetCursor()
        super().keyReleaseEvent(e)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class VectorWindow(QMainWindow):
    count = 0

    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        VectorWindow.count += 1
        self.untitled = f"Drawing-{VectorWindow.count}"
        self.path: Path | None = None
        self.modified = False
        self.undo_stack: list[str] = []
        self.redo_stack: list[str] = []
        self.clip: str | None = None
        self.tool = "select"
        self.fill: str | None = "#c0603a"
        self.stroke: str | None = "#222222"
        self.stroke_w = 2.0
        self.grid = 10
        self.scene = QGraphicsScene(self)
        self.scene.setItemIndexMethod(QGraphicsScene.NoIndex)   # overlays change size often
        self.board = Board(1000, 700)
        self.scene.addItem(self.board)
        self.handles = Handles(self)
        self.scene.addItem(self.handles)
        self.nodes = Nodes(self)
        self.scene.addItem(self.nodes)
        self.view = View(self.scene, self)
        self.setCentralWidget(self.view)
        self.scene.selectionChanged.connect(self._selection_changed)
        self._toolbox()
        self._options()
        self._props_dock()
        self._menus()
        self.pos_lab, self.size_lab, self.zoom_lab = QLabel(), QLabel(), QLabel()
        for w in (self.size_lab, self.pos_lab, self.zoom_lab):
            self.statusBar().addPermanentWidget(w)
        self._style()
        self.resize(1400, 860)
        self.set_board(1000, 700)
        if path:
            self.open_path(Path(path))
        self.set_tool("select")
        self._title()
        QTimer.singleShot(0, self.view.fit)

    # ---- chrome --------------------------------------------------------
    def _toolbox(self) -> None:
        tb = QToolBar("Tools")
        tb.setObjectName("tools")
        tb.setMovable(False)
        tb.setOrientation(Qt.Vertical)
        self.addToolBar(Qt.LeftToolBarArea, tb)
        grp = QActionGroup(self)
        self.tool_actions = {}
        for key, label, sc, tip in TOOLS:
            a = QAction(label, self)
            a.setCheckable(True)
            a.setToolTip(tip)
            a.setShortcut(QKeySequence(sc))
            a.triggered.connect(lambda _=False, k=key: self.set_tool(k))
            grp.addAction(a)
            tb.addAction(a)
            self.tool_actions[key] = a
        tb.addSeparator()
        self.fill_btn, self.stroke_btn = QToolButton(), QToolButton()
        for b, which in ((self.fill_btn, "fill"), (self.stroke_btn, "stroke")):
            b.setFixedSize(30, 24)
            b.clicked.connect(lambda _=False, w=which: self.choose_colour(w))
            tb.addWidget(b)
        sw = QToolButton()
        sw.setText("⇄")
        sw.setToolTip("Swap fill and stroke (Shift+X)")
        sw.clicked.connect(self.swap_colours)
        tb.addWidget(sw)

    def _options(self) -> None:
        tb = QToolBar("Options")
        tb.setMovable(False)
        self.addToolBar(Qt.TopToolBarArea, tb)
        self.tool_lab = QLabel()
        self.tool_lab.setMinimumWidth(160)
        tb.addWidget(self.tool_lab)
        self.sides = QSpinBox()
        self.sides.setRange(3, 40)
        self.sides.setValue(5)
        self.inner = QSpinBox()
        self.inner.setRange(5, 95)
        self.inner.setValue(45)
        self.inner.setSuffix(" %")
        self.font_box = QFontComboBox()
        self.font_size = QSpinBox()
        self.font_size.setRange(4, 2000)
        self.font_size.setValue(48)
        self.font_size.setSuffix(" px")
        self.snap_box = QCheckBox("Snap to grid")
        self.opt = {}
        for key, label, w in (("sides", "Points / sides", self.sides), ("inner", "Inner radius", self.inner),
                              ("font", "Font", self.font_box), ("fsize", "Size", self.font_size)):
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(8, 0, 8, 0)
            h.addWidget(QLabel(label + ":"))
            h.addWidget(w)
            self.opt[key] = tb.addWidget(box)
        tb.addSeparator()
        tb.addWidget(self.snap_box)

    def _props_dock(self) -> None:
        dock = QDockWidget("Appearance", self)
        w = QWidget()
        f = QFormLayout(w)
        self.p_fill = QToolButton()
        self.p_fill.clicked.connect(lambda: self.choose_colour("fill"))
        self.p_fill_none = QCheckBox("None")
        self.p_fill_none.toggled.connect(lambda on: self.set_style(fill=None) if on else
                                         self.set_style(fill=self.fill or "#c0603a"))
        self.p_stroke = QToolButton()
        self.p_stroke.clicked.connect(lambda: self.choose_colour("stroke"))
        self.p_stroke_none = QCheckBox("None")
        self.p_stroke_none.toggled.connect(lambda on: self.set_style(stroke=None) if on else
                                           self.set_style(stroke=self.stroke or "#222222"))
        self.p_width = QDoubleSpinBox()
        self.p_width.setRange(0, 500)
        self.p_width.setDecimals(1)
        self.p_width.setSuffix(" px")
        self.p_width.setValue(self.stroke_w)
        self.p_width.editingFinished.connect(lambda: self.set_style(width=self.p_width.value()))
        self.p_op = QSlider(Qt.Horizontal)
        self.p_op.setRange(0, 100)
        self.p_op.setValue(100)
        self.p_op.sliderReleased.connect(lambda: self.set_opacity(self.p_op.value() / 100))
        self.p_grad = QToolButton()
        self.p_grad.setText("Gradient…")
        self.p_grad.setToolTip("Fill shapes and text with a linear or radial gradient")
        self.p_grad.clicked.connect(lambda: self.gradient_dialog("fill"))
        self.p_sgrad = QToolButton()
        self.p_sgrad.setText("Gradient…")
        self.p_sgrad.setToolTip("Give the outline a linear or radial gradient")
        self.p_sgrad.clicked.connect(lambda: self.gradient_dialog("stroke"))
        f.addRow("Fill:", _hrow(self.p_fill, self.p_fill_none))
        f.addRow("", _hrow(self.p_grad))
        f.addRow("Stroke:", _hrow(self.p_stroke, self.p_stroke_none))
        f.addRow("", _hrow(self.p_sgrad))
        f.addRow("Stroke width:", self.p_width)
        f.addRow("Opacity:", self.p_op)
        self.geo_lab = QLabel()
        f.addRow(self.geo_lab)
        dock.setWidget(w)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        od = QDockWidget("Objects", self)
        self.obj_list = QListWidget()
        self.obj_list.itemClicked.connect(self._obj_clicked)
        self.obj_list.itemDoubleClicked.connect(lambda _: self.rename())
        od.setWidget(self.obj_list)
        self.addDockWidget(Qt.RightDockWidgetArea, od)
        self._paint_swatches()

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
        add(m, "Place Picture…", self.place, "Ctrl+Shift+P")
        m.addSeparator()
        add(m, "Save", self.save, QKeySequence.Save)
        add(m, "Save As…", self.save_as, "Ctrl+Shift+S")
        add(m, "Export PNG…", self.export_png, "Ctrl+Alt+E")
        add(m, "Export PDF…", self.export_pdf)
        m.addSeparator()
        add(m, "Document Setup…", self.setup)
        add(m, "Close", self.close, QKeySequence.Close)
        m = mb.addMenu("&Edit")
        add(m, "Undo", self.undo, QKeySequence.Undo)
        add(m, "Redo", self.redo, "Ctrl+Shift+Z")
        add(m, "Redo", self.redo, "Ctrl+Y").setVisible(False)
        m.addSeparator()
        add(m, "Cut", self.cut, QKeySequence.Cut)
        add(m, "Copy", self.copy, QKeySequence.Copy)
        add(m, "Paste", self.paste, QKeySequence.Paste)
        add(m, "Duplicate", self.duplicate, "Ctrl+D")
        add(m, "Delete", self.delete)
        m.addSeparator()
        add(m, "Select All", self.select_all, QKeySequence.SelectAll)
        add(m, "Deselect", lambda: self.scene.clearSelection(), "Ctrl+Shift+A")
        m = mb.addMenu("&Object")
        add(m, "Group", self.group, "Ctrl+G")
        add(m, "Ungroup", self.ungroup, "Ctrl+Shift+G")
        m.addSeparator()
        add(m, "Bring to Front", lambda: self.arrange("front"), "Ctrl+Shift+]")
        add(m, "Bring Forward", lambda: self.arrange("up"), "Ctrl+]")
        add(m, "Send Backward", lambda: self.arrange("down"), "Ctrl+[")
        add(m, "Send to Back", lambda: self.arrange("back"), "Ctrl+Shift+[")
        m.addSeparator()
        tr = m.addMenu("Transform")
        add(tr, "Rotate 90° Clockwise", lambda: self.transform_sel(rotate=90))
        add(tr, "Rotate 90° Anticlockwise", lambda: self.transform_sel(rotate=-90))
        add(tr, "Rotate…", self.rotate_dialog)
        add(tr, "Flip Horizontal", lambda: self.transform_sel(flip="h"))
        add(tr, "Flip Vertical", lambda: self.transform_sel(flip="v"))
        al = m.addMenu("Align")
        for text, how in (("Left", "left"), ("Centre", "hcenter"), ("Right", "right"), ("Top", "top"),
                          ("Middle", "vcenter"), ("Bottom", "bottom"), ("Distribute Horizontally", "hdist"),
                          ("Distribute Vertically", "vdist")):
            add(al, text, lambda h=how: self.align(h))
        m.addSeparator()
        add(m, "Create Outlines (text to paths)", self.outline_text, "Ctrl+Shift+O")
        add(m, "Outline Stroke", self.outline_stroke)
        m = mb.addMenu("&Path")
        add(m, "Unite", lambda: self.boolean("unite"), "Ctrl+Alt+U")
        add(m, "Minus Front", lambda: self.boolean("subtract"), "Ctrl+Alt+M")
        add(m, "Intersect", lambda: self.boolean("intersect"), "Ctrl+Alt+I")
        add(m, "Exclude", lambda: self.boolean("exclude"), "Ctrl+Alt+X")
        m.addSeparator()
        add(m, "Simplify", self.simplify_paths)
        m = mb.addMenu("&View")
        add(m, "Zoom In", lambda: self.view.zoom_by(1.25), QKeySequence.ZoomIn)
        add(m, "Zoom Out", lambda: self.view.zoom_by(0.8), QKeySequence.ZoomOut)
        add(m, "Fit Artboard", self.view.fit, "Ctrl+0")
        add(m, "Actual Size", self.actual_size, "Ctrl+1")
        for key, fn in (("Shift+X", self.swap_colours),):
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
            QSpinBox, QDoubleSpinBox, QComboBox, QFontComboBox {{ background: #3a3a3a; border: 1px solid #555; }}
            QStatusBar {{ background: #232323; }}
        """)

    # ---- state -------------------------------------------------------------
    def _title(self) -> None:
        name = self.path.name if self.path else self.untitled
        self.setWindowTitle(f"{name}{'*' if self.modified else ''} - {APP}")

    def zoom_changed(self) -> None:
        self.zoom_lab.setText(f"{round(self.view.transform().m11() * 100)} %")
        self.handles.refresh()

    def set_board(self, w: float, h: float) -> None:
        self.board.setRect(0, 0, w, h)
        self.scene.setSceneRect(QRectF(-w, -h, w * 3, h * 3))
        self.size_lab.setText(f"Artboard {w:.0f} × {h:.0f} px")

    def objects(self) -> list:
        return sorted((i for i in self.scene.items() if is_obj(i) and _top(i)), key=lambda i: i.zValue())

    def selected(self) -> list:
        return [i for i in self.scene.selectedItems() if is_obj(i) and _top(i)]

    def top_obj_at(self, sp: QPointF):
        for it in self.scene.items(sp):
            it = it.topLevelItem()
            if is_obj(it):
                return it
        return None

    def set_tool(self, key: str) -> None:
        if self.tool == "pen" and key != "pen":
            self.view.finish_pen()
        self.tool = key
        self.tool_actions[key].setChecked(True)
        self.tool_lab.setText("  " + next(t[3] for t in TOOLS if t[0] == key).split(" (")[0].split(":")[0])
        for k, a in self.opt.items():
            a.setVisible({"sides": key in ("polygon", "star"), "inner": key == "star",
                          "font": key == "text", "fsize": key == "text"}[k])
        drag = QGraphicsView.RubberBandDrag if key == "select" else QGraphicsView.NoDrag
        self.view.setDragMode(drag)
        self.view.viewport().setCursor({"hand": Qt.OpenHandCursor, "text": Qt.IBeamCursor, "select": Qt.ArrowCursor,
                                        "node": Qt.ArrowCursor, "zoom": Qt.PointingHandCursor}.get(key, Qt.CrossCursor))
        for it in self.objects():
            it.setFlag(QGraphicsItem.ItemIsMovable, key == "select")
        if key != "node":
            self.nodes.set_target(None)
        elif len(self.selected()) == 1 and isinstance(self.selected()[0], VPath):
            self.nodes.set_target(self.selected()[0])
        self.handles.refresh()

    def _paint_swatches(self) -> None:
        def css(c, border):
            if isinstance(c, Gradient):
                return f"background:{c.css()};border:2px solid {border};"
            return f"background:{c};border:2px solid {border};" if c else \
                f"background:qlineargradient(x1:0,y1:1,x2:1,y2:0,stop:0.45 white,stop:0.5 red,stop:0.55 white);border:2px solid {border};"
        self.fill_btn.setStyleSheet(css(self.fill, "#ddd"))
        desc = (f"{self.fill.kind} gradient" if isinstance(self.fill, Gradient) else self.fill) or "none"
        self.fill_btn.setToolTip(f"Fill {desc}")
        self.stroke_btn.setStyleSheet(css(self.stroke, "#777"))
        sdesc = (f"{self.stroke.kind} gradient" if isinstance(self.stroke, Gradient) else self.stroke) or "none"
        self.stroke_btn.setToolTip(f"Stroke {sdesc}")
        for b, c in ((self.p_fill, self.fill), (self.p_stroke, self.stroke)):
            b.setFixedSize(60, 22)
            b.setStyleSheet(css(c, "#888"))
        for box, c in ((self.p_fill_none, self.fill), (self.p_stroke_none, self.stroke)):
            box.blockSignals(True)
            box.setChecked(c is None)
            box.blockSignals(False)
        self.p_width.setValue(self.stroke_w)

    def _selection_changed(self) -> None:
        sel = self.selected()
        if sel and getattr(sel[0], "fill", 0) != 0 and not isinstance(sel[0], (VGroup, VImage)):
            it = sel[0]
            self.fill, self.stroke = it.fill, it.stroke
            self.stroke_w = it.width
            self._paint_swatches()
            self.p_op.setValue(round(it.opacity() * 100))
        if sel:
            r = QRectF()
            for it in sel:
                r = r.united(it.sceneBoundingRect())
            self.geo_lab.setText(f"X {r.x():.0f}  Y {r.y():.0f}\nW {r.width():.0f}  H {r.height():.0f}")
        else:
            self.geo_lab.setText("")
        self.handles.refresh()
        self._refresh_list()

    def _refresh_list(self) -> None:
        self.obj_list.blockSignals(True)
        self.obj_list.clear()
        sel = set(map(id, self.selected()))
        for it in reversed(self.objects()):
            kind = {VPath: "Path", VText: "Text", VImage: "Picture", VGroup: "Group"}[type(it)]
            label = it.name or (f"Text: {it.toPlainText()[:20]}" if isinstance(it, VText) else kind)
            li = QListWidgetItem(label)
            li.setData(Qt.UserRole, id(it))
            self.obj_list.addItem(li)
            li.setSelected(id(it) in sel)
        self.obj_list.blockSignals(False)

    def _obj_clicked(self, li) -> None:
        target = li.data(Qt.UserRole)
        mods = QApplication.keyboardModifiers()
        if not mods & (Qt.ControlModifier | Qt.ShiftModifier):
            self.scene.clearSelection()
        for it in self.objects():
            if id(it) == target:
                it.setSelected(True)

    # ---- undo (snapshots of the whole drawing as SVG) ----------------------------
    def drawing(self) -> Drawing:
        r = self.board.rect()
        return Drawing(r.width(), r.height(), [item_to_shape(i) for i in self.objects()], self.board.bg)

    def load_drawing(self, d: Drawing) -> None:
        for it in self.objects():
            self.scene.removeItem(it)
        self.nodes.set_target(None)
        self.set_board(d.width, d.height)
        self.board.bg = d.background
        for z, s in enumerate(d.shapes):
            it = shape_to_item(s)
            it.setZValue(z)
            self.scene.addItem(it)
        self.set_tool(self.tool)
        self._refresh_list()

    def snapshot(self) -> None:
        self.undo_stack.append(write_svg(self.drawing()))
        del self.undo_stack[:-60]
        self.redo_stack.clear()

    def discard_snapshot(self) -> None:
        if self.undo_stack:
            self.undo_stack.pop()

    def changed(self) -> None:
        self.modified = True
        self._title()
        self.handles.refresh()
        self._refresh_list()
        self.nodes.update()

    def _restore(self, svg: str) -> None:
        self.load_drawing(read_svg(svg))
        self.modified = True
        self._title()
        self.handles.refresh()

    def undo(self) -> None:
        if self.undo_stack:
            self.redo_stack.append(write_svg(self.drawing()))
            self._restore(self.undo_stack.pop())

    def redo(self) -> None:
        if self.redo_stack:
            self.undo_stack.append(write_svg(self.drawing()))
            self._restore(self.redo_stack.pop())

    # ---- making things -----------------------------------------------------
    def shape_path(self, kind: str, a: QPointF, b: QPointF, square: bool) -> QPainterPath:
        if kind == "line":
            if square:
                d = b - a
                ang = round(math.degrees(math.atan2(d.y(), d.x())) / 45) * 45
                L = math.hypot(d.x(), d.y())
                b = a + QPointF(math.cos(math.radians(ang)) * L, math.sin(math.radians(ang)) * L)
            p = QPainterPath(a)
            p.lineTo(b)
            return p
        if square:
            s = max(abs(b.x() - a.x()), abs(b.y() - a.y()))
            b = QPointF(a.x() + math.copysign(s, b.x() - a.x() or 1), a.y() + math.copysign(s, b.y() - a.y() or 1))
        return make_shape(kind, QRectF(a, b).normalized(), self.sides.value(), self.inner.value() / 100)

    def _add_item(self, it) -> None:
        objs = self.objects()
        it.setZValue((objs[-1].zValue() + 1) if objs else 0)
        self.scene.addItem(it)
        it.setFlag(QGraphicsItem.ItemIsMovable, self.tool == "select")
        self.scene.clearSelection()
        it.setSelected(True)

    def add_path(self, path: QPainterPath, closed: bool = True, name: str = "") -> VPath:
        self.snapshot()
        it = VPath(path, self.fill if closed else None, self.stroke if (self.stroke or not closed) else None,
                   self.stroke_w if (self.stroke or not closed) else 0, name)
        if not closed and it.stroke is None:
            it.stroke, it.width = (self.fill or "#000000"), max(1.0, self.stroke_w)
            it.restyle()
        self._add_item(it)
        self.changed()
        return it

    def add_text(self, pt: QPointF, text: str = "Text") -> VText:
        self.snapshot()
        f = QFont(self.font_box.currentFont())
        f.setPixelSize(self.font_size.value())
        it = VText(text, f, self.fill or "#000000")
        it.setTransform(QTransform.fromTranslate(pt.x(), pt.y()))
        self._add_item(it)
        it.setTextInteractionFlags(Qt.TextEditorInteraction)
        it.setFocus()
        c = it.textCursor()
        c.select(c.SelectionType.Document)
        it.setTextCursor(c)
        self.changed()
        return it

    def place(self, path: str | None = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Place Picture", str(Path.home() / "Pictures"),
                                                  "Pictures (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg)")
        if not path:
            return
        data = Path(path).read_bytes()
        if Path(path).suffix.lower() == ".svg":
            try:
                d = read_svg(data)
            except SvgError as exc:
                QMessageBox.warning(self, APP, str(exc))
                return
            self.snapshot()
            g = shape_to_item(Shape("group", children=d.shapes, name=Path(path).stem))
            self._add_item(g)
            self.changed()
            return
        img = QImage.fromData(data)
        if img.isNull():
            QMessageBox.warning(self, APP, "That picture could not be read.")
            return
        r = self.board.rect()
        s = min(1.0, r.width() * 0.8 / img.width(), r.height() * 0.8 / img.height())
        self.snapshot()
        it = VImage(data, img.width() * s, img.height() * s, Path(path).stem)
        it.setTransform(it.base * QTransform.fromTranslate((r.width() - img.width() * s) / 2,
                                                           (r.height() - img.height() * s) / 2))
        self._add_item(it)
        self.changed()

    # ---- style --------------------------------------------------------------
    def choose_colour(self, which: str) -> None:
        cur = solid(self.fill if which == "fill" else self.stroke)
        c = QColorDialog.getColor(QColor(cur or "#ffffff"), self, "Fill colour" if which == "fill" else "Stroke colour",
                                  QColorDialog.ShowAlphaChannel)
        if c.isValid():
            self.set_style(**{which: c.name()})

    def set_style(self, **kw) -> None:
        if "fill" in kw:
            self.fill = kw["fill"]
        if "stroke" in kw:
            self.stroke = kw["stroke"]
        if "width" in kw:
            self.stroke_w = kw["width"]
        sel = self.selected()
        if sel:
            self.snapshot()
            for it in sel:
                _style_item(it, kw)
            self.changed()
        self._paint_swatches()

    def gradient_dialog(self, which: str = "fill") -> None:
        d = GradientDialog(self, self.fill if which == "fill" else self.stroke)
        d.setWindowTitle("Fill gradient" if which == "fill" else "Outline gradient")
        if d.exec() == QDialog.Accepted:
            g = d.result_gradient()
            self.set_style(**({"fill": g} if which == "fill" else {"stroke": g, "width": self.stroke_w or 2.0}))

    def set_opacity(self, v: float) -> None:
        sel = self.selected()
        if sel:
            self.snapshot()
            for it in sel:
                it.setOpacity(v)
            self.changed()

    def swap_colours(self) -> None:
        self.set_style(fill=self.stroke, stroke=self.fill)

    def pick_style(self, sp: QPointF) -> None:
        it = self.top_obj_at(sp)
        if it is None or isinstance(it, (VGroup, VImage)):
            return
        kw = {"fill": it.fill, "stroke": it.stroke, "width": it.width}
        targets = [s for s in self.selected() if s is not it]
        if targets:
            self.snapshot()
            for t in targets:
                _style_item(t, kw)
            self.changed()
        self.fill, self.stroke, self.stroke_w = kw["fill"], kw["stroke"], kw["width"]
        self._paint_swatches()

    # ---- editing -----------------------------------------------------------
    def select_all(self) -> None:
        for it in self.objects():
            it.setSelected(True)

    def delete(self) -> None:
        sel = self.selected()
        if not sel:
            return
        self.snapshot()
        for it in sel:
            self.scene.removeItem(it)
        self.nodes.set_target(None)
        self.changed()

    def copy(self) -> None:
        sel = sorted(self.selected(), key=lambda i: i.zValue())
        if not sel:
            return
        r = self.board.rect()
        self.clip = write_svg(Drawing(r.width(), r.height(), [item_to_shape(i) for i in sel]))
        QApplication.clipboard().setText(self.clip)

    def cut(self) -> None:
        self.copy()
        self.delete()

    def paste(self, offset: float = 10) -> None:
        text = QApplication.clipboard().text()
        src = text if text.lstrip().startswith(("<?xml", "<svg")) else self.clip
        if not src:
            return
        try:
            d = read_svg(src)
        except SvgError:
            return
        self.snapshot()
        self.scene.clearSelection()
        objs = self.objects()
        z = (objs[-1].zValue() + 1) if objs else 0
        for s in d.shapes:
            it = shape_to_item(s)
            it.setZValue(z)
            z += 1
            self.scene.addItem(it)
            apply_transform(it, QTransform.fromTranslate(offset, offset))
            it.setSelected(True)
        self.set_tool(self.tool)
        self.changed()

    def duplicate(self) -> None:
        saved = self.clip
        cb = QApplication.clipboard().text()
        self.copy()
        if self.clip:
            QApplication.clipboard().setText(self.clip)
            self.paste()
        self.clip = saved
        QApplication.clipboard().setText(cb)

    def rename(self) -> None:
        sel = self.selected()
        if len(sel) != 1:
            return
        name, ok = QInputDialog.getText(self, "Rename", "Name:", text=sel[0].name)
        if ok:
            self.snapshot()
            sel[0].name = name.strip()
            self.changed()

    def group(self) -> None:
        sel = sorted(self.selected(), key=lambda i: i.zValue())
        if len(sel) < 2:
            return
        self.snapshot()
        g = VGroup()
        z = sel[-1].zValue()
        self.scene.addItem(g)
        for k, it in enumerate(sel):
            it.setSelected(False)
            it.setZValue(k)
            g.addToGroup(it)
            it.setFlag(QGraphicsItem.ItemIsSelectable, False)
            it.setFlag(QGraphicsItem.ItemIsMovable, False)
        g.setZValue(z)
        g.setSelected(True)
        self.set_tool(self.tool)
        self.changed()

    def ungroup(self) -> None:
        gs = [g for g in self.selected() if isinstance(g, VGroup)]
        if not gs:
            return
        self.snapshot()
        for g in gs:
            kids = sorted(g.childItems(), key=lambda c: c.zValue())
            base = g.zValue()
            for k, c in enumerate(kids):
                g.removeFromGroup(c)
                c.setZValue(base + k * 0.001)
                _flags(c)
                c.setSelected(True)
            self.scene.removeItem(g)
        self._renumber()
        self.changed()

    def _renumber(self) -> None:
        for z, it in enumerate(self.objects()):
            it.setZValue(z)

    def arrange(self, how: str) -> None:
        sel = self.selected()
        if not sel:
            return
        self.snapshot()
        objs = self.objects()
        ids = set(map(id, sel))
        rest = [o for o in objs if id(o) not in ids]
        mine = [o for o in objs if id(o) in ids]
        if how == "front":
            order = rest + mine
        elif how == "back":
            order = mine + rest
        else:
            order = objs[:]
            rng = range(len(order) - 2, -1, -1) if how == "up" else range(1, len(order))
            for i in rng:
                j = i + 1 if how == "up" else i - 1
                if id(order[i]) in ids and id(order[j]) not in ids:
                    order[i], order[j] = order[j], order[i]
        for z, it in enumerate(order):
            it.setZValue(z)
        self.changed()

    def transform_sel(self, rotate: float = 0, flip: str | None = None) -> None:
        sel = self.selected()
        if not sel:
            return
        self.snapshot()
        r = QRectF()
        for it in sel:
            r = r.united(it.sceneBoundingRect())
        c = r.center()
        t = QTransform().translate(c.x(), c.y())
        if rotate:
            t.rotate(rotate)
        if flip == "h":
            t.scale(-1, 1)
        elif flip == "v":
            t.scale(1, -1)
        t.translate(-c.x(), -c.y())
        for it in sel:
            apply_transform(it, t)
        self.changed()

    def rotate_dialog(self) -> None:
        a, ok = QInputDialog.getDouble(self, "Rotate", "Angle (degrees, clockwise):", 45, -360, 360, 1)
        if ok:
            self.transform_sel(rotate=a)

    def align(self, how: str) -> None:
        sel = self.selected()
        if not sel:
            return
        self.snapshot()
        boxes = [(it, it.sceneBoundingRect()) for it in sel]
        if len(sel) == 1:
            ref = self.board.rect()
        else:
            ref = QRectF()
            for _, b in boxes:
                ref = ref.united(b)
        if how in ("hdist", "vdist"):
            if len(sel) > 2:
                horiz = how == "hdist"
                boxes.sort(key=lambda x: x[1].left() if horiz else x[1].top())
                total = sum(b.width() if horiz else b.height() for _, b in boxes)
                gap = ((ref.width() if horiz else ref.height()) - total) / (len(boxes) - 1)
                pos = ref.left() if horiz else ref.top()
                for it, b in boxes:
                    d = (pos - b.left(), 0) if horiz else (0, pos - b.top())
                    apply_transform(it, QTransform.fromTranslate(*d))
                    pos += (b.width() if horiz else b.height()) + gap
        else:
            for it, b in boxes:
                dx = {"left": ref.left() - b.left(), "hcenter": ref.center().x() - b.center().x(),
                      "right": ref.right() - b.right()}.get(how, 0)
                dy = {"top": ref.top() - b.top(), "vcenter": ref.center().y() - b.center().y(),
                      "bottom": ref.bottom() - b.bottom()}.get(how, 0)
                apply_transform(it, QTransform.fromTranslate(dx, dy))
        self.changed()

    def outline_text(self) -> None:
        texts = [t for t in self.selected() if isinstance(t, VText)]
        if not texts:
            return
        self.snapshot()
        for t in texts:
            path = QPainterPath()
            fm = QFontMetricsF(t.font())
            for k, line in enumerate(t.toPlainText().split("\n")):
                path.addText(QPointF(0, fm.ascent() + k * fm.lineSpacing()), t.font(), line)
            p = VPath(t.transform().map(path), t.fill, None, 0, t.name or "Outlined text")
            p.setOpacity(t.opacity())
            p.setZValue(t.zValue())
            self.scene.removeItem(t)
            self.scene.addItem(p)
            p.setSelected(True)
        self.set_tool(self.tool)
        self.changed()

    def outline_stroke(self) -> None:
        paths = [p for p in self.selected() if isinstance(p, VPath) and p.stroke and p.width > 0]
        if not paths:
            return
        self.snapshot()
        for p in paths:
            s = QPainterPathStroker()
            s.setWidth(p.width)
            s.setCapStyle(Qt.RoundCap)
            s.setJoinStyle(Qt.RoundJoin)
            outline = s.createStroke(p.path()).simplified()
            p.fill, p.stroke, p.width = p.stroke, None, 0
            p.setPath(outline)
            p.restyle()
        self.changed()

    def boolean(self, op: str) -> None:
        sel = sorted([p for p in self.selected() if isinstance(p, VPath)], key=lambda i: i.zValue())
        if len(sel) < 2:
            self.statusBar().showMessage("Select two or more shapes first", 3000)
            return
        self.snapshot()
        bottom = sel[0]
        if op == "subtract":                    # front shapes cut out of the back one
            res = QPainterPath(bottom.path())
            for p in sel[1:]:
                res = res.subtracted(p.path())
        else:
            res = QPainterPath(sel[0].path())
            for p in sel[1:]:
                if op == "unite":
                    res = res.united(p.path())
                elif op == "intersect":
                    res = res.intersected(p.path())
                else:   # exclude: everything covered an odd number of times
                    res = res.united(p.path()).subtracted(res.intersected(p.path()))
        keep = sel[-1] if op != "subtract" else bottom
        it = VPath(res.simplified(), keep.fill, keep.stroke, keep.width, keep.name)
        it.setOpacity(keep.opacity())
        it.setZValue(sel[-1].zValue())
        for p in sel:
            self.scene.removeItem(p)
        self.scene.addItem(it)
        it.setSelected(True)
        self.set_tool(self.tool)
        self._renumber()
        self.changed()

    def simplify_paths(self) -> None:
        paths = [p for p in self.selected() if isinstance(p, VPath)]
        if not paths:
            return
        self.snapshot()
        for p in paths:
            polys = p.path().toSubpathPolygons()
            np_ = QPainterPath()
            np_.setFillRule(p.path().fillRule())
            for poly in polys:
                pts = simplify(list(poly), 1.0)
                closed = len(pts) > 2 and pts[0] == pts[-1]
                sub = smooth_path(pts[:-1] if closed else pts, closed)
                np_.addPath(sub)
            p.setPath(np_)
        self.changed()

    def actual_size(self) -> None:
        self.view.resetTransform()
        self.zoom_changed()

    # ---- files -------------------------------------------------------------
    def new(self) -> None:
        d = QDialog(self)
        d.setWindowTitle("New Drawing")
        f = QFormLayout(d)
        preset = QComboBox()
        preset.addItems(list(SIZES))
        w, h = QSpinBox(), QSpinBox()
        for s in (w, h):
            s.setRange(1, 20000)
            s.setSuffix(" px")
        preset.currentTextChanged.connect(lambda t: (w.setValue(SIZES[t][0]), h.setValue(SIZES[t][1])))
        w.setValue(794)
        h.setValue(1123)
        bg = QCheckBox("Transparent background")
        f.addRow("Preset:", preset)
        f.addRow("Width:", w)
        f.addRow("Height:", h)
        f.addRow(bg)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() != QDialog.Accepted:
            return
        win = VectorWindow()
        win.load_drawing(Drawing(w.value(), h.value(), [], None if bg.isChecked() else "#ffffff"))
        win.show()
        QTimer.singleShot(0, win.view.fit)
        _windows.append(win)

    def setup(self) -> None:
        r = self.board.rect()
        w, ok = QInputDialog.getInt(self, "Document Setup", "Artboard width (px):", int(r.width()), 1, 20000)
        if not ok:
            return
        h, ok = QInputDialog.getInt(self, "Document Setup", "Artboard height (px):", int(r.height()), 1, 20000)
        if ok:
            self.snapshot()
            self.set_board(w, h)
            self.changed()
            self.view.fit()

    def open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open", str(Path.home() / "Pictures"), "SVG drawings (*.svg)")
        if not path:
            return
        if self.path is None and not self.modified and not self.objects():
            self.open_path(Path(path))
            self.view.fit()
        else:
            w = VectorWindow(path)
            w.show()
            _windows.append(w)

    def open_path(self, p: Path) -> bool:
        try:
            d = read_svg(p.read_bytes())
        except (SvgError, OSError) as exc:
            QMessageBox.warning(self, APP, f"Could not open {p.name}:\n{exc}")
            return False
        self.load_drawing(d)
        self.path = p
        self.modified = False
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._title()
        return True

    def save(self) -> bool:
        return self.write(self.path) if self.path else self.save_as()

    def save_as(self) -> bool:
        start = str(self.path or Path.home() / "Pictures" / (self.untitled + ".svg"))
        path, _ = QFileDialog.getSaveFileName(self, "Save As", start, "SVG drawing (*.svg)")
        if not path:
            return False
        p = Path(path)
        return self.write(p if p.suffix.lower() == ".svg" else p.with_suffix(".svg"))

    def write(self, p: Path) -> bool:
        f = self.scene.focusItem()
        if f is not None:
            f.clearFocus()
        try:
            tmp = p.with_suffix(".svg.tmp")
            tmp.write_text(write_svg(self.drawing()), encoding="utf-8")
            tmp.replace(p)
        except OSError as exc:
            QMessageBox.warning(self, APP, f"Could not save {p.name}:\n{exc}")
            return False
        self.path = p
        self.modified = False
        self._title()
        self.statusBar().showMessage(f"Saved {p}", 4000)
        return True

    def render_image(self, scale: float = 1.0) -> QImage:
        r = self.board.rect()
        img = QImage(max(1, round(r.width() * scale)), max(1, round(r.height() * scale)),
                     QImage.Format_ARGB32_Premultiplied)
        img.fill(QColor(self.board.bg) if self.board.bg else Qt.transparent)
        self._render(img, r)
        return img

    def _render(self, device, r: QRectF, target: QRectF | None = None) -> None:
        hidden = [self.board, self.handles, self.nodes, self.view.preview]
        sel = self.scene.selectedItems()
        for it in hidden:
            it.hide()
        self.scene.clearSelection()
        p = QPainter(device)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        if target is not None and self.board.bg:
            p.fillRect(target, QColor(self.board.bg))
        self.scene.render(p, target if target is not None else QRectF(0, 0, device.width(), device.height()), r)
        p.end()
        for it in hidden:
            it.show()
        for it in sel:
            it.setSelected(True)

    def export_png(self, path: str | None = None, scale: float | None = None) -> bool:
        if not path:
            start = str(Path.home() / "Pictures" / ((self.path.stem if self.path else self.untitled) + ".png"))
            path, _ = QFileDialog.getSaveFileName(self, "Export PNG", start, "PNG (*.png)")
            if not path:
                return False
        if scale is None:
            scale, ok = QInputDialog.getDouble(self, "Export PNG", "Scale (1 = artboard size):", 2, 0.1, 16, 1)
            if not ok:
                return False
        ok = self.render_image(scale).save(path)
        self.statusBar().showMessage(f"Exported {path}" if ok else "Export failed", 4000)
        return ok

    def export_pdf(self, path: str | None = None) -> bool:
        if not path:
            start = str(Path.home() / "Documents" / ((self.path.stem if self.path else self.untitled) + ".pdf"))
            path, _ = QFileDialog.getSaveFileName(self, "Export PDF", start, "PDF (*.pdf)")
            if not path:
                return False
        r = self.board.rect()
        pr = QPrinter(QPrinter.HighResolution)
        pr.setOutputFormat(QPrinter.PdfFormat)
        pr.setOutputFileName(path)
        pr.setPageSize(QPageSize(QSizeF(r.width() / 96, r.height() / 96), QPageSize.Inch, "Artboard"))
        pr.setFullPage(True)
        target = QRectF(pr.pageRect(QPrinter.DevicePixel))
        target.moveTo(0, 0)
        self._render(pr, r, target)
        self.statusBar().showMessage(f"Exported {path}", 4000)
        return True

    def closeEvent(self, e) -> None:
        if self.modified:
            r = QMessageBox.question(self, APP, f"Save changes to {self.path.name if self.path else self.untitled}?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel or (r == QMessageBox.Save and not self.save()):
                e.ignore()
                return
        e.accept()


def lighter(colour: str, amount: float = 0.55) -> str:
    """A lighter shade: mix the colour towards white."""
    c = QColor(colour)
    return QColor(round(c.red() + (255 - c.red()) * amount), round(c.green() + (255 - c.green()) * amount),
                  round(c.blue() + (255 - c.blue()) * amount)).name()


class GradientDialog(QDialog):
    """Pick a linear or radial gradient: two or three colours, an angle, and a live preview."""

    def __init__(self, parent, current) -> None:
        super().__init__(parent)
        self.setWindowTitle("Gradient")
        g = current if isinstance(current, Gradient) else None
        base = solid(current) or "#c0603a"
        # with no gradient yet, start from the current colour fading to a lighter shade of it
        self.cols = [g.first() if g else base, g.stops[len(g.stops) // 2][1] if g and len(g.stops) > 2
                     else lighter(base, 0.3), g.last() if g else lighter(base)]
        f = QFormLayout(self)
        self.kind = QComboBox()
        self.kind.addItems(["Linear", "Radial"])
        self.kind.setCurrentIndex(1 if g and g.kind == "radial" else 0)
        self.angle = QSpinBox()
        self.angle.setRange(-180, 180)
        self.angle.setSuffix("°")
        self.angle.setValue(round(g.angle) if g and g.kind == "linear" else 90)
        self.use_mid = QCheckBox("Middle colour")
        self.use_mid.setChecked(bool(g and len(g.stops) > 2))
        self.btns = []
        for k in range(3):
            b = QToolButton()
            b.setFixedSize(70, 24)
            b.clicked.connect(lambda _=False, k=k: self._pick(k))
            self.btns.append(b)
        rev = QToolButton()
        rev.setText("⇄ Reverse")
        rev.clicked.connect(self._reverse)
        light = QToolButton()
        light.setText("Lighter shade")
        light.setToolTip("Make the end colour a lighter shade of the start colour")
        light.clicked.connect(self._lighter)
        self.preview = QLabel()
        self.preview.setFixedSize(260, 120)
        f.addRow("Type:", self.kind)
        f.addRow("Angle:", self.angle)
        f.addRow("Start:", self.btns[0])
        f.addRow(self.use_mid, self.btns[1])
        f.addRow("End:", _hrow(self.btns[2], rev, light))
        f.addRow(self.preview)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        for sig in (self.kind.currentIndexChanged, self.angle.valueChanged, self.use_mid.toggled):
            sig.connect(self._update)
        self._update()

    def _pick(self, k: int) -> None:
        c = QColorDialog.getColor(QColor(self.cols[k]), self, "Gradient colour")
        if c.isValid():
            self.cols[k] = c.name()
            self._update()

    def _lighter(self) -> None:
        self.cols[2] = lighter(self.cols[0])
        self._update()

    def _reverse(self) -> None:
        self.cols[0], self.cols[2] = self.cols[2], self.cols[0]
        self._update()

    def result_gradient(self) -> Gradient:
        mid = self.cols[1] if self.use_mid.isChecked() else None
        if self.kind.currentIndex() == 1:
            return Gradient.radial(self.cols[0], self.cols[2], mid)
        return Gradient.linear(self.cols[0], self.cols[2], self.angle.value(), mid)

    def _update(self) -> None:
        self.angle.setEnabled(self.kind.currentIndex() == 0)
        self.btns[1].setEnabled(self.use_mid.isChecked())
        for b, c in zip(self.btns, self.cols):
            b.setStyleSheet(f"background:{c};border:1px solid #888;")
        pm = QPixmap(self.preview.size())
        pm.fill(QColor("#3a3a3a"))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self.result_gradient().brush())
        p.drawRoundedRect(QRectF(10, 10, pm.width() - 20, pm.height() - 20), 8, 8)
        p.end()
        self.preview.setPixmap(pm)


def _style_item(it, kw: dict) -> None:
    if isinstance(it, VGroup):
        for c in it.childItems():
            _style_item(c, kw)
        return
    if isinstance(it, VImage):
        return
    for k in ("fill", "stroke", "width"):
        if k in kw and not (isinstance(it, VText) and k != "fill"):
            setattr(it, k, kw[k])
    if isinstance(it, VPath) and it.stroke and it.width <= 0:
        it.width = 1.0
    it.restyle()


def _hrow(*ws) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    for x in ws:
        h.addWidget(x)
    h.addStretch()
    return w


_windows: list[VectorWindow] = []


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    _look.apply(app, ACCENT, dark=True)
    app.setApplicationName(APP)
    app.setOrganizationName("Future OS")
    app.setDesktopFileName("future-vector")
    files = [a for a in argv[1:] if not a.startswith("-")]
    for f in files or [None]:
        w = VectorWindow(f)
        w.show()
        _windows.append(w)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
