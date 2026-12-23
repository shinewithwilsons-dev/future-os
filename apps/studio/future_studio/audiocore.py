"""Future Sound engine: audio as float32 numpy arrays (frames x 2), effects, and the multitrack session.

Decoding and encoding go through ffmpeg (already in the Future Studio package list), so every format ffmpeg reads
can be opened. Edits never change a source array in place: each effect returns a new array, which keeps undo cheap
(the session's snapshots share the unchanged arrays).
"""
from __future__ import annotations

import copy
import io
import json
import shutil
import subprocess
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

RATE = 48000
MIME = "application/x-future-mysound"
BLOCK = 256                  # samples per peak block for drawing
EXPORT_FORMATS = {           # suffix: (label, ffmpeg codec args)
    ".wav": ("WAV (lossless)", ["-c:a", "pcm_s16le"]),
    ".flac": ("FLAC (lossless, smaller)", ["-c:a", "flac"]),
    ".mp3": ("MP3", ["-c:a", "libmp3lame", "-q:a", "2"]),
    ".ogg": ("Ogg Vorbis", ["-c:a", "libvorbis", "-q:a", "6"]),
    ".opus": ("Opus", ["-c:a", "libopus", "-b:a", "160k"]),
    ".m4a": ("AAC (M4A)", ["-c:a", "aac", "-b:a", "256k"]),
}
OPEN_FILTER = "Audio (*.wav *.flac *.mp3 *.ogg *.opus *.m4a *.aac *.wma *.aif *.aiff *.mp4 *.mkv *.webm *.mov)"


class AudioError(Exception):
    pass


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise AudioError("ffmpeg is missing, so sound files can't be opened or saved.")
    return exe


