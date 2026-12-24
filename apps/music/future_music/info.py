"""Artist pictures, album covers and artist information, from free public sources with no keys or accounts.

- Deezer's public catalogue API: artist photos, fan counts, album and song covers.
- Wikipedia's page summaries: a short biography (CC BY-SA, so the app links back to the article).
- MusicBrainz: where the artist is from, when they started, and genres.
- iTunes Search: album covers, genre and year, when Deezer has nothing.

Only the artist, album or song name is sent. Answers are cached by the app, so each is asked once.
"""
from __future__ import annotations

import re
import threading
import time
import urllib.error
import urllib.parse


INFO_TIMEOUT = 8      # seconds: these are extras, so never wait long for them


def _get_quick(url: str, params: dict | None = None):
    import json
    import urllib.request
    from .sources import UA
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=INFO_TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))

MUSIC_WORDS = re.compile(r"\b(band|singer|musician|rapper|group|dj|producer|songwriter|duo|trio|composer|"
                         r"artist|vocalist|guitarist|pianist|drummer|orchestra|ensemble|music|hip hop|rock|pop|"
                         r"choir|quartet|record)\b", re.I)


NOT_GENRES = {"seen live", "british", "english", "american", "uk", "usa", "french", "german", "canadian", "australian",
              "irish", "scottish", "welsh", "swedish", "dutch", "singer", "female vocalists", "male vocalists",
              "vocalist", "composer", "producer", "favorites", "favourites", "00s", "the netherlands"}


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

    def __init__(self, get=_get_quick, pause: float = 1.1) -> None:
        self.get = get
        self.pause = pause                  # MusicBrainz allows one request a second
        self._mb_lock = threading.Lock()
        self._mb_last = 0.0

    def _ask(self, url: str, params: dict | None):
        """One request, waiting and trying once more if a site says it's busy (429/503)."""
        if url.startswith(self.MB):
            with self._mb_lock:
                wait = self._mb_last + self.pause - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                self._mb_last = time.monotonic()
        try:
            return self.get(url, params)
        except urllib.error.HTTPError as e:
            if e.code != 429 or not self.pause or url.startswith(self.MB):   # MusicBrainz 503: try another day
                raise
            time.sleep(2 * self.pause)
            return self.get(url, params)

    def _try(self, url: str, params: dict | None = None, tried: list | None = None):
        """The answer, or {} if that site failed. tried collects True/False per call, so callers can tell
        "nothing found" (save it) from "no internet" (try again later)."""
        try:
            res = self._ask(url, params) or {}
            ok = True
        except urllib.error.HTTPError as e:
            res, ok = {}, e.code == 404         # "no such page" is an answer, not a failure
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
            out["picture"] = hit.get("picture_big") or hit.get("picture_xl") or ""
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
        mb_tried: list = []
        m = self._try(f"{self.MB}/artist", {"query": f'artist:"{name}"', "fmt": "json", "limit": 3}, mb_tried)
        tried += mb_tried
        if mb_tried and not mb_tried[0]:
            out["partial"] = True            # MusicBrainz was busy: the app asks again after a day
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
            genres = [t["name"] for t in tags if t.get("name") and int(t.get("count") or 0) > 0
                      and t["name"].lower() not in NOT_GENRES][:4]
            if genres:
                out["genres"] = genres
        self._offline(tried)
        if out:
            out["name"] = hit.get("name") if hit else name
        return out

    def wiki(self, name: str, tried: list | None = None) -> dict:
        """A short biography from Wikipedia, only if the article is about a musician or band."""
        for title in (name, f"{name} (band)", f"{name} (musician)", f"{name} (singer)"):
            s = self._try(self.WIKI + urllib.parse.quote(title.replace(" ", "_"), safe=""), None, tried)
            if not s or s.get("type") == "disambiguation" or not s.get("extract"):
                continue
            about = f"{s.get('description') or ''} {s['extract'][:300]}"
            if not MUSIC_WORDS.search(about):
                continue
            return {"bio": s["extract"].strip(),
                    "description": s.get("description") or "",
                    "picture": ((s.get("thumbnail") or s.get("originalimage") or {}).get("source") or ""),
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
            d = self._try(f"{self.DEEZER}/search/album", {"q": f"{artist} {album}", "limit": 10}, tried)
            for a in d.get("data") or []:
                if same((a.get("artist") or {}).get("name", ""), artist) and same(a.get("title", ""), album):
                    return {"art": a.get("cover_big") or a.get("cover_xl") or "", "album": a.get("title", "")}
        else:
            d = self._try(f"{self.DEEZER}/search", {"q": f"{artist} {title}", "limit": 10}, tried)
            for s in d.get("data") or []:
                al = s.get("album") or {}
                if same((s.get("artist") or {}).get("name", ""), artist) and same(s.get("title", ""), title) \
                        and (al.get("cover_big") or al.get("cover_xl")):
                    return {"art": al.get("cover_big") or al["cover_xl"], "album": al.get("title", "")}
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
