"""Future Music's building blocks for the big-streaming-app layout: cards with a play button that appears on
hover, shelves, quick-pick tiles, coloured page headers, song rows, the Library list and pop-up notes."""
from __future__ import annotations

import colorsys
import hashlib
import json

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter, QPainterPath,
                           QPixmap, QRegion)
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QListWidget, QMenu, QPushButton, QSizePolicy, QStyle,
                               QStyledItemDelegate, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .icons import icon, pixmap
from .sources import Track, fmt_time

# colours: near-black window, dark rounded panels, white text, our sunrise orange for "on" and "playing"
BASE, MAIN, ELEV, HOVER, LINE = "#08090b", "#141518", "#1d1f23", "#272a30", "#2e3138"
TEXT, DIM, ACCENT = "#ffffff", "#a8aeb8", "#f26b3a"
MIME = "application/x-future-music-tracks"
WHERE = {"online": "YouTube", "local": "On this PC", "radio": "Radio", "archive": "Free music", "podcast": "Podcast"}


# ---------------------------------------------------------------- colours from pictures
def name_colour(text: str) -> QColor:
    """A steady, pleasant colour for something without a picture (the same name always gets the same colour)."""
    h = int(hashlib.md5((text or "?").encode()).hexdigest()[:6], 16) / 0xFFFFFF
    r, g, b = colorsys.hsv_to_rgb(h, 0.55, 0.55)
    return QColor(int(r * 255), int(g * 255), int(b * 255))


