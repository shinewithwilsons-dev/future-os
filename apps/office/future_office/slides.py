"""Future Slides: the Future Office presentation app (.myslides, PowerPoint .pptx)."""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QPointF, QRectF, QSize, QSizeF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import (QAction, QColor, QFont, QIcon, QImage, QKeySequence, QPageLayout, QPageSize,
                           QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTextBlockFormat, QTextCharFormat,
                           QTextCursor, QTextListFormat)
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QColorDialog, QComboBox, QDialog, QFileDialog,
                               QFontComboBox, QFrame, QGraphicsItem, QGraphicsObject, QGraphicsScene,
                               QGraphicsTextItem, QGraphicsView, QHBoxLayout, QInputDialog, QLabel, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QSplitter, QStatusBar, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from . import deck as D
from .writer import Group, big, icon, row, small, tab_page

APP = "Future Slides"
ACCENT = "#f26b3a"
FILTERS = ("Future Slides presentation (*.myslides);;PowerPoint presentation (*.pptx);;"
           "OpenDocument presentation (*.odp)")
OPEN_FILTERS = "All presentations (*.myslides *.pptx *.odp *.ppt);;" + FILTERS
HANDLE = 10


# ---------------------------------------------------------------------------
# Slide items (used by the editor, thumbnails, slide show and export)
# ---------------------------------------------------------------------------
class SlideText(QGraphicsTextItem):
    def __init__(self, owner: "ElementItem") -> None:
        super().__init__(owner)
        self.owner = owner
        self.setAcceptedMouseButtons(Qt.NoButton)

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        if e.reason() != Qt.PopupFocusReason:
            self.owner.stop_edit()


class Background(QGraphicsItem):
    def __init__(self, deck: D.Deck, slide: dict) -> None:
        super().__init__()
        self.deck, self.slide = deck, slide
        self.setZValue(-1_000_000)

    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, *self.deck.size)

    def paint(self, p: QPainter, *_a) -> None:
        w, h = self.deck.size
        t = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
        p.fillRect(QRectF(0, 0, w, h), QColor(self.slide.get("bg") or t["bg"]))
        acc = QColor(t["accent"])
        if t["deco"] == "band":
            p.fillRect(QRectF(0, h - 14, w, 14), acc)
        elif t["deco"] == "line":
            p.fillRect(QRectF(64, h - 40, w - 128, 3), acc)
        elif t["deco"] == "side":
            p.fillRect(QRectF(0, 0, 16, h), acc)


class ElementItem(QGraphicsObject):
    def __init__(self, e: dict, deck: D.Deck, win: "Slides | None" = None, editable: bool = False) -> None:
        super().__init__()
        self.e, self.deck, self.win, self.editable = e, deck, win, editable
        self._rs = None
        self.pix = QPixmap()
        if e["type"] == "image" and e.get("media") in deck.media:
            self.pix.loadFromData(deck.media[e["media"]])
        self.setPos(e["x"], e["y"])
        self.setTransformOriginPoint(e["w"] / 2, e["h"] / 2)
        self.setRotation(e.get("rot", 0))
        if editable:
            self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable |
                          QGraphicsItem.ItemSendsGeometryChanges | QGraphicsItem.ItemIsFocusable)
            self.setAcceptHoverEvents(True)
        self.text: SlideText | None = None
        if e["type"] == "text" or e.get("html"):
            self._make_text()

    def _make_text(self) -> None:
        self.text = SlideText(self)
        self.text.document().setDocumentMargin(6)
        self.text.setHtml(self.e.get("html", ""))
        self.layout_text()
        self.text.document().contentsChanged.connect(self._text_changed)

    def layout_text(self) -> None:
        if self.text is None:
            return
        self.text.setTextWidth(max(10, self.e["w"]))
        if self.e["type"] != "text":                      # text inside a shape sits in the middle
            dh = self.text.document().size().height()
            self.text.setPos(0, max(0, (self.e["h"] - dh) / 2))
        else:
            self.text.setPos(0, 0)

    def _text_changed(self) -> None:
        self.e["html"] = self.text.toHtml()
        self.e["hint"] = False
        if self.e["type"] == "text":
            dh = self.text.document().size().height()
            if dh > self.e["h"] + 1:
                self.prepareGeometryChange()
                self.e["h"] = round(dh)
        self.layout_text()
        if self.win:
            self.win.changed()

    # ---- geometry & painting ----------------------------------------------
    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, self.e["w"], self.e["h"]).normalized().adjusted(-HANDLE, -HANDLE, HANDLE, HANDLE)

    def shape_path(self) -> QPainterPath:
        w, h, k = self.e["w"], self.e["h"], self.e["type"]
        path = QPainterPath()
        if k == "ellipse":
            path.addEllipse(QRectF(0, 0, w, h))
        elif k == "round":
            r = min(w, h) * 0.15
            path.addRoundedRect(QRectF(0, 0, w, h), r, r)
        elif k == "triangle":
            path.addPolygon(QPolygonF([QPointF(w / 2, 0), QPointF(w, h), QPointF(0, h)]))
            path.closeSubpath()
        elif k == "diamond":
            path.addPolygon(QPolygonF([QPointF(w / 2, 0), QPointF(w, h / 2), QPointF(w / 2, h), QPointF(0, h / 2)]))
            path.closeSubpath()
        elif k == "hexagon":
            d = min(w * 0.25, h * 0.5)
            path.addPolygon(QPolygonF([QPointF(d, 0), QPointF(w - d, 0), QPointF(w, h / 2), QPointF(w - d, h),
                                       QPointF(d, h), QPointF(0, h / 2)]))
            path.closeSubpath()
        elif k == "parallelogram":
            d = w * 0.2
            path.addPolygon(QPolygonF([QPointF(d, 0), QPointF(w, 0), QPointF(w - d, h), QPointF(0, h)]))
            path.closeSubpath()
        elif k == "star":
            import math
            pts = []
            for n in range(10):
                r = 0.5 if n % 2 == 0 else 0.2
                a = -math.pi / 2 + n * math.pi / 5
                pts.append(QPointF(w / 2 + math.cos(a) * w * r, h * 0.55 + math.sin(a) * h * r * 1.05))
            path.addPolygon(QPolygonF(pts))
            path.closeSubpath()
        elif k == "callout":
            body = h * 0.78
            r = min(w, body) * 0.15
            path.addRoundedRect(QRectF(0, 0, w, body), r, r)
            tail = QPainterPath()
            tail.addPolygon(QPolygonF([QPointF(w * 0.2, body - 1), QPointF(w * 0.15, h), QPointF(w * 0.38, body - 1)]))
            tail.closeSubpath()
            path = path.united(tail)
        elif k == "arrow":
            hx = w - min(w * 0.4, h)
            path.addPolygon(QPolygonF([QPointF(0, h * 0.25), QPointF(hx, h * 0.25), QPointF(hx, 0),
                                       QPointF(w, h / 2), QPointF(hx, h), QPointF(hx, h * 0.75),
                                       QPointF(0, h * 0.75)]))
            path.closeSubpath()
        else:
            path.addRect(QRectF(0, 0, w, h))
        return path

    def paint(self, p: QPainter, *_a) -> None:
        e = self.e
        p.setRenderHint(QPainter.Antialiasing)
        w, h = e["w"], e["h"]
        if e["type"] == "image":
            if not self.pix.isNull():
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(QRectF(0, 0, w, h), self.pix, QRectF(self.pix.rect()))
            else:
                p.fillRect(QRectF(0, 0, w, h), QColor("#dddddd"))
        elif e["type"] == "line":
            col = QColor(e.get("line") or "#404040")
            lw = e.get("line_w", 2)
            pen = QPen(col, lw, Qt.DashLine if e.get("dash") else Qt.SolidLine, Qt.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(0, 0), QPointF(w, h))
            import math
            ang = math.atan2(h, w)
            size = 6 + lw * 2.5
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            for flag, tip, a in (("arrow_end", QPointF(w, h), ang + math.pi), ("arrow_start", QPointF(0, 0), ang)):
                if e.get(flag):
                    p.drawPolygon(QPolygonF([tip, tip + QPointF(math.cos(a + 0.4) * size, math.sin(a + 0.4) * size),
                                             tip + QPointF(math.cos(a - 0.4) * size, math.sin(a - 0.4) * size)]))
        else:
            if e["type"] != "text" or e.get("fill") or e.get("line"):
                p.setBrush(QColor(e["fill"]) if e.get("fill") else Qt.NoBrush)
                p.setPen(QPen(QColor(e["line"]), e.get("line_w", 2)) if e.get("line") else Qt.NoPen)
                p.drawPath(self.shape_path())
        if self.editable:
            if self.isSelected():
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor("#7a7a7a"), 1, Qt.DashLine))
                p.drawRect(QRectF(0, 0, w, h).normalized())
                p.setPen(QPen(QColor("#555555"), 1))
                p.setBrush(QColor("white"))
                p.drawRect(self.handle_rect())
            elif e.get("hint"):
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor("#b0b0b0"), 1, Qt.DotLine))
                p.drawRect(QRectF(0, 0, w, h))

    def handle_rect(self) -> QRectF:
        return QRectF(self.e["w"] - HANDLE / 2, self.e["h"] - HANDLE / 2, HANDLE, HANDLE)

    def set_size(self, w: float, h: float) -> None:
        self.prepareGeometryChange()
        self.e["w"], self.e["h"] = round(w), round(h)
        self.setTransformOriginPoint(self.e["w"] / 2, self.e["h"] / 2)
        self.layout_text()
        self.update()

    # ---- interaction ---------------------------------------------------------
    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange and self.win and self.win.snap_on and not self._rs:
            g = 10
            return QPointF(round(value.x() / g) * g, round(value.y() / g) * g)
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.e["x"], self.e["y"] = round(self.pos().x()), round(self.pos().y())
            if self.win:
                self.win.changed()
        return super().itemChange(change, value)

    def hoverMoveEvent(self, ev) -> None:
        self.setCursor(Qt.SizeFDiagCursor if self.isSelected() and self.handle_rect().adjusted(-3, -3, 3, 3)
                       .contains(ev.pos()) else Qt.SizeAllCursor if not self.editing() else Qt.IBeamCursor)
        super().hoverMoveEvent(ev)

    def mousePressEvent(self, ev) -> None:
        if self.isSelected() and ev.button() == Qt.LeftButton and \
                self.handle_rect().adjusted(-3, -3, 3, 3).contains(ev.pos()):
            self._rs = (ev.scenePos(), self.e["w"], self.e["h"])
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:
        if self._rs:
            start, w0, h0 = self._rs
            d = ev.scenePos() - start
            w, h = max(12, w0 + d.x()), max(0 if self.e["type"] == "line" else 12, h0 + d.y())
            if self.e["type"] == "image" or ev.modifiers() & Qt.ShiftModifier:
                ratio = h0 / w0 if w0 else 1
                h = w * ratio
            self.set_size(w, h)
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:
        if self._rs:
            self._rs = None
            if self.win:
                self.win.changed()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev) -> None:
        if self.editable and self.e["type"] not in ("image", "line"):
            if self.text is None:
                t = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
                self.e["html"] = D._text("", 20, "#ffffff" if self.e.get("fill") else t["body"], t["bfont"],
                                         False, "center")
                self._make_text()
            self.start_edit()
            return
        super().mouseDoubleClickEvent(ev)

    def editing(self) -> bool:
        return self.text is not None and bool(self.text.textInteractionFlags() & Qt.TextEditable)

    def start_edit(self, select_all: bool | None = None) -> None:
        if self.text is None:
            return
        self.text.setTextInteractionFlags(Qt.TextEditorInteraction)
        self.text.setAcceptedMouseButtons(Qt.LeftButton | Qt.RightButton)
        self.text.setFocus(Qt.MouseFocusReason)
        c = self.text.textCursor()
        if select_all if select_all is not None else self.e.get("hint"):
            c.select(QTextCursor.Document)
        else:
            c.movePosition(QTextCursor.End)
        self.text.setTextCursor(c)
        if self.win:
            self.win.sync_format()

    def stop_edit(self) -> None:
        if self.text is None:
            return
        c = self.text.textCursor()
        c.clearSelection()
        self.text.setTextCursor(c)
        self.text.setTextInteractionFlags(Qt.NoTextInteraction)
        self.text.setAcceptedMouseButtons(Qt.NoButton)


