import os
import random
import wave
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from future_music.library import Library
from future_music.queue import ALL, ONE, OFF, Queue
from future_music.sources import (Archive, Lyrics, Online, Podcasts, Radio, Track, download_url, line_at, parse_feed,
                                  parse_lrc, scan, split_title)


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


def archive_get(url, params=None):
    if "advancedsearch" in url:
        assert "mediatype%3Aaudio" in url
        return {"response": {"docs": [{"identifier": "band2020", "title": "Live at the Park", "creator": "The Band",
                                        "year": "2020"}]}}
    return {"metadata": {"creator": "The Band"}, "files": [
        {"name": "02 Second.mp3", "source": "original", "track": "2", "title": "Second", "length": "3:05"},
        {"name": "01 First.mp3", "source": "original", "track": "1/9", "title": "First", "length": "200.5"},
        {"name": "01 First_vbr.mp3", "source": "derivative", "format": "VBR MP3", "track": "1"},
        {"name": "01 First.flac", "source": "original"}, {"name": "cover.jpg"}]}


def pod_get(url, params=None):
    return {"results": [{"collectionName": "Science Hour", "artistName": "Radio Folk", "feedUrl": "https://f/rss",
                         "artworkUrl600": "https://f/a.jpg", "primaryGenreName": "Science"},
                        {"collectionName": "No feed"}]}


FEED = b"""<?xml version="1.0"?><rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>
<title>Science Hour</title><itunes:author>Radio Folk</itunes:author><itunes:image href="https://f/show.jpg"/>
<item><title>Ep 2: Stars</title><enclosure url="https://f/2.mp3" type="audio/mpeg"/><itunes:duration>01:02:03</itunes:duration>
<pubDate>Mon, 21 Dec 2026 08:00:00 GMT</pubDate></item>
<item><title>Ep 1: Atoms</title><enclosure url="https://f/1.mp3"/><itunes:duration>1800</itunes:duration></item>
<item><title>No audio</title></item></channel></rss>"""


def test_archive_and_podcasts():
    a = Archive(archive_get)
    albums = a.search("band")
    assert albums[0].extra["folder"] and albums[0].artist == "The Band" and albums[0].album == "2020"
    songs = a.open(albums[0])
    assert [t.title for t in songs] == ["First", "Second"]
    assert songs[0].ref.endswith("/band2020/01%20First_vbr.mp3") and songs[0].duration == 200
    assert songs[1].duration == 185 and songs[1].album == "Live at the Park"
    p = Podcasts(pod_get, lambda url: FEED)
    shows = p.search("science")
    assert len(shows) == 1 and shows[0].ref == "https://f/rss"
    eps = p.open(shows[0])
    assert [(e.title, e.duration) for e in eps] == [("Ep 2: Stars", 3723), ("Ep 1: Atoms", 1800)]
    assert eps[0].art == "https://f/show.jpg" and eps[0].album == "Science Hour"
    assert parse_feed(b"<rss></rss>") == []


def test_download_url(tmp_path, monkeypatch):
    import io
    import urllib.request

    class R(io.BytesIO):
        headers = {"Content-Length": "5"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: R(b"hello"))
    seen = []
    out = download_url(Track("podcast", "https://f/ep.mp3?x=1", "Ep: 1", "Show"), tmp_path, seen.append)
    assert out.name == "Show - Ep 1.mp3" and out.read_bytes() == b"hello" and seen[-1] == 1.0


