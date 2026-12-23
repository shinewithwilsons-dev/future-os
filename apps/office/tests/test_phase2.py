import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QTextCursor, QTextDocument  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_office import mailmerge, spell, track  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class FakeDict:
    words = {"the", "cat", "sat", "colour"}

    def check(self, w):
        return w.lower() in self.words

    def suggest(self, w):
        return ["cat"] if w.startswith("c") else []


def test_spell_checker(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    c = spell.Checker(backend=FakeDict())
    assert [w for _, _, w in c.misspelled("The catt sat NASA")] == ["catt"]
    assert c.suggest("catt") == ["cat"]
    c.add("catt")
    assert c.misspelled("catt") == []
    assert spell.Checker(backend=FakeDict()).misspelled("catt") == []   # remembered on disk


def test_real_dictionary_if_installed():
    c = spell.Checker()
    if not c.available:
        pytest.skip("no enchant dictionary here")
    assert c.ok("colour") and not c.ok("wrod")


def _doc(text):
    d = QTextDocument()
    d.setPlainText(text)
    return d


def _sel(d, a, z):
    c = QTextCursor(d)
    c.setPosition(a)
    c.setPosition(z, QTextCursor.KeepAnchor)
    return c


def test_track_accept_and_reject(app):
    for accept, expected in ((True, "Hello brave world"), (False, "Hello big world")):
        d = _doc("Hello big world")
        track.mark_deleted(_sel(d, 6, 9), "john")          # 'big' struck through
        c = QTextCursor(d)
        c.setPosition(9)
        c.insertText("brave", track.ins_format(c.charFormat(), "john"))
        assert d.toPlainText() == "Hello bigbrave world"
        assert track.count(d) == 2
        (track.accept_all if accept else track.reject_all)(d)
        assert d.toPlainText() == expected
        assert track.count(d) == 0


def test_deleting_own_insertion_is_real(app):
    d = _doc("ab")
    c = QTextCursor(d)
    c.setPosition(1)
    c.insertText("XYZ", track.ins_format(c.charFormat(), "j"))
    track.mark_deleted(_sel(d, 1, 4), "j")
    assert d.toPlainText() == "ab"


def test_track_marks_roundtrip(app):
    d = _doc("one two")
    track.mark_deleted(_sel(d, 4, 7), "j")
    marks = track.export_marks(d)
    d2 = QTextDocument()
    d2.setHtml(d.toHtml())
    track.import_marks(d2, marks)
    track.accept_all(d2)
    assert d2.toPlainText() == "one "


def test_mail_merge(app, tmp_path):
    p = tmp_path / "people.csv"
    p.write_text("Name;Town\nAda;Leeds\nBob;York\n", encoding="utf-8")
    headers, rows = mailmerge.read_csv(p)
    assert headers == ["Name", "Town"] and rows[1]["Town"] == "York"
    t = _doc("Dear «Name» of «Town»,")
    assert mailmerge.fields_in(t) == ["Name", "Town"]
    out = mailmerge.merge(t, rows)
    text = out.toPlainText()
    assert "Dear Ada of Leeds," in text and "Dear Bob of York," in text and "«" not in text
