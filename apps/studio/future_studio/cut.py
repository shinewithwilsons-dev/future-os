"""Future Cut: the Future Studio video editor.

Media bin, a multi-track timeline (three picture tracks over two sound tracks), titles, fades, trimming and
splitting, a preview that plays with sound, and export to MP4, WebM or MOV through ffmpeg.
"""
from __future__ import annotations

import json
import sys
import tempfile
from collections import OrderedDict
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QPointF, QProcess, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QColor, QFont, QFontMetricsF, QIcon, QImage, QKeySequence, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QDockWidget, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGraphicsItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
                               QProgressDialog, QPushButton, QSizePolicy, QSlider, QSpinBox, QToolButton, QVBoxLayout,
                               QWidget)

from . import timeline as T
from .timeline import VIDEO_TRACKS, Clip, CutError, Project

APP = "Future Cut"
ROW = 54
RULER = 26
ROWS = ["V3", "V2", "V1", "A1", "A2"]          # top to bottom on screen
KIND_COLOURS = {"video": "#3d6fb6", "image": "#7b5bb6", "title": "#c0603a", "audio": "#2f8f6b"}
PREVIEW_W = 640

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
    HAVE_MM = True
except ImportError:          # pragma: no cover - the OS image ships QtMultimedia with PySide6
    HAVE_MM = False


def fmt_time(t: float, fps: int = 30) -> str:
    t = max(0.0, t)
    m, s = divmod(int(t), 60)
    h, m = divmod(m, 60)
    f = int(round((t - int(t)) * fps)) % fps
    return f"{h:d}:{m:02d}:{s:02d}.{f:02d}"


# ---------------------------------------------------------------------------
# Titles (shared by the preview and the export, so both look the same)
# ---------------------------------------------------------------------------
def render_title(c: Clip, w: int, h: int) -> QImage:
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    f = QFont(c.font or "DejaVu Sans")
    f.setPixelSize(max(4, round(c.font_size * h / 1080)))
    f.setBold(True)
    p.setFont(f)
    fm = QFontMetricsF(f)
    lines = (c.text or " ").split("\n")
    lh = fm.lineSpacing()
    block_h = lh * len(lines)
    block_w = max(fm.horizontalAdvance(line) for line in lines)
    y0 = {"top": h * 0.08, "lower": h * 0.92 - block_h}.get(c.position, (h - block_h) / 2)
    if c.box:
        pad = lh * 0.35
        p.fillRect(QRectF((w - block_w) / 2 - pad * 2, y0 - pad, block_w + pad * 4, block_h + pad * 2),
                   QColor(0, 0, 0, 160))
    for k, line in enumerate(lines):
        x = (w - fm.horizontalAdvance(line)) / 2
        y = y0 + k * lh + fm.ascent()
        path = QPainterPath()
        path.addText(QPointF(x, y), f, line)
        if not c.box:       # a soft outline keeps white text readable on bright video
            p.strokePath(path, QPen(QColor(0, 0, 0, 140), max(1.0, f.pixelSize() / 18), Qt.SolidLine,
                                    Qt.RoundCap, Qt.RoundJoin))
        p.fillPath(path, QColor(c.color))
    p.end()
    return img


def title_png(c: Clip, w: int, h: int, path: str) -> None:
    render_title(c, w, h).save(path, "PNG")


# ---------------------------------------------------------------------------
# Frames for the still preview and the clip thumbnails
# ---------------------------------------------------------------------------
class Frames:
    def __init__(self, size: int = 240) -> None:
        self.cache: OrderedDict = OrderedDict()
        self.size = size

    def get(self, path: str, t: float, width: int = PREVIEW_W, fps: int = 30) -> QImage:
        key = (path, round(t * fps), width)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        img = QImage()
        img.loadFromData(T.frame_png(path, t, width))
        self.cache[key] = img
        while len(self.cache) > self.size:
            self.cache.popitem(last=False)
        return img


FRAMES = Frames()
_stills: dict[str, QImage] = {}


def still(path: str) -> QImage:
    if path not in _stills:
        img = QImage(path)
        if img.isNull():
            img = FRAMES.get(path, 0)
        _stills[path] = img
    return _stills[path]


def compose(prj: Project, t: float, w: int, h: int) -> QImage:
    """The picture at timeline time t (what the export will show), at w × h."""
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor("black"))
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    for c in prj.at(t, visual=True):
        op = c.fade_factor(t)
        if op <= 0:
            continue
        if c.kind == "title":
            src = render_title(c, w, h)
        elif c.kind == "image":
            src = still(c.path)
        else:
            src = FRAMES.get(c.path, c.inp + (t - c.start), max(64, min(w, PREVIEW_W)), prj.fps)
        if src.isNull():
            continue
        s = min(w / src.width(), h / src.height())
        r = QRectF((w - src.width() * s) / 2, (h - src.height() * s) / 2, src.width() * s, src.height() * s)
        p.setOpacity(op)
        p.drawImage(r, src)
    p.end()
    return img


# ---------------------------------------------------------------------------
# Timeline
# ---------------------------------------------------------------------------
def row_y(track: str) -> float:
    return RULER + ROWS.index(track) * ROW


