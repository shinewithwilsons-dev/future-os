import os
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_office import deck as D  # noqa: E402
from future_office.slides import SlideShow, Slides, render_slide  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def png(colour="red", w=40, h=20) -> bytes:
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(colour))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def type_into(w, role, text):
    it = [i for i in w.items() if i.e["role"] == role][0]
    it.start_edit()
    it.text.textCursor().insertText(text)
    w.deselect()
    w.scene.clearSelection()
    return it


def test_myslides_roundtrip_and_safety(app, tmp_path):
    d = D.Deck.blank()
    s = D.new_slide("Two Content", d.size, d.theme)
    s["notes"], s["bg"], s["transition"] = "Speaker notes", "#112233", "Fade"
    name = d.add_media(png(), "png")
    s["elements"].append(D.new_element("image", 10, 10, 40, 20, media=name))
    d.slides.append(s)
    d.save(tmp_path / "a.myslides")
    with zipfile.ZipFile(tmp_path / "a.myslides") as z:
        assert z.namelist()[0] == "mimetype" and z.read("mimetype") == D.MIMETYPE.encode()
    d2 = D.Deck.load(tmp_path / "a.myslides")
    assert d2.to_json() == d.to_json() and d2.media == d.media
    # a hostile archive cannot write outside media/ and a wrong mimetype is refused
    bad = tmp_path / "bad.myslides"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("mimetype", D.MIMETYPE)
        z.writestr("slides.json", '{"slides": []}')
        z.writestr("media/../../evil.png", b"x")
    assert list(D.Deck.load(bad).media) == ["evil.png"]
    with zipfile.ZipFile(tmp_path / "x.myslides", "w") as z:
        z.writestr("mimetype", "application/zip")
    with pytest.raises(D.DeckError):
        D.Deck.load(tmp_path / "x.myslides")


def test_pptx_roundtrip(app, tmp_path):
    d = D.Deck.blank()
    d.slides[0]["elements"][0]["html"] = D._text("Hello <b>world</b>", 40, "#ff0000", "Carlito", True)
    d.slides[0]["elements"][0]["hint"] = False
    s = D.new_slide("Blank", d.size, d.theme)
    s["notes"], s["bg"] = "Remember this", "#223344"
    s["elements"] += [D.new_element("ellipse", 500, 300, 100, 80, fill="#00ff00", html="<p>In shape</p>"),
                      D.new_element("image", 100, 100, 200, 100, media=d.add_media(png(), "png")),
                      D.new_element("line", 10, 10, 300, 0, line="#ff0000")]
    d.slides.append(s)
    d.save_pptx(tmp_path / "a.pptx")
    d2 = D.Deck.load_pptx(tmp_path / "a.pptx")
    assert d2.size == (1280, 720) and len(d2.slides) == 2
    assert d2.plain_text(0) == "Hello world"                 # untouched subtitle placeholder is left out
    title = d2.slides[0]["elements"][0]
    assert title["role"] == "title" and "#ff0000" in title["html"] and "40pt" in title["html"]
    s2 = d2.slides[1]
    assert s2["bg"] == "#223344" and s2["notes"] == "Remember this"
    kinds = [(e["type"], e["x"], e["y"], e["w"], e["h"]) for e in s2["elements"]]
    assert ("ellipse", 500, 300, 100, 80) in kinds and ("image", 100, 100, 200, 100) in kinds
    assert any(k[0] == "line" for k in kinds)
    ell = next(e for e in s2["elements"] if e["type"] == "ellipse")
    assert ell["fill"] == "#00ff00" and "In shape" in D.Deck.plain_text_html(ell["html"])


