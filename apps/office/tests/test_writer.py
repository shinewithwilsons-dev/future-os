import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QFont, QImage, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_office import mydoc  # noqa: E402
from future_office.writer import Writer  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def typed(w, text):
    c = w.cursor()
    c.insertText(text)
    w.view.item.setTextCursor(c)


def test_format_save_load(app, tmp_path):
    w = Writer()
    typed(w, "Hello world")
    c = w.cursor(); c.movePosition(QTextCursor.Start); c.movePosition(QTextCursor.EndOfWord, QTextCursor.KeepAnchor)
    w.view.item.setTextCursor(c)
    w.char(weight=True)
    w.set_size("20")
    w.align(Qt.AlignHCenter)
    img = QImage(40, 20, QImage.Format_RGB32); img.fill(Qt.red)
    ip = tmp_path / "a.png"; img.save(str(ip))
    c = w.cursor(); c.movePosition(QTextCursor.End); w.view.item.setTextCursor(c)
    w.insert_picture(str(ip))
    p = tmp_path / "t.mydoc"
    assert w.write(p)
    d = mydoc.load(p)
    assert d.meta["words"] == 2 and len(d.media) == 1
    w2 = Writer(str(p))
    assert w2.doc.toPlainText().startswith("Hello world")
    b = w2.doc.begin()
    assert b.blockFormat().alignment() & Qt.AlignHCenter
    it = b.begin()
    f = it.fragment().charFormat()
    assert f.fontWeight() >= QFont.Bold and f.fontPointSize() == 20
    assert "media/" in w2.doc.toHtml()
    w.close(); w2.doc.setModified(False); w2.close()


def test_styles_toc_find_replace(app):
    w = Writer()
    typed(w, "Intro")
    w.apply_style("Heading 1")
    c = w.cursor(); c.movePosition(QTextCursor.End); c.insertBlock(); c.insertText("cat cat dog"); w.view.item.setTextCursor(c)
    w.apply_style("Normal")
    assert w.replace_all("cat", "bird") == 2
    assert "bird bird dog" in w.doc.toPlainText()
    assert w.doc.begin().blockFormat().headingLevel() == 1
    c = w.cursor(); c.movePosition(QTextCursor.End); w.view.item.setTextCursor(c)
    w.insert_toc()
    assert "Contents" in w.doc.toPlainText()
    w.doc.setModified(False); w.close()


def test_page_break_and_layout(app):
    w = Writer()
    typed(w, "one")
    w.page_break()
    typed(w, "two")
    QApplication.processEvents()
    assert w.view.pages() == 2
    w.set_orientation("Landscape")
    assert w.view.page_w > w.view.page_h
    w.set_zoom(1.5)
    assert w.zoom_lab.text() == "150 %"
    w.doc.setModified(False); w.close()


def test_exports(app, tmp_path):
    w = Writer()
    typed(w, "Export me please")
    for ext in (".odt", ".html", ".txt", ".md", ".pdf"):
        p = tmp_path / f"x{ext}"
        assert w.write(p), ext
        assert p.stat().st_size > 0
    w.doc.setModified(False); w.close()


def _key(w, key, text=""):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    w.view.item.setFocus()
    w.view.item.keyPressEvent(QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier, text))


def test_track_changes_typing(app, tmp_path):
    w = Writer()
    typed(w, "Hello world")
    w.track_btn.setChecked(True)
    c = w.cursor(); c.movePosition(QTextCursor.End); w.view.item.setTextCursor(c)
    for _ in range(5):
        _key(w, Qt.Key_Backspace)           # 'world' struck through, not removed
    for ch in "there":
        _key(w, Qt.Key_unknown, ch)
    assert w.doc.toPlainText() == "Hello thereworld"   # "world" kept but struck through
    p = tmp_path / "t.mydoc"
    assert w.write(p)
    w2 = Writer(str(p))
    w2.accept_changes()
    assert w2.doc.toPlainText() == "Hello there"
    w.doc.setModified(False); w.close(); w2.doc.setModified(False); w2.close()


def test_header_footer_in_pdf(app, tmp_path):
    import shutil
    import subprocess
    w = Writer()
    typed(w, "Body text")
    w.meta["header"] = "Future OS | Report | {date}"
    w.page_numbers()
    p = tmp_path / "hf.pdf"
    assert w.write(p)
    if shutil.which("pdftotext"):
        txt = subprocess.run(["pdftotext", str(p), "-"], capture_output=True, text=True).stdout
        assert "Page 1 of 1" in txt and "Report" in txt and "Body text" in txt
    w.doc.setModified(False); w.close()


def test_columns_and_spelling(app):
    w = Writer()
    typed(w, "left side")
    w.columns(2)
    t = w.cursor().currentTable()
    assert t is not None and t.columns() == 2
    if w.checker.available:
        w.doc.setPlainText("This has a mistaek here")
        c = w.cursor(); c.movePosition(QTextCursor.Start); w.view.item.setTextCursor(c)
        w.next_spelling()
        assert w.cursor().selectedText() == "mistaek"
    w.doc.setModified(False); w.close()


def test_merge_window(app, tmp_path):
    csvp = tmp_path / "r.csv"
    csvp.write_text("Name,City\nAda,Leeds\nBob,York\n")
    w = Writer()
    w.select_recipients(str(csvp))
    typed(w, "Dear «Name»,")
    w.do_merge()
    from future_office.writer import _windows
    out = _windows[-1]
    assert "Dear Ada," in out.doc.toPlainText() and "Dear Bob," in out.doc.toPlainText()
    QApplication.processEvents()
    assert out.view.pages() == 2
    for x in (w, out):
        x.doc.setModified(False); x.close()


def test_enter_after_heading_gives_normal(app):
    from future_office.writer import STYLE_PROP
    w = Writer()
    typed(w, "Chapter one")
    w.apply_style("Heading 1")
    _key(w, Qt.Key_Return, "\r")
    typed(w, "Body text")
    assert w.cursor().blockFormat().property(STYLE_PROP) == "Normal"
    assert w.cursor().blockFormat().headingLevel() == 0
    assert [h[1] for h in w.headings()] == ["Chapter one"]
    w.nav_box.setChecked(True)
    assert w.nav_list.count() == 1
    w.doc.setModified(False); w.close()


def test_non_mydoc_load_keeps_margins(app, tmp_path):
    p = tmp_path / "a.html"
    p.write_text("<p>Hello</p>")
    w = Writer()
    before = w.doc.rootFrame().frameFormat().leftMargin()
    w.open_path(p)
    assert w.doc.rootFrame().frameFormat().leftMargin() == before > 0
    w.doc.setModified(False); w.close()


def test_recovery(app, tmp_path, monkeypatch):
    from future_office import writer
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    w = Writer()
    typed(w, "Unsaved work")
    w._autosave()
    files = writer.recovered_files()
    assert [f.name for f in files] == [f"{w.untitled}.mydoc"]
    dest = writer.restore_recovered(files[0], tmp_path / "Documents")
    assert dest.name == f"{w.untitled} (recovered).mydoc"
    assert "Unsaved work" in mydoc.load(dest).html
    assert writer.recovered_files() == []
    w._autosave()
    w.doc.setModified(False); w.close()          # normal close removes the recovery copy
    assert writer.recovered_files() == []