def test_youtube_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from PySide6.QtWidgets import QApplication
    from future_music.app import Art, MusicWindow
    monkeypatch.setattr(Art, "_load", lambda self, src: None)
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib.db")
    w = MusicWindow(lib, Online(FakeYDL), Radio(lambda u, p=None: [], base="https://r"), Lyrics(lambda u, p=None: {}),
                    [tmp_path], Archive(archive_get), Podcasts(pod_get, lambda url: FEED), engines=fake_engines(),
                    mpris=False)
    assert w.youtube_on() and w.yt_action.isChecked()             # on by default (John's choice)
    w.set_youtube(False)
    assert not w.youtube_on()
    w.search("tune")
    import time
    end = time.time() + 3
    while time.time() < end and len(w.search_list.tracks) < 1:
        app.processEvents()
        time.sleep(0.01)
    assert [t.source for t in w.search_list.tracks] == ["archive"]     # no YouTube results
    msgs = []
    w.player.message.connect(msgs.append)
    w.player.load(Track("online", "abc", "Tune"))
    assert any("turned off" in m for m in msgs)
    w.close()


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
    lib.set("youtube", True)
    _wav(music / "Local - Song.wav")
    w = MusicWindow(lib, Online(FakeYDL), Radio(radio_get, base="https://r"), Lyrics(lyr_get), [music],
                    Archive(archive_get), Podcasts(pod_get, lambda url: FEED), engines=fake_engines(), mpris=False)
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
    assert wait(lambda: len(w.search_list.tracks) == 3)          # 2 from YouTube + 1 free album
    assert w.search_list.tracks[-1].extra.get("folder")
    w.play_list(w.search_list.tracks, 2)                          # double-clicking an album opens it
    assert wait(lambda: len(w.pages["folder"].list.tracks) == 2)
    assert w.pages["folder"].title_label.text() == "Live at the Park"
    w.toggle_follow()
    assert any(n == "Live at the Park" for _i, n, _c in lib.playlists())
    w.pod_search("science")
    assert wait(lambda: len(w.pod_list.tracks) == 1)
    w.play_list(w.pod_list.tracks, 0)
    assert wait(lambda: len(w.pages["folder"].list.tracks) == 2)
    w.toggle_follow()
    assert [t.title for t in w.followed()] == ["Science Hour"]
    w.search("tune")
    assert wait(lambda: len(w.search_list.tracks) == 3)
    w.play_list(w.search_list.tracks, 0)
    assert w.player.track.ref == "abc" and w.now_title.text() == "Tune"
    assert wait(lambda: len(w.lyric_lines) == 2)
    w._on_position(2.5, 200)
    assert w.lyric_at == 1
    w.toggle_like()
    assert lib.is_liked(w.player.track) and w.like_btn.isChecked()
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


# ---------------------------------------------------------------- sound engine, media keys, crossfade, radio, artist
def fake_engines():
    from future_music.engine import Engine

    class FakeEngine(Engine):
        has_filters = True

        def __init__(self):
            super().__init__()
            self.url, self.vol, self.af, self.on, self.pos = "", 1.0, "", False, 0.0

        def load(self, url, headers=None, start=True):
            self.url, self.on = url, start
            self.playing.emit(start)

        def play(self):
            self.on = True
            self.playing.emit(True)

        def pause(self):
            self.on = False
            self.playing.emit(False)

        def stop(self):
            self.url, self.on = "", False

        def seek(self, sec):
            self.pos = sec

        def time(self):
            return self.pos

        def is_playing(self):
            return self.on

        def set_volume(self, v):
            self.vol = v

        def set_filters(self, af):
            self.af = af
    return FakeEngine(), FakeEngine()


def test_filter_chain_and_presets():
    from future_music.engine import BANDS, PRESETS, filter_chain
    assert filter_chain([0] * len(BANDS), False) == ""
    assert all(len(g) == len(BANDS) for g in PRESETS.values())
    af = filter_chain(PRESETS["Bass boost"], True)
    assert af.startswith("lavfi=[") and "equalizer=f=31" in af and "dynaudnorm" in af and "alimiter" in af


def test_mpv_engine_plays_with_filters(tmp_path):
    pytest.importorskip("mpv")
    from PySide6.QtCore import QCoreApplication
    from future_music.engine import MpvEngine, PRESETS, filter_chain
    app = QCoreApplication.instance() or QCoreApplication([])
    try:
        e = MpvEngine(ao="null")
    except Exception as err:          # no libmpv here
        pytest.skip(str(err))
    _wav(tmp_path / "a.wav")
    ended = []
    e.ended.connect(lambda: ended.append(1))
    e.set_filters(filter_chain(PRESETS["Rock"], True))
    e.load(str(tmp_path / "a.wav"))
    import time
    end = time.time() + 8
    while time.time() < end and not ended:
        app.processEvents()
        time.sleep(0.02)
    e.close()
    assert ended


