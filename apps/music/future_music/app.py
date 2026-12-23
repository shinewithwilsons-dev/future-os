"""Future Music: search, stream and download music, listen to radio and your own files, with synced lyrics.

No accounts, no API keys. Online songs come through yt-dlp, radio from radio-browser.info, lyrics from LRCLIB.
"""
from __future__ import annotations

import hashlib
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QColor, QFont, QIcon, QKeySequence, QPainter, QPainterPath, QPixmap,
                           QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFrame, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QSlider, QStackedWidget, QTabWidget, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import __version__
from . import look as _look
from .library import Library, downloads_dir, music_dir
from .queue import ALL, ONE, OFF, Queue
from .sources import (Archive, Lyrics, Online, Podcasts, Radio, Track, cover_bytes, download_url, fmt_time,
                      line_at, scan)

APP = "Future Music"
ACCENT = "#f26b3a"          # Future OS sunrise
BG, PANEL, CARD, TEXT, DIM = "#121418", "#181b21", "#20242c", "#eef0f4", "#9aa3b2"
SAVABLE = ("online", "archive", "podcast")
WHERE = {"online": "YouTube", "local": "On this PC", "radio": "Radio", "archive": "Free music", "podcast": "Podcast"}
YOUTUBE_WARNING = ("Songs from YouTube are played the same way Spotube and similar apps do it, through yt-dlp.\n\n"
                   "YouTube's terms of service don't allow this, and it can stop working for a while when YouTube "
                   "changes something.\n\nTurn songs from YouTube back on?")
GENRES = ["Pop", "Rock", "Dance", "Hip hop", "Jazz", "Classical", "Chill", "Country", "Metal", "News", "80s", "90s"]

STYLE = f"""
QMainWindow, QWidget#main {{ background: {BG}; color: {TEXT}; }}
QWidget {{ color: {TEXT}; }}
QFrame#side {{ background: #0c0e12; }}
QFrame#bar {{ background: {PANEL}; border-top: 1px solid #262a33; }}
QFrame#right {{ background: {PANEL}; border-left: 1px solid #262a33; }}
QPushButton#nav {{ text-align: left; padding: 8px 14px; border: none; border-radius: 8px; color: {DIM}; font-size: 14px; }}
QPushButton#nav:hover {{ color: {TEXT}; background: #1a1d24; }}
QPushButton#nav:checked {{ color: {TEXT}; background: #22262f; font-weight: 600; }}
QPushButton#pill {{ background: {CARD}; border: 1px solid #2c313b; border-radius: 15px; padding: 5px 14px; }}
QPushButton#pill:hover {{ border-color: {ACCENT}; }}
QPushButton#primary {{ background: {ACCENT}; color: #111; border: none; border-radius: 18px; padding: 8px 20px; font-weight: 600; }}
QToolButton {{ border: none; border-radius: 16px; padding: 4px; color: {DIM}; font-size: 16px; }}
QToolButton:hover {{ color: {TEXT}; background: #242832; }}
QToolButton:checked {{ color: {ACCENT}; }}
QToolButton#play {{ background: {TEXT}; color: #111; border-radius: 20px; font-size: 18px; }}
QToolButton#play:hover {{ background: #ffffff; }}
QLineEdit {{ background: {CARD}; border: 1px solid #2c313b; border-radius: 18px; padding: 8px 16px; font-size: 14px; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QComboBox {{ background: {CARD}; border: 1px solid #2c313b; border-radius: 8px; padding: 4px 10px; }}
QTreeWidget, QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ padding: 5px 4px; border-radius: 6px; }}
QTreeWidget::item {{ padding: 4px 2px; border-radius: 6px; }}
QTreeWidget::item:hover, QListWidget::item:hover {{ background: #1c2028; }}
QTreeWidget::item:selected, QListWidget::item:selected {{ background: #2a2f3a; color: {TEXT}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: transparent; color: {DIM}; border: none; border-bottom: 1px solid #262a33; padding: 6px; }}
QSlider::groove:horizontal {{ height: 4px; background: #3a404c; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {TEXT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 12px; margin: -4px 0; border-radius: 6px; }}
QSlider::sub-page:horizontal:hover {{ background: {ACCENT}; }}
QTabWidget::pane {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: #3a404c; border-radius: 5px; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: #555c6a; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; width: 0; height: 0; }}
QTabBar::tab {{ background: transparent; color: {DIM}; padding: 8px 14px; border: none; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QLabel#h1 {{ font-size: 26px; font-weight: 700; }}
QLabel#h2 {{ font-size: 17px; font-weight: 600; margin-top: 10px; }}
QLabel#dim {{ color: {DIM}; }}
QMenu {{ background: {CARD}; border: 1px solid #2c313b; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: #2e3440; }}
"""


# ---------------------------------------------------------------- background work
class Jobs(QObject):
    """Runs slow work (network, disk) off the UI thread and hands results back on it."""
    finished = Signal(object, object, object)      # callback, result, error

    def __init__(self, parent=None, workers: int = 4) -> None:
        super().__init__(parent)
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.finished.connect(self._deliver)

    def run(self, fn, done=None, *args, **kw) -> None:
        def task():
            try:
                res, err = fn(*args, **kw), None
            except Exception as e:          # shown to the user, never crashes the app
                res, err = None, e
            self.finished.emit(done, res, err)
        self.pool.submit(task)

    @staticmethod
    def _deliver(done, res, err) -> None:
        if done is not None:
            done(res, err)

    def shutdown(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)


def friendly(err: Exception) -> str:
    msg = str(err) or err.__class__.__name__
    low = msg.lower()
    if "urlopen error" in low or "name or service" in low or "timed out" in low or "network" in low:
        return "Can't reach the internet. Check your connection."
    if "sign in to confirm" in low or "age" in low and "restricted" in low:
        return "This song can't be played without signing in. Try another version."
    if "unavailable" in low or "private" in low:
        return "This song isn't available."
    return msg.splitlines()[0][:160]


# ---------------------------------------------------------------- pictures
def rounded(pix: QPixmap, size: int, radius: int = 8) -> QPixmap:
    if pix.isNull():
        return pix
    pix = pix.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    if pix.width() != size or pix.height() != size:
        pix = pix.copy((pix.width() - size) // 2, (pix.height() - size) // 2, size, size)
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, size, size, radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pix)
    p.end()
    return out


def placeholder(size: int, text: str = "♪", colour: str = "#2a2f3a") -> QPixmap:
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(colour))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(0, 0, size, size, 8, 8)
    p.setPen(QColor(DIM))
    f = QFont()
    f.setPixelSize(int(size * 0.42))
    p.setFont(f)
    p.drawText(pix.rect(), Qt.AlignCenter, text)
    p.end()
    return pix


