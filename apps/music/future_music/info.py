"""Artist pictures, album covers and artist information, from free public sources with no keys or accounts.

- Deezer's public catalogue API: artist photos, fan counts, album and song covers.
- Wikipedia's page summaries: a short biography (CC BY-SA, so the app links back to the article).
- MusicBrainz: where the artist is from, when they started, and genres.
- iTunes Search: album covers, genre and year, when Deezer has nothing.

Only the artist, album or song name is sent. Answers are cached by the app, so each is asked once.
"""
from __future__ import annotations

import re
import urllib.parse

from .sources import _get_json

MUSIC_WORDS = re.compile(r"\b(band|singer|musician|rapper|group|dj|producer|songwriter|duo|trio|composer|"
                         r"artist|vocalist|guitarist|pianist|drummer|orchestra|ensemble|music|hip hop|rock|pop|"
                         r"choir|quartet|record)\b", re.I)


def norm(s: str) -> str:
    """Lower case, no brackets, "feat." parts or punctuation, for comparing names."""
    s = re.sub(r"[\(\[].*?[\)\]]", " ", s or "")
    s = re.sub(r"\b(feat\.?|ft\.?|featuring)\b.*", " ", s, flags=re.I)
    s = re.sub(r"[^\w\s]", " ", s.lower())
    return " ".join(s.split())


def same(a: str, b: str) -> bool:
    a, b = norm(a), norm(b)
    return bool(a and b) and (a == b or a.startswith(b + " ") or b.startswith(a + " "))


def best(items: list, name: str, field=lambda x: x.get("name", "")):
    """The item whose name is exactly name, else one that nearly is (e.g. with "(feat. …)")."""
    items = [i for i in items or [] if isinstance(i, dict)]
    return next((i for i in items if norm(field(i)) == norm(name)), None) or \
        next((i for i in items if same(field(i), name)), None)


def big_itunes(url: str, size: int = 600) -> str:
    return re.sub(r"/\d+x\d+(bb)?\.(jpg|png)$", f"/{size}x{size}bb.jpg", url or "")


