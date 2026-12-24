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

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFont, QIcon, QKeySequence, QLinearGradient, QPainter, QPainterPath,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QScrollArea, QSlider, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from . import __version__
from . import look as _look
from .ai import IDEAS, PlaylistAI, best_match, match_local, song_like, nice_name, without_ai
from .engine import BANDS, PRESETS, filter_chain, make_engine
from .icons import icon, pixmap
from .info import Info, facts, norm
from .mpris import Mpris
from .library import Library, downloads_dir, music_dir
from .queue import ALL, ONE, OFF, Queue
from .sources import (Archive, Lyrics, Online, Podcasts, Radio, Track, cover_bytes, download_url, fmt_time,
                      line_at, parse_m3u, read_tags, safe_name, scan, write_m3u)
from .ui import (BASE, DIM, ELEV, HOVER, LINE, MAIN, TEXT, WHERE, Chip, Elided, GenreTile, Glow, Header, LibraryList,
                 Panel, PlayButton, Shelf, Tile, TileGrid, Toast, TrackList, TwoLineDelegate, dominant, gradient_tile,
                 liked_tile, mix_tile, name_colour, round_pix, section)

APP = "Future Music"
ACCENT = "#f26b3a"          # Future OS sunrise
BG, PANEL, CARD = BASE, MAIN, ELEV
SAVABLE = ("online", "archive", "podcast")
YOUTUBE_WARNING = ("Songs from YouTube are played the same way Spotube and similar apps do it, through yt-dlp.\n\n"
                   "YouTube's terms of service don't allow this, and it can stop working for a while when YouTube "
                   "changes something.\n\nTurn songs from YouTube back on?")
GENRES = ["Pop", "Rock", "Dance", "Hip hop", "Jazz", "Classical", "Chill", "Country", "Metal", "News", "80s", "90s"]

STYLE = f"""
QMainWindow, QWidget#main, QDialog {{ background: {BASE}; color: {TEXT}; }}
QWidget {{ color: {TEXT}; font-size: 14px; }}
QWidget#page {{ background: {MAIN}; }}
QCheckBox {{ color: {TEXT}; }}
QFrame#panel {{ background: {MAIN}; border-radius: 8px; }}
QFrame#bar {{ background: {BASE}; }}
QFrame#card {{ background: {ELEV}; border-radius: 8px; }}
QFrame#about {{ background: {ELEV}; border-radius: 12px; }}
QFrame#card:hover {{ background: {HOVER}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QStackedWidget {{ background: transparent; }}
QComboBox QAbstractItemView {{ background: {ELEV}; color: {TEXT}; selection-background-color: {ACCENT};
                              selection-color: #111; border: 1px solid {LINE}; }}
QDialogButtonBox QPushButton {{ background: {ELEV}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 16px; padding: 6px 18px; }}
QDialogButtonBox QPushButton:default {{ background: {ACCENT}; color: #111; border: none; }}
QPushButton#libtitle {{ background: transparent; border: none; color: {DIM}; font-size: 15px; font-weight: 700; text-align: left; padding: 6px 8px; }}
QPushButton#libtitle:hover {{ color: {TEXT}; }}
QPushButton#chip {{ background: {HOVER}; color: {TEXT}; border: none; border-radius: 15px; padding: 6px 11px; font-size: 13px; }}
QPushButton#chip:hover {{ background: #33363d; }}
QPushButton#chip:checked {{ background: {ACCENT}; color: #111; }}
QPushButton#pill {{ background: transparent; border: 1px solid #6c717b; border-radius: 15px; padding: 5px 14px; font-weight: 600; font-size: 13px; }}
QPushButton#pill:hover {{ border-color: {TEXT}; }}
QPushButton#outline {{ background: transparent; border: 1px solid #7c818b; border-radius: 16px; padding: 6px 16px; font-weight: 700; font-size: 13px; }}
QPushButton#outline:hover {{ border-color: {TEXT}; }}
QPushButton#link {{ background: transparent; border: none; color: {DIM}; font-weight: 700; font-size: 13px; padding: 2px; }}
QPushButton#link:hover {{ color: {TEXT}; text-decoration: underline; }}
QPushButton#primary {{ background: {ACCENT}; color: #111; border: none; border-radius: 18px; padding: 8px 20px; font-weight: 600; }}
QToolButton {{ border: none; border-radius: 17px; padding: 4px; color: {DIM}; background: transparent; }}
QToolButton:hover {{ color: {TEXT}; }}
QToolButton:checked {{ color: {ACCENT}; }}
QToolButton#play {{ background: {TEXT}; color: #111; border-radius: 18px; }}
QToolButton#play:hover {{ background: #ffffff; }}
QToolButton#nav {{ background: #000000; border-radius: 17px; }}
QToolButton#nav:disabled {{ background: #0d0e10; }}
QToolButton#round {{ background: {ELEV}; border-radius: 23px; }}
QToolButton#round:hover {{ background: {HOVER}; }}
QLineEdit {{ background: {ELEV}; border: 1px solid transparent; border-radius: 18px; padding: 8px 16px; font-size: 14px; }}
QLineEdit:hover {{ background: {HOVER}; }}
QLineEdit:focus {{ border-color: {TEXT}; }}
QLineEdit#bigsearch {{ border-radius: 23px; padding: 0 8px; font-size: 15px; }}
QComboBox {{ background: {ELEV}; border: none; border-radius: 8px; padding: 6px 10px; }}
QTreeWidget, QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ padding: 2px; border-radius: 6px; }}
QTreeWidget::item {{ border: none; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: transparent; color: {DIM}; border: none; border-bottom: 1px solid {LINE}; padding: 8px 6px; font-size: 13px; }}
QSlider::groove:horizontal {{ height: 4px; background: #4d5059; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {TEXT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: transparent; width: 12px; margin: -4px 0; border-radius: 6px; }}
QSlider::handle:horizontal:hover {{ background: {TEXT}; }}
QSlider::sub-page:horizontal:hover {{ background: {ACCENT}; }}
QSlider::groove:vertical {{ width: 4px; background: #4d5059; border-radius: 2px; }}
QSlider::handle:vertical {{ background: {TEXT}; height: 12px; margin: 0 -4px; border-radius: 6px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: rgba(255,255,255,0.18); min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: rgba(255,255,255,0.32); }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; width: 0; height: 0; }}
QLabel#h1 {{ font-size: 30px; font-weight: 800; }}
QLabel#h2 {{ font-size: 22px; font-weight: 800; }}
QLabel#dim {{ color: {DIM}; }}
QLabel#time {{ color: {DIM}; font-size: 12px; }}
QLabel#key {{ background: {HOVER}; border-radius: 4px; padding: 3px 8px; font-weight: 600; }}
QLabel#toast {{ background: #ffffff; color: #111111; border-radius: 8px; padding: 10px 18px; font-weight: 600; }}
QListWidget#lyrics {{ background: transparent; }}
QListWidget#lyrics::item {{ padding: 6px 0; }}
QListWidget#lyrics::item:hover {{ background: transparent; text-decoration: underline; }}
QMenu {{ background: #282a2f; border: none; padding: 4px; border-radius: 4px; }}
QMenu::item {{ padding: 8px 26px 8px 12px; border-radius: 2px; font-size: 14px; }}
QMenu::item:selected {{ background: #3a3d44; }}
QMenu::separator {{ height: 1px; background: #3a3d44; margin: 4px 6px; }}
QToolTip {{ background: #282a2f; color: {TEXT}; border: none; padding: 5px 8px; }}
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


def banner(pix: QPixmap, w: int, h: int, radius: int = 8, top_only: bool = True) -> QPixmap:
    """A wide picture cropped to w×h (faces are usually near the top), with rounded top corners."""
    if pix.isNull():
        return pix
    pix = pix.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    pix = pix.copy((pix.width() - w) // 2, min((pix.height() - h) // 4, pix.height() - h), w, h)
    out = QPixmap(w, h)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, w, h + (radius if top_only else 0), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pix)
    p.end()
    return out


def short_bio(text: str, limit: int) -> str:
    """The bio cut at a sentence end before limit characters."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0] + "…"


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
        # better covers found online: cover key -> {"art": url, "album", "year", "genre"} ({} = none found)
        self.covers: dict[str, dict] = {}
        self.finder = None          # fn(track) -> dict, run off the UI thread (Info.cover)
        self.found = None           # fn(key, dict) on the UI thread, to save what was found
        self.better = lambda: True  # prefer square album covers to video pictures for online songs
        self.finding: dict[str, list] = {}

    def album_of(self, t: Track) -> str:
        ck = self.cover_key(t) if t.source == "online" else ""
        return (self.covers.get(ck) or {}).get("album", "") if ck else ""

    def cover_key(self, t: Track) -> str:
        """Which songs can get a cover from online: your files without one, and online songs."""
        if self.finder is None or not t.artist or t.source not in ("local", "online") or t.extra.get("folder"):
            return ""
        if t.source == "local":
            return "c:" + norm(t.artist) + "|" + norm(t.album or t.title)
        return "s:" + norm(t.artist) + "|" + norm(t.title) if self.better() else ""

    def _find(self, t: Track, ck: str, calls: list) -> None:
        if ck in self.finding:
            self.finding[ck] += calls
            return
        self.finding[ck] = list(calls)

        def done(res, err):
            calls = self.finding.pop(ck, [])
            if err is not None:            # offline: try again next time
                return
            self.covers[ck] = res or {}
            if self.found:
                self.found(ck, res or {})
            if (res or {}).get("art"):
                for s, c in calls:
                    self.get(t, s, c, quiet=True)
        self.jobs.run(self.finder, done, t)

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

    def get(self, t: Track, size: int, cb, quiet: bool = False) -> None:
        ck = self.cover_key(t)
        better = (self.covers.get(ck) or {}).get("art", "") if ck else ""
        src = better or t.art
        if src in self.mem:
            cb(rounded(self.mem[src], size))
            if ck and ck not in self.covers and t.source == "online":
                self._find(t, ck, [(size, cb)])
            return
        kind = {"radio": "radio", "podcast": "podcast", "archive": "album"}.get(t.source, "music")
        if t.extra.get("folder") and t.source == "online":
            kind = "album"
        if not quiet:
            cb(placeholder(size, kind))
        if not src:
            if ck and ck not in self.covers:
                self._find(t, ck, [(size, cb)])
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
                if ck and ck not in self.covers and not better:
                    self._find(t, ck, calls)       # a file with no picture inside: look for its cover
                return
            self.mem[src] = pix
            for s, c in calls:
                try:
                    c(rounded(pix, s))
                except RuntimeError:        # the widget went away meanwhile
                    pass
            if ck and ck not in self.covers and t.source == "online":
                self._find(t, ck, calls)           # swap the video picture for the album cover when found
        self.jobs.run(self._load, done, src)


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