def _recolour(html: str, cmap: dict[str, str]) -> str:
    from PySide6.QtGui import QTextDocument
    doc = QTextDocument()
    doc.setHtml(html)
    b = doc.begin()
    while b.isValid():
        it = b.begin()
        while not it.atEnd():
            f = it.fragment()
            col = f.charFormat().foreground().color().name()
            if f.isValid() and col in cmap:
                c = QTextCursor(doc)
                c.setPosition(f.position())
                c.setPosition(f.position() + f.length(), QTextCursor.KeepAnchor)
                cf = QTextCharFormat()
                cf.setForeground(QColor(cmap[col]))
                c.mergeCharFormat(cf)
            it += 1
        b = b.next()
    return doc.toHtml()


def build_scene(scene: QGraphicsScene, deck: D.Deck, i: int, win: "Slides | None" = None,
                editable: bool = False) -> list[ElementItem]:
    scene.clear()
    w, h = deck.size
    scene.setSceneRect(0, 0, w, h)
    slide = deck.slides[i]
    scene.addItem(Background(deck, slide))
    items = []
    for z, e in enumerate(slide["elements"]):
        if e.get("hint") and not editable:
            continue
        it = ElementItem(e, deck, win, editable)
        it.setZValue(z)
        scene.addItem(it)
        items.append(it)
    return items


def render_slide(deck: D.Deck, i: int, width: int) -> QImage:
    w, h = deck.size
    img = QImage(width, max(1, round(width * h / w)), QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor("white"))
    scene = QGraphicsScene()
    build_scene(scene, deck, i)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    scene.render(p, QRectF(img.rect()), QRectF(0, 0, w, h))
    p.end()
    return img


def _thumb_icon(deck: D.Deck, i: int) -> QIcon:
    pm = QPixmap.fromImage(render_slide(deck, i, 176))
    ic = QIcon()
    ic.addPixmap(pm, QIcon.Normal)
    ic.addPixmap(pm, QIcon.Selected)      # no blue tint on the selected slide
    return ic


def render_to_printer(deck: D.Deck, printer: QPrinter) -> None:
    w, h = deck.size
    printer.setPageSize(QPageSize(QSizeF(w / 96, h / 96), QPageSize.Inch, "Slide"))
    printer.setPageOrientation(QPageLayout.Landscape if w >= h else QPageLayout.Portrait)
    printer.setFullPage(True)
    p = QPainter(printer)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    target = QRectF(printer.pageRect(QPrinter.DevicePixel))
    target.moveTo(0, 0)
    for i in range(len(deck.slides)):
        if i:
            printer.newPage()
        scene = QGraphicsScene()
        build_scene(scene, deck, i)
        scene.render(p, target, QRectF(0, 0, w, h), Qt.KeepAspectRatio)
    p.end()


# ---------------------------------------------------------------------------
# Editor canvas and slide show
# ---------------------------------------------------------------------------
class SlideView(QGraphicsView):
    def __init__(self, scene: QGraphicsScene, win: "Slides") -> None:
        super().__init__(scene)
        self.win = win
        self.zoom = 0.0                      # 0 = fit to window
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setBackgroundBrush(QColor(_look.col("#e3e3e3")))
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setFrameShape(QFrame.NoFrame)

    def fit(self) -> None:
        if self.zoom:
            self.resetTransform()
            self.scale(self.zoom, self.zoom)
        else:
            self.fitInView(self.sceneRect().adjusted(-24, -24, 24, 24), Qt.KeepAspectRatio)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.fit()

    def drawForeground(self, p: QPainter, rect: QRectF) -> None:
        if not self.win.grid_on:
            return
        w, h = self.win.deck.size
        p.setPen(QPen(QColor(0, 0, 0, 60), 0))
        step = 20
        for x in range(0, int(w) + 1, step):
            for y in range(0, int(h) + 1, step):
                p.drawPoint(QPointF(x, y))

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier:
            cur = self.transform().m11()
            self.zoom = max(0.1, min(4.0, cur * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15)))
            self.fit()
            self.win._update_status()
            return
        super().wheelEvent(e)

    def keyPressEvent(self, e) -> None:
        sel = [i for i in self.scene().selectedItems() if isinstance(i, ElementItem)]
        if sel and not any(i.editing() for i in sel):
            step = 1 if e.modifiers() & Qt.ControlModifier else 8
            moves = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}
            if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
                self.win.delete_elements()
                return
            if e.key() in moves:
                dx, dy = moves[e.key()]
                for i in sel:
                    i.moveBy(dx, dy)
                return
            if e.key() in (Qt.Key_Return, Qt.Key_F2) and len(sel) == 1 and sel[0].text is not None:
                sel[0].start_edit(select_all=True)
                return
        super().keyPressEvent(e)


