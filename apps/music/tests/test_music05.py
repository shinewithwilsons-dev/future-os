"""0.5: artist photos, bios and covers from free sources, and playlists made by the built-in AI."""
import json
import os
import time
import urllib.parse

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from future_music.ai import PlaylistAI, match_local, nice_name, parse_songs, without_ai
from future_music.info import Info, big_itunes, facts, same, short_number
from future_music.library import Library
from future_music.sources import Archive, Lyrics, Online, Podcasts, Radio, Track

from test_music import FEED, FakeYDL, archive_get, fake_engines, pod_get

WIKI_BIO = ("Aurora Fields are an English indie band formed in Leeds in 2009. The band consists of four members. "
            "Their second album went to number one.")


def info_get(url, params=None):
    """Answers shaped like Deezer, Wikipedia, MusicBrainz and iTunes."""
    url = urllib.parse.unquote(url)
    if "deezer.com/search/artist" in url:
        return {"data": [{"name": "Aurora Fields Tribute", "picture_xl": "https://x/wrong.jpg"},
                         {"name": "Aurora Fields", "picture_xl": "https://pics/aurora.jpg", "nb_fan": 2_340_000,
                          "nb_album": 4}]}
    if "wikipedia.org" in url:
        if url.endswith("Aurora_Fields_(band)"):
            return {"type": "standard", "title": "Aurora Fields (band)", "description": "English indie band",
                    "extract": WIKI_BIO, "thumbnail": {"source": "https://wiki/a.jpg"},
                    "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Aurora_Fields_(band)"}}}
        if url.endswith("Golden_Hour"):
            return {"type": "standard", "title": "Golden hour", "description": "Period of daytime",
                    "extract": "The golden hour is the period shortly after sunrise."}
        raise OSError("404")
    if "musicbrainz.org" in url:
        return {"artists": [{"name": "Aurora Fields", "type": "Group", "area": {"name": "Leeds"},
                             "life-span": {"begin": "2009-03-01"},
                             "tags": [{"name": "indie rock", "count": 5}, {"name": "dream pop", "count": 2},
                                      {"name": "seen live", "count": 0}]}]}
    if "deezer.com/search/album" in url:
        if "Lost Album" in params["q"]:
            return {"data": []}
        return {"data": [{"title": "Night Shapes", "artist": {"name": "Aurora Fields"},
                          "cover_xl": "https://covers/night-shapes.jpg"}]}
    if "deezer.com/search" in url:
        return {"data": [{"title": "Northern Lights", "artist": {"name": "Aurora Fields"},
                          "album": {"title": "Night Shapes", "cover_xl": "https://covers/night-shapes.jpg"}}]}
    if "itunes.apple.com" in url:
        return {"results": [{"artistName": "Aurora Fields", "collectionName": "Lost Album",
                             "artworkUrl100": "https://is1/abc/100x100bb.jpg", "releaseDate": "2012-05-01T00:00:00Z",
                             "primaryGenreName": "Alternative"}]}
    raise AssertionError(url)


def test_artist_info_from_free_sources():
    inf = Info(info_get, 0).artist("Aurora Fields")
    assert inf["picture"] == "https://pics/aurora.jpg"         # the exact name, not the tribute act
    assert inf["fans"] == 2_340_000 and inf["bio"].startswith("Aurora Fields are")
    assert inf["link"].endswith("Aurora_Fields_(band)")
    assert inf["from"] == "Leeds" and inf["since"] == 2009 and inf["genres"] == ["indie rock", "dream pop"]
    assert facts(inf) == "Band from Leeds, since 2009 · indie rock, dream pop · 2.3M fans"
    # a Wikipedia page that isn't about music is ignored
    assert Info(info_get, 0).wiki("Golden Hour") == {}
    assert short_number(950) == "950" and short_number(12_500) == "12.5K"
    assert same("Aurora Fields (feat. Mara)", "aurora fields") and not same("Aurora", "Borealis")