def dominant(pix: QPixmap, fallback: str = "") -> QColor:
    """The main colour of a picture, toned for a dark background. Grey or empty pictures fall back to a name colour."""
    if pix is None or pix.isNull():
        return name_colour(fallback)
    img = pix.toImage().scaled(24, 24, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    tot = [0.0, 0.0, 0.0]
    weight = 0.0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() < 200:
                continue
            h, s, v = c.hsvHueF(), c.hsvSaturationF(), c.valueF()
            w = 0.05 + s * s * (0.3 + v)            # bright, colourful pixels count most
            tot[0] += c.redF() * w
            tot[1] += c.greenF() * w
            tot[2] += c.blueF() * w
            weight += w
    if weight <= 0:
        return name_colour(fallback)
    c = QColor.fromRgbF(tot[0] / weight, tot[1] / weight, tot[2] / weight)
    h, s, v = c.hsvHueF(), c.hsvSaturationF(), c.valueF()
    if s < 0.12:
        return name_colour(fallback) if fallback else QColor("#3a3d44")
    return QColor.fromHsvF(max(0.0, h), min(0.85, max(0.4, s)), min(0.62, max(0.42, v)))


def gradient_tile(size: int, top: str, bottom: str, ic: str = "", text: str = "", radius: int = 6) -> QPixmap:
    """A square picture with a two-colour gradient and an icon or a title, for Liked songs and mixes."""
    pix = QPixmap(size * 2, size * 2)
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor(top))
    g.setColorAt(1, QColor(bottom))
    path = QPainterPath()
    path.addRoundedRect(0, 0, size, size, radius, radius)
    p.fillPath(path, g)
    if ic:
        s = int(size * 0.42)
        p.drawPixmap((size - s) // 2, (size - s) // 2, pixmap(ic, TEXT, s))
    if text:
        f = QFont()
        f.setBold(True)
        f.setPixelSize(max(9, size // 7))
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(QRect(int(size * 0.08), 0, int(size * 0.84), int(size * 0.92)), Qt.AlignLeft | Qt.AlignBottom | Qt.TextWordWrap, text)
        p.fillRect(QRectF(0, size * 0.08, size * 0.06, size * 0.22), QColor(TEXT))
    p.end()
    return pix


def liked_tile(size: int) -> QPixmap:
    return gradient_tile(size, ACCENT, "#5b2bd6", "heart-filled")


def mix_tile(size: int, n: int, colour: QColor) -> QPixmap:
    return gradient_tile(size, colour.lighter(140).name(), colour.darker(170).name(), text=f"Your Mix {n}")


def round_pix(pix: QPixmap, size: int) -> QPixmap:
    """A picture cut into a circle (for artists)."""
    out = QPixmap(size * 2, size * 2)
    out.setDevicePixelRatio(2.0)
    out.fill(Qt.transparent)
    if pix.isNull():
        return out
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    p.setClipPath(path)
    p.drawPixmap(QRect(0, 0, size, size), pix)
    p.end()
    return out


# ---------------------------------------------------------------- small widgets
class Panel(QFrame):
    """A dark panel with rounded corners (Your Library, the main view, Now playing)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("panel")

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 8, 8)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))


class Elided(QLabel):
    """A label that shortens its text with "…" to fit, instead of pushing the window wider or taller.
    With `clickable` set it acts as a link (song title opens what is playing, artist opens the artist)."""
    clicked = Signal()

    def __init__(self, text: str = "", parent=None, mode=Qt.ElideRight) -> None:
        super().__init__(parent)
        self._full = ""
        self.mode = mode
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(10)
        self.setText(text)

    def setText(self, text: str) -> None:          # noqa: N802 (Qt name)
        self._full = text or ""
        self._fit()

    def text(self) -> str:
        return self._full

    def _fit(self) -> None:
        if self.textFormat() == Qt.RichText or "<a " in self._full:
            super().setText(self._full)
            return
        w = max(10, self.width())
        super().setText(QFontMetrics(self.font()).elidedText(self._full, self.mode, w))
        self.setToolTip(self._full if super().text() != self._full else "")

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._fit()

    def set_clickable(self, on: bool) -> None:
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
        self.setProperty("click", on)

    def mouseReleaseEvent(self, e) -> None:
        if self.property("click") and e.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def enterEvent(self, e) -> None:
        if self.property("click"):
            f = self.font()
            f.setUnderline(True)
            self.setFont(f)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        f = self.font()
        if f.underline():
            f.setUnderline(False)
            self.setFont(f)
        super().leaveEvent(e)


class PlayButton(QToolButton):
    """The big round orange play button."""

    def __init__(self, size: int = 52, parent=None) -> None:
        super().__init__(parent)
        self.size_ = size
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Play")
        self.setAccessibleName("Play")
        self.on = False
        self.setStyleSheet("background: transparent; border: none;")

    def set_playing(self, on: bool) -> None:
        self.on = on
        self.setToolTip("Pause" if on else "Play")
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(ACCENT)
        if self.underMouse():
            c = c.lighter(112)
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        s = self.size_ - (0 if self.underMouse() else 2)
        o = (self.size_ - s) / 2
        p.drawEllipse(QRectF(o, o, s, s))
        g = int(self.size_ * 0.42)
        p.drawPixmap((self.size_ - g) // 2 + (0 if self.on else 1), (self.size_ - g) // 2,
                     pixmap("pause" if self.on else "play", "#111111", g))
        p.end()

    def enterEvent(self, e) -> None:
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self.update()
        super().leaveEvent(e)


class Chip(QPushButton):
    """A rounded filter button ("All", "Music", "Podcasts")."""

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("chip")


class Toast(QLabel):
    """A short note that pops up above the player bar and fades away ("Added to Liked songs.")."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        self.effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.effect)
        self.anim = QPropertyAnimation(self.effect, b"opacity", self)
        self.anim.setDuration(180)
        self.bottom = 96

    def show_text(self, text: str, ms: int = 3500) -> None:
        if not text:
            self.hide()
            return
        self.setText(text)
        par = self.parentWidget()
        w = min(560, max(200, QFontMetrics(self.font()).horizontalAdvance(text) + 48))
        self.setFixedWidth(w)
        self.adjustSize()
        self.move((par.width() - w) // 2, par.height() - self.bottom - self.height())
        self.raise_()
        self.show()
        self.anim.stop()
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.start()
        self.timer.stop()
        if ms:
            self.timer.start(ms)


def section(title: str, link: str = "") -> tuple[QHBoxLayout, QLabel, QPushButton | None]:
    """A shelf heading with an optional "Show all" link on the right."""
    row = QHBoxLayout()
    lab = QLabel(title, objectName="h2")
    row.addWidget(lab)
    row.addStretch()
    btn = None
    if link:
        btn = QPushButton(link, objectName="link")
        btn.setCursor(Qt.PointingHandCursor)
        row.addWidget(btn)
    return row, lab, btn


# ---------------------------------------------------------------- cards and shelves
class Card(QWidget):
    """A picture with a title and a line under it. Clicking opens or plays it; a round play button appears on hover."""
    clicked = Signal()
    play = Signal()

    W = 168

    def __init__(self, title: str, sub: str, round_art: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.round_art = round_art
        self.setFixedWidth(self.W)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 12)
        v.setSpacing(4)
        self.art = QLabel()
        self.art.setFixedSize(self.W - 20, self.W - 20)
        v.addWidget(self.art)
        v.addSpacing(4)
        self.title = Elided(title)
        self.title.setStyleSheet("font-weight: 600; font-size: 14px;")
        v.addWidget(self.title)
        self.sub = QLabel(sub, objectName="dim")
        self.sub.setWordWrap(True)
        self.sub.setFixedHeight(34)
        self.sub.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.sub.setStyleSheet("font-size: 13px;")
        v.addWidget(self.sub)
        self.btn = PlayButton(46, self)
        self.btn.hide()
        self.btn.clicked.connect(self.play.emit)
        self.setAccessibleName(f"{title}, {sub}")
        self.hover = False

    def set_pixmap(self, pix: QPixmap) -> None:
        s = self.W - 20
        self.art.setPixmap(round_pix(pix, s) if self.round_art else pix)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        s = self.W - 20
        self.btn.move(10 + s - 46 - 8, 10 + s - 46 - 8)

    def event(self, e) -> bool:
        if e.type() == QEvent.HoverEnter:
            self.hover = True
            self.btn.show()
            self.btn.raise_()
            self.update()
        elif e.type() == QEvent.HoverLeave:
            self.hover = False
            self.btn.hide()
            self.update()
        return super().event(e)

    def paintEvent(self, _e) -> None:
        if self.hover:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(QColor(ELEV))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(self.rect(), 8, 8)
            p.end()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class Shelf(QWidget):
    """One row of cards that shows as many as fit across ("Recently played", "Made for you").
    `tracks` is what it shows. A song card plays the song; an album, podcast or mix card opens it."""
    play_from = Signal(list, int)        # play these, starting at this one
    open_item = Signal(object, bool)     # open an album, show or mix (True: and play it)
    menu_for = Signal(object, list, int)

    def __init__(self, art, round_art: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.art = art
        self.round_art = round_art
        self.tracks: list[Track] = []
        self.cards: list[Card] = []
        self.h = QHBoxLayout(self)
        self.h.setContentsMargins(0, 0, 0, 0)
        self.h.setSpacing(4)
        self.h.addStretch()
        self.setFixedHeight(Card.W + 70)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    def set_tracks(self, tracks: list, subtitle=None, pictures=None) -> None:
        for c in self.cards:
            c.setParent(None)
            c.deleteLater()
        self.cards = []
        self.tracks = list(tracks)
        for i, t in enumerate(self.tracks):
            sub = subtitle(t) if subtitle else self._sub(t)
            c = Card(t.title, sub, self.round_art)
            c.clicked.connect(lambda i=i: self._open(i))
            c.play.connect(lambda i=i: self.play_from.emit(self.tracks, i) if not self.tracks[i].extra.get("folder")
                           else self.open_item.emit(self.tracks[i], True))
            self.h.insertWidget(self.h.count() - 1, c)
            self.cards.append(c)
            pic = pictures(t, Card.W - 20) if pictures else None
            if pic is not None:
                c.set_pixmap(pic)
            else:
                self.art.get(t, Card.W - 20, lambda pix, c=c: c.set_pixmap(pix))
        self._fit()

    @staticmethod
    def _sub(t: Track) -> str:
        if t.extra.get("folder"):
            return {"podcast": t.artist or "Podcast", "archive": f"Album • {t.artist}" if t.artist else "Album"}.get(
                t.source, t.extra.get("sub", t.artist or ""))
        return t.artist or WHERE.get(t.source, "")

    def _open(self, i: int) -> None:
        t = self.tracks[i]
        if t.extra.get("folder"):
            self.open_item.emit(t, False)
        else:
            self.play_from.emit(self.tracks, i)

    def _menu(self, pos) -> None:
        for i, c in enumerate(self.cards):
            if c.isVisible() and c.geometry().contains(pos):
                m = QMenu(self)
                self.menu_for.emit(m, [self.tracks[i]], 0)
                if not m.isEmpty():
                    m.exec(self.mapToGlobal(pos))
                return

    def _fit(self) -> None:
        n = max(1, (self.width() + 4) // (Card.W + 4))
        for i, c in enumerate(self.cards):
            c.setVisible(i < n)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def minimumSizeHint(self) -> QSize:
        return QSize(Card.W, Card.W + 70)

    def sizeHint(self) -> QSize:
        return QSize(Card.W * 4, Card.W + 70)


class Tile(QWidget):
    """A wide quick-pick tile for the top of Home: small picture on the left, bold name, play button on hover."""
    clicked = Signal()
    play = Signal()

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(56)
        self.setMinimumWidth(150)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 8, 0)
        h.setSpacing(10)
        self.art = QLabel()
        self.art.setFixedSize(56, 56)
        h.addWidget(self.art)
        self.title = Elided(title)
        self.title.setStyleSheet("font-weight: 700; font-size: 14px;")
        h.addWidget(self.title, 1)
        self.btn = PlayButton(34)
        self.btn.setVisible(False)
        self.btn.clicked.connect(self.play.emit)
        h.addWidget(self.btn)
        self.hover = False
        self.setAccessibleName(title)

    def set_pixmap(self, pix: QPixmap) -> None:
        # square on the left with the tile's own rounded corners
        out = QPixmap(112, 112)
        out.setDevicePixelRatio(2.0)
        out.fill(Qt.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        path.addRoundedRect(0, 0, 56, 56, 5, 5)
        path.addRect(28, 0, 28, 56)
        p.setClipPath(path.simplified())
        p.drawPixmap(QRect(0, 0, 56, 56), pix)
        p.end()
        self.art.setPixmap(out)

    def event(self, e) -> bool:
        if e.type() in (QEvent.HoverEnter, QEvent.HoverLeave):
            self.hover = e.type() == QEvent.HoverEnter
            self.btn.setVisible(self.hover)
            self.update()
        return super().event(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("#ffffff"))
        p.setOpacity(0.16 if self.hover else 0.09)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(self.rect(), 5, 5)
        p.end()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class TileGrid(QWidget):
    """Up to eight quick-pick tiles in two columns (four on wide windows)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        self.tiles: list[Tile] = []

    def set_tiles(self, tiles: list[Tile]) -> None:
        for t in self.tiles:
            t.setParent(None)
            t.deleteLater()
        self.tiles = tiles
        self._place()

    def _place(self) -> None:
        cols = 4 if self.width() > 900 else 2
        for i, t in enumerate(self.tiles):
            self.grid.addWidget(t, i // cols, i % cols)
        self.setVisible(bool(self.tiles))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        want = 4 if self.width() > 900 else 2
        if self.tiles and self.grid.columnCount() != want:
            for t in self.tiles:
                self.grid.removeWidget(t)
            self._place()


class GenreTile(QWidget):
    """A coloured "Browse all" tile on the Search page."""
    clicked = Signal()

    def __init__(self, title: str, colour: str, ic: str = "music", parent=None) -> None:
        super().__init__(parent)
        self.title, self.colour, self.ic = title, QColor(colour), ic
        self.setFixedHeight(110)
        self.setMinimumWidth(150)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setAccessibleName(title)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = self.colour.lighter(110) if self.underMouse() else self.colour
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 8, 8)
        p.setClipPath(path)
        p.fillPath(path, c)
        f = QFont()
        f.setBold(True)
        f.setPixelSize(20)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(QRect(14, 12, self.width() - 28, 60), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, self.title)
        p.translate(self.width() - 52, self.height() - 46)
        p.rotate(25)
        p.setOpacity(0.9)
        p.drawPixmap(-32, -32, pixmap(self.ic, "#ffffff", 64))
        p.end()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.clicked.emit()

    def event(self, e) -> bool:
        if e.type() in (QEvent.HoverEnter, QEvent.HoverLeave):
            self.update()
        return super().event(e)


# ---------------------------------------------------------------- the big coloured page header
class Header(QWidget):
    """The top of a playlist, album or artist page: a colour taken from the picture fading into the page,
    the cover, the kind ("Playlist"), a very large title and a line about it. The play row sits under it."""

    def __init__(self, kind: str = "Playlist", round_art: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.colour = QColor("#3a3d44")
        self.round_art = round_art
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 56, 28, 18)
        v.setSpacing(18)
        top = QHBoxLayout()
        top.setSpacing(22)
        self.cover = QLabel()
        self.cover.setFixedSize(196, 196)
        top.addWidget(self.cover, 0, Qt.AlignBottom)
        txt = QVBoxLayout()
        txt.setSpacing(6)
        txt.addStretch()
        self.kind = QLabel(kind)
        self.kind.setStyleSheet("font-size: 13px; font-weight: 600;")
        txt.addWidget(self.kind)
        self.title = Elided("")
        self.title.setObjectName("huge")
        txt.addWidget(self.title)
        self.meta = Elided("")
        self.meta.setStyleSheet("font-size: 14px; color: #e8e8e8;")
        txt.addWidget(self.meta)
        top.addLayout(txt, 1)
        v.addLayout(top)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(14)
        self.play = PlayButton(56)
        self.actions.addWidget(self.play)
        v.addLayout(self.actions)

    def set_cover(self, pix: QPixmap, colour: QColor | None = None) -> None:
        self.cover.setPixmap(round_pix(pix, 196) if self.round_art else pix)
        self.set_colour(colour or dominant(pix, self.title.text()))

    def set_colour(self, colour: QColor) -> None:
        self.colour = colour
        self.update()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        # the title shrinks on narrow windows, like the big apps do
        size = 72 if self.width() > 1000 else 56 if self.width() > 760 else 40
        self.title.setStyleSheet(f"font-size: {size}px; font-weight: 800;")
        self.title.setFixedHeight(int(size * 1.25))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        g = QLinearGradient(0, 0, 0, self.height())
        c = QColor(self.colour)
        g.setColorAt(0.0, c)
        g.setColorAt(0.62, c.darker(190))
        g.setColorAt(1.0, QColor(MAIN))
        p.fillRect(self.rect(), g)
        p.end()


class Glow(QWidget):
    """A page background that starts with a soft colour at the top (Home, Search), fading into the panel colour."""

    def __init__(self, parent=None, full: bool = False) -> None:
        super().__init__(parent)
        self.colour = QColor("#2b2440")
        self.full = full

    def set_colour(self, c: QColor) -> None:
        self.colour = QColor(c)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        if self.full:                      # the lyrics page: all one colour, a little darker at the bottom
            g = QLinearGradient(0, 0, 0, self.height())
            g.setColorAt(0, self.colour)
            g.setColorAt(1, self.colour.darker(130))
            p.fillRect(self.rect(), g)
            p.end()
            return
        p.fillRect(self.rect(), QColor(MAIN))
        g = QLinearGradient(0, 0, 0, 320)
        c = QColor(self.colour)
        c.setAlpha(150)
        g.setColorAt(0, c)
        g.setColorAt(1, QColor(MAIN))
        p.fillRect(QRect(0, 0, self.width(), 320), g)
        p.end()


# ---------------------------------------------------------------- song rows
class TrackDelegate(QStyledItemDelegate):
    """Draws song rows: number (play symbol on hover, bars while playing), picture with title and artist,
    album, and a heart and the time on the right."""

    def __init__(self, view: "TrackList") -> None:
        super().__init__(view)
        self.view = view

    def paint(self, p: QPainter, opt, index) -> None:
        v = self.view
        row, col = index.row(), index.column()
        r = opt.rect
        selected = bool(opt.state & QStyle.State_Selected)
        hovered = row == v.hover_row
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if selected or hovered:
            bg = QColor("#ffffff")
            bg.setAlphaF(0.14 if selected else 0.07)
            path = QPainterPath()
            path.setFillRule(Qt.WindingFill)
            rr = QRectF(r)
            # round the outer ends of the row
            radius = 5
            if col == 0:
                path.addRoundedRect(rr, radius, radius)
                path.addRect(rr.adjusted(radius, 0, 0, 0))
            elif col == v.columnCount() - 1:
                path.addRoundedRect(rr, radius, radius)
                path.addRect(rr.adjusted(0, 0, -radius, 0))
            else:
                path.addRect(rr)
            p.fillPath(path.simplified(), bg)
        t = v.tracks[row] if 0 <= row < len(v.tracks) else None
        current = t is not None and v.current_key and t.key == v.current_key
        f = QFont(opt.font)
        if col == 0:
            if hovered and t is not None and not t.extra.get("folder"):
                ic = "pause" if current and v.playing else "play"
                p.drawPixmap(r.center().x() - 8, r.center().y() - 8, pixmap(ic, TEXT, 16))
            elif current:
                p.drawPixmap(r.center().x() - 7, r.center().y() - 7, pixmap("playing", ACCENT, 14))
            else:
                f.setPixelSize(15)
                p.setFont(f)
                p.setPen(QColor(DIM))
                p.drawText(r, Qt.AlignCenter, index.data(Qt.DisplayRole) or "")
        elif col == 1:
            x = r.left() + 4
            ic = index.data(Qt.DecorationRole)
            if isinstance(ic, QIcon) and not ic.isNull():
                ic.paint(p, QRect(x, r.top() + (r.height() - 40) // 2, 40, 40))
            x += 52
            w = r.right() - x - 6
            title = t.title if t else (index.data(Qt.DisplayRole) or "")
            sub = (t.artist or WHERE.get(t.source, "")) if t else ""
            f.setPixelSize(15)
            f.setWeight(QFont.Medium)
            p.setFont(f)
            p.setPen(QColor(ACCENT if current else TEXT))
            fm = QFontMetrics(f)
            p.drawText(QRect(x, r.top() + 7, w, 22), Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(title, Qt.ElideRight, w))
            f.setPixelSize(13)
            f.setWeight(QFont.Normal)
            p.setFont(f)
            p.setPen(QColor(TEXT if hovered or selected else DIM))
            p.drawText(QRect(x, r.top() + 29, w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(f).elidedText(sub, Qt.ElideRight, w))
        elif col == 2:
            f.setPixelSize(14)
            p.setFont(f)
            p.setPen(QColor(TEXT if hovered or selected else DIM))
            p.drawText(r.adjusted(6, 0, -6, 0), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(f).elidedText(index.data(Qt.DisplayRole) or "", Qt.ElideRight, r.width() - 12))
        else:
            f.setPixelSize(14)
            p.setFont(f)
            p.setPen(QColor(DIM))
            p.drawText(r.adjusted(0, 0, -16, 0), Qt.AlignRight | Qt.AlignVCenter, index.data(Qt.DisplayRole) or "")
            if t is not None and not t.extra.get("folder"):
                liked = v.is_liked(t)
                if liked or hovered:
                    hr = v.heart_rect(r)
                    p.drawPixmap(hr.topLeft(), pixmap("heart-filled" if liked else "heart",
                                                      ACCENT if liked else DIM, 16))
        p.restore()

    def sizeHint(self, opt, index) -> QSize:
        return QSize(super().sizeHint(opt, index).width(), 56)


class TrackList(QTreeWidget):
    """A list of songs. Double-click plays from that song; right-click for more; drag songs onto a playlist."""
    play_from = Signal(list, int)
    menu_for = Signal(object, list, int)       # menu, tracks, index
    like = Signal(object)                      # heart pressed on a row
    toggle_play = Signal()                     # play symbol pressed on the song that is playing

    ROW = 56

    def __init__(self, art, show_album: bool = True, parent=None, fit: bool = True) -> None:
        super().__init__(parent)
        self.art = art
        self.fit = fit
        self.tracks: list[Track] = []
        self.current_key = ""
        self.playing = False
        self.hover_row = -1
        self.is_liked = lambda _t: False
        self.setColumnCount(4)
        self.setHeaderLabels(["#", "Title", "Album" if show_album else "Source", ""])
        self.headerItem().setIcon(3, icon("clock", DIM))
        self.headerItem().setTextAlignment(0, Qt.AlignCenter)
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setIconSize(QSize(40, 40))
        self.setItemDelegate(TrackDelegate(self))
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemDoubleClicked.connect(lambda it, _c: self.play_from.emit(self.tracks, self.indexOfTopLevelItem(it)))
        self.setMouseTracking(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setFocusPolicy(Qt.StrongFocus)
        h = self.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.Fixed)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.Interactive)
        h.setSectionResizeMode(3, QHeaderView.Fixed)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setColumnWidth(0, 44)
        self.setColumnWidth(2, 240)
        self.setColumnWidth(3, 96)
        if fit:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._fit()

    def set_tracks(self, tracks: list[Track]) -> None:
        self.clear()
        self.hover_row = -1
        self.tracks = list(tracks)
        for i, t in enumerate(self.tracks):
            folder = t.extra.get("folder")
            found = getattr(self.art, "album_of", lambda _t: "")(t)    # the album, when found online
            album = t.album or found or WHERE.get(t.source, "")
            if folder:
                album = {"archive": "Album · Free music", "podcast": "Podcast", "online": "Playlist"}.get(t.source, "Album")
            it = QTreeWidgetItem(["›" if folder else str(i + 1), t.title, album,
                                  "LIVE" if t.extra.get("live") else (fmt_time(t.duration) if t.duration else "")])
            it.setToolTip(1, ("Open: " if folder else "") + (f"{t.title} — {t.artist}" if t.artist else t.title))
            it.setSizeHint(1, QSize(0, self.ROW))
            self.addTopLevelItem(it)
            self.art.get(t, 40, lambda pix, it=it: self._set_icon(it, pix))
        self._fit()

    def _set_icon(self, it: QTreeWidgetItem, pix: QPixmap) -> None:
        try:
            it.setIcon(1, QIcon(pix))
        except RuntimeError:              # the row went away meanwhile
            pass

    def _fit(self) -> None:
        """Pages scroll as a whole, so the list is exactly as tall as its songs."""
        if self.fit:
            self.setFixedHeight(self.header().sizeHint().height() + self.ROW * len(self.tracks) + 6)

    def set_current(self, key: str, playing: bool) -> None:
        if key != self.current_key or playing != self.playing:
            self.current_key, self.playing = key, playing
            self.viewport().update()

    def heart_rect(self, cell: QRect) -> QRect:
        return QRect(cell.left() + 4, cell.center().y() - 8, 16, 16)

    def selected_rows(self) -> list[int]:
        return sorted(self.indexOfTopLevelItem(i) for i in self.selectedItems())

    def mouseMoveEvent(self, e) -> None:
        idx = self.indexAt(e.position().toPoint())
        row = idx.row() if idx.isValid() else -1
        if row != self.hover_row:
            self.hover_row = row
            self.viewport().update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e) -> None:
        self.hover_row = -1
        self.viewport().update()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        pos = e.position().toPoint()
        idx = self.indexAt(pos)
        if e.button() == Qt.LeftButton and idx.isValid() and 0 <= idx.row() < len(self.tracks):
            t = self.tracks[idx.row()]
            cell = self.visualRect(idx)
            if idx.column() == 3 and self.heart_rect(cell).adjusted(-4, -4, 4, 4).contains(pos) \
                    and not t.extra.get("folder"):
                self.like.emit(t)
                self.viewport().update()
                return
            if idx.column() == 0 and not t.extra.get("folder"):
                if self.current_key and t.key == self.current_key:
                    self.toggle_play.emit()
                else:
                    self.play_from.emit(self.tracks, idx.row())
                return
        super().mousePressEvent(e)

    def mimeData(self, items) -> QMimeData:          # noqa: N802 (Qt name)
        rows = sorted(self.indexOfTopLevelItem(i) for i in items)
        md = QMimeData()
        tracks = [self.tracks[r].to_dict() for r in rows
                  if 0 <= r < len(self.tracks) and not self.tracks[r].extra.get("folder")]
        md.setData(MIME, json.dumps(tracks).encode())
        md.setText("\n".join(f"{d['title']} — {d['artist']}" for d in tracks))
        return md

    def mimeTypes(self) -> list[str]:                # noqa: N802
        return [MIME]

    def _menu(self, pos) -> None:
        it = self.itemAt(pos)
        if it is None:
            return
        rows = self.selected_rows() or [self.indexOfTopLevelItem(it)]
        if self.indexOfTopLevelItem(it) not in rows:
            rows = [self.indexOfTopLevelItem(it)]
        menu = QMenu(self)
        self.menu_for.emit(menu, [self.tracks[r] for r in rows], rows[0])
        if not menu.isEmpty():
            menu.exec(self.viewport().mapToGlobal(pos))


# ---------------------------------------------------------------- two-line lists (Your Library, the queue)
class TwoLineDelegate(QStyledItemDelegate):
    """A picture, a bold first line and a grey second line. Rows with data(PLAYING) show in the accent colour.
    When the list is narrow (Your Library folded away), only the pictures show."""
    PLAYING = Qt.UserRole + 5
    ROUND = Qt.UserRole + 6

    def __init__(self, view: QListWidget, pic: int = 48) -> None:
        super().__init__(view)
        self.view, self.pic = view, pic

    def paint(self, p: QPainter, opt, index) -> None:
        r = opt.rect
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if opt.state & (QStyle.State_Selected | QStyle.State_MouseOver):
            bg = QColor("#ffffff")
            bg.setAlphaF(0.12 if opt.state & QStyle.State_Selected else 0.06)
            p.setBrush(bg)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(r).adjusted(2, 1, -2, -1), 6, 6)
        text = index.data(Qt.DisplayRole) or ""
        ic = index.data(Qt.DecorationRole)
        flags = index.flags()
        y = r.top() + (r.height() - self.pic) // 2
        x = r.left() + 8
        has_pic = isinstance(ic, QIcon) and not ic.isNull()
        if has_pic:
            ic.paint(p, QRect(x, y, self.pic, self.pic))
            x += self.pic + 12
        if self.view.width() < 120 and has_pic:
            p.restore()
            return
        w = r.right() - x - 8
        first, _, second = text.partition("\n")
        f = QFont(opt.font)
        playing = bool(index.data(self.PLAYING))
        if not flags & Qt.ItemIsEnabled:
            f.setPixelSize(13)
            p.setFont(f)
            p.setPen(QColor(DIM))
            p.drawText(r.adjusted(x - r.left(), 0, -8, 0), Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, text)
            p.restore()
            return
        f.setPixelSize(15)
        f.setWeight(QFont.Medium)
        p.setFont(f)
        p.setPen(QColor(ACCENT if playing else TEXT))
        if second:
            p.drawText(QRect(x, r.center().y() - 21, w, 22), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(f).elidedText(first, Qt.ElideRight, w))
            f.setPixelSize(13)
            f.setWeight(QFont.Normal)
            p.setFont(f)
            p.setPen(QColor(DIM))
            p.drawText(QRect(x, r.center().y() + 1, w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(f).elidedText(second, Qt.ElideRight, w))
        else:
            p.drawText(QRect(x, r.top(), w, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(f).elidedText(first, Qt.ElideRight, w))
        if playing:
            p.drawPixmap(r.right() - 26, r.center().y() - 8, pixmap("volume", ACCENT, 16))
        p.restore()

    def sizeHint(self, opt, index) -> QSize:
        return QSize(100, self.pic + 16)


class LibraryList(QListWidget):
    """Your Library: Liked songs, playlists, mixes, shows and folders. Drop songs on a playlist to add them."""
    dropped = Signal(str, list)          # key of the row, tracks

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setItemDelegate(TwoLineDelegate(self, 48))
        self.setIconSize(QSize(48, 48))
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSpacing(0)

    def _target(self, pos: QPoint):
        it = self.itemAt(pos)
        if it is None:
            return None
        key = it.data(Qt.UserRole) or ""
        return it if key == "liked" or key.startswith("pl:") else None

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e) -> None:
        it = self._target(e.position().toPoint())
        if it is not None and e.mimeData().hasFormat(MIME):
            self.setCurrentItem(it)
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e) -> None:
        it = self._target(e.position().toPoint())
        if it is None or not e.mimeData().hasFormat(MIME):
            e.ignore()
            return
        try:
            tracks = [Track.from_dict(d) for d in json.loads(bytes(e.mimeData().data(MIME)).decode())]
        except ValueError:
            tracks = []
        if tracks:
            self.dropped.emit(it.data(Qt.UserRole), tracks)
        e.acceptProposedAction()