class SlideShow(QWidget):
    def __init__(self, deck: D.Deck, start: int, on_close=None) -> None:
        super().__init__()
        self.deck, self.i, self.on_close = deck, start, on_close
        self.setWindowTitle(f"{APP} - Slide Show")
        self.setStyleSheet("background: black;")
        self.setCursor(Qt.BlankCursor)
        self.setMouseTracking(True)
        self.cache: dict[tuple[int, int], QImage] = {}
        self.prev: int | None = None
        self.blank: str | None = None
        self.typed = ""
        self.anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=450)
        self.anim.valueChanged.connect(lambda _v: self.update())
        self.anim.finished.connect(self._done)
        self._hide = QTimer(self, singleShot=True, interval=2000, timeout=lambda: self.setCursor(Qt.BlankCursor))

    def image(self, i: int) -> QImage:
        w, h = self.deck.size
        width = max(64, min(self.width(), round(self.height() * w / h)))
        key = (i, width)
        if key not in self.cache:
            self.cache[key] = render_slide(self.deck, i, width)
        return self.cache[key]

    def target(self, img: QImage) -> QRectF:
        r = QRectF(0, 0, img.width(), img.height())
        r.moveCenter(QRectF(self.rect()).center())
        return r

    def go(self, i: int, animate: bool = True) -> None:
        n = len(self.deck.slides)
        i = max(0, min(n, i))
        if i == self.i:
            return
        self.prev, self.i = self.i, i
        self.blank = None
        kind = self.deck.slides[i].get("transition", "None") if i < n else "None"
        if animate and kind != "None" and i > self.prev:
            self.kind = kind
            self.anim.stop()
            self.anim.start()
        else:
            self.prev = None
        self.update()

    def _done(self) -> None:
        self.prev = None
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("white" if self.blank == "white" else "black"))
        if self.blank:
            return
        n = len(self.deck.slides)
        if self.i >= n:
            p.setPen(QColor("#bbbbbb"))
            p.drawText(self.rect().adjusted(0, 40, 0, 0), Qt.AlignHCenter | Qt.AlignTop,
                       "End of slide show. Click or press Esc to exit.")
            return
        new = self.image(self.i)
        r = self.target(new)
        if self.prev is not None and self.anim.state() == QVariantAnimation.Running and self.prev < n:
            t = float(self.anim.currentValue())
            old = self.image(self.prev)
            if self.kind == "Fade":
                p.drawImage(r, old)
                p.setOpacity(t)
                p.drawImage(r, new)
            elif self.kind == "Push":
                dx = r.width() * t
                p.setClipRect(r)
                p.drawImage(r.translated(-dx, 0), old)
                p.drawImage(r.translated(r.width() - dx, 0), new)
            else:   # Wipe
                p.drawImage(r, old)
                clip = QRectF(r.x(), r.y(), r.width() * t, r.height())
                p.drawImage(clip, new, QRectF(0, 0, new.width() * t, new.height()))
            return
        p.drawImage(r, new)

    def keyPressEvent(self, e) -> None:
        k = e.key()
        if k in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Space, Qt.Key_PageDown, Qt.Key_N) or \
                (k in (Qt.Key_Return, Qt.Key_Enter) and not self.typed):
            if self.i >= len(self.deck.slides):
                return self.close()
            self.go(self.i + 1)
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.go(int(self.typed) - 1, False)
            self.typed = ""
        elif k in (Qt.Key_Left, Qt.Key_Up, Qt.Key_PageUp, Qt.Key_Backspace, Qt.Key_P):
            self.go(self.i - 1, False)
        elif k == Qt.Key_Home:
            self.go(0, False)
        elif k == Qt.Key_End:
            self.go(len(self.deck.slides) - 1, False)
        elif k == Qt.Key_Escape:
            self.close()
        elif k in (Qt.Key_B, Qt.Key_Period):
            self.blank = None if self.blank == "black" else "black"
            self.update()
        elif k in (Qt.Key_W, Qt.Key_Comma):
            self.blank = None if self.blank == "white" else "white"
            self.update()
        elif e.text().isdigit():
            self.typed += e.text()
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            if self.i >= len(self.deck.slides):
                return self.close()
            self.go(self.i + 1)
        elif e.button() == Qt.RightButton:
            self.go(self.i - 1, False)

    def mouseMoveEvent(self, _e) -> None:
        self.setCursor(Qt.ArrowCursor)
        self._hide.start()

    def wheelEvent(self, e) -> None:
        self.go(self.i + (1 if e.angleDelta().y() < 0 else -1), False)

    def resizeEvent(self, e) -> None:
        self.cache.clear()
        super().resizeEvent(e)

    def closeEvent(self, e) -> None:
        if self.on_close:
            self.on_close(min(self.i, len(self.deck.slides) - 1))
        super().closeEvent(e)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class Slides(QMainWindow):
    count = 0
    APP_NAME, LETTER, ACCENT_C, UNTITLED, ITEM = APP, "P", ACCENT, "Presentation", "slide"
    DECK, EXT, FILTERS, OPEN_FILTERS = D.Deck, ".myslides", FILTERS, OPEN_FILTERS
    snap_on = grid_on = False

    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        type(self).count += 1
        self.untitled = f"{self.UNTITLED}{type(self).count}"
        self.path: Path | None = None
        self.deck = self.DECK.blank()
        self.cur = 0
        self.modified = False
        self.clip: list[dict] = []
        self.clip_media: dict[str, bytes] = {}
        self.history: list[str] = []
        self.hpos = -1
        self._restoring = False
        self.show_win: SlideShow | None = None

        self.scene = QGraphicsScene(self)
        self.scene.selectionChanged.connect(self.sync_format)
        self.view = SlideView(self.scene, self)
        self.thumbs = QListWidget()
        self.thumbs.setObjectName("thumbs")
        self.thumbs.setIconSize(QSize(176, 99))
        self.thumbs.setSpacing(4)
        self.thumbs.setDragDropMode(QAbstractItemView.InternalMove)
        self.thumbs.setDefaultDropAction(Qt.MoveAction)
        self.thumbs.setFixedWidth(232)
        self.thumbs.currentRowChanged.connect(lambda r: r >= 0 and r != self.cur and self.go(r))
        self.thumbs.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self._reordered))
        self.thumbs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.thumbs.customContextMenuRequested.connect(self._thumb_menu)
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Click to add notes")
        self.notes.textChanged.connect(self._notes_changed)

        right = QSplitter(Qt.Vertical)
        right.addWidget(self.view)
        right.addWidget(self.notes)
        right.setStretchFactor(0, 5)
        right.setStretchFactor(1, 1)
        right.setSizes([560, 90])
        body = QSplitter(Qt.Horizontal)
        body.addWidget(self.thumbs)
        body.addWidget(right)
        body.setStretchFactor(1, 1)

        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._quick_bar())
        v.addWidget(self._ribbon())
        v.addWidget(body, 1)
        self.setCentralWidget(central)
        self._status()
        self._shortcuts()
        self._style()
        self._thumb_timer = QTimer(self, singleShot=True, interval=400, timeout=self._refresh_cur_thumb)
        self._ckpt_timer = QTimer(self, singleShot=True, interval=500, timeout=self.checkpoint)
        self.resize(1280, 780)
        if path:
            self.open_path(Path(path))
        self.reload()

    # ---- chrome ----------------------------------------------------------
    def _quick_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("titlebar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(8, 2, 8, 2)
        logo = QLabel(self.LETTER)
        logo.setObjectName("logo")
        logo.setFixedSize(22, 22)
        logo.setAlignment(Qt.AlignCenter)
        h.addWidget(logo)
        h.addWidget(small("💾", self.save, "Save (Ctrl+S)", ic=icon("document-save")))
        h.addWidget(small("↶", self.undo, "Undo (Ctrl+Z)", ic=icon("edit-undo")))
        h.addWidget(small("↷", self.redo, "Redo (Ctrl+Y)", ic=icon("edit-redo")))
        h.addWidget(small("▶", self.show_from_current, "Start slide show from this slide (Shift+F5)",
                          ic=icon("media-playback-start")))
        h.addStretch()
        self.title_lab = QLabel()
        h.addWidget(self.title_lab)
        h.addStretch()
        import os
        h.addWidget(QLabel(os.environ.get("USER", "").capitalize()))
        return bar

    def _title(self) -> None:
        name = self.path.name if self.path else self.untitled
        t = f"{name}{'*' if self.modified else ''} - {self.APP_NAME}"
        self.setWindowTitle(t)
        self.title_lab.setText(t)

    def _ribbon(self) -> QWidget:
        self.tabs = QTabWidget()
        self.tabs.setObjectName("ribbon")
        self.tabs.setDocumentMode(True)
        self.tabs.setFixedHeight(124)
        fb = QPushButton("FILE")
        fb.setObjectName("filebtn")
        m = QMenu(self)
        for text, key, slot in (("New", QKeySequence.New, self.new), ("Open…", QKeySequence.Open, self.open),
                                ("Save", QKeySequence.Save, self.save),
                                ("Save As…", QKeySequence("Ctrl+Shift+S"), self.save_as), (None, None, None),
                                ("Export as PDF…", None, self.export_pdf),
                                ("Export slides as pictures…", None, self.export_pictures),
                                ("Print…", QKeySequence.Print, self.print_deck), (None, None, None),
                                ("Properties…", None, self.properties), ("Close", QKeySequence.Close, self.close)):
            if text is None:
                m.addSeparator()
                continue
            a = m.addAction(text, slot)
            if key:
                a.setShortcut(key)
                self.addAction(a)
        fb.setMenu(m)
        self.tabs.setCornerWidget(fb, Qt.TopLeftCorner)
        for page, name in self._tab_list():
            self.tabs.addTab(page, name)
        self.tabs.setCurrentIndex(0)
        return self.tabs

    def _tab_list(self) -> list[tuple[QWidget, str]]:
        return [(self._home(), "HOME"), (self._insert(), "INSERT"), (self._design(), "DESIGN"),
                (self._transitions(), "TRANSITIONS"), (self._slideshow_tab(), "SLIDE SHOW"), (self._view_tab(), "VIEW")]

    def _layout_menu(self, slot) -> QMenu:
        m = QMenu(self)
        for name in D.LAYOUTS:
            m.addAction(name, lambda n=name: slot(n))
        return m

    def _shape_buttons(self, g: Group, row_: int = 0) -> None:
        for col, (kind, label, tip) in enumerate((("rect", "▭", "Rectangle"), ("round", "▢", "Rounded rectangle"),
                                                  ("ellipse", "◯", "Oval"), ("triangle", "△", "Triangle"),
                                                  ("arrow", "➔", "Arrow"), ("line", "╱", "Line"))):
            g.grid.addWidget(small(label, lambda _=False, k=kind: self.insert_shape(k), tip), row_ + col // 3, col % 3)

    def _home(self) -> QWidget:
        clip = Group("Clipboard")
        clip.grid.addWidget(big("Paste", icon("edit-paste"), self.paste), 0, 0, 2, 1)
        clip.grid.addWidget(small("Cut", self.cut, "Cut (Ctrl+X)", ic=icon("edit-cut")), 0, 1)
        clip.grid.addWidget(small("Copy", self.copy, "Copy (Ctrl+C)", ic=icon("edit-copy")), 1, 1)
        item = self.ITEM.title()
        sl = Group(f"{item}s")
        nb = big(f"New\n{item}", icon("list-add"), None, f"New {self.ITEM} (Ctrl+M)")
        if self.ITEM == "slide":
            nb.setMenu(self._layout_menu(self.new_slide))
            nb.setPopupMode(QToolButton.MenuButtonPopup)
            lay = small("Layout ▾", None, "Change this slide's layout")
            lay.setMenu(self._layout_menu(self.set_layout))
            lay.setPopupMode(QToolButton.InstantPopup)
            sl.grid.addWidget(lay, 0, 1)
        nb.clicked.connect(lambda: self.new_slide("Title and Content"))
        sl.grid.addWidget(nb, 0, 0, 2, 1)
        sl.grid.addWidget(small("Duplicate", self.duplicate_slide, f"Duplicate {self.ITEM}"), 1, 1)
        sl.grid.addWidget(small("Delete", self.delete_slide, f"Delete {self.ITEM}"), 2, 1)
        font = Group("Font")
        self.font_box = QFontComboBox()
        self.font_box.setMaximumWidth(150)
        self.font_box.currentFontChanged.connect(lambda f: self._ui(lambda: self.char_fmt(family=f.family())))
        self.size_box = QComboBox()
        self.size_box.setEditable(True)
        self.size_box.addItems([str(s) for s in (10, 12, 14, 16, 18, 20, 24, 28, 32, 36, 40, 44, 48, 54, 60, 72, 96)])
        self.size_box.setMaximumWidth(56)
        self.size_box.textActivated.connect(lambda t: self._ui(lambda: self.char_fmt(size=float(t))
                                                               if t.replace(".", "", 1).isdigit() else None))
        font.grid.addWidget(row(self.font_box, self.size_box,
                                small("A▲", lambda: self.grow(2), "Increase font size (Ctrl+])"),
                                small("A▼", lambda: self.grow(-2), "Decrease font size (Ctrl+[)")), 0, 0)
        self.b_bold = small("B", lambda on: self._ui(lambda: self.char_fmt(bold=on)), "Bold (Ctrl+B)", True,
                            style="font-weight:bold")
        self.b_ital = small("I", lambda on: self._ui(lambda: self.char_fmt(italic=on)), "Italic (Ctrl+I)", True,
                            style="font-style:italic")
        self.b_under = small("U", lambda on: self._ui(lambda: self.char_fmt(underline=on)), "Underline (Ctrl+U)",
                             True, style="text-decoration:underline")
        self.b_shadow = small("S", lambda on: self._ui(lambda: self.char_fmt(strike=on)), "Strikethrough", True,
                              style="text-decoration:line-through")
        font.grid.addWidget(row(self.b_bold, self.b_ital, self.b_under, self.b_shadow,
                                small("A", self.text_colour, "Font colour",
                                      style="color:#c00000; font-weight:bold; border-bottom:3px solid #c00000"),
                                small("Clear", self.clear_format, "Clear formatting")), 1, 0)
        para = Group("Paragraph")
        para.grid.addWidget(row(small("• List", self.bullets, "Bullets"), small("1. List", self.numbering, "Numbering")), 0, 0)
        para.grid.addWidget(row(small("⯇", lambda: self.align(Qt.AlignLeft), "Align left (Ctrl+L)"),
                                small("≡", lambda: self.align(Qt.AlignHCenter), "Centre (Ctrl+E)"),
                                small("⯈", lambda: self.align(Qt.AlignRight), "Align right (Ctrl+R)"),
                                small("☰", lambda: self.align(Qt.AlignJustify), "Justify (Ctrl+J)")), 1, 0)
        draw = Group("Drawing")
        self._shape_buttons(draw)
        draw.grid.addWidget(small("Fill ▾", self.fill_colour, "Shape fill"), 0, 9)
        draw.grid.addWidget(small("Outline ▾", self.outline_colour, "Shape outline"), 1, 9)
        arr = Group("Arrange")
        arr.grid.addWidget(small("Bring to Front", lambda: self.arrange(1), "Bring to front"), 0, 0)
        arr.grid.addWidget(small("Send to Back", lambda: self.arrange(-1), "Send to back"), 1, 0)
        rot = small("Rotate ▾", None, "Rotate")
        rm = QMenu(self)
        rm.addAction("Rotate right 90°", lambda: self.rotate(90))
        rm.addAction("Rotate left 90°", lambda: self.rotate(-90))
        rm.addAction("Rotate 15°", lambda: self.rotate(15))
        rm.addAction("Reset rotation", lambda: self.rotate(None))
        rot.setMenu(rm)
        rot.setPopupMode(QToolButton.InstantPopup)
        arr.grid.addWidget(rot, 2, 0)
        arr.grid.addWidget(self._align_button(), 2, 1)
        return tab_page(clip, sl, font, para, draw, arr)

    def _align_button(self) -> QToolButton:
        b = small("Align ▾", None, "Line up the selected objects")
        m = QMenu(self)
        for label, how in (("Align Left", "left"), ("Align Centre", "hcenter"), ("Align Right", "right"),
                           ("Align Top", "top"), ("Align Middle", "vcenter"), ("Align Bottom", "bottom"),
                           (None, None), ("Distribute Horizontally", "hdist"), ("Distribute Vertically", "vdist")):
            if label is None:
                m.addSeparator()
            else:
                m.addAction(label, lambda h=how: self.align_items(h))
        b.setMenu(m)
        b.setPopupMode(QToolButton.InstantPopup)
        return b

    def align_items(self, how: str) -> None:
        sel = self.selected()
        if not sel:
            return
        if len(sel) == 1:                       # one object lines up with the page
            x0, y0, (x1, y1) = 0, 0, self.deck.size
        else:
            x0 = min(i.e["x"] for i in sel); y0 = min(i.e["y"] for i in sel)
            x1 = max(i.e["x"] + i.e["w"] for i in sel); y1 = max(i.e["y"] + i.e["h"] for i in sel)
        if how in ("hdist", "vdist") and len(sel) > 2:
            k, size = ("x", "w") if how == "hdist" else ("y", "h")
            sel.sort(key=lambda i: i.e[k])
            gap = ((x1 - x0 if k == "x" else y1 - y0) - sum(i.e[size] for i in sel)) / (len(sel) - 1)
            pos = sel[0].e[k]
            for i in sel:
                i.setPos(pos if k == "x" else i.e["x"], i.e["y"] if k == "x" else pos)
                pos += i.e[size] + gap
        else:
            for i in sel:
                e = i.e
                x = {"left": x0, "hcenter": (x0 + x1 - e["w"]) / 2, "right": x1 - e["w"]}.get(how, e["x"])
                y = {"top": y0, "vcenter": (y0 + y1 - e["h"]) / 2, "bottom": y1 - e["h"]}.get(how, e["y"])
                i.setPos(x, y)
        self.changed()

    def _insert(self) -> QWidget:
        sl = Group("Slides")
        nb = big("New\nSlide", icon("list-add"), None)
        nb.setMenu(self._layout_menu(self.new_slide))
        nb.setPopupMode(QToolButton.InstantPopup)
        sl.grid.addWidget(nb, 0, 0)
        im = Group("Images")
        im.grid.addWidget(big("Pictures", icon("insert-image"), self.insert_picture), 0, 0)
        ill = Group("Shapes")
        self._shape_buttons(ill)
        txt = Group("Text")
        txt.grid.addWidget(big("Text\nBox", icon("insert-text"), self.insert_textbox), 0, 0)
        txt.grid.addWidget(big("Slide\nNumber", icon("format-list-ordered"), self.insert_slide_number), 0, 1)
        return tab_page(sl, im, ill, txt)

    def _design(self) -> QWidget:
        th = Group("Themes")
        for i, (name, t) in enumerate(D.THEMES.items()):
            b = QToolButton()
            b.setText(name)
            b.setToolTip(f"{name} theme")
            b.setFixedSize(84, 58)
            b.setStyleSheet(f"QToolButton {{ background:{t['bg']}; color:{t['title']}; border:1px solid #c8c8c8;"
                            f" border-bottom:6px solid {t['accent']}; font-weight:bold; }}"
                            f"QToolButton:hover {{ border:2px solid {self.ACCENT_C}; border-bottom:6px solid {t['accent']}; }}")
            b.clicked.connect(lambda _=False, n=name: self.set_theme(n))
            th.grid.addWidget(b, 0, i)
        cust = Group("Customise")
        sz = big("Slide\nSize", icon("transform-scale", "zoom-fit-best"), None)
        m = QMenu(self)
        for name, size in D.SIZES.items():
            m.addAction(name, lambda s=size: self.set_size(s))
        sz.setMenu(m)
        sz.setPopupMode(QToolButton.InstantPopup)
        cust.grid.addWidget(sz, 0, 0)
        bg = big("Format\nBackground", icon("fill-color", "format-fill-color"), None)
        bm = QMenu(self)
        bm.addAction("Colour for this slide…", lambda: self.background(False))
        bm.addAction("Colour for all slides…", lambda: self.background(True))
        bm.addAction("Reset to theme", lambda: self.background(None))
        bg.setMenu(bm)
        bg.setPopupMode(QToolButton.InstantPopup)
        cust.grid.addWidget(bg, 0, 1)
        return tab_page(th, cust)

    def _transitions(self) -> QWidget:
        g = Group("Transition to This Slide")
        self.trans_btns = {}
        for i, name in enumerate(D.TRANSITIONS):
            b = big(name, QIcon(), lambda _=False, n=name: self.set_transition(n), f"{name} transition")
            b.setCheckable(True)
            b.setMinimumWidth(64)
            self.trans_btns[name] = b
            g.grid.addWidget(b, 0, i)
        t = Group("Timing")
        t.grid.addWidget(big("Apply\nTo All", icon("edit-select-all"), self.transition_all), 0, 0)
        t.grid.addWidget(big("Preview", icon("media-playback-start"), self.preview_transition), 0, 1)
        return tab_page(g, t)

    def _slideshow_tab(self) -> QWidget:
        g = Group("Start Slide Show")
        g.grid.addWidget(big("From\nBeginning", icon("media-playback-start"), self.show_from_start,
                             "Start from the first slide (F5)"), 0, 0)
        g.grid.addWidget(big("From Current\nSlide", icon("media-seek-forward"), self.show_from_current,
                             "Start from this slide (Shift+F5)"), 0, 1)
        h = Group("During the show")
        h.grid.addWidget(QLabel("→ / Space / click: next     ← / right-click: back\n"
                                "B: black screen     W: white screen\n"
                                "Type a number then Enter: go to that slide     Esc: end"), 0, 0)
        return tab_page(g, h)

    def _view_tab(self) -> QWidget:
        g = Group("Show")
        nb = small("Notes", lambda on: self.notes.setVisible(on), "Show speaker notes", True)
        nb.setChecked(True)
        g.grid.addWidget(nb, 0, 0)
        tb = small("Slide panel", lambda on: self.thumbs.setVisible(on), "Show slide thumbnails", True)
        tb.setChecked(True)
        g.grid.addWidget(tb, 1, 0)
        z = Group("Zoom")
        z.grid.addWidget(big("Fit to\nWindow", icon("zoom-fit-best"), lambda: self.set_zoom(0)), 0, 0)
        z.grid.addWidget(big("100%", icon("zoom-original"), lambda: self.set_zoom(1.0)), 0, 1)
        return tab_page(g, z)

    def _status(self) -> None:
        sb = QStatusBar()
        sb.setObjectName("status")
        self.slide_lab = QLabel()
        self.theme_lab = QLabel()
        sb.addWidget(self.slide_lab)
        sb.addWidget(self.theme_lab)
        self.zoom_lab = QLabel()
        sb.addPermanentWidget(small("Notes", lambda: self.notes.setVisible(not self.notes.isVisible()),
                                    "Show or hide notes"))
        sb.addPermanentWidget(small("Fit", lambda: self.set_zoom(0), "Fit slide to window"))
        sb.addPermanentWidget(self.zoom_lab)
        sb.addPermanentWidget(small("▶", self.show_from_current, "Slide show"))
        self.setStatusBar(sb)

    def _update_status(self) -> None:
        self.slide_lab.setText(f"{self.ITEM.upper()} {self.cur + 1} OF {len(self.deck.slides)}")
        self.theme_lab.setText(f"Theme: {self.deck.theme}")
        self.zoom_lab.setText(f"{round(self.view.transform().m11() * 100)} %")

    def _shortcuts(self) -> None:
        for key, fn in (("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo),
                        ("Ctrl+M", lambda: self.new_slide("Title and Content")), ("Ctrl+D", self.duplicate),
                        ("F5", self.show_from_start), ("Shift+F5", self.show_from_current),
                        ("Ctrl+C", self.copy), ("Ctrl+X", self.cut), ("Ctrl+V", self.paste),
                        ("Ctrl+B", lambda: self.b_bold.click()), ("Ctrl+I", lambda: self.b_ital.click()),
                        ("Ctrl+U", lambda: self.b_under.click()), ("Ctrl+]", lambda: self.grow(2)),
                        ("Ctrl+[", lambda: self.grow(-2)), ("Ctrl+L", lambda: self.align(Qt.AlignLeft)),
                        ("Ctrl+E", lambda: self.align(Qt.AlignHCenter)), ("Ctrl+R", lambda: self.align(Qt.AlignRight)),
                        ("Ctrl+J", lambda: self.align(Qt.AlignJustify)), ("Ctrl+A", self.select_all),
                        ("Esc", self.deselect), ("PgDown", lambda: self.go(self.cur + 1)),
                        ("PgUp", lambda: self.go(self.cur - 1))):
            a = QAction(self)
            a.setShortcut(QKeySequence(key))
            a.setShortcutContext(Qt.WindowShortcut)
            a.triggered.connect(fn)
            self.addAction(a)

    def _style(self) -> None:
        self.setStyleSheet(f"""
            #titlebar {{ background: {self.ACCENT_C}; color: white; }}
            #titlebar QLabel, #titlebar QToolButton {{ color: white; }}
            #titlebar #logo {{ background: white; color: {self.ACCENT_C}; font-weight: bold; border-radius: 3px; }}
            QTabWidget#ribbon::pane {{ border-top: 1px solid #d4d4d4; }}
            QTabWidget#ribbon QTabBar::tab {{ padding: 5px 14px; background: transparent; color: #444; border: none; }}
            QTabWidget#ribbon QTabBar::tab:selected {{ color: {self.ACCENT_C}; background: white; border: 1px solid #d4d4d4; border-bottom: none; }}
            #filebtn {{ background: {self.ACCENT_C}; color: white; border: none; padding: 5px 16px; font-weight: bold; }}
            #filebtn::menu-indicator {{ image: none; }}
            #grouplabel {{ color: #666; font-size: 11px; }}
            #sep {{ color: #e0e0e0; }}
            QToolButton:hover {{ background: #fbe3d9; }}
            QToolButton:checked {{ background: #f6c9b6; }}
            #thumbs {{ background: #f0f0f0; border: none; border-right: 1px solid #d4d4d4; }}
            #thumbs::item {{ padding: 4px; color: #555; }}
            #thumbs::item:selected {{ background: #f6c9b6; color: black; }}
            QPlainTextEdit {{ border: none; border-top: 1px solid #d4d4d4; padding: 4px; }}
            #status {{ background: {self.ACCENT_C}; color: white; }}
            #status QLabel, #status QToolButton {{ color: white; padding: 0 8px; }}
        """)

    # ---- slides ----------------------------------------------------------
    def reload(self, keep_history: bool = False) -> None:
        """Rebuild thumbnails and the current slide from the deck."""
        self.cur = max(0, min(self.cur, len(self.deck.slides) - 1))
        self.thumbs.blockSignals(True)
        self.thumbs.clear()
        for i in range(len(self.deck.slides)):
            it = QListWidgetItem(str(i + 1))
            it.setData(Qt.UserRole, i)
            it.setIcon(_thumb_icon(self.deck, i))
            self.thumbs.addItem(it)
        self.thumbs.setCurrentRow(self.cur)
        self.thumbs.blockSignals(False)
        self.go(self.cur, force=True)
        if not keep_history:
            self.history, self.hpos = [], -1
            self.checkpoint()
        self._title()

    def go(self, i: int, force: bool = False) -> None:
        if not 0 <= i < len(self.deck.slides) or (i == self.cur and not force and self.scene.items()):
            return
        self.scene.clearFocus()
        if self._thumb_timer.isActive():
            self._thumb_timer.stop()
            self._refresh_cur_thumb()
        self.cur = i
        build_scene(self.scene, self.deck, i, self, editable=True)
        self.notes.blockSignals(True)
        self.notes.setPlainText(self.deck.slides[i].get("notes", ""))
        self.notes.blockSignals(False)
        self.thumbs.blockSignals(True)
        self.thumbs.setCurrentRow(i)
        self.thumbs.blockSignals(False)
        tr = self.deck.slides[i].get("transition", "None")
        for n, b in getattr(self, "trans_btns", {}).items():
            b.setChecked(n == tr)
        self.view.fit()
        self._update_status()

    def slide(self) -> dict:
        return self.deck.slides[self.cur]

    def items(self) -> list[ElementItem]:
        return [i for i in self.scene.items() if isinstance(i, ElementItem)]

    def selected(self) -> list[ElementItem]:
        return [i for i in self.scene.selectedItems() if isinstance(i, ElementItem)]

    def editing_item(self) -> ElementItem | None:
        f = self.scene.focusItem()
        if isinstance(f, SlideText) and f.owner.editing():
            return f.owner
        return None

    def changed(self) -> None:
        if self._restoring:
            return
        self.modified = True
        self._title()
        self._thumb_timer.start()
        self._ckpt_timer.start()

    def _refresh_cur_thumb(self) -> None:
        it = self.thumbs.item(self.cur)
        if it:
            it.setIcon(_thumb_icon(self.deck, self.cur))

    def structure_changed(self, cur: int | None = None) -> None:
        if cur is not None:
            self.cur = cur
        self.modified = True
        self.reload(keep_history=True)
        self.checkpoint()

    def new_slide(self, layout: str = "Title and Content") -> None:
        self.deck.slides.insert(self.cur + 1, D.new_slide(layout, self.deck.size, self.deck.theme))
        self.structure_changed(self.cur + 1)

    def set_layout(self, layout: str) -> None:
        s = self.slide()
        keep = [e for e in s["elements"] if not e.get("role") or e.get("role") not in ("title", "subtitle", "body", "left", "right")]
        old = {e["role"]: e for e in s["elements"] if e.get("role")}
        new = []
        for role in D.LAYOUT_ROLES[layout]:
            ph = D.placeholder(role, layout, self.deck.size, self.deck.theme)
            src = old.get(role) or (old.get("body") if role == "left" else old.get("left") if role == "body" else None)
            if src and not src.get("hint"):
                ph["html"], ph["hint"] = src["html"], False
            new.append(ph)
        s["layout"], s["elements"] = layout, new + keep
        self.structure_changed()

    def duplicate_slide(self) -> None:
        self.deck.slides.insert(self.cur + 1, copy.deepcopy(self.slide()))
        self.structure_changed(self.cur + 1)

    def duplicate(self) -> None:
        if self.selected() and not self.editing_item():
            self.copy()
            self.paste()
        else:
            self.duplicate_slide()

    def delete_slide(self) -> None:
        if len(self.deck.slides) == 1:
            self.deck.slides[0] = D.new_slide("Blank", self.deck.size, self.deck.theme)
        else:
            del self.deck.slides[self.cur]
        self.structure_changed(min(self.cur, len(self.deck.slides) - 1))

    def _reordered(self) -> None:
        order = [self.thumbs.item(r).data(Qt.UserRole) for r in range(self.thumbs.count())]
        if order == list(range(len(order))) or sorted(order) != list(range(len(self.deck.slides))):
            return
        cur_slide = self.slide()
        self.deck.slides = [self.deck.slides[i] for i in order]
        self.structure_changed(self.deck.slides.index(cur_slide))

    def move_slide(self, src: int, dst: int) -> None:
        s = self.deck.slides.pop(src)
        self.deck.slides.insert(dst, s)
        self.structure_changed(dst)

    def _thumb_menu(self, pos) -> None:
        m = QMenu(self)
        m.addAction("New Slide", lambda: self.new_slide("Title and Content"))
        m.addAction("Duplicate Slide", self.duplicate_slide)
        m.addAction("Delete Slide", self.delete_slide)
        lm = m.addMenu("Layout")
        for name in D.LAYOUTS:
            lm.addAction(name, lambda n=name: self.set_layout(n))
        m.addSeparator()
        m.addAction("Move Up", lambda: self.cur > 0 and self.move_slide(self.cur, self.cur - 1))
        m.addAction("Move Down", lambda: self.cur < len(self.deck.slides) - 1 and self.move_slide(self.cur, self.cur + 1))
        m.exec(self.thumbs.mapToGlobal(pos))

    def _notes_changed(self) -> None:
        self.slide()["notes"] = self.notes.toPlainText()
        self.changed()

    # ---- elements --------------------------------------------------------
    def _add(self, e: dict, edit: bool = False) -> ElementItem:
        self.slide()["elements"].append(e)
        self.go(self.cur, force=True)
        it = next(i for i in self.items() if i.e is e)
        self.scene.clearSelection()
        it.setSelected(True)
        if edit:
            it.start_edit(select_all=True)
        self.changed()
        return it

    def insert_shape(self, kind: str) -> None:
        w, h = self.deck.size
        t = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
        if kind == "line":
            e = D.new_element("line", w / 2 - 160, h / 2, 320, 0, line=t["accent"], line_w=4)
        else:
            e = D.new_element(kind, w / 2 - 140, h / 2 - 90, 280, 180, fill=t["accent"])
        self._add(e)

    def insert_textbox(self) -> None:
        w, h = self.deck.size
        t = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
        e = D.new_element("text", w / 2 - 250, h / 2 - 30, 500, 60,
                          html=D._text("Your text here", 24, t["body"], t["bfont"]), hint=True)
        self._add(e, edit=True)

    def insert_slide_number(self) -> None:
        w, h = self.deck.size
        t = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
        e = D.new_element("text", w - 160, h - 56, 120, 36,
                          html=D._text(str(self.cur + 1), 14, t["body"], t["bfont"], False, "right"))
        self._add(e)

    def insert_picture(self, path: str | None = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Insert Picture", str(Path.home() / "Pictures"),
                                                  "Pictures (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg)")
        if not path:
            return
        data = Path(path).read_bytes()
        img = QImage.fromData(data)
        if img.isNull():
            QMessageBox.warning(self, self.APP_NAME, f"That file is not a picture {self.APP_NAME} can read.")
            return
        name = self.deck.add_media(data, Path(path).suffix or ".png")
        w, h = self.deck.size
        s = min(1.0, (w * 0.6) / img.width(), (h * 0.6) / img.height())
        iw, ih = img.width() * s, img.height() * s
        self._add(D.new_element("image", (w - iw) / 2, (h - ih) / 2, iw, ih, media=name))

    def delete_elements(self) -> None:
        sel = {id(i.e) for i in self.selected()}
        if not sel:
            return
        self.slide()["elements"] = [e for e in self.slide()["elements"] if id(e) not in sel]
        self.go(self.cur, force=True)
        self.changed()

    def arrange(self, direction: int) -> None:
        sel = [i.e for i in self.selected()]
        if not sel:
            return
        rest = [e for e in self.slide()["elements"] if all(e is not s for s in sel)]
        self.slide()["elements"] = rest + sel if direction > 0 else sel + rest
        self.go(self.cur, force=True)
        for it in self.items():
            if any(it.e is s for s in sel):
                it.setSelected(True)
        self.changed()

    def rotate(self, deg: float | None) -> None:
        for it in self.selected():
            it.e["rot"] = 0 if deg is None else (it.e.get("rot", 0) + deg) % 360
            it.setRotation(it.e["rot"])
        self.changed()

    def select_all(self) -> None:
        if self.editing_item():
            ed = self.editing_item()
            c = ed.text.textCursor()
            c.select(QTextCursor.Document)
            ed.text.setTextCursor(c)
            return
        for it in self.items():
            it.setSelected(True)

    def deselect(self) -> None:
        ed = self.editing_item()
        if ed:
            ed.stop_edit()
            self.scene.clearFocus()
            ed.setSelected(True)
        else:
            self.scene.clearSelection()

    # ---- clipboard -------------------------------------------------------
    def copy(self) -> None:
        ed = self.editing_item()
        if ed:
            ed.text.textCursor().hasSelection() and QApplication.clipboard().setText(ed.text.textCursor().selectedText())
            return
        if self.selected():
            self.clip = [copy.deepcopy(i.e) for i in self.selected()]
            self.clip_media = {e["media"]: self.deck.media[e["media"]] for e in self.clip
                               if e.get("media") in self.deck.media}
            texts = [self.deck.plain_text_html(e.get("html", "")) for e in self.clip if e.get("html")]
            QApplication.clipboard().setText("\n".join(texts))

    def cut(self) -> None:
        ed = self.editing_item()
        if ed:
            c = ed.text.textCursor()
            if c.hasSelection():
                QApplication.clipboard().setText(c.selectedText())
                c.removeSelectedText()
            return
        self.copy()
        self.delete_elements()

    def paste(self) -> None:
        ed = self.editing_item()
        cb = QApplication.clipboard()
        if ed:
            ed.text.textCursor().insertText(cb.text())
            return
        md = cb.mimeData()
        if md is not None and md.hasImage() and not self.clip:
            img = cb.image()
            if not img.isNull():
                from PySide6.QtCore import QBuffer, QByteArray, QIODevice
                ba = QByteArray()
                buf = QBuffer(ba)
                buf.open(QIODevice.WriteOnly)
                img.save(buf, "PNG")
                name = self.deck.add_media(bytes(ba), "png")
                w, h = self.deck.size
                s = min(1.0, w * 0.6 / img.width(), h * 0.6 / img.height())
                self._add(D.new_element("image", 80, 80, img.width() * s, img.height() * s, media=name))
                return
        if self.clip:
            self.deck.media.update(self.clip_media)
            new = []
            for e in self.clip:
                e2 = copy.deepcopy(e)
                e2["x"] += 20
                e2["y"] += 20
                new.append(e2)
            self.clip = [copy.deepcopy(e) for e in new]
            self.slide()["elements"].extend(new)
            self.go(self.cur, force=True)
            for it in self.items():
                it.setSelected(any(it.e is n for n in new))
            self.changed()
        elif cb.text().strip():
            t = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
            import html as H
            w, h = self.deck.size
            self._add(D.new_element("text", 120, 160, w - 240, 60,
                                    html=D._text(H.escape(cb.text()).replace("\n", "<br>"), 20, t["body"], t["bfont"])))

    # ---- text formatting -----------------------------------------------
    def _ui(self, fn) -> None:
        if not getattr(self, "_syncing", False):
            fn()

    def _cursors(self) -> list[tuple[ElementItem, QTextCursor]]:
        ed = self.editing_item()
        if ed:
            c = ed.text.textCursor()
            if not c.hasSelection():
                c.select(QTextCursor.WordUnderCursor)
            return [(ed, c)]
        out = []
        for it in self.selected():
            if it.text is not None:
                c = QTextCursor(it.text.document())
                c.select(QTextCursor.Document)
                out.append((it, c))
        return out

    def char_fmt(self, family=None, size=None, bold=None, italic=None, underline=None, strike=None,
                 colour=None) -> None:
        cf = QTextCharFormat()
        if family is not None:
            cf.setFontFamilies([family])
        if size is not None:
            cf.setFontPointSize(size)
        if bold is not None:
            cf.setFontWeight(QFont.Bold if bold else QFont.Normal)
        if italic is not None:
            cf.setFontItalic(italic)
        if underline is not None:
            cf.setFontUnderline(underline)
        if strike is not None:
            cf.setFontStrikeOut(strike)
        if colour is not None:
            cf.setForeground(QColor(colour))
        for _it, c in self._cursors():
            c.mergeCharFormat(cf)

    def grow(self, step: int) -> None:
        for _it, c in self._cursors():
            cur = c.charFormat().fontPointSize() or 18
            cf = QTextCharFormat()
            cf.setFontPointSize(max(6, cur + step))
            c.mergeCharFormat(cf)
        self.sync_format()

    def text_colour(self) -> None:
        col = QColorDialog.getColor(QColor("#c00000"), self, "Font Colour")
        if col.isValid():
            self.char_fmt(colour=col.name())

    def clear_format(self) -> None:
        t = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
        cf = QTextCharFormat()
        cf.setFontWeight(QFont.Normal)
        cf.setFontItalic(False)
        cf.setFontUnderline(False)
        cf.setFontStrikeOut(False)
        cf.setForeground(QColor(t["body"]))
        cf.setFontFamilies([t["bfont"]])
        for _it, c in self._cursors():
            c.mergeCharFormat(cf)

    def align(self, a) -> None:
        for _it, c in self._cursors():
            bf = QTextBlockFormat()
            bf.setAlignment(a)
            c.mergeBlockFormat(bf)

    def _list(self, style) -> None:
        for _it, c in self._cursors():
            lst = c.currentList()
            if lst and lst.format().style() == style:
                for b in range(lst.count() - 1, -1, -1):
                    lst.remove(lst.item(b))
                bf = QTextBlockFormat()
                bf.setIndent(0)
                c.mergeBlockFormat(bf)
            else:
                lf = QTextListFormat()
                lf.setStyle(style)
                c.createList(lf)

    def bullets(self) -> None:
        self._list(QTextListFormat.ListDisc)

    def numbering(self) -> None:
        self._list(QTextListFormat.ListDecimal)

    def sync_format(self) -> None:
        cs = self._cursors() if hasattr(self, "b_bold") else []
        if not cs:
            return
        cf = cs[0][1].charFormat()
        self._syncing = True
        try:
            self.b_bold.setChecked(cf.fontWeight() >= QFont.DemiBold)
            self.b_ital.setChecked(cf.fontItalic())
            self.b_under.setChecked(cf.fontUnderline())
            self.b_shadow.setChecked(cf.fontStrikeOut())
            if cf.fontPointSize():
                self.size_box.setCurrentText(f"{cf.fontPointSize():g}")
            fams = cf.fontFamilies()
            if fams:
                self.font_box.setCurrentFont(QFont(fams[0]))
        finally:
            self._syncing = False

    def _pick(self, title: str, start: str | None) -> str | None:
        m = QMenu(self)
        t = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
        choice: list[str | None] = []
        for name, col in (("Theme accent", t["accent"]), ("Title colour", t["title"]), ("White", "#ffffff"),
                          ("Black", "#000000"), ("Grey", "#808080"), ("Blue", "#2f5496"), ("Green", "#4c9a2a"),
                          ("Red", "#c00000"), ("Gold", "#f4b400")):
            pm = QPixmap(14, 14)
            pm.fill(QColor(col))
            m.addAction(QIcon(pm), name, lambda c=col: choice.append(c))
        m.addAction("No colour", lambda: choice.append(""))
        m.addAction("More colours…", lambda: choice.append("?"))
        m.exec(self.cursor().pos())
        if not choice:
            return None
        if choice[0] == "?":
            col = QColorDialog.getColor(QColor(start or "#ffffff"), self, title)
            return col.name() if col.isValid() else None
        return choice[0]

    def fill_colour(self) -> None:
        sel = self.selected()
        if not sel:
            return self.statusBar().showMessage("Select a shape or text box first", 3000)
        col = self._pick("Shape Fill", sel[0].e.get("fill"))
        if col is None:
            return
        for it in sel:
            it.e["fill"] = col or None
            it.update()
        self.changed()

    def outline_colour(self) -> None:
        sel = self.selected()
        if not sel:
            return self.statusBar().showMessage("Select a shape first", 3000)
        col = self._pick("Shape Outline", sel[0].e.get("line"))
        if col is None:
            return
        for it in sel:
            it.e["line"] = col or (None if it.e["type"] != "line" else "#404040")
            it.update()
        self.changed()

    # ---- design --------------------------------------------------------
    def set_theme(self, name: str) -> None:
        from PySide6.QtGui import QTextDocument
        old = D.THEMES.get(self.deck.theme, D.THEMES["Clean"])
        t = D.THEMES[name]
        self.deck.theme = name
        cmap = {QColor(old["title"]).name(): t["title"], QColor(old["body"]).name(): t["body"]}
        for s in self.deck.slides:
            for e in s["elements"]:
                if e["type"] == "text" and e.get("role"):
                    doc = QTextDocument()
                    doc.setHtml(e["html"])
                    c = QTextCursor(doc)
                    c.select(QTextCursor.Document)
                    cf = QTextCharFormat()
                    title = e["role"] == "title"
                    cf.setForeground(QColor(t["title"] if title else t["body"]))
                    cf.setFontFamilies([t["tfont"] if title else t["bfont"]])
                    c.mergeCharFormat(cf)
                    e["html"] = doc.toHtml()
                elif e.get("html") and not e.get("fill"):
                    e["html"] = _recolour(e["html"], cmap)    # theme-coloured text in plain text boxes
                if e.get("fill") == old["accent"]:
                    e["fill"] = t["accent"]
                elif e["type"] == "line" and e.get("line") == old["accent"]:
                    e["line"] = t["accent"]
        self.structure_changed()

    def set_size(self, size: tuple[int, int]) -> None:
        ow, oh = self.deck.size
        fx, fy = size[0] / ow, size[1] / oh
        for s in self.deck.slides:
            for e in s["elements"]:
                e["x"], e["w"] = round(e["x"] * fx), round(e["w"] * fx)
                e["y"], e["h"] = round(e["y"] * fy), round(e["h"] * fy)
        self.deck.size = tuple(size)
        self.structure_changed()

    def background(self, all_slides: bool | None) -> None:
        if all_slides is None:
            self.slide()["bg"] = None
        else:
            col = QColorDialog.getColor(QColor(self.slide().get("bg") or
                                               D.THEMES.get(self.deck.theme, D.THEMES["Clean"])["bg"]), self,
                                        "Background colour")
            if not col.isValid():
                return
            for s in (self.deck.slides if all_slides else [self.slide()]):
                s["bg"] = col.name()
        self.structure_changed()

    def set_transition(self, name: str) -> None:
        self.slide()["transition"] = name
        for n, b in self.trans_btns.items():
            b.setChecked(n == name)
        self.changed()
        self.preview_transition()

    def transition_all(self) -> None:
        name = self.slide().get("transition", "None")
        for s in self.deck.slides:
            s["transition"] = name
        self.changed()
        self.statusBar().showMessage(f"{name} transition applied to all slides", 3000)

    def preview_transition(self) -> None:
        if self.cur == 0 or self.slide().get("transition", "None") == "None":
            return
        self.start_show(self.cur - 1, windowed=True, preview=True)

    def set_zoom(self, z: float) -> None:
        self.view.zoom = z
        self.view.fit()
        self._update_status()

    # ---- slide show ----------------------------------------------------
    def start_show(self, start: int, windowed: bool = False, preview: bool = False) -> SlideShow:
        self.scene.clearFocus()
        self.show_win = SlideShow(self.deck, start, on_close=None if preview else self.go)
        if windowed:
            self.show_win.resize(self.view.size())
            self.show_win.move(self.view.mapToGlobal(self.view.rect().topLeft()))
            self.show_win.setWindowFlag(Qt.FramelessWindowHint)
            self.show_win.show()
            QTimer.singleShot(50, lambda: self.show_win.go(start + 1))
            QTimer.singleShot(1200, self.show_win.close)
        else:
            self.show_win.showFullScreen()
            self.show_win.activateWindow()
            self.show_win.setFocus()
        return self.show_win

    def show_from_start(self) -> None:
        self.start_show(0)

    def show_from_current(self) -> None:
        self.start_show(self.cur)

    # ---- undo ------------------------------------------------------------
    def _state(self) -> str:
        return json.dumps({"deck": self.deck.to_json(), "cur": self.cur})

    def checkpoint(self) -> None:
        if self._restoring:
            return
        st = self._state()
        if self.hpos >= 0 and self.history[self.hpos] == st:
            return
        del self.history[self.hpos + 1:]
        self.history.append(st)
        if len(self.history) > 200:
            self.history.pop(0)
        self.hpos = len(self.history) - 1

    def _restore(self, st: str) -> None:
        data = json.loads(st)
        self._restoring = True
        try:
            self.deck.restore(data["deck"])
            self.cur = data["cur"]
            self.reload(keep_history=True)
        finally:
            self._restoring = False
        self.modified = True
        self._title()

    def undo(self) -> None:
        ed = self.editing_item()
        if ed and ed.text.document().isUndoAvailable():
            ed.text.document().undo()
            return
        self._ckpt_timer.stop()
        self.checkpoint()
        if self.hpos > 0:
            self.hpos -= 1
            self._restore(self.history[self.hpos])

    def redo(self) -> None:
        ed = self.editing_item()
        if ed and ed.text.document().isRedoAvailable():
            ed.text.document().redo()
            return
        if self.hpos < len(self.history) - 1:
            self.hpos += 1
            self._restore(self.history[self.hpos])

    # ---- files -----------------------------------------------------------
    def new(self) -> None:
        w = type(self)()
        w.show()
        _windows.append(w)

    def open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open", str(Path.home() / "Documents"), self.OPEN_FILTERS)
        if not path:
            return
        if self.path is None and not self.modified:
            self.open_path(Path(path))
            self.reload()
        else:
            w = type(self)(path)
            w.show()
            _windows.append(w)

    @staticmethod
    def _soffice() -> str:
        s = shutil.which("soffice") or shutil.which("libreoffice")
        if not s:
            raise D.DeckError("This needs LibreOffice, which is not installed.")
        return s

    def open_path(self, p: Path) -> bool:
        ext = p.suffix.lower()
        try:
            if ext == self.EXT:
                deck = self.DECK.load(p)
            elif ext == ".pptx":
                deck = D.Deck.load_pptx(p)
            elif ext in (".odp", ".ppt"):
                with tempfile.TemporaryDirectory() as td:
                    subprocess.run([self._soffice(), "--headless", "--convert-to", "pptx", "--outdir", td, str(p)],
                                   check=True, capture_output=True, timeout=180)
                    deck = D.Deck.load_pptx(Path(td) / (p.stem + ".pptx"))
            else:
                deck = self.open_other(p)
        except (D.DeckError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            QMessageBox.warning(self, self.APP_NAME, f"Could not open {p.name}:\n{exc}")
            return False
        if not isinstance(deck, self.DECK):
            deck = self.DECK(deck.slides, deck.size, deck.theme, deck.meta, deck.media)
        self.deck = deck
        self.cur = 0
        self.path = p if ext == self.EXT else None
        if self.path is None:
            self.untitled = p.stem
        self.modified = False
        return True

    def open_other(self, p: Path) -> D.Deck:
        raise D.DeckError(f"Unsupported file type {p.suffix}")

    def save(self) -> bool:
        if self.path is None:
            return self.save_as()
        return self.write(self.path)

    def save_as(self) -> bool:
        start = str(self.path or Path.home() / "Documents" / (self.untitled + self.EXT))
        path, flt = QFileDialog.getSaveFileName(self, "Save As", start, self.FILTERS)
        if not path:
            return False
        p = Path(path)
        if not p.suffix:
            p = p.with_suffix(".pptx" if flt.startswith("PowerPoint") else ".odp" if flt.startswith("Open")
                              else "." + flt.rsplit("*.", 1)[-1].rstrip(")") if "*." in flt else self.EXT)
        return self.write(p)

    def write(self, p: Path) -> bool:
        self.scene.clearFocus()
        ext = p.suffix.lower()
        try:
            if ext == ".pptx":
                self.deck.save_pptx(p)
            elif ext == ".odp":
                with tempfile.TemporaryDirectory() as td:
                    tmp = Path(td) / (p.stem + ".pptx")
                    self.deck.save_pptx(tmp)
                    subprocess.run([self._soffice(), "--headless", "--convert-to", "odp", "--outdir", td, str(tmp)],
                                   check=True, capture_output=True, timeout=180)
                    shutil.move(str(Path(td) / (p.stem + ".odp")), p)
            else:
                p = p.with_suffix(self.EXT)
                self.deck.save(p)
                self.path = p
                self.modified = False
        except (OSError, D.DeckError, ValueError, subprocess.SubprocessError) as exc:
            QMessageBox.warning(self, self.APP_NAME, f"Could not save {p.name}:\n{exc}")
            return False
        self.statusBar().showMessage(f"Saved {p}", 4000)
        self._title()
        return True

    def export_pdf(self, path: str | None = None) -> None:
        if not path:
            start = str(Path.home() / "Documents" / ((self.path.stem if self.path else self.untitled) + ".pdf"))
            path, _ = QFileDialog.getSaveFileName(self, "Export as PDF", start, "PDF (*.pdf)")
        if path:
            printer = QPrinter(QPrinter.HighResolution)
            printer.setOutputFormat(QPrinter.PdfFormat)
            printer.setOutputFileName(path)
            render_to_printer(self.deck, printer)
            self.statusBar().showMessage(f"Exported {path}", 4000)

    def export_pictures(self, folder: str | None = None) -> list[Path]:
        if not folder:
            folder = QFileDialog.getExistingDirectory(self, "Export slides to folder", str(Path.home() / "Pictures"))
        if not folder:
            return []
        stem = self.path.stem if self.path else self.untitled
        out = []
        for i in range(len(self.deck.slides)):
            f = Path(folder) / f"{stem} - Slide {i + 1}.png"
            render_slide(self.deck, i, 1920).save(str(f))
            out.append(f)
        self.statusBar().showMessage(f"Saved {len(out)} pictures in {folder}", 4000)
        return out

    def print_deck(self) -> None:
        printer = QPrinter(QPrinter.HighResolution)
        if QPrintDialog(printer, self).exec() == QDialog.Accepted:
            render_to_printer(self.deck, printer)

    def properties(self) -> None:
        title, ok = QInputDialog.getText(self, "Properties", "Title:", text=self.deck.meta.get("title", ""))
        if ok:
            self.deck.meta["title"] = title
            self.changed()

    def closeEvent(self, e) -> None:
        if self.modified:
            r = QMessageBox.question(self, self.APP_NAME, f"Save changes to {self.path.name if self.path else self.untitled}?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel or (r == QMessageBox.Save and not self.save()):
                e.ignore()
                return
        e.accept()


_windows: list[Slides] = []


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    _look.apply(app, ACCENT)
    app.setApplicationName(APP)
    app.setOrganizationName("Future OS")
    app.setDesktopFileName("future-slides")
    files = [a for a in argv[1:] if not a.startswith("-")]
    for f in files or [None]:
        w = Slides(f)
        w.show()
        _windows.append(w)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