def test_info_tells_offline_from_not_found():
    def offline(url, params=None):
        raise OSError("no network")
    with pytest.raises(ConnectionError):
        Info(offline, 0).artist("Aurora Fields")
    with pytest.raises(ConnectionError):
        Info(offline, 0).cover("Aurora Fields", "Night Shapes")
    assert Info(lambda u, p=None: {}, 0).artist("Nobody") == {}

    def mb_busy(url, params=None):
        if "musicbrainz" in url:
            import urllib.error
            raise urllib.error.HTTPError(url, 503, "busy", {}, None)
        return info_get(url, params)
    inf = Info(mb_busy, 0).artist("Aurora Fields")
    assert inf["partial"] and inf["picture"] and "from" not in inf      # kept, but asked again later


def test_covers_from_deezer_then_itunes():
    i = Info(info_get, 0)
    assert i.cover("Aurora Fields", "Night Shapes")["art"] == "https://covers/night-shapes.jpg"
    assert i.cover("Aurora Fields", title="Northern Lights") == {"art": "https://covers/night-shapes.jpg",
                                                                  "album": "Night Shapes"}
    lost = i.cover("Aurora Fields", "Lost Album")
    assert lost["art"] == "https://is1/abc/600x600bb.jpg" and lost["year"] == "2012" and lost["genre"] == "Alternative"
    assert big_itunes("https://a/b/100x100bb.jpg", 300) == "https://a/b/300x300bb.jpg"


def test_ai_answers_are_parsed():
    name, songs = parse_songs('```json\n{"name": "Road Trip", "songs": [{"title": "Golden Hour", "artist": "Mara Vale"},'
                              '{"title": "golden hour", "artist": "mara vale"}, "Kite Theory - City Rain"]}\n```')
    assert name == "Road Trip" and songs == [{"title": "Golden Hour", "artist": "Mara Vale"},
                                             {"title": "City Rain", "artist": "Kite Theory"}]
    _n, songs = parse_songs("<think>hmm</think>\n1. Firefly by Juniper & Rye\n2. Coastline - Ocean Avenue Nights")
    assert songs == [{"title": "Firefly", "artist": "Juniper & Rye"}, {"title": "Ocean Avenue Nights", "artist": "Coastline"}]
    assert nice_name("make me a playlist of chilled sunday songs") == "Chilled sunday songs"


def test_ai_uses_the_best_installed_model_and_respects_off():
    asked = {}

    def post(url, body, timeout):
        asked.update(body)
        return {"message": {"content": json.dumps({"name": "Focus", "songs": [{"title": "Slow Sunday", "artist": "Willow Grey"}]})}}
    get = lambda url, t: {"models": [{"name": "qwen3:0.6b"}, {"name": "qwen3:1.7b"}]}
    ai = PlaylistAI(post=post, get=get, setting=lambda: "auto")
    assert ai.model() == "qwen3:1.7b"
    name, songs = ai.suggest("calm music to focus", 10, [Track("local", "/a.mp3", "Firefly", "Juniper & Rye")])
    assert name == "Focus" and songs[0]["artist"] == "Willow Grey"
    assert asked["model"] == "qwen3:1.7b" and asked["format"] == "json" and asked["think"] is False
    assert "Juniper & Rye - Firefly" in asked["messages"][1]["content"]
    assert PlaylistAI(post=post, get=get, setting=lambda: "off").model() is None

    def down(url, t):
        raise OSError("refused")
    assert PlaylistAI(post=post, get=down).model() is None


