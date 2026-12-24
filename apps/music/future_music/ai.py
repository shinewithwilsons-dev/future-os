"""Playlists made by the built-in offline AI (the same Ollama models the Orb uses), with no account or key.

You describe what you want ("upbeat songs for a road trip"). The AI suggests songs, and Future Music
finds each one in your own music first, then online. If the offline AI is off or not installed, a simple
built-in picker uses your library and search instead, so the button always does something useful.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path

from .info import norm, same
from .sources import Track

OLLAMA = os.environ.get("FUTURE_ORB_OLLAMA", "http://127.0.0.1:11434")
# best first; these are the models Future OS ships or offers in Control Centre
PREFER = ["qwen3:8b", "qwen3:4b", "qwen3:1.7b", "qwen3:0.6b"]

SYSTEM = ("You are a music curator. Suggest real, well-known songs that fit the request. "
          "Answer with JSON only, in this shape: "
          '{"name": "short playlist name", "songs": [{"title": "song title", "artist": "artist name"}]}. '
          "No numbering, no comments, no song twice.")

IDEAS = ["Upbeat songs for a road trip", "Calm music to focus", "90s rock classics", "Feel-good summer hits",
         "Songs like my liked songs", "Chilled Sunday morning", "Workout energy", "Christmas party"]


def ai_setting() -> str:
    """The Orb's offline AI switch (auto, on or off) from Control Centre."""
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    try:
        v = json.loads((Path(base) / "future-os" / "ai.json").read_text()).get("offline", "auto")
    except (OSError, ValueError, AttributeError):
        return "auto"
    return v if v in ("auto", "on", "off") else "auto"