class AIDialog(QDialog):
    """“Make a playlist with AI”: say what you want, choose how many songs, and the built-in AI picks them."""

    def __init__(self, win: "MusicWindow", into: int | None = None, prompt: str = "") -> None:
        super().__init__(win)
        self.win, self.into = win, into
        self.setWindowTitle("Add songs with AI" if into else "Make a playlist with AI")
        self.setMinimumWidth(660)
        self.setStyleSheet(f"QDialog {{ background: {MAIN}; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 24, 26, 22)
        v.setSpacing(14)
        head = QHBoxLayout()
        orb = QLabel()
        orb.setPixmap(pixmap("orb", ACCENT, 34, 2.0))
        head.addWidget(orb)
        title = QLabel(self.windowTitle())
        title.setStyleSheet("font-size: 22px; font-weight: 800;")
        head.addWidget(title, 1)
        v.addLayout(head)
        v.addWidget(QLabel("Describe what you want to hear. A mood, a moment, an era or a few artists all work.",
                           objectName="dim", wordWrap=True))
        self.text = QLineEdit(prompt)
        self.text.setObjectName("bigsearch")
        self.text.setPlaceholderText("Upbeat songs for a road trip")
        self.text.setMinimumHeight(46)
        self.text.returnPressed.connect(self.make)
        v.addWidget(self.text)
        ideas = QGridLayout()
        ideas.setSpacing(8)
        for i, idea in enumerate(IDEAS):
            c = QPushButton(idea, objectName="chip")
            c.setMinimumHeight(32)
            c.setCursor(Qt.PointingHandCursor)
            c.clicked.connect(lambda _=False, t=idea: (self.text.setText(t), self.text.setFocus()))
            ideas.addWidget(c, i // 3, i % 3)
        v.addLayout(ideas)
        row = QHBoxLayout()
        row.addWidget(QLabel("Songs"))
        self.count = QComboBox()
        for n in (10, 20, 30, 50):
            self.count.addItem(str(n), n)
        self.count.setCurrentIndex(1)
        row.addWidget(self.count)
        row.addSpacing(16)
        self.mine = QCheckBox("Let my liked and most played songs guide it")
        self.mine.setChecked(True)
        row.addWidget(self.mine)
        row.addStretch()
        v.addLayout(row)
        self.status = QLabel("Checking the built-in AI…", objectName="dim", wordWrap=True)
        v.addWidget(self.status)
        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton("Cancel", objectName="outline")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self.go_btn = QPushButton("Add songs" if into else "Make playlist", objectName="pill")
        self.go_btn.setDefault(True)
        self.go_btn.clicked.connect(self.make)
        btns.addWidget(self.go_btn)
        v.addLayout(btns)
        win.jobs.run(win.ai.model, self._model)
        win.progress_text.connect(self._progress)

    def _model(self, model, err) -> None:
        try:
            if model:
                self.status.setText(f"Uses the offline AI on this PC ({model}). Nothing you type leaves the PC; "
                                    "only the song searches go online.")
            else:
                self.status.setText("The offline AI is off or not installed, so songs are picked from your music "
                                    "and a search instead. Turn it on in Control Centre › Overview › Assistant.")
        except RuntimeError:
            pass

    def _progress(self, text: str) -> None:
        try:
            if not self.go_btn.isEnabled():
                self.status.setText(text)
        except RuntimeError:
            pass

    def make(self) -> None:
        prompt = self.text.text().strip() or self.text.placeholderText()
        started = self.win.make_ai_playlist(prompt, self.count.currentData(), self.mine.isChecked(), self.into,
                                            done_cb=self._done)
        if not started:
            self.status.setText("A playlist is already being made. Give it a moment.")
            return
        self.go_btn.setEnabled(False)
        self.text.setEnabled(False)
        self.status.setText("Thinking… this takes a few seconds, longer on a PC with little memory.")

    def _done(self, pid, name, tracks, used) -> None:
        try:
            if pid:
                self.accept()
            else:
                self.go_btn.setEnabled(True)
                self.text.setEnabled(True)
                self.status.setText("No songs found for that. Try different words.")
        except RuntimeError:
            pass

    def done(self, r) -> None:
        try:
            self.win.progress_text.disconnect(self._progress)
        except (RuntimeError, TypeError):
            pass
        super().done(r)


class FullView(QWidget):
    """Full-screen player: the cover large on a colour taken from it, the song, lyrics if there are any,
    and the controls. Esc or the button in the corner goes back."""

    def __init__(self, win: "MusicWindow") -> None:
        super().__init__()
        self.win = win
        self.colour = QColor("#2b2440")
        v = QVBoxLayout(self)
        v.setContentsMargins(48, 32, 48, 32)
        top = QHBoxLayout()
        src = QVBoxLayout()
        src.setSpacing(0)
        lab = QLabel("PLAYING FROM")
        lab.setStyleSheet("font-size: 11px; letter-spacing: 1px; color: #e0e0e0;")
        src.addWidget(lab)
        self.context = Elided("")
        self.context.setStyleSheet("font-weight: 700; font-size: 15px;")
        src.addWidget(self.context)
        top.addLayout(src, 1)
        self.exit = tool("fullscreen-exit", "Leave full screen (Esc)", size=22)
        top.addWidget(self.exit)
        v.addLayout(top)
        v.addStretch(1)
        mid = QHBoxLayout()
        mid.setSpacing(40)
        self.cover = QLabel()
        mid.addWidget(self.cover, 0, Qt.AlignBottom)
        txt = QVBoxLayout()
        txt.addStretch()
        self.lines = QLabel()
        self.lines.setWordWrap(True)
        self.lines.setTextFormat(Qt.RichText)
        txt.addWidget(self.lines)
        txt.addSpacing(24)
        self.title = Elided("")
        self.title.setStyleSheet("font-size: 48px; font-weight: 800;")
        txt.addWidget(self.title)
        self.artist = Elided("")
        self.artist.setStyleSheet("font-size: 22px; color: #e6e6e6;")
        txt.addWidget(self.artist)
        mid.addLayout(txt, 1)
        v.addLayout(mid)
        v.addSpacing(28)
        seek = QHBoxLayout()
        self.t_now = QLabel("0:00")
        self.t_end = QLabel("0:00")
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.setAccessibleName("Position in song")
        self.dragging = False
        seek.addWidget(self.t_now)
        seek.addWidget(self.seek, 1)
        seek.addWidget(self.t_end)
        v.addLayout(seek)
        row = QHBoxLayout()
        self.like = tool("heart", "Like (Alt+Shift+B)", size=24)
        row.addWidget(self.like)
        row.addStretch()
        self.shuffle = tool("shuffle", "Shuffle (Ctrl+S)", True, size=24)
        self.prev = tool("previous", "Previous (Ctrl+Left)", size=28)
        self.play = PlayButton(64)
        self.nxt = tool("next", "Next (Ctrl+Right)", size=28)
        self.repeat = tool("repeat", "Repeat (Ctrl+R)", True, size=24)
        for b in (self.shuffle, self.prev, self.play, self.nxt, self.repeat):
            row.addWidget(b)
        row.addStretch()
        self.lyr = tool("lyrics", "Show lyrics here", True, size=24)
        self.lyr.setChecked(True)
        row.addWidget(self.lyr)
        v.addLayout(row)
        for b in (self.shuffle, self.prev, self.nxt, self.repeat, self.like, self.lyr, self.exit):
            b.setFixedSize(44, 44)
        self.exit.clicked.connect(win.leave_full)
        self.prev.clicked.connect(win.previous)
        self.nxt.clicked.connect(lambda: win.next())
        self.play.clicked.connect(win.player.toggle)
        self.like.clicked.connect(win.toggle_like)
        self.shuffle.clicked.connect(lambda: win.shuffle_btn.toggle())
        self.repeat.clicked.connect(win._repeat)
        self.lyr.toggled.connect(lambda on: self.lines.setVisible(on))
        self.seek.sliderPressed.connect(lambda: setattr(self, "dragging", True))
        self.seek.sliderReleased.connect(self._seek_done)

    def _seek_done(self) -> None:
        self.dragging = False
        d = self.win.player.duration()
        if d > 0:
            self.win.player.seek(self.seek.value() / 1000 * d)

    def sync(self) -> None:
        w = self.win
        t = w.player.track
        self.context.setText(w.context_name or "Your music")
        self.title.setText(t.title if t else "Nothing playing")
        self.artist.setText((t.artist or WHERE.get(t.source, "")) if t else "")
        liked = bool(t) and w.lib.is_liked(t)
        self.like.setIcon(icon("heart-filled" if liked else "heart", ACCENT if liked else TEXT, TEXT))
        self.shuffle.setChecked(w.queue.shuffle)
        self.repeat.setChecked(w.queue.repeat != OFF)
        self.repeat.setIcon(icon("repeat-one" if w.queue.repeat == ONE else "repeat", TEXT, TEXT, ACCENT))
        self.play.set_playing(w.player.is_playing())
        self.colour = QColor(w.now_colour)
        self._cover()
        self.update()

    def _cover(self) -> None:
        t = self.win.player.track
        s = max(160, min(int(self.height() * 0.45), int(self.width() * 0.3), 480))
        self.cover.setFixedSize(s, s)
        if t:
            self.win.art.get(t, s, self.cover.setPixmap)
        else:
            self.cover.setPixmap(placeholder(s))

    def show_lines(self, lines: list[tuple[float, str]], i: int) -> None:
        if not lines:
            self.lines.setText("")
            return
        out = []
        for j in range(max(0, i - 1), min(len(lines), i + 3)):
            text = escape(lines[j][1] or "♪")
            if j == i:
                out.append(f"<div style='font-size:34px; font-weight:800; color:#ffffff'>{text}</div>")
            else:
                out.append(f"<div style='font-size:26px; font-weight:700; color:rgba(255,255,255,0.45)'>{text}</div>")
        self.lines.setText("".join(out))

    def position(self, sec: float, dur: float) -> None:
        self.t_now.setText(fmt_time(sec))
        if dur > 0:
            self.t_end.setText(fmt_time(dur))
            if not self.dragging:
                self.seek.setValue(int(sec / dur * 1000))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._cover()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        g = QLinearGradient(0, 0, self.width() * 0.4, self.height())
        g.setColorAt(0, self.colour.lighter(115))
        g.setColorAt(1, self.colour.darker(320))
        p.fillRect(self.rect(), g)
        p.end()


GENRE_TILES = [("Pop", "#8d67ab", "music", "pop"), ("Hip hop", "#ba5d07", "music", "hip hop"),
               ("Rock", "#e8115b", "music", "rock"), ("Dance", "#0d73ec", "music", "dance"),
               ("Chill", "#477d95", "music", "chillout"), ("Focus", "#503750", "music", "ambient"),
               ("Sleep", "#1e3264", "sleep", "ambient"), ("Workout", "#777777", "music", "dance"),
               ("Jazz", "#a56752", "music", "jazz"), ("Classical", "#7d4b32", "music", "classical"),
               ("Country", "#d84000", "music", "country"), ("Metal", "#5b3a29", "music", "metal"),
               ("80s", "#148a08", "music", "80s"), ("90s", "#e1118c", "music", "90s"),
               ("Podcasts", "#006450", "podcast", ""), ("Radio", "#8400e7", "radio", ""),
               ("Free albums", "#27856a", "album", ""), ("Your files", "#1e3264", "folder", "")]

SHORTCUTS = [("Play or pause", "Space"), ("Next song", "Ctrl+Right"), ("Previous song", "Ctrl+Left"),
             ("Skip forward 5 seconds", "Shift+Right"), ("Skip back 5 seconds", "Shift+Left"),
             ("Volume up", "Ctrl+Up"), ("Volume down", "Ctrl+Down"), ("Shuffle", "Ctrl+S"), ("Repeat", "Ctrl+R"),
             ("Like the song playing", "Alt+Shift+B"), ("Search", "Ctrl+L or Ctrl+K"), ("Go back", "Alt+Left"),
             ("Go forward", "Alt+Right"), ("Home", "Alt+Shift+H"), ("Lyrics", "Alt+Shift+J"),
             ("Queue", "Alt+Shift+Q"), ("Now playing panel", "Alt+Shift+R"), ("Fold Your Library away", "Alt+Shift+L"),
             ("New playlist", "Ctrl+N"), ("Make a playlist with AI", "Ctrl+Shift+N"), ("Full screen player", "F11"), ("Mini player", "Ctrl+M"),
             ("Stop after this song", "Ctrl+Shift+S"), ("These shortcuts", "Ctrl+/")]


class MusicWindow(QMainWindow):
    progress_text = Signal(str)      # from background work, shown in the toast
    def __init__(self, library: Library | None = None, online: Online | None = None, radio: Radio | None = None,
                 lyrics: Lyrics | None = None, folders: list[Path] | None = None, archive: Archive | None = None,
                 podcasts: Podcasts | None = None, engines: tuple | None = None, mpris: bool = True, serve: bool = False,
                 info: Info | None = None, ai: PlaylistAI | None = None) -> None:
        super().__init__()
        self.setWindowTitle(APP)
        self.setWindowIcon(QIcon.fromTheme("future-music", QIcon.fromTheme("multimedia-audio-player")))
        self.setMinimumSize(780, 560)
        scr = QApplication.primaryScreen()
        room = scr.availableGeometry() if scr else None
        if room is not None and (room.width() < 1300 or room.height() < 840):
            self.resize(min(1280, room.width()), min(820, room.height()))
            QTimer.singleShot(0, self.showMaximized)      # small screens: fill it, so the player bar shows
        else:
            self.resize(1360, 860)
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
        self.info = info                 # artist pictures, bios and covers from online (None: off)
        self.ai = ai or PlaylistAI()     # the offline AI that makes playlists
        self.artist_info: dict[str, dict] = {}
        self._artist_waiting: dict[str, list] = {}
        self.ai_busy = False
        self.art.covers = {k[6:]: v for k, v in self.lib.infos("cover:", 90).items()}
        self.art.found = lambda k, d: self.lib.set_info("cover:" + k, d)
        self._apply_info()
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
        self.progress_text.connect(lambda text: self.toast.show_text(text, 6000))
        self.local: list[Track] = []
        self.lyric_lines: list[tuple[float, str]] = []
        self.lyric_at = -1
        self.dragging = False
        self.downloading: set[str] = set()
        self.page_key = ""
        self.history: list[tuple] = []
        self.hpos = -1
        self.navigating = False
        self.context_key, self.context_name, self.context_arg = "", "", None
        self.now_colour = QColor("#3a3d44")
        self.muted_at = 0
        self.right_mode = ""
        self.was_maximized = False
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(550)
        self.search_timer.timeout.connect(lambda: self.search(self.search_box.text(), typed=True))

        root = QWidget(objectName="main")
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        self.views = QStackedWidget()
        lay.addWidget(self.views)
        shell = QWidget()
        outer = QVBoxLayout(shell)
        outer.setContentsMargins(8, 6, 8, 0)
        outer.setSpacing(8)
        outer.addLayout(self._topbar())
        mid = QHBoxLayout()
        mid.setSpacing(8)
        mid.addWidget(self._library())
        self.main_panel = Panel()
        ml = QVBoxLayout(self.main_panel)
        ml.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        ml.addWidget(self.stack)
        mid.addWidget(self.main_panel, 1)
        mid.addWidget(self._right())
        outer.addLayout(mid, 1)
        outer.addWidget(self._bar())
        self.views.addWidget(shell)
        self.full = FullView(self)
        self.views.addWidget(self.full)
        self.toast = Toast(root)
        self._pages()
        self._wire()
        self._keys()
        self.player.set_volume(self.lib.get("volume", 0.8))
        self.volume.setValue(int(self.lib.get("volume", 0.8) * 100))
        self.apply_sound()
        self.go("home")
        self.refresh_local()
        if self.lib.get("library_folded", False):
            self.fold_library(True)
        if self.lib.get("now_panel", True) and self.width() >= 1200:
            self.show_right("now")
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
        QApplication.instance().installEventFilter(self)

    # ------------------------------------------------------------ layout
    def _topbar(self) -> QHBoxLayout:
        h = QHBoxLayout()
        h.setContentsMargins(4, 2, 4, 0)
        h.setSpacing(6)
        self.menu_btn = tool("more", "Menu")
        self.back_btn = tool("back", "Go back (Alt+Left)")
        self.fwd_btn = tool("forward", "Go forward (Alt+Right)")
        for b in (self.back_btn, self.fwd_btn):
            b.setObjectName("nav")
            b.setEnabled(False)
        self.back_btn.clicked.connect(self.back)
        self.fwd_btn.clicked.connect(self.forward)
        h.addWidget(self.menu_btn)
        h.addWidget(self.back_btn)
        h.addWidget(self.fwd_btn)
        h.addStretch(1)
        self.home_btn = tool("home", "Home (Alt+Shift+H)", size=22)
        self.home_btn.setObjectName("round")
        self.home_btn.setFixedSize(46, 46)
        self.home_btn.clicked.connect(lambda: self.go("home"))
        h.addWidget(self.home_btn)
        self.search_box = QLineEdit(placeholderText="What do you want to play?", objectName="bigsearch")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setMinimumWidth(240)
        self.search_box.setMaximumWidth(500)
        self.search_box.setFixedHeight(46)
        self.search_box.addAction(icon("search", DIM), QLineEdit.LeadingPosition)
        browse = self.search_box.addAction(icon("grid", DIM, TEXT), QLineEdit.TrailingPosition)
        browse.setToolTip("Browse")
        browse.triggered.connect(lambda: (self.search_box.clear(), self.go("search")))
        self.search_box.returnPressed.connect(lambda: self.search(self.search_box.text()))
        self.search_box.textEdited.connect(self._typed)
        self.home_search = self.search_box
        h.addWidget(self.search_box, 3)
        h.addStretch(1)
        self.keys_btn = tool("keyboard", "Keyboard shortcuts (Ctrl+/)")
        self.keys_btn.clicked.connect(self.show_shortcuts)
        h.addWidget(self.keys_btn)
        return h

    def _library(self) -> QFrame:
        self.lib_panel = Panel()
        self.lib_panel.setFixedWidth(300)
        v = QVBoxLayout(self.lib_panel)
        v.setContentsMargins(8, 12, 8, 8)
        v.setSpacing(8)
        row = QHBoxLayout()
        self.lib_btn = QPushButton("  Your Library", objectName="libtitle")
        self.lib_btn.setIcon(icon("library", DIM, TEXT))
        self.lib_btn.setIconSize(QSize(24, 24))
        self.lib_btn.setCursor(Qt.PointingHandCursor)
        self.lib_btn.setToolTip("Fold Your Library away (Alt+Shift+L)")
        self.lib_btn.clicked.connect(lambda: self.fold_library(self.lib_panel.width() > 120))
        row.addWidget(self.lib_btn)
        row.addStretch()
        self.lib_add = tool("plus", "Create a playlist or open one")
        add_menu = QMenu(self)
        add_menu.addAction(icon("music", TEXT), "New playlist", lambda: self.new_playlist())
        add_menu.addAction(icon("orb", TEXT), "Make a playlist with AI…", lambda: self.ai_dialog())
        add_menu.addAction(icon("import", TEXT), "Open a playlist file (.m3u)…", lambda: self.open_m3u())
        add_menu.addAction(icon("link", TEXT), "Import a playlist link…", lambda: self.import_playlist())
        self.lib_add.setMenu(add_menu)
        self.lib_add.setPopupMode(QToolButton.InstantPopup)
        self.lib_add.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        row.addWidget(self.lib_add)
        v.addLayout(row)
        self.lib_chips_box = QWidget()
        chips = QHBoxLayout(self.lib_chips_box)
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(5)
        self.lib_chips: dict[str, Chip] = {}
        for key, text in [("playlists", "Playlists"), ("artists", "Artists"), ("podcasts", "Shows"),
                          ("pc", "This PC")]:
            c = Chip(text)
            c.setStyleSheet("padding: 5px 9px; font-size: 12px;")
            c.clicked.connect(lambda on, k=key: self._lib_filter(k if on else ""))
            chips.addWidget(c)
            self.lib_chips[key] = c
        chips.addStretch()
        v.addWidget(self.lib_chips_box)
        self.lib_filter = ""
        self.pl_list = LibraryList()
        self.pl_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.pl_list.customContextMenuRequested.connect(self._playlist_menu)
        self.pl_list.itemClicked.connect(lambda it: self._open_key(it.data(Qt.UserRole)))
        self.pl_list.itemDoubleClicked.connect(lambda it: self.play_key(it.data(Qt.UserRole)))
        self.pl_list.dropped.connect(self._dropped)
        v.addWidget(self.pl_list, 1)
        return self.lib_panel

    def fold_library(self, fold: bool) -> None:
        self.lib_panel.setFixedWidth(76 if fold else 300)
        self.lib_chips_box.setVisible(not fold)
        self.lib_add.setVisible(not fold)
        self.lib_btn.setText("" if fold else "  Your Library")
        self.lib_btn.setToolTip("Open Your Library (Alt+Shift+L)" if fold else "Fold Your Library away (Alt+Shift+L)")
        self.lib.set("library_folded", fold)
        self.pl_list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff if fold else Qt.ScrollBarAsNeeded)
        self.pl_list.viewport().update()

    def _right(self) -> QFrame:
        self.right = Panel()
        self.right.setFixedWidth(340)
        v = QVBoxLayout(self.right)
        v.setContentsMargins(0, 0, 0, 0)
        self.right_stack = QStackedWidget()
        v.addWidget(self.right_stack)
        # now playing view
        inner = QWidget()
        n = QVBoxLayout(inner)
        n.setContentsMargins(16, 14, 16, 16)
        n.setSpacing(10)
        head = QHBoxLayout()
        self.npv_context = Elided("")
        self.npv_context.setStyleSheet("font-weight: 700; font-size: 15px;")
        self.npv_context.set_clickable(True)
        self.npv_context.clicked.connect(self.open_context)
        head.addWidget(self.npv_context, 1)
        close = tool("close", "Close")
        close.clicked.connect(lambda: self.show_right(""))
        head.addWidget(close)
        n.addLayout(head)
        self.npv_cover = QLabel()
        self.npv_cover.setFixedSize(306, 306)
        n.addWidget(self.npv_cover)
        line = QHBoxLayout()
        txt = QVBoxLayout()
        txt.setSpacing(0)
        self.npv_title = Elided("Nothing playing")
        self.npv_title.setStyleSheet("font-size: 22px; font-weight: 800;")
        self.npv_artist = Elided("")
        self.npv_artist.setObjectName("dim")
        self.npv_artist.setStyleSheet("font-size: 15px;")
        self.npv_artist.clicked.connect(lambda: self.player.track and self.open_artist(self.player.track.artist))
        txt.addWidget(self.npv_title)
        txt.addWidget(self.npv_artist)
        line.addLayout(txt, 1)
        self.npv_like = tool("heart", "Like (Alt+Shift+B)", size=22)
        self.npv_like.clicked.connect(self.toggle_like)
        line.addWidget(self.npv_like)
        n.addLayout(line)
        # about the artist
        self.npv_artist_card = QFrame(objectName="card")
        a = QVBoxLayout(self.npv_artist_card)
        a.setContentsMargins(0, 0, 0, 16)
        a.setSpacing(8)
        self.npv_artist_pic = QLabel()
        self.npv_artist_pic.setFixedSize(306, 180)
        self.npv_artist_pic.hide()
        a.addWidget(self.npv_artist_pic)
        self.npv_about_head = QLabel("About the artist", styleSheet="font-weight: 700; font-size: 15px;")
        a.addWidget(self.npv_about_head)
        self.npv_artist_name = Elided("")
        self.npv_artist_name.setStyleSheet("font-weight: 700; font-size: 18px;")
        a.addWidget(self.npv_artist_name)
        self.npv_artist_facts = QLabel("", objectName="dim")
        self.npv_artist_facts.setWordWrap(True)
        self.npv_artist_facts.hide()
        a.addWidget(self.npv_artist_facts)
        self.npv_artist_bio = QLabel("", objectName="dim")
        self.npv_artist_bio.setWordWrap(True)
        self.npv_artist_bio.hide()
        a.addWidget(self.npv_artist_bio)
        for wdg in (self.npv_about_head, self.npv_artist_name, self.npv_artist_facts, self.npv_artist_bio):
            wdg.setContentsMargins(16, 0, 16, 0)
        ar = QHBoxLayout()
        go_artist = QPushButton("Go to artist", objectName="pill")
        go_artist.clicked.connect(lambda: self.player.track and self.open_artist(self.player.track.artist))
        self.npv_follow = QPushButton("Follow", objectName="pill")
        self.npv_follow.clicked.connect(lambda: self.player.track and self.follow_artist(self.player.track.artist))
        ar.setContentsMargins(16, 0, 16, 0)
        ar.addWidget(go_artist)
        ar.addWidget(self.npv_follow)
        ar.addStretch()
        a.addLayout(ar)
        n.addWidget(self.npv_artist_card)
        # lyrics preview
        self.npv_lyrics_card = QFrame(objectName="card")
        lc = QVBoxLayout(self.npv_lyrics_card)
        lc.setContentsMargins(16, 14, 16, 16)
        lr = QHBoxLayout()
        lr.addWidget(QLabel("Lyrics", styleSheet="font-weight: 700; font-size: 15px;"))
        lr.addStretch()
        show = QPushButton("Show lyrics", objectName="link")
        show.clicked.connect(lambda: self.go("lyrics"))
        lr.addWidget(show)
        lc.addLayout(lr)
        self.npv_lyrics = QLabel("")
        self.npv_lyrics.setWordWrap(True)
        self.npv_lyrics.setTextFormat(Qt.RichText)
        lc.addWidget(self.npv_lyrics)
        n.addWidget(self.npv_lyrics_card)
        # next in queue
        self.npv_next_card = QFrame(objectName="card")
        nc = QVBoxLayout(self.npv_next_card)
        nc.setContentsMargins(16, 14, 16, 16)
        nr = QHBoxLayout()
        nr.addWidget(QLabel("Next in queue", styleSheet="font-weight: 700; font-size: 15px;"))
        nr.addStretch()
        openq = QPushButton("Open queue", objectName="link")
        openq.clicked.connect(lambda: self.show_right("queue"))
        nr.addWidget(openq)
        nc.addLayout(nr)
        nx = QHBoxLayout()
        self.npv_next_art = QLabel()
        self.npv_next_art.setFixedSize(48, 48)
        nx.addWidget(self.npv_next_art)
        self.npv_next = Elided("Nothing up next")
        nx.addWidget(self.npv_next, 1)
        nc.addLayout(nx)
        n.addWidget(self.npv_next_card)
        n.addStretch()
        self.right_stack.addWidget(self._scroll(inner))
        # queue
        qw = QWidget()
        q = QVBoxLayout(qw)
        q.setContentsMargins(12, 14, 12, 12)
        qh = QHBoxLayout()
        qh.addWidget(QLabel("Queue", styleSheet="font-weight: 700; font-size: 17px;"))
        qh.addStretch()
        clear = QPushButton("Clear", objectName="link")
        clear.clicked.connect(lambda: (self.queue.clear_upcoming(), self._show_queue()))
        qh.addWidget(clear)
        qclose = tool("close", "Close")
        qclose.clicked.connect(lambda: self.show_right(""))
        qh.addWidget(qclose)
        q.addLayout(qh)
        q.addWidget(QLabel("Now playing", styleSheet="font-weight: 700; font-size: 15px;"))
        self.queue_now = QListWidget()
        self.queue_now.setItemDelegate(TwoLineDelegate(self.queue_now, 44))
        self.queue_now.setFixedHeight(64)
        self.queue_now.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        q.addWidget(self.queue_now)
        self.queue_label = QLabel("Next up", styleSheet="font-weight: 700; font-size: 15px;")
        q.addWidget(self.queue_label)
        self.queue_view = QListWidget()
        self.queue_view.setItemDelegate(TwoLineDelegate(self.queue_view, 44))
        self.queue_view.setMouseTracking(True)
        self.queue_view.setIconSize(QSize(44, 44))
        self.queue_view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.queue_view.itemDoubleClicked.connect(lambda it: self._jump(self.queue_view.row(it)))
        self.queue_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.queue_view.customContextMenuRequested.connect(self._queue_menu)
        self.queue_view.setDragDropMode(QAbstractItemView.InternalMove)
        self.queue_view.model().rowsMoved.connect(self._queue_dragged)
        q.addWidget(self.queue_view, 1)
        self.right_stack.addWidget(qw)
        self.right.hide()
        return self.right

    def show_right(self, mode: str) -> None:
        """"now", "queue" or "" (closed). Pressing the button for what is open closes it."""
        self.right_mode = mode
        if mode:
            self.right_stack.setCurrentIndex(0 if mode == "now" else 1)
            self.right.show()
        else:
            self.right.hide()
        self.lib.set("now_panel", mode == "now")
        for b, m in ((self.now_btn, "now"), (self.queue_btn, "queue")):
            b.blockSignals(True)
            b.setChecked(mode == m)
            b.blockSignals(False)
        if mode == "queue":
            self._show_queue()

    def _bar(self) -> QFrame:
        bar = QFrame(objectName="bar")
        bar.setFixedHeight(80)
        h = QHBoxLayout(bar)
        h.setContentsMargins(8, 8, 8, 8)
        # now playing
        lw = QWidget()
        left = QHBoxLayout(lw)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(12)
        self.now_art = QLabel()
        self.now_art.setFixedSize(56, 56)
        self.now_art.setPixmap(placeholder(56))
        self.now_art.setCursor(Qt.PointingHandCursor)
        self.now_art.setToolTip("Now playing panel")
        left.addWidget(self.now_art)
        txt = QVBoxLayout()
        txt.setSpacing(0)
        self.now_title = Elided("Nothing playing")
        self.now_title.setStyleSheet("font-weight: 600; font-size: 14px;")
        self.now_title.clicked.connect(self.open_context)
        self.now_artist = Elided("Search for a song to start")
        self.now_artist.setObjectName("dim")
        self.now_artist.setStyleSheet("font-size: 12px;")
        txt.addStretch()
        txt.addWidget(self.now_title)
        txt.addWidget(self.now_artist)
        txt.addStretch()
        left.addLayout(txt, 1)
        self.like_btn = tool("heart", "Like (Alt+Shift+B)", True)
        self.like_btn.setIcon(self._heart_icon())
        self.like_btn.clicked.connect(self.toggle_like)
        left.addWidget(self.like_btn)
        lw.setMinimumWidth(180)
        lw.setMaximumWidth(380)
        h.addWidget(lw, 3)
        # controls
        mid = QVBoxLayout()
        mid.setSpacing(2)
        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch()
        self.shuffle_btn = tool("shuffle", "Shuffle (Ctrl+S)", True)
        self.prev_btn = tool("previous", "Previous (Ctrl+Left)", size=20)
        self.play_btn = tool("play", "Play or pause (Space)", size=20)
        self.play_btn.setIcon(icon("play", "#111111"))
        self.play_btn.setObjectName("play")
        self.play_btn.setFixedSize(36, 36)
        self.next_btn = tool("next", "Next (Ctrl+Right)", size=20)
        self.repeat_btn = tool("repeat", "Repeat: off (Ctrl+R)", True)
        for b in (self.shuffle_btn, self.prev_btn, self.play_btn, self.next_btn, self.repeat_btn):
            btns.addWidget(b)
        btns.addStretch()
        mid.addLayout(btns)
        seek = QHBoxLayout()
        self.t_now = QLabel("0:00", objectName="time")
        self.t_end = QLabel("0:00", objectName="time")
        self.t_now.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.t_now.setFixedWidth(40)
        self.t_end.setFixedWidth(40)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.setAccessibleName("Position in song")
        seek.addWidget(self.t_now)
        seek.addWidget(self.seek, 1)
        seek.addWidget(self.t_end)
        mid.addLayout(seek)
        mw = QWidget()
        mw.setLayout(mid)
        mw.setMaximumWidth(720)
        h.addWidget(mw, 4)
        # right side
        rw = QWidget()
        rt = QHBoxLayout(rw)
        rt.setContentsMargins(0, 0, 0, 0)
        rt.setSpacing(2)
        rt.addStretch()
        self.now_btn = tool("now-playing", "Now playing panel (Alt+Shift+R)", True)
        self.lyrics_btn = tool("lyrics", "Lyrics (Alt+Shift+J)", True)
        self.queue_btn = tool("queue", "Queue (Alt+Shift+Q)", True)
        self.sound_btn = tool("equaliser", "Sound: equaliser, crossfade and even volume")
        self.dl_btn = tool("download", "Download for offline")
        self.mini_btn = tool("mini", "Mini player (Ctrl+M)")
        self.vol_icon = tool("volume", "Mute")
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(96)
        self.volume.setAccessibleName("Volume")
        self.full_btn = tool("fullscreen", "Full screen (F11)")
        for w in (self.now_btn, self.lyrics_btn, self.queue_btn, self.sound_btn, self.dl_btn, self.mini_btn,
                  self.vol_icon, self.volume, self.full_btn):
            rt.addWidget(w)
        rw.setMinimumWidth(180)
        rw.setMaximumWidth(420)
        h.addWidget(rw, 3)
        return bar

    @staticmethod
    def _scroll(inner: QWidget) -> QScrollArea:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sa.setWidget(inner)
        sa.viewport().setAutoFillBackground(False)
        inner.setAutoFillBackground(False)
        return sa

    def _page(self, title: str, sub: str = "") -> tuple[QScrollArea, QVBoxLayout]:
        inner = Glow()
        v = QVBoxLayout(inner)
        v.setContentsMargins(24, 22, 24, 24)
        v.setSpacing(10)
        h = QLabel(title, objectName="h1")
        v.addWidget(h)
        if sub:
            s = QLabel(sub, objectName="dim")
            s.setWordWrap(True)
            v.addWidget(s)
        sa = self._scroll(inner)
        sa.title_label = h
        sa.glow = inner
        return sa, v

    def _collection(self, key: str, kind: str, round_art: bool = False) -> tuple[QScrollArea, QVBoxLayout]:
        """A page with a coloured header (playlist, album, show, artist, Liked songs) and its songs."""
        inner = QWidget(objectName="page")
        outer = QVBoxLayout(inner)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = Header(kind, round_art)
        outer.addWidget(head)
        body = QVBoxLayout()
        body.setContentsMargins(24, 4, 24, 24)
        body.setSpacing(10)
        outer.addLayout(body)
        sa = self._scroll(inner)
        sa.header, sa.title_label = head, head.title
        sa.key = key
        return sa, body

    def _pages(self) -> None:
        self.pages: dict[str, QWidget] = {}
        # ---- home
        sa, v = self._page("")
        sa.title_label.hide()
        self.home_title = sa.title_label
        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.home_chips: dict[str, Chip] = {}
        for key, text in [("all", "All"), ("music", "Music"), ("podcasts", "Podcasts"), ("radio", "Radio")]:
            c = Chip(text)
            c.clicked.connect(lambda _on, k=key: self._home_chip(k))
            chips.addWidget(c)
            self.home_chips[key] = c
        self.home_chips["all"].setChecked(True)
        chips.addStretch()
        self.home_ai = QPushButton("  Make a playlist with AI", objectName="outline")
        self.home_ai.setIcon(icon("orb", TEXT))
        self.home_ai.setToolTip("Describe what you want to hear and the built-in AI picks the songs (Ctrl+Shift+N)")
        self.home_ai.clicked.connect(lambda: self.ai_dialog())
        chips.addWidget(self.home_ai)
        v.addLayout(chips)
        v.addSpacing(6)
        self.tiles = TileGrid()
        v.addWidget(self.tiles)
        self.shelves: dict[str, tuple] = {}
        for key, title, round_art in [("recent", "Recently played", False), ("top", "Your top songs", False),
                                      ("mixes", "Made for you", False), ("artists", "Your favourite artists", True),
                                      ("shows", "Your shows", False)]:
            row, lab, more = section(title, "Show all" if key in ("recent", "top", "shows") else "")
            shelf = Shelf(self.art, round_art)
            shelf.play_from.connect(self.play_list)
            shelf.open_item.connect(self.open_item)
            shelf.menu_for.connect(self.fill_menu)
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 18, 0, 0)
            bl.setSpacing(4)
            bl.addLayout(row)
            bl.addWidget(shelf)
            v.addWidget(box)
            self.shelves[key] = (box, shelf)
            if more is not None:
                more.clicked.connect(lambda _=False, k=key: self.show_all(k))
        self.recent_cards = self.shelves["recent"][1]
        self.top_cards = self.shelves["top"][1]
        self.home_empty = QLabel("Songs you play show up here. Search for something above, open Radio for live "
                                 "stations, or find a podcast.", objectName="dim")
        self.home_empty.setWordWrap(True)
        v.addWidget(self.home_empty)
        v.addStretch()
        self.pages["home"] = sa
        # ---- search
        sa, v = self._page("Search")
        sa.title_label.hide()
        self.search_browse = QWidget()
        bv = QVBoxLayout(self.search_browse)
        bv.setContentsMargins(0, 0, 0, 0)
        self.recent_box = QWidget()
        rb = QVBoxLayout(self.recent_box)
        rb.setContentsMargins(0, 0, 0, 10)
        rb.addWidget(QLabel("Recent searches", objectName="h2"))
        self.recent_row = QHBoxLayout()
        self.recent_row.setSpacing(8)
        rb.addLayout(self.recent_row)
        bv.addWidget(self.recent_box)
        bv.addWidget(QLabel("Browse all", objectName="h2"))
        grid = QGridLayout()
        grid.setSpacing(16)
        for i, (name, colour, ic, tag) in enumerate(GENRE_TILES):
            g = GenreTile(name, colour, ic)
            g.clicked.connect(lambda n=name, t=tag: self.browse(n, t))
            grid.addWidget(g, i // 4, i % 4)
        bv.addLayout(grid)
        v.addWidget(self.search_browse)
        self.search_results = QWidget()
        rv = QVBoxLayout(self.search_results)
        rv.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.setSpacing(20)
        best = QVBoxLayout()
        best.addWidget(QLabel("Top result", objectName="h2"))
        self.top_result = QFrame(objectName="card")
        self.top_result.setFixedHeight(236)
        self.top_result.setCursor(Qt.PointingHandCursor)
        tr = QVBoxLayout(self.top_result)
        tr.setContentsMargins(20, 20, 20, 20)
        self.top_art = QLabel()
        self.top_art.setFixedSize(96, 96)
        tr.addWidget(self.top_art)
        tr.addSpacing(10)
        self.top_title = Elided("")
        self.top_title.setStyleSheet("font-size: 30px; font-weight: 800;")
        tr.addWidget(self.top_title)
        trow = QHBoxLayout()
        self.top_sub = Elided("")
        self.top_sub.setObjectName("dim")
        trow.addWidget(self.top_sub, 1)
        self.top_play = PlayButton(48)
        self.top_play.clicked.connect(lambda: self._play_top(True))
        trow.addWidget(self.top_play)
        tr.addLayout(trow)
        self.top_result.mouseReleaseEvent = lambda _e: self._play_top(False)
        best.addWidget(self.top_result)
        best.addStretch()
        top.addLayout(best, 2)
        songs = QVBoxLayout()
        songs.addWidget(QLabel("Songs", objectName="h2"))
        self.top_songs = TrackList(self.art)
        self.top_songs.setHeaderHidden(True)
        self.top_songs.hideColumn(0)
        self.top_songs.hideColumn(2)
        songs.addWidget(self.top_songs)
        songs.addStretch()
        top.addLayout(songs, 3)
        rv.addLayout(top)
        row = QHBoxLayout()
        self.search_info = QLabel("", objectName="dim")
        row.addWidget(self.search_info, 1)
        imp = QPushButton("Import playlist link", objectName="pill")
        imp.clicked.connect(lambda: self.import_playlist())
        row.addWidget(imp)
        rv.addSpacing(14)
        rv.addWidget(QLabel("All results", objectName="h2"))
        rv.addLayout(row)
        self.search_list = TrackList(self.art)
        rv.addWidget(self.search_list)
        v.addWidget(self.search_results)
        self.search_results.hide()
        v.addStretch()
        self.pages["search"] = sa
        # ---- radio
        sa, v = self._page("Radio", "Thousands of live stations from around the world, from the free radio-browser.info directory.")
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
            b = Chip(g)
            b.setCheckable(False)
            b.clicked.connect(lambda _=False, g=g: self.radio_search(tag=g.lower()))
            chips.addWidget(b)
        chips.addStretch()
        v.addLayout(chips)
        self.radio_info = QLabel("", objectName="dim")
        v.addWidget(self.radio_info)
        self.radio_list = TrackList(self.art, show_album=False)
        v.addWidget(self.radio_list)
        v.addStretch()
        self.pages["radio"] = sa
        # ---- podcasts
        sa, v = self._page("Podcasts", "Search for shows, or paste a podcast's RSS link. New episodes show up when you open a show.")
        self.pod_box = QLineEdit(placeholderText="Search podcasts, or paste an RSS link")
        self.pod_box.setClearButtonEnabled(True)
        self.pod_box.returnPressed.connect(lambda: self.pod_search(self.pod_box.text()))
        v.addWidget(self.pod_box)
        self.pod_info = QLabel("", objectName="dim")
        v.addWidget(self.pod_info)
        self.pod_list = TrackList(self.art, show_album=False)
        v.addWidget(self.pod_list)
        v.addStretch()
        self.pages["podcasts"] = sa
        # ---- lyrics
        self.lyrics_page = Glow(full=True)
        lv = QVBoxLayout(self.lyrics_page)
        lv.setContentsMargins(40, 30, 40, 20)
        self.lyric_view = QListWidget(objectName="lyrics")
        self.lyric_view.setWordWrap(True)
        self.lyric_view.setSelectionMode(QAbstractItemView.NoSelection)
        self.lyric_view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.lyric_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lyric_view.itemClicked.connect(self._lyric_clicked)
        lv.addWidget(self.lyric_view)
        self.pages["lyrics"] = self.lyrics_page
        # ---- song collections
        for key, kind, round_art in [("liked", "Playlist", False), ("downloads", "Saved for offline", False),
                                     ("files", "On this PC", False), ("playlist", "Playlist", False),
                                     ("folder", "Album", False), ("artist", "Artist", True)]:
            sa, v = self._collection(key, kind, round_art)
            head = sa.header
            shuf = tool("shuffle", "Shuffle (Ctrl+S)", True, size=26)
            shuf.setFixedSize(44, 44)
            shuf.setChecked(self.queue.shuffle)
            shuf.clicked.connect(lambda on: self.shuffle_btn.setChecked(on))
            head.actions.addWidget(shuf)
            sa.shuffle = shuf
            if key in ("playlist", "folder", "liked"):
                dl = tool("downloads", "Download all for offline", size=26)
                dl.setFixedSize(44, 44)
                dl.clicked.connect(lambda _=False, s=sa: self.download([t for t in s.list.tracks if t.source in SAVABLE]))
                head.actions.addWidget(dl)
            if key == "folder":
                self.sub_btn = QPushButton("Follow", objectName="outline")
                self.sub_btn.clicked.connect(self.toggle_follow)
                head.actions.addWidget(self.sub_btn)
            if key == "artist":
                self.artist_follow = QPushButton("Follow", objectName="outline")
                self.artist_follow.clicked.connect(lambda: self.follow_artist(self.artist_name))
                head.actions.addWidget(self.artist_follow)
                radio = QPushButton("Artist radio", objectName="outline")
                radio.setIcon(icon("song-radio", TEXT))
                radio.clicked.connect(lambda: self.artist_name and self.song_radio(
                    Track("online", "", "", self.artist_name, "", 0, "", {})))
                head.actions.addWidget(radio)
            if key == "files":
                folder = QPushButton("Choose folders…", objectName="outline")
                folder.clicked.connect(self.choose_folders)
                head.actions.addWidget(folder)
                rescan = QPushButton("Look again", objectName="outline")
                rescan.clicked.connect(self.refresh_local)
                head.actions.addWidget(rescan)
            more = tool("more", "More", size=26)
            more.setFixedSize(44, 44)
            more.clicked.connect(lambda _=False, s=sa, b=more: self._page_menu(s, b))
            head.actions.addWidget(more)
            head.actions.addStretch()
            if key == "artist":
                v.addWidget(QLabel("Popular", objectName="h2"))
            lst = TrackList(self.art)
            v.addWidget(lst)
            info = QLabel("", objectName="dim")
            info.setWordWrap(True)
            v.addWidget(info)
            if key == "artist":
                self.artist_albums_label = QLabel("Discography", objectName="h2")
                v.addWidget(self.artist_albums_label)
                self.artist_albums = Shelf(self.art)
                self.artist_albums.open_item.connect(self.open_item)
                self.artist_albums.play_from.connect(self.play_list)
                v.addWidget(self.artist_albums)
                self.artist_about_label = QLabel("About", objectName="h2")
                v.addWidget(self.artist_about_label)
                self.artist_about = QFrame(objectName="about")
                ab = QHBoxLayout(self.artist_about)
                ab.setContentsMargins(0, 0, 24, 0)
                ab.setSpacing(24)
                self.about_pic = QLabel()
                self.about_pic.setFixedSize(300, 300)
                ab.addWidget(self.about_pic, 0, Qt.AlignTop)
                abt = QVBoxLayout()
                abt.setContentsMargins(0, 22, 0, 22)
                abt.setSpacing(10)
                self.about_facts = QLabel("")
                self.about_facts.setWordWrap(True)
                self.about_facts.setStyleSheet("font-size: 15px; font-weight: 700;")
                abt.addWidget(self.about_facts)
                self.about_bio = QLabel("")
                self.about_bio.setWordWrap(True)
                self.about_bio.setStyleSheet(f"font-size: 15px; color: {DIM}; line-height: 140%;")
                abt.addWidget(self.about_bio)
                self.about_link = QPushButton("Read more on Wikipedia", objectName="link")
                self.about_link.clicked.connect(lambda: self.about_link.property("url") and QDesktopServices.openUrl(
                    QUrl(self.about_link.property("url"))))
                abt.addWidget(self.about_link, 0, Qt.AlignLeft)
                abt.addStretch()
                ab.addLayout(abt, 1)
                v.addWidget(self.artist_about)
                self.artist_about_label.hide()
                self.artist_about.hide()
            v.addStretch()
            head.play.clicked.connect(lambda _=False, s=sa: self._play_page(s))
            sa.list, sa.info = lst, info
            self.pages[key] = sa
        for w in self.pages.values():
            self.stack.addWidget(w)
        self.refresh_playlists()

    def _wire(self) -> None:
        for lst in self.findChildren(TrackList):
            lst.play_from.connect(self.play_list)
            lst.menu_for.connect(self.fill_menu)
            lst.like.connect(lambda t: self._like_many([t], not self.lib.is_liked(t)))
            lst.toggle_play.connect(self.player.toggle)
            lst.is_liked = self.lib.is_liked
        p = self.player
        p.track_changed.connect(self._on_track)
        p.position.connect(self._on_position)
        p.playing.connect(self._on_playing)
        self.sound_btn.clicked.connect(self.sound_dialog)
        self.mini_btn.clicked.connect(self.show_mini)
        p.track_changed.connect(lambda _t: self.mini is not None and self.mini.sync())
        p.playing.connect(lambda _on: self.mini is not None and self.mini.sync())
        self.now_artist.clicked.connect(lambda: self.player.track and self.open_artist(self.player.track.artist))
        self.now_art.mousePressEvent = lambda _e: self.show_right("" if self.right_mode == "now" else "now")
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
        self.vol_icon.clicked.connect(self.toggle_mute)
        self.now_btn.toggled.connect(lambda on: self.show_right("now" if on else ""))
        self.queue_btn.toggled.connect(lambda on: self.show_right("queue" if on else ""))
        self.lyrics_btn.clicked.connect(self.toggle_lyrics)
        self.full_btn.clicked.connect(self.enter_full)
        self.dl_btn.clicked.connect(lambda: self.player.track and self.download([self.player.track]))
        self.queue.shuffle = self.lib.get("shuffle", False)
        self.queue.repeat = self.lib.get("repeat", OFF)
        self.shuffle_btn.setChecked(self.queue.shuffle)
        self._show_repeat()

    def _keys(self) -> None:
        for seq, fn in [(Qt.Key_Space, self._space), ("Ctrl+Right", lambda: self.next()), ("Ctrl+Left", self.previous),
                        ("Shift+Right", lambda: self._skip(5)), ("Shift+Left", lambda: self._skip(-5)),
                        ("Ctrl+F", self.focus_search), ("Ctrl+L", self.focus_search), ("Ctrl+K", self.focus_search),
                        ("Alt+Shift+B", self.toggle_like),
                        ("Ctrl+S", lambda: self.shuffle_btn.toggle()), ("Ctrl+R", self._repeat),
                        ("Ctrl+Up", lambda: self.volume.setValue(self.volume.value() + 5)),
                        ("Ctrl+Down", lambda: self.volume.setValue(self.volume.value() - 5)),
                        ("Alt+Left", self.back), ("Alt+Right", self.forward), ("Alt+Shift+H", lambda: self.go("home")),
                        ("Alt+Shift+J", self.toggle_lyrics), ("Alt+Shift+Q", lambda: self.queue_btn.toggle()),
                        ("Alt+Shift+R", lambda: self.now_btn.toggle()),
                        ("Alt+Shift+L", lambda: self.fold_library(self.lib_panel.width() > 120)),
                        ("Ctrl+N", lambda: self.new_playlist()),
                        ("Ctrl+Shift+N", lambda: self.ai_dialog()), ("F11", self.toggle_full), ("Escape", self.leave_full),
                        ("Ctrl+/", self.show_shortcuts), ("Ctrl+?", self.show_shortcuts)]:
            QShortcut(QKeySequence(seq), self, fn)
        self.menuBar().hide()
        m = QMenu(self)
        self.app_menu = m
        self.menu_btn.setMenu(m)
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu_btn.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        for text, fn in [("Import playlist link…", self.import_playlist), ("Choose music folders…", self.choose_folders),
                         ("Clear listening history", self.clear_history)]:
            a = QAction(text, self)
            a.triggered.connect(lambda _=False, fn=fn: fn())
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
        pics = m.addMenu(icon("artist", TEXT), "Pictures and info")
        self.info_action = QAction("Get artist pictures, covers and info online", self, checkable=True)
        self.info_action.setChecked(self.info_on())
        self.info_action.setEnabled(self.info is not None)
        self.info_action.toggled.connect(lambda on: (self.lib.set("online_info", on), self._apply_info()))
        pics.addAction(self.info_action)
        self.covers_action = QAction("Use album covers instead of video pictures", self, checkable=True)
        self.covers_action.setChecked(bool(self.lib.get("better_covers", True)))
        self.covers_action.toggled.connect(lambda on: (self.lib.set("better_covers", on), self._apply_info()))
        pics.addAction(self.covers_action)
        pics.addSeparator()
        pics.addAction("Find pictures and info for all my music now", self.import_all_info)
        a = QAction(icon("orb", TEXT), "Make a playlist with AI…", self)
        a.triggered.connect(lambda: self.ai_dialog())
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
        self.addAction(self.stop_after_action)
        a = QAction(icon("mini", TEXT), "Mini player", self)
        a.setShortcut(QKeySequence("Ctrl+M"))
        a.triggered.connect(self.show_mini)
        m.addAction(a)
        self.addAction(a)
        a = QAction(icon("fullscreen", TEXT), "Full screen player", self)
        a.triggered.connect(self.enter_full)
        m.addAction(a)
        self.keep_action = QAction(icon("keep-downloaded", TEXT), "Keep liked songs downloaded", self, checkable=True)
        self.keep_action.setChecked(bool(self.lib.get("keep_liked", False)))
        self.keep_action.toggled.connect(self.set_keep_liked)
        m.addAction(self.keep_action)
        a = QAction(icon("storage", TEXT), "Space for downloads…", self)
        a.triggered.connect(self.choose_limit)
        m.addAction(a)
        m.addSeparator()
        a = QAction(icon("keyboard", TEXT), "Keyboard shortcuts", self)
        a.triggered.connect(self.show_shortcuts)
        m.addAction(a)
        a = QAction("About Future Music", self)
        a.triggered.connect(self.about)
        m.addAction(a)
        a = QAction("Quit", self)
        a.setShortcut(QKeySequence.Quit)
        a.triggered.connect(self.close)
        m.addAction(a)
        self.addAction(a)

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

    def _skip(self, sec: float) -> None:
        t = self.player.track
        if t and t.source != "radio" and not t.extra.get("live"):
            self.player.seek(max(0.0, self.player.time() + sec))

    def focus_search(self) -> None:
        if self.views.currentWidget() is self.full:
            self.leave_full()
        self.go("search")
        self.search_box.setFocus()
        self.search_box.selectAll()

    def show_shortcuts(self) -> None:
        d = QDialog(self)
        d.setWindowTitle("Keyboard shortcuts")
        d.setStyleSheet(STYLE)
        g = QGridLayout(d)
        g.setContentsMargins(24, 20, 24, 20)
        g.setHorizontalSpacing(30)
        g.addWidget(QLabel("Keyboard shortcuts", objectName="h2"), 0, 0, 1, 4)
        half = (len(SHORTCUTS) + 1) // 2
        for i, (what, keys) in enumerate(SHORTCUTS):
            col = 0 if i < half else 2
            r = 1 + (i if i < half else i - half)
            g.addWidget(QLabel(what), r, col)
            k = QLabel(keys, objectName="key")
            g.addWidget(k, r, col + 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(d.reject)
        g.addWidget(bb, 2 + half, 0, 1, 4)
        d.exec()

    # ------------------------------------------------------------ going back and forward
    def _remember(self, entry: tuple) -> None:
        if self.navigating:
            return
        if 0 <= self.hpos < len(self.history) and self.history[self.hpos] == entry:
            return
        self.history = self.history[:self.hpos + 1] + [entry]
        self.history = self.history[-60:]
        self.hpos = len(self.history) - 1
        self._nav_buttons()

    def _nav_buttons(self) -> None:
        self.back_btn.setEnabled(self.hpos > 0)
        self.fwd_btn.setEnabled(self.hpos < len(self.history) - 1)

    def _visit(self, entry: tuple) -> None:
        self.navigating = True
        try:
            kind, arg = entry
            if kind == "go":
                self.go(arg)
            elif kind == "folder":
                self.open_folder(arg)
            elif kind == "artist":
                self.open_artist(arg)
            elif kind == "all":
                self.show_all(arg)
        finally:
            self.navigating = False
        self._nav_buttons()

    def back(self) -> None:
        if self.views.currentWidget() is self.full:
            self.leave_full()
            return
        if self.hpos > 0:
            self.hpos -= 1
            self._visit(self.history[self.hpos])

    def forward(self) -> None:
        if self.hpos < len(self.history) - 1:
            self.hpos += 1
            self._visit(self.history[self.hpos])

    def eventFilter(self, obj, e) -> bool:           # noqa: N802 (Qt name)
        if e.type() == QEvent.MouseButtonPress and e.button() in (Qt.BackButton, Qt.ForwardButton):
            w = obj.window() if isinstance(obj, QWidget) else None
            if w is self:
                self.back() if e.button() == Qt.BackButton else self.forward()
                return True
        return False

    # ------------------------------------------------------------ full screen
    def enter_full(self) -> None:
        if self.views.currentWidget() is self.full:
            return
        self.was_maximized = self.isMaximized()
        self.full.sync()
        self.full.show_lines(self.lyric_lines, self.lyric_at)
        self.views.setCurrentWidget(self.full)
        self.showFullScreen()

    def leave_full(self) -> None:
        if self.views.currentWidget() is not self.full:
            return
        self.views.setCurrentIndex(0)
        self.showMaximized() if self.was_maximized else self.showNormal()

    def toggle_full(self) -> None:
        self.leave_full() if self.views.currentWidget() is self.full else self.enter_full()

    def toggle_lyrics(self) -> None:
        if self.page_key == "lyrics":
            self.back()
        else:
            self.go("lyrics")

    def toggle_mute(self) -> None:
        if self.volume.value() > 0:
            self.muted_at = self.volume.value()
            self.volume.setValue(0)
        else:
            self.volume.setValue(self.muted_at or 60)

    # ------------------------------------------------------------ pages
    @staticmethod
    def _greeting() -> str:
        h = time.localtime().tm_hour
        return "Good morning" if h < 12 else "Good afternoon" if h < 18 else "Good evening"

    def _show_page(self, w: QWidget) -> None:
        self.stack.setCurrentWidget(w)
        if isinstance(w, QScrollArea):
            w.verticalScrollBar().setValue(0)
        self.lyrics_btn.setChecked(self.page_key == "lyrics")
        self._select_library()

    def _select_library(self) -> None:
        key = self.page_key
        if key == "artist":
            key = "artist:" + self.artist_name
        elif key == "folder" and self.folder_track is not None:
            key = "show:" + self.folder_track.ref
        self.pl_list.blockSignals(True)
        self.pl_list.clearSelection()
        for i in range(self.pl_list.count()):
            it = self.pl_list.item(i)
            if it.data(Qt.UserRole) == key:
                it.setSelected(True)
                self.pl_list.setCurrentItem(it)
        self.pl_list.blockSignals(False)

    def _fill(self, w, kind: str, title: str, tracks: list, meta: str = "", cover: QPixmap | None = None,
              first_art: bool = True, empty: str = "") -> None:
        """Put a collection on its page: header text, picture (and its colour), songs."""
        head = w.header
        head.kind.setText(kind)
        w.title_label.setText(title)
        n = len(tracks)
        secs = sum(t.duration or 0 for t in tracks)
        length = ""
        if secs >= 3600:
            length = f", about {secs // 3600} hr {secs % 3600 // 60} min"
        elif secs > 0:
            length = f", {secs // 60} min {secs % 60} sec"
        head.meta.setText(meta or (f"{n} song{'s' if n != 1 else ''}{length}" if n else ""))
        w.list.set_tracks(tracks)
        w.info.setText("" if tracks else empty)
        if cover is not None:
            head.set_cover(cover)
        elif first_art and tracks:
            head.set_cover(placeholder(196, "music"), name_colour(title))
            self.art.get(tracks[0], 196, lambda pix, h=head, t=title: h.set_cover(pix) if h.title.text() == t else None)
        else:
            head.set_cover(placeholder(196, "music"), name_colour(title))
        self._mark_playing()

    def go(self, key: str) -> None:
        if key.startswith("artist:"):
            self.open_artist(key[7:])
            return
        if key.startswith("show:"):
            show = next((t for t in self.followed() if t.ref == key[5:]), None)
            if show:
                self.open_folder(show)
            return
        self._remember(("go", key))
        self.page_key = key
        if key.startswith("smart:"):
            which = key[6:]
            w = self.pages["playlist"]
            name = dict((k, t) for k, t, _i in SMART)[which]
            self._fill(w, "Made for you", name, self.lib.smart(which, self.local), empty=SMART_EMPTY[which],
                       cover=gradient_tile(196, "#2d6cdf", "#7b2ff7", dict((k, i) for k, _t, i in SMART)[which]))
            self._show_page(w)
            return
        if key.startswith("pl:"):
            pid = int(key[3:])
            w = self.pages["playlist"]
            self._fill(w, "Playlist", self.lib.playlist_name(pid), self.lib.playlist(pid),
                       empty="This playlist is empty. Right-click any song and choose Add to playlist, "
                             "or drag songs onto the playlist in Your Library.")
            self._show_page(w)
            return
        if key == "home":
            self._fill_home()
        elif key == "search":
            self._search_mode()
        elif key == "liked":
            w = self.pages["liked"]
            liked = self.lib.liked()
            self._fill(w, "Playlist", "Liked songs", liked, cover=liked_tile(196),
                       empty="Songs you like show up here. Press ♡ on any song.")
        elif key == "downloads":
            w = self.pages["downloads"]
            self._fill(w, "Saved for offline", "Downloads", [], cover=gradient_tile(196, "#1e7f5c", "#0b3d2c", "downloads"))
            w.info.setText("Looking…")

            def done(res, err):
                if self.page_key == "downloads":
                    self._fill(w, "Saved for offline", "Downloads", res or [],
                               cover=gradient_tile(196, "#1e7f5c", "#0b3d2c", "downloads"),
                               empty=f"No downloads yet. Right-click a song and choose Download. They're kept in {downloads_dir()}.")
            self.jobs.run(scan, done, [downloads_dir()])
        elif key == "files":
            self._show_local()
        elif key == "radio" and not self.radio_list.tracks:
            self.radio_search()
        elif key == "podcasts" and not self.pod_box.text().strip():
            shows = self.followed()
            self.pod_list.set_tracks(shows)
            self.pod_info.setText(f"Shows you follow ({len(shows)})" if shows else
                                  "You don't follow any shows yet. Search for one and press Follow.")
        elif key == "lyrics":
            self.lyrics_page.set_colour(self.now_colour)
        self._show_page(self.pages[key])

    def _home_chip(self, key: str) -> None:
        for k, c in self.home_chips.items():
            c.setChecked(k == key)
        if key in ("podcasts", "radio"):
            self.home_chips["all"].setChecked(True)
            self.home_chips[key].setChecked(False)
            self.go(key)
            return
        self.home_filter = key
        self._fill_home()

    def mixes(self) -> list[Track]:
        """Your mixes: one per artist you play most, with that artist first and others you like mixed in."""
        top = [t for t in self.lib.most_played(150) if t.artist and t.source in ("online", "local", "archive")]
        by: dict[str, list[Track]] = {}
        for t in top:
            by.setdefault(t.artist, []).append(t)
        artists = list(by)[:6]
        out = []
        for n, a in enumerate(artists, 1):
            others = [x for x in artists if x != a][:2]
            sub = ", ".join([a] + others) + (" and more" if len(by) > 1 else "")
            out.append(Track("mix", f"mix:{n}", f"Your Mix {n}", a, "", 0, "",
                             {"folder": True, "sub": sub, "n": n,
                              "songs": [t.to_dict() for t in by[a]] + [t.to_dict() for t in top if t.artist != a][:20]}))
        return out if len(top) >= 3 else []

    def _fill_home(self) -> None:
        music_only = getattr(self, "home_filter", "all") == "music"
        recent, top = self.lib.recent(20), self.lib.most_played(20)
        self.recent_cards.set_tracks(recent)
        self.top_cards.set_tracks(top)
        mixes = self.mixes()
        self.shelves["mixes"][1].set_tracks(mixes, subtitle=lambda t: t.extra.get("sub", ""),
                                            pictures=lambda t, s: mix_tile(s, t.extra.get("n", 1), name_colour(t.artist)))
        artists = []
        seen = set()
        for t in self.lib.most_played(80):
            if t.artist and t.artist not in seen and t.source in ("online", "local", "archive"):
                seen.add(t.artist)
                artists.append(Track("artist", t.artist, t.artist, "", "", 0, self.artist_picture(t.artist, t.art),
                                     {"folder": True, "sub": "Artist"}))
        self.shelves["artists"][1].set_tracks(artists[:10], subtitle=lambda t: "Artist")
        shows = self.followed()
        self.shelves["shows"][1].set_tracks(shows)
        for key, items in (("recent", recent), ("top", top), ("mixes", mixes), ("artists", artists)):
            self.shelves[key][0].setVisible(bool(items))
        self.shelves["shows"][0].setVisible(bool(shows) and not music_only)
        self.home_empty.setVisible(not recent)
        # quick picks at the top
        tiles = []

        def tile(title: str, pix_fn, open_fn, play_fn):
            t = Tile(title)
            pix_fn(t)
            t.clicked.connect(open_fn)
            t.play.connect(play_fn)
            tiles.append(t)
        tile("Liked songs", lambda t: t.set_pixmap(liked_tile(56)), lambda: self.go("liked"), lambda: self.play_key("liked"))
        for pid, name, _n in self.lib.playlists()[:3]:
            songs = self.lib.playlist(pid)

            def pix(t, songs=songs, name=name):
                if songs:
                    self.art.get(songs[0], 56, t.set_pixmap)
                else:
                    t.set_pixmap(gradient_tile(56, name_colour(name).name(), "#202020", "music"))
            tile(name, pix, lambda pid=pid: self.go(f"pl:{pid}"), lambda pid=pid: self.play_key(f"pl:{pid}"))
        for m in mixes[:2]:
            tile(m.title, lambda t, m=m: t.set_pixmap(mix_tile(56, m.extra["n"], name_colour(m.artist))),
                 lambda m=m: self.open_folder(m), lambda m=m: self.open_folder(m, play=True))
        if not music_only:
            for s in shows[:2]:
                tile(s.title, lambda t, s=s: self.art.get(s, 56, t.set_pixmap), lambda s=s: self.open_folder(s),
                     lambda s=s: self.open_folder(s, play=True))
        seen = set()
        for i, t in enumerate(recent):
            if len(tiles) >= 8:
                break
            if t.key in seen:
                continue
            seen.add(t.key)
            tile(t.title, lambda w, t=t: self.art.get(t, 56, w.set_pixmap),
                 lambda i=i: self.play_list(recent, i), lambda i=i: self.play_list(recent, i))
        self.tiles.set_tiles(tiles[:8])
        glow = self.pages["home"].glow
        if recent:
            self.art.get(recent[0], 64, lambda pix: glow.set_colour(dominant(pix, recent[0].title)))

    def show_all(self, key: str) -> None:
        """"Show all" on a home shelf: the whole list as songs."""
        self._remember(("all", key))
        self.page_key = "playlist"
        w = self.pages["playlist"]
        if key == "shows":
            self.go("podcasts")
            return
        tracks = self.lib.recent(100) if key == "recent" else self.lib.most_played(100)
        self._fill(w, "Your music", "Recently played" if key == "recent" else "Your top songs", tracks,
                   cover=gradient_tile(196, "#c2185b", "#3a1c71", "smart-most" if key == "top" else "smart-lately"))
        self._show_page(w)

    def open_item(self, t: Track, play: bool = False) -> None:
        if t.source == "artist":
            self.open_artist(t.ref)
            if play:
                self.song_radio(Track("online", "", "", t.ref, "", 0, "", {}))
        else:
            self.open_folder(t, play=play)

    def tracks_for(self, key: str) -> list[Track]:
        if key == "liked":
            return self.lib.liked()
        if key.startswith("pl:"):
            return self.lib.playlist(int(key[3:]))
        if key.startswith("smart:"):
            return self.lib.smart(key[6:], self.local)
        if key == "files":
            return list(self.local)
        if key == "downloads":
            return scan([downloads_dir()])
        return []

    def play_key(self, key: str) -> None:
        """Play a whole collection from Your Library or a quick-pick tile."""
        if key.startswith(("show:", "artist:")):
            self.go(key)
            if key.startswith("artist:"):
                self.song_radio(Track("online", "", "", key[7:], "", 0, "", {}))
            return
        tracks = self.tracks_for(key)
        if not tracks:
            self._status("Nothing to play there yet.")
            return
        names = {"liked": "Liked songs", "files": "Your files", "downloads": "Downloads"}
        name = names.get(key) or (self.lib.playlist_name(int(key[3:])) if key.startswith("pl:")
                                  else dict((k, t) for k, t, _i in SMART).get(key[6:], ""))
        self._set_context(key, name)
        self.play_list(tracks, 0, shuffle=self.queue.shuffle, keep_context=True)

    def _open_key(self, key: str) -> None:
        if key:
            self.go(key)

    def _play_page(self, w) -> None:
        """The big play button: pause if this page is what's playing, otherwise play it from the top."""
        mine = self._page_context() == self.context_key
        if mine and self.player.track:
            self.player.toggle()
            return
        tracks = [t for t in w.list.tracks if not t.extra.get("folder")]
        if tracks:
            self.play_list(tracks, 0, shuffle=self.queue.shuffle)

    def _page_context(self) -> str:
        if self.page_key == "folder" and self.folder_track is not None:
            return "folder:" + self.folder_track.key
        if self.page_key == "artist":
            return "artist:" + self.artist_name
        return self.page_key

    def _set_context(self, key: str, name: str, arg=None) -> None:
        self.context_key, self.context_name, self.context_arg = key, name, arg
        self.npv_context.setText(name or "Now playing")

    def open_context(self) -> None:
        """Clicking the song title (or "Playing from") goes back to where the music came from."""
        k, arg = self.context_key, self.context_arg
        if not k:
            return
        if k.startswith("folder:") and arg is not None:
            self.open_folder(arg)
        elif k.startswith("artist:"):
            self.open_artist(k[7:])
        elif k in self.pages or k.startswith(("pl:", "smart:")):
            self.go(k)

    def _page_menu(self, w, btn) -> None:
        m = QMenu(self)
        tracks = [t for t in w.list.tracks if not t.extra.get("folder")]
        if tracks:
            m.addAction("Add to queue", lambda: (self.queue.add(tracks), self._after_add(tracks, "queue")))
            sub = m.addMenu("Add to playlist")
            sub.addAction("New playlist…", lambda: self.new_playlist(tracks))
            for pid, name, _n in self.lib.playlists():
                sub.addAction(name, lambda pid=pid, name=name: (self.lib.add(pid, tracks), self.refresh_playlists(),
                                                                 self._status(f"Added to “{name}”.")))
            m.addAction("Save as a playlist file (.m3u)…", lambda: self.save_m3u(w.title_label.text(), tracks))
        if self.page_key.startswith("pl:"):
            pid = int(self.page_key[3:])
            m.addSeparator()
            m.addAction(icon("orb", TEXT), "Add songs with AI…", lambda: self.ai_dialog(pid, "More songs like these"))
            m.addAction("Rename…", lambda: self._rename(pid))
            m.addAction("Delete playlist", lambda: self._delete(pid))
        if not m.isEmpty():
            m.exec(btn.mapToGlobal(btn.rect().bottomLeft()))

    def refresh_local(self) -> None:
        self.pages["files"].info.setText("Looking for music files…")

        def done(res, err):
            self.local = res or []
            if self.page_key == "files":
                self._show_local()
        self.jobs.run(scan, done, self.folders)

    def _show_local(self) -> None:
        w = self.pages["files"]
        where = ", ".join(str(f) for f in self.folders)
        self._fill(w, "On this PC", "Your files", self.local, cover=gradient_tile(196, "#1e3264", "#0d1530", "folder"),
                   empty=f"No music files found in {where}. Choose folders to add more.")
        if self.local:
            w.header.meta.setText(f"{len(self.local)} songs in {where}")

    def choose_folders(self) -> None:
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
    def _typed(self, text: str) -> None:
        if self.page_key != "search":
            self.go("search")
        if text.strip():
            self.search_timer.start()
        else:
            self.search_timer.stop()
            self._search_mode()

    def _search_mode(self) -> None:
        has = bool(self.search_box.text().strip())
        self.search_browse.setVisible(not has)
        self.search_results.setVisible(has)
        if not has:
            while self.recent_row.count():
                it = self.recent_row.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            recent = self.lib.get("recent_searches", []) or []
            for q in recent[:8]:
                c = Chip(q)
                c.setCheckable(False)
                c.clicked.connect(lambda _=False, q=q: self.search(q))
                self.recent_row.addWidget(c)
            self.recent_row.addStretch()
            self.recent_box.setVisible(bool(recent))

    def browse(self, name: str, tag: str) -> None:
        if name == "Podcasts":
            self.go("podcasts")
        elif name == "Radio":
            self.go("radio")
        elif name == "Your files":
            self.go("files")
        elif name == "Free albums":
            self.search("full album")
        elif self.youtube_on():
            self.search(f"{name} hits" if name not in ("Focus", "Sleep", "Chill", "Workout") else f"{name.lower()} music")
        else:
            self.go("radio")
            self.radio_search(tag=tag)

    def search(self, text: str, typed: bool = False) -> None:
        text = text.strip()
        if not text:
            return
        if text.startswith(("http://", "https://")) and ("list=" in text or "/playlist" in text):
            self.import_playlist(text)
            return
        self.go("search")
        if self.search_box.text().strip() != text:
            self.search_box.setText(text)
        self._search_mode()
        if not typed or len(text) >= 3:
            recent = [q for q in (self.lib.get("recent_searches", []) or []) if q.lower() != text.lower()]
            self.lib.set("recent_searches", [text] + recent[:9])
        low = text.lower()
        mine = [t for t in self.local if low in f"{t.title} {t.artist} {t.album}".lower()][:10]
        self._show_results(mine)
        self.search_info.setText("Searching…")
        got = {"yt": [] if self.youtube_on() else None, "archive": None, "errors": []}
        if not self.youtube_on():
            got["yt"] = []

        def show():
            if self.search_box.text().strip() != text:
                return
            yt, ar = got["yt"] or [], got["archive"] or []
            self._show_results(mine + yt + ar)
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

    def _play_top(self, play: bool) -> None:
        """The top search result: a song plays (with the other songs after it); an album opens."""
        if not self.search_list.tracks:
            return
        best = self.search_list.tracks[0]
        if best.extra.get("folder"):
            self.open_folder(best, play=play)
        else:
            songs = [t for t in self.search_list.tracks if not t.extra.get("folder")]
            self.play_list(songs, 0)

    def _show_results(self, tracks: list[Track]) -> None:
        self.search_list.set_tracks(tracks)
        songs = [t for t in tracks if not t.extra.get("folder")]
        self.top_songs.set_tracks(songs[:4])
        best = tracks[0] if tracks else None
        self.top_result.setVisible(best is not None)
        if best is not None:
            self.top_title.setText(best.title)
            kind = "Album" if best.extra.get("folder") else "Song"
            self.top_sub.setText(f"{kind} • {best.artist or WHERE.get(best.source, '')}")
            self.art.get(best, 96, self.top_art.setPixmap)
        self._mark_playing()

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

    def open_folder(self, folder: Track, play: bool = False) -> None:
        """Show the songs in an album, a podcast's episodes or a daily mix (and play them if asked)."""
        self._remember(("folder", folder))
        self.folder_track = folder
        self.page_key = "folder"
        w = self.pages["folder"]
        pod = folder.source == "podcast"
        kind = {"podcast": "Podcast", "online": "Playlist", "mix": "Made for you", "local": "Album",
                "archive": "Album"}.get(folder.source, "Album")
        cover = mix_tile(196, folder.extra.get("n", 1), name_colour(folder.artist)) if folder.source == "mix" else None
        self._fill(w, kind, folder.title, [], meta=folder.extra.get("sub") or folder.artist, cover=cover, first_art=False)
        if cover is None:
            w.header.set_cover(placeholder(196, "podcast" if pod else "album"), name_colour(folder.title))
            if folder.art:
                self.art.get(folder, 196, lambda pix, f=folder: self.folder_track is f and w.header.set_cover(pix))
        w.info.setText("Loading…")
        self.sub_btn.setVisible(True)
        self._show_follow()
        self._show_page(w)
        if folder.source == "online":
            fn = lambda f: self.online.playlist(f.extra.get("url") or f.ref)[1]
        elif folder.source == "local":
            fn = lambda f: [t for t in self.local if t.album == f.album and (not f.artist or t.artist == f.artist)]
        elif folder.source == "mix":
            songs = [Track.from_dict(d) for d in folder.extra.get("songs", [])]
            yt = self.youtube_on()

            def fn(f, songs=songs, yt=yt):
                out = list(songs)
                if yt and songs:
                    try:
                        have = {t.key for t in out}
                        out += [t for t in self.online.radio(songs[0]) if t.key not in have][:20]
                    except Exception:
                        pass
                return out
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
            head = w.header
            w.list.set_tracks(res)
            about = {"podcast": f"{folder.artist + ' • ' if folder.artist else ''}{len(res)} episodes, newest first",
                     "archive": f"{folder.artist + ' • ' if folder.artist else ''}{len(res)} songs • free to play and "
                                f"download, from the Internet Archive",
                     "mix": f"{folder.extra.get('sub', '')} • {len(res)} songs"}.get(
                folder.source, f"{folder.artist + ' • ' if folder.artist else ''}{len(res)} songs")
            head.meta.setText(about)
            w.info.setText("" if res else "Nothing to play here.")
            if not folder.art and res and folder.source != "mix":
                self.art.get(res[0], 196, lambda pix, f=folder: self.folder_track is f and head.set_cover(pix))
            self._mark_playing()
            if play and res:
                self.play_list(res, 0, shuffle=self.queue.shuffle)
        self.jobs.run(fn, done, folder)

    def _show_follow(self) -> None:
        f = self.folder_track
        if not f:
            return
        if f.source == "podcast":
            on = any(t.ref == f.ref for t in self.followed())
            self.sub_btn.setText("Following" if on else "Follow")
            self.sub_btn.setToolTip("Stop following" if on else "Follow this show")
        elif f.source in ("local", "mix"):
            self.sub_btn.setVisible(False)
        else:
            self.sub_btn.setText("Save to Your Library")

    def toggle_follow(self) -> None:
        f = self.folder_track
        if not f:
            return
        if f.source == "podcast":
            shows = self.followed()
            if any(t.ref == f.ref for t in shows):
                shows = [t for t in shows if t.ref != f.ref]
                self._status(f"Removed {f.title} from Your Library.")
            else:
                shows.append(Track("podcast", f.ref, f.title, f.artist, f.album, 0, f.art, {"folder": True}))
                self._status(f"Following {f.title}. It's in Your Library.")
            self.lib.set("podcasts", [t.to_dict() for t in shows])
            self._show_follow()
            self.refresh_playlists()
        else:
            tracks = self.pages["folder"].list.tracks
            if tracks:
                self.lib.new_playlist(f.title, tracks)
                self.refresh_playlists()
                self._status(f"Saved “{f.title}” to Your Library.")

    # ------------------------------------------------------------ playing
    def play_list(self, tracks: list, index: int, shuffle: bool | None = None, keep_context: bool = False) -> None:
        if not tracks:
            return
        if shuffle is None and 0 <= index < len(tracks) and tracks[index].extra.get("folder"):
            self.open_item(tracks[index])
            return
        pick = tracks[index] if 0 <= index < len(tracks) else None
        tracks = [t for t in tracks if not t.extra.get("folder")]
        if not tracks:
            return
        index = tracks.index(pick) if pick in tracks else 0
        if not keep_context:
            key = self._page_context()
            cur = self.stack.currentWidget()
            name = {"home": "Home", "search": "Search results", "radio": "Radio", "podcasts": "Podcasts",
                    "lyrics": self.context_name}.get(key)
            if name is None:
                name = cur.title_label.text() if hasattr(cur, "title_label") else ""
            self._set_context(key, name or "Your music", self.folder_track if key.startswith("folder:") else None)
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
        self.vol_icon.setIcon(icon("volume-off" if v == 0 else "volume", DIM, TEXT))
        self.vol_icon.setToolTip("Unmute" if v == 0 else "Mute")
        self.mpris.update(volume=v / 100)

    def _seek_done(self) -> None:
        self.dragging = False
        d = self.player.duration()
        if d > 0:
            self.player.seek(self.seek.value() / 1000 * d)

    def _on_track(self, t: Track) -> None:
        self.now_title.setText(t.title)
        self.now_title.set_clickable(bool(self.context_key))
        link = bool(t.artist) and t.source in ("online", "local", "archive")
        self.now_artist.setText(t.artist or {"radio": "Live radio", "local": "On this PC"}.get(t.source, ""))
        self.now_artist.set_clickable(link)
        self.setWindowTitle(f"{t.title} • {t.artist}" if t.artist else f"{t.title} · {APP}")
        self.art.get(t, 56, self.now_art.setPixmap)
        liked = self.lib.is_liked(t)
        self.like_btn.setChecked(liked)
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
        # now playing panel
        self.npv_context.setText(self.context_name or "Now playing")
        self.npv_title.setText(t.title)
        self.npv_artist.setText(t.artist or WHERE.get(t.source, ""))
        self.npv_artist.set_clickable(link)
        self.npv_artist_card.setVisible(link)
        self.npv_artist_name.setText(t.artist)
        self.npv_artist_pic.hide()
        self.npv_artist_facts.hide()
        self.npv_artist_bio.hide()
        self.npv_about_head.setContentsMargins(16, 14, 16, 0)
        if link:
            self.artist_details(t.artist, lambda inf, key=t.key: self._npv_artist(key, inf))
        self.npv_like.setIcon(icon("heart-filled" if liked else "heart", ACCENT if liked else DIM, TEXT))
        self.art.get(t, 306, self.npv_cover.setPixmap)
        self._show_artist_follow()

        def colour(pix, key=t.key):
            if self.player.track and self.player.track.key == key:
                self.now_colour = dominant(pix, t.title)
                self.lyrics_page.set_colour(self.now_colour)
                if self.views.currentWidget() is self.full:
                    self.full.sync()
        self.art.get(t, 64, colour)
        self._mark_playing()
        if self.views.currentWidget() is self.full:
            self.full.sync()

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
        if self.views.currentWidget() is self.full:
            self.full.position(sec, dur)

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
        self._remember(("artist", name))
        self.artist_name = name
        self.page_key = "artist"
        w = self.pages["artist"]
        self._fill(w, "Artist", name, [], meta="", first_art=False)
        self.artist_albums.set_tracks([])
        self.artist_albums.hide()
        self.artist_albums_label.hide()
        w.info.setText("Loading…")
        self._show_artist_follow()
        self._show_page(w)
        low = name.lower()
        mine = [t for t in self.local if low in (t.artist or "").lower()]
        albums: dict[str, Track] = {}
        for t in mine:
            if t.album and t.album not in albums:
                albums[t.album] = Track("local", f"album:{t.album}", t.album, t.artist, t.album, 0, t.art, {"folder": True})
        local_albums = list(albums.values())
        plays = {t.key: i for i, t in enumerate(self.lib.most_played(300))}
        pic = next((t for t in mine + self.lib.most_played(200) if t.artist == name and t.art), None)
        self.artist_photo = False

        def song_cover(pix):
            if self.artist_name == name and not self.artist_photo:
                w.header.set_cover(pix)
        if pic is not None:
            self.art.get(pic, 196, song_cover)
        self.artist_about_label.hide()
        self.artist_about.hide()
        self.artist_details(name, lambda inf: self._show_artist_info(name, inf))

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
            songs.sort(key=lambda t: plays.get(t.key, 10_000))     # the ones you play most first, like "Popular"
            al = local_albums + res["albums"]
            w.list.set_tracks(songs)
            w.header.meta.setText(f"{len(songs)} song{'s' if len(songs) != 1 else ''}" +
                                  (f" • {len(al)} album{'s' if len(al) != 1 else ''}" if al else ""))
            self.artist_albums.set_tracks(al)
            self.artist_albums.setVisible(bool(al))
            self.artist_albums_label.setVisible(bool(al))
            w.info.setText("" if songs or al else (friendly(err) if err else f"Nothing found for {name}."))
            if pic is None and songs:
                self.art.get(songs[0], 196, song_cover)
            self._mark_playing()
        self.jobs.run(find, done, name)

    # ------------------------------------------------------------ artist pictures, bios and covers
    def info_on(self) -> bool:
        return self.info is not None and bool(self.lib.get("online_info", True))

    def _apply_info(self) -> None:
        on = self.info_on()
        info = self.info
        self.art.finder = (lambda t: info.cover(t.artist, t.album if t.source == "local" else "",
                                                 "" if t.source == "local" and t.album else t.title)) if on else None
        better = bool(self.lib.get("better_covers", True))
        self.art.better = lambda: better

    def artist_details(self, name: str, cb) -> None:
        """cb(info) on the UI thread with the artist's photo, bio and facts. Asked online once, then kept."""
        if not name or not self.info_on():
            return
        k = "artist:" + norm(name)
        if k in self.artist_info:
            cb(self.artist_info[k])
            return
        saved = self.lib.info(k)
        if saved is not None:
            self.artist_info[k] = saved
            cb(saved)
            if not (saved.get("partial") and self.lib.info(k, 1) is None):
                return                   # a day after a busy MusicBrainz, ask again to fill in the rest
        waiting = self._artist_waiting.setdefault(k, [])
        waiting.append(cb)
        if len(waiting) > 1:
            return

        def done(res, err):
            cbs = self._artist_waiting.pop(k, [])
            if err is not None:            # offline: ask again next time
                return
            self._keep_artist(name, res or {})
            for c in cbs:
                try:
                    c(res or {})
                except RuntimeError:
                    pass
        self.jobs.run(self.info.artist, done, name)

    def _keep_artist(self, name: str, inf: dict) -> None:
        k = "artist:" + norm(name)
        self.artist_info[k] = inf
        self.lib.set_info(k, inf)
        if inf.get("picture"):                       # followed artists in Your Library get the photo too
            arts = self.followed_artists()
            changed = False
            for a in arts:
                if a.get("name") == name and a.get("art") != inf["picture"]:
                    a["art"] = inf["picture"]
                    changed = True
            if changed:
                self.lib.set("artists", arts)
                self.refresh_playlists()

    def artist_picture(self, name: str, fallback: str = "") -> str:
        inf = self.artist_info.get("artist:" + norm(name))
        if inf is None and self.info_on():
            inf = self.lib.info("artist:" + norm(name))
        return (inf or {}).get("picture") or fallback

    def _show_artist_info(self, name: str, inf: dict) -> None:
        if self.artist_name != name or not inf:
            return
        w = self.pages["artist"]
        if inf.get("picture"):
            def photo(pix):
                if self.artist_name == name:
                    self.artist_photo = True
                    w.header.set_cover(pix)
            self.art.get(Track("artist", name, name, "", "", 0, inf["picture"]), 196, photo)
            self.art.get(Track("artist", name, name, "", "", 0, inf["picture"]), 300,
                         lambda pix: self.artist_name == name and self.about_pic.setPixmap(banner(pix, 300, 300, 12, False)))
        if inf.get("fans"):
            from .info import short_number
            w.header.kind.setText(f"Artist • {short_number(inf['fans'])} fans")
        self.about_facts.setText(facts(inf) or inf.get("description", "").capitalize())
        self.about_bio.setText(short_bio(inf.get("bio", ""), 700))
        self.about_link.setProperty("url", inf.get("link", ""))
        self.about_link.setVisible(bool(inf.get("link")))
        self.about_pic.setVisible(bool(inf.get("picture")))
        show = bool(inf.get("bio") or facts(inf))
        self.artist_about_label.setVisible(show)
        self.artist_about.setVisible(show)

    def _npv_artist(self, key: str, inf: dict) -> None:
        t = self.player.track
        if not t or t.key != key or not inf:
            return
        if inf.get("picture"):
            def photo(pix):
                if self.player.track and self.player.track.key == key:
                    self.npv_artist_pic.setPixmap(banner(pix, 306, 180))
                    self.npv_artist_pic.show()
                    self.npv_about_head.setContentsMargins(16, 6, 16, 0)
            self.art.get(Track("artist", t.artist, t.artist, "", "", 0, inf["picture"]), 306, photo)
        f = facts(inf)
        self.npv_artist_facts.setText(f)
        self.npv_artist_facts.setVisible(bool(f))
        self.npv_artist_bio.setText(short_bio(inf.get("bio", ""), 230))
        self.npv_artist_bio.setVisible(bool(inf.get("bio")))

    def import_all_info(self) -> None:
        """Look up photos and bios for every artist you have, and covers for your files that have none."""
        if not self.info_on():
            self._status("Turn on “Get artist pictures, covers and info online” first (⋯ › Pictures and info).")
            return
        names: list[str] = []
        for t in self.local + self.lib.liked() + self.lib.most_played(300):
            if t.artist and t.artist not in names and t.source in ("local", "online", "archive"):
                names.append(t.artist)
        names += [a["name"] for a in self.followed_artists() if a.get("name") not in names]
        todo = [n for n in names if self.lib.info("artist:" + norm(n)) is None][:300]
        albums: dict[str, Track] = {}
        for t in self.local:
            ck = self.art.cover_key(t)
            if ck and ck not in self.art.covers and ck not in albums:
                albums[ck] = t
        total = len(todo) + len(albums)
        if not total:
            self._status("Your artists and covers are all up to date.")
            return
        self._status(f"Finding pictures and info for {total} artists and albums…")
        info, say = self.info, self.progress_text.emit

        def work():
            got_a, got_c, n = {}, {}, 0
            for name in todo:
                n += 1
                try:
                    got_a[name] = info.artist(name)
                except Exception:
                    pass
                if n % 10 == 0:
                    say(f"Finding pictures and info… {n} of {total}")
            for ck, t in albums.items():
                n += 1
                if cover_bytes(t.ref):
                    got_c[ck] = {"inside": True}          # the file has its own picture: leave it
                    continue
                try:
                    got_c[ck] = self.art.finder(t) if self.art.finder else {}
                except Exception:
                    pass
                if n % 10 == 0:
                    say(f"Finding pictures and info… {n} of {total}")
            return got_a, got_c

        def done(res, err):
            if err is not None or not res:
                self._status(friendly(err) if err else "Couldn't look anything up.")
                return
            got_a, got_c = res
            for name, inf in got_a.items():
                self._keep_artist(name, inf)
            for ck, d in got_c.items():
                self.art.covers[ck] = d
                self.lib.set_info("cover:" + ck, d)
            pics = sum(1 for d in got_a.values() if d.get("picture"))
            covers = sum(1 for d in got_c.values() if d.get("art"))
            self._status(f"Done: {pics} artist photo{'s' if pics != 1 else ''} and "
                         f"{covers} new cover{'s' if covers != 1 else ''}.")
            self.refresh_playlists()
            if self.page_key == "home":
                self._fill_home()
            for lst in self.findChildren(TrackList):
                lst.viewport().update()
        self.jobs.run(work, done)

    # ------------------------------------------------------------ playlists made by the AI
    def ai_dialog(self, into: int | None = None, prompt: str = "") -> None:
        d = AIDialog(self, into, prompt)
        d.open()
        self.ai_box = d

    def make_ai_playlist(self, prompt: str, count: int = 20, use_mine: bool = True, into: int | None = None,
                         done_cb=None) -> bool:
        """Ask the offline AI for songs, find them, then save them as a new playlist (or add them to into).
        done_cb(pid, name, tracks, used_ai) runs when finished. False if one is already being made."""
        prompt = prompt.strip()
        if not prompt or self.ai_busy:
            return False
        self.ai_busy = True
        seen: set[str] = set()
        pool: list[Track] = []
        for t in self.local + self.lib.liked() + self.lib.most_played(300):
            if t.key not in seen and t.source in ("local", "online", "archive"):
                seen.add(t.key)
                pool.append(t)
        taste = (self.lib.playlist(into) if into else []) or (self.lib.liked() + self.lib.most_played(30))
        taste = taste if use_mine or into else []
        yt = self.youtube_on()
        online, ai, say = self.online, self.ai, self.progress_text.emit
        for t in pool:                                   # genres we know, so the fallback can match "rock"
            inf = self.artist_info.get("artist:" + norm(t.artist))
            if inf and inf.get("genres"):
                t.extra = dict(t.extra, genres=inf["genres"])
        have = {t.key for t in self.lib.playlist(into)} if into else set()

        def find(song):
            t = match_local(song, pool)
            if t is not None or not yt:
                return t
            q = f"{song.get('artist', '')} - {song['title']}".strip(" -")
            for query in (q + " audio", q):               # a second, plainer search if the first finds nothing right
                try:
                    hit = best_match(song, online.search(query, limit=8))
                except Exception:
                    return None
                if hit is not None:
                    return hit
            return None

        def work():
            model = ai.model()
            name, songs = nice_name(prompt), []
            if model:
                say("Asking the AI for songs…")
                try:
                    name, songs = ai.suggest(prompt, count, taste, model)
                except Exception:
                    model = None
            out, keys = [], set(have)
            if songs:
                say(f"Finding {len(songs)} songs…")
                with ThreadPoolExecutor(max_workers=4) as ex:
                    for t in ex.map(find, songs):
                        if t is not None and t.key not in keys:
                            keys.add(t.key)
                            out.append(t)
            if len(out) < count:                         # top up from your music, then a search
                for t in without_ai(prompt, count - len(out), pool):
                    if t.key not in keys:
                        keys.add(t.key)
                        out.append(t)
            if len(out) < count and yt:
                # top up with songs like the ones found (song radio), or a search if nothing was found
                say("Adding a few more songs like these…")
                for seed in list(out[:3]) or [None]:
                    try:
                        more = online.radio(seed, limit=count) if seed else online.search(prompt, limit=count)
                    except Exception:
                        continue
                    for t in more:
                        if len(out) >= count:
                            break
                        if t.key not in keys and song_like(t):
                            keys.add(t.key)
                            out.append(t)
            return name, out, bool(model and songs)

        def done(res, err):
            self.ai_busy = False
            if err is not None or not res or not res[1]:
                msg = friendly(err) if err else "Couldn't find songs for that. Try different words."
                self._status(msg)
                if done_cb:
                    done_cb(None, "", [], False)
                return
            name, tracks, used = res
            if into:
                self.lib.add(into, tracks)
                pid = into
                self._status(f"Added {len(tracks)} songs to “{self.lib.playlist_name(into)}”.")
            else:
                pid = self.lib.new_playlist(name, tracks)
                self._status(f"Made “{name}” with {len(tracks)} songs" +
                             (" using the built-in AI." if used else " from your music and search."))
            self.refresh_playlists()
            self.go(f"pl:{pid}")
            if done_cb:
                done_cb(pid, name, tracks, used)
        self.jobs.run(work, done)
        return True

    def followed_artists(self) -> list[dict]:
        return list(self.lib.get("artists", []) or [])

    def follow_artist(self, name: str) -> None:
        if not name:
            return
        arts = self.followed_artists()
        if any(a.get("name") == name for a in arts):
            arts = [a for a in arts if a.get("name") != name]
            self._status(f"Stopped following {name}.")
        else:
            pic = self.artist_picture(name) or \
                next((t.art for t in self.lib.most_played(200) + self.local if t.artist == name and t.art), "")
            if not pic and self.page_key == "artist" and self.pages["artist"].list.tracks:
                pic = self.pages["artist"].list.tracks[0].art
            arts.append({"name": name, "art": pic})
            self._status(f"Following {name}. They're in Your Library.")
        self.lib.set("artists", arts)
        self._show_artist_follow()
        self.refresh_playlists()

    def _show_artist_follow(self) -> None:
        names = {a.get("name") for a in self.followed_artists()}
        self.artist_follow.setText("Following" if self.artist_name in names else "Follow")
        t = self.player.track
        self.npv_follow.setText("Following" if t and t.artist in names else "Follow")

    def _on_playing(self, on: bool) -> None:
        self.play_btn.setIcon(icon("pause" if on else "play", "#111111"))
        self.mpris.update(status="Playing" if on else ("Paused" if self.player.track else "Stopped"))
        self._mark_playing()
        self.full.play.set_playing(on)

    def _mark_playing(self) -> None:
        """Show which song is playing in every list (orange title, bars), and pause on the page's play button."""
        t = self.player.track
        key = t.key if t else ""
        on = self.player.is_playing() if t else False
        for lst in self.findChildren(TrackList):
            lst.set_current(key, on)
        here = self._page_context()
        for w in self.pages.values():
            head = getattr(w, "header", None)
            if head is not None:
                head.play.set_playing(on and w is self.stack.currentWidget() and here == self.context_key)
        for i in range(self.pl_list.count()):
            it = self.pl_list.item(i)
            k = it.data(Qt.UserRole)
            ctx = self.context_key
            if ctx.startswith("folder:") and self.context_arg is not None and self.context_arg.source == "podcast":
                ctx = "show:" + self.context_arg.ref
            it.setData(TwoLineDelegate.PLAYING, bool(t) and on and k == ctx)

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
        self.toast.bottom = 96
        self.toast.show_text(msg, 0 if msg.endswith("…") else 3500)

    # ------------------------------------------------------------ lyrics and queue panel
    def _load_lyrics(self, t: Track) -> None:
        self.lyric_lines, self.lyric_at = [], -1
        self.lyric_view.clear()
        self.npv_lyrics.setText("")
        self.npv_lyrics_card.setVisible(False)
        self.full.show_lines([], -1)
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
                    it.setForeground(QColor(0, 0, 0, 170))
                    f = QFont()
                    f.setPixelSize(30)
                    f.setBold(True)
                    it.setFont(f)
                    self.lyric_view.addItem(it)
                self._lyric_message("Lyrics from LRCLIB · click a line to jump to it", top=False)
                self.npv_lyrics_card.setVisible(True)
                self._highlight(-1)
            else:
                f = QFont()
                f.setPixelSize(26)
                f.setBold(True)
                for line in res.get("plain", "").splitlines():
                    it = QListWidgetItem(line)
                    it.setFont(f)
                    self.lyric_view.addItem(it)
                self._lyric_message("These lyrics aren't synced. Lyrics from LRCLIB", top=False)
                plain = [l for l in res.get("plain", "").splitlines() if l.strip()][:4]
                self.npv_lyrics.setText("<br>".join(escape(l) for l in plain))
                self.npv_lyrics_card.setVisible(bool(plain))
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
        self.lyric_at = i
        for j in range(min(len(self.lyric_lines), self.lyric_view.count())):
            it = self.lyric_view.item(j)
            if j < i:
                it.setForeground(QColor(255, 255, 255, 150))
            elif j == i:
                it.setForeground(QColor(TEXT))
            else:
                it.setForeground(QColor(0, 0, 0, 170))
        if 0 <= i < len(self.lyric_lines):
            self.lyric_view.scrollToItem(self.lyric_view.item(i), QAbstractItemView.PositionAtCenter)
        lines = []
        for j in range(max(0, i), min(len(self.lyric_lines), max(0, i) + 4)):
            text = escape(self.lyric_lines[j][1] or "♪")
            lines.append(f"<span style='font-size:17px; font-weight:700; color:{TEXT if j == i else DIM}'>{text}</span>")
        self.npv_lyrics.setText("<br>".join(lines))
        if self.views.currentWidget() is self.full:
            self.full.show_lines(self.lyric_lines, i)

    def _lyric_clicked(self, it: QListWidgetItem) -> None:
        i = self.lyric_view.row(it)
        if 0 <= i < len(self.lyric_lines):
            self.player.seek(self.lyric_lines[i][0])

    def _show_queue(self) -> None:
        self.queue_now.clear()
        cur = self.player.track or self.queue.current
        if cur:
            it = QListWidgetItem(f"{cur.title}\n{cur.artist or WHERE.get(cur.source, '')}")
            it.setData(TwoLineDelegate.PLAYING, True)
            self.queue_now.addItem(it)
            self.art.get(cur, 44, lambda pix, it=it: self._item_icon(it, pix))
        self.queue_view.clear()
        up = self.queue.upcoming()
        for t in up[:200]:
            it = QListWidgetItem(f"{t.title}\n{t.artist or WHERE.get(t.source, '')}")
            self.queue_view.addItem(it)
            self.art.get(t, 44, lambda pix, it=it: self._item_icon(it, pix))
        self.queue_label.setText(f"Next from: {self.context_name}" if self.context_name and up else "Next up")
        if not self.queue_view.count():
            it = QListWidgetItem("Nothing up next. Right-click a song and choose Add to queue.")
            it.setFlags(Qt.NoItemFlags)
            self.queue_view.addItem(it)
        nxt = up[0] if up else None
        self.npv_next.setText(f"{nxt.title} • {nxt.artist}" if nxt and nxt.artist else (nxt.title if nxt else "Nothing up next"))
        self.npv_next_card.setVisible(nxt is not None)
        if nxt is not None:
            self.art.get(nxt, 48, self.npv_next_art.setPixmap)

    @staticmethod
    def _item_icon(it: QListWidgetItem, pix: QPixmap) -> None:
        try:
            it.setIcon(QIcon(pix))
        except RuntimeError:
            pass

    def _queue_dragged(self, _parent, start: int, _end: int, _dest, row: int) -> None:
        """Songs dragged up or down in the queue."""
        to = row if row < start else row - 1
        self.queue.move_upcoming(start, max(0, to))
        QTimer.singleShot(0, self._show_queue)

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
            menu.addAction(icon("album", TEXT), "Open", lambda: self.open_item(one))
            menu.addAction(icon("play", TEXT), "Play", lambda: self.open_item(one, True))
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
            self.npv_like.setIcon(icon("heart-filled" if on else "heart", ACCENT if on else DIM, TEXT))
            if self.views.currentWidget() is self.full:
                self.full.sync()
        if self.page_key == "liked":
            self.go("liked")
        for lst in self.findChildren(TrackList):
            lst.viewport().update()
        self.refresh_playlists()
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
        """Fill Your Library: Liked songs first, then playlists, mixes, artists, shows and this PC."""
        self.pl_list.clear()
        f = self.lib_filter

        def add(key: str, text: str, pic, cat: str) -> None:
            if f and cat != f:
                return
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, key)
            it.setToolTip(text.replace("\n", " • "))
            self.pl_list.addItem(it)
            if isinstance(pic, QPixmap):
                it.setIcon(QIcon(pic))
            elif isinstance(pic, Track):
                it.setIcon(QIcon(placeholder(48)))
                self.art.get(pic, 48, lambda pix, it=it: self._item_icon(it, pix))
            elif isinstance(pic, tuple):                      # artist: a round picture
                t = pic[0]
                it.setIcon(QIcon(round_pix(placeholder(48, "artist"), 48)))
                if t.art:
                    self.art.get(t, 48, lambda pix, it=it: self._item_icon(it, round_pix(pix, 48)))
        n = len(self.lib.liked())
        add("liked", f"Liked songs\nPlaylist • {n} song{'s' if n != 1 else ''}", liked_tile(48), "playlists")
        for pid, name, count in self.lib.playlists():
            songs = self.lib.playlist(pid)[:1]
            pic = songs[0] if songs else gradient_tile(48, name_colour(name).name(), "#202020", "music")
            add(f"pl:{pid}", f"{name}\nPlaylist • {count} song{'s' if count != 1 else ''}", pic, "playlists")
        for key, text, ic in SMART:
            add("smart:" + key, f"{text}\nMade for you", gradient_tile(48, "#2d6cdf", "#7b2ff7", ic), "playlists")
        for a in self.followed_artists():
            nm = a.get("name", "")
            add("artist:" + nm, f"{nm}\nArtist", (Track("artist", nm, nm, "", "", 0, a.get("art", "")),), "artists")
        for s in self.followed():
            add("show:" + s.ref, f"{s.title}\nPodcast • {s.artist or 'Show'}", s, "podcasts")
        add("downloads", "Downloads\nSaved for offline", gradient_tile(48, "#1e7f5c", "#0b3d2c", "downloads"), "pc")
        add("files", "Your files\nOn this PC", gradient_tile(48, "#1e3264", "#0d1530", "folder"), "pc")
        if not self.pl_list.count():
            it = QListWidgetItem("Nothing here yet.")
            it.setFlags(Qt.NoItemFlags)
            self.pl_list.addItem(it)
        self._select_library()
        self._mark_playing()

    def _lib_filter(self, key: str) -> None:
        self.lib_filter = key
        for k, c in self.lib_chips.items():
            c.setChecked(k == key)
        self.refresh_playlists()

    def _dropped(self, key: str, tracks: list) -> None:
        """Songs dragged onto Liked songs or a playlist in Your Library."""
        if key == "liked":
            self._like_many(tracks, True)
            return
        pid = int(key[3:])
        self.lib.add(pid, tracks)
        self.refresh_playlists()
        if self.page_key == key:
            self.go(key)
        n = len(tracks)
        self._status(f"Added {n} song{'s' if n != 1 else ''} to “{self.lib.playlist_name(pid)}”.")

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
        if it is None or not it.data(Qt.UserRole):
            return
        key = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction(icon("play", TEXT), "Play", lambda: self.play_key(key))
        if key.startswith("pl:"):
            pid = int(key[3:])
            m.addAction("Rename…", lambda: self._rename(pid))
            m.addAction("Download all for offline",
                        lambda: self.download([t for t in self.lib.playlist(pid) if t.source in SAVABLE]))
            m.addAction("Save as a playlist file (.m3u)…", lambda: self.save_m3u(self.lib.playlist_name(pid),
                                                                                  self.lib.playlist(pid)))
            m.addSeparator()
            m.addAction("Delete playlist", lambda: self._delete(pid))
        elif key.startswith("artist:"):
            m.addAction("Unfollow", lambda: self.follow_artist(key[7:]))
        elif key.startswith("show:"):
            show = next((t for t in self.followed() if t.ref == key[5:]), None)
            if show:
                m.addAction("Unfollow", lambda: (self.lib.set("podcasts", [t.to_dict() for t in self.followed()
                                                                           if t.ref != show.ref]),
                                                 self.refresh_playlists()))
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
        if cmd == "playlist":
            q = str(msg.get("query") or "").strip()
            if not q:
                return {"ok": False, "say": "What should the playlist be?"}
            if not self.make_ai_playlist(q, done_cb=lambda pid, *_: pid and self.raise_()):
                return {"ok": True, "say": "I'm already making a playlist. Give me a moment."}
            return {"ok": True, "say": f"Making a playlist of {q}. It'll open in Future Music when it's ready."}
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

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        QTimer.singleShot(0, self._make_room)

    def _make_room(self) -> None:
        """On narrow windows, fold Your Library and close the side panel so the main view keeps enough room
        (and open them again when there is room, if you had them open)."""
        if not hasattr(self, "lib_panel") or self.views.currentWidget() is self.full:
            return
        w = self.width()
        want_fold = bool(self.lib.get("library_folded", False))
        fold = want_fold or w < 1000
        if (self.lib_panel.width() < 120) != fold:
            self.lib_panel.setFixedWidth(76 if fold else 300)
            self.lib_chips_box.setVisible(not fold)
            self.lib_add.setVisible(not fold)
            self.lib_btn.setText("" if fold else "  Your Library")
            self.pl_list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff if fold else Qt.ScrollBarAsNeeded)
        room_for_right = w >= (1100 if fold else 1240)
        if self.right_mode and not room_for_right:
            self.right.hide()
        elif self.right_mode:
            self.right.show()

    def closeEvent(self, e) -> None:
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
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
    elif "--playlist" in argv:                        # future-music --playlist "songs for a road trip"
        msg = {"cmd": "playlist", "query": " ".join(argv[argv.index("--playlist") + 1:])}
    files = [str(Path(a).resolve()) for a in argv if not a.startswith("-") and Path(a).is_file()]
    if files and msg is None:
        msg = {"cmd": "files", "files": files}
    reply = send_command(msg or {"cmd": "mini" if "--mini" in argv else "files", "files": []})
    if reply is not None:                             # already running: it does the work
        if reply.get("say") and msg and msg.get("cmd") in ("now", "play"):
            print(reply["say"])
        sys.exit(0)
    if msg and msg.get("cmd") not in ("play", "playlist", "files", "mini", None):
        print("Future Music isn't running.")
        sys.exit(1)
    _look.apply(app, ACCENT, True)
    w = MusicWindow(serve=True, info=Info())
    w.show()
    if msg:
        QTimer.singleShot(300, lambda: w.command(msg))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