class Info:
    DEEZER = "https://api.deezer.com"
    WIKI = "https://en.wikipedia.org/api/rest_v1/page/summary/"
    MB = "https://musicbrainz.org/ws/2"
    ITUNES = "https://itunes.apple.com/search"

    def __init__(self, get=_get_json) -> None:
        self.get = get

    def _try(self, url: str, params: dict | None = None, tried: list | None = None):
        """The answer, or {} if that site failed. tried collects True/False per call, so callers can tell
        "nothing found" (save it) from "no internet" (try again later)."""
        try:
            res = self.get(url, params) or {}
            ok = True
        except Exception:
            res, ok = {}, False
        if tried is not None:
            tried.append(ok)
        return res

    @staticmethod
    def _offline(tried: list) -> None:
        if tried and not any(tried):
            raise ConnectionError("Can't reach the internet")

    # ------------------------------------------------------------ artists
    def artist(self, name: str) -> dict:
        """Everything we can find about an artist. Missing parts are left out; an unknown artist gives {}."""
        if not name.strip():
            return {}
        out: dict = {}
        tried: list = []
        d = self._try(f"{self.DEEZER}/search/artist", {"q": name, "limit": 5}, tried)
        hit = best(d.get("data"), name)
        if hit:
            out["picture"] = hit.get("picture_xl") or hit.get("picture_big") or ""
            if hit.get("nb_fan"):
                out["fans"] = int(hit["nb_fan"])
            if hit.get("nb_album"):
                out["albums"] = int(hit["nb_album"])
        w = self.wiki(name, tried)
        if w:
            out["bio"] = w["bio"]
            out["link"] = w["link"]
            if w.get("description"):
                out["description"] = w["description"]
            if not out.get("picture") and w.get("picture"):
                out["picture"] = w["picture"]
        m = self._try(f"{self.MB}/artist", {"query": f'artist:"{name}"', "fmt": "json", "limit": 3}, tried)
        mb = best(m.get("artists"), name)
        if mb:
            area = (mb.get("area") or {}).get("name") or mb.get("country") or ""
            if area:
                out["from"] = area
            begin = ((mb.get("life-span") or {}).get("begin") or "")[:4]
            if begin.isdigit():
                out["since"] = int(begin)
            if mb.get("type"):
                out["type"] = mb["type"]            # Person, Group, Orchestra…
            tags = sorted(mb.get("tags") or [], key=lambda t: -int(t.get("count") or 0))
            genres = [t["name"] for t in tags if t.get("name") and int(t.get("count") or 0) > 0][:4]
            if genres:
                out["genres"] = genres
        self._offline(tried)
        if out:
            out["name"] = hit.get("name") if hit else name
        return out

    def wiki(self, name: str, tried: list | None = None) -> dict:
        """A short biography from Wikipedia, only if the article is about a musician or band."""
        for title in (f"{name} (band)", f"{name} (musician)", f"{name} (singer)", f"{name} (rapper)", name):
            s = self._try(self.WIKI + urllib.parse.quote(title.replace(" ", "_"), safe=""), None, tried)
            if not s or s.get("type") == "disambiguation" or not s.get("extract"):
                continue
            about = f"{s.get('description') or ''} {s['extract'][:300]}"
            if not MUSIC_WORDS.search(about):
                continue
            return {"bio": s["extract"].strip(),
                    "description": s.get("description") or "",
                    "picture": ((s.get("originalimage") or s.get("thumbnail") or {}).get("source") or ""),
                    "link": ((s.get("content_urls") or {}).get("desktop") or {}).get("page")
                            or f"https://en.wikipedia.org/wiki/{urllib.parse.quote(s.get('title', name).replace(' ', '_'))}"}
        return {}

    # ------------------------------------------------------------ covers
    def cover(self, artist: str, album: str = "", title: str = "") -> dict:
        """{'art': url, 'album': ..., 'year': ..., 'genre': ...} for a song or album, or {}."""
        if not artist or not (album or title):
            return {}
        tried: list = []
        if album:
            q = f'artist:"{artist}" album:"{album}"'
            d = self._try(f"{self.DEEZER}/search/album", {"q": q, "limit": 5}, tried)
            for a in d.get("data") or []:
                if same((a.get("artist") or {}).get("name", ""), artist) and same(a.get("title", ""), album):
                    return {"art": a.get("cover_xl") or a.get("cover_big") or "", "album": a.get("title", "")}
        else:
            d = self._try(f"{self.DEEZER}/search", {"q": f'artist:"{artist}" track:"{title}"', "limit": 5}, tried)
            for s in d.get("data") or []:
                al = s.get("album") or {}
                if same((s.get("artist") or {}).get("name", ""), artist) and same(s.get("title", ""), title) \
                        and al.get("cover_xl"):
                    return {"art": al["cover_xl"], "album": al.get("title", "")}
        it = self._try(self.ITUNES, {"term": f"{artist} {album or title}", "media": "music",
                                     "entity": "album" if album else "song", "limit": 5}, tried)
        for r in it.get("results") or []:
            name = r.get("collectionName", "") if album else r.get("trackName", "")
            if same(r.get("artistName", ""), artist) and same(name, album or title) and r.get("artworkUrl100"):
                return {"art": big_itunes(r["artworkUrl100"]), "album": r.get("collectionName", ""),
                        "year": (r.get("releaseDate") or "")[:4], "genre": r.get("primaryGenreName", "")}
        self._offline(tried)
        return {}


def short_number(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}".rstrip("0").rstrip(".") + "K"
    return str(n)


def facts(info: dict) -> str:
    """'Group from Manchester, since 1991 · rock, britpop · 2.3M fans'."""
    who = {"Group": "Band", "Person": "Artist", "Orchestra": "Orchestra", "Choir": "Choir"}.get(info.get("type", ""), "")
    first = " ".join(x for x in (who, f"from {info['from']}" if info.get("from") else "") if x)
    if info.get("since"):
        first = f"{first}, since {info['since']}" if first else f"Since {info['since']}"
    parts = [first[:1].upper() + first[1:] if first else ""]
    if info.get("genres"):
        parts.append(", ".join(info["genres"]))
    if info.get("fans"):
        parts.append(f"{short_number(info['fans'])} fans")
    return " · ".join(p for p in parts if p)
