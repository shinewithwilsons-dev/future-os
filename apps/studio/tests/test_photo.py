import os
import zipfile

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_studio import filters as F  # noqa: E402
from future_studio.doc import MIMETYPE, Photo, PhotoError, rect_path  # noqa: E402
from future_studio.photo import PhotoWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def drag(w, tool, pts, mods=Qt.NoModifier):
    c = w.canvas
    w.set_tool(tool)
    v = [c.to_view(QPointF(*p)) for p in pts]
    c.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, v[0], v[0], Qt.LeftButton, Qt.LeftButton, mods))
    for q in v[1:]:
        c.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, q, q, Qt.NoButton, Qt.LeftButton, mods))
    c.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, v[-1], v[-1], Qt.LeftButton, Qt.NoButton, mods))


def test_blend_modes_and_files(app, tmp_path):
    p = Photo.new(64, 48)
    L = p.add_layer("red")
    L.image.fill(QColor(255, 0, 0))
    L.blend, L.opacity = "Multiply", 0.5
    c = p.composite().pixelColor(5, 5)
    assert c.red() == 255 and abs(c.green() - 128) <= 1 and abs(c.blue() - 128) <= 1
    p.save(tmp_path / "a.myphoto")
    with zipfile.ZipFile(tmp_path / "a.myphoto") as z:
        assert z.namelist()[0] == "mimetype" and z.read("mimetype").decode() == MIMETYPE
        assert "preview.png" in z.namelist()
    q = Photo.load(tmp_path / "a.myphoto")
    assert [x.name for x in q.layers] == ["Background", "red"] and q.layers[1].blend == "Multiply"
    assert q.composite().pixelColor(5, 5) == p.composite().pixelColor(5, 5)
    p.save(tmp_path / "a.ora")                      # OpenRaster for GIMP and Krita
    with zipfile.ZipFile(tmp_path / "a.ora") as z:
        assert z.read("mimetype") == b"image/openraster" and b"svg:multiply" in z.read("stack.xml")
    r = Photo.load(tmp_path / "a.ora")
    assert [x.name for x in r.layers] == ["Background", "red"] and abs(r.layers[1].opacity - 0.5) < 0.01
    p.export(tmp_path / "a.jpg", 80)
    assert Photo.load(tmp_path / "a.jpg").width == 64


def test_hostile_files_are_refused(app, tmp_path):
    bad = tmp_path / "bad.myphoto"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("mimetype", MIMETYPE)
        z.writestr("meta.json", '{"width": 10, "height": 10}')
        z.writestr("stack.json", '{"layers": [{"file": "../../etc/passwd"}]}')
    with pytest.raises(PhotoError):
        Photo.load(bad)
    huge = tmp_path / "huge.myphoto"
    with zipfile.ZipFile(huge, "w") as z:
        z.writestr("mimetype", MIMETYPE)
        z.writestr("meta.json", '{"width": 900000, "height": 900000}')
        z.writestr("stack.json", '{"layers": []}')
    with pytest.raises(PhotoError):
        Photo.load(huge)


def test_filters_respect_selection(app):
    p = Photo.new(100, 50, QColor("#808080"))
    p.selection = rect_path(QRectF(0, 0, 50, 50))
    out = F.apply(p.layer.image, F.invert, p.mask())
    assert out.pixelColor(10, 10).name() == "#7f7f7f" and out.pixelColor(90, 10).name() == "#808080"
    for name, (fn, params) in {**F.ADJUSTMENTS, **F.FILTERS}.items():
        res = F.apply(p.layer.image, fn, None, **{k[0]: k[4] for k in params})
        assert res.size() == p.layer.image.size(), name


def test_flood_fill_regions(app):
    p = Photo.new(100, 100)
    q = QPainter(p.layer.image)
    q.fillRect(40, 0, 5, 100, QColor("black"))
    q.end()
    a = F.to_array(p.layer.image)
    assert F.fill_region(a, 5, 5).sum() == 40 * 100
    assert F.fill_region(a, 5, 5, contiguous=False).sum() == 95 * 100


