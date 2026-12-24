"""Your music on this PC: liked songs, playlists, history and downloads, in one SQLite file."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

from .sources import Track


def data_dir() -> Path:
    d = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "future-os" / "music"
    d.mkdir(parents=True, exist_ok=True)
    return d


def music_dir() -> Path:
    import subprocess
    try:
        out = subprocess.run(["xdg-user-dir", "MUSIC"], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        out = ""
    p = Path(out) if out and out != str(Path.home()) else Path.home() / "Music"
    return p


def downloads_dir() -> Path:
    return music_dir() / "Future Music"


SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (key TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS liked (key TEXT PRIMARY KEY, added REAL NOT NULL);
CREATE TABLE IF NOT EXISTS playlists (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS items (playlist INTEGER NOT NULL, pos INTEGER NOT NULL, key TEXT NOT NULL,
                                  PRIMARY KEY (playlist, pos));
CREATE TABLE IF NOT EXISTS history (at REAL NOT NULL, key TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS downloads (key TEXT PRIMARY KEY, path TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS info (key TEXT PRIMARY KEY, data TEXT NOT NULL, at REAL NOT NULL);
"""


class Library:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "library.db"
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)
        self.db.commit()

    # tracks
    def remember(self, t: Track) -> None:
        self.db.execute("INSERT OR REPLACE INTO tracks VALUES (?, ?)", (t.key, json.dumps(t.to_dict())))

    def track(self, key: str) -> Track | None:
        row = self.db.execute("SELECT data FROM tracks WHERE key=?", (key,)).fetchone()
        return Track.from_dict(json.loads(row[0])) if row else None

    def _tracks(self, keys) -> list[Track]:
        return [t for t in (self.track(k) for k in keys) if t]

    # liked
    def is_liked(self, t: Track) -> bool:
        return self.db.execute("SELECT 1 FROM liked WHERE key=?", (t.key,)).fetchone() is not None

    def like(self, t: Track, on: bool = True) -> None:
        if on:
            self.remember(t)
            self.db.execute("INSERT OR IGNORE INTO liked VALUES (?, ?)", (t.key, time.time()))
        else:
            self.db.execute("DELETE FROM liked WHERE key=?", (t.key,))
        self.db.commit()

    def liked(self, source: str | None = None) -> list[Track]:
        keys = [r[0] for r in self.db.execute("SELECT key FROM liked ORDER BY added DESC")]
        out = self._tracks(keys)
        return [t for t in out if t.source == source] if source else out

    # playlists
    def playlists(self) -> list[tuple[int, str, int]]:
        return [(i, n, c) for i, n, c in self.db.execute(
            "SELECT p.id, p.name, (SELECT COUNT(*) FROM items WHERE playlist=p.id) FROM playlists p ORDER BY p.name COLLATE NOCASE")]

    def new_playlist(self, name: str, tracks: list[Track] = ()) -> int:
        cur = self.db.execute("INSERT INTO playlists (name, created) VALUES (?, ?)", (name.strip() or "Playlist", time.time()))
        pid = cur.lastrowid
        self.add(pid, list(tracks))
        return pid

    def rename_playlist(self, pid: int, name: str) -> None:
        self.db.execute("UPDATE playlists SET name=? WHERE id=?", (name.strip() or "Playlist", pid))
        self.db.commit()

    def delete_playlist(self, pid: int) -> None:
        self.db.execute("DELETE FROM items WHERE playlist=?", (pid,))
        self.db.execute("DELETE FROM playlists WHERE id=?", (pid,))
        self.db.commit()

    def playlist_name(self, pid: int) -> str:
        row = self.db.execute("SELECT name FROM playlists WHERE id=?", (pid,)).fetchone()
        return row[0] if row else ""

    def playlist(self, pid: int) -> list[Track]:
        keys = [r[0] for r in self.db.execute("SELECT key FROM items WHERE playlist=? ORDER BY pos", (pid,))]
        return self._tracks(keys)

    def add(self, pid: int, tracks: list[Track]) -> None:
        row = self.db.execute("SELECT COALESCE(MAX(pos), -1) FROM items WHERE playlist=?", (pid,)).fetchone()
        pos = row[0] + 1
        for t in tracks:
            if t.extra.get("folder"):
                continue          # albums and shows aren't songs
            self.remember(t)
            self.db.execute("INSERT INTO items VALUES (?, ?, ?)", (pid, pos, t.key))
            pos += 1
        self.db.commit()

    def set_order(self, pid: int, tracks: list[Track]) -> None:
        self.db.execute("DELETE FROM items WHERE playlist=?", (pid,))
        self.db.commit()
        self.add(pid, tracks)

    def remove_at(self, pid: int, index: int) -> None:
        tracks = self.playlist(pid)
        if 0 <= index < len(tracks):
            del tracks[index]
            self.set_order(pid, tracks)

    # history
    def played(self, t: Track) -> None:
        self.remember(t)
        self.db.execute("INSERT INTO history VALUES (?, ?)", (time.time(), t.key))
        self.db.execute("DELETE FROM history WHERE at < ?", (time.time() - 365 * 86400,))
        self.db.commit()

    def recent(self, limit: int = 30) -> list[Track]:
        keys = [r[0] for r in self.db.execute(
            "SELECT key FROM history GROUP BY key ORDER BY MAX(at) DESC LIMIT ?", (limit,))]
        return self._tracks(keys)

    def most_played(self, limit: int = 30) -> list[Track]:
        keys = [r[0] for r in self.db.execute(
            "SELECT key FROM history WHERE key NOT LIKE 'radio:%' GROUP BY key ORDER BY COUNT(*) DESC, MAX(at) DESC LIMIT ?",
            (limit,))]
        return self._tracks(keys)

    def clear_history(self) -> None:
        self.db.execute("DELETE FROM history")
        self.db.commit()

    # smart playlists, built from what is kept on this PC only
    SMART = ("most", "added", "lately", "liked-month")

    def smart(self, which: str, local: list[Track] = (), limit: int = 100) -> list[Track]:
        now = time.time()
        if which == "most":
            return self.most_played(limit)
        if which == "liked-month":
            keys = [r[0] for r in self.db.execute("SELECT key FROM liked WHERE added > ? ORDER BY added DESC",
                                                  (now - 30 * 86400,))]
            return self._tracks(keys)[:limit]
        if which == "lately":       # songs played at least twice before, but not in the last 30 days
            keys = [r[0] for r in self.db.execute(
                "SELECT key FROM history WHERE key NOT LIKE 'radio:%' GROUP BY key "
                "HAVING MAX(at) < ? AND COUNT(*) >= 2 ORDER BY COUNT(*) DESC LIMIT ?", (now - 30 * 86400, limit))]
            return self._tracks(keys)
        if which == "added":        # your files and downloads, newest first
            dated: dict[str, tuple[float, Track]] = {}
            for t in local:
                try:
                    dated[t.key] = (os.path.getmtime(t.ref), t)
                except OSError:
                    pass
            for key, path in self.db.execute("SELECT key, path FROM downloads").fetchall():
                t = self.track(key)
                try:
                    if t:
                        dated[key] = (os.path.getmtime(path), t)
                except OSError:
                    pass
            return [t for _d, t in sorted(dated.values(), key=lambda x: -x[0])][:limit]
        return []

    # downloads
    def download_paths(self) -> list[tuple[str, Path]]:
        return [(k, Path(p)) for k, p in self.db.execute("SELECT key, path FROM downloads").fetchall()]

    def downloads_size(self) -> int:
        total = 0
        for _k, p in self.download_paths():
            try:
                total += p.stat().st_size
            except OSError:
                pass
        return total

    def downloaded(self, t: Track) -> Path | None:
        row = self.db.execute("SELECT path FROM downloads WHERE key=?", (t.key,)).fetchone()
        if row and Path(row[0]).exists():
            return Path(row[0])
        return None

    def mark_downloaded(self, t: Track, path: Path) -> None:
        self.remember(t)
        self.db.execute("INSERT OR REPLACE INTO downloads VALUES (?, ?)", (t.key, str(path)))
        self.db.commit()

    # settings
    def get(self, name: str, default=None):
        row = self.db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, name: str, value) -> None:
        self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, json.dumps(value)))
        self.db.commit()

    # pictures and information found online (artist photos, bios, covers), kept so each is asked once
    def info(self, key: str, max_days: float = 30) -> dict | None:
        """The saved answer for key, or None if there isn't one or it's older than max_days."""
        row = self.db.execute("SELECT data, at FROM info WHERE key=?", (key,)).fetchone()
        if not row or time.time() - row[1] > max_days * 86400:
            return None
        return json.loads(row[0])

    def set_info(self, key: str, data: dict) -> None:
        self.db.execute("INSERT OR REPLACE INTO info VALUES (?, ?, ?)", (key, json.dumps(data), time.time()))
        self.db.commit()

    def infos(self, prefix: str, max_days: float = 30) -> dict[str, dict]:
        rows = self.db.execute("SELECT key, data FROM info WHERE key LIKE ? AND at > ?",
                               (prefix.replace("%", "") + "%", time.time() - max_days * 86400))
        return {k: json.loads(d) for k, d in rows}

    def close(self) -> None:
        self.db.commit()
        self.db.close()
