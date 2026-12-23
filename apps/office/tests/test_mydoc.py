import json
import zipfile

import pytest

from future_office import mydoc


def test_roundtrip(tmp_path):
    p = tmp_path / "a.mydoc"
    mydoc.save(p, mydoc.MyDoc("<p><b>Hello</b> world</p>", {"title": "T"}, {"img1.png": b"\x89PNG.."}))
    d = mydoc.load(p)
    assert "<b>Hello</b>" in d.html
    assert d.meta["title"] == "T" and d.meta["format"] == "mydoc"
    assert d.media == {"img1.png": b"\x89PNG.."}
    with zipfile.ZipFile(p) as z:
        assert z.namelist()[0] == "mimetype"
        assert z.getinfo("mimetype").compress_type == zipfile.ZIP_STORED


def test_rejects_other_zip(tmp_path):
    p = tmp_path / "x.mydoc"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("content.html", "<p>x</p>")
    with pytest.raises(mydoc.MyDocError):
        mydoc.load(p)


def test_rejects_garbage(tmp_path):
    p = tmp_path / "x.mydoc"
    p.write_text("hello")
    with pytest.raises(mydoc.MyDocError):
        mydoc.load(p)


def test_media_names_cannot_escape(tmp_path):
    p = tmp_path / "x.mydoc"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", mydoc.MIMETYPE)
        z.writestr("content.html", "")
        z.writestr("media/../../evil.png", b"x")
    d = mydoc.load(p)
    assert list(d.media) == ["evil.png"]


def test_newer_version_refused(tmp_path):
    p = tmp_path / "x.mydoc"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", mydoc.MIMETYPE)
        z.writestr("meta.json", json.dumps({"version": 99}))
    with pytest.raises(mydoc.MyDocError, match="newer"):
        mydoc.load(p)


def test_word_count():
    assert mydoc.count_words("Microsoft  Word\n2013 Screenshot") == 4
    assert mydoc.count_words("   ") == 0