def test_editor_workflow(app, tmp_path):
    w = Slides()
    assert [i.e["role"] for i in w.items()].count("title") == 1
    type_into(w, "title", "Future OS")
    assert w.deck.plain_text(0) == "Future OS"
    w.new_slide("Title and Content")
    assert w.cur == 1 and len(w.deck.slides) == 2 and w.thumbs.count() == 2
    w.insert_shape("arrow")
    w.insert_textbox()
    w.editing_item().text.textCursor().insertText("Hello box")     # replaces the "Your text here" hint
    w.deselect()
    assert "Hello box" == D.Deck.plain_text_html(w.slide()["elements"][-1]["html"])
    # formatting a selected box applies to all of its text
    box = [i for i in w.items() if i.e["type"] == "text" and not i.e.get("role")][0]
    w.scene.clearSelection()
    box.setSelected(True)
    w.char_fmt(bold=True, colour="#123456")
    assert "#123456" in box.e["html"] and "font-weight:700" in box.e["html"]
    # copy/paste and delete elements
    w.copy()
    w.paste()
    assert len([e for e in w.slide()["elements"] if e["type"] == "text" and not e.get("role")]) == 2
    w.delete_elements()
    assert len([e for e in w.slide()["elements"] if e["type"] == "text" and not e.get("role")]) == 1
    # layouts keep typed text
    type_into(w, "body", "Point one")
    w.set_layout("Two Content")
    assert "Point one" in w.deck.plain_text(1)
    # duplicate, move and delete slides
    w.duplicate_slide()
    assert len(w.deck.slides) == 3 and w.cur == 2
    w.move_slide(2, 0)
    assert w.cur == 0 and "Point one" in w.deck.plain_text(0)
    w.delete_slide()
    assert len(w.deck.slides) == 2
    # themes recolour titles and the slide size rescales
    w.go(0)
    w.set_theme("Midnight")
    assert D.THEMES["Midnight"]["title"] in [e for e in w.deck.slides[0]["elements"] if e["role"] == "title"][0]["html"]
    w.set_size((960, 720))
    assert w.deck.size == (960, 720)
    # undo goes back step by step
    w.checkpoint()
    w.undo()
    assert w.deck.size == (1280, 720)
    w.redo()
    assert w.deck.size == (960, 720)
    w.write(tmp_path / "t.myslides")
    assert not w.modified and D.Deck.load(tmp_path / "t.myslides").size == (960, 720)
    w.export_pdf(str(tmp_path / "t.pdf"))
    assert (tmp_path / "t.pdf").read_bytes()[:4] == b"%PDF"
    pics = w.export_pictures(str(tmp_path))
    assert len(pics) == 2 and QImage(str(pics[0])).width() == 1920
    w2 = Slides(str(tmp_path / "t.myslides"))
    assert len(w2.deck.slides) == 2 and w2.path is not None
    w.close()
    w2.close()


def test_picture_and_render(app, tmp_path):
    f = tmp_path / "p.png"
    f.write_bytes(png("blue", 400, 200))
    w = Slides()
    w.insert_picture(str(f))
    img_el = w.slide()["elements"][-1]
    assert img_el["type"] == "image" and img_el["w"] == 400 and img_el["media"] in w.deck.media
    img = render_slide(w.deck, 0, 640)
    assert img.size().width() == 640 and img.size().height() == 360
    c = img.pixelColor(320, 180)
    assert c.blue() > 200 and c.red() < 60                       # the picture sits in the middle
    w.modified = False
    w.close()


def test_slideshow_navigation(app):
    d = D.Deck.blank()
    for t in ("None", "Fade", "Push"):
        s = D.new_slide("Blank", d.size, d.theme)
        s["transition"] = t
        d.slides.append(s)
    closed = []
    sh = SlideShow(d, 0, on_close=closed.append)
    sh.resize(640, 360)
    sh.show()
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent

    def key(k, text=""):
        sh.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier, text))
    key(Qt.Key_Right)
    assert sh.i == 1
    key(Qt.Key_Space)
    assert sh.i == 2 and sh.prev == 1                            # Fade transition is running
    sh.grab()
    key(Qt.Key_3, "3")
    key(Qt.Key_Return)
    assert sh.i == 2
    key(Qt.Key_Home)
    assert sh.i == 0
    key(Qt.Key_B)
    assert sh.blank == "black"
    key(Qt.Key_End)
    key(Qt.Key_Right)
    assert sh.i == len(d.slides)                                 # end screen
    key(Qt.Key_Escape)
    assert closed == [len(d.slides) - 1]
