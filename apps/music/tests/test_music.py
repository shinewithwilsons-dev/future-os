import os
import random
import wave
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from future_music.library import Library
from future_music.queue import ALL, ONE, OFF, Queue
from future_music.sources import Lyrics, Online, Radio, Track, line_at, parse_lrc, scan, split_title


def T(n, src="online"):
    return Track(src, f"id{n}", f"Song {n}", "Artist", "", 180)


# ---------------------------------------------------------------- titles and lyrics
def test_split_title():
    assert split_title("Daft Punk - One More Time (Official Video)", "DaftPunkVEVO") == ("Daft Punk", "One More Time")
    assert split_title("Bohemian Rhapsody [Remastered 2011]", "Queen - Topic") == ("Queen", "Bohemian Rhapsody")
    assert split_title("Just a title", "") == ("", "Just a title")


def test_lrc_parse_and_line_at():
    lines = parse_lrc("[00:01.00] one\n[00:05.50]two\n[01:00.00][01:10.00] chorus\nno stamp")
    assert [l[1] for l in lines] == ["one", "two", "chorus", "chorus"]
    assert lines[1][0] == 5.5 and lines[3][0] == 70.0
    assert line_at(lines, 0.2) == -1
    assert line_at(lines, 1.0) == 0
    assert line_at(lines, 30) == 1
    assert line_at(lines, 65) == 2


def test_lyrics_prefers_exact_then_search():
    calls = []

    def get(url, params=None):
        calls.append(url)
        if url.endswith("/get"):
            raise OSError("404")
        return [{"duration": 300, "plainLyrics": "far"}, {"duration": 181, "syncedLyrics": "[00:01.00] near"}]
    res = Lyrics(get).find(T(1))
    assert calls[0].endswith("/get") and calls[1].endswith("/search")
    assert res["synced"] == [(1.0, "near")]
    assert Lyrics(get).find(Track("radio", "http://x", "Station")) == {}


# ---------------------------------------------------------------- online, with a fake yt-dlp
class FakeYDL:
    last_opts = None

    def __init__(self, opts):
        FakeYDL.last_opts = opts
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, what, download=False):
        if what.startswith("ytsearch"):
            return {"entries": [
                {"id": "abc", "title": "Artist A - Tune (Official Audio)", "channel": "ArtistAVEVO", "duration": 200},
                {"id": "long", "title": "10 hour mix", "channel": "x", "duration": 36000},
                {"id": "UCchan", "title": "A channel", "ie_key": "YoutubeTab", "url": "https://www.youtube.com/channel/UCchan"},
                {"id": "live1", "title": "Lofi radio", "channel": "Lofi", "live_status": "is_live"},
            ]}
        if "list=" in what:
            return {"title": "Road trip", "entries": [{"id": "p1", "title": "X - One", "duration": 100},
                                                      {"id": "p2", "title": "Two", "channel": "Y - Topic", "duration": 90}]}
        if download:
            out = Path(self.opts["outtmpl"].replace("%(ext)s", "m4a"))
            out.write_bytes(b"audio")
            return {"id": what}
        return {"url": "https://example.invalid/audio.m4a", "http_headers": {"User-Agent": "x"}}


def test_online_search_playlist_stream_download(tmp_path):
    o = Online(FakeYDL)
    res = o.search("tune")
    assert [t.ref for t in res] == ["abc", "live1"]          # long mixes and channels are left out
    assert res[0].artist == "Artist A" and res[0].title == "Tune" and res[0].duration == 200
    assert res[1].extra["live"] and res[1].duration == 0
    assert FakeYDL.last_opts["extract_flat"] == "in_playlist"
    name, tracks = o.playlist("https://www.youtube.com/playlist?list=PL1")
    assert name == "Road trip" and [(t.artist, t.title) for t in tracks] == [("X", "One"), ("Y", "Two")]
    url, headers = o.stream(res[0])
    assert url.endswith("audio.m4a") and FakeYDL.last_opts["format"].startswith("bestaudio")
    path = o.download(res[0], tmp_path / "dl")
    assert path.name == "Artist A - Tune.m4a" and path.exists()
    assert o.search("   ") == []