def test_ai_search_matching_skips_wrong_videos():
    from future_music.ai import best_match
    want = {"title": "Someone Like You", "artist": "Adele"}
    hits = [Track("online", "a", "Someone Like U", "Justin Bieber", duration=200),
            Track("online", "b", "Police Horse Chases After Drug Dealer", "Midwest Safety", duration=724),
            Track("online", "c", "Someone Like You (Live at the Royal Albert Hall)", "Adele", duration=300),
            Track("online", "d", "Someone Like You", "Adele", duration=285)]
    assert best_match(want, hits).ref == "d"
    assert best_match(want, hits[:3]) is None               # a live recording is skipped too
    assert best_match(want, hits[:2]) is None               # nothing right: skip it
    # seen in the 0.6.5 VM: a mash-up and a "type beat" got in
    assert best_match({"title": "Levitating", "artist": "Dua Lipa"},
                      [Track("online", "m", "Levitating / Uptown Funk (Mixed Mashup)", "DJ X", duration=200),
                       Track("online", "l", "Levitating", "Dua Lipa", duration=203)]).ref == "l"
    assert best_match({"title": "SOS", "artist": "The Weeknd"},
                      [Track("online", "t", '[FREE] The Weeknd Type Beat "SOS" Radio Pop Instrumental', "Faby Beats",
                             duration=180)]) is None
    assert best_match({"title": "Sweet Child O' Mine", "artist": "Guns N' Roses"},
                      [Track("online", "g", "Sweet Child O' Mine (PIT VIEW!!! :D)", "Green Day", duration=61)]) is None
    assert best_match({"title": "Hello (Piano Cover)", "artist": "Adele"},
                      [Track("online", "p", "Hello (Piano Cover)", "Adele", duration=280)]).ref == "p"   # asked for
    assert best_match({"title": "Fix You", "artist": "Coldplay"},
                      [Track("online", "e", "Fix You 10 hours", "Coldplay", duration=36000)]) is None


def test_ai_fallback_and_matching():
    mine = [Track("local", "/1.mp3", "Thunder Road", "Brass Atlas", "Rock Hits"),
            Track("local", "/2.mp3", "Slow Sunday", "Willow Grey", "", extra={"genres": ["folk"]}),
            Track("local", "/3.mp3", "Rock Steady", "Kite Theory")]
    assert [t.title for t in without_ai("some rock songs", 5, mine)] == ["Thunder Road", "Rock Steady"]
    assert [t.title for t in without_ai("folk", 5, mine)] == ["Slow Sunday"]
    assert match_local({"title": "slow sunday", "artist": "Willow Grey"}, mine).ref == "/2.mp3"
    assert match_local({"title": "Slow Sunday", "artist": "Someone Else"}, mine) is None


class FakeAI:
    def __init__(self, model="qwen3:1.7b"):
        self.m = model

    def model(self):
        return self.m

    def suggest(self, prompt, count, mine=(), model=None):
        return "Road Trip Anthems", [{"title": "Tune", "artist": "Artist A"}, {"title": "Nowhere Song", "artist": "Nobody"}]