class Art(QObject):
    """Fetches and caches song pictures. `get(track, size, cb)` calls cb(QPixmap) on the UI thread."""

    def __init__(self, jobs: Jobs, parent=None) -> None:
        super().__init__(parent)
        self.jobs = jobs
        self.mem: dict[str, QPixmap] = {}
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        self.dir = base / "future-music" / "art"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.waiting: dict[str, list] = {}

    def _load(self, src: str) -> bytes | None:
        if not src:
            return None
        if not src.startswith(("http://", "https://")):
            return cover_bytes(src)
        f = self.dir / (hashlib.sha1(src.encode()).hexdigest() + ".img")
        if f.exists():
            return f.read_bytes()
        import urllib.request
        from .sources import UA
        req = urllib.request.Request(src, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read(3_000_000)
        f.write_bytes(data)
        return data

    def get(self, t: Track, size: int, cb) -> None:
        src = t.art
        if src in self.mem:
            cb(rounded(self.mem[src], size))
            return
        cb(placeholder(size, "📻" if t.source == "radio" else "♪"))
        if not src:
            return
        if src in self.waiting:
            self.waiting[src].append((size, cb))
            return
        self.waiting[src] = [(size, cb)]

        def done(data, err):
            pix = QPixmap()
            if data:
                pix.loadFromData(data)
            calls = self.waiting.pop(src, [])
            if pix.isNull():
                return
            self.mem[src] = pix
            for s, c in calls:
                try:
                    c(rounded(pix, s))
                except RuntimeError:        # the widget went away meanwhile
                    pass
        self.jobs.run(self._load, done, src)


# ---------------------------------------------------------------- song lists
class TrackList(QTreeWidget):
    """A list of songs. Double-click plays from that song; right-click for more."""
    play_from = Signal(list, int)
    menu_for = Signal(object, list, int)       # menu, tracks, index

    def __init__(self, art: Art, show_album: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.art = art
        self.tracks: list[Track] = []
        self.setColumnCount(4)
        self.setHeaderLabels(["#", "Title", "Album" if show_album else "Source", "Time"])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setIconSize(QSize(40, 40))
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemDoubleClicked.connect(lambda it, _c: self.play_from.emit(self.tracks, self.indexOfTopLevelItem(it)))
        h = self.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.Interactive)
        h.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.setColumnWidth(2, 220)

    def set_tracks(self, tracks: list[Track]) -> None:
        self.clear()
        self.tracks = list(tracks)
        for i, t in enumerate(self.tracks):
            folder = t.extra.get("folder")
            it = QTreeWidgetItem(["›" if folder else str(i + 1), f"{t.title}\n{t.artist}" if t.artist else t.title,
                                  t.album or WHERE.get(t.source, ""),
                                  "LIVE" if t.extra.get("live") else (fmt_time(t.duration) if t.duration else "")])
            it.setForeground(0, QColor(DIM))
            it.setForeground(2, QColor(DIM))
            it.setForeground(3, QColor(DIM))
            it.setToolTip(1, ("Open: " if folder else "") + (f"{t.title} — {t.artist}" if t.artist else t.title))
            if folder:
                it.setText(2, {"archive": "Album · Free music", "podcast": "Podcast"}.get(t.source, "Folder"))
            it.setSizeHint(1, QSize(0, 50))
            self.addTopLevelItem(it)
            self.art.get(t, 40, lambda pix, it=it: it.setIcon(1, QIcon(pix)))

    def selected_rows(self) -> list[int]:
        return sorted(self.indexOfTopLevelItem(i) for i in self.selectedItems())

    def _menu(self, pos) -> None:
        it = self.itemAt(pos)
        if it is None:
            return
        rows = self.selected_rows() or [self.indexOfTopLevelItem(it)]
        menu = QMenu(self)
        self.menu_for.emit(menu, [self.tracks[r] for r in rows], rows[0])
        if not menu.isEmpty():
            menu.exec(self.viewport().mapToGlobal(pos))


class Cards(QListWidget):
    """A row of song pictures, for the home page."""
    play_from = Signal(list, int)

    def __init__(self, art: Art, parent=None) -> None:
        super().__init__(parent)
        self.art = art
        self.tracks: list[Track] = []
        self.setViewMode(QListWidget.IconMode)
        self.setFlow(QListWidget.LeftToRight)
        self.setWrapping(False)
        self.setIconSize(QSize(150, 150))
        self.setGridSize(QSize(172, 210))
        self.setFixedHeight(230)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMovement(QListWidget.Static)
        self.setWordWrap(True)
        self.itemActivated.connect(lambda it: self.play_from.emit(self.tracks, self.row(it)))
        self.itemClicked.connect(lambda it: self.play_from.emit(self.tracks, self.row(it)))

    def set_tracks(self, tracks: list[Track]) -> None:
        self.clear()
        self.tracks = list(tracks)
        for t in self.tracks:
            it = QListWidgetItem(f"{t.title}\n{t.artist}" if t.artist else t.title)
            it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            it.setToolTip(f"{t.title} — {t.artist}" if t.artist else t.title)
            self.addItem(it)
            self.art.get(t, 150, lambda pix, it=it: it.setIcon(QIcon(pix)))


# ---------------------------------------------------------------- the player
class Player(QObject):
    """Plays one song at a time through Qt Multimedia. Online songs are looked up first (on a worker)."""
    track_changed = Signal(object)
    position = Signal(float, float)       # seconds, duration
    playing = Signal(bool)
    message = Signal(str)
    ended = Signal()

    def __init__(self, online: Online, library: Library, jobs: Jobs, parent=None, youtube=lambda: True) -> None:
        super().__init__(parent)
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        self.QMediaPlayer = QMediaPlayer
        self.online, self.library, self.jobs = online, library, jobs
        self.out = QAudioOutput(self)
        self.mp = QMediaPlayer(self)
        self.mp.setAudioOutput(self.out)
        self.mp.positionChanged.connect(lambda ms: self.position.emit(ms / 1000, self.duration()))
        self.mp.playbackStateChanged.connect(lambda s: self.playing.emit(s == QMediaPlayer.PlayingState))
        self.mp.mediaStatusChanged.connect(self._status)
        self.mp.errorOccurred.connect(self._error)
        self.track: Track | None = None
        self.token = 0
        self.urls: dict[str, tuple[str, float]] = {}      # stream URL cache, they expire after a few hours
        self.retried = False
        self.youtube = youtube

    def duration(self) -> float:
        d = self.mp.duration() / 1000
        return d if d > 0 else float(self.track.duration if self.track else 0)

    def set_volume(self, v: float) -> None:
        self.out.setVolume(max(0.0, min(1.0, v)))

    def load(self, t: Track, start: bool = True) -> None:
        self.token += 1
        token = self.token
        self.track = t
        self.retried = False
        self.mp.stop()
        self.track_changed.emit(t)
        if t.source == "local":
            self._set(QUrl.fromLocalFile(t.ref), start)
        elif t.source in ("radio", "archive", "podcast"):
            saved = self.library.downloaded(t)
            self._set(QUrl.fromLocalFile(str(saved)) if saved else QUrl(t.ref), start)
        else:
            saved = self.library.downloaded(t)
            if saved:
                self._set(QUrl.fromLocalFile(str(saved)), start)
                return
            if not self.youtube():
                self.message.emit("Songs from YouTube are turned off. Turn them on in the Music menu.")
                self.playing.emit(False)
                QTimer.singleShot(1500, lambda: token == self.token and self.ended.emit())
                return
            hit = self.urls.get(t.key)
            if hit and time.time() - hit[1] < 3 * 3600:
                self._set(QUrl(hit[0]), start)
                return
            self.message.emit("Loading…")

            def done(res, err):
                if token != self.token:
                    return                       # the user moved on meanwhile
                if err:
                    self.message.emit(friendly(err))
                    self.playing.emit(False)
                    QTimer.singleShot(2500, lambda: token == self.token and self.ended.emit())
                    return
                self.urls[t.key] = (res[0], time.time())
                self._set(QUrl(res[0]), start)
                self.message.emit("")
            self.jobs.run(self.online.stream, done, t)

    def prefetch(self, t: Track | None) -> None:
        """Look up the next online song early, so it starts straight away."""
        if not t or t.source != "online" or not self.youtube() or t.key in self.urls or self.library.downloaded(t):
            return

        def done(res, err):
            if res:
                self.urls[t.key] = (res[0], time.time())
        self.jobs.run(self.online.stream, done, t)

    def _set(self, url: QUrl, start: bool) -> None:
        self.mp.setSource(url)
        if start:
            self.mp.play()

    def _status(self, s) -> None:
        if s == self.QMediaPlayer.EndOfMedia:
            self.ended.emit()

    def _error(self, err, text) -> None:
        if err == self.QMediaPlayer.NoError:
            return
        t = self.track
        if t and t.source == "online" and not self.retried and not self.library.downloaded(t):
            self.retried = True                  # the address may have expired: look it up again
            self.urls.pop(t.key, None)
            pos = self.mp.position()
            self.load(t)
            self.retried = True
            if pos > 0:
                QTimer.singleShot(1500, lambda: self.mp.setPosition(pos))
            return
        self.message.emit(f"Can't play this: {text or 'unknown error'}")
        token = self.token
        QTimer.singleShot(2500, lambda: token == self.token and self.ended.emit())

    def toggle(self) -> None:
        if self.mp.playbackState() == self.QMediaPlayer.PlayingState:
            self.mp.pause()
        elif self.track:
            self.mp.play()

    def seek(self, sec: float) -> None:
        if self.mp.isSeekable():
            self.mp.setPosition(int(sec * 1000))

    def stop(self) -> None:
        self.token += 1
        self.mp.stop()


# ---------------------------------------------------------------- the window
def nav_button(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName("nav")
    b.setCheckable(True)
    b.setAutoExclusive(True)
    b.setCursor(Qt.PointingHandCursor)
    return b


def tool(text: str, tip: str, checkable: bool = False) -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    b.setFixedSize(34, 34)
    return b


class MusicWindow(QMainWindow):
    def __init__(self, library: Library | None = None, online: Online | None = None, radio: Radio | None = None,
                 lyrics: Lyrics | None = None, folders: list[Path] | None = None, archive: Archive | None = None,
                 podcasts: Podcasts | None = None) -> None:
        super().__init__()
        self.setWindowTitle(APP)
        self.setWindowIcon(QIcon.fromTheme("future-music", QIcon.fromTheme("multimedia-audio-player")))
        self.resize(1280, 820)
        self.setStyleSheet(STYLE)
        self.lib = library or Library()
        self.online = online or Online()
        self.radio = radio or Radio()
        self.lyr = lyrics or Lyrics()
        self.archive = archive or Archive()
        self.pods = podcasts or Podcasts()
        self.folder_track: Track | None = None
        self.folders = folders or [Path(p) for p in self.lib.get("folders", [str(music_dir())])]
        self.jobs = Jobs(self)
        self.art = Art(self.jobs, self)
        self.queue = Queue()
        self.player = Player(self.online, self.lib, self.jobs, self, youtube=self.youtube_on)
        self.local: list[Track] = []
        self.lyric_lines: list[tuple[float, str]] = []
        self.lyric_at = -1
        self.dragging = False
        self.downloading: set[str] = set()
        self.page_key = ""

        root = QWidget(objectName="main")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(0)
        outer.addLayout(top, 1)
        top.addWidget(self._sidebar())
        self.stack = QStackedWidget()
        top.addWidget(self.stack, 1)
        top.addWidget(self._right())
        outer.addWidget(self._bar())
        self._pages()
        self._wire()
        self._keys()
        self.player.set_volume(self.lib.get("volume", 0.8))
        self.volume.setValue(int(self.lib.get("volume", 0.8) * 100))
        self.go("home")
        self.refresh_local()

    # ------------------------------------------------------------ layout
    def _sidebar(self) -> QFrame:
        side = QFrame(objectName="side")
        side.setFixedWidth(230)
        v = QVBoxLayout(side)
        v.setContentsMargins(12, 18, 12, 12)
        v.setSpacing(2)
        logo = QLabel(f"<span style='color:{ACCENT}; font-size:22px'>●</span>&nbsp; <b style='font-size:17px'>Future Music</b>")
        v.addWidget(logo)
        v.addSpacing(14)
        self.navs: dict[str, QPushButton] = {}
        for key, text in [("home", "⌂   Home"), ("search", "⌕   Search"), ("radio", "📻  Radio"), ("podcasts", "🎙  Podcasts"),
                          ("liked", "♥   Liked songs"), ("downloads", "⤓   Downloads"), ("files", "🗀   Your files")]:
            b = nav_button(text)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.navs[key] = b
            v.addWidget(b)
        v.addSpacing(16)
        row = QHBoxLayout()
        lab = QLabel("PLAYLISTS", objectName="dim")
        lab.setStyleSheet("font-size: 11px; letter-spacing: 1px;")
        row.addWidget(lab)
        row.addStretch()
        add = tool("+", "New playlist")
        add.setFixedSize(26, 26)
        add.clicked.connect(self.new_playlist)
        row.addWidget(add)
        v.addLayout(row)
        self.pl_list = QListWidget()
        self.pl_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.pl_list.customContextMenuRequested.connect(self._playlist_menu)
        self.pl_list.itemClicked.connect(lambda it: self.go(f"pl:{it.data(Qt.UserRole)}"))
        v.addWidget(self.pl_list, 1)
        return side

    def _right(self) -> QFrame:
        self.right = QFrame(objectName="right")
        self.right.setFixedWidth(340)
        v = QVBoxLayout(self.right)
        v.setContentsMargins(8, 8, 8, 8)
        self.tabs = QTabWidget()
        self.lyric_view = QListWidget()
        self.lyric_view.setWordWrap(True)
        self.lyric_view.setSelectionMode(QAbstractItemView.NoSelection)
        self.lyric_view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.lyric_view.itemClicked.connect(self._lyric_clicked)
        self.queue_view = QListWidget()
        self.queue_view.setIconSize(QSize(36, 36))
        self.queue_view.itemDoubleClicked.connect(lambda it: self._jump(self.queue_view.row(it)))
        self.queue_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.queue_view.customContextMenuRequested.connect(self._queue_menu)
        self.tabs.addTab(self.lyric_view, "Lyrics")
        self.tabs.addTab(self.queue_view, "Up next")
        v.addWidget(self.tabs)
        self.right.hide()
        return self.right

    def _bar(self) -> QFrame:
        bar = QFrame(objectName="bar")
        bar.setFixedHeight(92)
        h = QHBoxLayout(bar)
        h.setContentsMargins(14, 10, 14, 10)
        # now playing
        left = QHBoxLayout()
        self.now_art = QLabel()
        self.now_art.setFixedSize(60, 60)
        self.now_art.setPixmap(placeholder(60))
        left.addWidget(self.now_art)
        txt = QVBoxLayout()
        txt.setSpacing(0)
        self.now_title = QLabel("Nothing playing")
        self.now_title.setStyleSheet("font-weight: 600; font-size: 14px;")
        self.now_artist = QLabel("Search for a song to start", objectName="dim")
        txt.addStretch()
        txt.addWidget(self.now_title)
        txt.addWidget(self.now_artist)
        txt.addStretch()
        left.addLayout(txt)
        self.like_btn = tool("♡", "Like (Ctrl+L)", True)
        self.like_btn.clicked.connect(self.toggle_like)
        left.addWidget(self.like_btn)
        lw = QWidget()
        lw.setLayout(left)
        lw.setFixedWidth(330)
        h.addWidget(lw)
        # controls
        mid = QVBoxLayout()
        mid.setSpacing(2)
        btns = QHBoxLayout()
        btns.addStretch()
        self.shuffle_btn = tool("⤮", "Shuffle", True)
        self.prev_btn = tool("⏮", "Previous (Ctrl+Left)")
        self.play_btn = tool("▶", "Play or pause (Space)")
        self.play_btn.setObjectName("play")
        self.play_btn.setFixedSize(40, 40)
        self.next_btn = tool("⏭", "Next (Ctrl+Right)")
        self.repeat_btn = tool("↻", "Repeat: off", True)
        for b in (self.shuffle_btn, self.prev_btn, self.play_btn, self.next_btn, self.repeat_btn):
            btns.addWidget(b)
        btns.addStretch()
        mid.addLayout(btns)
        seek = QHBoxLayout()
        self.t_now = QLabel("0:00", objectName="dim")
        self.t_end = QLabel("0:00", objectName="dim")
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.setAccessibleName("Position in song")
        seek.addWidget(self.t_now)
        seek.addWidget(self.seek, 1)
        seek.addWidget(self.t_end)
        mid.addLayout(seek)
        h.addLayout(mid, 1)
        # right side
        rt = QHBoxLayout()
        self.dl_btn = tool("⤓", "Download for offline")
        self.lyrics_btn = tool("❝", "Lyrics", True)
        self.queue_btn = tool("☰", "Up next", True)
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(110)
        self.volume.setAccessibleName("Volume")
        for w in (self.dl_btn, self.lyrics_btn, self.queue_btn, QLabel("🔈"), self.volume):
            rt.addWidget(w)
        rw = QWidget()
        rw.setLayout(rt)
        rw.setFixedWidth(330)
        h.addWidget(rw)
        return bar

    def _page(self, title: str, sub: str = "") -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(28, 22, 28, 10)
        v.setSpacing(8)
        h = QLabel(title, objectName="h1")
        v.addWidget(h)
        if sub:
            v.addWidget(QLabel(sub, objectName="dim"))
        w.title_label = h
        return w, v

    def _pages(self) -> None:
        self.pages: dict[str, QWidget] = {}
        # home
        w, v = self._page(self._greeting())
        self.home_title = w.title_label
        self.home_search = QLineEdit(placeholderText="What do you want to listen to?")
        self.home_search.returnPressed.connect(lambda: self.search(self.home_search.text()))
        v.addWidget(self.home_search)
        v.addWidget(QLabel("Recently played", objectName="h2"))
        self.recent_cards = Cards(self.art)
        v.addWidget(self.recent_cards)
        v.addWidget(QLabel("Your most played", objectName="h2"))
        self.top_cards = Cards(self.art)
        v.addWidget(self.top_cards)
        self.home_empty = QLabel("Songs you play show up here. Search for free albums, open Radio for live "
                                 "stations, or find a podcast.", objectName="dim")
        self.home_empty.setWordWrap(True)
        v.addWidget(self.home_empty)
        v.addStretch()
        self.pages["home"] = w
        # search
        w, v = self._page("Search")
        row = QHBoxLayout()
        self.search_box = QLineEdit(placeholderText="Songs, artists, albums, or a playlist link")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.returnPressed.connect(lambda: self.search(self.search_box.text()))
        row.addWidget(self.search_box, 1)
        imp = QPushButton("Import playlist link", objectName="pill")
        imp.clicked.connect(self.import_playlist)
        row.addWidget(imp)
        v.addLayout(row)
        self.search_info = QLabel("", objectName="dim")
        v.addWidget(self.search_info)
        self.search_list = TrackList(self.art)
        v.addWidget(self.search_list, 1)
        self.pages["search"] = w
        # radio
        w, v = self._page("Radio", "Thousands of live stations from around the world, from the free radio-browser.info directory.")
        row = QHBoxLayout()
        self.radio_box = QLineEdit(placeholderText="Station name")
        self.radio_box.returnPressed.connect(lambda: self.radio_search(name=self.radio_box.text()))
        row.addWidget(self.radio_box, 1)
        self.country = QComboBox()
        for name, code in [("Anywhere", ""), ("United Kingdom", "GB"), ("Ireland", "IE"), ("United States", "US"),
                           ("Canada", "CA"), ("Australia", "AU"), ("France", "FR"), ("Germany", "DE"),
                           ("Spain", "ES"), ("Italy", "IT"), ("Netherlands", "NL"), ("India", "IN"), ("Brazil", "BR")]:
            self.country.addItem(name, code)
        self.country.setCurrentIndex(max(0, self.country.findData(self.lib.get("country", "GB"))))
        self.country.currentIndexChanged.connect(lambda _i: (self.lib.set("country", self.country.currentData()),
                                                             self.radio_search(name=self.radio_box.text())))
        row.addWidget(self.country)
        v.addLayout(row)
        chips = QHBoxLayout()
        for g in GENRES:
            b = QPushButton(g, objectName="pill")
            b.clicked.connect(lambda _=False, g=g: self.radio_search(tag=g.lower()))
            chips.addWidget(b)
        chips.addStretch()
        v.addLayout(chips)
        self.radio_info = QLabel("", objectName="dim")
        v.addWidget(self.radio_info)
        self.radio_list = TrackList(self.art, show_album=False)
        v.addWidget(self.radio_list, 1)
        self.pages["radio"] = w
        # podcasts
        w, v = self._page("Podcasts", "Search for shows, or paste a podcast's RSS link. New episodes show up when you open a show.")
        row = QHBoxLayout()
        self.pod_box = QLineEdit(placeholderText="Search podcasts, or paste an RSS link")
        self.pod_box.setClearButtonEnabled(True)
        self.pod_box.returnPressed.connect(lambda: self.pod_search(self.pod_box.text()))
        row.addWidget(self.pod_box, 1)
        v.addLayout(row)
        self.pod_info = QLabel("", objectName="dim")
        v.addWidget(self.pod_info)
        self.pod_list = TrackList(self.art, show_album=False)
        v.addWidget(self.pod_list, 1)
        self.pages["podcasts"] = w
        # liked, downloads, files, playlist
        for key, title, sub in [("liked", "Liked songs", "Songs and stations you've liked. Press ♡ on anything."),
                                ("downloads", "Downloads", f"Songs saved to play offline, in {downloads_dir()}."),
                                ("files", "Your files", "Music files on this PC."),
                                ("playlist", "Playlist", ""), ("folder", "Album", "")]:
            w, v = self._page(title, sub)
            bar = QHBoxLayout()
            play = QPushButton("▶  Play", objectName="primary")
            shuf = QPushButton("⤮  Shuffle", objectName="pill")
            bar.addWidget(play)
            bar.addWidget(shuf)
            if key == "folder":
                self.sub_btn = QPushButton("＋  Follow", objectName="pill")
                self.sub_btn.clicked.connect(self.toggle_follow)
                bar.addWidget(self.sub_btn)
            if key == "files":
                folder = QPushButton("Choose folders…", objectName="pill")
                folder.clicked.connect(self.choose_folders)
                bar.addWidget(folder)
                rescan = QPushButton("Look again", objectName="pill")
                rescan.clicked.connect(self.refresh_local)
                bar.addWidget(rescan)
            bar.addStretch()
            v.addLayout(bar)
            lst = TrackList(self.art)
            v.addWidget(lst, 1)
            info = QLabel("", objectName="dim")
            info.setWordWrap(True)
            v.addWidget(info)
            play.clicked.connect(lambda _=False, l=lst: self.play_list(l.tracks, 0, shuffle=False))
            shuf.clicked.connect(lambda _=False, l=lst: self.play_list(l.tracks, 0, shuffle=True))
            w.list, w.info = lst, info
            self.pages[key] = w
        for w in self.pages.values():
            self.stack.addWidget(w)
        self.refresh_playlists()

    def _wire(self) -> None:
        for lst in self.findChildren(TrackList):
            lst.play_from.connect(self.play_list)
            lst.menu_for.connect(self.fill_menu)
        for c in (self.recent_cards, self.top_cards):
            c.play_from.connect(self.play_list)
        p = self.player
        p.track_changed.connect(self._on_track)
        p.position.connect(self._on_position)
        p.playing.connect(lambda on: self.play_btn.setText("⏸" if on else "▶"))
        p.message.connect(self._status)
        p.ended.connect(lambda: self.next(auto=True))
        self.play_btn.clicked.connect(p.toggle)
        self.next_btn.clicked.connect(lambda: self.next())
        self.prev_btn.clicked.connect(self.previous)
        self.shuffle_btn.toggled.connect(self._shuffle)
        self.repeat_btn.clicked.connect(self._repeat)
        self.seek.sliderPressed.connect(lambda: setattr(self, "dragging", True))
        self.seek.sliderReleased.connect(self._seek_done)
        self.volume.valueChanged.connect(self._volume)
        self.lyrics_btn.toggled.connect(lambda on: self._panel(0, on))
        self.queue_btn.toggled.connect(lambda on: self._panel(1, on))
        self.dl_btn.clicked.connect(lambda: self.player.track and self.download([self.player.track]))
        self.queue.shuffle = self.lib.get("shuffle", False)
        self.queue.repeat = self.lib.get("repeat", OFF)
        self.shuffle_btn.setChecked(self.queue.shuffle)
        self._show_repeat()

    def _keys(self) -> None:
        for seq, fn in [(Qt.Key_Space, self._space), ("Ctrl+Right", lambda: self.next()), ("Ctrl+Left", self.previous),
                        ("Ctrl+F", lambda: (self.go("search"), self.search_box.setFocus())),
                        ("Ctrl+L", self.toggle_like), ("Ctrl+Up", lambda: self.volume.setValue(self.volume.value() + 5)),
                        ("Ctrl+Down", lambda: self.volume.setValue(self.volume.value() - 5))]:
            QShortcut(QKeySequence(seq), self, fn)
        menu = self.menuBar()
        menu.setStyleSheet(f"QMenuBar {{ background: #0c0e12; color: {DIM}; }}")
        m = menu.addMenu("&Music")
        for text, fn in [("Import playlist link…", self.import_playlist), ("Choose music folders…", self.choose_folders),
                         ("Clear listening history", self.clear_history)]:
            a = QAction(text, self)
            a.triggered.connect(fn)
            m.addAction(a)
        m.addSeparator()
        self.yt_action = QAction("Play songs from YouTube", self, checkable=True)
        self.yt_action.setChecked(self.youtube_on())
        self.yt_action.toggled.connect(self.set_youtube)
        m.addAction(self.yt_action)
        m.addSeparator()
        a = QAction("About Future Music", self)
        a.triggered.connect(self.about)
        m.addAction(a)
        a = QAction("Quit", self)
        a.setShortcut(QKeySequence.Quit)
        a.triggered.connect(self.close)
        m.addAction(a)

    def youtube_on(self) -> bool:
        return bool(self.lib.get("youtube", True))

    def set_youtube(self, on: bool) -> None:
        if on and not self.youtube_on():
            if QMessageBox.question(self, "Songs from YouTube", YOUTUBE_WARNING) != QMessageBox.Yes:
                self.yt_action.blockSignals(True)
                self.yt_action.setChecked(False)
                self.yt_action.blockSignals(False)
                return
        self.lib.set("youtube", bool(on))
        self._status("Songs from YouTube are on." if on else "Songs from YouTube are off.")

    def _space(self) -> None:
        if isinstance(QApplication.focusWidget(), QLineEdit):
            return
        self.player.toggle()

    # ------------------------------------------------------------ pages
    @staticmethod
    def _greeting() -> str:
        h = time.localtime().tm_hour
        return "Good morning" if h < 12 else "Good afternoon" if h < 18 else "Good evening"

    def go(self, key: str) -> None:
        self.page_key = key
        if key.startswith("pl:"):
            pid = int(key[3:])
            w = self.pages["playlist"]
            w.title_label.setText(self.lib.playlist_name(pid))
            w.list.set_tracks(self.lib.playlist(pid))
            w.info.setText("" if w.list.tracks else "This playlist is empty. Right-click any song and choose Add to playlist.")
            self.stack.setCurrentWidget(w)
            for b in self.navs.values():
                b.setAutoExclusive(False)
                b.setChecked(False)
                b.setAutoExclusive(True)
            return
        self.pl_list.clearSelection()
        if key in self.navs:
            self.navs[key].setChecked(True)
        if key == "home":
            self.home_title.setText(self._greeting())
            recent, top = self.lib.recent(20), self.lib.most_played(20)
            self.recent_cards.set_tracks(recent)
            self.top_cards.set_tracks(top)
            self.home_empty.setVisible(not recent)
        elif key == "liked":
            w = self.pages["liked"]
            w.list.set_tracks(self.lib.liked())
            w.info.setText("" if w.list.tracks else "Nothing liked yet.")
        elif key == "downloads":
            w = self.pages["downloads"]
            w.info.setText("Looking…")
            self.jobs.run(scan, lambda res, err: (w.list.set_tracks(res or []),
                                                  w.info.setText("" if res else "No downloads yet. Right-click a song and choose Download.")),
                          [downloads_dir()])
        elif key == "files":
            self._show_local()
        elif key == "radio" and not self.radio_list.tracks:
            self.radio_search()
        elif key == "podcasts" and not self.pod_box.text().strip():
            shows = self.followed()
            self.pod_list.set_tracks(shows)
            self.pod_info.setText(f"Shows you follow ({len(shows)})" if shows else
                                  "You don't follow any shows yet. Search for one and press Follow.")
        self.stack.setCurrentWidget(self.pages[key])

    def refresh_local(self) -> None:
        self.pages["files"].info.setText("Looking for music files…")

        def done(res, err):
            self.local = res or []
            if self.page_key == "files":
                self._show_local()
        self.jobs.run(scan, done, self.folders)

    def _show_local(self) -> None:
        w = self.pages["files"]
        w.list.set_tracks(self.local)
        where = ", ".join(str(f) for f in self.folders)
        w.info.setText(f"{len(self.local)} songs in {where}." if self.local else
                       f"No music files found in {where}. Choose folders to add more.")

    def choose_folders(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        d = QFileDialog.getExistingDirectory(self, "Add a music folder", str(music_dir()))
        if not d:
            return
        p = Path(d)
        if p not in self.folders:
            self.folders.append(p)
            self.lib.set("folders", [str(f) for f in self.folders])
        self.go("files")
        self.refresh_local()

    # ------------------------------------------------------------ searching
    def search(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if text.startswith(("http://", "https://")) and ("list=" in text or "/playlist" in text):
            self.import_playlist(text)
            return
        self.go("search")
        self.search_box.setText(text)
        low = text.lower()
        mine = [t for t in self.local if low in f"{t.title} {t.artist} {t.album}".lower()][:10]
        self.search_list.set_tracks(mine)
        self.search_info.setText("Searching…")
        got = {"yt": [] if self.youtube_on() else None, "archive": None, "errors": []}
        if not self.youtube_on():
            got["yt"] = []

        def show():
            if self.search_box.text().strip() != text:
                return
            yt, ar = got["yt"] or [], got["archive"] or []
            self.search_list.set_tracks(mine + yt + ar)
            waiting = (self.youtube_on() and got.get("yt_done") is None) or got["archive"] is None
            parts = []
            if mine:
                parts.append(f"{len(mine)} from your files")
            if yt:
                parts.append(f"{len(yt)} from YouTube")
            if ar:
                parts.append(f"{len(ar)} free album{'s' if len(ar) != 1 else ''} from the Internet Archive")
            if waiting:
                self.search_info.setText(("Searching… " + ", ".join(parts)) if parts else "Searching…")
            elif parts:
                line = ", ".join(parts)
                self.search_info.setText(line[0].upper() + line[1:] + ".")
            else:
                self.search_info.setText(got["errors"][0] if got["errors"] else "No results. Try other words.")

        def yt_done(res, err):
            got["yt_done"] = True
            got["yt"] = res or []
            if err:
                got["errors"].append(friendly(err))
            show()

        def ar_done(res, err):
            got["archive"] = res or []
            if err:
                got["errors"].append(friendly(err))
            show()
        if self.youtube_on():
            self.jobs.run(self.online.search, yt_done, text)
        self.jobs.run(self.archive.search, ar_done, text)

    def import_playlist(self, url: str = "") -> None:
        if not url:
            url, ok = QInputDialog.getText(self, "Import a playlist", "Paste the link to a public playlist:")
            if not ok or not url.strip():
                return
        url = url.strip()
        if not self.youtube_on():
            self._status("Importing YouTube playlists needs songs from YouTube turned on, in the Music menu.")
            return
        self._status("Importing playlist…")

        def done(res, err):
            if err or not res or not res[1]:
                self._status(friendly(err) if err else "That playlist is empty or private.")
                return
            name, tracks = res
            pid = self.lib.new_playlist(name, tracks)
            self.refresh_playlists()
            self.go(f"pl:{pid}")
            self._status(f"Imported {len(tracks)} songs into “{name}”.")
        self.jobs.run(self.online.playlist, done, url)

    def radio_search(self, name: str = "", tag: str = "") -> None:
        self.radio_info.setText("Finding stations…")
        code = self.country.currentData()

        def done(res, err):
            if err:
                self.radio_info.setText(friendly(err))
                return
            self.radio_list.set_tracks(res or [])
            self.radio_info.setText(f"{len(res)} stations" if res else "No stations found.")
        if not name and not tag and not code:
            self.jobs.run(self.radio.top, done)
        else:
            self.jobs.run(self.radio.search, done, name, tag, code)

    # ------------------------------------------------------------ podcasts and albums
    def followed(self) -> list[Track]:
        return [Track.from_dict(d) for d in self.lib.get("podcasts", [])]

    def pod_search(self, text: str) -> None:
        text = text.strip()
        if not text:
            self.go("podcasts")
            return
        if text.startswith(("http://", "https://")):
            self.open_folder(Track("podcast", text, "Podcast", "", "", 0, "", {"folder": True}))
            return
        self.pod_info.setText("Searching…")

        def done(res, err):
            if err:
                self.pod_info.setText(friendly(err))
                return
            self.pod_list.set_tracks(res or [])
            self.pod_info.setText(f"{len(res)} shows. Double-click one to see its episodes." if res else "No shows found.")
        self.jobs.run(self.pods.search, done, text)

    def open_folder(self, folder: Track) -> None:
        """Show the songs in an Internet Archive album, or the episodes of a podcast."""
        self.folder_track = folder
        self.page_key = "folder"
        w = self.pages["folder"]
        w.title_label.setText(folder.title)
        w.list.set_tracks([])
        w.info.setText("Loading…")
        pod = folder.source == "podcast"
        self.sub_btn.setVisible(True)
        self._show_follow()
        self.stack.setCurrentWidget(w)
        fn = self.pods.open if pod else self.archive.open

        def done(res, err):
            if self.folder_track is not folder:
                return
            if err:
                w.info.setText(friendly(err))
                return
            res = res or []
            if pod and res and folder.title == "Podcast":
                folder.title, folder.artist, folder.art = res[0].album, res[0].artist, res[0].art
                w.title_label.setText(folder.title)
            w.list.set_tracks(res)
            w.info.setText(("Free to play and download, from the Internet Archive." if not pod else
                            f"{len(res)} episodes, newest first.") if res else "Nothing to play here.")
        self.jobs.run(fn, done, folder)

    def _show_follow(self) -> None:
        f = self.folder_track
        if not f:
            return
        if f.source == "podcast":
            on = any(t.ref == f.ref for t in self.followed())
            self.sub_btn.setText("✓  Following" if on else "＋  Follow")
        else:
            self.sub_btn.setText("＋  Save as playlist")

    def toggle_follow(self) -> None:
        f = self.folder_track
        if not f:
            return
        if f.source == "podcast":
            shows = self.followed()
            if any(t.ref == f.ref for t in shows):
                shows = [t for t in shows if t.ref != f.ref]
                self._status(f"Stopped following {f.title}.")
            else:
                shows.append(Track("podcast", f.ref, f.title, f.artist, f.album, 0, f.art, {"folder": True}))
                self._status(f"Following {f.title}. Find it under Podcasts.")
            self.lib.set("podcasts", [t.to_dict() for t in shows])
            self._show_follow()
        else:
            tracks = self.pages["folder"].list.tracks
            if tracks:
                self.lib.new_playlist(f.title, tracks)
                self.refresh_playlists()
                self._status(f"Saved “{f.title}” as a playlist.")

    # ------------------------------------------------------------ playing
    def play_list(self, tracks: list, index: int, shuffle: bool | None = None) -> None:
        if not tracks:
            return
        if shuffle is None and 0 <= index < len(tracks) and tracks[index].extra.get("folder"):
            self.open_folder(tracks[index])
            return
        pick = tracks[index] if 0 <= index < len(tracks) else None
        tracks = [t for t in tracks if not t.extra.get("folder")]
        if not tracks:
            return
        index = tracks.index(pick) if pick in tracks else 0
        if shuffle is not None:
            self.shuffle_btn.setChecked(shuffle)
        t = self.queue.play(list(tracks), index if shuffle is not True else self.queue.rng.randrange(len(tracks)))
        if t:
            self.player.load(t)
        self._show_queue()

    def next(self, auto: bool = False) -> None:
        t = self.queue.next(auto=auto)
        if t is None:
            self.player.stop()
            self.play_btn.setText("▶")
            return
        self.player.load(t)
        self._show_queue()

    def previous(self) -> None:
        if self.player.mp.position() > 4000:
            self.player.seek(0)
            return
        t = self.queue.previous()
        if t:
            self.player.load(t)
            self._show_queue()

    def _jump(self, n: int) -> None:
        t = self.queue.jump(n)
        if t:
            self.player.load(t)
            self._show_queue()

    def _shuffle(self, on: bool) -> None:
        self.queue.set_shuffle(on)
        self.lib.set("shuffle", on)
        self._show_queue()

    def _repeat(self) -> None:
        self.queue.cycle_repeat()
        self.lib.set("repeat", self.queue.repeat)
        self._show_repeat()

    def _show_repeat(self) -> None:
        r = self.queue.repeat
        self.repeat_btn.setChecked(r != OFF)
        self.repeat_btn.setText("↻¹" if r == ONE else "↻")
        self.repeat_btn.setToolTip({OFF: "Repeat: off", ALL: "Repeat: all", ONE: "Repeat: this song"}[r])

    def _volume(self, v: int) -> None:
        self.player.set_volume(v / 100)
        self.lib.set("volume", v / 100)

    def _seek_done(self) -> None:
        self.dragging = False
        d = self.player.duration()
        if d > 0:
            self.player.seek(self.seek.value() / 1000 * d)

    def _on_track(self, t: Track) -> None:
        self.now_title.setText(t.title)
        self.now_artist.setText(t.artist or {"radio": "Live radio", "local": "On this PC"}.get(t.source, ""))
        self.setWindowTitle(f"{t.title} — {t.artist} · {APP}" if t.artist else f"{t.title} · {APP}")
        self.art.get(t, 60, self.now_art.setPixmap)
        self.like_btn.setChecked(self.lib.is_liked(t))
        self.like_btn.setText("♥" if self.like_btn.isChecked() else "♡")
        self.dl_btn.setEnabled(t.source in SAVABLE)
        live = t.source == "radio" or t.extra.get("live")
        self.seek.setEnabled(not live)
        self.t_end.setText("LIVE" if live else fmt_time(t.duration))
        self.t_now.setText("0:00")
        self.seek.setValue(0)
        self.lib.played(t)
        self._load_lyrics(t)
        upcoming = self.queue.upcoming()
        self.player.prefetch(upcoming[0] if upcoming else None)

    def _on_position(self, sec: float, dur: float) -> None:
        self.t_now.setText(fmt_time(sec))
        if dur > 0 and self.seek.isEnabled():
            self.t_end.setText(fmt_time(dur))
            if not self.dragging:
                self.seek.setValue(int(sec / dur * 1000))
        if self.lyric_lines:
            i = line_at(self.lyric_lines, sec)
            if i != self.lyric_at:
                self._highlight(i)

    def _status(self, msg: str) -> None:
        if msg:
            self.statusBar().showMessage(msg, 0 if msg.endswith("…") else 6000)
        else:
            self.statusBar().clearMessage()

    # ------------------------------------------------------------ lyrics and queue panel
    def _panel(self, tab: int, on: bool) -> None:
        other = self.queue_btn if tab == 0 else self.lyrics_btn
        if on:
            other.blockSignals(True)
            other.setChecked(False)
            other.blockSignals(False)
            self.tabs.setCurrentIndex(tab)
            self.right.show()
        else:
            self.right.hide()

    def _load_lyrics(self, t: Track) -> None:
        self.lyric_lines, self.lyric_at = [], -1
        self.lyric_view.clear()
        if t.source in ("radio", "podcast"):
            self._lyric_message("Lyrics aren't available for radio and podcasts.")
            return
        self._lyric_message("Looking for lyrics…")
        key = t.key

        def done(res, err):
            if not self.player.track or self.player.track.key != key:
                return
            self.lyric_view.clear()
            if err:
                self._lyric_message(friendly(err))
            elif not res:
                self._lyric_message("No lyrics found for this song.")
            elif res.get("instrumental"):
                self._lyric_message("♪ Instrumental ♪")
            elif res.get("synced"):
                self.lyric_lines = res["synced"]
                for _sec, line in self.lyric_lines:
                    it = QListWidgetItem(line or "♪")
                    it.setForeground(QColor(DIM))
                    f = QFont()
                    f.setPixelSize(19)
                    f.setBold(True)
                    it.setFont(f)
                    self.lyric_view.addItem(it)
                self._lyric_message("Lyrics from LRCLIB · click a line to jump to it", top=False)
            else:
                for line in res.get("plain", "").splitlines():
                    self.lyric_view.addItem(line)
                self._lyric_message("These lyrics aren't synced. Lyrics from LRCLIB", top=False)
        self.jobs.run(self.lyr.find, done, t)

    def _lyric_message(self, text: str, top: bool = True) -> None:
        it = QListWidgetItem(text)
        it.setForeground(QColor(DIM))
        it.setFlags(Qt.NoItemFlags)
        if top:
            self.lyric_view.insertItem(0, it)
        else:
            self.lyric_view.addItem(it)

    def _highlight(self, i: int) -> None:
        if 0 <= self.lyric_at < self.lyric_view.count():
            self.lyric_view.item(self.lyric_at).setForeground(QColor(DIM))
        self.lyric_at = i
        if 0 <= i < len(self.lyric_lines):
            it = self.lyric_view.item(i)
            it.setForeground(QColor(TEXT))
            self.lyric_view.scrollToItem(it, QAbstractItemView.PositionAtCenter)

    def _lyric_clicked(self, it: QListWidgetItem) -> None:
        i = self.lyric_view.row(it)
        if 0 <= i < len(self.lyric_lines):
            self.player.seek(self.lyric_lines[i][0])

    def _show_queue(self) -> None:
        self.queue_view.clear()
        for t in self.queue.upcoming()[:200]:
            it = QListWidgetItem(f"{t.title}\n{t.artist}" if t.artist else t.title)
            self.queue_view.addItem(it)
            self.art.get(t, 36, lambda pix, it=it: it.setIcon(QIcon(pix)))
        if not self.queue_view.count():
            it = QListWidgetItem("Nothing up next. Right-click a song and choose Add to queue.")
            it.setFlags(Qt.NoItemFlags)
            it.setForeground(QColor(DIM))
            self.queue_view.addItem(it)

    def _queue_menu(self, pos) -> None:
        it = self.queue_view.itemAt(pos)
        if it is None or not it.flags():
            return
        n = self.queue_view.row(it)
        m = QMenu(self)
        m.addAction("Play now", lambda: self._jump(n))
        m.addAction("Move to top", lambda: (self.queue.move_upcoming(n, 0), self._show_queue()))
        m.addAction("Remove from queue", lambda: (self.queue.remove_upcoming(n), self._show_queue()))
        m.addSeparator()
        m.addAction("Clear queue", lambda: (self.queue.clear_upcoming(), self._show_queue()))
        m.exec(self.queue_view.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------ song menu, likes, playlists, downloads
    def fill_menu(self, menu: QMenu, tracks: list, index: int) -> None:
        one = tracks[0]
        menu.addAction("Play next", lambda: (self.queue.add_next(tracks), self._after_add(tracks, "next")))
        menu.addAction("Add to queue", lambda: (self.queue.add(tracks), self._after_add(tracks, "queue")))
        menu.addSeparator()
        liked = self.lib.is_liked(one)
        menu.addAction("Remove from Liked songs" if liked else "Add to Liked songs",
                       lambda: self._like_many(tracks, not liked))
        sub = menu.addMenu("Add to playlist")
        sub.addAction("New playlist…", lambda: self.new_playlist(tracks))
        pls = self.lib.playlists()
        if pls:
            sub.addSeparator()
        for pid, name, _n in pls:
            sub.addAction(name, lambda pid=pid, name=name: (self.lib.add(pid, tracks), self.refresh_playlists(),
                                                             self._status(f"Added to “{name}”.")))
        if self.page_key.startswith("pl:"):
            pid = int(self.page_key[3:])
            menu.addAction("Remove from this playlist", lambda: self._remove_from_playlist(pid, index))
        online = [t for t in tracks if t.source in SAVABLE and not t.extra.get("folder")]
        if online:
            menu.addSeparator()
            menu.addAction("Download for offline", lambda: self.download(online))
        if one.source == "local":
            menu.addSeparator()
            menu.addAction("Show in folder", lambda: self._open(Path(one.ref).parent))

    def _after_add(self, tracks: list, where: str) -> None:
        if self.player.track is None and self.queue.current:
            self.player.load(self.queue.current)
        self._show_queue()
        n = len(tracks)
        self._status(f"{n} song{'s' if n > 1 else ''} will play next." if where == "next"
                     else f"Added {n} song{'s' if n > 1 else ''} to the queue.")

    def _like_many(self, tracks: list, on: bool) -> None:
        for t in tracks:
            self.lib.like(t, on)
        if self.player.track and self.player.track.key in {t.key for t in tracks}:
            self.like_btn.setChecked(on)
            self.like_btn.setText("♥" if on else "♡")
        if self.page_key == "liked":
            self.go("liked")
        self._status("Added to Liked songs." if on else "Removed from Liked songs.")

    def toggle_like(self) -> None:
        t = self.player.track
        if not t:
            self.like_btn.setChecked(False)
            return
        self._like_many([t], not self.lib.is_liked(t))

    def refresh_playlists(self) -> None:
        self.pl_list.clear()
        for pid, name, n in self.lib.playlists():
            it = QListWidgetItem(f"{name}")
            it.setToolTip(f"{n} songs")
            it.setData(Qt.UserRole, pid)
            self.pl_list.addItem(it)

    def new_playlist(self, tracks: list | None = None) -> None:
        name, ok = QInputDialog.getText(self, "New playlist", "Name:", text="My playlist")
        if not ok:
            return
        pid = self.lib.new_playlist(name, list(tracks or []))
        self.refresh_playlists()
        if tracks:
            self._status(f"Made “{name}” with {len(tracks)} songs.")
        else:
            self.go(f"pl:{pid}")

    def _playlist_menu(self, pos) -> None:
        it = self.pl_list.itemAt(pos)
        if it is None:
            return
        pid = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction("Play", lambda: self.play_list(self.lib.playlist(pid), 0))
        m.addAction("Rename…", lambda: self._rename(pid))
        m.addAction("Download all for offline",
                    lambda: self.download([t for t in self.lib.playlist(pid) if t.source in SAVABLE]))
        m.addSeparator()
        m.addAction("Delete playlist", lambda: self._delete(pid))
        m.exec(self.pl_list.viewport().mapToGlobal(pos))

    def _rename(self, pid: int) -> None:
        name, ok = QInputDialog.getText(self, "Rename playlist", "Name:", text=self.lib.playlist_name(pid))
        if ok:
            self.lib.rename_playlist(pid, name)
            self.refresh_playlists()
            if self.page_key == f"pl:{pid}":
                self.go(self.page_key)

    def _delete(self, pid: int) -> None:
        name = self.lib.playlist_name(pid)
        if QMessageBox.question(self, "Delete playlist", f"Delete “{name}”? The songs themselves stay.") == QMessageBox.Yes:
            self.lib.delete_playlist(pid)
            self.refresh_playlists()
            if self.page_key == f"pl:{pid}":
                self.go("home")

    def _remove_from_playlist(self, pid: int, index: int) -> None:
        self.lib.remove_at(pid, index)
        self.refresh_playlists()
        self.go(f"pl:{pid}")

    def download(self, tracks: list) -> None:
        todo = [t for t in tracks if t.source in SAVABLE and not t.extra.get("folder") and not self.lib.downloaded(t)
                and t.key not in self.downloading and (t.source != "online" or self.youtube_on())]
        if not todo:
            self._status("Already downloaded." if tracks else "")
            return
        for t in todo:
            self.downloading.add(t.key)
        folder = downloads_dir()
        total = len(todo)

        def work():
            saved, failed = [], []
            for i, t in enumerate(todo):
                try:
                    path = self.online.download(t, folder) if t.source == "online" else download_url(t, folder)
                    saved.append((t, path))
                except Exception as e:
                    failed.append((t, e))
            return saved, failed

        def done(res, err):
            for t in todo:
                self.downloading.discard(t.key)
            if err:
                self._status(friendly(err))
                return
            saved, failed = res
            for t, path in saved:
                self.lib.mark_downloaded(t, path)
            msg = f"Downloaded {len(saved)} of {total} song{'s' if total > 1 else ''} to {folder}."
            if failed:
                msg += f" {len(failed)} failed: {friendly(failed[0][1])}"
            self._status(msg)
            if self.page_key == "downloads":
                self.go("downloads")
        self._status(f"Downloading {total} song{'s' if total > 1 else ''}…")
        self.jobs.run(work, done)

    def clear_history(self) -> None:
        if QMessageBox.question(self, "Clear history", "Forget what you've played? Liked songs and playlists stay.") == QMessageBox.Yes:
            self.lib.clear_history()
            self.go("home")

    def about(self) -> None:
        QMessageBox.about(self, "About Future Music",
                          f"<b>Future Music {__version__}</b><p>Part of Future OS. No account, no adverts, no API keys.</p>"
                          "<p>Free music comes from the Internet Archive, radio stations from the community directory at "
                          "radio-browser.info, podcasts from their own public feeds (found with the iTunes directory), "
                          "and lyrics from LRCLIB. Songs from YouTube, if you turn them on, use yt-dlp.</p>"
                          "<p>Please only download music you have the right to keep.</p>")

    @staticmethod
    def _open(path: Path) -> None:
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def closeEvent(self, e) -> None:
        self.player.stop()
        self.jobs.shutdown()
        self.lib.close()
        super().closeEvent(e)


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setDesktopFileName("future-music")
    _look.apply(app, ACCENT, True)
    w = MusicWindow()
    w.show()
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    files = [Path(a) for a in args if Path(a).is_file()]
    if files:
        from .sources import read_tags
        w.play_list([read_tags(f) for f in files], 0)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
