"""Audio engines. mpv (libmpv) is used when it is installed: it plays almost anything, and gives the equaliser
and even-volume filters. Qt Multimedia is the fallback, without the sound filters."""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, QUrl, Signal

# 10-band equaliser, ISO centre frequencies (Hz)
BANDS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
PRESETS: dict[str, list[float]] = {
    "Flat": [0] * 10,
    "Bass boost": [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
    "Treble boost": [0, 0, 0, 0, 0, 1, 2, 4, 5, 6],
    "Vocal": [-2, -2, -1, 1, 3, 4, 3, 1, 0, -1],
    "Rock": [4, 3, 2, 0, -1, -1, 1, 2, 3, 4],
    "Pop": [-1, 1, 3, 4, 3, 0, -1, -1, 0, 1],
    "Dance": [5, 4, 2, 0, 0, -1, 0, 2, 3, 3],
    "Classical": [3, 2, 1, 0, 0, 0, -1, -1, 2, 3],
    "Jazz": [2, 2, 1, 2, -1, -1, 0, 1, 2, 3],
    "Small speakers": [-4, -2, 2, 3, 2, 1, 2, 3, 2, 0],
}
EVEN_VOLUME = "dynaudnorm=f=500:g=31:p=0.9:m=8"


def filter_chain(gains: list[float], even: bool) -> str:
    """The mpv audio filter string for these equaliser gains (dB) and the even-volume setting."""
    parts = [f"equalizer=f={f}:t=o:w=1:g={g:g}" for f, g in zip(BANDS, gains) if abs(g) >= 0.1]
    if even:
        parts.append(EVEN_VOLUME)
    if not parts:
        return ""
    # a soft limiter stops boosted bands from clipping
    if any(g > 0 for g in gains):
        parts.append("alimiter=limit=0.95:level=disabled")
    return "lavfi=[" + ",".join(parts) + "]"


class Engine(QObject):
    position = Signal(float)          # seconds
    ended = Signal()                  # reached the end by itself
    failed = Signal(str)
    playing = Signal(bool)
    has_filters = False

    def load(self, url: str, headers: dict | None = None, start: bool = True) -> None: ...
    def play(self) -> None: ...
    def pause(self) -> None: ...
    def stop(self) -> None: ...
    def seek(self, sec: float) -> None: ...
    def time(self) -> float: return 0.0
    def duration(self) -> float: return 0.0
    def is_playing(self) -> bool: return False
    def set_volume(self, v: float) -> None: ...
    def set_filters(self, af: str) -> None: ...
    def close(self) -> None: ...


class MpvEngine(Engine):
    has_filters = True
    _ended = Signal()
    _failed = Signal(str)

    def __init__(self, parent=None, ao: str | None = None) -> None:
        super().__init__(parent)
        import mpv
        opts = dict(vid="no", ytdl=False, audio_display="no", input_default_bindings=False, input_vo_keyboard=False,
                    cache="yes", demuxer_max_bytes="50MiB", audio_client_name="future-music",
                    network_timeout=20, keep_open="no", idle="yes")
        if ao:
            opts["ao"] = ao
        self.mpv = mpv.MPV(**opts)
        self.vol = 1.0
        self._was = False
        self._ended.connect(self.ended)
        self._failed.connect(self.failed)

        @self.mpv.event_callback("end-file")
        def _end(event):              # runs on mpv's own thread: hand over through a queued signal
            data = getattr(event, "data", None)
            reason = getattr(data, "reason", None)
            err = getattr(data, "error", 0)
            if reason == 0:           # EOF
                self._ended.emit()
            elif reason == 4:         # ERROR
                self._failed.emit(f"mpv error {err}")
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self) -> None:
        try:
            t = self.mpv.time_pos
            paused = self.mpv.pause
            idle = self.mpv.idle_active
        except Exception:
            return
        now = bool(not paused and not idle and t is not None)
        if now != self._was:
            self._was = now
            self.playing.emit(now)
        if t is not None:
            self.position.emit(float(t))

    def load(self, url, headers=None, start=True):
        hdr = [f"{k}: {v}" for k, v in (headers or {}).items() if k.lower() in ("user-agent", "referer", "cookie")]
        self.mpv["http-header-fields"] = hdr
        self.mpv.pause = not start
        self.mpv.play(url)

    def play(self):
        self.mpv.pause = False

    def pause(self):
        self.mpv.pause = True

    def stop(self):
        try:
            self.mpv.command("stop")
        except Exception:
            pass

    def seek(self, sec):
        try:
            self.mpv.seek(max(0.0, sec), "absolute")
        except Exception:
            pass

    def time(self):
        try:
            return float(self.mpv.time_pos or 0)
        except Exception:
            return 0.0

    def duration(self):
        try:
            return float(self.mpv.duration or 0)
        except Exception:
            return 0.0

    def is_playing(self):
        return self._was

    def set_volume(self, v):
        self.vol = max(0.0, min(1.0, v))
        try:
            self.mpv.volume = round(self.vol * 100, 1)
        except Exception:
            pass

    def set_filters(self, af):
        try:
            self.mpv.af = af or ""
        except Exception:
            self.mpv.af = ""

    def close(self):
        self.timer.stop()
        try:
            self.mpv.terminate()
        except Exception:
            pass


class QtEngine(Engine):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        self.Q = QMediaPlayer
        self.out = QAudioOutput(self)
        self.mp = QMediaPlayer(self)
        self.mp.setAudioOutput(self.out)
        self.mp.positionChanged.connect(lambda ms: self.position.emit(ms / 1000))
        self.mp.playbackStateChanged.connect(lambda s: self.playing.emit(s == QMediaPlayer.PlayingState))
        self.mp.mediaStatusChanged.connect(lambda s: s == QMediaPlayer.EndOfMedia and self.ended.emit())
        self.mp.errorOccurred.connect(lambda e, text: e != QMediaPlayer.NoError and self.failed.emit(text or "error"))

    def load(self, url, headers=None, start=True):
        self.mp.setSource(QUrl(url) if "://" in url else QUrl.fromLocalFile(url))
        if start:
            self.mp.play()

    def play(self):
        self.mp.play()

    def pause(self):
        self.mp.pause()

    def stop(self):
        self.mp.stop()

    def seek(self, sec):
        if self.mp.isSeekable():
            self.mp.setPosition(int(sec * 1000))

    def time(self):
        return self.mp.position() / 1000

    def duration(self):
        return max(0.0, self.mp.duration() / 1000)

    def is_playing(self):
        return self.mp.playbackState() == self.Q.PlayingState

    def set_volume(self, v):
        self.out.setVolume(max(0.0, min(1.0, v)))

    def close(self):
        self.mp.stop()


def make_engine(parent=None, ao: str | None = None) -> Engine:
    try:
        return MpvEngine(parent, ao)
    except Exception:          # libmpv not installed: still plays, without the sound filters
        return QtEngine(parent)