def test_window_05_pictures_info_and_ai_playlists(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtCore import QBuffer, QByteArray
    from PySide6.QtWidgets import QApplication
    from future_music.app import Art, MusicWindow

    def png(colour):
        img = QImage(40, 40, QImage.Format_RGB32)
        img.fill(QColor(colour))
        ba = QByteArray()
        b = QBuffer(ba)
        b.open(QBuffer.WriteOnly)
        img.save(b, "PNG")
        return bytes(ba)
    loaded = []

    def load(self, src):
        loaded.append(src)
        if src.startswith("https://"):
            return png("#3366cc")
        return None                                # local files here have no picture inside
    monkeypatch.setattr(Art, "_load", load)
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib.db")
    lib.set("youtube", True)
    w = MusicWindow(lib, Online(FakeYDL), Radio(lambda u, p=None: [], base="https://r"),
                    Lyrics(lambda u, p=None: {}), [tmp_path], Archive(archive_get), Podcasts(pod_get, lambda url: FEED),
                    engines=fake_engines(), mpris=False, info=Info(info_get, 0), ai=FakeAI())
    w.show()

    def wait(cond, ms=3000):
        end = time.time() + ms / 1000
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.01)
        return cond()

    # the artist page: photo, fans, facts, bio and a link to read more
    w.open_artist("Aurora Fields")
    assert wait(lambda: w.artist_about.isVisible())
    assert "2.3M fans" in w.pages["artist"].header.kind.text()
    assert w.about_facts.text().startswith("Band from Leeds, since 2009")
    assert w.about_bio.text().startswith("Aurora Fields are") and w.about_link.isVisible()
    assert wait(lambda: w.artist_photo)
    assert lib.info("artist:aurora fields")["picture"] == "https://pics/aurora.jpg"   # kept, so it's asked once
    # following uses the photo, in Your Library too
    w.follow_artist("Aurora Fields")
    assert w.followed_artists()[0]["art"] == "https://pics/aurora.jpg"
    # a local song without a picture gets its album cover from online, and it's remembered
    song = Track("local", str(tmp_path / "n.mp3"), "Northern Lights", "Aurora Fields", "Night Shapes", 200,
                 str(tmp_path / "n.mp3"))
    got = []
    w.art.get(song, 64, got.append)
    assert wait(lambda: "https://covers/night-shapes.jpg" in loaded and len(got) >= 2)
    assert lib.info("cover:c:aurora fields|night shapes")["art"] == "https://covers/night-shapes.jpg"
    # online songs swap the video picture for the square album cover
    vid = Track("online", "abc", "Northern Lights", "Aurora Fields", "", 200, "https://i.ytimg.com/vi/abc/hq.jpg")
    got2 = []
    w.art.get(vid, 64, got2.append)
    assert wait(lambda: "s:aurora fields|northern lights" in w.art.covers and len(got2) >= 3)
    # the Now playing panel shows the artist's photo, facts and a short bio
    w.show_right("now")
    w.play_list([vid], 0)
    assert wait(lambda: w.npv_artist_bio.isVisible() and w.npv_artist_pic.isVisible())
    assert "indie rock" in w.npv_artist_facts.text()
    # turning it off stops the lookups
    w.info_action.setChecked(False)
    assert w.art.finder is None and w.art.cover_key(song) == ""
    w.info_action.setChecked(True)

    # a playlist made by the AI: songs found by search, saved and opened
    n_before = len(lib.playlists())
    assert w.make_ai_playlist("upbeat songs for a road trip", 10)
    assert not w.make_ai_playlist("again")                # one at a time
    assert wait(lambda: len(lib.playlists()) == n_before + 1, 5000)
    pid, name, count = lib.playlists()[-1]
    assert name == "Road Trip Anthems" and count >= 1
    assert w.page_key == f"pl:{pid}" and lib.playlist(pid)[0].title == "Tune"
    # adding more songs with AI to that playlist
    w.make_ai_playlist("more like these", 10, into=pid)
    assert wait(lambda: not w.ai_busy, 5000)
    # without the offline AI it still makes something, from your music and a search
    w.ai = FakeAI(model=None)
    assert w.make_ai_playlist("tune")
    assert wait(lambda: len(lib.playlists()) == n_before + 2, 5000)
    assert lib.playlists()[-1][1] == "Tune"
    # the Orb can ask for one
    w.ai = FakeAI()
    r = w.command({"cmd": "playlist", "query": "songs for a rainy day"})
    assert r["ok"] and "rainy day" in r["say"]
    assert wait(lambda: len(lib.playlists()) == n_before + 3, 5000)
    # the dialog opens, shows which AI it'll use, and makes one
    w.ai_dialog()
    assert wait(lambda: "qwen3:1.7b" in w.ai_box.status.text())
    w.ai_box.text.setText("chilled sunday")
    w.ai_box.make()
    assert wait(lambda: not w.ai_box.isVisible(), 5000)
    assert len(lib.playlists()) == n_before + 4
    w.close()