# ---------------------------------------------------------------- radio
def test_radio_parses_and_skips_bad_urls():
    seen = {}

    def get(url, params=None):
        seen["url"], seen["params"] = url, params
        return [{"name": "Jazz FM", "url_resolved": "https://s/jazz", "country": "UK", "tags": "jazz,smooth,soul,x",
                 "bitrate": 128, "stationuuid": "u1", "favicon": "https://s/i.png"},
                {"name": "Broken", "url": "rtsp://nope"}]
    st = Radio(get, base="https://r").search(tag="jazz", country="GB")
    assert len(st) == 1 and st[0].title == "Jazz FM" and st[0].artist == "UK · jazz, smooth, soul · 128 kbps"
    assert seen["params"]["tag"] == "jazz" and seen["params"]["countrycode"] == "GB"
    Radio(get, base="https://r").top(10)
    assert seen["url"] == "https://r/json/stations/topclick/10"


# ---------------------------------------------------------------- local files
def _wav(p: Path, secs=1):
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * 8000 * secs)


def test_scan_local(tmp_path):
    (tmp_path / "a").mkdir()
    _wav(tmp_path / "a" / "Zed - Last.wav", 2)
    _wav(tmp_path / "First.wav")
    (tmp_path / "notes.txt").write_text("x")
    (tmp_path / ".hidden").mkdir()
    _wav(tmp_path / ".hidden" / "skip.wav")
    found = scan([tmp_path, tmp_path / "missing"])
    assert [(t.artist, t.title) for t in found] == [("", "First"), ("Zed", "Last")]
    assert found[1].duration == 2 and found[1].source == "local"


# ---------------------------------------------------------------- library
def test_library(tmp_path):
    lib = Library(tmp_path / "lib.db")
    a, b, c = T(1), T(2), T(3, "radio")
    lib.like(a)
    lib.like(c)
    assert lib.is_liked(a) and [t.ref for t in lib.liked()] == ["id3", "id1"]
    assert [t.ref for t in lib.liked("online")] == ["id1"]
    lib.like(a, False)
    assert not lib.is_liked(a)
    pid = lib.new_playlist("Mix", [a, b])
    lib.add(pid, [c])
    assert [t.ref for t in lib.playlist(pid)] == ["id1", "id2", "id3"]
    lib.remove_at(pid, 1)
    assert [t.ref for t in lib.playlist(pid)] == ["id1", "id3"]
    assert lib.playlists() == [(pid, "Mix", 2)]
    lib.rename_playlist(pid, "Road")
    assert lib.playlist_name(pid) == "Road"
    for t in (a, b, a, c, a):
        lib.played(t)
    assert [t.ref for t in lib.recent()] == ["id1", "id3", "id2"]
    assert [t.ref for t in lib.most_played()][0] == "id1"
    assert "id3" not in [t.ref for t in lib.most_played()]       # radio isn't a "most played" song
    f = tmp_path / "a.m4a"
    f.write_bytes(b"x")
    lib.mark_downloaded(a, f)
    assert lib.downloaded(a) == f
    f.unlink()
    assert lib.downloaded(a) is None
    lib.set("volume", 0.5)
    assert lib.get("volume") == 0.5 and lib.get("nope", 1) == 1
    lib.delete_playlist(pid)
    assert lib.playlists() == []
    lib.close()
    again = Library(tmp_path / "lib.db")
    assert [t.ref for t in again.liked()] == ["id3"]


