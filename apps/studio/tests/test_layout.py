import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_studio import layoutdoc as L  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("kind", ["flyer", "brochure", "magazine", "poster", "card", "blank"])
def test_templates_fit_and_render(app, kind):
    lay = L.template(kind)
    r = L.Renderer(lay)
    assert not any(r.overset(sid) for sid in lay.stories)
    img = r.page_image(0, 40)
    assert img.width() > 10 and img.height() > 10


def test_text_flows_through_linked_frames(app):
    lay = L.Layout()
    sid = lay.new_story("Heading\n" + "\n".join([L.LOREM] * 12), "Body").id
    a = L.Item("text", 50, 50, 200, 150, story=sid)
    b = L.Item("text", 300, 50, 200, 150, story=sid, columns=2, gutter=10)
    lay.pages[0].items += [a, b]
    r = L.Renderer(lay)
    assert r.overset(sid)
    lay.link(a, b)
    assert [it.id for _, it in lay.frames_of(sid)] == [a.id, b.id]
    fl = L.flow_story(lay, sid)
    assert fl.frames[a.id] and fl.frames[b.id]
    b.h = 8000
    r.invalidate()
    assert not r.overset(sid)
    lay.unlink(b)
    assert len(lay.frames_of(sid)) == 1


def test_styles_and_page_numbers(app):
    lay = L.template("magazine")
    lay.add_page()
    body = lay.styles["Body"]
    body.size = 14
    sid = next(s for s in lay.stories if "Future Layout" in lay.story_doc(s).toPlainText())
    n = L.restyle(lay.story_doc(sid), body)
    assert n > 0
    foot = next(s for s in lay.stories if L.TOKEN_PAGE in lay.story_doc(s).toPlainText())
    assert foot
    # page 3 shows its own number through the master
    img = L.Renderer(lay).page_image(2, 30)
    assert not img.isNull()


def test_save_load_roundtrip_and_pdf(app, tmp_path):
    lay = L.template("flyer")
    pic = tmp_path / "p.png"
    pic.write_bytes(L.placeholder_image(200, 120))
    media = lay.add_media(pic)
    lay.pages[0].items.append(L.Item("image", 40, 40, 120, 80, image=media, fit="fit"))
    path = lay.save(tmp_path / "f.mylayout")
    back = L.Layout.load(path)
    assert len(back.pages[0].items) == len(lay.pages[0].items)
    assert back.image(media) is not None
    texts = sorted(back.story_doc(s).toPlainText() for s in back.stories)
    assert texts == sorted(lay.story_doc(s).toPlainText() for s in lay.stories)
    pdf = L.Renderer(back).export_pdf(tmp_path / "f.pdf", bleed=True, marks=True)
    from pypdf import PdfReader
    rd = PdfReader(str(pdf))
    box = rd.pages[0].mediabox
    assert float(box.width) > lay.width  # bleed + marks around the trim size
    assert "Summer Fair" in " ".join(rd.pages[0].extract_text().split())
    trim = rd.pages[0].trimbox
    assert abs(float(trim.width) - lay.width) < 0.5 and float(trim.left) > 0
    plain = L.Renderer(back).export_pdf(tmp_path / "g.pdf", bleed=False, marks=False)
    assert abs(float(PdfReader(str(plain)).pages[0].mediabox.width) - lay.width) < 1


def test_bad_file_is_refused(tmp_path):
    bad = tmp_path / "x.mylayout"
    bad.write_bytes(b"not a zip")
    with pytest.raises(L.LayoutError):
        L.Layout.load(bad)


def test_window_create_link_undo_flow_save(app, tmp_path):
    from future_studio.layout import LayoutWindow
    w = LayoutWindow(template="blank")
    page = w.page_items[0]
    n0 = len(w.lay.pages[0].items)
    w.create("rect", page, QRectF(20, 20, 100, 60))
    w.create("text", page, QRectF(20, 100, 200, 100))
    assert len(w.lay.pages[0].items) == n0 + 2
    t = w.lay.pages[0].items[-1]
    w.lay.story_doc(t.story).setPlainText("\n".join([L.LOREM] * 10))
    w.renderer.invalidate()
    w.canvas.scene().clearSelection()
    w.frame_items[t.id].setSelected(True)
    w.autoflow()
    assert len(w.lay.pages) > 1
    assert not w.renderer.overset(t.story)
    pages = len(w.lay.pages)
    w.undo()
    assert len(w.lay.pages) < pages
    w.redo()
    assert len(w.lay.pages) == pages
    assert w.write(tmp_path / "w.mylayout")
    assert w.export_pdf(str(tmp_path / "w.pdf"), printing=False)
    assert (tmp_path / "w.pdf").stat().st_size > 1000
    w.modified = False
    w.close()
