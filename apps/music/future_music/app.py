"""Future Music: search, stream and download music, listen to radio and your own files, with synced lyrics.

No accounts, no API keys. Online songs come through yt-dlp, radio from radio-browser.info, lyrics from LRCLIB.
"""
from __future__ import annotations

import hashlib
import json
from html import escape
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtGui import (QAction, QColor, QFont, QIcon, QKeySequence, QPainter, QPainterPath, QPixmap,
                           QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QSlider, QStackedWidget, QTabWidget, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import __version__
from . import look as _look
from .engine import BANDS, PRESETS, filter_chain, make_engine
from .icons import icon, pixmap
from .mpris import Mpris
from .library import Library, downloads_dir, music_dir
from .queue import ALL, ONE, OFF, Queue
from .sources import (Archive, Lyrics, Online, Podcasts, Radio, Track, cover_bytes, download_url, fmt_time,
                      line_at, parse_m3u, read_tags, safe_name, scan, write_m3u)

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
QMainWindow, QWidget#main, QDialog {{ background: {BG}; color: {TEXT}; }}
QCheckBox {{ color: {TEXT}; }}
QComboBox QAbstractItemView {{ background: {CARD}; color: {TEXT}; selection-background-color: {ACCENT};
                              selection-color: #111; border: 1px solid #2c313b; }}
QDialogButtonBox QPushButton {{ background: {CARD}; color: {TEXT}; border: 1px solid #2c313b; border-radius: 6px; padding: 6px 16px; }}
QDialogButtonBox QPushButton:default {{ background: {ACCENT}; color: #111; border: none; }}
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


def placeholder(size: int, kind: str = "music", colour: str = "#2a2f3a") -> QPixmap:
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(colour))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(0, 0, size, size, 8, 8)
    g = max(12, int(size * 0.45))
    p.drawPixmap((size - g) // 2, (size - g) // 2, pixmap(kind, DIM, g, 2.0))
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
        kind = {"radio": "radio", "podcast": "podcast", "archive": "album"}.get(t.source, "music")
        if t.extra.get("folder") and t.source == "online":
            kind = "album"
        cb(placeholder(size, kind))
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
    """Plays songs through two audio engines, so one song can fade into the next.
    Online songs are looked up first (on a worker); local, radio, free-album and podcast links play directly."""
    track_changed = Signal(object)
    position = Signal(float, float)       # seconds, duration
    playing = Signal(bool)
    message = Signal(str)
    ended = Signal()

    def __init__(self, online: Online, library: Library, jobs: Jobs, parent=None, youtube=lambda: True,
                 engines: tuple | None = None) -> None:
        super().__init__(parent)
        self.online, self.library, self.jobs = online, library, jobs
        self.engines = list(engines or (make_engine(self), make_engine(self)))
        self.cur = self.engines[0]
        for e in self.engines:
            e.position.connect(lambda sec, e=e: e is self.cur and self.position.emit(sec, self.duration()))
            e.playing.connect(lambda on, e=e: e is self.cur and self.playing.emit(on))
            e.ended.connect(lambda e=e: e is self.cur and not self.fading and self.ended.emit())
            e.failed.connect(lambda text, e=e: e is self.cur and self._error(text))
        self.track: Track | None = None
        self.token = 0
        self.urls: dict[str, tuple[str, dict, float]] = {}   # stream address cache; they expire after a few hours
        self.retried = False
        self.youtube = youtube
        self.vol = 0.8
        self.fading = False
        self.fade = QTimer(self)
        self.fade.setInterval(50)
        self.fade.timeout.connect(self._fade_step)
        self.fade_from = None
        self.fade_t0 = 0.0
        self.fade_len = 0.0

    @property
    def has_filters(self) -> bool:
        return self.cur.has_filters

    def duration(self) -> float:
        d = self.cur.duration()
        return d if d > 0 else float(self.track.duration if self.track else 0)

    def time(self) -> float:
        return self.cur.time()

    def is_playing(self) -> bool:
        return self.cur.is_playing()

    def set_volume(self, v: float) -> None:
        self.vol = max(0.0, min(1.0, v))
        if not self.fading:
            self.cur.set_volume(self.vol)

    def set_filters(self, af: str) -> None:
        for e in self.engines:
            e.set_filters(af)

    # ------------------------------------------------------------ choosing what to open
    def ready(self, t: Track) -> tuple[str, dict] | None:
        """The address to open for a song right now, or None if it still has to be looked up."""
        saved = self.library.downloaded(t)
        if saved:
            return str(saved), {}
        if t.source == "local":
            return t.ref, {}
        if t.source in ("radio", "archive", "podcast"):
            return t.ref, {}
        hit = self.urls.get(t.key)
        if hit and time.time() - hit[2] < 3 * 3600:
            return hit[0], hit[1]
        return None

    def load(self, t: Track, start: bool = True) -> None:
        self._stop_fade()
        self.token += 1
        token = self.token
        self.track = t
        self.retried = False
        self.cur.stop()
        self.cur.set_volume(self.vol)
        self.track_changed.emit(t)
        addr = self.ready(t)
        if addr:
            self.cur.load(addr[0], addr[1], start)
            return
        if not self.youtube():
            self.message.emit("Songs from YouTube are turned off. Turn them on in the Music menu.")
            self.playing.emit(False)
            QTimer.singleShot(1500, lambda: token == self.token and self.ended.emit())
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
            self.urls[t.key] = (res[0], res[1], time.time())
            self.cur.load(res[0], res[1], start)
            self.message.emit("")
        self.jobs.run(self.online.stream, done, t)

    def prefetch(self, t: Track | None) -> None:
        """Look up the next online song early, so it starts (or fades in) straight away."""
        if not t or t.source != "online" or not self.youtube() or self.ready(t):
            return

        def done(res, err):
            if res:
                self.urls[t.key] = (res[0], res[1], time.time())
        self.jobs.run(self.online.stream, done, t)

    # ------------------------------------------------------------ crossfade
    def crossfade_to(self, t: Track, seconds: float) -> bool:
        """Start the next song quietly on the other engine and fade between them. False if it isn't ready yet."""
        addr = self.ready(t)
        if not addr or self.fading or len(self.engines) < 2:
            return False
        old = self.cur
        new = self.engines[1] if old is self.engines[0] else self.engines[0]
        self.token += 1
        self.track = t
        self.retried = False
        new.set_volume(0.0)
        new.load(addr[0], addr[1], True)
        self.fading, self.fade_from, self.cur = True, old, new
        self.fade_t0, self.fade_len = time.monotonic(), max(1.0, seconds)
        self.fade.start()
        self.track_changed.emit(t)
        return True

    def fade_out(self, seconds: float = 8.0) -> None:
        """Turn the music down slowly, then pause (for the sleep timer)."""
        self._stop_fade()
        self.fade_from, self.fading = None, True
        start = self.vol
        t0 = time.monotonic()
        timer = QTimer(self)
        timer.setInterval(100)

        def step():
            k = min(1.0, (time.monotonic() - t0) / max(0.5, seconds))
            self.cur.set_volume(start * (1 - k))
            if k >= 1.0:
                timer.stop()
                timer.deleteLater()
                self.fading = False
                if self.cur.is_playing():
                    self.cur.pause()
                self.cur.set_volume(self.vol)
        timer.timeout.connect(step)
        timer.start()

    def _fade_step(self) -> None:
        k = min(1.0, (time.monotonic() - self.fade_t0) / self.fade_len)
        self.cur.set_volume(self.vol * k)
        if self.fade_from is not None:
            self.fade_from.set_volume(self.vol * (1 - k))
        if k >= 1.0:
            self._stop_fade()

    def _stop_fade(self) -> None:
        if self.fade.isActive():
            self.fade.stop()
        if self.fade_from is not None:
            self.fade_from.stop()
            self.fade_from = None
        if self.fading:
            self.fading = False
            self.cur.set_volume(self.vol)

    # ------------------------------------------------------------ errors and controls
    def _error(self, text: str) -> None:
        t = self.track
        if t and t.source == "online" and not self.retried and not self.library.downloaded(t):
            self.urls.pop(t.key, None)       # the address may have expired: look it up again
            pos = self.cur.time()
            self.load(t)
            self.retried = True
            if pos > 1:
                QTimer.singleShot(2000, lambda: self.cur.seek(pos))
            return
        self.message.emit(f"Can't play this: {text or 'unknown error'}")
        token = self.token
        QTimer.singleShot(2500, lambda: token == self.token and self.ended.emit())

    def toggle(self) -> None:
        if self.cur.is_playing():
            self.cur.pause()
            if self.fade_from is not None:
                self._stop_fade()
        elif self.track:
            self.cur.play()

    def seek(self, sec: float) -> None:
        self._stop_fade()
        self.cur.seek(sec)

    def stop(self) -> None:
        self.token += 1
        self._stop_fade()
        for e in self.engines:
            e.stop()

    def close(self) -> None:
        self.stop()
        for e in self.engines:
            e.close()


# ---------------------------------------------------------------- the window
# "play something relaxing": a search for YouTube, or a radio-browser tag when YouTube is off
MOODS = {"relaxing": {"search": "relaxing chill music", "tag": "chillout"},
         "chill": {"search": "chill vibes playlist", "tag": "chillout"},
         "calm": {"search": "calm piano music", "tag": "ambient"},
         "upbeat": {"search": "upbeat feel good songs", "tag": "pop"},
         "happy": {"search": "happy feel good songs", "tag": "pop"},
         "party": {"search": "party dance hits", "tag": "dance"},
         "workout": {"search": "workout motivation music", "tag": "dance"},
         "focus": {"search": "focus music for work", "tag": "ambient"},
         "study": {"search": "lofi study beats", "tag": "lofi"},
         "sleep": {"search": "sleep music ambient", "tag": "ambient"},
         "jazz": {"search": "jazz classics", "tag": "jazz"},
         "classical": {"search": "classical music masterpieces", "tag": "classical"},
         "rock": {"search": "rock classics", "tag": "rock"}}


def socket_path() -> str:
    """Where Future Music listens for the Orb and for files opened while it runs (only this user can reach it)."""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/future-music-{os.getuid()}"
    os.makedirs(run, mode=0o700, exist_ok=True)
    return os.path.join(run, "future-music.sock")


def send_command(msg: dict, timeout_ms: int = 3000) -> dict | None:
    """Ask a running Future Music to do something. None if it isn't running."""
    sock = QLocalSocket()
    sock.connectToServer(socket_path())
    if not sock.waitForConnected(timeout_ms):
        return None
    sock.write((json.dumps(msg) + "\n").encode())
    sock.flush()
    reply = None
    if sock.waitForReadyRead(timeout_ms) or sock.canReadLine():
        try:
            reply = json.loads(bytes(sock.readLine()).decode() or "{}")
        except ValueError:
            reply = {}
    sock.disconnectFromServer()
    return reply if reply is not None else {}


SMART = [("most", "Most played", "smart-most"), ("added", "Recently added", "smart-added"),
         ("lately", "Not played lately", "smart-lately"), ("liked-month", "Liked this month", "smart-liked")]
SMART_EMPTY = {"most": "Songs you play most show up here.",
               "added": "Songs you download or add to your Music folder show up here, newest first.",
               "lately": "Songs you used to play, but not in the last month, show up here.",
               "liked-month": "Songs you've liked in the last 30 days show up here."}


def nav_button(text: str, ic: str = "") -> QPushButton:
    b = QPushButton("  " + text)
    if ic:
        b.setIcon(icon(ic, DIM, TEXT, TEXT))
        b.setIconSize(QSize(20, 20))
    b.setObjectName("nav")
    b.setCheckable(True)
    b.setAutoExclusive(True)
    b.setCursor(Qt.PointingHandCursor)
    return b


def tool(ic: str, tip: str, checkable: bool = False, size: int = 20) -> QToolButton:
    b = QToolButton()
    b.setIcon(icon(ic, DIM, TEXT, ACCENT))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    b.setFixedSize(34, 34)
    return b


class MiniPlayer(QWidget):
    """A small window that stays on top: the cover, the song, and play/pause, previous and next."""

    def __init__(self, win: "MusicWindow") -> None:
        super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint)
        self.win = win
        self.setWindowTitle("Future Music · mini player")
        self.setWindowIcon(QIcon.fromTheme("future-music", icon("mini", ACCENT)))
        self.setObjectName("mini")
        self.setStyleSheet(STYLE + f"QWidget#mini {{ background: {PANEL}; }}")
        self.setFixedSize(360, 96)
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 10, 10, 10)
        self.cover = QLabel()
        self.cover.setFixedSize(72, 72)
        h.addWidget(self.cover)
        mid = QVBoxLayout()
        self.title = QLabel(objectName="title")
        self.title.setStyleSheet("font-weight: 600;")
        self.artist = QLabel(objectName="dim")
        mid.addWidget(self.title)
        mid.addWidget(self.artist)
        row = QHBoxLayout()
        self.prev = tool("previous", "Previous", size=18)
        self.play = tool("play", "Play or pause", size=20)
        self.play.setStyleSheet(f"background: {TEXT}; border-radius: 16px;")
        self.nxt = tool("next", "Next", size=18)
        self.back = tool("expand", "Back to the full window", size=16)
        self.like = tool("heart", "Like", size=18)
        for b in (self.prev, self.play, self.nxt, self.like):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(self.back)
        mid.addLayout(row)
        h.addLayout(mid, 1)
        self.prev.clicked.connect(win.previous)
        self.nxt.clicked.connect(win.next)
        self.play.clicked.connect(win.player.toggle)
        self.like.clicked.connect(lambda: (win.toggle_like(), self.sync()))
        self.back.clicked.connect(self._back)

    def _back(self) -> None:
        self.hide()
        self.win.showNormal()
        self.win.raise_()
        self.win.activateWindow()

    def sync(self) -> None:
        t = self.win.player.track
        fm = self.title.fontMetrics()
        self.title.setText(fm.elidedText(t.title if t else "Nothing playing", Qt.ElideRight, 250))
        self.artist.setText(fm.elidedText((t.artist or "") if t else "", Qt.ElideRight, 250))
        self.play.setIcon(icon("pause" if self.win.player.is_playing() else "play", "#111111"))
        liked = bool(t) and self.win.lib.is_liked(t)
        self.like.setIcon(icon("heart-filled" if liked else "heart", ACCENT if liked else DIM, TEXT))
        if t:
            self.win.art.get(t, 72, self.cover.setPixmap)
        else:
            self.cover.setPixmap(placeholder(72))


class MusicWindow(QMainWindow):
    def __init__(self, library: Library | None = None, online: Online | None = None, radio: Radio | None = None,
                 lyrics: Lyrics | None = None, folders: list[Path] | None = None, archive: Archive | None = None,
                 podcasts: Podcasts | None = None, engines: tuple | None = None, mpris: bool = True, serve: bool = False) -> None:
        super().__init__()
        self.setWindowTitle(APP)
        self.setWindowIcon(QIcon.fromTheme("future-music", QIcon.fromTheme("multimedia-audio-player")))
        scr = QApplication.primaryScreen()
        room = scr.availableGeometry() if scr else None
        if room is not None and (room.width() < 1300 or room.height() < 840):
            self.resize(min(1280, room.width()), min(820, room.height()))
            QTimer.singleShot(0, self.showMaximized)      # small screens: fill it, so the player bar shows
        else:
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
        self.player = Player(self.online, self.lib, self.jobs, self, youtube=self.youtube_on, engines=engines)
        self.radio_busy = False
        self.crossfade_secs = 0
        self.artist_name = ""
        self.sleep_timer = QTimer(self)
        self.sleep_timer.setSingleShot(True)
        self.sleep_timer.timeout.connect(self._sleep_now)
        self.sleep_at = 0.0
        self.mini = None
        self.server = None
        self.mpris = Mpris(self)
        self.mpris.command.connect(self._remote)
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
        self.apply_sound()
        self.go("home")
        self.refresh_local()
        if mpris:
            self.mpris.start()
        if serve:
            self.server = QLocalServer(self)
            QLocalServer.removeServer(socket_path())
            if self.server.listen(socket_path()):
                self.server.newConnection.connect(self._serve)
        if self.keep_liked_on():
            QTimer.singleShot(5000, self.sync_keep_liked)
        self.mpris.update(volume=self.player.vol, shuffle=self.queue.shuffle, loop=self.queue.repeat)

    # ------------------------------------------------------------ layout
    def _sidebar(self) -> QFrame:
        side = QFrame(objectName="side")
        side.setFixedWidth(230)
        v = QVBoxLayout(side)
        v.setContentsMargins(12, 18, 12, 12)
        v.setSpacing(2)
        logo = QHBoxLayout()
        mark = QLabel()
        app_icon = QIcon.fromTheme("future-music")
        mark.setPixmap(app_icon.pixmap(28, 28) if not app_icon.isNull() else pixmap("music", ACCENT, 26))
        logo.addWidget(mark)
        logo.addWidget(QLabel("<b style='font-size:17px'>Future Music</b>"))
        logo.addStretch()
        v.addLayout(logo)
        v.addSpacing(14)
        self.navs: dict[str, QPushButton] = {}
        for key, text, ic in [("home", "Home", "home"), ("search", "Search", "search"), ("radio", "Radio", "radio"),
                              ("podcasts", "Podcasts", "podcast"), ("liked", "Liked songs", "liked"),
                              ("downloads", "Downloads", "downloads"), ("files", "Your files", "folder")]:
            b = nav_button(text, ic)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.navs[key] = b
            v.addWidget(b)
        v.addSpacing(12)
        lab = QLabel("MADE FOR YOU", objectName="dim")
        lab.setStyleSheet("font-size: 11px; letter-spacing: 1px;")
        v.addWidget(lab)
        for key, text, ic in SMART:
            b = nav_button(text, ic)
            b.setStyleSheet("font-size: 13px; padding: 5px 14px;")
            b.clicked.connect(lambda _=False, k=key: self.go("smart:" + k))
            self.navs["smart:" + key] = b
            v.addWidget(b)
        v.addSpacing(12)
        row = QHBoxLayout()
        lab = QLabel("PLAYLISTS", objectName="dim")
        lab.setStyleSheet("font-size: 11px; letter-spacing: 1px;")
        row.addWidget(lab)
        row.addStretch()
        imp = tool("import", "Open a playlist file (.m3u)", size=16)
        imp.setFixedSize(26, 26)
        imp.clicked.connect(lambda: self.open_m3u())
        row.addWidget(imp)
        add = tool("plus", "New playlist", size=16)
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
        self.like_btn = tool("heart", "Like (Ctrl+L)", True)
        self.like_btn.setIcon(self._heart_icon())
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
        self.shuffle_btn = tool("shuffle", "Shuffle", True)
        self.prev_btn = tool("previous", "Previous (Ctrl+Left)", size=22)
        self.play_btn = tool("play", "Play or pause (Space)", size=22)
        self.play_btn.setIcon(icon("play", "#111111"))
        self.play_btn.setObjectName("play")
        self.play_btn.setFixedSize(40, 40)
        self.next_btn = tool("next", "Next (Ctrl+Right)", size=22)
        self.repeat_btn = tool("repeat", "Repeat: off", True)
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
        self.dl_btn = tool("download", "Download for offline")
        self.sound_btn = tool("equaliser", "Sound: equaliser, crossfade and even volume")
        self.lyrics_btn = tool("lyrics", "Lyrics", True)
        self.queue_btn = tool("queue", "Up next", True)
        self.mini_btn = tool("mini", "Mini player (Ctrl+M)")
        self.vol_icon = QLabel()
        self.vol_icon.setPixmap(pixmap("volume", DIM, 18))
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(110)
        self.volume.setAccessibleName("Volume")
        for w in (self.dl_btn, self.sound_btn, self.lyrics_btn, self.queue_btn, self.mini_btn, self.vol_icon,
                  self.volume):
            rt.addWidget(w)
        rw = QWidget()
        rw.setLayout(rt)
        rw.setFixedWidth(370)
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
                                ("playlist", "Playlist", ""), ("folder", "Album", ""), ("artist", "Artist", "")]:
            w, v = self._page(title, sub)
            bar = QHBoxLayout()
            play = QPushButton("Play", objectName="primary")
            play.setIcon(icon("play", "#111111"))
            shuf = QPushButton("Shuffle", objectName="pill")
            shuf.setIcon(icon("shuffle", TEXT))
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
            if key == "artist":
                radio = QPushButton("Artist radio", objectName="pill")
                radio.setIcon(icon("song-radio", TEXT))
                radio.clicked.connect(lambda: self.artist_name and self.song_radio(
                    Track("online", "", "", self.artist_name, "", 0, "", {})))
                bar.addWidget(radio)
            bar.addStretch()
            v.addLayout(bar)
            if key == "artist":
                self.artist_albums_label = QLabel("Albums", objectName="h2")
                v.addWidget(self.artist_albums_label)
                self.artist_albums = Cards(self.art)
                self.artist_albums.play_from.connect(lambda ts, i: self.open_folder(ts[i]))
                v.addWidget(self.artist_albums)
                v.addWidget(QLabel("Songs", objectName="h2"))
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
        p.playing.connect(lambda on: self.play_btn.setIcon(icon("pause" if on else "play", "#111111")))
        p.playing.connect(lambda on: self.mpris.update(status="Playing" if on else ("Paused" if self.player.track else "Stopped")))
        self.sound_btn.clicked.connect(self.sound_dialog)
        self.mini_btn.clicked.connect(self.show_mini)
        p.track_changed.connect(lambda _t: self.mini is not None and self.mini.sync())
        p.playing.connect(lambda _on: self.mini is not None and self.mini.sync())
        self.now_artist.linkActivated.connect(lambda _l: self.player.track and self.open_artist(self.player.track.artist))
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
        self.auto_action = QAction("Keep playing similar songs when the queue ends", self, checkable=True)
        self.auto_action.setChecked(self.autoplay_on())
        self.auto_action.toggled.connect(self._set_autoplay)
        m.addAction(self.auto_action)
        a = QAction("Sound…", self)
        a.triggered.connect(self.sound_dialog)
        m.addAction(a)
        a = QAction(icon("import", TEXT), "Open a playlist file (.m3u)…", self)
        a.triggered.connect(lambda: self.open_m3u())
        m.addAction(a)
        m.addSeparator()
        sleep = m.addMenu(icon("sleep", TEXT), "Sleep timer")
        self.sleep_menu = sleep
        for mins in (15, 30, 45, 60, 90):
            sleep.addAction(f"{mins} minutes", lambda n=mins: self.set_sleep(n))
        sleep.addSeparator()
        sleep.addAction("Off", lambda: self.set_sleep(0))
        self.stop_after_action = QAction(icon("stop-after", TEXT), "Stop after this song", self, checkable=True)
        self.stop_after_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        m.addAction(self.stop_after_action)
        a = QAction(icon("mini", TEXT), "Mini player", self)
        a.setShortcut(QKeySequence("Ctrl+M"))
        a.triggered.connect(self.show_mini)
        m.addAction(a)
        self.keep_action = QAction(icon("keep-downloaded", TEXT), "Keep liked songs downloaded", self, checkable=True)
        self.keep_action.setChecked(bool(self.lib.get("keep_liked", False)))
        self.keep_action.toggled.connect(self.set_keep_liked)
        m.addAction(self.keep_action)
        a = QAction(icon("storage", TEXT), "Space for downloads…", self)
        a.triggered.connect(self.choose_limit)
        m.addAction(a)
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
        if key.startswith("smart:"):
            which = key[6:]
            w = self.pages["playlist"]
            w.title_label.setText(dict((k, t) for k, t, _i in SMART)[which])
            w.list.set_tracks(self.lib.smart(which, self.local))
            w.info.setText("" if w.list.tracks else SMART_EMPTY[which])
            self.stack.setCurrentWidget(w)
            self.pl_list.clearSelection()
            self.navs[key].setChecked(True)
            return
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
        if folder.source == "online":
            fn = lambda f: self.online.playlist(f.extra.get("url") or f.ref)[1]
        elif folder.source == "local":
            fn = lambda f: [t for t in self.local if t.album == f.album and (not f.artist or t.artist == f.artist)]
        else:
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
            about = {"podcast": f"{len(res)} episodes, newest first.", "archive":
                     "Free to play and download, from the Internet Archive."}.get(folder.source, f"{len(res)} songs.")
            w.info.setText(about if res else "Nothing to play here.")
        self.jobs.run(fn, done, folder)

    def _show_follow(self) -> None:
        f = self.folder_track
        if not f:
            return
        if f.source == "podcast":
            on = any(t.ref == f.ref for t in self.followed())
            self.sub_btn.setText("✓  Following" if on else "＋  Follow")
        elif f.source == "local":
            self.sub_btn.setVisible(False)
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
        if auto and self.stop_after_action.isChecked():
            self.stop_after_action.setChecked(False)
            self.queue.next(auto=False)            # move on, so pressing play starts the next song
            self.player.stop()
            self.play_btn.setIcon(icon("play", "#111111"))
            self._status("Stopped after that song, as you asked.")
            return
        t = self.queue.next(auto=auto)
        if t is None and self.autoplay_on() and self.youtube_on() and self.queue.current:
            self.extend_with_radio(self.queue.current, then_play=True)
            return
        if t is None:
            self.player.stop()
            self.play_btn.setIcon(icon("play", "#111111"))
            return
        self.player.load(t)
        self._show_queue()

    def previous(self) -> None:
        if self.player.time() > 4:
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
        self.mpris.update(shuffle=on)
        self._show_queue()

    def _repeat(self) -> None:
        self.queue.cycle_repeat()
        self.lib.set("repeat", self.queue.repeat)
        self._show_repeat()
        self.mpris.update(loop=self.queue.repeat)

    def _show_repeat(self) -> None:
        r = self.queue.repeat
        self.repeat_btn.setChecked(r != OFF)
        self.repeat_btn.setIcon(icon("repeat-one" if r == ONE else "repeat", DIM, TEXT, ACCENT))
        self.repeat_btn.setToolTip({OFF: "Repeat: off", ALL: "Repeat: all", ONE: "Repeat: this song"}[r])

    def _volume(self, v: int) -> None:
        self.player.set_volume(v / 100)
        self.lib.set("volume", v / 100)
        self.vol_icon.setPixmap(pixmap("volume-off" if v == 0 else "volume", DIM, 18))
        self.mpris.update(volume=v / 100)

    def _seek_done(self) -> None:
        self.dragging = False
        d = self.player.duration()
        if d > 0:
            self.player.seek(self.seek.value() / 1000 * d)

    def _on_track(self, t: Track) -> None:
        self.now_title.setText(t.title)
        if t.artist and t.source in ("online", "local", "archive"):
            self.now_artist.setText(f"<a href='artist' style='color:{DIM}; text-decoration:none'>{escape(t.artist)}</a>")
            self.now_artist.setToolTip(f"Go to {t.artist}")
        else:
            self.now_artist.setText(escape(t.artist or {"radio": "Live radio", "local": "On this PC"}.get(t.source, "")))
            self.now_artist.setToolTip("")
        self.setWindowTitle(f"{t.title} — {t.artist} · {APP}" if t.artist else f"{t.title} · {APP}")
        self.art.get(t, 60, self.now_art.setPixmap)
        self.like_btn.setChecked(self.lib.is_liked(t))
        self.like_btn.setIcon(self._heart_icon())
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
        art = t.art if t.art.startswith(("http://", "https://")) else ""
        self.mpris.set_track(t, t.duration, art)
        if self.autoplay_on() and self.youtube_on() and len(upcoming) < 2 and t.source != "radio" and not self.queue.repeat == ALL:
            self.extend_with_radio(t)

    def _on_position(self, sec: float, dur: float) -> None:
        self.mpris.state["position"] = sec
        self._maybe_crossfade(sec, dur)
        self.t_now.setText(fmt_time(sec))
        if dur > 0 and self.seek.isEnabled():
            self.t_end.setText(fmt_time(dur))
            if not self.dragging:
                self.seek.setValue(int(sec / dur * 1000))
        if self.lyric_lines:
            i = line_at(self.lyric_lines, sec)
            if i != self.lyric_at:
                self._highlight(i)

    # ------------------------------------------------------------ sound
    def sound(self) -> dict:
        s = self.lib.get("sound", {}) or {}
        gains = list(s.get("gains") or [0] * len(BANDS))
        return {"preset": s.get("preset", "Flat"), "gains": (gains + [0] * len(BANDS))[:len(BANDS)],
                "even": bool(s.get("even", False)), "crossfade": int(s.get("crossfade", 0))}

    def apply_sound(self, s: dict | None = None) -> None:
        s = s or self.sound()
        self.crossfade_secs = int(s["crossfade"])
        self.player.set_filters(filter_chain(s["gains"], s["even"]))

    def sound_dialog(self) -> None:
        cur = self.sound()
        d = QDialog(self)
        d.setWindowTitle("Sound")
        d.setStyleSheet(STYLE)
        v = QVBoxLayout(d)
        top = QHBoxLayout()
        top.addWidget(QLabel("Equaliser"))
        preset = QComboBox()
        preset.addItems(list(PRESETS) + ["Custom"])
        top.addWidget(preset, 1)
        v.addLayout(top)
        grid = QGridLayout()
        sliders = []
        for i, f in enumerate(BANDS):
            sl = QSlider(Qt.Vertical)
            sl.setRange(-12, 12)
            sl.setValue(int(round(cur["gains"][i])))
            sl.setFixedHeight(150)
            label = f"{f // 1000}k" if f >= 1000 else str(f)
            sl.setAccessibleName(f"{label} Hz")
            sl.setToolTip(f"{label} Hz")
            grid.addWidget(sl, 0, i, Qt.AlignHCenter)
            grid.addWidget(QLabel(label, objectName="dim"), 1, i, Qt.AlignHCenter)
            sliders.append(sl)
        v.addLayout(grid)
        even = QCheckBox("Even volume (stops songs being much louder or quieter than each other)")
        even.setChecked(cur["even"])
        v.addWidget(even)
        cf = QHBoxLayout()
        cf.addWidget(QLabel("Crossfade between songs"))
        fade = QSlider(Qt.Horizontal)
        fade.setRange(0, 12)
        fade.setValue(cur["crossfade"])
        fade_label = QLabel()
        fade.valueChanged.connect(lambda n: fade_label.setText("Off" if n == 0 else f"{n} s"))
        fade_label.setText("Off" if cur["crossfade"] == 0 else f"{cur['crossfade']} s")
        cf.addWidget(fade, 1)
        cf.addWidget(fade_label)
        v.addLayout(cf)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        v.addWidget(bb)
        busy = [False]

        def now() -> dict:
            return {"preset": preset.currentText(), "gains": [s.value() for s in sliders],
                    "even": even.isChecked(), "crossfade": fade.value()}

        def pick(name: str) -> None:
            if name in PRESETS:
                busy[0] = True
                for sl, g in zip(sliders, PRESETS[name]):
                    sl.setValue(int(round(g)))
                busy[0] = False
            self.apply_sound(now())

        def moved(_n=0) -> None:
            if busy[0]:
                return
            preset.blockSignals(True)
            preset.setCurrentText("Custom")
            preset.blockSignals(False)
            self.apply_sound(now())
        preset.setCurrentText(cur["preset"] if cur["preset"] in PRESETS else "Custom")
        preset.currentTextChanged.connect(pick)
        for sl in sliders:
            sl.valueChanged.connect(moved)
        even.toggled.connect(lambda _on: self.apply_sound(now()))
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        self._sound_dialog = d
        if d.exec() == QDialog.Accepted:
            self.lib.set("sound", now())
        self.apply_sound()

    def _maybe_crossfade(self, sec: float, dur: float) -> None:
        secs = self.crossfade_secs
        t = self.player.track
        if secs <= 0 or dur <= 0 or self.player.fading or not t or t.source in ("radio", "podcast") or t.extra.get("live"):
            return
        if dur - sec > secs or dur < secs * 3 or self.queue.repeat == ONE:
            return
        up = self.queue.upcoming()
        if not up or self.stop_after_action.isChecked():
            return
        if self.player.crossfade_to(up[0], secs):
            self.queue.next(auto=True)
            self._show_queue()

    # ------------------------------------------------------------ song radio and autoplay
    def autoplay_on(self) -> bool:
        return bool(self.lib.get("autoplay", True))

    def _set_autoplay(self, on: bool) -> None:
        self.lib.set("autoplay", on)

    def song_radio(self, seed: Track) -> None:
        """Play this song, then songs like it."""
        if not self.youtube_on():
            self._status("Song radio uses YouTube, which is turned off in the Music menu.")
            return
        self._status(f"Starting radio from {seed.title or seed.artist}…")

        def done(res, err):
            if err or not res:
                self._status(friendly(err) if err else "Couldn't find songs like this one.")
                return
            first = [seed] if seed.title else []
            self.play_list(first + res, 0, shuffle=False)
            self._status("")
        self.jobs.run(self.online.radio, done, seed)

    def extend_with_radio(self, seed: Track, then_play: bool = False) -> None:
        """Autoplay: when the queue is about to run out, add songs like the one playing."""
        if self.radio_busy:
            return
        self.radio_busy = True

        def done(res, err):
            self.radio_busy = False
            have = {t.key for t in self.queue.tracks}
            res = [t for t in (res or []) if t.key not in have]
            if not res:
                if then_play:
                    self.player.stop()
                    self.play_btn.setIcon(icon("play", "#111111"))
                return
            self.queue.add(res[:15])
            self._show_queue()
            if then_play:
                self.next(auto=False)
        self.jobs.run(self.online.radio, done, seed)

    # ------------------------------------------------------------ artist page
    def open_artist(self, name: str) -> None:
        if not name:
            return
        self.artist_name = name
        self.page_key = "artist"
        w = self.pages["artist"]
        w.title_label.setText(name)
        w.list.set_tracks([])
        self.artist_albums.set_tracks([])
        self.artist_albums.hide()
        self.artist_albums_label.hide()
        w.info.setText("Loading…")
        for b in self.navs.values():
            b.setAutoExclusive(False)
            b.setChecked(False)
            b.setAutoExclusive(True)
        self.stack.setCurrentWidget(w)
        low = name.lower()
        mine = [t for t in self.local if low in (t.artist or "").lower()]
        albums: dict[str, Track] = {}
        for t in mine:
            if t.album and t.album not in albums:
                albums[t.album] = Track("local", f"album:{t.album}", t.album, t.artist, t.album, 0, t.art, {"folder": True})
        local_albums = list(albums.values())

        yt = self.youtube_on()           # read here: the library can only be used on this thread

        def find(n):
            out = {"songs": [], "albums": []}
            if yt:
                try:
                    out = self.online.artist(n)
                except Exception:
                    pass
            try:
                out["albums"] += [a for a in self.archive.search(n, limit=6) if low in (a.artist or "").lower()]
            except Exception:
                pass
            return out

        def done(res, err):
            if getattr(self, "artist_name", "") != name:
                return
            res = res or {"songs": [], "albums": []}
            songs = mine + [t for t in res["songs"] if t.key not in {m.key for m in mine}]
            al = local_albums + res["albums"]
            w.list.set_tracks(songs)
            self.artist_albums.set_tracks(al)
            self.artist_albums.setVisible(bool(al))
            self.artist_albums_label.setVisible(bool(al))
            w.info.setText("" if songs or al else (friendly(err) if err else f"Nothing found for {name}."))
        self.jobs.run(find, done, name)

    # ------------------------------------------------------------ desktop media controls (MPRIS)
    def _remote(self, cmd: str, arg) -> None:
        p = self.player
        if cmd == "toggle":
            p.toggle()
        elif cmd == "play":
            if not p.is_playing():
                if p.track:
                    p.toggle()
                elif self.queue.current:
                    p.load(self.queue.current)
        elif cmd == "pause":
            if p.is_playing():
                p.toggle()
        elif cmd == "stop":
            p.stop()
            self.mpris.update(status="Stopped")
        elif cmd == "next":
            self.next()
        elif cmd == "previous":
            self.previous()
        elif cmd == "seek_by":
            p.seek(max(0.0, p.time() + float(arg)))
            self.mpris.seeked(p.time())
        elif cmd == "seek_to":
            p.seek(float(arg))
            self.mpris.seeked(float(arg))
        elif cmd == "volume":
            self.volume.setValue(int(max(0.0, min(1.0, float(arg))) * 100))
        elif cmd == "shuffle":
            self.shuffle_btn.setChecked(bool(arg))
        elif cmd == "loop":
            for _ in range(3):
                if self.queue.repeat == arg:
                    break
                self._repeat()
        elif cmd == "raise":
            self.showNormal()
            self.raise_()
            self.activateWindow()
        elif cmd == "quit":
            self.close()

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
        if one.extra.get("folder"):
            menu.addAction(icon("album", TEXT), "Open", lambda: self.open_folder(one))
            return
        menu.addAction("Play next", lambda: (self.queue.add_next(tracks), self._after_add(tracks, "next")))
        menu.addAction("Add to queue", lambda: (self.queue.add(tracks), self._after_add(tracks, "queue")))
        if one.source != "radio" and self.youtube_on():
            menu.addAction(icon("song-radio", TEXT), "Start song radio", lambda: self.song_radio(one))
        if one.artist and one.source in ("online", "local", "archive"):
            menu.addAction(icon("artist", TEXT), f"Go to {one.artist}", lambda: self.open_artist(one.artist))
        if one.album and one.source == "local":
            menu.addAction(icon("album", TEXT), f"Go to album “{one.album}”", lambda: self.open_folder(
                Track("local", f"album:{one.album}", one.album, one.artist, one.album, 0, one.art, {"folder": True})))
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
        if on and self.keep_liked_on():
            QTimer.singleShot(0, self.sync_keep_liked)
        if self.player.track and self.player.track.key in {t.key for t in tracks}:
            self.like_btn.setChecked(on)
            self.like_btn.setIcon(self._heart_icon())
        if self.page_key == "liked":
            self.go("liked")
        self._status("Added to Liked songs." if on else "Removed from Liked songs.")

    def _heart_icon(self) -> QIcon:
        on = self.like_btn.isChecked()
        return icon("heart-filled" if on else "heart", ACCENT if on else DIM, ACCENT if on else TEXT, ACCENT)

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
        m.addAction("Save as a playlist file (.m3u)…", lambda: self.save_m3u(self.lib.playlist_name(pid),
                                                                              self.lib.playlist(pid)))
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

    # ------------------------------------------------------------ playlist files
    def open_m3u(self, path: str = "") -> None:
        if not path:
            path, _f = QFileDialog.getOpenFileName(self, "Open a playlist file", str(music_dir()),
                                                   "Playlists (*.m3u *.m3u8);;All files (*)")
            if not path:
                return
        p = Path(path)
        try:
            text = p.read_bytes().decode("utf-8", errors="replace")
        except OSError as e:
            self._status(friendly(e))
            return
        tracks = parse_m3u(text, p.parent)
        if not tracks:
            self._status("No songs in that playlist file could be found on this PC or online.")
            return
        pid = self.lib.new_playlist(p.stem, tracks)
        self.refresh_playlists()
        self.go(f"pl:{pid}")
        self._status(f"Opened {len(tracks)} songs into “{p.stem}”.")

    def save_m3u(self, name: str, tracks: list, path: str = "") -> None:
        if not path:
            path, _f = QFileDialog.getSaveFileName(self, "Save as a playlist file",
                                                   str(music_dir() / f"{safe_name(name) or 'Playlist'}.m3u"),
                                                   "Playlists (*.m3u)")
            if not path:
                return
        try:
            Path(path).write_text(write_m3u(tracks), encoding="utf-8")
            self._status(f"Saved {Path(path).name}.")
        except OSError as e:
            self._status(friendly(e))

    # ------------------------------------------------------------ sleep timer and stop after this song
    def set_sleep(self, minutes: int) -> None:
        self.sleep_timer.stop()
        self.sleep_at = 0.0
        if minutes > 0:
            self.sleep_at = time.time() + minutes * 60
            self.sleep_timer.start(minutes * 60 * 1000)
            self._status(f"Music stops in {minutes} minutes.")
        else:
            self._status("Sleep timer off.")
        self.sleep_menu.setTitle(f"Sleep timer ({minutes} min)" if minutes else "Sleep timer")

    def _sleep_now(self) -> None:
        self.sleep_at = 0.0
        self.sleep_menu.setTitle("Sleep timer")
        self.player.fade_out(8.0)
        self._status("Sleep timer: music stopped. Goodnight.")

    # ------------------------------------------------------------ mini player
    def show_mini(self) -> None:
        if self.mini is None:
            self.mini = MiniPlayer(self)
        self.mini.sync()
        self.mini.show()
        self.mini.raise_()

    # ------------------------------------------------------------ keep liked songs downloaded
    def keep_liked_on(self) -> bool:
        return bool(self.lib.get("keep_liked", False))

    def set_keep_liked(self, on: bool) -> None:
        self.lib.set("keep_liked", on)
        if on:
            self._status(f"Liked songs will be kept downloaded, up to {self.limit_gb():g} GB.")
            self.sync_keep_liked()

    def limit_gb(self) -> float:
        return float(self.lib.get("download_limit_gb", 5.0))

    def choose_limit(self) -> None:
        used = self.lib.downloads_size() / 1e9
        gb, ok = QInputDialog.getDouble(self, "Space for downloads",
                                        f"Downloads use {used:.1f} GB now. Most space to use (GB):",
                                        self.limit_gb(), 0.5, 500.0, 1)
        if ok:
            self.lib.set("download_limit_gb", gb)
            self._status(f"Downloads will use up to {gb:g} GB.")

    def keep_plan(self, avg_mb: float = 8.0) -> list:
        """Liked songs to download now: newest liked first, while they fit in the space set aside."""
        room = self.limit_gb() * 1e9 - self.lib.downloads_size()
        out = []
        for t in self.lib.liked():
            if t.source not in SAVABLE or self.lib.downloaded(t) or t.key in self.downloading:
                continue
            if t.source == "online" and not self.youtube_on():
                continue
            need = (t.duration or 240) * 16_000 if t.duration else avg_mb * 1e6   # about 128 kbit/s
            if need > room:
                break
            room -= need
            out.append(t)
        return out

    def sync_keep_liked(self) -> None:
        if not self.keep_liked_on():
            return
        todo = self.keep_plan()
        if todo:
            self.download(todo[:20])
        elif self.lib.liked() and self.lib.downloads_size() >= self.limit_gb() * 1e9:
            self._status(f"Downloads have reached the {self.limit_gb():g} GB you set. "
                         "Raise it in Music › Space for downloads.")

    # ------------------------------------------------------------ commands from the Orb and the command line
    def command(self, msg: dict) -> dict:
        """Handle one request: {"cmd": "play", "query": "..."} or pause, resume, toggle, next, previous,
        stop, now, liked, mini. Returns a short answer for the Orb to say."""
        cmd = (msg.get("cmd") or "").lower()
        p = self.player
        if cmd == "now":
            t = p.track
            if not t:
                return {"ok": True, "say": "Nothing is playing."}
            return {"ok": True, "playing": p.is_playing(), "title": t.title, "artist": t.artist,
                    "say": f"{t.title}" + (f" by {t.artist}" if t.artist else "") +
                           ("" if p.is_playing() else " (paused)")}
        if cmd in ("pause", "stop"):
            if p.is_playing():
                p.toggle()
            return {"ok": True, "say": "Paused."}
        if cmd in ("resume", "toggle"):
            if cmd == "toggle" or not p.is_playing():
                self._remote("play" if cmd == "resume" else "toggle", None)
            return {"ok": True, "say": "Playing."}
        if cmd in ("next", "previous"):
            self.next() if cmd == "next" else self.previous()
            return {"ok": True, "say": "Skipped." if cmd == "next" else "Going back."}
        if cmd == "mini":
            self.show_mini()
            return {"ok": True, "say": "Here's the mini player."}
        if cmd == "files":
            files = [Path(f) for f in msg.get("files") or [] if Path(f).is_file()]
            if files:
                m3u = [f for f in files if f.suffix.lower() in (".m3u", ".m3u8")]
                for f in m3u:
                    self.open_m3u(str(f))
                songs = [read_tags(f) for f in files if f not in m3u]
                if songs:
                    self.play_list(songs, 0)
            return {"ok": True, "say": ""}
        if cmd == "play":
            return self.play_query(str(msg.get("query") or ""))
        return {"ok": False, "say": "Future Music didn't understand that."}

    def play_query(self, q: str) -> dict:
        q = q.strip().strip(".!?").strip()
        low = q.lower()
        low = low[4:] if low.startswith("the ") else low
        if low in ("", "music", "something", "anything", "my music"):
            tracks = self.lib.most_played(50) or self.local or self.lib.liked()
            if tracks:
                self.play_list(tracks, 0, shuffle=True)
                return {"ok": True, "say": "Playing your music, shuffled."}
        if low in ("liked", "liked songs", "my liked songs", "favourites", "my favourites"):
            tracks = self.lib.liked()
            if not tracks:
                return {"ok": False, "say": "You haven't liked any songs yet."}
            self.play_list(tracks, 0, shuffle=True)
            return {"ok": True, "say": f"Playing your {len(tracks)} liked songs."}
        if "download" in low or low in ("recently added", "new songs", "last album"):
            tracks = self.lib.smart("added", self.local)
            if not tracks:
                return {"ok": False, "say": "You haven't downloaded or added any songs yet."}
            first = tracks[0]
            album = [t for t in tracks if first.album and t.album == first.album] if "album" in low else []
            self.play_list(album or tracks, 0, shuffle=False)
            return {"ok": True, "say": f"Playing {first.album if album else 'what you added most recently'}."}
        for pid, name, _n in self.lib.playlists():
            if name.lower() == low or name.lower() == low.replace(" playlist", ""):
                self.play_list(self.lib.playlist(pid), 0)
                return {"ok": True, "say": f"Playing your playlist {name}."}
        mood = MOODS.get(low.replace(" music", "").replace("something ", ""))
        mine = [t for t in self.local if low and (low in t.title.lower() or low in (t.artist or "").lower()
                                                  or low in (t.album or "").lower())]
        if mine and not mood:
            self.play_list(mine, 0, shuffle=False)
            return {"ok": True, "say": f"Playing {len(mine)} songs from your files."}
        if self.youtube_on():
            self._status(f"Finding {q}…")

            def done(res, err):
                if res:
                    self.song_radio(res[0]) if self.autoplay_on() else self.play_list(res, 0, shuffle=False)
                else:
                    self._status(friendly(err) if err else f"Couldn't find {q}.")
            self.jobs.run(self.online.search, done, (mood or {}).get("search") or q, 10)
            return {"ok": True, "say": f"Playing {q}." if not mood else f"Playing something {low}."}
        tag = (mood or {}).get("tag") or low

        def got(res, err):
            if res:
                self.play_list(res[:1], 0)
            else:
                self._status(f"Couldn't find a station for {q}.")
        self.jobs.run(self.radio.search, got, "", tag, "", 10)
        return {"ok": True, "say": f"Playing a {tag} radio station."}

    def _serve(self) -> None:
        sock = self.server.nextPendingConnection()
        if sock is None:
            return

        def ready():
            while sock.canReadLine():
                msg = {}
                try:
                    msg = json.loads(bytes(sock.readLine()).decode() or "{}")
                    reply = self.command(msg if isinstance(msg, dict) else {})
                except Exception as e:            # a bad request never breaks the player
                    reply = {"ok": False, "say": str(e)[:120]}
                sock.write((json.dumps(reply) + "\n").encode())
                sock.flush()
                if msg.get("raise", True) and msg.get("cmd") in ("files", "mini"):
                    self.showNormal()
                    self.raise_()
                    self.activateWindow()
        sock.readyRead.connect(ready)
        sock.disconnected.connect(sock.deleteLater)
        if sock.canReadLine():
            ready()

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
        if self.mini is not None:
            self.mini.close()
        if self.server is not None:
            self.server.close()
        self.mpris.stop()
        self.player.close()
        self.jobs.shutdown()
        self.lib.close()
        super().closeEvent(e)


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setDesktopFileName("future-music")
    argv = sys.argv[1:]
    msg = None
    if "--play" in argv:                              # future-music --play "something relaxing"
        i = argv.index("--play")
        msg = {"cmd": "play", "query": " ".join(argv[i + 1:])}
    elif "--command" in argv and argv.index("--command") + 1 < len(argv):   # pause, next, now, mini…
        msg = {"cmd": argv[argv.index("--command") + 1]}
    files = [str(Path(a).resolve()) for a in argv if not a.startswith("-") and Path(a).is_file()]
    if files and msg is None:
        msg = {"cmd": "files", "files": files}
    reply = send_command(msg or {"cmd": "mini" if "--mini" in argv else "files", "files": []})
    if reply is not None:                             # already running: it does the work
        if reply.get("say") and msg and msg.get("cmd") in ("now", "play"):
            print(reply["say"])
        sys.exit(0)
    if msg and msg.get("cmd") not in ("play", "files", "mini", None):
        print("Future Music isn't running.")
        sys.exit(1)
    _look.apply(app, ACCENT, True)
    w = MusicWindow(serve=True)
    w.show()
    if msg:
        QTimer.singleShot(300, lambda: w.command(msg))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
