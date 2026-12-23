import os
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_office import deck as D  # noqa: E402
from future_office.draw import PAGE_SIZES, Draw, Drawing  # noqa: E402
from future_office.slides import Slides, render_slide  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_drawing_format_is_separate(app, tmp_path):
    d = Drawing.blank()
    assert d.size == PAGE_SIZES["A4"] and len(d.slides) == 1 and d.slides[0]["elements"] == []
    d.save(tmp_path / "a.mydraw")
    with zipfile.ZipFile(tmp_path / "a.mydraw") as z:
        assert z.read("mimetype") == b"application/x-future-mydraw"
    assert Drawing.load(tmp_path / "a.mydraw").size == d.size
    with pytest.raises(D.DeckError):
        D.Deck.load(tmp_path / "a.mydraw")          # a drawing is not a presentation


def test_draw_window(app, tmp_path):
    w = Draw()
    assert w.ITEM == "page" and w.grid_on and w.snap_on
    for kind in ("diamond", "hexagon", "star", "callout", "parallelogram"):
        w.insert_shape(kind)
    w.insert_line(arrow_end=True, dash=True)
    kinds = [e["type"] for e in w.slide()["elements"]]
    assert kinds == ["diamond", "hexagon", "star", "callout", "parallelogram", "line"]
    # snapping puts moved objects on the 10-unit grid
    it = w.selected()[0]
    it.setPos(123, 457)
    assert (it.e["x"], it.e["y"]) == (120, 460)
    # align two shapes to the left
    items = [i for i in w.items() if i.e["type"] in ("diamond", "hexagon")]
    items[0].setPos(50, 50)
    w.scene.clearSelection()
    for i in items:
        i.setSelected(True)
    w.align_items("left")
    assert items[0].e["x"] == items[1].e["x"] == 50
    w.flip_orientation()
    assert w.deck.size == (1123, 794)
    w.new_slide()
    assert len(w.deck.slides) == 2 and w.slide()["layout"] == "Blank" and w.slide()["elements"] == []
    w.write(tmp_path / "d.mydraw")
    w.write(tmp_path / "d.svg")
    w.write(tmp_path / "d.png")
    w.write(tmp_path / "d.pdf")
    assert b"<svg" in (tmp_path / "d.svg").read_bytes()
    assert QImage(str(tmp_path / "d.png")).width() == 2246
    assert (tmp_path / "d.pdf").read_bytes()[:4] == b"%PDF"
    w2 = Draw(str(tmp_path / "d.mydraw"))
    assert len(w2.deck.slides) == 2 and isinstance(w2.deck, Drawing) and w2.path is not None
    w2.go(0)
    line = [e for e in w2.slide()["elements"] if e["type"] == "line"][0]
    assert line["arrow_end"] and line["dash"]
    w.close()
    w2.close()


def test_open_picture_and_render_shapes(app, tmp_path):
    img = QImage(300, 150, QImage.Format_RGB32)
    img.fill(QColor("green"))
    img.save(str(tmp_path / "p.png"))
    w = Draw(str(tmp_path / "p.png"))
    assert w.path is None and w.slide()["elements"][0]["type"] == "image"
    d = Drawing.blank()
    d.slides[0]["elements"].append(D.new_element("star", 0, 0, 794, 1123, fill="#ff0000"))
    out = render_slide(d, 0, 397)
    assert out.pixelColor(198, 300).red() > 200                  # middle of the star is filled
    assert out.pixelColor(5, 5).red() > 200 and out.pixelColor(5, 5).green() > 200   # corner is page
    w.modified = False
    w.close()


def test_new_shapes_survive_pptx(app, tmp_path):
    d = D.Deck.blank()
    s = D.new_slide("Blank", d.size, d.theme)
    s["elements"] += [D.new_element(k, 10 + 100 * n, 10, 90, 90, fill="#336699")
                      for n, k in enumerate(("diamond", "hexagon", "star", "callout", "parallelogram"))]
    s["elements"].append(D.new_element("line", 10, 300, 400, 0, line="#000000", arrow_end=True))
    d.slides.append(s)
    d.save_pptx(tmp_path / "s.pptx")
    back = D.Deck.load_pptx(tmp_path / "s.pptx").slides[1]["elements"]
    assert [e["type"] for e in back] == ["diamond", "hexagon", "star", "callout", "parallelogram", "line"]
    assert back[-1]["arrow_end"] and not back[-1]["arrow_start"]
    assert issubclass(Draw, Slides)