class ClipItem(QGraphicsRectItem):
    EDGE = 7

    def __init__(self, tl: "Timeline", clip: Clip) -> None:
        super().__init__()
        self.tl, self.clip = tl, clip
        self.setFlags(QGraphicsItem.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.drag = None
        self.sync()

    def sync(self) -> None:
        pps = self.tl.pps
        self.setRect(QRectF(0, 0, max(4.0, self.clip.length * pps), ROW - 8))
        self.setPos(self.clip.start * pps, row_y(self.clip.track) + 4)
        self.setZValue(1)

    def paint(self, p: QPainter, opt, widget=None) -> None:
        c, r = self.clip, self.rect()
        base = QColor(KIND_COLOURS.get(c.kind, "#666"))
        if c.muted and c.kind == "audio":
            base = base.darker(160)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#ffffff") if self.isSelected() else base.darker(150), 2 if self.isSelected() else 1))
        p.setBrush(base)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        x = 4.0
        if c.kind in ("video", "image") and r.width() > 60:
            th = self.tl.thumb(c)
            if th is not None and not th.isNull():
                tr = QRectF(3, 3, (r.height() - 6) * th.width() / max(1, th.height()), r.height() - 6)
                p.drawImage(tr, th)
                x = tr.right() + 4
        if c.kind == "audio" or (c.kind == "video" and c.has_audio):
            p.setPen(QPen(QColor(255, 255, 255, 70), 1))
            mid = r.height() * 0.72
            p.drawLine(QPointF(x, mid), QPointF(r.width() - 3, mid))
        # fades as shaded triangles
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 90))
        pps = self.tl.pps
        if c.fade_in > 0:
            p.drawPolygon([QPointF(0, 0), QPointF(c.fade_in * pps, 0), QPointF(0, r.height())])
        if c.fade_out > 0:
            p.drawPolygon([QPointF(r.width(), 0), QPointF(r.width() - c.fade_out * pps, 0),
                           QPointF(r.width(), r.height())])
        p.setPen(QColor("white"))
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        label = (c.text.split("\n")[0] if c.kind == "title" else c.name) or c.kind
        if c.muted:
            label = "🔇 " + label
        p.drawText(QRectF(x, 2, max(0.0, r.width() - x - 4), 16), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(label, Qt.ElideRight, int(max(0.0, r.width() - x - 4))))

    def _edge(self, x: float) -> str | None:
        if x <= self.EDGE:
            return "left"
        if x >= self.rect().width() - self.EDGE:
            return "right"
        return None

    def hoverMoveEvent(self, e) -> None:
        self.setCursor(Qt.SizeHorCursor if self._edge(e.pos().x()) else Qt.OpenHandCursor)

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return super().mousePressEvent(e)
        if not (e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)) and not self.isSelected():
            self.scene().clearSelection()
        self.setSelected(True)
        self.tl.win.snapshot()
        c = self.clip
        self.drag = {"edge": self._edge(e.pos().x()), "x0": e.scenePos().x(), "start": c.start, "end": c.end, "track": c.track,
                     "moved": False}
        e.accept()

    def mouseMoveEvent(self, e) -> None:
        d = self.drag
        if not d:
            return
        pps, c = self.tl.pps, self.clip
        dt = (e.scenePos().x() - d["x0"]) / pps
        if abs(e.scenePos().x() - d["x0"]) > 2:
            d["moved"] = True
        if d["edge"]:
            edge_t = (d["start"] if d["edge"] == "left" else d["end"]) + dt
            self.tl.win.prj.trim(c, d["edge"], self.tl.snap(edge_t, c))
        else:
            new = max(0.0, d["start"] + dt)
            snapped = self.tl.snap(new, c)
            if snapped == new:
                snapped = self.tl.snap(new + c.length, c) - c.length
            c.start = max(0.0, snapped)
            row = self.tl.row_at(e.scenePos().y())
            if row and ((row in VIDEO_TRACKS) == c.visual):
                c.track = row
        self.sync()
        self.tl.win.status(f"{c.name or c.kind}: {fmt_time(c.start)} – {fmt_time(c.end)}")

    def mouseReleaseEvent(self, e) -> None:
        d, self.drag = self.drag, None
        if not d:
            return
        if not d["moved"]:
            self.tl.win.discard_snapshot()
            self.tl.win.selection_changed()
            return
        self.tl.win.prj.settle(self.clip)
        self.tl.win.changed()


class TrackHeader(QWidget):
    """Track names beside the timeline."""

    def __init__(self, tl: "Timeline") -> None:
        super().__init__()
        self.tl = tl
        self.setFixedWidth(40)

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#1b1b1b"))
        top = self.mapFromGlobal(self.tl.viewport().mapToGlobal(self.tl.mapFromScene(QPointF(0, 0)))).y()
        f = p.font()
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        for k, tr in enumerate(ROWS):
            r = QRectF(0, top + RULER + k * ROW, self.width(), ROW)
            p.fillRect(r.adjusted(0, 1, 0, -1), QColor("#333" if tr.startswith("V") else "#2d3a34"))
            p.setPen(QColor("#ddd"))
            p.drawText(r, Qt.AlignCenter, tr)