# ---------------------------------------------------------------- queue
def test_queue_order_repeat_shuffle():
    q = Queue(random.Random(1))
    songs = [T(i) for i in range(5)]
    assert q.play(songs, 2).ref == "id2"
    assert q.next().ref == "id3" and q.next().ref == "id4"
    assert q.next() is None                       # end, repeat off
    q.repeat = ALL
    assert q.next().ref == "id0"
    q.repeat = ONE
    assert q.next(auto=True).ref == "id0"          # a finished song plays again
    assert q.next().ref == "id1"                   # but Next still moves on
    assert q.previous().ref == "id0"
    q.repeat = OFF
    q.add_next([T(9)])
    assert q.upcoming()[0].ref == "id9"
    q.add([T(8)])
    assert q.upcoming()[-1].ref == "id8"
    q.remove_upcoming(0)
    assert q.upcoming()[0].ref == "id1"
    q.move_upcoming(len(q.upcoming()) - 1, 0)
    assert q.upcoming()[0].ref == "id8"
    assert q.jump(1).ref == "id1"
    q.set_shuffle(True)
    assert q.current.ref == "id1"
    up = [t.ref for t in q.upcoming()]
    assert sorted(up) == ["id2", "id3", "id4"]
    q.set_shuffle(False)
    assert q.current.ref == "id1" and [t.ref for t in q.upcoming()] == ["id2", "id3", "id4", "id8"]
    q.clear_upcoming()
    assert q.upcoming() == [] and q.next() is None
    assert q.cycle_repeat() == ALL and q.cycle_repeat() == ONE and q.cycle_repeat() == OFF


def test_queue_shuffle_play_starts_at_chosen_song():
    q = Queue(random.Random(3))
    q.shuffle = True
    songs = [T(i) for i in range(6)]
    assert q.play(songs, 4).ref == "id4"
    assert sorted(t.ref for t in q.upcoming()) == ["id0", "id1", "id2", "id3", "id5"]
    assert Queue().play([]) is None


# ---------------------------------------------------------------- the window, offscreen
class FakePlayerYDL(FakeYDL):
    pass


def test_window_smoke(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from PySide6.QtWidgets import QApplication
    from future_music.app import Art, MusicWindow
    monkeypatch.setattr(Art, "_load", lambda self, src: None)
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib.db")

    def radio_get(url, params=None):
        return [{"name": "Test FM", "url_resolved": "https://s/t", "country": "UK"}]

    def lyr_get(url, params=None):
        return {"syncedLyrics": "[00:00.50] hello\n[00:02.00] world", "plainLyrics": "hello\nworld", "duration": 200}
    music = tmp_path / "Music"
    music.mkdir()
    _wav(music / "Local - Song.wav")
    w = MusicWindow(lib, Online(FakeYDL), Radio(radio_get, base="https://r"), Lyrics(lyr_get), [music])
    w.show()

    def wait(cond, ms=3000):
        import time
        end = time.time() + ms / 1000
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.01)
        return cond()

    assert wait(lambda: len(w.local) == 1)
    w.search("tune")
    assert wait(lambda: len(w.search_list.tracks) == 2)
    w.play_list(w.search_list.tracks, 0)
    assert w.player.track.ref == "abc" and w.now_title.text() == "Tune"
    assert wait(lambda: len(w.lyric_lines) == 2)
    w._on_position(2.5, 200)
    assert w.lyric_at == 1
    w.toggle_like()
    assert lib.is_liked(w.player.track) and w.like_btn.text() == "♥"
    w.go("liked")
    assert len(w.pages["liked"].list.tracks) == 1
    w.go("radio")
    assert wait(lambda: len(w.radio_list.tracks) == 1)
    pid = lib.new_playlist("Mine", w.search_list.tracks)
    w.refresh_playlists()
    w.go(f"pl:{pid}")
    assert len(w.pages["playlist"].list.tracks) == 2
    w.queue.add([w.local[0]])
    w._show_queue()
    assert w.queue_view.count() >= 1
    w.go("home")
    assert len(w.recent_cards.tracks) >= 1
    w.close()