def test_editor_tools(app, tmp_path):
    w = PhotoWindow()
    w.doc = Photo.new(400, 300)
    w.refresh_layers()
    w.canvas.fit()
    w.new_layer()
    w.set_colour(QColor("#ff0000"))
    w.size_spin.setValue(20)
    w.hard_spin.setValue(100)
    drag(w, "brush", [(50, 50), (150, 50)])
    assert w.doc.layer.image.pixelColor(100, 50).name() == "#ff0000"
    assert w.doc.layer.image.pixelColor(100, 120).alpha() == 0
    drag(w, "eraser", [(90, 50), (110, 50)])
    assert w.doc.layer.image.pixelColor(100, 50).alpha() == 0
    w.undo()
    assert w.doc.layer.image.pixelColor(100, 50).alpha() == 255
    w.redo()
    # rectangle selection limits the paint bucket
    drag(w, "rect", [(200, 100), (300, 200)])
    assert w.doc.selection is not None
    w.set_colour(QColor("#00ff00"))
    drag(w, "fill", [(250, 150)])
    assert w.doc.layer.image.pixelColor(250, 150).name() == "#00ff00"
    assert w.doc.layer.image.pixelColor(350, 150).alpha() == 0
    # copy and paste the selection as a new layer, then merge it down
    n = len(w.doc.layers)
    w.copy()
    w.paste()
    assert len(w.doc.layers) == n + 1
    w.merge_down()
    assert len(w.doc.layers) == n
    # move tool shifts the layer
    w.deselect()
    drag(w, "move", [(250, 150), (260, 160)])
    assert w.doc.layer.image.pixelColor(305, 205).name() == "#00ff00"
    # magic wand, eyedropper, crop, resize, rotate
    w.doc.active = 0
    drag(w, "wand", [(10, 10)])
    assert w.doc.selection is not None
    w.deselect()
    drag(w, "picker", [(255, 155)])
    assert w.fg.name() == "#00ff00"
    drag(w, "crop", [(0, 0), (200, 100)])
    w.apply_crop()
    assert (w.doc.width, w.doc.height) == (200, 100)
    w.transform("Rotate", lambda: w.doc.rotate(90))
    assert (w.doc.width, w.doc.height) == (100, 200)
    w.run_adjust("Black and White", F.ADJUSTMENTS)
    w.place_text(QPointF(5, 5), "Hi")
    assert w.doc.layer.name.startswith("Text")
    assert w.write(tmp_path / "e.myphoto") and not w.modified
    assert w.export(str(tmp_path / "e.png"))
    w2 = PhotoWindow(str(tmp_path / "e.myphoto"))
    assert len(w2.doc.layers) == len(w.doc.layers) and (w2.doc.width, w2.doc.height) == (100, 200)
    w.close()
    w2.close()


def test_clone_stamp(app):
    w = PhotoWindow()
    w.doc = Photo.new(200, 100)
    q = QPainter(w.doc.layer.image)
    q.fillRect(0, 0, 50, 100, QColor("#0000ff"))
    q.end()
    w.refresh_layers()
    w.canvas.fit()
    w.size_spin.setValue(20)
    w.hard_spin.setValue(100)
    drag(w, "clone", [(25, 50)], Qt.AltModifier)           # source in the blue area
    drag(w, "clone", [(150, 50), (160, 50)])
    c = w.doc.layer.image.pixelColor(155, 50)
    assert c.blue() == 255 and c.red() < 8 and c.green() < 8
    w.modified = False
    w.close()


def test_array_roundtrip(app):
    p = Photo.new(7, 5, QColor(10, 20, 30, 128))
    a = F.to_array(p.layer.image)
    assert a.shape == (5, 7, 4) and abs(int(a[0, 0, 3]) - 128) <= 1
    assert np.array_equal(F.to_array(F.from_array(a)), a)
