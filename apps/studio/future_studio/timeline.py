"""Future Cut project model, media probing and the ffmpeg export engine.

A project (.mycut) is a small JSON file. Media is referenced by path (stored relative to the project when it
sits beside or below it), never copied. Exporting builds one ffmpeg filter graph from the timeline; ffmpeg is
always run with an argument list, never through a shell.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

MIMETYPE = "application/x-future-mycut"
FORMAT = 1
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
AUDIO_EXT = {".mp3", ".wav", ".ogg", ".oga", ".flac", ".m4a", ".aac", ".opus", ".wma"}
VIDEO_TRACKS = ["V1", "V2", "V3"]
AUDIO_TRACKS = ["A1", "A2"]
TRACKS = VIDEO_TRACKS + AUDIO_TRACKS
MAX_PROJECT_BYTES = 5 * 1024 * 1024
PRESETS = {"Full HD 1080p (1920 × 1080)": (1920, 1080), "HD 720p (1280 × 720)": (1280, 720),
           "4K UHD (3840 × 2160)": (3840, 2160), "Vertical / phone (1080 × 1920)": (1080, 1920),
           "Square (1080 × 1080)": (1080, 1080)}
EXPORT_FORMATS = {
    "MP4 (H.264 + AAC)": (".mp4", ["-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p",
                                   "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"], "-crf"),
    "WebM (VP9 + Opus)": (".webm", ["-c:v", "libvpx-vp9", "-b:v", "0", "-row-mt", "1", "-deadline", "good",
                                    "-cpu-used", "4", "-pix_fmt", "yuv420p", "-c:a", "libopus", "-b:a", "160k"], "-crf"),
    "QuickTime MOV (H.264 + AAC)": (".mov", ["-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p",
                                             "-c:a", "aac", "-b:a", "192k"], "-crf"),
}
QUALITY = {"High": 18, "Good": 23, "Small file": 28}


class CutError(Exception):
    pass


def ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise CutError("ffmpeg is not installed")
    return exe


def ffprobe() -> str:
    exe = shutil.which("ffprobe")
    if not exe:
        raise CutError("ffprobe is not installed")
    return exe


# ---------------------------------------------------------------------------
# Media
# ---------------------------------------------------------------------------
@dataclass
class MediaInfo:
    path: str
    kind: str                 # video, image or audio
    duration: float
    width: int = 0
    height: int = 0
    fps: float = 0.0
    has_audio: bool = False


_probe_cache: dict[tuple[str, float], MediaInfo] = {}


def probe(path: str | Path) -> MediaInfo:
    p = Path(path).resolve()
    if not p.is_file():
        raise CutError(f"{p.name} was not found")
    key = (str(p), p.stat().st_mtime)
    if key in _probe_cache:
        return _probe_cache[key]
    ext = p.suffix.lower()
    try:
        out = subprocess.run([ffprobe(), "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
                              "--", str(p)], capture_output=True, text=True, timeout=30)
        data = json.loads(out.stdout or "{}")
    except (subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise CutError(f"Could not read {p.name}: {exc}") from exc
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video" and
              not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v is None and a is None:
        raise CutError(f"{p.name} has no picture or sound that Future Cut can use")
    try:
        dur = float(data.get("format", {}).get("duration") or (v or a).get("duration") or 0)
    except ValueError:
        dur = 0.0
    if ext in IMAGE_EXT or (v is not None and a is None and dur <= 0.05):
        info = MediaInfo(str(p), "image", 5.0, int(v.get("width", 0)), int(v.get("height", 0)))
    elif v is None:
        info = MediaInfo(str(p), "audio", dur, has_audio=True)
    else:
        num, _, den = str(v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1").partition("/")
        try:
            fps = float(num) / float(den or 1)
        except (ValueError, ZeroDivisionError):
            fps = 30.0
        info = MediaInfo(str(p), "video", dur, int(v.get("width", 0)), int(v.get("height", 0)), fps or 30.0,
                         a is not None)
    if info.kind != "image" and info.duration <= 0:
        raise CutError(f"{p.name} has no length")
    _probe_cache[key] = info
    return info


# ---------------------------------------------------------------------------
# Project
# ---------------------------------------------------------------------------
@dataclass
class Clip:
    kind: str                       # video, image, audio or title
    track: str
    start: float                    # where it sits on the timeline (seconds)
    inp: float = 0.0                # first second of the source used
    out: float = 5.0                # last second of the source used
    path: str = ""
    name: str = ""
    volume: float = 1.0
    muted: bool = False
    fade_in: float = 0.0
    fade_out: float = 0.0
    has_audio: bool = False
    src_duration: float = 0.0       # 0 = unlimited (pictures and titles)
    text: str = ""
    font: str = "DejaVu Sans"
    font_size: int = 96
    color: str = "#ffffff"
    box: bool = False               # draw a dark band behind the title
    position: str = "center"        # center, lower, top
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])

    @property
    def length(self) -> float:
        return max(0.0, self.out - self.inp)

    @property
    def end(self) -> float:
        return self.start + self.length

    @property
    def visual(self) -> bool:
        return self.kind in ("video", "image", "title")

    @property
    def audible(self) -> bool:
        return not self.muted and self.volume > 0 and (self.kind == "audio" or (self.kind == "video" and self.has_audio))

    def fade_factor(self, t: float) -> float:
        """Opacity (or volume factor) at timeline time t, from the fades."""
        local = t - self.start
        f = 1.0
        if self.fade_in > 0:
            f = min(f, max(0.0, local / self.fade_in))
        if self.fade_out > 0:
            f = min(f, max(0.0, (self.length - local) / self.fade_out))
        return f


def clip_from_media(info: MediaInfo, track: str, start: float) -> Clip:
    name = Path(info.path).name
    if info.kind == "image":
        return Clip("image", track, start, 0, 5.0, info.path, name)
    return Clip(info.kind, track, start, 0, info.duration, info.path, name, has_audio=info.has_audio,
                src_duration=info.duration)


def title_clip(track: str, start: float, text: str = "Your title") -> Clip:
    return Clip("title", track, start, 0, 4.0, name="Title", text=text, fade_in=0.5, fade_out=0.5)


@dataclass
class Project:
    width: int = 1920
    height: int = 1080
    fps: int = 30
    clips: list[Clip] = field(default_factory=list)
    media: list[str] = field(default_factory=list)     # the media bin

    # ---- queries -----------------------------------------------------------
    @property
    def duration(self) -> float:
        return max((c.end for c in self.clips), default=0.0)

    def track_clips(self, track: str) -> list[Clip]:
        return sorted((c for c in self.clips if c.track == track), key=lambda c: c.start)

    def get(self, cid: str) -> Clip | None:
        return next((c for c in self.clips if c.id == cid), None)

    def at(self, t: float, visual: bool = True) -> list[Clip]:
        """Clips showing at time t, bottom track first."""
        tracks = VIDEO_TRACKS if visual else AUDIO_TRACKS
        out = [c for c in self.clips if c.track in tracks and c.start <= t < c.end]
        return sorted(out, key=lambda c: tracks.index(c.track))

    def track_end(self, track: str) -> float:
        return max((c.end for c in self.clips if c.track == track), default=0.0)

    # ---- edits ---------------------------------------------------------------
    def add(self, clip: Clip) -> Clip:
        self.clips.append(clip)
        self.settle(clip)
        return clip

    def settle(self, clip: Clip) -> None:
        """Keep clips on one track from overlapping: push the moved clip to the nearest free gap."""
        clip.start = max(0.0, clip.start)
        others = [c for c in self.track_clips(clip.track) if c is not clip]
        for c in others:
            if clip.start < c.end - 1e-6 and c.start < clip.end - 1e-6:
                # overlap: go after it if our middle is past its middle, else before it
                if clip.start + clip.length / 2 >= c.start + c.length / 2 or c.start - clip.length < 0:
                    clip.start = c.end
                else:
                    clip.start = c.start - clip.length
                return self.settle(clip)
        return None

    def split(self, clip: Clip, t: float) -> Clip | None:
        """Cut clip in two at timeline time t; returns the right-hand part."""
        if not (clip.start + 0.04 < t < clip.end - 0.04):
            return None
        right = copy.deepcopy(clip)
        right.id = uuid.uuid4().hex[:10]
        cut = clip.inp + (t - clip.start)
        clip.out = cut
        clip.fade_out = 0.0
        right.inp = cut
        right.start = t
        right.fade_in = 0.0
        self.clips.append(right)
        return right

    def remove(self, clip: Clip, ripple: bool = False) -> None:
        self.clips = [c for c in self.clips if c is not clip]
        if ripple:
            for c in self.clips:
                if c.track == clip.track and c.start >= clip.end - 1e-6:
                    c.start -= clip.length

    def trim(self, clip: Clip, edge: str, t: float) -> None:
        """Move a clip's left or right edge to timeline time t, within its source and its neighbours."""
        others = [c for c in self.track_clips(clip.track) if c is not clip]
        if edge == "left":
            lo = max([c.end for c in others if c.end <= clip.start + 1e-6] + [0.0])
            t = max(t, lo, clip.start - clip.inp if clip.src_duration else lo)
            t = min(t, clip.end - 0.1)
            clip.inp += t - clip.start
            clip.start = t
        else:
            hi = min([c.start for c in others if c.start >= clip.end - 1e-6] + [1e9])
            t = min(t, hi)
            if clip.src_duration:
                t = min(t, clip.start + (clip.src_duration - clip.inp))
            t = max(t, clip.start + 0.1)
            clip.out = clip.inp + (t - clip.start)
        clip.fade_in = min(clip.fade_in, clip.length / 2)
        clip.fade_out = min(clip.fade_out, clip.length / 2)

    # ---- files ---------------------------------------------------------------
    def to_dict(self, base: Path | None = None) -> dict:
        def rel(p: str) -> str:
            if not p or base is None:
                return p
            try:
                return os.path.relpath(p, base) if Path(p).resolve().is_relative_to(base.resolve()) else p
            except ValueError:
                return p
        clips = []
        for c in self.clips:
            d = asdict(c)
            d["path"] = rel(c.path)
            clips.append(d)
        return {"mimetype": MIMETYPE, "format": FORMAT, "app": "Future Cut", "width": self.width,
                "height": self.height, "fps": self.fps, "media": [rel(m) for m in self.media], "clips": clips}

    def save(self, path: str | Path) -> None:
        p = Path(path)
        tmp = p.with_name(p.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(p.parent), f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(p)

    @classmethod
    def from_dict(cls, d: dict, base: Path | None = None) -> "Project":
        if d.get("mimetype") != MIMETYPE:
            raise CutError("This is not a Future Cut project")
        if int(d.get("format", 1)) > FORMAT:
            raise CutError("This project was made by a newer Future Cut")

        def absp(p: str) -> str:
            if not p:
                return ""
            q = Path(p)
            return str((base / q).resolve()) if base is not None and not q.is_absolute() else str(q)
        names = set(Clip.__dataclass_fields__)
        clips = []
        for cd in d.get("clips", []):
            if not isinstance(cd, dict):
                continue
            cd = {k: v for k, v in cd.items() if k in names}
            c = Clip(**cd)
            if c.track not in TRACKS or c.kind not in ("video", "image", "audio", "title"):
                continue
            c.path = absp(c.path)
            clips.append(c)
        w = min(7680, max(16, int(d.get("width", 1920)))) // 2 * 2
        h = min(4320, max(16, int(d.get("height", 1080)))) // 2 * 2
        return cls(w, h, min(120, max(1, int(d.get("fps", 30)))), clips,
                   [absp(m) for m in d.get("media", []) if isinstance(m, str)])

    @classmethod
    def load(cls, path: str | Path) -> "Project":
        p = Path(path)
        if p.stat().st_size > MAX_PROJECT_BYTES:
            raise CutError("The project file is too large")
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CutError(f"Could not read the project: {exc}") from exc
        if not isinstance(d, dict):
            raise CutError("This is not a Future Cut project")
        return cls.from_dict(d, p.parent)

    def missing_media(self) -> list[str]:
        return sorted({c.path for c in self.clips if c.path and not Path(c.path).is_file()})


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
def _num(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".") or "0"


def build_command(prj: Project, out: str, fmt: str = "MP4 (H.264 + AAC)", quality: str = "Good",
                  title_png=None, scale: float = 1.0, fast: bool = False, workdir: str | None = None,
                  ) -> list[str]:
    """The ffmpeg argument list that renders the project to `out`.

    title_png(clip, w, h, path) must write a transparent PNG of a title clip (the UI passes its renderer, so
    exported titles look exactly like the preview)."""
    W = max(2, round(prj.width * scale / 2) * 2)
    H = max(2, round(prj.height * scale / 2) * 2)
    fps = prj.fps
    D = max(prj.duration, 1.0 / fps)
    args = [ffmpeg(), "-hide_banner", "-y", "-nostdin"]
    vf, af, n = [], [], 0
    vlabels: list[tuple[str, Clip]] = []
    alabels: list[str] = []
    work = Path(workdir or tempfile.mkdtemp(prefix="future-cut-"))
    clips = sorted([c for c in prj.clips if c.length > 0.001],
                   key=lambda c: (TRACKS.index(c.track), c.start))
    for c in clips:
        if c.kind == "title":
            if title_png is None:
                continue
            png = work / f"title-{c.id}.png"
            title_png(c, W, H, str(png))
            args += ["-loop", "1", "-framerate", str(fps), "-t", _num(c.length), "-i", str(png)]
        elif c.kind == "image":
            args += ["-loop", "1", "-framerate", str(fps), "-t", _num(c.length), "-i", str(Path(c.path).resolve())]
        else:
            args += ["-ss", _num(c.inp), "-t", _num(c.length), "-i", str(Path(c.path).resolve())]
        i = n
        n += 1
        L = c.length
        if c.visual:
            chain = [f"fps={fps}", f"scale={W}:{H}:force_original_aspect_ratio=decrease",
                     "format=yuva420p", f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black@0", "setsar=1"]
            if c.fade_in > 0:
                chain.append(f"fade=t=in:st=0:d={_num(c.fade_in)}:alpha=1")
            if c.fade_out > 0:
                chain.append(f"fade=t=out:st={_num(max(0, L - c.fade_out))}:d={_num(c.fade_out)}:alpha=1")
            chain += [f"trim=duration={_num(L)}", f"setpts=PTS-STARTPTS+{_num(c.start)}/TB"]
            vf.append(f"[{i}:v]" + ",".join(chain) + f"[v{i}]")
            vlabels.append((f"v{i}", c))
        if c.audible:
            chain = ["asetpts=PTS-STARTPTS", "aresample=48000", "aformat=sample_fmts=fltp:channel_layouts=stereo",
                     f"atrim=duration={_num(L)}", f"volume={_num(c.volume)}"]
            if c.fade_in > 0:
                chain.append(f"afade=t=in:st=0:d={_num(c.fade_in)}")
            if c.fade_out > 0:
                chain.append(f"afade=t=out:st={_num(max(0, L - c.fade_out))}:d={_num(c.fade_out)}")
            ms = round(c.start * 1000)
            if ms:
                chain.append(f"adelay={ms}:all=1")
            af.append(f"[{i}:a]" + ",".join(chain) + f"[a{i}]")
            alabels.append(f"a{i}")
    graph = [f"color=c=black:s={W}x{H}:r={fps}:d={_num(D)},format=yuva420p[base]"]
    graph += vf
    cur = "base"
    for k, (lab, c) in enumerate(vlabels):
        nxt = f"o{k}"
        graph.append(f"[{cur}][{lab}]overlay=eof_action=pass:repeatlast=0:"
                     f"enable='between(t,{_num(c.start)},{_num(c.end)})'[{nxt}]")
        cur = nxt
    graph.append(f"[{cur}]format=yuv420p,trim=duration={_num(D)}[vout]")
    graph += af
    if alabels:
        graph.append("".join(f"[{a}]" for a in alabels) +
                     f"amix=inputs={len(alabels)}:normalize=0:duration=longest,apad,atrim=duration={_num(D)}[aout]")
    else:
        graph.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={_num(D)}[aout]")
    ext, codec, qflag = EXPORT_FORMATS[fmt]
    codec = list(codec)
    if fast:
        codec = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k"]
        qflag = "-crf"
    args += ["-filter_complex", ";".join(graph), "-map", "[vout]", "-map", "[aout]", "-r", str(fps)]
    args += codec + [qflag, str(QUALITY.get(quality, 23) + (6 if fast else 0)), "-t", _num(D),
                     "-progress", "pipe:1", "-nostats", str(out)]
    return args


def export(prj: Project, out: str, fmt: str = "MP4 (H.264 + AAC)", quality: str = "Good", title_png=None,
           progress=None, scale: float = 1.0) -> None:
    """Render synchronously (used by tests and the command line). progress(fraction) is called as it goes."""
    with tempfile.TemporaryDirectory(prefix="future-cut-") as work:
        args = build_command(prj, out, fmt, quality, title_png, scale, workdir=work)
        D = max(prj.duration, 0.001)
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert proc.stdout is not None
        for line in proc.stdout:
            if line.startswith("out_time_us=") and progress:
                try:
                    progress(min(1.0, int(line.split("=", 1)[1]) / 1e6 / D))
                except ValueError:
                    pass
        err = proc.stderr.read() if proc.stderr else ""
        if proc.wait() != 0:
            raise CutError("Export failed:\n" + "\n".join(err.strip().splitlines()[-8:]))


def frame_png(path: str, t: float, width: int) -> bytes:
    """One frame of a video (or a picture), scaled to `width`, as PNG bytes."""
    args = [ffmpeg(), "-hide_banner", "-v", "error", "-nostdin", "-ss", _num(max(0.0, t)), "-i",
            str(Path(path).resolve()), "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2pipe",
            "-vcodec", "png", "-"]
    try:
        r = subprocess.run(args, capture_output=True, timeout=20)
    except subprocess.SubprocessError:
        return b""
    return r.stdout if r.returncode == 0 else b""