def test_mpris_handle():
    from future_music.mpris import Mpris, PLAYER, PROPS, ROOT
    m = Mpris()
    got = []
    m.command.connect(lambda c, a: got.append((c, a)))
    m.set_track(Track("online", "abc", "Tune", "Artist A", "", 200), 200, "https://x/a.jpg")
    m.update(status="Playing")
    sig, (props,) = m.handle(PROPS, "GetAll", (PLAYER,))
    assert props["PlaybackStatus"] == ("s", "Playing")
    assert props["Metadata"][1]["xesam:title"] == ("s", "Tune")
    assert props["Metadata"][1]["mpris:length"] == ("x", 200_000_000)
    assert m.handle(PROPS, "Get", (ROOT, "Identity"))[1] == (("s", "Future Music"),)
    m.handle(PLAYER, "PlayPause")
    m.handle(PLAYER, "Next")
    m.handle(PLAYER, "Seek", (5_000_000,))
    m.handle(PROPS, "Set", (PLAYER, "Volume", ("d", 1.5)))
    m.handle(PROPS, "Set", (PLAYER, "LoopStatus", ("s", "Track")))
    assert got == [("toggle", None), ("next", None), ("seek_by", 5.0), ("volume", 1.0), ("loop", "one")]
    assert m.update(status="Playing") == {}                      # nothing changed, nothing sent
    with pytest.raises(KeyError):
        m.handle(PLAYER, "Nope")


def test_crossfade_radio_autoplay_artist(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from PySide6.QtWidgets import QApplication
    from future_music.app import Art, MusicWindow
    monkeypatch.setattr(Art, "_load", lambda self, src: None)
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib.db")
    lib.set("sound", {"preset": "Rock", "gains": [4, 3, 2, 0, -1, -1, 0, 2, 3, 4], "even": True, "crossfade": 6})
    engines = fake_engines()
    w = MusicWindow(lib, Online(FakeYDL), Radio(lambda u, p=None: [], base="https://r"), Lyrics(lambda u, p=None: {}),
                    [tmp_path], Archive(archive_get), Podcasts(pod_get, lambda url: FEED), engines=engines, mpris=False)

    def wait(cond, ms=3000):
        import time
        end = time.time() + ms / 1000
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.01)
        return cond()

    assert "equalizer" in engines[0].af and engines[0].af == engines[1].af and w.crossfade_secs == 6
    a = Track("archive", "https://a/1.mp3", "One", "Band", "", 200)
    b = Track("archive", "https://a/2.mp3", "Two", "Band", "", 200)
    w.play_list([a, b], 0, shuffle=False)
    assert engines[0].url == "https://a/1.mp3"
    w._on_position(100, 200)
    assert w.player.track is a                                     # too early to fade
    w._on_position(195, 200)
    assert w.player.track is b and w.player.fading and engines[1].url == "https://a/2.mp3"
    assert w.queue.current is b and w.player.cur is engines[1]
    assert wait(lambda: not w.player.fading, 8000)
    assert engines[0].url == "" and abs(engines[1].vol - w.player.vol) < 1e-6
    # autoplay: the last song in the queue brings in songs like it
    assert wait(lambda: len(w.queue.upcoming()) == 2)
    assert [t.ref for t in w.queue.upcoming()] == ["p1", "p2"]
    # song radio from a menu
    w.song_radio(Track("online", "abc", "Tune", "Artist A"))
    assert wait(lambda: w.player.track and w.player.track.ref == "abc")
    assert [t.ref for t in w.queue.upcoming()][:2] == ["p1", "p2"]
    # artist page: songs from search, plus the local and free albums
    w.open_artist("Artist A")
    assert wait(lambda: len(w.pages["artist"].list.tracks) >= 1)
    assert w.pages["artist"].title_label.text() == "Artist A"
    # desktop media keys
    w._remote("volume", 0.3)
    assert w.volume.value() == 30
    w._remote("loop", "one")
    assert w.queue.repeat == ONE
    w._remote("pause", None)
    assert not w.player.is_playing()
    w.close()


