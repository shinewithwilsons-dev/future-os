import os
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from future_office.notebook import MIMETYPE, Notebook, NotebookError, Page, plain_text  # noqa: E402


def test_notebook_round_trip(tmp_path):
    nb = Notebook.starter("Home")
    work = nb.add_section("Work")
    p = Page("Meeting", "<p>\u2610 Send <b>report</b></p><p>\u2611 Book room</p><img src=\"media/a.png\">", ["todo"])
    work.pages.append(p)
    ref = nb.add_media("a.png", b"PNGDATA")
    assert ref == "media/a.png"
    nb.add_media("unused.png", b"x")
    nb.save(tmp_path / "n.mynotes")
    with zipfile.ZipFile(tmp_path / "n.mynotes") as z:
        assert z.namelist()[0] == "mimetype" and z.read("mimetype").decode() == MIMETYPE
        assert "media/unused.png" not in z.namelist()      # pictures no page uses are dropped
    back = Notebook.load(tmp_path / "n.mynotes")
    assert back.title == "Home" and [s.title for s in back.sections] == ["Quick notes", "Work"]
    q = back.sections[1].pages[0]
    assert q.id == p.id and q.tags == ["todo"] and "report" in q.text()
    assert q.todo_counts() == (1, 2)
    assert back.media["a.png"] == b"PNGDATA"


def test_search_move_and_media_names(tmp_path):
    nb = Notebook("N")
    a, b = nb.add_section("A"), nb.add_section("B")
    a.pages.append(Page("Shopping", "<p>milk, eggs and bread</p>", ["important"]))
    b.pages.append(Page("Ideas", "<p>build a garden shed</p>"))
    hits = nb.search("EGGS")
    assert len(hits) == 1 and hits[0].section is a and "eggs" in hits[0].snippet
    assert [h.page.title for h in nb.search("", "important")] == ["Shopping"]
    assert nb.search("shed", "important") == []
    pid = a.pages[0].id
    nb.move_page(pid, b, 0)
    assert not a.pages and b.pages[0].id == pid
    assert nb.add_media("../../etc/x.png", b"1") == "media/x.png"
    assert nb.add_media("x.png", b"2") == "media/x-2.png"
    assert plain_text("<p>a &amp; b</p><p>c</p>") == "a & b\nc"


def test_bad_files(tmp_path):
    bad = tmp_path / "bad.mynotes"
    bad.write_text("nope")
    with pytest.raises(NotebookError):
        Notebook.load(bad)
    with zipfile.ZipFile(tmp_path / "w.mynotes", "w") as z:
        z.writestr("mimetype", "application/zip")
    with pytest.raises(NotebookError):
        Notebook.load(tmp_path / "w.mynotes")
    # ids from a file can't escape pages/
    with zipfile.ZipFile(tmp_path / "e.mynotes", "w") as z:
        z.writestr("mimetype", MIMETYPE)
        z.writestr("notebook.json", '{"sections":[{"title":"S","pages":[{"id":"../../x","title":"P"}]}]}')
    nb = Notebook.load(tmp_path / "e.mynotes")
    assert nb.sections[0].pages[0].id != "../../x"


def test_notes_window(tmp_path, monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QImage, QColor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QInputDialog
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    _app = QApplication.instance() or QApplication([])  # noqa: F841
    from future_office.notes import BOX, TICK, Notes
    path = tmp_path / "Documents" / "Test.mynotes"
    w = Notes(path)
    w.show()
    assert path.exists() and w.nb.sections[0].pages            # starter notebook made
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Recipes", True))
    w.add_section()
    assert w.current_section().title == "Recipes" and w.page is not None
    w.title.setText("Pancakes")
    w.title_changed("Pancakes")
    w.edit.setFocus()
    QTest.keyClicks(w.edit, "flour eggs milk")
    w.add_box()
    assert w.edit.toPlainText().startswith(BOX)
    # click the box to tick it
    c = w.edit.textCursor()
    c.setPosition(0)
    rect = w.edit.cursorRect(c)
    QTest.mouseClick(w.edit.viewport(), Qt.LeftButton, pos=QPoint(rect.right() + 3, rect.center().y()))
    assert w.edit.toPlainText().startswith(TICK)
    w.set_tag("important", True)
    img = QImage(40, 30, QImage.Format_RGB32)
    img.fill(QColor("red"))
    img.save(str(tmp_path / "pic.png"))
    w.insert_image_file(tmp_path / "pic.png")
    w.table(2, 2)
    assert w.save()
    back = Notebook.load(path)
    page = back.sections[1].pages[0]
    assert page.title == "Pancakes" and "flour eggs milk" in page.text() and page.tags == ["important"]
    assert page.todo_counts() == (1, 1) and "pic.png" in back.media
    # search across sections
    w.search.setText("eggs")
    assert w.pages.count() == 1 and w.page.title == "Pancakes"
    w.search.clear()
    w.export_page(str(tmp_path / "p.pdf"))
    w.export_page(str(tmp_path / "p.txt"))
    assert (tmp_path / "p.pdf").stat().st_size > 500 and "Pancakes" in (tmp_path / "p.txt").read_text()
    # reopen shows the picture from the notebook
    w.close()
    w2 = Notes(path)
    w2.sections.setCurrentRow(1)
    assert w2.page.title == "Pancakes"
    assert not w2.edit.loadResource(2, __import__("PySide6.QtCore", fromlist=["QUrl"]).QUrl("media/pic.png")).isNull()
    w2.delete_page()
    assert w2.current_section().pages == []
    w2.close()
