"""Future Sound: record, edit and mix audio on tracks (.mysound), with effects and export to WAV/FLAC/MP3/Ogg/AAC."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

from . import audiocore as A
from . import look as _look
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPushButton, QScrollArea, QScrollBar, QSlider, QToolBar,
                               QVBoxLayout, QWidget)

APP = "Future Sound"
ACCENT = "#00bfa5"
TRACK_H = 104
HEAD_W = 200
STRIP = 17          # clip title strip: drag here to move a clip
EDGE = 6            # px near a clip edge: trim
RATE = A.RATE


# ---------------------------------------------------------------- playback and recording
class Player(QObject):
    """Plays the mix (or a given array) through the default output, rendering half a second at a time."""
    position = Signal(float)
    level = Signal(float, float)
    stopped = Signal()

    def __init__(self, win: "SoundWindow") -> None:
        super().__init__(win)
        self.win = win
        self.sink = None
        self.io = None
        self.timer = QTimer(self)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self.tick)
        self.array: np.ndarray | None = None
        self.start_t = self.cursor = self.end = 0.0
        self.recent: list[tuple[float, float, float]] = []

    @property
    def playing(self) -> bool:
        return self.sink is not None

    def _open(self) -> bool:
        from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices
        dev = QMediaDevices.defaultAudioOutput()
        if dev.isNull():
            self.win.statusBar().showMessage("No speakers or headphones found.", 5000)
            return False
        fmt = QAudioFormat()
        fmt.setSampleRate(RATE)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.Int16)
        self.sink = QAudioSink(dev, fmt, self)
        self.sink.setBufferSize(RATE * 4 // 3)       # about a third of a second
        self.io = self.sink.start()
        if self.io is None or self.sink.error() != QAudio.NoError:
            self.sink = None
            self.win.statusBar().showMessage("The sound output couldn't be started.", 5000)
            return False
        return True

    def play(self, start: float, end: float | None = None, array: np.ndarray | None = None) -> bool:
        self.stop()
        self.array = array
        self.start_t = self.cursor = start
        self.end = end if end is not None else (len(array) / RATE if array is not None else self.win.session.length())
        if self.end - start <= 0.01 or not self._open():
            return False
        self.recent = []
        self.tick()
        self.timer.start()
        return True

    def tick(self) -> None:
        if not self.sink:
            return
        chunk = 0.1
        while self.sink and self.sink.bytesFree() >= int(chunk * RATE) * 4 and self.cursor < self.end - 1e-6:
            b = min(self.end, self.cursor + chunk)
            if self.array is not None:
                x = self.array[int(self.cursor * RATE): int(b * RATE)]
            else:
                x = self.win.session.mixdown(self.cursor, b)
            if len(x):
                self.recent.append((self.cursor, float(np.abs(x[:, 0]).max()), float(np.abs(x[:, 1]).max())))
                self.recent = self.recent[-20:]
                self.io.write(A.to_int16(x))
            self.cursor = b
        t = self.start_t + self.sink.processedUSecs() / 1e6
        self.position.emit(min(t, self.end))
        lv = [r for r in self.recent if r[0] <= t]
        if lv:
            self.level.emit(lv[-1][1], lv[-1][2])
        if t >= self.end - 0.005:
            self.stop()

    def stop(self) -> None:
        self.timer.stop()
        if self.sink:
            self.sink.stop()
            self.sink.deleteLater()
            self.sink = None
            self.io = None
            self.level.emit(0.0, 0.0)
            self.stopped.emit()


class Recorder(QObject):
    level = Signal(float, float)

    def __init__(self, win: "SoundWindow") -> None:
        super().__init__(win)
        self.win = win
        self.src = None
        self.buf = bytearray()
        self.fmt = None
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.pull)

    @property
    def recording(self) -> bool:
        return self.src is not None

    def start(self) -> bool:
        from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
        dev = QMediaDevices.defaultAudioInput()
        if dev.isNull():
            QMessageBox.information(self.win, APP, "No microphone found. Plug one in, or check Control Centre > "
                                                   "Privacy and security, then try again.")
            return False
        fmt = QAudioFormat()
        fmt.setSampleRate(RATE)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.Int16)
        if not dev.isFormatSupported(fmt):
            fmt = dev.preferredFormat()
        self.fmt = fmt
        self.src = QAudioSource(dev, fmt, self)
        self.io = self.src.start()
        if self.io is None:
            self.src = None
            QMessageBox.warning(self.win, APP, "The microphone couldn't be started.")
            return False
        self.buf = bytearray()
        self.timer.start()
        return True

    def pull(self) -> None:
        if not self.src:
            return
        raw = bytes(self.io.readAll())
        if raw:
            self.buf += raw
            x = self.convert(raw[-min(len(raw), 9600):])
            if len(x):
                self.level.emit(float(np.abs(x[:, 0]).max()), float(np.abs(x[:, 1]).max()))

    def convert(self, raw: bytes) -> np.ndarray:
        from PySide6.QtMultimedia import QAudioFormat
        f = self.fmt
        ch = max(1, f.channelCount())
        kind = f.sampleFormat()
        if kind == QAudioFormat.Int16:
            x = np.frombuffer(raw[: len(raw) // 2 * 2], "<i2").astype(np.float32) / 32768
        elif kind == QAudioFormat.Int32:
            x = np.frombuffer(raw[: len(raw) // 4 * 4], "<i4").astype(np.float32) / 2 ** 31
        elif kind == QAudioFormat.Float:
            x = np.frombuffer(raw[: len(raw) // 4 * 4], "<f4").astype(np.float32)
        else:
            x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
        x = x[: x.size // ch * ch].reshape(-1, ch)
        return A.stereo(x[:, :2])

    def stop(self) -> np.ndarray | None:
        if not self.src:
            return None
        self.pull()
        self.timer.stop()
        self.src.stop()
        self.src.deleteLater()
        self.src = None
        self.level.emit(0.0, 0.0)
        data = self.convert(bytes(self.buf))
        return A.resample(data, self.fmt.sampleRate(), RATE) if len(data) else None


# ---------------------------------------------------------------- widgets
class Meter(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.l = self.r = 0.0
        self.hold = [0.0, 0.0]
        self.setFixedHeight(22)
        self.setMinimumWidth(260)
        self.decay = QTimer(self)
        self.decay.setInterval(60)
        self.decay.timeout.connect(self._decay)
        self.decay.start()

    def set(self, left: float, right: float) -> None:
        self.l, self.r = max(self.l, left), max(self.r, right)
        self.hold = [max(self.hold[0], left), max(self.hold[1], right)]
        self.update()

    def _decay(self) -> None:
        if self.l or self.r:
            self.l *= 0.82
            self.r *= 0.82
            if self.l < 1e-4 and self.r < 1e-4:
                self.l = self.r = 0.0
            self.update()

    @staticmethod
    def frac(v: float) -> float:
        return min(1.0, max(0.0, (A.db(v) + 60) / 60))

    def paint_bar(self, p: QPainter, y: float, h: float, v: float, hold: float) -> None:
        w = self.width() - 34
        p.fillRect(QRectF(30, y, w, h), QColor("#1b1b1b"))
        g = QLinearGradient(30, 0, 30 + w, 0)
        g.setColorAt(0, QColor("#00bfa5"))
        g.setColorAt(0.75, QColor("#c6e03b"))
        g.setColorAt(0.9, QColor("#ffb300"))
        g.setColorAt(1, QColor("#ff3d00"))
        p.fillRect(QRectF(30, y, w * self.frac(v), h), g)
        hx = 30 + w * self.frac(hold)
        p.fillRect(QRectF(hx - 1, y, 2, h), QColor("#ff3d00") if hold >= 0.999 else QColor("#dddddd"))

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setPen(QColor("#9e9e9e"))
        f = p.font()
        f.setPointSizeF(7.5)
        p.setFont(f)
        p.drawText(QRectF(0, 0, 26, 11), Qt.AlignRight | Qt.AlignVCenter, "L")
        p.drawText(QRectF(0, 11, 26, 11), Qt.AlignRight | Qt.AlignVCenter, "R")
        self.paint_bar(p, 1, 9, self.l, self.hold[0])
        self.paint_bar(p, 12, 9, self.r, self.hold[1])

    def mousePressEvent(self, e) -> None:
        self.hold = [0.0, 0.0]          # click resets the peak markers
        self.update()


class FreqPlot(QWidget):
    """Frequency curve on a log scale (20 Hz - 20 kHz)."""

    def __init__(self, lo: float = -24, hi: float = 24, height: int = 160) -> None:
        super().__init__()
        self.freqs = np.zeros(0)
        self.vals = np.zeros(0)
        self.lo, self.hi = lo, hi
        self.setMinimumHeight(height)
        self.setMinimumWidth(420)

    def set_curve(self, freqs: np.ndarray, vals: np.ndarray) -> None:
        self.freqs, self.vals = freqs, vals
        self.update()

    def x_of(self, f: float) -> float:
        return (np.log10(max(f, 20)) - np.log10(20)) / (np.log10(20000) - np.log10(20)) * (self.width() - 40) + 36

    def y_of(self, v: float) -> float:
        h = self.height() - 22
        return 6 + (1 - (min(max(v, self.lo), self.hi) - self.lo) / (self.hi - self.lo)) * h

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#141414"))
        f = p.font()
        f.setPointSizeF(7.5)
        p.setFont(f)
        for hz in (50, 100, 200, 500, 1000, 2000, 5000, 10000):
            x = self.x_of(hz)
            p.setPen(QColor("#2c2c2c"))
            p.drawLine(QPointF(x, 6), QPointF(x, self.height() - 16))
            p.setPen(QColor("#8a8a8a"))
            p.drawText(QRectF(x - 20, self.height() - 15, 40, 12), Qt.AlignCenter, f"{hz // 1000}k" if hz >= 1000 else str(hz))
        step = 6 if self.hi - self.lo <= 48 else 20
        for v in range(int(self.lo), int(self.hi) + 1, step):
            y = self.y_of(v)
            p.setPen(QColor("#3a3a3a") if v == 0 else QColor("#242424"))
            p.drawLine(QPointF(36, y), QPointF(self.width() - 4, y))
            p.setPen(QColor("#8a8a8a"))
            p.drawText(QRectF(0, y - 6, 32, 12), Qt.AlignRight | Qt.AlignVCenter, f"{v:+d}" if self.hi <= 30 else str(v))
        if len(self.freqs) > 1:
            path = QPainterPath()
            first = True
            for f_, v in zip(self.freqs, self.vals):
                if f_ < 20 or f_ > 20000:
                    continue
                pt = QPointF(self.x_of(f_), self.y_of(v))
                if first:
                    path.moveTo(pt)
                    first = False
                else:
                    path.lineTo(pt)
            p.setPen(QPen(QColor(ACCENT), 2))
            p.drawPath(path)


class TrackHeader(QFrame):
    def __init__(self, win: "SoundWindow", track: A.Track) -> None:
        super().__init__()
        self.win, self.track = win, track
        self.setFixedSize(HEAD_W, TRACK_H)
        self.setObjectName("trackHead")
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 5, 6, 5)
        v.setSpacing(3)
        top = QHBoxLayout()
        sw = QLabel()
        sw.setFixedSize(6, 18)
        sw.setStyleSheet(f"background:{track.colour}; border-radius:2px;")
        top.addWidget(sw)
        self.name = QLineEdit(track.name)
        self.name.setFrame(False)
        self.name.editingFinished.connect(self.renamed)
        top.addWidget(self.name, 1)
        self.m = QPushButton("M")
        self.s = QPushButton("S")
        for b, on, tip in ((self.m, track.mute, "Mute"), (self.s, track.solo, "Solo: hear only this track")):
            b.setCheckable(True)
            b.setChecked(on)
            b.setFixedSize(24, 22)
            b.setToolTip(tip)
            top.addWidget(b)
        self.m.toggled.connect(lambda on: self.flag("mute", on))
        self.s.toggled.connect(lambda on: self.flag("solo", on))
        v.addLayout(top)
        row = QHBoxLayout()
        row.addWidget(QLabel("Vol"))
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(-400, 120)
        self.vol.setValue(round(track.volume_db * 10))
        self.vol.setToolTip("Track volume (double-click the number to reset)")
        self.vol_lbl = QLabel()
        self.vol_lbl.setFixedWidth(46)
        self.vol.valueChanged.connect(self.vol_moved)
        self.vol.sliderReleased.connect(lambda: self.win.changed("Volume"))
        row.addWidget(self.vol, 1)
        row.addWidget(self.vol_lbl)
        v.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Pan"))
        self.pan = QSlider(Qt.Horizontal)
        self.pan.setRange(-100, 100)
        self.pan.setValue(round(track.pan * 100))
        self.pan_lbl = QLabel()
        self.pan_lbl.setFixedWidth(46)
        self.pan.valueChanged.connect(self.pan_moved)
        self.pan.sliderReleased.connect(lambda: self.win.changed("Pan"))
        row.addWidget(self.pan, 1)
        row.addWidget(self.pan_lbl)
        v.addLayout(row)
        self.vol_moved(self.vol.value(), quiet=True)
        self.pan_moved(self.pan.value(), quiet=True)
        self.set_current(False)

    def set_current(self, on: bool) -> None:
        self.setStyleSheet(f"#trackHead {{ background:{'#2f3a39' if on else '#262626'}; "
                           f"border-bottom:1px solid #111; border-left:3px solid {ACCENT if on else '#262626'}; }}"
                           "QLabel { color:#a8a8a8; font-size:8.5pt; } QPushButton { padding:0; font-weight:600; }"
                           "QPushButton:checked { background:#ffb300; color:#111; }")

    def mousePressEvent(self, e) -> None:
        self.win.set_current_track(self.track)

    def renamed(self) -> None:
        if self.name.text().strip() and self.name.text() != self.track.name:
            self.track.name = self.name.text().strip()
            self.win.changed("Rename track")

    def flag(self, key: str, on: bool) -> None:
        setattr(self.track, key, on)
        self.win.lanes.update()
        self.win.changed(key)

    def vol_moved(self, v: int, quiet: bool = False) -> None:
        self.track.volume_db = v / 10
        self.vol_lbl.setText(f"{v / 10:+.1f} dB")
        if not quiet and not self.vol.isSliderDown():
            self.win.changed("Volume")

    def pan_moved(self, v: int, quiet: bool = False) -> None:
        self.track.pan = v / 100
        self.pan_lbl.setText("C" if v == 0 else (f"L{-v}" if v < 0 else f"R{v}"))
        if not quiet and not self.pan.isSliderDown():
            self.win.changed("Pan")


class Ruler(QWidget):
    def __init__(self, win: "SoundWindow") -> None:
        super().__init__()
        self.win = win
        self.setFixedHeight(26)
        self.setMouseTracking(False)

    def paintEvent(self, e) -> None:
        w = self.win
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#1e1e1e"))
        f = p.font()
        f.setPointSizeF(7.5)
        p.setFont(f)
        step = nice_step(80 / w.pps)
        t = int(w.t0 / step) * step
        while True:
            x = w.x_of(t)
            if x > self.width():
                break
            if x >= -1:
                p.setPen(QColor("#5a5a5a"))
                p.drawLine(QPointF(x, 14), QPointF(x, 26))
                p.setPen(QColor("#a0a0a0"))
                p.drawText(QPointF(x + 3, 12), A.fmt_time(t, step < 1).rstrip("0").rstrip(".") if step < 1
                           else A.fmt_time(t, False))
            for k in range(1, 5):
                xx = w.x_of(t + step * k / 5)
                p.setPen(QColor("#3a3a3a"))
                p.drawLine(QPointF(xx, 20), QPointF(xx, 26))
            t += step
        if w.sel:
            a, b = w.sel
            p.fillRect(QRectF(w.x_of(a), 0, w.x_of(b) - w.x_of(a), 26), QColor(0, 191, 165, 60))
        for mt, name in w.session.markers:
            x = w.x_of(mt)
            p.setPen(QColor("#ffb300"))
            p.drawLine(QPointF(x, 0), QPointF(x, 26))
            p.drawText(QPointF(x + 3, 23), name)
        x = w.x_of(w.playhead)
        p.setPen(QPen(QColor("#ff5252"), 2))
        p.drawLine(QPointF(x, 0), QPointF(x, 26))

    def mousePressEvent(self, e) -> None:
        self.win.set_playhead(self.win.snap_time(self.win.t_of(e.position().x())), seek=True)

    def mouseMoveEvent(self, e) -> None:
        self.win.set_playhead(max(0.0, self.win.t_of(e.position().x())), seek=True)


def nice_step(sec: float) -> float:
    for s in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600):
        if s >= sec:
            return s
    return 3600


class Lanes(QWidget):
    """All track lanes, painted together so clips can be dragged between tracks."""

    def __init__(self, win: "SoundWindow") -> None:
        super().__init__()
        self.win = win
        self.drag: dict | None = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    # ---- painting
    def paintEvent(self, e) -> None:
        w = self.win
        s = w.session
        p = QPainter(self)
        clip_rect = e.rect()
        p.fillRect(clip_rect, QColor("#1a1a1a"))
        step = nice_step(80 / w.pps)
        t = int(w.t0 / step) * step
        p.setPen(QColor("#222"))
        while w.x_of(t) < self.width():
            p.drawLine(QPointF(w.x_of(t), 0), QPointF(w.x_of(t), self.height()))
            t += step
        audible = set(id(t) for t in s.audible())
        for i, tr in enumerate(s.tracks):
            y = i * TRACK_H
            if not clip_rect.intersects(QRectF(0, y, self.width(), TRACK_H).toRect()):
                continue
            if tr is w.current_track():
                p.fillRect(QRectF(0, y, self.width(), TRACK_H), QColor("#202726"))
            p.setPen(QColor("#111"))
            p.drawLine(0, y + TRACK_H - 1, self.width(), y + TRACK_H - 1)
            for c in tr.clips:
                self.paint_clip(p, tr, c, y, id(tr) in audible)
            if w.sel and (w.sel_tracks is None or i in w.sel_tracks):
                a, b = w.sel
                p.fillRect(QRectF(w.x_of(a), y, w.x_of(b) - w.x_of(a), TRACK_H - 1), QColor(0, 191, 165, 55))
        for mt, _ in s.markers:
            p.setPen(QPen(QColor(255, 179, 0, 150), 1, Qt.DashLine))
            p.drawLine(QPointF(w.x_of(mt), 0), QPointF(w.x_of(mt), self.height()))
        if w.rec_start is not None and w.rec_track is not None and w.rec_track in s.tracks:
            i = s.tracks.index(w.rec_track)
            p.fillRect(QRectF(w.x_of(w.rec_start), i * TRACK_H + 2, w.x_of(w.playhead) - w.x_of(w.rec_start),
                              TRACK_H - 5), QColor(255, 61, 0, 80))
        x = w.x_of(w.playhead)
        p.setPen(QPen(QColor("#ff5252"), 1.5))
        p.drawLine(QPointF(x, 0), QPointF(x, self.height()))

    def paint_clip(self, p: QPainter, tr: A.Track, c: A.Clip, y: float, audible: bool) -> None:
        w = self.win
        x0, x1 = w.x_of(c.start), w.x_of(c.end)
        if x1 < 0 or x0 > self.width():
            return
        r = QRectF(x0, y + 2, max(2.0, x1 - x0), TRACK_H - 5)
        col = QColor(tr.colour)
        sel = c.id == w.sel_clip
        body = QColor(col)
        body.setAlpha(70 if audible else 30)
        p.fillRect(r, body)
        head = QColor(col)
        head.setAlpha(230 if audible else 90)
        p.fillRect(QRectF(r.x(), r.y(), r.width(), STRIP), head)
        if sel:
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawRect(r.adjusted(1, 1, -1, -1))
        p.save()
        p.setClipRect(r)
        p.setPen(QColor("#ffffff" if audible else "#9e9e9e"))
        f = p.font()
        f.setPointSizeF(8)
        p.setFont(f)
        gain = f"  {c.gain_db:+.1f} dB" if c.gain_db else ""
        p.drawText(QRectF(r.x() + 5, r.y(), r.width() - 8, STRIP), Qt.AlignVCenter, c.name + gain)
        # waveform: one min/max line per pixel column, from cached block peaks
        mins, maxs = w.session.peaks(c.source)
        vis0, vis1 = max(x0, 0), min(x1, self.width())
        cols = np.arange(int(vis0), int(vis1) + 1, dtype=np.float64)
        if len(cols) > 1 and len(mins):
            src_t = c.offset + (w.t0 + cols / w.pps - c.start)
            bi = np.clip((src_t * RATE / A.BLOCK).astype(np.int64), 0, len(mins) - 1)
            lo = np.minimum.reduceat(mins, bi[:-1]) if np.all(np.diff(bi) >= 0) else mins[bi[:-1]]
            hi = np.maximum.reduceat(maxs, bi[:-1]) if np.all(np.diff(bi) >= 0) else maxs[bi[:-1]]
            g = A.from_db(c.gain_db) * A.from_db(tr.volume_db)
            mid = r.y() + STRIP + (r.height() - STRIP) / 2
            amp = (r.height() - STRIP) / 2 - 2
            fade = np.ones(len(cols) - 1)
            ct = w.t0 + cols[:-1] / w.pps - c.start
            if c.fade_in > 0:
                fade *= np.clip(ct / c.fade_in, 0, 1)
            if c.fade_out > 0:
                fade *= np.clip((c.length - ct) / c.fade_out, 0, 1)
            top = mid - np.clip(hi * g * fade, -1, 1) * amp
            bot = mid - np.clip(lo * g * fade, -1, 1) * amp
            wave = QColor(col).lighter(150) if audible else QColor("#777")
            p.setPen(QPen(wave, 1))
            from PySide6.QtCore import QLineF
            p.drawLines([QLineF(cx + 0.5, t_, cx + 0.5, max(b_, t_ + 0.6)) for cx, t_, b_ in zip(cols[:-1], top, bot)])
            p.setPen(QColor(255, 255, 255, 40))
            p.drawLine(QPointF(vis0, mid), QPointF(vis1, mid))
        # fade curves and handles
        p.setPen(QPen(QColor("#ffffff"), 1))
        bottom = r.bottom()
        top_y = r.y() + STRIP
        if c.fade_in > 0:
            p.drawLine(QPointF(x0, bottom), QPointF(w.x_of(c.start + c.fade_in), top_y))
        if c.fade_out > 0:
            p.drawLine(QPointF(w.x_of(c.end - c.fade_out), top_y), QPointF(x1, bottom))
        if sel:
            p.setBrush(QColor("#ffffff"))
            p.drawRect(QRectF(w.x_of(c.start + c.fade_in) - 4, top_y - 1, 8, 8))
            p.drawRect(QRectF(w.x_of(c.end - c.fade_out) - 4, top_y - 1, 8, 8))
        p.restore()

    # ---- hit testing
    def hit(self, pos: QPointF) -> tuple[int, A.Clip | None, str]:
        w = self.win
        i = int(pos.y() // TRACK_H)
        if not 0 <= i < len(w.session.tracks):
            return -1, None, ""
        tr = w.session.tracks[i]
        y = i * TRACK_H
        for c in reversed(tr.clips):
            x0, x1 = w.x_of(c.start), w.x_of(c.end)
            if x0 - EDGE <= pos.x() <= x1 + EDGE:
                top_y = y + 2 + STRIP
                if c.id == w.sel_clip:
                    for part, hx in (("fade_in", w.x_of(c.start + c.fade_in)), ("fade_out", w.x_of(c.end - c.fade_out))):
                        if abs(pos.x() - hx) <= 6 and abs(pos.y() - (top_y + 3)) <= 7:
                            return i, c, part
                if abs(pos.x() - x0) <= EDGE:
                    return i, c, "left"
                if abs(pos.x() - x1) <= EDGE:
                    return i, c, "right"
                if x0 <= pos.x() <= x1:
                    return i, c, "move" if pos.y() <= y + 2 + STRIP else "body"
        return i, None, ""

    def mouseMoveEvent(self, e) -> None:
        pos = e.position()
        if self.drag is None:
            _, c, part = self.hit(pos)
            self.setCursor({"left": Qt.SizeHorCursor, "right": Qt.SizeHorCursor, "move": Qt.OpenHandCursor,
                            "fade_in": Qt.PointingHandCursor, "fade_out": Qt.PointingHandCursor}.get(part,
                                                                                                    Qt.IBeamCursor))
            return
        self.win.drag_to(self.drag, pos)

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return
        self.setFocus()
        w = self.win
        pos = e.position()
        i, c, part = self.hit(pos)
        if i < 0:
            w.sel = None
            w.sel_clip = None
            self.update()
            return
        w.set_current_track(w.session.tracks[i])
        t = w.t_of(pos.x())
        if c is not None and part in ("move", "left", "right", "fade_in", "fade_out"):
            w.sel_clip = c.id
            self.drag = {"kind": part, "clip": c, "x": pos.x(), "track": i, "orig": (c.start, c.offset, c.length,
                                                                                     c.fade_in, c.fade_out),
                         "moved": False}
        else:
            w.sel_clip = c.id if c is not None else None
            if e.modifiers() & Qt.ShiftModifier and w.sel:
                a, b = w.sel
                w.sel = (min(a, t), max(b, t)) if t > a else (t, b)
                self.drag = None
            else:
                t = w.snap_time(t)
                self.drag = {"kind": "select", "anchor": t, "track": i, "moved": False}
                w.sel = None
                w.sel_tracks = {i}
                w.set_playhead(t, seek=True)
        w.update_status()
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        d, self.drag = self.drag, None
        if not d:
            return
        if d["kind"] != "select" and d["moved"]:
            self.win.changed({"move": "Move clip", "left": "Trim", "right": "Trim"}.get(d["kind"], "Fade"))
        if d["kind"] == "select" and self.win.sel and self.win.sel[1] - self.win.sel[0] < 0.002:
            self.win.sel = None
        self.win.update_status()
        self.update()

    def mouseDoubleClickEvent(self, e) -> None:
        i, c, _ = self.hit(e.position())
        if c is not None:
            self.win.sel = (c.start, c.end)
            self.win.sel_tracks = {i}
            self.win.sel_clip = c.id
            self.win.update_status()
            self.update()

    def wheelEvent(self, e) -> None:
        w = self.win
        if e.modifiers() & Qt.ControlModifier:
            t = w.t_of(e.position().x())
            w.zoom_by(1.25 if e.angleDelta().y() > 0 else 0.8, around=t)
            e.accept()
        elif e.modifiers() & Qt.ShiftModifier or abs(e.angleDelta().x()) > abs(e.angleDelta().y()):
            d = e.angleDelta().y() or e.angleDelta().x()
            w.scroll_to(w.t0 - d / 120 * 60 / w.pps)
            e.accept()
        else:
            e.ignore()


# ---------------------------------------------------------------- dialogs
class EffectDialog(QDialog):
    """Generic effect settings with Preview (plays the result) and Apply."""

    def __init__(self, win: "SoundWindow", title: str, params: list[tuple], fn, curve=None, note: str = "",
                 presets: dict | None = None) -> None:
        super().__init__(win)
        self.win, self.fn, self.curve = win, fn, curve
        self.presets = presets or {}
        self.setWindowTitle(title)
        v = QVBoxLayout(self)
        if note:
            lab = QLabel(note)
            lab.setWordWrap(True)
            lab.setStyleSheet("color:#aaa;")
            v.addWidget(lab)
        self.plot = None
        if curve:
            self.plot = FreqPlot()
            v.addWidget(self.plot)
        form = QFormLayout()
        self.fields: dict[str, QWidget] = {}
        for key, label, lo, hi, val, suffix, dec in params:
            if isinstance(lo, list):
                box = QComboBox()
                box.addItems(lo)
                box.setCurrentText(val)
                box.currentTextChanged.connect(self.use_preset if key == "preset" else self.refresh)
                self.fields[key] = box
            else:
                sp = QDoubleSpinBox()
                sp.setRange(lo, hi)
                sp.setDecimals(dec)
                sp.setSingleStep(10 ** -dec if dec else 1)
                sp.setValue(val)
                sp.setSuffix(suffix)
                sp.valueChanged.connect(self.refresh)
                self.fields[key] = sp
            form.addRow(label, self.fields[key])
        v.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Apply")
        self.preview = bb.addButton("▶ Preview", QDialogButtonBox.ActionRole)
        self.preview.clicked.connect(self.play_preview)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.refresh()

    def values(self) -> dict:
        return {k: (w.currentText() if isinstance(w, QComboBox) else w.value()) for k, w in self.fields.items()}

    def use_preset(self, name: str) -> None:
        for k, val in self.presets.get(name, {}).items():
            w = self.fields[k]
            w.blockSignals(True)
            w.setValue(val)
            w.blockSignals(False)
        self.refresh()

    def refresh(self) -> None:
        if self.plot and self.curve:
            self.plot.set_curve(*self.curve(self.values()))

    def play_preview(self) -> None:
        if self.win.player.playing:
            self.win.player.stop()
            return
        a, b, tracks = self.win.target()
        if not tracks:
            return
        b = min(b, a + 8.0)                  # preview at most 8 seconds
        mix = np.zeros((self.win.session.frames(b - a), 2), dtype=np.float32)
        for tr in tracks:
            x = self.win.session.range_audio(tr, a, b)
            y = self.fn(x, 0, len(x), self.values())
            mix[: min(len(mix), len(y))] += y[: len(mix)]
        self.win.player.play(0.0, array=mix)

    def done(self, r: int) -> None:
        self.win.player.stop()
        super().done(r)


class ExportDialog(QDialog):
    def __init__(self, win: "SoundWindow") -> None:
        super().__init__(win)
        self.setWindowTitle("Export mix")
        f = QFormLayout(self)
        self.fmt = QComboBox()
        for suf, (label, _) in A.EXPORT_FORMATS.items():
            self.fmt.addItem(f"{label}  ({suf})", suf)
        self.fmt.setCurrentIndex(2)
        f.addRow("Format", self.fmt)
        self.range = QComboBox()
        self.range.addItems(["Whole session", "Selection only"])
        self.range.setEnabled(bool(win.sel))
        if win.sel:
            self.range.setCurrentIndex(1)
        f.addRow("What", self.range)
        self.level = QComboBox()
        self.level.addItems(["Keep as mixed", "Normalise peaks to -1 dB", "Even loudness for podcasts/streaming",
                             "Even loudness for music"])
        f.addRow("Level", self.level)
        self.limit = QCheckBox("Stop clipping (soft limiter at -1 dB)")
        self.limit.setChecked(True)
        f.addRow("", self.limit)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Export…")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


# ---------------------------------------------------------------- main window
class SoundWindow(QMainWindow):
    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        self.session = A.Session()
        self.path: Path | None = None
        self.modified = False
        self.pps = 60.0           # pixels per second
        self.t0 = 0.0             # time at the left edge
        self.playhead = 0.0
        self.sel: tuple[float, float] | None = None
        self.sel_tracks: set[int] | None = None
        self.sel_clip: str | None = None
        self.cur_track = 0
        self.clipboard: np.ndarray | None = None
        self.noise_prof: np.ndarray | None = None
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self.rec_start: float | None = None
        self.rec_track: A.Track | None = None
        self.headers: list[TrackHeader] = []
        self.player = Player(self)
        self.player.position.connect(self.on_play_pos)
        self.player.level.connect(lambda l_, r_: self.meter.set(l_, r_))
        self.player.stopped.connect(self.on_stopped)
        self.recorder = Recorder(self)
        self.recorder.level.connect(lambda l_, r_: self.meter.set(l_, r_))
        self.rec_clock = QTimer(self)
        self.rec_clock.setInterval(50)
        self.rec_clock.timeout.connect(self.rec_tick)
        self._build()
        self.resize(1400, 820)
        if path:
            self.open_file(path)
        else:
            self.session.add_track("Voice")
            self.session.add_track("Music")
            self.rebuild()
            self.undo_stack = [self.session.snapshot()]
            self.modified = False
            self.update_title()

    # ---------------------------------------------------------------- UI
    def _build(self) -> None:
        mb = self.menuBar()
        fm = mb.addMenu("&File")
        self._act(fm, "New", self.new_session, QKeySequence.New)
        self._act(fm, "Open…", self.open_dialog, QKeySequence.Open)
        self._act(fm, "Import sound…", self.import_dialog, "Ctrl+I")
        fm.addSeparator()
        self._act(fm, "Save", self.save, QKeySequence.Save)
        self._act(fm, "Save as…", self.save_as, QKeySequence.SaveAs)
        self._act(fm, "Export mix…", self.export_dialog, "Ctrl+E")
        fm.addSeparator()
        self._act(fm, "Quit", self.close, QKeySequence.Quit)

        em = mb.addMenu("&Edit")
        self._act(em, "Undo", self.undo, QKeySequence.Undo)
        self._act(em, "Redo", self.redo, QKeySequence.Redo)
        em.addSeparator()
        self._act(em, "Cut", self.cut, QKeySequence.Cut)
        self._act(em, "Copy", self.copy, QKeySequence.Copy)
        self._act(em, "Paste at playhead", self.paste, QKeySequence.Paste)
        self._act(em, "Delete selection (close the gap)", self.delete, QKeySequence.Delete)
        self._act(em, "Delete clip", self.delete_clip, "Ctrl+Delete")
        em.addSeparator()
        self._act(em, "Split clip at playhead", self.split, "S")
        self._act(em, "Duplicate clip", self.duplicate_clip, "Ctrl+D")
        self._act(em, "Insert silence…", self.insert_silence)
        self._act(em, "Remove silent gaps…", self.strip_silence)
        self._act(em, "Clip volume…", self.clip_gain)
        em.addSeparator()
        self._act(em, "Select all", self.select_all, QKeySequence.SelectAll)
        self._act(em, "Select nothing", self.select_none, "Escape")
        self._act(em, "Add marker", self.add_marker, "M")

        fx = mb.addMenu("Effe&cts")
        self.fx_menu = fx
        for label, fn in (("Amplify…", self.fx_amplify), ("Normalise…", self.fx_normalize),
                          ("Even out loudness…", self.fx_loudness), (None, None),
                          ("Fade in", lambda: self.quick("Fade in", lambda x, a, b: A.fade(x, "in", a, b))),
                          ("Fade out", lambda: self.quick("Fade out", lambda x, a, b: A.fade(x, "out", a, b))),
                          ("Silence", lambda: self.quick("Silence", A.silence)),
                          ("Reverse", lambda: self.quick("Reverse", A.reverse)),
                          ("Invert", lambda: self.quick("Invert", A.invert)),
                          ("Make mono", lambda: self.quick("Mono", A.to_mono)),
                          ("Swap left and right", lambda: self.quick("Swap channels", A.swap_channels)), (None, None),
                          ("Equaliser…", self.fx_eq), ("Low cut / high cut…", self.fx_pass),
                          ("Compressor…", self.fx_comp), ("Noise gate…", self.fx_gate), (None, None),
                          ("Learn noise from selection", self.fx_learn_noise), ("Reduce noise…", self.fx_noise),
                          (None, None), ("Echo…", self.fx_echo), ("Reverb…", self.fx_reverb), (None, None),
                          ("Change pitch…", self.fx_pitch), ("Change speed (keep pitch)…", self.fx_tempo)):
            if label is None:
                fx.addSeparator()
            else:
                self._act(fx, label, fn)

        tm = mb.addMenu("&Tracks")
        self._act(tm, "Add track", self.add_track, "Ctrl+T")
        self._act(tm, "Delete track", self.delete_track)
        self._act(tm, "Move track up", lambda: self.move_track(-1))
        self._act(tm, "Move track down", lambda: self.move_track(1))
        self._act(tm, "Mix all tracks into a new track", self.bounce)

        vm = mb.addMenu("&View")
        self._act(vm, "Zoom in", lambda: self.zoom_by(1.5), QKeySequence.ZoomIn)
        self._act(vm, "Zoom out", lambda: self.zoom_by(1 / 1.5), QKeySequence.ZoomOut)
        self._act(vm, "Show the whole session", self.zoom_fit, "Ctrl+0")
        self._act(vm, "Zoom to selection", self.zoom_sel)
        vm.addSeparator()
        self._act(vm, "Frequency analysis…", self.analysis)
        self.snap_act = self._act(vm, "Snap to clips and markers", lambda: None)
        self.snap_act.setCheckable(True)
        self.snap_act.setChecked(True)

        tb = QToolBar("Transport")
        tb.setMovable(False)
        self.addToolBar(tb)
        self.a_home = self._tb(tb, "⏮", "Go to start (Home)", lambda: self.set_playhead(0.0, seek=True), "Home")
        self.a_play = self._tb(tb, "▶", "Play / pause (Space)", self.toggle_play, "Space")
        self.a_stop = self._tb(tb, "■", "Stop", self.stop_all)
        self.a_rec = self._tb(tb, "●", "Record onto the current track (R)", self.toggle_record, "R")
        self.a_end = self._tb(tb, "⏭", "Go to end (End)", lambda: self.set_playhead(self.session.length(), seek=True),
                              "End")
        tb.addSeparator()
        self.clock = QLabel("0:00.000")
        self.clock.setObjectName("clock")
        tb.addWidget(self.clock)
        tb.addSeparator()
        self.sel_label = QLabel("")
        self.sel_label.setStyleSheet("color:#bbb; padding:0 8px;")
        tb.addWidget(self.sel_label)
        spacer = QWidget()
        spacer.setSizePolicy(spacer.sizePolicy().horizontalPolicy().Expanding, spacer.sizePolicy().verticalPolicy())
        tb.addWidget(spacer)
        tb.addWidget(QLabel("Zoom "))
        self._tb(tb, "−", "Zoom out", lambda: self.zoom_by(1 / 1.5))
        self._tb(tb, "+", "Zoom in", lambda: self.zoom_by(1.5))
        self._tb(tb, "⤢", "Whole session", self.zoom_fit)
        tb.addSeparator()
        self.meter = Meter()
        tb.addWidget(self.meter)

        central = QWidget()
        cv = QVBoxLayout(central)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(0)
        corner = QLabel("  Tracks")
        corner.setFixedSize(HEAD_W, 26)
        corner.setStyleSheet("background:#1e1e1e; color:#888;")
        top.addWidget(corner)
        self.ruler = Ruler(self)
        top.addWidget(self.ruler, 1)
        cv.addLayout(top)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        bl = QHBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        self.head_col = QWidget()
        self.head_col.setFixedWidth(HEAD_W)
        self.head_layout = QVBoxLayout(self.head_col)
        self.head_layout.setContentsMargins(0, 0, 0, 0)
        self.head_layout.setSpacing(0)
        bl.addWidget(self.head_col, 0, Qt.AlignTop)
        self.lanes = Lanes(self)
        bl.addWidget(self.lanes, 1, Qt.AlignTop)
        self.scroll.setWidget(body)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        cv.addWidget(self.scroll, 1)
        self.hbar = QScrollBar(Qt.Horizontal)
        self.hbar.valueChanged.connect(lambda v: self.scroll_to(v / 100, from_bar=True))
        hb = QHBoxLayout()
        hb.setContentsMargins(HEAD_W, 0, 0, 0)
        hb.addWidget(self.hbar)
        cv.addLayout(hb)
        self.setCentralWidget(central)
        self.hint = QLabel("Drag a sound file onto a track, use File > Import sound, or press ● to record. "
                           "Drag a clip by its coloured top bar to move it; drag in the waveform to select.")
        self.statusBar().addWidget(self.hint, 1)
        self.info = QLabel("")
        self.statusBar().addPermanentWidget(self.info)
        self.setAcceptDrops(True)
        self.setStyleSheet(f"""
            QMainWindow, QScrollArea, QScrollArea > QWidget > QWidget {{ background:#1a1a1a; }}
            QMenuBar {{ background:#232323; color:#e0e0e0; }}
            QMenuBar::item:selected {{ background:#333; }}
            QToolBar {{ background:#232323; border:0; spacing:4px; padding:4px; }}
            QToolBar QToolButton {{ min-width:30px; min-height:28px; font-size:14pt; color:#e0e0e0; border-radius:4px; }}
            QToolBar QToolButton:hover {{ background:#333; }}
            QToolBar QToolButton:checked {{ background:{ACCENT}; color:#111; }}
            #clock {{ font-family:'JetBrains Mono','DejaVu Sans Mono',monospace; font-size:16pt; color:{ACCENT};
                      background:#111; padding:2px 12px; border-radius:4px; }}
            QLineEdit {{ background:transparent; color:#eee; font-weight:600; }}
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
            a.setShortcutContext(Qt.WindowShortcut)
        a.triggered.connect(fn)
        tb.addAction(a)
        return a

    # ---------------------------------------------------------------- view maths
    def x_of(self, t: float) -> float:
        return (t - self.t0) * self.pps

    def t_of(self, x: float) -> float:
        return self.t0 + x / self.pps

    def snap_time(self, t: float, exclude: str | None = None) -> float:
        if not self.snap_act.isChecked():
            return max(0.0, t)
        cands = [0.0, self.playhead] + [m for m, _ in self.session.markers]
        for tr in self.session.tracks:
            for c in tr.clips:
                if c.id != exclude:
                    cands += [c.start, c.end]
        if self.sel:
            cands += list(self.sel)
        best = min(cands, key=lambda c: abs(c - t))
        return best if abs(best - t) * self.pps <= 8 else max(0.0, t)

    def zoom_by(self, f: float, around: float | None = None) -> None:
        around = self.playhead if around is None else around
        x = self.x_of(around)
        self.pps = min(max(self.pps * f, 0.5), 48000 / 4)
        self.scroll_to(around - x / self.pps)

    def zoom_fit(self) -> None:
        length = max(self.session.length(), 10.0)
        self.pps = max(0.5, (self.lanes.width() - 20) / length)
        self.scroll_to(0.0)

    def zoom_sel(self) -> None:
        if self.sel:
            a, b = self.sel
            self.pps = max(0.5, (self.lanes.width() - 40) / max(b - a, 0.01))
            self.scroll_to(a - 20 / self.pps)

    def scroll_to(self, t: float, from_bar: bool = False) -> None:
        self.t0 = max(0.0, t)
        if not from_bar:
            span = max(self.session.length(), self.t0 + self.lanes.width() / self.pps) + 10
            self.hbar.blockSignals(True)
            self.hbar.setRange(0, int(max(0, span - self.lanes.width() / self.pps) * 100))
            self.hbar.setPageStep(int(self.lanes.width() / self.pps * 100))
            self.hbar.setValue(int(self.t0 * 100))
            self.hbar.blockSignals(False)
        self.lanes.update()
        self.ruler.update()

    # ---------------------------------------------------------------- state
    def current_track(self) -> A.Track | None:
        tr = self.session.tracks
        return tr[self.cur_track] if 0 <= self.cur_track < len(tr) else None

    def set_current_track(self, track: A.Track) -> None:
        if track in self.session.tracks:
            self.cur_track = self.session.tracks.index(track)
        for h in self.headers:
            h.set_current(h.track is track)
        self.lanes.update()

    def selected_clip(self) -> tuple[A.Track, A.Clip] | None:
        return self.session.find_clip(self.sel_clip) if self.sel_clip else None

    def rebuild(self) -> None:
        while self.head_layout.count():
            it = self.head_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.headers = []
        for tr in self.session.tracks:
            h = TrackHeader(self, tr)
            self.head_layout.addWidget(h)
            self.headers.append(h)
        h = max(1, len(self.session.tracks)) * TRACK_H
        self.lanes.setMinimumHeight(h)
        self.lanes.setMaximumHeight(h)
        self.head_col.setFixedHeight(h)
        self.cur_track = min(self.cur_track, len(self.session.tracks) - 1)
        if self.current_track():
            self.set_current_track(self.current_track())
        if self.sel_clip and not self.session.find_clip(self.sel_clip):
            self.sel_clip = None
        self.scroll_to(self.t0)
        self.update_status()

    def changed(self, what: str = "") -> None:
        self.modified = True
        self.undo_stack.append(self.session.snapshot())
        del self.undo_stack[:-80]
        self.redo_stack.clear()
        self.lanes.update()
        self.ruler.update()
        self.update_title()
        self.update_status()

    def undo(self) -> None:
        if len(self.undo_stack) > 1:
            self.redo_stack.append(self.undo_stack.pop())
            self.session.restore(self.undo_stack[-1])
            self.modified = True
            self.rebuild()
            self.update_title()

    def redo(self) -> None:
        if self.redo_stack:
            snap = self.redo_stack.pop()
            self.undo_stack.append(snap)
            self.session.restore(snap)
            self.modified = True
            self.rebuild()
            self.update_title()

    def update_title(self) -> None:
        name = self.path.name if self.path else "Untitled"
        self.setWindowTitle(f"{'• ' if self.modified else ''}{name} — {APP}")

    def update_status(self) -> None:
        if self.sel:
            a, b = self.sel
            self.sel_label.setText(f"Selection {A.fmt_time(a)} – {A.fmt_time(b)}  ({A.fmt_time(b - a)})")
        else:
            self.sel_label.setText("")
        s = self.session
        n = sum(len(t.clips) for t in s.tracks)
        self.info.setText(f"{len(s.tracks)} track{'s' if len(s.tracks) != 1 else ''} · {n} clip{'s' if n != 1 else ''}"
                          f" · {A.fmt_time(s.length(), False)} · 48 kHz stereo")
        self.hint.setVisible(n == 0)

    def set_playhead(self, t: float, seek: bool = False) -> None:
        self.playhead = max(0.0, t)
        self.clock.setText(A.fmt_time(self.playhead))
        x = self.x_of(self.playhead)
        if self.player.playing or self.recorder.recording:
            if x > self.lanes.width() - 40 or x < 0:
                self.scroll_to(self.playhead - 40 / self.pps)
        if seek and self.player.playing and not self.recorder.recording:
            self.player.play(self.playhead)
        self.lanes.update()
        self.ruler.update()

    def target(self) -> tuple[float, float, list[A.Track]]:
        """What an edit or effect works on: the selection, else the selected clip, else nothing."""
        s = self.session
        if self.sel:
            a, b = self.sel
            idx = self.sel_tracks if self.sel_tracks is not None else set(range(len(s.tracks)))
            return a, b, [s.tracks[i] for i in sorted(idx) if i < len(s.tracks)]
        sc = self.selected_clip()
        if sc:
            return sc[1].start, sc[1].end, [sc[0]]
        return 0.0, 0.0, []

    def need_target(self) -> tuple[float, float, list[A.Track]] | None:
        a, b, tracks = self.target()
        if not tracks or b - a <= 0.001:
            QMessageBox.information(self, APP, "Select some sound first: drag across a waveform, or click a clip.")
            return None
        return a, b, tracks

    # ---------------------------------------------------------------- dragging
    def drag_to(self, d: dict, pos: QPointF) -> None:
        c: A.Clip = d["clip"] if "clip" in d else None
        dt = (pos.x() - d.get("x", pos.x())) / self.pps
        if abs(pos.x() - d.get("x", pos.x())) > 2:
            d["moved"] = True
        kind = d["kind"]
        s = self.session
        if kind == "select":
            t = self.snap_time(self.t_of(pos.x()))
            a = d["anchor"]
            self.sel = (min(a, t), max(a, t))
            i = int(min(max(pos.y(), 0), len(s.tracks) * TRACK_H - 1) // TRACK_H)
            self.sel_tracks = set(range(min(i, d["track"]), max(i, d["track"]) + 1))
            d["moved"] = True
            self.update_status()
        else:
            start, offset, length, fi, fo = d["orig"]
            src_len = len(s.media[c.source]) / s.rate
            if kind == "move":
                ns = max(0.0, start + dt)
                snapped = self.snap_time(ns, exclude=c.id)
                if snapped == ns:
                    end_snap = self.snap_time(ns + length, exclude=c.id)
                    ns = end_snap - length if end_snap != ns + length else ns
                else:
                    ns = snapped
                c.start = max(0.0, ns)
                i = int(min(max(pos.y(), 0), len(s.tracks) * TRACK_H - 1) // TRACK_H)
                cur = s.track_of(c)
                if s.tracks[i] is not cur:
                    cur.clips.remove(c)
                    s.tracks[i].clips.append(c)
                    self.set_current_track(s.tracks[i])
                s.tracks[i].clips.sort(key=lambda k: k.start)
            elif kind == "left":
                nt = self.snap_time(start + dt, exclude=c.id) - start
                nt = min(max(nt, -offset, -start), length - 0.01)
                c.start, c.offset, c.length = start + nt, offset + nt, length - nt
                c.fade_in = min(c.fade_in, c.length)
            elif kind == "right":
                ne = self.snap_time(start + length + dt, exclude=c.id)
                c.length = min(max(ne - start, 0.01), src_len - offset)
                c.fade_out = min(c.fade_out, c.length)
            elif kind == "fade_in":
                c.fade_in = min(max(0.0, fi + dt), c.length - c.fade_out)
            elif kind == "fade_out":
                c.fade_out = min(max(0.0, fo - dt), c.length - c.fade_in)
        self.lanes.update()
        self.ruler.update()

    # ---------------------------------------------------------------- transport
    def toggle_play(self) -> None:
        if self.recorder.recording:
            self.toggle_record()
            return
        if self.player.playing:
            self.player.stop()
            return
        if self.sel and self.sel[0] <= self.playhead < self.sel[1] - 0.01:
            end = self.sel[1]
        elif self.sel and abs(self.playhead - self.sel[1]) < 0.01:
            self.set_playhead(self.sel[0])
            end = self.sel[1]
        else:
            end = None
        if self.playhead >= self.session.length() - 0.01 and end is None:
            self.set_playhead(0.0)
        if self.player.play(self.playhead, end):
            self.a_play.setText("⏸")

    def on_play_pos(self, t: float) -> None:
        self.set_playhead(t)

    def on_stopped(self) -> None:
        self.a_play.setText("▶")

    def stop_all(self) -> None:
        if self.recorder.recording:
            self.toggle_record()
        self.player.stop()

    def toggle_record(self) -> None:
        if self.recorder.recording:
            data = self.recorder.stop()
            self.rec_clock.stop()
            self.player.stop()
            self.a_rec.setText("●")
            if data is not None and len(data) > RATE // 20 and self.rec_track in self.session.tracks:
                n = sum(1 for t in self.session.tracks for c in t.clips if c.name.startswith("Recording")) + 1
                c = self.session.add_clip(self.rec_track, data, self.rec_start, f"Recording {n}")
                self.sel_clip = c.id
                self.changed("Record")
            self.rec_start = self.rec_track = None
            self.lanes.update()
            return
        tr = self.current_track() or self.session.add_track("Recording")
        if tr not in self.session.tracks:
            self.rebuild()
        # never record over existing sound: if the playhead is inside a clip, use a new track
        if any(c.start <= self.playhead < c.end for c in tr.clips):
            tr = self.session.add_track("Recording")
            self.rebuild()
            self.set_current_track(tr)
        if not self.recorder.start():
            return
        self.rec_start, self.rec_track = self.playhead, tr
        self.a_rec.setText("◉")
        if self.session.length() > self.playhead:
            self.player.play(self.playhead)          # hear the other tracks while recording
        self.rec_clock.start()
        self._rec_t0 = self.playhead
        from time import monotonic
        self._rec_wall = monotonic()

    def rec_tick(self) -> None:
        from time import monotonic
        if not self.player.playing:
            self.set_playhead(self._rec_t0 + monotonic() - self._rec_wall)

    # ---------------------------------------------------------------- files
    def ok_to_leave(self) -> bool:
        if not self.modified:
            return True
        r = QMessageBox.question(self, APP, "Save changes to this session first?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def new_session(self) -> None:
        if not self.ok_to_leave():
            return
        self.stop_all()
        s = A.Session()
        s.add_track("Voice")
        s.add_track("Music")
        self.set_session(s, None)

    def set_session(self, s: A.Session, path: Path | None) -> None:
        self.session = s
        self.path = path
        self.sel = None
        self.sel_clip = None
        self.cur_track = 0
        self.playhead = 0.0
        self.rebuild()
        self.undo_stack = [s.snapshot()]
        self.redo_stack = []
        self.modified = False
        self.update_title()
        QTimer.singleShot(0, self.zoom_fit)

    def open_dialog(self) -> None:
        if not self.ok_to_leave():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open", str(Path.home() / "Music"),
                                              f"Future Sound or audio (*.mysound {A.OPEN_FILTER[7:-1]})")
        if path:
            self.open_file(path)

    def open_file(self, path: str | Path) -> bool:
        path = Path(path)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if path.suffix.lower() == ".mysound":
                self.set_session(A.Session.load(path), path)
            else:
                s = A.Session()
                s.import_file(path)
                self.set_session(s, None)
                self.modified = True
                self.update_title()
        except A.AudioError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP, str(e))
            return False
        QApplication.restoreOverrideCursor()
        return True

    def import_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Import sound", str(Path.home() / "Music"), A.OPEN_FILTER)
        self.import_files(paths)

    def import_files(self, paths, track: A.Track | None = None, at: float | None = None) -> None:
        if not paths:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        errors = []
        last = None
        for p in paths:
            tr = track or self.current_track()
            if tr is None or (tr.clips and at is None and len(paths) > 1):
                tr = None
            try:
                last = self.session.import_file(p, tr, at if at is not None else (self.playhead if tr else 0.0))
            except A.AudioError as e:
                errors.append(str(e))
        QApplication.restoreOverrideCursor()
        if last:
            self.sel_clip = last.id
            self.rebuild()
            self.changed("Import")
            if self.session.length() > self.t_of(self.lanes.width()):
                self.zoom_fit()
        if errors:
            QMessageBox.warning(self, APP, "\n".join(errors))

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        sound = [p for p in paths if p.lower().endswith(".mysound")]
        if sound and len(paths) == 1:
            if self.ok_to_leave():
                self.open_file(sound[0])
            return
        pos = self.lanes.mapFrom(self, e.position().toPoint())
        tr = None
        at = None
        if 0 <= pos.x() <= self.lanes.width():
            i = (pos.y() + self.scroll.verticalScrollBar().value()) // TRACK_H
            if 0 <= i < len(self.session.tracks):
                tr = self.session.tracks[i]
                at = self.snap_time(self.t_of(pos.x()))
        self.import_files([p for p in paths if not p.lower().endswith(".mysound")], tr, at)

    def save(self) -> bool:
        if not self.path:
            return self.save_as()
        return self.write(self.path)

    def save_as(self) -> bool:
        start = str(self.path or Path.home() / "Music" / "Untitled.mysound")
        path, _ = QFileDialog.getSaveFileName(self, "Save", start, "Future Sound session (*.mysound)")
        if not path:
            return False
        if not path.endswith(".mysound"):
            path += ".mysound"
        return self.write(Path(path))

    def write(self, path: Path) -> bool:
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.session.save(path)
        except (A.AudioError, OSError) as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP, f"Couldn't save: {e}")
            return False
        QApplication.restoreOverrideCursor()
        self.path = path
        self.modified = False
        self.update_title()
        self.statusBar().showMessage(f"Saved {path.name}", 4000)
        return True

    def render_mix(self, whole: bool, level: int, limiter: bool) -> np.ndarray:
        a, b = (0.0, self.session.length()) if whole or not self.sel else self.sel
        x = self.session.mixdown(a, b)
        if level == 1:
            x = A.normalize(x, -1.0)
        elif level == 2:
            x = A.match_loudness(x, -19.0)          # spoken word / podcast level
        elif level == 3:
            x = A.match_loudness(x, -14.0)          # loud modern music level
        if limiter and np.abs(x).max(initial=0) > A.from_db(-1.0):
            x = A.limit(x, -1.0)
        return x

    def export_dialog(self) -> None:
        if self.session.length() <= 0:
            QMessageBox.information(self, APP, "There's nothing to export yet.")
            return
        dlg = ExportDialog(self)
        if not dlg.exec():
            return
        suf = dlg.fmt.currentData()
        stem = self.path.stem if self.path else "Mix"
        path, _ = QFileDialog.getSaveFileName(self, "Export mix", str(Path.home() / "Music" / (stem + suf)),
                                              f"{A.EXPORT_FORMATS[suf][0]} (*{suf})")
        if not path:
            return
        if not path.lower().endswith(suf):
            path += suf
        self.export_to(path, dlg.range.currentIndex() == 0, dlg.level.currentIndex(), dlg.limit.isChecked())

    def export_to(self, path: str, whole: bool = True, level: int = 0, limiter: bool = True) -> bool:
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            A.encode(self.render_mix(whole, level, limiter), path)
        except A.AudioError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP, str(e))
            return False
        QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(f"Exported {Path(path).name}", 5000)
        return True

    def closeEvent(self, e) -> None:
        if self.ok_to_leave():
            self.stop_all()
            e.accept()
        else:
            e.ignore()

    # ---------------------------------------------------------------- editing
    def cut(self) -> None:
        if self.copy():
            self.delete()

    def copy(self) -> bool:
        t = self.need_target()
        if not t:
            return False
        a, b, tracks = t
        self.clipboard = self.session.range_audio(tracks[0], a, b) if len(tracks) == 1 else \
            self.session.mixdown(a, b, tracks)
        self.statusBar().showMessage(f"Copied {A.fmt_time(b - a)}", 3000)
        return True

    def paste(self) -> None:
        tr = self.current_track()
        if self.clipboard is None or tr is None:
            return
        c = self.session.insert_audio(tr, self.playhead, self.clipboard)
        self.sel_clip = c.id
        self.sel = (c.start, c.end)
        self.sel_tracks = {self.session.tracks.index(tr)}
        self.changed("Paste")

    def delete(self) -> None:
        if not self.sel:
            if self.sel_clip:
                self.delete_clip()
            return
        a, b, tracks = self.target()
        for tr in tracks:
            self.session.delete_range(tr, a, b, ripple=True)
        self.sel = None
        self.set_playhead(a)
        self.changed("Delete")

    def delete_clip(self) -> None:
        sc = self.selected_clip()
        if sc:
            sc[0].clips.remove(sc[1])
            self.sel_clip = None
            self.changed("Delete clip")

    def split(self) -> None:
        a, b, tracks = self.target()
        tracks = tracks or ([self.current_track()] if self.current_track() else [])
        done = 0
        for tr in tracks:
            for c in list(tr.clips):
                if self.session.split(c, self.playhead):
                    done += 1
        if done:
            self.changed("Split")

    def duplicate_clip(self) -> None:
        sc = self.selected_clip()
        if not sc:
            return
        tr, c = sc
        import dataclasses
        n = dataclasses.replace(c, id=A._id())
        n.start = c.end
        self.session.insert_gap(tr, c.end, c.length)
        tr.clips.append(n)
        tr.clips.sort(key=lambda k: k.start)
        self.sel_clip = n.id
        self.changed("Duplicate")

    def insert_silence(self) -> None:
        tr = self.current_track()
        if not tr:
            return
        secs, ok = QInputDialog.getDouble(self, APP, "Seconds of silence to insert at the playhead:", 1.0, 0.01, 3600, 2)
        if ok:
            self.session.insert_gap(tr, self.playhead, secs)
            self.changed("Insert silence")

    def strip_silence(self) -> None:
        tr = self.current_track()
        if not tr or not tr.clips:
            return
        lvl, ok = QInputDialog.getInt(self, APP, "Remove pauses on this track quieter than (dB) and longer than "
                                                 "0.6 seconds, keeping a short breath:", -45, -80, -10)
        if not ok:
            return
        x = self.session.range_audio(tr, 0.0, self.session.length())
        gaps = A.find_silences(x, lvl, 0.6)
        keep = 0.15
        removed = 0.0
        for a, b in reversed(gaps):
            ta, tb = a / RATE + keep, b / RATE - keep
            if tb - ta > 0.05:
                self.session.delete_range(tr, ta, tb, ripple=True)
                removed += tb - ta
        if removed:
            self.changed("Remove silence")
        self.statusBar().showMessage(f"Removed {A.fmt_time(removed)} of silence" if removed else
                                     "No long silent gaps found.", 5000)

    def clip_gain(self) -> None:
        sc = self.selected_clip()
        if not sc:
            QMessageBox.information(self, APP, "Click a clip first.")
            return
        v, ok = QInputDialog.getDouble(self, APP, "Clip volume (dB):", sc[1].gain_db, -60, 24, 1)
        if ok:
            sc[1].gain_db = v
            self.changed("Clip volume")

    def select_all(self) -> None:
        self.sel = (0.0, self.session.length())
        self.sel_tracks = None
        self.update_status()
        self.lanes.update()
        self.ruler.update()

    def select_none(self) -> None:
        self.sel = None
        self.sel_clip = None
        self.update_status()
        self.lanes.update()
        self.ruler.update()

    def add_marker(self) -> None:
        n = len(self.session.markers) + 1
        self.session.markers.append((self.playhead, str(n)))
        self.session.markers.sort()
        self.changed("Marker")

    # ---------------------------------------------------------------- tracks
    def add_track(self) -> None:
        t = self.session.add_track()
        self.rebuild()
        self.set_current_track(t)
        self.changed("Add track")

    def delete_track(self) -> None:
        tr = self.current_track()
        if not tr:
            return
        if tr.clips and QMessageBox.question(self, APP, f"Delete the track “{tr.name}” and its sound?") != QMessageBox.Yes:
            return
        self.session.tracks.remove(tr)
        self.sel = None
        self.rebuild()
        self.changed("Delete track")

    def move_track(self, d: int) -> None:
        i = self.cur_track
        j = i + d
        t = self.session.tracks
        if 0 <= i < len(t) and 0 <= j < len(t):
            t[i], t[j] = t[j], t[i]
            self.cur_track = j
            self.rebuild()
            self.changed("Move track")

    def bounce(self) -> None:
        if self.session.length() <= 0:
            return
        t = self.session.bounce(None, "Mix")
        for other in self.session.tracks:
            if other is not t:
                other.mute = True
        self.rebuild()
        self.set_current_track(t)
        self.changed("Mix into track")
        self.statusBar().showMessage("Mixed into a new track; the original tracks are muted (unmute them to undo "
                                     "or use Edit > Undo).", 8000)

    # ---------------------------------------------------------------- effects
    def apply(self, name: str, fn) -> bool:
        """fn(x, a, b) on frames of each touched clip, for the current selection."""
        t = self.need_target()
        if not t:
            return False
        a, b, tracks = t
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            n = sum(self.session.apply_effect(tr, a, b, fn) for tr in tracks)
        except A.AudioError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP, str(e))
            return False
        QApplication.restoreOverrideCursor()
        if n:
            self.changed(name)
            self.statusBar().showMessage(f"{name} applied", 3000)
        else:
            self.statusBar().showMessage("There's no sound in the selection.", 4000)
        return bool(n)

    def quick(self, name: str, fn) -> None:
        self.apply(name, fn)

    def dialog(self, title, params, fn, curve=None, note="", presets=None) -> None:
        if not self.need_target():
            return
        dlg = EffectDialog(self, title, params, fn, curve, note, presets)
        if dlg.exec():
            vals = dlg.values()
            self.apply(title.rstrip("…"), lambda x, a, b: fn(x, a, b, vals))

    def fx_amplify(self) -> None:
        self.dialog("Amplify", [("db", "Change by", -48, 48, 3.0, " dB", 1)],
                    lambda x, a, b, v: A.gain(x, v["db"], a, b))

    def fx_normalize(self) -> None:
        self.dialog("Normalise", [("db", "Loudest peak at", -30, 0, -1.0, " dB", 1)],
                    lambda x, a, b, v: A.normalize(x, v["db"], a, b),
                    note="Makes the loudest moment reach this level.")

    def fx_loudness(self) -> None:
        self.dialog("Even out loudness", [("db", "Average level", -30, -8, -19.0, " dB", 1)],
                    lambda x, a, b, v: A.match_loudness(x, v["db"], a, b),
                    note="Sets the average level and keeps peaks under -1 dB. About -19 for speech, -14 for music.")

    def fx_eq(self) -> None:
        names = ["Bass (80 Hz)", "Low mids (250 Hz)", "Mids (1 kHz)", "Presence (3.5 kHz)", "Air (10 kHz)"]
        params = [(f"g{i}", n, -18, 18, 0.0, " dB", 1) for i, n in enumerate(names)]
        params += [("lo", "Low cut below", 0, 1000, 0, " Hz", 0), ("hi", "High cut above", 0, 20000, 0, " Hz", 0),
                   ("preset", "Preset", ["Custom", "Flat", "Clearer voice", "Warmer", "Less boomy",
                                         "Phone call", "Brighter music"], None, "Custom", "", 0)]

        table = {"Clearer voice": ([-2, -2, 0, 4, 2], 80, 0), "Warmer": ([3, 1, 0, -1, -2], 0, 0),
                 "Less boomy": ([-4, -3, 0, 0, 0], 60, 0), "Phone call": ([0, 0, 4, 0, 0], 300, 3400),
                 "Brighter music": ([0, -1, 0, 2, 4], 0, 0), "Flat": ([0, 0, 0, 0, 0], 0, 0)}
        presets = {k: {**{f"g{i}": g for i, g in enumerate(gs)}, "lo": lo, "hi": hi} for k, (gs, lo, hi) in table.items()}

        def gains(v):
            return [v[f"g{i}"] for i in range(5)], v["lo"], v["hi"]

        def curve(v):
            g, lo, hi = gains(v)
            f = np.geomspace(20, 20000, 300)
            return f, A.eq_response(A.eq_sos(g, lo, hi), f)

        self.dialog("Equaliser", params, lambda x, a, b, v: A.equalize(x, *gains(v), a=a, b=b), curve,
                    "Pick a preset or set each band. Turn things down rather than up where you can.", presets)

    def fx_pass(self) -> None:
        def run(x, a, b, v):
            if v["lo"]:
                x = A.filter_pass(x, "highpass", v["lo"], a, b)
            if v["hi"]:
                x = A.filter_pass(x, "lowpass", v["hi"], a, b)
            return x

        def curve(v):
            f = np.geomspace(20, 20000, 300)
            secs = []
            if v["lo"]:
                secs += [A._biquad("highpass", v["lo"])] * 2
            if v["hi"]:
                secs += [A._biquad("lowpass", v["hi"])] * 2
            return f, A.eq_response(np.array(secs) if secs else np.empty((0, 6)), f)

        self.dialog("Low cut / high cut", [("lo", "Remove below", 0, 2000, 80, " Hz", 0),
                                           ("hi", "Remove above", 0, 20000, 0, " Hz", 0)], run, curve,
                    note="Low cut removes rumble and hum; high cut removes hiss. 0 turns one off.")

    def fx_comp(self) -> None:
        self.dialog("Compressor", [("t", "Threshold", -60, 0, -20, " dB", 1), ("r", "Ratio", 1, 20, 4, " : 1", 1),
                                   ("at", "Attack", 0.1, 200, 10, " ms", 1), ("rel", "Release", 5, 2000, 150, " ms", 0),
                                   ("mk", "Make-up gain", 0, 30, 6, " dB", 1)],
                    lambda x, a, b, v: A.compress(x, v["t"], v["r"], v["at"], v["rel"], v["mk"], a, b),
                    note="Turns loud parts down so quiet and loud parts are closer, then make-up gain lifts it all.")

    def fx_gate(self) -> None:
        self.dialog("Noise gate", [("t", "Open above", -90, 0, -45, " dB", 1),
                                   ("fl", "Turn down by", 6, 90, 40, " dB", 0),
                                   ("rel", "Release", 10, 1000, 100, " ms", 0)],
                    lambda x, a, b, v: A.gate(x, v["t"], 2.0, v["rel"], -v["fl"], a, b),
                    note="Quietens everything below the threshold, such as room noise between words.")

    def fx_learn_noise(self) -> None:
        t = self.need_target()
        if not t:
            return
        a, b, tracks = t
        try:
            self.noise_prof = A.noise_profile(self.session.range_audio(tracks[0], a, b))
        except A.AudioError as e:
            QMessageBox.information(self, APP, str(e))
            return
        self.statusBar().showMessage("Noise learned. Now select what to clean and use Effects > Reduce noise.", 8000)

    def fx_noise(self) -> None:
        if self.noise_prof is None:
            QMessageBox.information(self, APP, "First select a moment of just background noise (no voice or music) "
                                               "and choose Effects > Learn noise from selection.")
            return
        prof = self.noise_prof
        self.dialog("Reduce noise", [("amt", "Reduce by", 3, 40, 14, " dB", 0),
                                     ("sens", "Sensitivity", 0.5, 4, 1.5, "", 1)],
                    lambda x, a, b, v: A.reduce_noise(x, prof, v["amt"], v["sens"], a, b),
                    note="Higher sensitivity removes more noise but can make voices sound watery.")

    def fx_echo(self) -> None:
        self.dialog("Echo", [("d", "Delay", 20, 2000, 320, " ms", 0), ("fb", "Repeats (feedback)", 0, 0.9, 0.4, "", 2),
                             ("mix", "Mix", 0, 1, 0.35, "", 2)],
                    lambda x, a, b, v: A.echo(x, v["d"], v["fb"], v["mix"], a, b))

    def fx_reverb(self) -> None:
        self.dialog("Reverb", [("room", "Room size", 0, 1, 0.45, "", 2), ("mix", "Mix", 0, 1, 0.25, "", 2)],
                    lambda x, a, b, v: A.reverb(x, v["room"], v["mix"], a, b))

    def fx_pitch(self) -> None:
        def run(x, a, b, v):
            out = x.copy()
            out[a:b] = A.change_pitch(x[a:b], v["st"])
            return out
        self.dialog("Change pitch", [("st", "Semitones", -12, 12, 2, "", 1)], run,
                    note="Higher or lower without changing the length.")

    def fx_tempo(self) -> None:
        sc = self.selected_clip()
        if not sc:
            QMessageBox.information(self, APP, "Click a clip first; its whole length changes.")
            return
        pct, ok = QInputDialog.getDouble(self, APP, "Speed (%), pitch stays the same:", 110, 25, 400, 0)
        if not ok:
            return
        tr, c = sc
        old_end = c.end
        try:
            self.session.replace_clip_audio(c, lambda x: A.change_tempo(x, pct / 100))
        except A.AudioError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        shift = c.end - old_end
        for o in tr.clips:
            if o is not c and o.start >= old_end - 1e-6:
                o.start += shift
        self.changed("Change speed")

    def analysis(self) -> None:
        a, b, tracks = self.target()
        if not tracks:
            a, b, tracks = 0.0, self.session.length(), self.session.audible()
        if b <= a or not tracks:
            return
        x = self.session.mixdown(a, min(b, a + 120), tracks)
        f, v = A.spectrum(x)
        dlg = QDialog(self)
        dlg.setWindowTitle("Frequency analysis")
        lay = QVBoxLayout(dlg)
        plot = FreqPlot(-100, 0, 240)
        plot.set_curve(f, v)
        lay.addWidget(plot)
        lay.addWidget(QLabel(f"Peak {A.peak_db(x):.1f} dB · average (RMS) {A.rms_db(x):.1f} dB · "
                             f"{A.fmt_time(len(x) / RATE)} analysed"))
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.resize(640, 340)
        dlg.exec()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        QTimer.singleShot(0, lambda: self.scroll_to(self.t0))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP)
    app.setDesktopFileName("future-sound")
    _look.apply(app, ACCENT, dark=True)
    f = QFont(app.font())
    app.setFont(f)
    w = SoundWindow(argv[1] if len(argv) > 1 else None)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