# ---------------------------------------------------------------- 0.3: playlist files, smart playlists, sleep, mini, keep, Orb
def test_m3u_round_trip(tmp_path):
    from future_music.sources import parse_m3u, write_m3u
    _wav(tmp_path / "a.wav")
    text = ("#EXTM3U\n#EXTINF:200,Artist A - Tune\nhttps://www.youtube.com/watch?v=abcdefghijk\n"
            "#EXTINF:-1,Live set\nhttps://archive.org/download/x/set.mp3\na.wav\nmissing.mp3\n")
    ts = parse_m3u(text, tmp_path)
    assert [t.source for t in ts] == ["online", "archive", "local"]
    assert ts[0].ref == "abcdefghijk" and ts[0].artist == "Artist A" and ts[0].duration == 200
    again = parse_m3u(write_m3u(ts), tmp_path)
    assert [t.key for t in again] == [t.key for t in ts]


def test_smart_playlists(tmp_path, monkeypatch):
    import time as _t
    lib = Library(tmp_path / "lib.db")
    a, b, c = (Track("online", r, r.upper()) for r in ("a", "b", "c"))
    now = _t.time()
    for when, t in [(now - 60 * 86400, a), (now - 59 * 86400, a), (now, b), (now, b), (now, b), (now, c)]:
        lib.remember(t)
        lib.db.execute("INSERT INTO history VALUES (?, ?)", (when, t.key))
    lib.like(c)
    lib.db.execute("INSERT INTO liked VALUES (?, ?)", (a.key, now - 90 * 86400))
    f = tmp_path / "x.m4a"
    f.write_bytes(b"x")
    lib.mark_downloaded(b, f)
    assert [t.ref for t in lib.smart("most")][:1] == ["b"]
    assert [t.ref for t in lib.smart("lately")] == ["a"]
    assert [t.ref for t in lib.smart("liked-month")] == ["c"]
    assert [t.ref for t in lib.smart("added")] == ["b"]
    assert lib.downloads_size() == 1


def test_window_03_features(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from PySide6.QtWidgets import QApplication
    from future_music.app import Art, MusicWindow, send_command
    monkeypatch.setattr(Art, "_load", lambda self, src: None)
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib.db")
    engines = fake_engines()
    w = MusicWindow(lib, Online(FakeYDL), Radio(lambda u, p=None: [], base="https://r"), Lyrics(lambda u, p=None: {}),
                    [tmp_path], Archive(archive_get), Podcasts(pod_get, lambda url: FEED), engines=engines,
                    mpris=False, serve=True)

    def wait(cond, ms=3000):
        import time
        end = time.time() + ms / 1000
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.01)
        return cond()

    # .m3u in and out
    m3u = tmp_path / "Party.m3u"
    m3u.write_text("#EXTM3U\n#EXTINF:100,X - One\nhttps://www.youtube.com/watch?v=p1p1p1p1p1p\n")
    w.open_m3u(str(m3u))
    pid = [i for i, n, _c in lib.playlists() if n == "Party"][0]
    assert len(lib.playlist(pid)) == 1 and w.pages["playlist"].title_label.text() == "Party"
    w.save_m3u("Party", lib.playlist(pid), str(tmp_path / "out.m3u"))
    assert "p1p1p1p1p1p" in (tmp_path / "out.m3u").read_text()
    # smart playlist page
    w.go("smart:liked-month")
    assert w.pages["playlist"].title_label.text() == "Liked this month" and w.pages["playlist"].info.text()
    # stop after this song
    a = Track("archive", "https://a/1.mp3", "One", "Band", "", 200)
    b = Track("archive", "https://a/2.mp3", "Two", "Band", "", 200)
    w.play_list([a, b], 0, shuffle=False)
    w.stop_after_action.setChecked(True)
    w.player.ended.emit()
    assert not w.player.is_playing() and not w.stop_after_action.isChecked() and w.queue.current is b
    # sleep timer fades out and pauses
    w.play_list([a, b], 0, shuffle=False)
    w.set_sleep(30)
    assert w.sleep_timer.isActive() and "30" in w.sleep_menu.title()
    w._sleep_now()
    assert wait(lambda: not w.player.is_playing(), 12000)
    # mini player follows the song
    w.play_list([a, b], 0, shuffle=False)
    w.show_mini()
    assert w.mini.isVisible() and w.mini.title.text() == "One"
    w.next()
    assert w.mini.title.text() == "Two"
    # keep liked songs downloaded, within the limit
    lib.set("download_limit_gb", 0.001)                    # 1 MB: room for none
    lib.like(Track("online", "abc", "Tune", "Artist A", "", 200))
    assert w.keep_plan() == []
    lib.set("download_limit_gb", 1.0)
    assert [t.ref for t in w.keep_plan()] == ["abc"]
    # the Orb's requests, through the socket
    lib.like(a)
    reply = {}

    import json as _json
    import socket as _so
    import threading
    from future_music.app import socket_path
    assert w.server.isListening() and w.server.fullServerName() == socket_path()

    def ask():                       # the way the Orb does it: a plain Unix socket
        with _so.socket(_so.AF_UNIX, _so.SOCK_STREAM) as c:
            c.connect(socket_path())
            c.sendall(b'{"cmd": "play", "query": "my liked songs"}\n')
            reply.update(_json.loads(c.makefile().readline()))
    th = threading.Thread(target=ask)
    th.start()
    assert wait(lambda: bool(reply))
    th.join()
    assert "liked songs" in reply["say"] and w.player.track.key in {a.key, "online:abc"}
    assert w.command({"cmd": "now"})["say"].startswith(w.player.track.title)
    assert w.command({"cmd": "pause"})["say"] == "Paused." and not w.player.is_playing()
    w.close()


