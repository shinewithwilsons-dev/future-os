"""Where music comes from, with no accounts or API keys.

- Online: search, stream and download through yt-dlp (public YouTube pages, no key).
- Radio: the free community directory at radio-browser.info.
- Lyrics: LRCLIB, a free database of time-synced lyrics.
- Local: your own music files, read with mutagen.

Every network call here is a plain HTTPS request with a fixed User-Agent and no personal data.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import __version__

UA = f"FutureMusic/{__version__} ( https://github.com/shinewithwilsons-dev/future-os )"   # the form MusicBrainz asks for
TIMEOUT = 15
AUDIO_EXT = {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".opus", ".wav", ".wma", ".alac", ".aiff", ".aif"}


@dataclass
class Track:
    source: str            # "online", "local" or "radio"
    ref: str               # video id, file path or stream URL
    title: str
    artist: str = ""
    album: str = ""
    duration: int = 0      # seconds; 0 = unknown or live
    art: str = ""          # picture URL or file path
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.ref}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Track":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


def fmt_time(sec: float) -> str:
    sec = max(0, int(sec))
    h, rest = divmod(sec, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _get_json(url: str, params: dict | None = None, opener=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with (opener or urllib.request.urlopen)(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


# ---------------------------------------------------------------- titles
_NOISE = re.compile(r"\s*[\(\[](official( music| lyric| audio)? (video|audio|visualizer)|lyrics?( video)?|audio|"
                    r"hd|hq|4k|visualizer|official|music video|explicit|remastered( \d{4})?)[\)\]]", re.I)


def split_title(title: str, channel: str = "") -> tuple[str, str]:
    """'Artist - Song (Official Video)' -> ('Artist', 'Song'). Falls back to the channel as the artist."""
    t = _NOISE.sub("", title).strip()
    channel = re.sub(r"\s*-\s*Topic$|VEVO$|\s*Official$", "", channel or "", flags=re.I).strip()
    for sep in (" - ", " – ", " — ", " | "):
        if sep in t:
            a, s = t.split(sep, 1)
            if a.strip() and s.strip():
                return a.strip(), s.strip()
    return channel, t


# ---------------------------------------------------------------- online (yt-dlp)
class Online:
    """Search, stream and download through yt-dlp. `ydl` can be swapped in tests."""

    def __init__(self, ydl=None) -> None:
        if ydl is None:
            from yt_dlp import YoutubeDL as ydl
        self.ydl = ydl

    def _opts(self, **more) -> dict:
        o = {"quiet": True, "no_warnings": True, "noprogress": True, "http_headers": {"User-Agent": UA}}
        o.update(more)
        return o

    @staticmethod
    def _track(e: dict) -> Track | None:
        vid = e.get("id")
        if not vid or e.get("ie_key") not in (None, "Youtube") or "/channel/" in (e.get("url") or ""):
            return None          # channels and playlists that turn up in search results
        artist, title = split_title(e.get("title") or "", e.get("channel") or e.get("uploader") or "")
        thumbs = e.get("thumbnails") or []
        art = e.get("thumbnail") or (thumbs[-1].get("url") if thumbs else "") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
        live = bool(e.get("live_status") == "is_live" or e.get("is_live"))
        return Track("online", vid, title or vid, artist, e.get("album") or "", 0 if live else int(e.get("duration") or 0),
                     art, {"live": live, "url": e.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}"})

    def search(self, query: str, limit: int = 25) -> list[Track]:
        query = query.strip()
        if not query:
            return []
        with self.ydl(self._opts(extract_flat="in_playlist", skip_download=True)) as y:
            info = y.extract_info(f"ytsearch{limit}:{query}", download=False) or {}
        out = []
        for e in info.get("entries") or []:
            t = self._track(e or {})
            if t and (t.duration == 0 or t.duration <= 20 * 60 or t.extra.get("live")):
                out.append(t)
        return out

    def playlist(self, url: str) -> tuple[str, list[Track]]:
        """Import a public playlist by its link. Returns (name, tracks)."""
        with self.ydl(self._opts(extract_flat="in_playlist", skip_download=True)) as y:
            info = y.extract_info(url, download=False) or {}
        entries = info.get("entries") or [info]
        return info.get("title") or "Imported playlist", [t for t in (self._track(e or {}) for e in entries) if t]

    def radio(self, seed: Track, limit: int = 25) -> list[Track]:
        """Songs like this one, from YouTube's own mix for it (no account). The seed itself is left out."""
        vid = seed.ref if seed.source == "online" else ""
        if not vid:
            hits = self.search(f"{seed.artist} {seed.title}".strip(), limit=1)
            if not hits:
                return []
            vid = hits[0].ref
        _name, tracks = self.playlist(f"https://www.youtube.com/watch?v={vid}&list=RD{vid}")
        out, seen = [], {vid}
        for t in tracks:
            if t.ref not in seen and (t.duration == 0 or t.duration <= 15 * 60):
                seen.add(t.ref)
                out.append(t)
        return out[:limit]

    def artist(self, name: str) -> dict:
        """{'songs': [...], 'albums': [...]} for an artist, from YouTube Music's public search."""
        out = {"songs": [], "albums": []}
        q = urllib.parse.quote_plus(name)
        try:
            with self.ydl(self._opts(extract_flat="in_playlist", skip_download=True, playlistend=20)) as y:
                info = y.extract_info(f"https://music.youtube.com/search?q={q}#songs", download=False) or {}
            out["songs"] = [t for t in (self._track(e or {}) for e in info.get("entries") or []) if t]
        except Exception:
            pass
        if not out["songs"]:
            out["songs"] = self.search(name, limit=20)
        low = name.lower()
        mine = [t for t in out["songs"] if low in t.artist.lower()]
        if len(mine) >= 5:
            out["songs"] = mine
        try:
            with self.ydl(self._opts(extract_flat="in_playlist", skip_download=True, playlistend=12)) as y:
                info = y.extract_info(f"https://music.youtube.com/search?q={q}#albums", download=False) or {}
            for e in info.get("entries") or []:
                url = (e or {}).get("url") or ""
                if "list=" not in url and "/browse/" not in url:
                    continue
                artist, title = split_title(e.get("title") or "", e.get("channel") or e.get("uploader") or name)
                thumbs = e.get("thumbnails") or []
                out["albums"].append(Track("online", url, title, artist or name, "", 0,
                                           thumbs[-1].get("url") if thumbs else "",
                                           {"folder": True, "playlist": True, "url": url}))
        except Exception:
            pass
        return out

    def stream(self, track: Track) -> tuple[str, dict]:
        """A direct audio URL for the player, plus any HTTP headers it needs."""
        with self.ydl(self._opts(format="bestaudio[ext=m4a]/bestaudio/best", noplaylist=True)) as y:
            info = y.extract_info(track.extra.get("url") or track.ref, download=False) or {}
        url = info.get("url")
        if not url:
            fmts = [f for f in info.get("requested_formats") or info.get("formats") or [] if f.get("url")]
            url = fmts[-1]["url"] if fmts else ""
        if not url:
            raise RuntimeError("No playable audio found for this song.")
        return url, dict(info.get("http_headers") or {})

    def download(self, track: Track, folder: Path, progress=None) -> Path:
        """Save the song as an .m4a with its title, artist and picture in the file."""
        folder.mkdir(parents=True, exist_ok=True)
        name = safe_name(f"{track.artist} - {track.title}" if track.artist else track.title)

        def hook(d):
            if progress and d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                progress(d.get("downloaded_bytes", 0) / total if total else 0.0)

        opts = self._opts(format="bestaudio[ext=m4a]/bestaudio/best", noplaylist=True,
                          outtmpl=str(folder / f"{name}.%(ext)s"), progress_hooks=[hook], writethumbnail=True,
                          postprocessors=[{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"},
                                          {"key": "FFmpegMetadata", "add_metadata": True},
                                          {"key": "EmbedThumbnail"}],
                          postprocessor_args={"ffmpeg": ["-metadata", f"artist={track.artist}",
                                                         "-metadata", f"title={track.title}"]})
        with self.ydl(opts) as y:
            y.extract_info(track.extra.get("url") or track.ref, download=True)
        out = folder / f"{name}.m4a"
        if not out.exists():
            found = sorted(folder.glob(f"{glob_escape(name)}.*"), key=lambda p: p.stat().st_mtime)
            found = [p for p in found if p.suffix.lower() in AUDIO_EXT]
            if not found:
                raise RuntimeError("The download finished but no audio file was saved.")
            out = found[-1]
        return out


def safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", s).strip(" .")
    return s[:150] or "song"


def glob_escape(s: str) -> str:
    return re.sub(r"([\[\]*?])", r"[\1]", s)


# ---------------------------------------------------------------- radio
class Radio:
    """Internet radio from radio-browser.info (free, community-run, no key)."""
    BASE = "https://all.api.radio-browser.info"

    def __init__(self, get=_get_json, base: str | None = None) -> None:
        self.get = get
        self.base = base or self.BASE

    @staticmethod
    def _track(s: dict) -> Track | None:
        url = s.get("url_resolved") or s.get("url")
        if not url or not url.startswith(("http://", "https://")):
            return None
        tags = ", ".join([t for t in (s.get("tags") or "").split(",") if t][:3])
        bits = [x for x in (s.get("country"), tags, f"{s['bitrate']} kbps" if s.get("bitrate") else "") if x]
        return Track("radio", url, (s.get("name") or "Radio").strip(), " · ".join(bits), "", 0, s.get("favicon") or "",
                     {"uuid": s.get("stationuuid", ""), "live": True, "homepage": s.get("homepage", "")})

    def search(self, query: str = "", tag: str = "", country: str = "", limit: int = 40) -> list[Track]:
        params = {"limit": limit, "hidebroken": "true", "order": "clickcount", "reverse": "true"}
        if query:
            params["name"] = query
        if tag:
            params["tag"] = tag
        if country:
            params["countrycode"] = country
        rows = self.get(f"{self.base}/json/stations/search", params)
        return [t for t in (self._track(r) for r in rows or []) if t]

    def top(self, limit: int = 40) -> list[Track]:
        rows = self.get(f"{self.base}/json/stations/topclick/{int(limit)}", {"hidebroken": "true"})
        return [t for t in (self._track(r) for r in rows or []) if t]


# ---------------------------------------------------------------- lyrics
_LRC = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")


def parse_lrc(text: str) -> list[tuple[float, str]]:
    """'[01:02.50] words' -> [(62.5, 'words')], sorted. Lines with several stamps appear once per stamp."""
    out = []
    for line in (text or "").splitlines():
        stamps = _LRC.findall(line)
        words = _LRC.sub("", line).strip()
        for m, s in stamps:
            out.append((int(m) * 60 + float(s), words))
    return sorted(out, key=lambda x: x[0])


def line_at(lines: list[tuple[float, str]], t: float) -> int:
    """Index of the lyric line being sung at time t, or -1 before the first line."""
    lo, hi, ans = 0, len(lines) - 1, -1
    while lo <= hi:
        mid = (lo + hi) // 2
        if lines[mid][0] <= t + 0.15:
            ans, lo = mid, mid + 1
        else:
            hi = mid - 1
    return ans


class Lyrics:
    """Synced and plain lyrics from LRCLIB (free, no key)."""
    BASE = "https://lrclib.net/api"

    def __init__(self, get=_get_json) -> None:
        self.get = get

    def find(self, track: Track) -> dict:
        """{'synced': [(sec, line)...], 'plain': str} or {} when nothing is found."""
        if track.source == "radio":
            return {}
        hit = None
        if track.artist:
            try:
                params = {"artist_name": track.artist, "track_name": track.title}
                if track.duration:
                    params["duration"] = track.duration
                hit = self.get(f"{self.BASE}/get", params)
            except Exception:
                hit = None
        if not hit or not (hit.get("syncedLyrics") or hit.get("plainLyrics")):
            try:
                rows = self.get(f"{self.BASE}/search", {"q": f"{track.artist} {track.title}".strip()}) or []
            except Exception:
                rows = []
            rows = [r for r in rows if r.get("syncedLyrics") or r.get("plainLyrics")]
            if track.duration:
                rows.sort(key=lambda r: abs((r.get("duration") or 0) - track.duration))
            hit = rows[0] if rows else None
        if not hit:
            return {}
        return {"synced": parse_lrc(hit.get("syncedLyrics") or ""), "plain": hit.get("plainLyrics") or "",
                "instrumental": bool(hit.get("instrumental"))}


# ---------------------------------------------------------------- local files
def read_tags(path: Path) -> Track:
    title, artist, album, dur = path.stem, "", "", 0
    try:
        import mutagen
        f = mutagen.File(path, easy=True)
        if f is not None:
            tags = f.tags or {}
            title = (tags.get("title") or [title])[0]
            artist = (tags.get("artist") or tags.get("albumartist") or [""])[0]
            album = (tags.get("album") or [""])[0]
            dur = int(getattr(f.info, "length", 0) or 0)
    except Exception:
        pass
    if not artist and " - " in title:
        artist, title = [x.strip() for x in title.split(" - ", 1)]
    return Track("local", str(path), title, artist, album, dur, str(path))


def parse_m3u(text: str, base: Path) -> list[Track]:
    """Songs in an .m3u / .m3u8 playlist. Local paths are read with their tags; web links become
    stream entries (played directly, like radio). Missing files are skipped."""
    out, info = [], None
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            head, _, title = line[8:].partition(",")
            try:
                dur = max(0, int(float(head.split()[0])))
            except (ValueError, IndexError):
                dur = 0
            info = (title.strip(), dur)
            continue
        if line.startswith("#"):
            continue
        if line.startswith(("http://", "https://")):
            title, dur = info or (urllib.parse.unquote(line.rsplit("/", 1)[-1]) or line, 0)
            artist, name = split_title(title)
            m = re.search(r"(?:youtube\.com/watch\?v=|youtu\.be/)([\w-]{11})", line)
            if m:
                out.append(Track("online", m.group(1), name or title, artist, "", dur,
                                 f"https://i.ytimg.com/vi/{m.group(1)}/hqdefault.jpg", {"url": line}))
            else:
                out.append(Track("archive", line, name or title, artist, "", dur, "", {}))
        else:
            if line.startswith("file://"):
                line = urllib.parse.unquote(urllib.parse.urlparse(line).path)
            p = Path(line.replace("\\", "/"))
            if not p.is_absolute():
                p = base / p
            if p.is_file():
                out.append(read_tags(p))
        info = None
    return out


def write_m3u(tracks: list[Track]) -> str:
    lines = ["#EXTM3U"]
    for t in tracks:
        addr = (t.extra.get("url") or f"https://www.youtube.com/watch?v={t.ref}") if t.source == "online" else t.ref
        if not addr or t.extra.get("folder"):
            continue
        lines.append(f"#EXTINF:{int(t.duration or -1)},{t.artist + ' - ' if t.artist else ''}{t.title}")
        lines.append(addr)
    return "\n".join(lines) + "\n"


def scan(folders: list[Path]) -> list[Track]:
    out, seen = [], set()
    for root in folders:
        if not root.is_dir():
            continue
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in sorted(files):
                p = Path(dirpath) / name
                if p.suffix.lower() in AUDIO_EXT and p not in seen:
                    seen.add(p)
                    out.append(read_tags(p))
    out.sort(key=lambda t: (t.artist.lower(), t.album.lower(), t.title.lower()))
    return out


def cover_bytes(path: str) -> bytes | None:
    """The picture inside a music file, if it has one."""
    try:
        import mutagen
        f = mutagen.File(path)
        if f is None:
            return None
        pics = getattr(f, "pictures", None)
        if pics:
            return pics[0].data
        tags = f.tags or {}
        for k in list(tags.keys()):
            if k.startswith("APIC"):
                return tags[k].data
        if "covr" in tags and tags["covr"]:
            return bytes(tags["covr"][0])
    except Exception:
        return None
    return None


# ---------------------------------------------------------------- Internet Archive (free, legal music)
class Archive:
    """Free music from the Internet Archive: live concert recordings, netlabels and public-domain audio. No key."""
    SEARCH = "https://archive.org/advancedsearch.php"
    META = "https://archive.org/metadata/"
    COLLECTIONS = "(etree OR netlabels OR opensource_audio OR audio_music OR 78rpm)"

    def __init__(self, get=_get_json) -> None:
        self.get = get

    def search(self, query: str, limit: int = 20) -> list[Track]:
        """Albums and concerts. Each one is a folder: open() lists its songs."""
        query = query.strip()
        if not query:
            return []
        q = f"({query}) AND mediatype:audio AND collection:{self.COLLECTIONS}"
        params = [("q", q), ("rows", limit), ("page", 1), ("output", "json"), ("sort[]", "downloads desc")]
        params += [("fl[]", f) for f in ("identifier", "title", "creator", "year")]
        url = self.SEARCH + "?" + urllib.parse.urlencode(params)
        data = self.get(url) or {}
        out = []
        for d in (data.get("response") or {}).get("docs") or []:
            ident = d.get("identifier")
            if not ident:
                continue
            creator = d.get("creator")
            if isinstance(creator, list):
                creator = ", ".join(creator[:2])
            title = d.get("title") or ident
            if isinstance(title, list):
                title = title[0]
            out.append(Track("archive", ident, str(title), str(creator or ""), str(d.get("year") or ""), 0,
                             f"https://archive.org/services/img/{ident}", {"folder": True}))
        return out

    def open(self, album: Track) -> list[Track]:
        """The songs in an Internet Archive item, in order, as direct MP3 links."""
        ident = album.ref
        data = self.get(self.META + urllib.parse.quote(ident)) or {}
        meta = data.get("metadata") or {}
        artist = album.artist or meta.get("creator") or ""
        if isinstance(artist, list):
            artist = ", ".join(artist[:2])
        files = [f for f in data.get("files") or [] if str(f.get("name", "")).lower().endswith(".mp3")
                 and f.get("source") in (None, "original", "derivative")]
        # one entry per song: play the VBR MP3 when there is one, and take the title, number and length
        # from whichever copy has them
        groups: dict[str, list[dict]] = {}
        for f in files:
            stem = re.sub(r"(_vbr|_64kb|_128kb)?\.mp3$", "", f["name"], flags=re.I)
            groups.setdefault(stem, []).append(f)
        best = {}
        for stem, fs in groups.items():
            pick = next((f for f in fs if f.get("format") == "VBR MP3"), fs[0])
            info = {k: next((f[k] for f in fs if f.get(k)), "") for k in ("title", "track", "length", "artist")}
            best[stem] = {**pick, **{k: v for k, v in info.items() if v}}

        def order(f):
            try:
                return (0, int(str(f.get("track", "")).split("/")[0]), f["name"])
            except ValueError:
                return (1, 0, f["name"])
        out = []
        for f in sorted(best.values(), key=order):
            dur = _duration(str(f.get("length") or ""))
            url = f"https://archive.org/download/{urllib.parse.quote(ident)}/{urllib.parse.quote(f['name'])}"
            out.append(Track("archive", url, str(f.get("title") or Path(f["name"]).stem), str(f.get("artist") or artist),
                             album.title, dur, album.art, {"item": ident}))
        return out


# ---------------------------------------------------------------- podcasts (plain RSS)
class Podcasts:
    """Find shows with the free iTunes Search directory (no key) and read their public RSS feeds."""
    DIRECTORY = "https://itunes.apple.com/search"

    def __init__(self, get=_get_json, fetch=None) -> None:
        self.get = get
        self.fetch = fetch or _get_bytes

    def search(self, query: str, limit: int = 25) -> list[Track]:
        query = query.strip()
        if not query:
            return []
        data = self.get(self.DIRECTORY, {"media": "podcast", "term": query, "limit": limit}) or {}
        out = []
        for r in data.get("results") or []:
            feed = r.get("feedUrl")
            if feed and feed.startswith(("https://", "http://")):
                out.append(Track("podcast", feed, r.get("collectionName") or "Podcast", r.get("artistName") or "",
                                 r.get("primaryGenreName") or "", 0, r.get("artworkUrl600") or r.get("artworkUrl100") or "",
                                 {"folder": True}))
        return out

    def open(self, show: Track, limit: int = 100) -> list[Track]:
        """Episodes from the show's RSS feed, newest first."""
        return parse_feed(self.fetch(show.ref), show, limit)


def _get_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read(20_000_000)


def _duration(s: str) -> int:
    s = (s or "").strip()
    if not s:
        return 0
    try:
        if ":" in s:
            return sum(int(float(x)) * 60 ** i for i, x in enumerate(reversed(s.split(":"))))
        return int(float(s))
    except ValueError:
        return 0


def parse_feed(data: bytes, show: Track | None = None, limit: int = 100) -> list[Track]:
    import xml.etree.ElementTree as ET
    root = ET.fromstring(data)
    ch = root.find("channel")
    if ch is None:
        return []
    it_ns = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
    name = (ch.findtext("title") or (show.title if show else "Podcast")).strip()
    img = ch.find(f"{it_ns}image")
    art = img.get("href") if img is not None else (show.art if show else "")
    author = (ch.findtext(f"{it_ns}author") or (show.artist if show else "")).strip()
    out = []
    for item in ch.findall("item")[:limit]:
        enc = item.find("enclosure")
        url = enc.get("url") if enc is not None else ""
        if not url or not url.startswith(("https://", "http://")):
            continue
        eimg = item.find(f"{it_ns}image")
        out.append(Track("podcast", url, (item.findtext("title") or "Episode").strip(), author, name,
                         _duration(item.findtext(f"{it_ns}duration") or ""),
                         (eimg.get("href") if eimg is not None else "") or art or "",
                         {"date": (item.findtext("pubDate") or "")[:16], "show": show.ref if show else ""}))
    return out


def download_url(track: Track, folder: Path, progress=None) -> Path:
    """Save a direct-link song or episode (Internet Archive, podcasts)."""
    folder.mkdir(parents=True, exist_ok=True)
    ext = Path(urllib.parse.urlparse(track.ref).path).suffix.lower()
    if ext not in AUDIO_EXT:
        ext = ".mp3"
    name = safe_name(f"{track.artist} - {track.title}" if track.artist else track.title)
    out = folder / f"{name}{ext}"
    tmp = out.with_suffix(out.suffix + ".part")
    req = urllib.request.Request(track.ref, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done / total)
    tmp.replace(out)
    return out