# ---------------------------------------------------------------- files
def decode(path: str | Path, rate: int = RATE) -> np.ndarray:
    """Any audio (or the sound of a video) as float32 stereo frames."""
    r = subprocess.run([_ffmpeg(), "-v", "error", "-nostdin", "-i", str(path), "-vn", "-f", "f32le", "-ac", "2",
                        "-ar", str(rate), "-"], capture_output=True)
    if r.returncode != 0:
        msg = r.stderr.decode(errors="replace").strip().splitlines()
        raise AudioError(f"Couldn't open {Path(path).name}: {msg[-1] if msg else 'unknown error'}")
    data = np.frombuffer(r.stdout, dtype=np.float32)
    if data.size == 0:
        raise AudioError(f"{Path(path).name} has no sound in it.")
    return data[: data.size // 2 * 2].reshape(-1, 2).copy()


def encode(data: np.ndarray, path: str | Path, rate: int = RATE, extra: list[str] | None = None) -> Path:
    """Write frames to any format in EXPORT_FORMATS (picked by the file's suffix). Writes to a temp file first."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in EXPORT_FORMATS:
        raise AudioError(f"Can't save {suffix or 'files without a type'}; use one of "
                         + ", ".join(EXPORT_FORMATS) + ".")
    args = extra if extra is not None else EXPORT_FORMATS[suffix][1]
    tmp = path.with_name(path.stem + ".part" + suffix)
    pcm = np.ascontiguousarray(np.clip(stereo(data), -1, 1), dtype=np.float32).tobytes()
    r = subprocess.run([_ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "f32le", "-ac", "2", "-ar", str(rate),
                        "-i", "-", *args, str(tmp)], input=pcm, capture_output=True)
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        msg = r.stderr.decode(errors="replace").strip().splitlines()
        raise AudioError(f"Couldn't save {path.name}: {msg[-1] if msg else 'unknown error'}")
    tmp.replace(path)
    return path


def ffmpeg_filter(data: np.ndarray, flt: str, rate: int = RATE) -> np.ndarray:
    """Run an ffmpeg audio filter (e.g. atempo) over frames."""
    pcm = np.ascontiguousarray(stereo(data), dtype=np.float32).tobytes()
    r = subprocess.run([_ffmpeg(), "-v", "error", "-nostdin", "-f", "f32le", "-ac", "2", "-ar", str(rate), "-i", "-",
                        "-af", flt, "-f", "f32le", "-ac", "2", "-ar", str(rate), "-"], input=pcm, capture_output=True)
    if r.returncode != 0:
        raise AudioError(r.stderr.decode(errors="replace").strip() or "The effect failed.")
    out = np.frombuffer(r.stdout, dtype=np.float32)
    return out[: out.size // 2 * 2].reshape(-1, 2).copy()


def stereo(data: np.ndarray) -> np.ndarray:
    data = np.asarray(data, dtype=np.float32)
    if data.ndim == 1:
        return np.stack([data, data], axis=1)
    if data.shape[1] == 1:
        return np.repeat(data, 2, axis=1)
    return data[:, :2]


def silence_of(seconds: float, rate: int = RATE) -> np.ndarray:
    return np.zeros((max(0, round(seconds * rate)), 2), dtype=np.float32)


def tone(seconds: float, hz: float = 440.0, level: float = 0.5, rate: int = RATE) -> np.ndarray:
    t = np.arange(round(seconds * rate), dtype=np.float32) / rate
    return stereo((np.sin(2 * np.pi * hz * t) * level).astype(np.float32))


def fmt_time(sec: float, precise: bool = True) -> str:
    sec = max(0.0, sec)
    m, s = divmod(sec, 60)
    h, m = divmod(int(m), 60)
    core = f"{h}:{m:02d}:{s:06.3f}" if h else f"{m}:{s:06.3f}"
    return core if precise else core.split(".")[0]


# ---------------------------------------------------------------- measuring
def peaks(data: np.ndarray, block: int = BLOCK) -> tuple[np.ndarray, np.ndarray]:
    """Per-block min and max of the mono mix, for drawing waveforms quickly at any zoom."""
    mono = data.mean(axis=1) if data.ndim == 2 else data
    n = -(-len(mono) // block) * block
    padded = np.zeros(n, dtype=np.float32)
    padded[: len(mono)] = mono
    b = padded.reshape(-1, block)
    return b.min(axis=1), b.max(axis=1)


def db(x: float) -> float:
    return 20 * np.log10(max(float(x), 1e-9))


def from_db(d: float) -> float:
    return float(10 ** (d / 20))


def peak_db(data: np.ndarray) -> float:
    return db(np.abs(data).max()) if data.size else -180.0


def rms_db(data: np.ndarray) -> float:
    return db(np.sqrt(np.mean(np.square(data, dtype=np.float64)))) if data.size else -180.0


def spectrum(data: np.ndarray, rate: int = RATE, size: int = 4096) -> tuple[np.ndarray, np.ndarray]:
    """Frequencies and levels (dB) averaged over the whole piece, for the frequency view."""
    mono = data.mean(axis=1) if data.ndim == 2 else data
    if len(mono) < size:
        mono = np.pad(mono, (0, size - len(mono)))
    hops = range(0, len(mono) - size + 1, max(size // 2, (len(mono) - size) // 64 or 1))
    win = np.hanning(size)
    acc = np.zeros(size // 2 + 1)
    for i in hops:
        acc += np.abs(np.fft.rfft(mono[i:i + size] * win))
    acc /= max(1, len(hops))
    return np.fft.rfftfreq(size, 1 / rate), 20 * np.log10(acc / (size / 4) + 1e-9)


def find_silences(data: np.ndarray, threshold_db: float = -45, min_len: float = 0.5,
                  rate: int = RATE) -> list[tuple[int, int]]:
    """Ranges (in frames) quieter than threshold for at least min_len seconds."""
    win = max(1, rate // 100)
    lev = np.abs(data).max(axis=1)
    n = len(lev) // win
    if n == 0:
        return []
    blocks = lev[: n * win].reshape(n, win).max(axis=1)
    quiet = blocks < from_db(threshold_db)
    out, start = [], None
    for i, q in enumerate(np.append(quiet, False)):
        if q and start is None:
            start = i
        elif not q and start is not None:
            if (i - start) * win >= min_len * rate:
                out.append((start * win, i * win))
            start = None
    return out


# ---------------------------------------------------------------- edits (each returns a new array)
def cut(data: np.ndarray, a: int, b: int) -> tuple[np.ndarray, np.ndarray]:
    return np.concatenate([data[:a], data[b:]]), data[a:b].copy()


def insert(data: np.ndarray, pos: int, piece: np.ndarray) -> np.ndarray:
    return np.concatenate([data[:pos], stereo(piece), data[pos:]])


def _region(data: np.ndarray, a: int | None, b: int | None, fn) -> np.ndarray:
    a = 0 if a is None else max(0, a)
    b = len(data) if b is None else min(len(data), b)
    out = data.copy()
    if b > a:
        out[a:b] = fn(data[a:b].copy()).astype(np.float32)[: b - a]
    return out


def silence(data, a=None, b=None):
    return _region(data, a, b, lambda x: np.zeros_like(x))


def gain(data, gain_db, a=None, b=None):
    return _region(data, a, b, lambda x: x * from_db(gain_db))


def normalize(data, target_db=-1.0, a=None, b=None):
    def f(x):
        p = np.abs(x).max()
        return x * (from_db(target_db) / p) if p > 0 else x
    return _region(data, a, b, f)


def match_loudness(data, target_db=-18.0, a=None, b=None, ceiling_db=-1.0):
    """Bring the average level (RMS) to target, then keep peaks under the ceiling with a soft limiter."""
    def f(x):
        r = rms_db(x)
        if r < -120:
            return x
        return limit(x * from_db(target_db - r), ceiling_db)
    return _region(data, a, b, f)


def fade(data, kind="in", a=None, b=None, shape="smooth"):
    def f(x):
        n = len(x)
        t = np.linspace(0, 1, n, dtype=np.float32)
        curve = {"linear": t, "smooth": (1 - np.cos(np.pi * t)) / 2, "fast": np.sqrt(t), "slow": t * t}[shape]
        if kind == "out":
            curve = curve[::-1]
        return x * curve[:, None]
    return _region(data, a, b, f)


def reverse(data, a=None, b=None):
    return _region(data, a, b, lambda x: x[::-1])


def invert(data, a=None, b=None):
    return _region(data, a, b, lambda x: -x)


def swap_channels(data, a=None, b=None):
    return _region(data, a, b, lambda x: x[:, ::-1])


def to_mono(data, a=None, b=None):
    return _region(data, a, b, lambda x: np.repeat(x.mean(axis=1, keepdims=True), 2, axis=1))


def limit(data: np.ndarray, ceiling_db: float = -1.0) -> np.ndarray:
    """Soft limiter: tanh curve above 3 dB below the ceiling, so peaks never pass it."""
    c = from_db(ceiling_db)
    knee = c * from_db(-3)
    x = data.astype(np.float32)
    mag = np.abs(x)
    over = mag > knee
    out = x.copy()
    out[over] = np.sign(x[over]) * (knee + (c - knee) * np.tanh((mag[over] - knee) / (c - knee)))
    return out


def _sos():
    from scipy import signal
    return signal


def _biquad(kind: str, hz: float, gain_db: float = 0.0, q: float = 0.707, rate: int = RATE) -> np.ndarray:
    """RBJ cookbook biquad as one second-order section."""
    hz = min(max(hz, 10.0), rate * 0.45)
    A = 10 ** (gain_db / 40)
    w = 2 * np.pi * hz / rate
    cw, sw = np.cos(w), np.sin(w)
    alpha = sw / (2 * q)
    if kind == "lowpass":
        b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "highpass":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "peak":
        b = [1 + alpha * A, -2 * cw, 1 - alpha * A]
        a = [1 + alpha / A, -2 * cw, 1 - alpha / A]
    elif kind == "lowshelf":
        s = 2 * np.sqrt(A) * alpha
        b = [A * ((A + 1) - (A - 1) * cw + s), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - s)]
        a = [(A + 1) + (A - 1) * cw + s, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - s]
    elif kind == "highshelf":
        s = 2 * np.sqrt(A) * alpha
        b = [A * ((A + 1) + (A - 1) * cw + s), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - s)]
        a = [(A + 1) - (A - 1) * cw + s, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - s]
    else:
        raise AudioError(f"Unknown filter {kind}")
    return np.array([b[0] / a[0], b[1] / a[0], b[2] / a[0], 1.0, a[1] / a[0], a[2] / a[0]])


EQ_BANDS = [("lowshelf", 80), ("peak", 250), ("peak", 1000), ("peak", 3500), ("highshelf", 10000)]


def eq_sos(gains: list[float], low_cut: float = 0, high_cut: float = 0, rate: int = RATE) -> np.ndarray:
    secs = [_biquad(k, hz, g, 1.0 if k == "peak" else 0.707, rate) for (k, hz), g in zip(EQ_BANDS, gains) if g]
    if low_cut:
        secs.append(_biquad("highpass", low_cut, rate=rate))
    if high_cut:
        secs.append(_biquad("lowpass", high_cut, rate=rate))
    return np.array(secs) if secs else np.empty((0, 6))


def eq_response(sos: np.ndarray, freqs: np.ndarray, rate: int = RATE) -> np.ndarray:
    if len(sos) == 0:
        return np.zeros_like(freqs, dtype=float)
    w, h = _sos().sosfreqz(sos, worN=freqs, fs=rate)
    return 20 * np.log10(np.abs(h) + 1e-12)


def equalize(data, gains, low_cut=0.0, high_cut=0.0, a=None, b=None, rate=RATE):
    sos = eq_sos(gains, low_cut, high_cut, rate)
    if len(sos) == 0:
        return data.copy()
    return _region(data, a, b, lambda x: _sos().sosfilt(sos, x, axis=0))


def filter_pass(data, kind="highpass", hz=80.0, a=None, b=None, rate=RATE):
    sos = np.array([_biquad(kind, hz, rate=rate)] * 2)    # 24 dB/octave
    return _region(data, a, b, lambda x: _sos().sosfilt(sos, x, axis=0))


def _envelope(x: np.ndarray, attack_ms: float, release_ms: float, rate: int) -> np.ndarray:
    """Peak envelope with separate attack and release (vectorised in blocks of 1 ms, then smoothed)."""
    lev = np.abs(x).max(axis=1)
    blk = max(1, rate // 1000)
    n = -(-len(lev) // blk)
    pad = np.zeros(n * blk, dtype=np.float32)
    pad[: len(lev)] = lev
    b = pad.reshape(n, blk).max(axis=1)
    ga = np.exp(-1.0 / max(attack_ms, 0.1))
    gr = np.exp(-1.0 / max(release_ms, 1.0))
    env = np.empty_like(b)
    e = 0.0
    for i, v in enumerate(b):        # one step per millisecond: 60 s of sound is 60,000 steps
        e = ga * e + (1 - ga) * v if v > e else gr * e + (1 - gr) * v
        env[i] = e
    return np.repeat(env, blk)[: len(lev)]


def compress(data, threshold_db=-18.0, ratio=4.0, attack_ms=10.0, release_ms=120.0, makeup_db=0.0,
             a=None, b=None, rate=RATE):
    def f(x):
        env = _envelope(x, attack_ms, release_ms, rate)
        lev = 20 * np.log10(np.maximum(env, 1e-9))
        over = np.maximum(lev - threshold_db, 0)
        g = 10 ** ((-over * (1 - 1 / max(ratio, 1.0)) + makeup_db) / 20)
        return x * g[:, None]
    return _region(data, a, b, f)


def gate(data, threshold_db=-50.0, attack_ms=2.0, release_ms=80.0, floor_db=-80.0, a=None, b=None, rate=RATE):
    def f(x):
        env = _envelope(x, attack_ms, release_ms, rate)
        open_ = (env > from_db(threshold_db)).astype(np.float32)
        k = max(1, int(rate * 0.005))
        smooth = np.convolve(open_, np.ones(k) / k, mode="same")
        g = smooth + (1 - smooth) * from_db(floor_db)
        return x * g[:, None]
    return _region(data, a, b, f)


def noise_profile(sample: np.ndarray, size: int = 2048, rate: int = RATE) -> np.ndarray:
    """Average spectrum of a stretch of background noise (pick a part with no speech or music)."""
    if len(sample) < size:
        raise AudioError("Pick at least a twentieth of a second of noise first.")
    _, _, z = _sos().stft(sample.mean(axis=1), fs=rate, nperseg=size)
    return np.abs(z).mean(axis=1)


def reduce_noise(data, profile: np.ndarray, amount_db=12.0, sensitivity=1.5, a=None, b=None, rate=RATE):
    """Spectral gating: frequency bins near the noise level are turned down by amount_db."""
    size = (len(profile) - 1) * 2
    sig = _sos()

    def f(x):
        out = np.empty_like(x)
        floor = from_db(-amount_db)
        for ch in range(2):
            _, _, z = sig.stft(x[:, ch], fs=rate, nperseg=size)
            mag = np.abs(z)
            mask = np.clip((mag - profile[:, None] * sensitivity) / (mag + 1e-12), 0, 1)
            # smooth the mask over time so it doesn't warble
            mask = sig.lfilter([0.3], [1, -0.7], mask, axis=1)
            mask = floor + (1 - floor) * np.clip(mask * 1.4, 0, 1)
            _, y = sig.istft(z * mask, fs=rate, nperseg=size)
            out[:, ch] = y[: len(x)] if len(y) >= len(x) else np.pad(y, (0, len(x) - len(y)))
        return out
    return _region(data, a, b, f)


def echo(data, delay_ms=300.0, feedback=0.4, mix=0.35, a=None, b=None, rate=RATE):
    def f(x):
        d = max(1, int(rate * delay_ms / 1000))
        wet = np.zeros_like(x)
        tap, g = x.copy(), feedback
        shift = d
        while g > 0.01 and shift < len(x):
            wet[shift:] += tap[: len(x) - shift] * g
            shift += d
            g *= feedback
        return x * (1 - mix * 0.5) + wet * mix
    return _region(data, a, b, f)


def reverb(data, room=0.5, mix=0.25, a=None, b=None, rate=RATE, seed=7):
    """Convolution with a made-up room (decaying filtered noise): room 0 = small room, 1 = hall."""
    def f(x):
        secs = 0.3 + room * 2.7
        n = int(rate * secs)
        rng = np.random.default_rng(seed)
        t = np.arange(n) / rate
        decay = np.exp(-6.9 * t / secs)
        ir = rng.standard_normal((n, 2)) * decay[:, None]
        ir = _sos().sosfilt(np.array([_biquad("lowpass", 9000 - room * 5000, rate=rate)]), ir, axis=0)
        ir[: int(rate * 0.012)] *= np.linspace(0, 1, int(rate * 0.012))[:, None]
        ir /= np.sqrt(np.sum(ir ** 2, axis=0, keepdims=True)) + 1e-9
        wet = np.stack([_sos().fftconvolve(x[:, c], ir[:, c])[: len(x)] for c in range(2)], axis=1)
        return x * (1 - mix) + wet * mix * 1.5
    return _region(data, a, b, f)


def change_tempo(data, factor: float, rate=RATE):
    """Faster or slower without changing pitch (whole clip; the length changes)."""
    factor = min(max(factor, 0.25), 4.0)
    chain = []
    while factor > 2.0:
        chain.append("atempo=2.0")
        factor /= 2
    while factor < 0.5:
        chain.append("atempo=0.5")
        factor /= 0.5
    chain.append(f"atempo={factor:.5f}")
    return ffmpeg_filter(data, ",".join(chain), rate)


def change_pitch(data, semitones: float, rate=RATE):
    """Higher or lower without changing the length."""
    r = 2 ** (semitones / 12)
    tempo = 1 / r
    chain = [f"asetrate={rate * r:.3f}", f"aresample={rate}"]
    while tempo > 2.0:
        chain.append("atempo=2.0")
        tempo /= 2
    while tempo < 0.5:
        chain.append("atempo=0.5")
        tempo /= 0.5
    chain.append(f"atempo={tempo:.5f}")
    out = ffmpeg_filter(data, ",".join(chain), rate)
    if len(out) > len(data):
        return out[: len(data)]
    return np.concatenate([out, np.zeros((len(data) - len(out), 2), dtype=np.float32)])


# ---------------------------------------------------------------- multitrack session
def _id() -> str:
    return uuid.uuid4().hex[:10]


@dataclass
class Clip:
    source: str                       # media key
    start: float = 0.0                # seconds on the timeline
    offset: float = 0.0               # seconds into the source
    length: float = 0.0               # seconds
    gain_db: float = 0.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    name: str = ""
    id: str = field(default_factory=_id)

    @property
    def end(self) -> float:
        return self.start + self.length


@dataclass
class Track:
    name: str = "Track"
    volume_db: float = 0.0
    pan: float = 0.0                  # -1 left .. 1 right
    mute: bool = False
    solo: bool = False
    colour: str = "#26a69a"
    clips: list[Clip] = field(default_factory=list)
    id: str = field(default_factory=_id)


TRACK_COLOURS = ["#26a69a", "#5c6bc0", "#ef6c00", "#ab47bc", "#43a047", "#ec407a", "#29b6f6", "#c0ca33"]


class Session:
    def __init__(self, rate: int = RATE) -> None:
        self.rate = rate
        self.tracks: list[Track] = []
        self.media: dict[str, np.ndarray] = {}
        self.media_names: dict[str, str] = {}
        self._peaks: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self.markers: list[tuple[float, str]] = []
        self.title = ""

    # ---- media
    def add_media(self, data: np.ndarray, name: str = "") -> str:
        key = _id()
        self.media[key] = stereo(data)
        self.media_names[key] = name or "Sound"
        return key

    def peaks(self, key: str) -> tuple[np.ndarray, np.ndarray]:
        if key not in self._peaks:
            self._peaks[key] = peaks(self.media[key])
        return self._peaks[key]

    def frames(self, sec: float) -> int:
        return int(round(sec * self.rate))

    # ---- tracks and clips
    def add_track(self, name: str | None = None) -> Track:
        t = Track(name or f"Track {len(self.tracks) + 1}", colour=TRACK_COLOURS[len(self.tracks) % len(TRACK_COLOURS)])
        self.tracks.append(t)
        return t

    def add_clip(self, track: Track, data: np.ndarray, start: float = 0.0, name: str = "") -> Clip:
        key = self.add_media(data, name)
        c = Clip(key, start, 0.0, len(self.media[key]) / self.rate, name=name or "Sound")
        track.clips.append(c)
        track.clips.sort(key=lambda c: c.start)
        return c

    def import_file(self, path: str | Path, track: Track | None = None, start: float | None = None) -> Clip:
        data = decode(path, self.rate)
        if track is None:
            track = self.add_track(Path(path).stem[:40])
        if start is None:
            start = max([c.end for c in track.clips], default=0.0)
        return self.add_clip(track, data, start, Path(path).stem)

    def track_of(self, clip: Clip) -> Track:
        return next(t for t in self.tracks if any(c is clip for c in t.clips))

    def find_clip(self, cid: str) -> tuple[Track, Clip] | None:
        for t in self.tracks:
            for c in t.clips:
                if c.id == cid:
                    return t, c
        return None

    def length(self) -> float:
        return max([c.end for t in self.tracks for c in t.clips], default=0.0)

    def clip_audio(self, c: Clip) -> np.ndarray:
        """The clip's whole sound with its gain and fades applied."""
        return self.clip_part(c, c.start, c.end)[1]

    def split(self, clip: Clip, at: float) -> Clip | None:
        if not (clip.start + 0.001 < at < clip.end - 0.001):
            return None
        t = self.track_of(clip)
        right = Clip(clip.source, at, clip.offset + (at - clip.start), clip.end - at, clip.gain_db, 0.0, clip.fade_out,
                     clip.name)
        clip.length = at - clip.start
        clip.fade_out = 0.0
        t.clips.append(right)
        t.clips.sort(key=lambda c: c.start)
        return right

    def delete_range(self, track: Track, a: float, b: float, ripple: bool = True) -> None:
        """Remove a stretch of time from a track; with ripple the later clips move left to close the gap."""
        for c in list(track.clips):
            if c.end <= a or c.start >= b:
                continue
            if c.start < a < c.end:
                self.split(c, a)
        for c in list(track.clips):
            if c.start < b < c.end:
                self.split(c, b)
        track.clips = [c for c in track.clips if not (c.start >= a - 1e-6 and c.end <= b + 1e-6)]
        if ripple:
            for c in track.clips:
                if c.start >= b - 1e-6:
                    c.start -= (b - a)
        track.clips.sort(key=lambda c: c.start)

    def clip_part(self, c: Clip, a: float, b: float) -> tuple[int, np.ndarray]:
        """The part of a clip between timeline times a and b, with gain and fades: (frame offset from a, frames)."""
        ta, tb = max(a, c.start), min(b, c.end)
        if tb <= ta:
            return 0, np.zeros((0, 2), dtype=np.float32)
        src = self.media[c.source]
        n = self.frames(c.length)
        i0 = self.frames(ta - c.start)                 # frames into the clip
        i1 = min(n, i0 + self.frames(tb - ta))
        s0 = self.frames(c.offset)
        x = src[s0 + i0: s0 + i1].astype(np.float32, copy=True)
        if c.gain_db:
            x *= from_db(c.gain_db)
        idx = np.arange(i0, i0 + len(x))
        fi, fo = self.frames(c.fade_in), self.frames(c.fade_out)
        if fi and i0 < fi:
            k = idx < fi
            x[k] *= ((1 - np.cos(np.pi * idx[k] / fi)) / 2)[:, None]
        if fo and i0 + len(x) > n - fo:
            k = idx >= n - fo
            x[k] *= ((1 - np.cos(np.pi * (n - idx[k]) / fo)) / 2)[:, None]
        return self.frames(ta - a), x

    def range_audio(self, track: Track, a: float, b: float) -> np.ndarray:
        """One track's sound between two times (clip gain/fades applied, track volume not)."""
        out = np.zeros((max(0, self.frames(b - a)), 2), dtype=np.float32)
        for c in track.clips:
            if c.end <= a or c.start >= b:
                continue
            s, x = self.clip_part(c, a, b)
            x = x[: max(0, len(out) - s)]
            out[s: s + len(x)] += x
        return out

    def insert_gap(self, track: Track, at: float, secs: float) -> None:
        for c in list(track.clips):
            if c.start < at < c.end:
                self.split(c, at)
        for c in track.clips:
            if c.start >= at - 1e-6:
                c.start += secs

    def insert_audio(self, track: Track, at: float, data: np.ndarray, name: str = "Pasted") -> Clip:
        """Paste: later clips on the track move right to make room."""
        self.insert_gap(track, at, len(data) / self.rate)
        return self.add_clip(track, data, at, name)

    def apply_effect(self, track: Track, a: float, b: float, fn) -> int:
        """Run fn over the track's sound between a and b. The touched clips get new media; originals stay for undo."""
        touched = 0
        for c in list(track.clips):
            if c.end <= a or c.start >= b:
                continue
            src = self.media[c.source]
            s0 = self.frames(c.offset)
            piece = src[s0: s0 + self.frames(c.length)]
            ra = max(0, self.frames(a - c.start))
            rb = min(len(piece), self.frames(b - c.start))
            new = fn(piece, ra, rb)
            key = self.add_media(new, self.media_names.get(c.source, c.name))
            c.source, c.offset = key, 0.0
            c.length = len(new) / self.rate
            touched += 1
        return touched

    def replace_clip_audio(self, clip: Clip, fn) -> None:
        """Whole-clip effects that change the length (tempo)."""
        src = self.media[clip.source]
        s0 = self.frames(clip.offset)
        new = fn(src[s0: s0 + self.frames(clip.length)])
        clip.source = self.add_media(new, self.media_names.get(clip.source, clip.name))
        clip.offset, clip.length = 0.0, len(new) / self.rate

    def audible(self) -> list[Track]:
        solo = [t for t in self.tracks if t.solo]
        return solo if solo else [t for t in self.tracks if not t.mute]

    def mixdown(self, a: float = 0.0, b: float | None = None, tracks: list[Track] | None = None) -> np.ndarray:
        b = self.length() if b is None else b
        out = np.zeros((max(0, self.frames(b - a)), 2), dtype=np.float32)
        for t in (tracks if tracks is not None else self.audible()):
            x = self.range_audio(t, a, b)
            ang = (t.pan + 1) * np.pi / 4                    # constant-power pan
            g = from_db(t.volume_db) * np.sqrt(2)
            out[:, 0] += x[:, 0] * np.cos(ang) * g
            out[:, 1] += x[:, 1] * np.sin(ang) * g
        return out

    def bounce(self, tracks: list[Track] | None = None, name: str = "Mix") -> Track:
        """Mix tracks down into a new track (for freezing effects or merging takes)."""
        data = self.mixdown(0.0, None, tracks)
        t = self.add_track(name)
        if len(data):
            self.add_clip(t, data, 0.0, name)
        return t

    def unused_media(self) -> list[str]:
        used = {c.source for t in self.tracks for c in t.clips}
        return [k for k in self.media if k not in used]

    # ---- undo
    def snapshot(self) -> dict:
        return {"tracks": copy.deepcopy(self.tracks), "markers": list(self.markers), "media": dict(self.media),
                "names": dict(self.media_names)}

    def restore(self, snap: dict) -> None:
        self.tracks = copy.deepcopy(snap["tracks"])
        self.markers = list(snap["markers"])
        self.media = dict(snap["media"])
        self.media_names = dict(snap["names"])

    # ---- files
    def to_json(self) -> dict:
        return {"format": "mysound", "version": 1, "rate": self.rate, "title": self.title,
                "markers": [list(m) for m in self.markers],
                "media": {k: self.media_names.get(k, "") for k in self.media},
                "tracks": [asdict(t) for t in self.tracks]}

    def save(self, path: str | Path) -> Path:
        """ZIP with mimetype, session.json and every used sound as FLAC (lossless)."""
        path = Path(path)
        used = {c.source for t in self.tracks for c in t.clips}
        tmp = path.with_name(path.name + ".part")
        work = path.with_name(path.name + ".flac-tmp")
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr(zipfile.ZipInfo("mimetype"), MIME, compress_type=zipfile.ZIP_STORED)
                data = self.to_json()
                data["media"] = {k: v for k, v in data["media"].items() if k in used}
                z.writestr("session.json", json.dumps(data, indent=1))
                for k in used:
                    flac = work.with_suffix(".flac")
                    encode(self.media[k], flac, self.rate, ["-c:a", "flac", "-sample_fmt", "s32"])
                    z.write(flac, f"media/{k}.flac", compress_type=zipfile.ZIP_STORED)
                    flac.unlink()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return path

    @classmethod
    def load(cls, path: str | Path) -> "Session":
        path = Path(path)
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise AudioError(f"{path.name} isn't a Future Sound file ({e}).") from e
        with z:
            if z.read("mimetype").decode().strip() != MIME:
                raise AudioError(f"{path.name} isn't a Future Sound file.")
            data = json.loads(z.read("session.json"))
            s = cls(int(data.get("rate", RATE)))
            s.title = data.get("title", "")
            s.markers = [(float(t), str(n)) for t, n in data.get("markers", [])]
            work = path.with_name("." + path.stem + ".load-tmp.flac")
            try:
                for k, name in data.get("media", {}).items():
                    work.write_bytes(z.read(f"media/{k}.flac"))
                    s.media[k] = decode(work, s.rate)
                    s.media_names[k] = name
            finally:
                work.unlink(missing_ok=True)
            for td in data.get("tracks", []):
                clips = [Clip(**cd) for cd in td.pop("clips", [])]
                s.tracks.append(Track(**td, clips=clips))
        for t in s.tracks:
            for c in t.clips:
                if c.source not in s.media:
                    raise AudioError(f"{path.name} is missing a sound ({c.name}).")
        return s


def resample(data: np.ndarray, rate_in: int, rate_out: int = RATE) -> np.ndarray:
    if rate_in == rate_out:
        return stereo(data)
    from math import gcd
    g = gcd(int(rate_in), int(rate_out))
    return stereo(_sos().resample_poly(data, rate_out // g, rate_in // g, axis=0).astype(np.float32))


def to_int16(data: np.ndarray) -> bytes:
    return (np.clip(stereo(data), -1, 1) * 32767).astype("<i2").tobytes()


def from_int16(raw: bytes, channels: int = 2) -> np.ndarray:
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
    x = x[: x.size // channels * channels].reshape(-1, channels)
    return stereo(x)


def wav_bytes(data: np.ndarray, rate: int = RATE) -> bytes:
    """A small WAV in memory (used for the clipboard and quick previews)."""
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(to_int16(data))
    return buf.getvalue()