def test_mpris_on_a_real_session_bus():
    """0.6.4 test: MPRIS never started because the threading connection lacks send_and_get_reply."""
    import shutil
    import subprocess
    if not shutil.which("dbus-daemon"):
        pytest.skip("no dbus-daemon")
    p = subprocess.Popen(["dbus-daemon", "--session", "--print-address", "--nofork"], stdout=subprocess.PIPE, text=True)
    addr = p.stdout.readline().strip()
    old = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = addr
    try:
        from PySide6.QtCore import QCoreApplication
        from future_music.mpris import Mpris
        app = QCoreApplication.instance() or QCoreApplication([])
        m = Mpris()
        got = []
        m.command.connect(lambda c, a: got.append(c))
        assert m.start()
        m.set_track(Track("online", "abc", "Tune", "Artist A", "", 200), 200)
        names = subprocess.run(["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus",
                                "/org/freedesktop/DBus", "org.freedesktop.DBus.ListNames"],
                               capture_output=True, text=True, env=os.environ).stdout
        assert "org.mpris.MediaPlayer2.futuremusic" in names
        out = subprocess.run(["dbus-send", "--session", "--print-reply", "--dest=org.mpris.MediaPlayer2.futuremusic",
                              "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties.Get",
                              "string:org.mpris.MediaPlayer2.Player", "string:Metadata"],
                             capture_output=True, text=True, env=os.environ, timeout=10).stdout
        assert "Tune" in out
        subprocess.run(["dbus-send", "--session", "--print-reply", "--dest=org.mpris.MediaPlayer2.futuremusic",
                        "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player.PlayPause"],
                       capture_output=True, env=os.environ, timeout=10)
        import time
        end = time.time() + 3
        while time.time() < end and not got:
            app.processEvents()
            time.sleep(0.02)
        assert got == ["toggle"]
        m.stop()
    finally:
        if old is None:
            os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)
        else:
            os.environ["DBUS_SESSION_BUS_ADDRESS"] = old
        p.terminate()