class Timeline(QGraphicsView):
    def __init__(self, win: "CutWindow") -> None:
        super().__init__()
        self.sc = QGraphicsScene(self)
        self.setScene(self.sc)
        self.win = win
        self.pps = 60.0
        self.clip_items: dict[str, ClipItem] = {}
        self._dead: list[ClipItem] = []
        self._thumbs: dict[str, QImage] = {}
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setBackgroundBrush(QColor("#242424"))
        self.setAcceptDrops(True)
        self.setMinimumHeight(RULER + ROW * len(ROWS) + 24)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.sc.selectionChanged.connect(win.selection_changed)
        self.seeking = False

    # ---- model -> items ----------------------------------------------------
    def rebuild(self) -> None:
        """Bring the clip items in line with the project (items are reused, so one being dragged survives)."""
        self.sc.blockSignals(True)
        ids = {c.id for c in self.win.prj.clips}
        for cid in [k for k in self.clip_items if k not in ids]:
            it = self.clip_items.pop(cid)
            it.setSelected(False)
            it.hide()
            self._dead.append(it)          # removed later, never from inside its own mouse event
        for c in self.win.prj.clips:
            it = self.clip_items.get(c.id)
            if it is None:
                it = ClipItem(self, c)
                self.sc.addItem(it)
                self.clip_items[c.id] = it
            it.clip = c
            it.sync()
            it.update()
        self.sc.blockSignals(False)
        if self._dead:
            QTimer.singleShot(0, self._reap)
        self._size()
        self.viewport().update()

    def _reap(self) -> None:
        for it in self._dead:
            if it.scene() is not None:
                self.sc.removeItem(it)
        self._dead = []

    def _size(self) -> None:
        w = max(self.win.prj.duration + 30, 120) * self.pps
        self.sc.setSceneRect(0, 0, w, RULER + ROW * len(ROWS))

    def thumb(self, c: Clip) -> QImage | None:
        if c.path not in self._thumbs:
            self._thumbs[c.path] = still(c.path) if c.kind == "image" else FRAMES.get(c.path, min(1.0, c.inp), 160)
        return self._thumbs[c.path]

    def selected_clips(self) -> list[Clip]:
        return [it.clip for it in self.clip_items.values() if it.isSelected()]

    def select(self, clips: list[Clip]) -> None:
        self.sc.clearSelection()
        for c in clips:
            if c.id in self.clip_items:
                self.clip_items[c.id].setSelected(True)

    def set_zoom(self, pps: float) -> None:
        self.pps = max(4.0, min(600.0, pps))
        for it in self.clip_items.values():
            it.sync()
        self._size()
        self.viewport().update()

    def row_at(self, y: float) -> str | None:
        k = int((y - RULER) // ROW)
        return ROWS[k] if 0 <= k < len(ROWS) and y >= RULER else None

    def snap(self, t: float, me: Clip | None = None) -> float:
        tol = 8 / self.pps
        cands = [self.win.playhead, 0.0]
        for c in self.win.prj.clips:
            if c is not me:
                cands += [c.start, c.end]
        best = min(cands, key=lambda x: abs(x - t))
        return best if abs(best - t) <= tol else t

    # ---- drawing -----------------------------------------------------------
    def drawBackground(self, p: QPainter, rect: QRectF) -> None:
        super().drawBackground(p, rect)
        for k, tr in enumerate(ROWS):
            y = RULER + k * ROW
            p.fillRect(QRectF(rect.left(), y, rect.width(), ROW), QColor("#2b2b2b" if k % 2 else "#303030"))
            if tr == "A1":
                p.setPen(QPen(QColor("#555"), 2))
                p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))

    def drawForeground(self, p: QPainter, rect: QRectF) -> None:
        # ruler
        p.fillRect(QRectF(rect.left(), 0, rect.width(), RULER), QColor("#1b1b1b"))
        step = next(s for s in (0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600) if s * self.pps >= 70)
        t = max(0.0, (rect.left() / self.pps) // step * step)
        p.setPen(QColor("#9a9a9a"))
        f = p.font()
        f.setPixelSize(10)
        p.setFont(f)
        while t * self.pps <= rect.right():
            x = t * self.pps
            p.drawLine(QPointF(x, RULER - 8), QPointF(x, RULER))
            p.drawText(QPointF(x + 3, 12), fmt_time(t, self.win.prj.fps).rsplit(".", 1)[0])
            for k in range(1, 5):
                xx = x + k * step * self.pps / 5
                p.drawLine(QPointF(xx, RULER - 4), QPointF(xx, RULER))
            t += step
        # playhead
        x = self.win.playhead * self.pps
        p.setPen(QPen(QColor("#ff5a36"), 2))
        p.drawLine(QPointF(x, 0), QPointF(x, RULER + ROW * len(ROWS)))
        p.setBrush(QColor("#ff5a36"))
        p.drawPolygon([QPointF(x - 6, 0), QPointF(x + 6, 0), QPointF(x, 9)])

    # ---- mouse -------------------------------------------------------------
    def mousePressEvent(self, e) -> None:
        sp = self.mapToScene(e.position().toPoint())
        if e.button() == Qt.LeftButton and sp.y() < RULER:
            self.seeking = True
            self.win.seek(sp.x() / self.pps)
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self.seeking:
            self.win.seek(max(0.0, self.mapToScene(e.position().toPoint()).x() / self.pps))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if self.seeking:
            self.seeking = False
            return
        super().mouseReleaseEvent(e)

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.pps * (1.25 if e.angleDelta().y() > 0 else 0.8))
        else:
            super().wheelEvent(e)

    # ---- dropping media ----------------------------------------------------
    def dragEnterEvent(self, e) -> None:
        e.acceptProposedAction() if (e.mimeData().hasUrls() or e.source() is self.win.bin) else e.ignore()

    def dragMoveEvent(self, e) -> None:
        e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        sp = self.mapToScene(e.position().toPoint())
        t = max(0.0, sp.x() / self.pps)
        row = self.row_at(sp.y())
        if e.source() is self.win.bin:
            paths = [i.data(Qt.UserRole) for i in self.win.bin.selectedItems()]
        else:
            paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self.win.add_media_to_timeline(paths, t, row)
        e.acceptProposedAction()


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------
class Preview(QLabel):
    def __init__(self) -> None:
        super().__init__()
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(320, 180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setStyleSheet("background:#111;")
        self.img = QImage()

    def show_image(self, img: QImage) -> None:
        self.img = img
        self._fit()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def _fit(self) -> None:
        if self.img.isNull():
            self.clear()
            return
        self.setPixmap(QPixmap.fromImage(self.img).scaled(self.size() - QSize(4, 4), Qt.KeepAspectRatio,
                                                          Qt.SmoothTransformation))


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------
class SettingsDialog(QDialog):
    def __init__(self, parent, prj: Project) -> None:
        super().__init__(parent)
        self.setWindowTitle("Project settings")
        f = QFormLayout(self)
        self.size = QComboBox()
        for name, (w, h) in T.PRESETS.items():
            self.size.addItem(name, (w, h))
        cur = (prj.width, prj.height)
        idx = next((i for i in range(self.size.count()) if self.size.itemData(i) == cur), -1)
        if idx < 0:
            self.size.addItem(f"Custom ({prj.width} × {prj.height})", cur)
            idx = self.size.count() - 1
        self.size.setCurrentIndex(idx)
        self.fps = QComboBox()
        for v in (24, 25, 30, 50, 60):
            self.fps.addItem(f"{v} frames a second", v)
        self.fps.setCurrentIndex(max(0, self.fps.findData(prj.fps)))
        f.addRow("Picture size:", self.size)
        f.addRow("Frame rate:", self.fps)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def values(self) -> tuple[int, int, int]:
        w, h = self.size.currentData()
        return w, h, self.fps.currentData()


class ExportDialog(QDialog):
    def __init__(self, parent, prj: Project, start: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export video")
        f = QFormLayout(self)
        self.fmt = QComboBox()
        self.fmt.addItems(list(T.EXPORT_FORMATS))
        self.res = QComboBox()
        self.res.addItem(f"Project size ({prj.width} × {prj.height})", 1.0)
        self.res.addItem(f"Half size ({prj.width // 2} × {prj.height // 2})", 0.5)
        if prj.height > 720:
            self.res.addItem(f"720p ({round(prj.width * 720 / prj.height)} × 720)", 720 / prj.height)
        self.quality = QComboBox()
        self.quality.addItems(list(T.QUALITY))
        self.quality.setCurrentText("Good")
        self.path = QLineEdit(start)
        browse = QToolButton()
        browse.setText("…")
        browse.clicked.connect(self._browse)
        self.fmt.currentIndexChanged.connect(self._ext)
        f.addRow("Format:", self.fmt)
        f.addRow("Size:", self.res)
        f.addRow("Quality:", self.quality)
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.path)
        h.addWidget(browse)
        f.addRow("Save to:", row)
        f.addRow(QLabel(f"Length: {fmt_time(prj.duration, prj.fps)}"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Export")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _ext(self) -> None:
        ext = T.EXPORT_FORMATS[self.fmt.currentText()][0]
        p = Path(self.path.text())
        self.path.setText(str(p.with_suffix(ext)))

    def _browse(self) -> None:
        ext = T.EXPORT_FORMATS[self.fmt.currentText()][0]
        path, _ = QFileDialog.getSaveFileName(self, "Export video", self.path.text(), f"Video (*{ext})")
        if path:
            self.path.setText(path)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class CutWindow(QMainWindow):
    count = 0

    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        CutWindow.count += 1
        self.untitled = f"Video-{CutWindow.count}"
        self.prj = Project()
        self.path: Path | None = None
        self.modified = False
        self.undo_stack: list[str] = []
        self.redo_stack: list[str] = []
        self.playhead = 0.0
        self.proc: QProcess | None = None
        self.proxy: str | None = None
        self.proxy_key: str | None = None
        self.play_after_proxy = False
        self.tmp = tempfile.TemporaryDirectory(prefix="future-cut-")
        self._build_ui()
        self._menus()
        self._style()
        self.resize(1500, 920)
        if path:
            self.open_path(Path(path))
        self.refresh()

    # ---- ui ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.preview = Preview()
        self.time_lab = QLabel("0:00:00.00")
        self.time_lab.setStyleSheet("font: 15px monospace; color:#eee;")
        self.play_btn = QPushButton("▶")
        self.play_btn.setToolTip("Play / pause (Space)")
        self.play_btn.clicked.connect(self.toggle_play)
        btns = []
        for text, tip, fn in (("⏮", "Go to start (Home)", lambda: self.seek(0)),
                              ("◀|", "Back one frame (Left)", lambda: self.seek(self.playhead - 1 / self.prj.fps)),
                              ("|▶", "Forward one frame (Right)", lambda: self.seek(self.playhead + 1 / self.prj.fps)),
                              ("⏭", "Go to end (End)", lambda: self.seek(self.prj.duration))):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            btns.append(b)
        bar = QHBoxLayout()
        bar.addWidget(btns[0])
        bar.addWidget(btns[1])
        bar.addWidget(self.play_btn)
        bar.addWidget(btns[2])
        bar.addWidget(btns[3])
        bar.addStretch()
        bar.addWidget(self.time_lab)
        top = QWidget()
        v = QVBoxLayout(top)
        v.setContentsMargins(6, 6, 6, 0)
        v.addWidget(self.preview, 1)
        v.addLayout(bar)
        self.tl = Timeline(self)
        zoom_row = QHBoxLayout()
        for text, tip, fn in (("✂ Split", "Split at the playhead (S)", self.split),
                              ("🗑 Delete", "Delete (Del); Shift+Del closes the gap", lambda: self.delete()),
                              ("T Title", "Add a title at the playhead (T)", self.add_title)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            zoom_row.addWidget(b)
        zoom_row.addStretch()
        zoom_row.addWidget(QLabel("Zoom"))
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(4, 400)
        self.zoom.setValue(60)
        self.zoom.setFixedWidth(180)
        self.zoom.valueChanged.connect(lambda v: self.tl.set_zoom(v))
        zoom_row.addWidget(self.zoom)
        bottom = QWidget()
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(6, 0, 6, 6)
        bv.addLayout(zoom_row)
        tl_row = QHBoxLayout()
        tl_row.setSpacing(0)
        self.track_header = TrackHeader(self.tl)
        tl_row.addWidget(self.track_header)
        tl_row.addWidget(self.tl)
        self.tl.verticalScrollBar().valueChanged.connect(lambda _: self.track_header.update())
        bv.addLayout(tl_row)
        central = QWidget()
        cv = QVBoxLayout(central)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.addWidget(top, 3)
        cv.addWidget(bottom, 2)
        self.setCentralWidget(central)
        # media bin
        self.bin = QListWidget()
        self.bin.setViewMode(QListWidget.IconMode)
        self.bin.setIconSize(QSize(120, 68))
        self.bin.setGridSize(QSize(140, 118))
        self.bin.setResizeMode(QListWidget.Adjust)
        self.bin.setMovement(QListWidget.Static)
        self.bin.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.bin.setDragEnabled(True)
        self.bin.setAcceptDrops(True)
        self.bin.setWordWrap(True)
        self.bin.itemDoubleClicked.connect(lambda it: self.add_media_to_timeline([it.data(Qt.UserRole)]))
        self.bin.dragEnterEvent = self._bin_drag
        self.bin.dragMoveEvent = self._bin_drag
        self.bin.dropEvent = self._bin_drop
        imp = QPushButton("＋ Import media…")
        imp.clicked.connect(self.import_media)
        add = QPushButton("Add to timeline")
        add.clicked.connect(lambda: self.add_media_to_timeline([i.data(Qt.UserRole) for i in self.bin.selectedItems()]))
        bw = QWidget()
        bl = QVBoxLayout(bw)
        bl.setContentsMargins(4, 4, 4, 4)
        bl.addWidget(imp)
        bl.addWidget(self.bin, 1)
        bl.addWidget(add)
        dock = QDockWidget("Media", self)
        dock.setWidget(bw)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        # inspector
        self.insp = QWidget()
        f = QFormLayout(self.insp)
        self.i_name = QLineEdit()
        self.i_start = QDoubleSpinBox()
        self.i_len = QDoubleSpinBox()
        self.i_in = QDoubleSpinBox()
        self.i_fin = QDoubleSpinBox()
        self.i_fout = QDoubleSpinBox()
        for sb in (self.i_start, self.i_len, self.i_in, self.i_fin, self.i_fout):
            sb.setRange(0, 36000)
            sb.setDecimals(2)
            sb.setSingleStep(0.1)
            sb.setSuffix(" s")
        self.i_vol = QSlider(Qt.Horizontal)
        self.i_vol.setRange(0, 200)
        self.i_vol_lab = QLabel("100 %")
        self.i_mute = QCheckBox("Mute")
        self.i_text = QPlainTextEdit()
        self.i_text.setFixedHeight(70)
        self.i_size = QSpinBox()
        self.i_size.setRange(8, 600)
        self.i_size.setSuffix(" px")
        self.i_colour = QToolButton()
        self.i_colour.setFixedSize(50, 22)
        self.i_pos = QComboBox()
        self.i_pos.addItem("Centre", "center")
        self.i_pos.addItem("Lower third", "lower")
        self.i_pos.addItem("Top", "top")
        self.i_box = QCheckBox("Dark band behind")
        self.i_info = QLabel()
        self.i_info.setWordWrap(True)
        self.rows = {}
        for key, label, w in (("name", "Name:", self.i_name), ("start", "Starts at:", self.i_start),
                              ("len", "Length:", self.i_len), ("in", "Source from:", self.i_in),
                              ("fin", "Fade in:", self.i_fin), ("fout", "Fade out:", self.i_fout),
                              ("vol", "Volume:", _row(self.i_vol, self.i_vol_lab)), ("mute", "", self.i_mute),
                              ("text", "Title text:", self.i_text), ("size", "Text size:", self.i_size),
                              ("colour", "Text colour:", self.i_colour), ("pos", "Position:", self.i_pos),
                              ("box", "", self.i_box)):
            f.addRow(label, w)
            self.rows[key] = w
        f.addRow(self.i_info)
        self.i_none = QLabel("Select a clip on the timeline to change it.")
        self.i_none.setWordWrap(True)
        f.addRow(self.i_none)
        self.i_name.editingFinished.connect(lambda: self.set_clip(name=self.i_name.text()))
        self.i_start.editingFinished.connect(lambda: self.set_clip(start=self.i_start.value()))
        self.i_len.editingFinished.connect(lambda: self.set_clip(length=self.i_len.value()))
        self.i_in.editingFinished.connect(lambda: self.set_clip(inp=self.i_in.value()))
        self.i_fin.editingFinished.connect(lambda: self.set_clip(fade_in=self.i_fin.value()))
        self.i_fout.editingFinished.connect(lambda: self.set_clip(fade_out=self.i_fout.value()))
        self.i_vol.valueChanged.connect(lambda v: self.i_vol_lab.setText(f"{v} %"))
        self.i_vol.sliderReleased.connect(lambda: self.set_clip(volume=self.i_vol.value() / 100))
        self.i_mute.toggled.connect(lambda on: self.set_clip(muted=on))
        self.i_text.textChanged.connect(self._text_edited)
        self.i_size.editingFinished.connect(lambda: self.set_clip(font_size=self.i_size.value()))
        self.i_colour.clicked.connect(self._pick_text_colour)
        self.i_pos.activated.connect(lambda _: self.set_clip(position=self.i_pos.currentData()))
        self.i_box.toggled.connect(lambda on: self.set_clip(box=on))
        self._text_timer = QTimer(self)
        self._text_timer.setSingleShot(True)
        self._text_timer.setInterval(400)
        self._text_timer.timeout.connect(lambda: self.set_clip(text=self.i_text.toPlainText()))
        idock = QDockWidget("Clip", self)
        idock.setWidget(self.insp)
        self.addDockWidget(Qt.RightDockWidgetArea, idock)
        self.statusBar()
        # playback
        self.player = None
        if HAVE_MM:
            self.player = QMediaPlayer(self)
            self.audio = QAudioOutput(self)
            self.player.setAudioOutput(self.audio)
            self.sink = QVideoSink(self)
            self.player.setVideoSink(self.sink)
            self.sink.videoFrameChanged.connect(self._video_frame)
            self.player.positionChanged.connect(self._player_pos)
            self.player.playbackStateChanged.connect(self._play_state)
        self.still_timer = QTimer(self)
        self.still_timer.setSingleShot(True)
        self.still_timer.setInterval(30)
        self.still_timer.timeout.connect(self._show_still)

    def _menus(self) -> None:
        mb = self.menuBar()

        def add(menu, text, fn, key=None):
            a = QAction(text, self)
            a.triggered.connect(fn)
            if key:
                a.setShortcut(QKeySequence(key))
            menu.addAction(a)
            return a
        m = mb.addMenu("&File")
        add(m, "&New project", self.new, QKeySequence.New)
        add(m, "&Open project…", self.open, QKeySequence.Open)
        add(m, "&Save", self.save, QKeySequence.Save)
        add(m, "Save &As…", self.save_as, QKeySequence.SaveAs)
        m.addSeparator()
        add(m, "&Import media…", self.import_media, "Ctrl+I")
        add(m, "&Export video…", self.export_dialog, "Ctrl+E")
        m.addSeparator()
        add(m, "Project &settings…", self.settings)
        add(m, "&Quit", self.close, QKeySequence.Quit)
        m = mb.addMenu("&Edit")
        add(m, "&Undo", self.undo, QKeySequence.Undo)
        add(m, "&Redo", self.redo, QKeySequence.Redo)
        m.addSeparator()
        add(m, "&Split at playhead", self.split, "S")
        add(m, "&Delete", lambda: self.delete(), QKeySequence.Delete)
        add(m, "Delete and close &gap", lambda: self.delete(ripple=True), "Shift+Del")
        add(m, "D&uplicate", self.duplicate, "Ctrl+D")
        add(m, "Select &all", lambda: self.tl.select(self.prj.clips), QKeySequence.SelectAll)
        m = mb.addMenu("&Clip")
        add(m, "Add &title", self.add_title, "T")
        add(m, "Fade &in (1 s)", lambda: self.set_clip(fade_in=1.0))
        add(m, "Fade &out (1 s)", lambda: self.set_clip(fade_out=1.0))
        add(m, "&Mute / unmute", lambda: self.set_clip(muted=not all(c.muted for c in self.tl.selected_clips())), "M")
        m = mb.addMenu("&View")
        add(m, "Zoom timeline &in", lambda: self.zoom.setValue(int(self.tl.pps * 1.5)), "=")
        add(m, "Zoom timeline &out", lambda: self.zoom.setValue(int(self.tl.pps / 1.5)), "-")
        add(m, "&Fit timeline", self.fit_timeline, "Shift+Z")
        play = QAction("Play / pause", self)
        play.setShortcut(QKeySequence(Qt.Key_Space))
        play.triggered.connect(self.toggle_play)
        self.addAction(play)
        for key, fn in ((Qt.Key_Left, lambda: self.seek(self.playhead - 1 / self.prj.fps)),
                        (Qt.Key_Right, lambda: self.seek(self.playhead + 1 / self.prj.fps)),
                        (Qt.Key_Home, lambda: self.seek(0)), (Qt.Key_End, lambda: self.seek(self.prj.duration))):
            a = QAction(self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(fn)
            self.addAction(a)

    def _style(self) -> None:
        self.setStyleSheet("""
            QMainWindow, QDockWidget, QWidget { background:#2b2b2b; color:#e6e6e6; }
            QMenuBar, QMenu { background:#232323; color:#e6e6e6; }
            QMenu::item:selected, QMenuBar::item:selected { background:#f26b3a; }
            QPushButton, QToolButton { background:#3a3a3a; border:1px solid #4a4a4a; padding:4px 10px; border-radius:3px; }
            QPushButton:hover, QToolButton:hover { background:#474747; }
            QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget {
                background:#1f1f1f; border:1px solid #444; selection-background-color:#f26b3a; }
            QDockWidget::title { background:#232323; padding:4px; }
            QStatusBar { background:#232323; }
        """)

    # ---- status, title ---------------------------------------------------------
    def status(self, text: str, ms: int = 3000) -> None:
        self.statusBar().showMessage(text, ms)

    def _title(self) -> None:
        name = self.path.name if self.path else self.untitled
        self.setWindowTitle(f"{'• ' if self.modified else ''}{name} — {APP}")

    def refresh(self) -> None:
        self.tl.rebuild()
        self.selection_changed()
        self._title()
        self.seek(self.playhead)

    # ---- undo ------------------------------------------------------------------
    def _state(self) -> str:
        return json.dumps(self.prj.to_dict())

    def snapshot(self) -> None:
        self.undo_stack.append(self._state())
        del self.undo_stack[:-100]
        self.redo_stack.clear()

    def discard_snapshot(self) -> None:
        if self.undo_stack:
            self.undo_stack.pop()

    def changed(self) -> None:
        self.modified = True
        self.proxy_key = None
        self.refresh()

    def _restore(self, state: str) -> None:
        sel = [c.id for c in self.tl.selected_clips()]
        self.prj = Project.from_dict(json.loads(state))
        self.modified = True
        self.proxy_key = None
        self.refresh()
        self.tl.select([c for c in self.prj.clips if c.id in sel])

    def undo(self) -> None:
        if self.undo_stack:
            self.redo_stack.append(self._state())
            self._restore(self.undo_stack.pop())

    def redo(self) -> None:
        if self.redo_stack:
            self.undo_stack.append(self._state())
            self._restore(self.redo_stack.pop())

    # ---- media -------------------------------------------------------------------
    def _bin_drag(self, e) -> None:
        e.acceptProposedAction() if e.mimeData().hasUrls() else e.ignore()

    def _bin_drop(self, e) -> None:
        self.add_media([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
        e.acceptProposedAction()

    def import_media(self) -> None:
        exts = " ".join(f"*{x}" for x in sorted(T.IMAGE_EXT | T.AUDIO_EXT |
                                                {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".mpg", ".mpeg",
                                                 ".wmv", ".flv", ".3gp", ".ts", ".mts", ".gif"}))
        paths, _ = QFileDialog.getOpenFileNames(self, "Import media", str(Path.home() / "Videos"),
                                                f"Video, sound and pictures ({exts});;All files (*)")
        self.add_media(paths)

    def add_media(self, paths: list[str]) -> list[T.MediaInfo]:
        infos, bad = [], []
        for p in paths:
            try:
                info = T.probe(p)
            except CutError as exc:
                bad.append(str(exc))
                continue
            infos.append(info)
            if info.path not in self.prj.media:
                self.prj.media.append(info.path)
                self.modified = True
        self._fill_bin()
        self._title()
        if bad:
            QMessageBox.warning(self, APP, "Some files could not be added:\n\n" + "\n".join(bad[:10]))
        return infos

    def _fill_bin(self) -> None:
        self.bin.clear()
        for p in self.prj.media:
            it = QListWidgetItem(Path(p).name)
            it.setData(Qt.UserRole, p)
            it.setToolTip(p)
            try:
                info = T.probe(p)
            except CutError:
                it.setText("⚠ " + Path(p).name)
                self.bin.addItem(it)
                continue
            if info.kind == "audio":
                pm = QPixmap(120, 68)
                pm.fill(QColor(KIND_COLOURS["audio"]))
                q = QPainter(pm)
                q.setPen(QColor("white"))
                f = q.font()
                f.setPixelSize(28)
                q.setFont(f)
                q.drawText(pm.rect(), Qt.AlignCenter, "♪")
                q.end()
            else:
                img = still(p) if info.kind == "image" else FRAMES.get(p, min(1.0, info.duration / 3), 160)
                pm = QPixmap.fromImage(img).scaled(120, 68, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            it.setIcon(QIcon(pm))
            if info.kind != "image":
                it.setText(f"{Path(p).name}\n{fmt_time(info.duration).rsplit('.', 1)[0]}")
            self.bin.addItem(it)

    def add_media_to_timeline(self, paths: list[str], at: float | None = None, row: str | None = None) -> list[Clip]:
        infos = [i for i in self.add_media([p for p in paths if p]) if i]
        if not infos:
            return []
        self.snapshot()
        added = []
        for info in infos:
            visual = info.kind != "audio"
            track = row if row and ((row in VIDEO_TRACKS) == visual) else ("V1" if visual else "A1")
            start = at if at is not None else self.prj.track_end(track)
            c = self.prj.add(T.clip_from_media(info, track, start))
            at = c.end if at is not None else None
            added.append(c)
        self.changed()
        self.tl.select(added)
        return added

    def add_title(self) -> None:
        self.snapshot()
        track = next((t for t in ("V2", "V3", "V1") if not any(c.track == t and c.start <= self.playhead < c.end
                                                                for c in self.prj.clips)), "V3")
        c = self.prj.add(T.title_clip(track, self.playhead))
        self.changed()
        self.tl.select([c])
        self.i_text.setFocus()
        self.i_text.selectAll()

    # ---- editing -----------------------------------------------------------------
    def split(self) -> None:
        targets = self.tl.selected_clips() or [c for c in self.prj.clips if c.start < self.playhead < c.end]
        targets = [c for c in targets if c.start < self.playhead < c.end]
        if not targets:
            self.status("Put the playhead over a clip to split it")
            return
        self.snapshot()
        rights = [r for r in (self.prj.split(c, self.playhead) for c in targets) if r]
        self.changed()
        self.tl.select(rights)

    def delete(self, ripple: bool = False) -> None:
        sel = self.tl.selected_clips()
        if not sel:
            return
        self.snapshot()
        for c in sorted(sel, key=lambda c: -c.start):
            self.prj.remove(c, ripple)
        self.changed()

    def duplicate(self) -> None:
        sel = self.tl.selected_clips()
        if not sel:
            return
        self.snapshot()
        new = []
        for c in sel:
            d = Clip(**{k: v for k, v in c.__dict__.items() if k != "id"})
            d.start = self.prj.track_end(c.track)
            new.append(self.prj.add(d))
        self.changed()
        self.tl.select(new)

    def set_clip(self, **kw) -> None:
        sel = self.tl.selected_clips()
        if not sel:
            return
        self.snapshot()
        for c in sel:
            for k, v in kw.items():
                if k == "length":
                    self.prj.trim(c, "right", c.start + max(0.1, v))
                elif k == "start":
                    c.start = max(0.0, v)
                    self.prj.settle(c)
                elif k == "inp":
                    if c.kind in ("video", "audio"):
                        L = c.length
                        c.inp = max(0.0, min(v, (c.src_duration or 1e9) - 0.1))
                        c.out = min(c.inp + L, c.src_duration or 1e9)
                elif k in ("fade_in", "fade_out"):
                    setattr(c, k, max(0.0, min(v, c.length / 2)))
                elif k == "name" and len(sel) > 1:
                    continue
                else:
                    setattr(c, k, v)
        self.changed()

    def _text_edited(self) -> None:
        if not self._loading_inspector:
            self._text_timer.start()

    def _pick_text_colour(self) -> None:
        sel = self.tl.selected_clips()
        if not sel:
            return
        c = QColorDialog.getColor(QColor(sel[0].color), self, "Text colour")
        if c.isValid():
            self.set_clip(color=c.name())

    _loading_inspector = False

    def selection_changed(self) -> None:
        sel = self.tl.selected_clips()
        self._loading_inspector = True
        try:
            for w in self.rows.values():
                self.insp.layout().setRowVisible(w, False)
            self.i_none.setVisible(not sel)
            self.i_info.setText("")
            if not sel:
                return
            c = sel[0]
            show = ["name", "start", "len", "fin", "fout"]
            if c.kind in ("video", "audio"):
                show += ["in"]
            if c.kind == "audio" or (c.kind == "video" and c.has_audio):
                show += ["vol", "mute"]
            if c.kind == "title":
                show += ["text", "size", "colour", "pos", "box"]
            for k in show:
                self.insp.layout().setRowVisible(self.rows[k], True)
            self.i_name.setText(c.name)
            self.i_name.setEnabled(len(sel) == 1)
            self.i_start.setValue(c.start)
            self.i_len.setValue(c.length)
            self.i_in.setValue(c.inp)
            self.i_fin.setValue(c.fade_in)
            self.i_fout.setValue(c.fade_out)
            self.i_vol.setValue(round(c.volume * 100))
            self.i_mute.blockSignals(True)
            self.i_mute.setChecked(c.muted)
            self.i_mute.blockSignals(False)
            if self.i_text.toPlainText() != c.text:
                self.i_text.setPlainText(c.text)
            self.i_size.setValue(c.font_size)
            self.i_colour.setStyleSheet(f"background:{c.color};border:1px solid #888;")
            self.i_pos.setCurrentIndex(max(0, self.i_pos.findData(c.position)))
            self.i_box.blockSignals(True)
            self.i_box.setChecked(c.box)
            self.i_box.blockSignals(False)
            kind = {"video": "Video", "image": "Picture", "audio": "Sound", "title": "Title"}[c.kind]
            info = f"{kind} on {c.track}"
            if c.path:
                info += f"\n{Path(c.path).name}"
            if len(sel) > 1:
                info += f"\n{len(sel)} clips selected"
            self.i_info.setText(info)
        finally:
            self._loading_inspector = False

    def fit_timeline(self) -> None:
        w = self.tl.viewport().width() - 40
        self.zoom.setValue(int(max(4, min(400, w / max(self.prj.duration, 5)))))

    # ---- playback ----------------------------------------------------------------
    def seek(self, t: float) -> None:
        self.playhead = max(0.0, min(t, max(self.prj.duration, 0.0)))
        self.time_lab.setText(f"{fmt_time(self.playhead, self.prj.fps)} / {fmt_time(self.prj.duration, self.prj.fps)}")
        self.tl.viewport().update()
        if self.player is not None and self.player.playbackState() == QMediaPlayer.PlayingState:
            if not self.tl.seeking:
                return
            self.player.pause()
        self.still_timer.start()

    def preview_size(self) -> tuple[int, int]:
        w = PREVIEW_W
        h = max(2, round(w * self.prj.height / self.prj.width / 2) * 2)
        return w, h

    def _show_still(self) -> None:
        w, h = self.preview_size()
        self.preview.show_image(compose(self.prj, self.playhead, w, h))

    def toggle_play(self) -> None:
        if self.player is None:
            self.status("Playback needs Qt Multimedia")
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
            return
        if not self.prj.clips:
            return
        if self.playhead >= self.prj.duration - 0.05:
            self.playhead = 0.0
        key = self._state()
        if self.proxy_key != key or not self.proxy:
            self.play_after_proxy = True
            self.make_proxy(key)
            return
        self._start_player()

    def _start_player(self) -> None:
        self.player.setPosition(int(self.playhead * 1000))
        self.player.play()

    def make_proxy(self, key: str) -> None:
        if self.proc is not None:
            return
        out = str(Path(self.tmp.name) / f"preview-{len(key) % 997}-{abs(hash(key)) % 10 ** 8}.mp4")
        w, _ = self.preview_size()
        try:
            args = T.build_command(self.prj, out, title_png=title_png, scale=w / self.prj.width, fast=True,
                                   workdir=self.tmp.name)
        except CutError as exc:
            QMessageBox.warning(self, APP, str(exc))
            return
        self._run(args, "Preparing the preview…", lambda ok: self._proxy_done(ok, out, key))

    def _proxy_done(self, ok: bool, out: str, key: str) -> None:
        if not ok:
            return
        self.proxy, self.proxy_key = out, key
        self.player.setSource(QUrl.fromLocalFile(out))
        if self.play_after_proxy:
            self.play_after_proxy = False
            QTimer.singleShot(100, self._start_player)

    def _video_frame(self, frame) -> None:
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            img = frame.toImage()
            if not img.isNull():
                self.preview.show_image(img)

    def _player_pos(self, ms: int) -> None:
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.playhead = ms / 1000
            self.time_lab.setText(f"{fmt_time(self.playhead, self.prj.fps)} / "
                                  f"{fmt_time(self.prj.duration, self.prj.fps)}")
            self.tl.viewport().update()
            x = self.playhead * self.tl.pps
            vis = self.tl.mapToScene(self.tl.viewport().rect()).boundingRect()
            if x > vis.right() - 40:
                self.tl.horizontalScrollBar().setValue(int(x - 80))

    def _play_state(self, state) -> None:
        playing = state == QMediaPlayer.PlayingState
        self.play_btn.setText("⏸" if playing else "▶")
        if not playing:
            self.seek(self.playhead)

    # ---- running ffmpeg ----------------------------------------------------------
    def _run(self, args: list[str], label: str, done) -> None:
        self.proc = QProcess(self)
        dlg = QProgressDialog(label, "Cancel", 0, 1000, self)
        dlg.setWindowTitle(APP)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(300)
        D = max(self.prj.duration, 0.001)
        buf = {"out": b"", "err": b""}

        def read_out():
            buf["out"] += bytes(self.proc.readAllStandardOutput())
            *lines, buf["out"] = buf["out"].split(b"\n")
            for line in lines:
                if line.startswith(b"out_time_us="):
                    try:
                        dlg.setValue(int(min(1.0, int(line.split(b"=")[1]) / 1e6 / D) * 1000))
                    except ValueError:
                        pass

        def read_err():
            buf["err"] = (buf["err"] + bytes(self.proc.readAllStandardError()))[-6000:]

        def finished(code, _status):
            dlg.reset()
            proc, self.proc = self.proc, None
            ok = code == 0 and not dlg.wasCanceled()
            if not ok and not dlg.wasCanceled():
                tail = "\n".join(buf["err"].decode(errors="replace").strip().splitlines()[-8:])
                QMessageBox.warning(self, APP, f"ffmpeg could not finish:\n\n{tail}")
            proc.deleteLater()
            done(ok)

        self.proc.readyReadStandardOutput.connect(read_out)
        self.proc.readyReadStandardError.connect(read_err)
        self.proc.finished.connect(finished)
        dlg.canceled.connect(lambda: self.proc and self.proc.kill())
        self.proc.start(args[0], args[1:])

    def export_dialog(self) -> None:
        if not self.prj.clips:
            QMessageBox.information(self, APP, "Add some clips to the timeline first.")
            return
        missing = self.prj.missing_media()
        if missing:
            QMessageBox.warning(self, APP, "These files are missing, so the video cannot be made:\n\n" +
                                "\n".join(missing[:10]))
            return
        stem = self.path.stem if self.path else self.untitled
        d = ExportDialog(self, self.prj, str(Path.home() / "Videos" / f"{stem}.mp4"))
        if d.exec() != QDialog.Accepted:
            return
        out = d.path.text().strip()
        if not out:
            return
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        work = tempfile.mkdtemp(prefix="export-", dir=self.tmp.name)
        args = T.build_command(self.prj, out, d.fmt.currentText(), d.quality.currentText(), title_png,
                               d.res.currentData(), workdir=work)
        self._run(args, f"Exporting {Path(out).name}…",
                  lambda ok: self.status(f"Exported {out}", 8000) if ok else self.status("Export stopped"))

    # ---- files -------------------------------------------------------------------
    def new(self) -> None:
        w = CutWindow()
        w.show()
        _windows.append(w)

    def settings(self) -> None:
        d = SettingsDialog(self, self.prj)
        if d.exec() == QDialog.Accepted:
            self.snapshot()
            self.prj.width, self.prj.height, self.prj.fps = d.values()
            self.changed()

    def open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open project", str(Path.home() / "Videos"),
                                              "Future Cut project (*.mycut)")
        if not path:
            return
        if self.prj.clips or self.modified:
            w = CutWindow(path)
            w.show()
            _windows.append(w)
        else:
            self.open_path(Path(path))

    def open_path(self, p: Path) -> bool:
        try:
            self.prj = Project.load(p)
        except (CutError, OSError, TypeError, ValueError) as exc:
            QMessageBox.warning(self, APP, f"Could not open {p.name}:\n{exc}")
            return False
        self.path = p
        self.modified = False
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.playhead = 0.0
        self.proxy_key = None
        self._fill_bin()
        self.refresh()
        missing = self.prj.missing_media()
        if missing:
            QMessageBox.warning(self, APP, "Some media files could not be found (they may have been moved):\n\n" +
                                "\n".join(missing[:10]))
        return True

    def save(self) -> bool:
        return self.write(self.path) if self.path else self.save_as()

    def save_as(self) -> bool:
        start = str(self.path or Path.home() / "Videos" / (self.untitled + ".mycut"))
        path, _ = QFileDialog.getSaveFileName(self, "Save project", start, "Future Cut project (*.mycut)")
        if not path:
            return False
        p = Path(path)
        return self.write(p if p.suffix.lower() == ".mycut" else p.with_suffix(".mycut"))

    def write(self, p: Path) -> bool:
        try:
            self.prj.save(p)
        except OSError as exc:
            QMessageBox.warning(self, APP, f"Could not save {p.name}:\n{exc}")
            return False
        self.path = p
        self.modified = False
        self._title()
        self.status(f"Saved {p}")
        return True

    def closeEvent(self, e) -> None:
        if self.modified:
            r = QMessageBox.question(self, APP, f"Save changes to {self.path.name if self.path else self.untitled}?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel or (r == QMessageBox.Save and not self.save()):
                e.ignore()
                return
        if self.proc is not None:
            self.proc.kill()
            self.proc.waitForFinished(2000)
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
        e.accept()


def _row(*ws) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    for x in ws:
        h.addWidget(x)
    return w


_windows: list[CutWindow] = []


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    _look.apply(app, "#f26b3a", dark=True)
    app.setApplicationName(APP)
    app.setOrganizationName("Future OS")
    app.setDesktopFileName("future-cut")
    files = [a for a in argv[1:] if not a.startswith("-")]
    projects = [f for f in files if f.lower().endswith(".mycut")]
    media = [f for f in files if not f.lower().endswith(".mycut")]
    for f in projects or [None]:
        w = CutWindow(f)
        w.show()
        _windows.append(w)
    if media:
        _windows[-1].add_media_to_timeline(media)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