def _post(url: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def _get(url: str, timeout: float) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def parse_songs(text: str) -> tuple[str, list[dict]]:
    """The playlist name and songs from the AI's answer. Copes with JSON, JSON in code fences, or plain lines."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    m = re.search(r"\{.*\}", text, re.S)
    name, songs = "", []
    if m:
        try:
            data = json.loads(m.group(0))
            name = str(data.get("name") or "").strip()
            for s in data.get("songs") or data.get("playlist") or []:
                if isinstance(s, dict) and s.get("title"):
                    songs.append({"title": str(s["title"]).strip(), "artist": str(s.get("artist") or "").strip()})
                elif isinstance(s, str) and s.strip():
                    songs.append(_line(s))
        except ValueError:
            pass
    if not songs:
        for line in text.splitlines():
            line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip().strip('"')
            if " - " in line or " by " in line:
                songs.append(_line(line))
    seen, out = set(), []
    for s in songs:
        k = (norm(s["title"]), norm(s["artist"]))
        if s["title"] and k not in seen:
            seen.add(k)
            out.append(s)
    return name, out


def _line(s: str) -> dict:
    s = s.strip().strip('"')
    if " by " in s:
        t, a = s.rsplit(" by ", 1)
        return {"title": t.strip(' "'), "artist": a.strip(' "')}
    if " - " in s:
        a, t = s.split(" - ", 1)
        return {"title": t.strip(' "'), "artist": a.strip(' "')}
    return {"title": s, "artist": ""}


def nice_name(prompt: str) -> str:
    p = re.sub(r"^(?:make|create|build|give)\s+(?:me\s+)?(?:a\s+)?(?:playlist\s+)?(?:of|for|with)?\s*", "",
               prompt.strip(), flags=re.I)
    p = p.strip(" .!?")
    return (p[:1].upper() + p[1:])[:60] if p else "AI playlist"


class PlaylistAI:
    def __init__(self, url: str = OLLAMA, post=_post, get=_get, setting=ai_setting) -> None:
        self.url = url.rstrip("/")
        self.post, self.get, self.setting = post, get, setting

    def model(self) -> str | None:
        """The best installed model, or None when the offline AI is off, not running or not installed."""
        if self.setting() == "off":
            return None
        try:
            names = [m.get("name", "") for m in self.get(self.url + "/api/tags", 3).get("models") or []]
        except Exception:
            return None
        have = set(names) | {n.removesuffix(":latest") for n in names}
        return next((m for m in PREFER if m in have), names[0] if names else None)

    def suggest(self, prompt: str, count: int = 20, mine: list[Track] = (), model: str | None = None) -> tuple[str, list[dict]]:
        model = model or self.model()
        if not model:
            raise RuntimeError("The offline AI isn't on")
        ask = f"Make a playlist of {count} songs: {prompt.strip()}"
        if mine:
            sample = "; ".join(f"{t.artist} - {t.title}" for t in mine[:30] if t.artist)
            if sample:
                ask += f"\nThe listener likes songs such as: {sample}. You may include some of these."
        body = {"model": model, "stream": False, "think": False, "format": "json", "keep_alive": "30m",
                "options": {"temperature": 0.7, "num_ctx": 4096, "num_predict": 60 * count + 200},
                "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": ask}]}
        reply = self.post(self.url + "/api/chat", body, 600)
        name, songs = parse_songs((reply.get("message") or {}).get("content") or "")
        return name or nice_name(prompt), songs[:count]


def match_local(song: dict, pool: list[Track]) -> Track | None:
    """The song in your own music, if it's there."""
    for t in pool:
        if same(t.title, song["title"]) and (not song.get("artist") or same(t.artist, song["artist"])):
            return t
    return None


def close(a: str, b: str) -> bool:
    """Most of the words of b are in a (for titles like "Song (Live at …)" or "Song - Remastered")."""
    wa, wb = set(norm(a).split()), set(norm(b).split())
    return bool(wb) and len(wa & wb) >= max(1, round(len(wb) * 0.75))


VARIANT = re.compile(r"type beat|instrumental|mash ?up|remix|\bcover\b|karaoke|\b8d\b|sped up|slowed|nightcore|"
                     r"reaction|tribute|bass boosted|\bmedley\b|\bmix\)|\[free\]|\bfree\b.*\bbeat\b|tutorial|lesson|pit view|fan ?cam|\bconcert\b|\blive (?:at|from|in)\b|\(live\)", re.I)


def song_like(h: Track, asked: str = "") -> bool:
    """A real song of normal length, not a beat, cover, remix or mash-up (unless that's what was asked for)."""
    if h.extra.get("folder") or h.extra.get("live"):
        return False
    if h.duration and not 90 <= h.duration <= 480:
        return False
    m = VARIANT.search(h.title)
    if m and not VARIANT.search(asked):
        return False
    return not (" / " in h.title and " / " not in asked)       # "Song A / Song B" mash-ups


def best_match(song: dict, hits: list[Track]) -> Track | None:
    """The search result that really is the song: a song's length (1–8 minutes), the right title, and the
    right artist if we can tell. Anything else (fan uploads with other titles, long mixes, videos that
    aren't songs) is skipped rather than added."""
    title, artist = song.get("title", ""), song.get("artist", "")
    ok = [h for h in hits if song_like(h, title)]
    for test in (lambda h: h.title.strip().lower() == title.strip().lower() and (not artist or same(h.artist, artist)),
                 lambda h: same(h.title, title) and (not artist or same(h.artist, artist) or close(h.artist, artist)),
                 lambda h: same(h.title, title) and artist and norm(artist) in norm(h.title + " " + h.artist),
                 lambda h: close(h.title, title) and (not artist or close(h.artist + " " + h.title, artist))):
        found = next((h for h in ok if test(h)), None)
        if found is not None:
            return found
    return None


def without_ai(prompt: str, count: int, mine: list[Track]) -> list[Track]:
    """The fallback picker: your songs whose title, artist, album or genre fit the words you typed."""
    words = [w for w in norm(prompt).split() if len(w) > 2 and w not in {
        "songs", "song", "music", "playlist", "make", "with", "for", "the", "and", "some", "like", "my", "from"}]
    scored = []
    for i, t in enumerate(mine):
        hay = norm(" ".join([t.title, t.artist, t.album, " ".join(t.extra.get("genres") or [])]))
        hits = sum(1 for w in words if w in hay)
        if hits:
            scored.append((-hits, i, t))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [t for _h, _i, t in scored][:count]