def test_window_04_streaming_layout(tmp_path, monkeypatch):
    """0.4: Your Library, back/forward, search as you type, drag to playlists, follow artists, daily mixes,
    the Now playing panel, full screen, and the window staying inside a small screen after a song starts."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from PySide6.QtWidgets import QApplication
    from future_music.app import Art, MusicWindow
    from future_music.ui import MIME, TrackList
    monkeypatch.setattr(Art, "_load", lambda self, src: None)
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib.db")
    lib.set("youtube", True)
    w = MusicWindow(lib, Online(FakeYDL), Radio(lambda u, p=None: [], base="https://r"),
                    Lyrics(lambda u, p=None: {"syncedLyrics": "[00:00.50] la\n[00:02.00] da"}), [tmp_path],
                    Archive(archive_get), Podcasts(pod_get, lambda url: FEED), engines=fake_engines(), mpris=False)
    w.show()

    def wait(cond, ms=3000):
        import time
        end = time.time() + ms / 1000
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.01)
        return cond()

    # the window keeps to a small screen, also once a song is playing
    wait(lambda: False, 200)
    w.showNormal()
    w.resize(800, 560)
    wait(lambda: False, 100)
    assert w.height() == 560
    w.search("tune")
    assert wait(lambda: len(w.search_list.tracks) == 3)
    assert w.top_title.text() == "Tune" and len(w.top_songs.tracks) == 2
    w.play_list(w.search_list.tracks, 0)
    assert wait(lambda: w.player.track is not None)
    wait(lambda: False, 300)
    assert w.height() <= 560 and w.minimumSizeHint().height() <= 560
    assert w.lib_panel.width() < 120                    # folded away on a narrow window
    assert w.context_name == "Search results" and w.npv_context.text() == "Search results"
    # the playing song is marked in the lists
    assert w.search_list.current_key == w.player.track.key
    # back and forward
    w.go("home")
    w.go("liked")
    w.back()
    assert w.page_key == "home"
    w.back()
    assert w.page_key == "search"
    w.forward()
    assert w.page_key == "home"
    # search as you type remembers searches
    w.search_box.setText("tun")
    w._typed("tun")
    assert wait(lambda: "tun" in (lib.get("recent_searches") or []))
    assert lib.get("recent_searches")[:2] == ["tun", "tune"]
    w.search("tune")
    assert wait(lambda: len(w.search_list.tracks) == 3)
    # drag songs onto a playlist and onto Liked songs
    pid = lib.new_playlist("Drive")
    w.refresh_playlists()
    md = w.search_list.mimeData([w.search_list.topLevelItem(0)])
    assert md.hasFormat(MIME)
    import json
    from future_music.sources import Track
    dropped = [Track.from_dict(d) for d in json.loads(bytes(md.data(MIME)).decode())]
    w._dropped(f"pl:{pid}", dropped)
    assert len(lib.playlist(pid)) == 1
    w._dropped("liked", dropped)
    assert lib.is_liked(dropped[0])
    # heart on a row
    lst = w.search_list
    lst.like.emit(lst.tracks[1])
    assert lib.is_liked(lst.tracks[1])
    # follow an artist: shows in Your Library
    w.follow_artist("Artist A")
    keys = [w.pl_list.item(i).data(0x0100) for i in range(w.pl_list.count())]
    assert "artist:Artist A" in keys and f"pl:{pid}" in keys and "liked" in keys
    w._lib_filter("artists")
    assert [w.pl_list.item(i).data(0x0100) for i in range(w.pl_list.count())] == ["artist:Artist A"]
    w._lib_filter("")
    # your mixes, from what you play
    for t in w.search_list.tracks[:2] * 2:
        if not t.extra.get("folder"):
            lib.played(t)
    for n in range(3):
        lib.played(T(n))
    mixes = w.mixes()
    assert mixes and mixes[0].title == "Your Mix 1"
    w.open_folder(mixes[0])
    assert wait(lambda: len(w.pages["folder"].list.tracks) >= 2)
    # big play button plays the page, and pauses it when it's what is playing
    w._play_page(w.pages["folder"])
    assert w.context_key.startswith("folder:")
    assert w.player.is_playing()
    w._play_page(w.pages["folder"])
    assert not w.player.is_playing()
    # panels, lyrics page, full screen, shortcuts list
    w.resize(1400, 860)
    wait(lambda: False, 200)
    w.show_right("queue")
    assert w.right_stack.currentIndex() == 1 and w.queue_btn.isChecked()
    w.show_right("")
    w.toggle_lyrics()
    assert w.page_key == "lyrics"
    w.toggle_lyrics()
    assert w.page_key != "lyrics"
    w.enter_full()
    assert w.views.currentWidget() is w.full and w.full.title.text() == w.player.track.title
    w.leave_full()
    assert w.views.currentIndex() == 0
    vol = w.volume.value()
    w.toggle_mute()
    assert w.volume.value() == 0
    w.toggle_mute()
    assert w.volume.value() == vol
    assert all(isinstance(x, TrackList) for x in [w.search_list, w.top_songs])
    w.close()
