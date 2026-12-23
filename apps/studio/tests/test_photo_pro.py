"""Future Photo 0.2: layer masks, adjustment layers, smart selection and healing."""
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_studio import filters as F  # noqa: E402
from future_studio import smart as SM  # noqa: E402
from future_studio.doc import Photo, rect_path  # noqa: E402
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


def scene(w=320, h=240, seed=0):
    """Grey textured background with a red disc 'subject' in the middle."""
    rng = np.random.default_rng(seed)
    a = np.zeros((h, w, 4), np.uint8)
    a[..., 3] = 255
    a[..., :3] = rng.normal(150, 10, (h, w, 3)).clip(0, 255)
    yy, xx = np.mgrid[:h, :w]
    disc = (yy - h // 2) ** 2 + (xx - w // 2) ** 2 < (h // 3) ** 2
    a[disc, :3] = rng.normal([210, 40, 40], 8, (disc.sum(), 3)).clip(0, 255)
    return a, disc


def window_with(a):
    w = PhotoWindow()
    w.doc = Photo.from_image(F.from_array(a))
    w.refresh_layers()
    w.canvas.fit()
    return w


def iou(a, b):
    return (a & b).sum() / max(1, (a | b).sum())


def test_layer_mask_hides_and_saves(app, tmp_path):
    p = Photo.new(100, 80, QColor("white"))
    top = p.add_layer("Red")
    top.image.fill(QColor("#ff0000"))
    p.selection = rect_path(p.rect().adjusted(0, 0, -50, 0))   # left half
    p.add_mask("selection")
    out = p.composite()
    assert out.pixelColor(10, 40).name() == "#ff0000"
    assert out.pixelColor(90, 40).name() == "#ffffff"
    top.mask_on = False
    assert p.composite().pixelColor(90, 40).name() == "#ff0000"
    top.mask_on = True
    p.save(tmp_path / "m.myphoto")
    back = Photo.load(tmp_path / "m.myphoto")
    assert back.layers[1].mask is not None
    assert back.composite().pixelColor(90, 40).name() == "#ffffff"
    p.save(tmp_path / "m.ora")                       # OpenRaster gets the mask baked in
    ora = Photo.load(tmp_path / "m.ora")
    assert ora.layers[1].mask is None and ora.composite().pixelColor(90, 40).name() == "#ffffff"
    p.apply_layer_mask()
    assert p.layers[1].mask is None and p.layers[1].image.pixelColor(90, 40).alpha() == 0
    p.rotate(90)                                     # masks follow whole-picture changes
    assert p.width == 80


def test_adjustment_layer_is_live_and_saved(app, tmp_path):
    p = Photo.new(60, 40, QColor(100, 100, 100))
    L = p.add_adjustment("Invert", {})
    assert p.composite().pixelColor(5, 5).red() == 155
    L.visible = False
    assert p.composite().pixelColor(5, 5).red() == 100
    L.visible = True
    p.layers[0].image.fill(QColor(0, 0, 0))          # the layer below changes; the adjustment follows
    assert p.composite().pixelColor(5, 5).red() == 255
    L.mask.fill(QColor(0, 0, 0))                     # masked out entirely
    assert p.composite().pixelColor(5, 5).red() == 0
    L.mask.fill(QColor(255, 255, 255))
    p.add_adjustment("Levels…", {"black": 0, "white": 128, "gamma": 100})
    p.save(tmp_path / "a.myphoto")
    back = Photo.load(tmp_path / "a.myphoto")
    assert [x.adjust["name"] for x in back.layers[1:]] == ["Invert", "Levels…"]
    assert back.composite().pixelColor(5, 5).red() == 255
    p.flatten()
    assert len(p.layers) == 1 and p.layers[0].image.pixelColor(5, 5).red() == 255


def test_new_adjustments():
    a = np.full((4, 4, 4), 128, np.uint8)
    assert F.levels(a.copy(), 0, 128, 100)[0, 0, 0] == 255
    assert F.curves(a.copy(), 0, 50, 0)[0, 0, 0] > 150
    assert F.curves(a.copy(), 0, 0, 0)[0, 0, 0] == 128
    assert F.exposure(a.copy(), 10, 0)[0, 0, 0] > 160
    warm = F.photo_filter(a.copy(), 60, 60)
    assert warm[0, 0, 0] > warm[0, 0, 2]


def test_select_subject_and_quick_select(app):
    a, disc = scene()
    m = SM.select_subject(a)
    assert iou(m, disc) > 0.95
    strokes = np.zeros(disc.shape, bool)
    strokes[115:125, 150:170] = True
    q = SM.quick_select(a, strokes, None, False)
    assert iou(q, disc) > 0.9
    path = SM.mask_to_path(disc)
    assert path.contains(QPointF(160, 120)) and not path.contains(QPointF(5, 5))
    w = window_with(a)
    w.select_subject()
    assert w.doc.selection is not None and iou(w._sel_array(), disc) > 0.93
    w.deselect()
    w.size_spin.setValue(12)
    drag(w, "quick", [(150, 120), (170, 120)])
    assert w.doc.selection is not None and iou(w._sel_array(), disc) > 0.9
    w.modified = False
    w.close()


def test_spot_heal_content_aware_fill_and_healing_brush(app):
    a, disc = scene()
    a[30:36, 30:60, :3] = 0                          # a black scratch on the background
    w = window_with(a)
    w.size_spin.setValue(14)
    drag(w, "heal", [(28, 33), (62, 33)])
    out = F.to_array(w.doc.layer.image)
    assert abs(out[30:36, 30:60, :3].astype(int).mean() - 150) < 20
    w.undo()
    assert F.to_array(w.doc.layer.image)[33, 45, :3].max() == 0
    # content-aware fill removes the disc's part inside a selection
    w.doc.selection = rect_path(w.doc.rect().adjusted(150, 100, -150, -120))   # x 150-170, y 100-120
    w.content_aware_fill()
    assert w.doc.selection is None
    # healing brush: copy texture but take on the target's colour
    b = np.zeros((100, 200, 4), np.uint8)
    b[..., 3] = 255
    b[:, :100, :3] = 60                              # dark source half
    b[:, 100:, :3] = 200                             # light target half
    b[:, :, :3] += (np.indices((100, 200)).sum(0) % 2 * 10)[..., None].astype(np.uint8)   # fine texture
    w2 = window_with(b)
    w2.size_spin.setValue(20)
    w2.hard_spin.setValue(100)
    drag(w2, "healbrush", [(50, 50)], Qt.AltModifier)
    drag(w2, "healbrush", [(150, 50), (155, 50)])
    got = F.to_array(w2.doc.layer.image)[48:52, 150:155, :3].astype(int).mean()
    assert abs(got - 205) < 25                       # light like the target, not dark like the source
    for x in (w, w2):
        x.modified = False
        x.close()


def test_window_masks_and_adjustment_layers(app, tmp_path):
    a, disc = scene()
    w = window_with(a)
    w.new_layer()
    w.doc.layer.image.fill(QColor("#0000ff"))
    w.add_mask("reveal")
    assert w.painting_mask()
    w.set_colour(QColor("black"))
    w.size_spin.setValue(30)
    w.hard_spin.setValue(100)
    drag(w, "brush", [(60, 60), (100, 60)])          # paint black on the mask: blue hidden there
    comp = w.doc.composite()
    assert comp.pixelColor(80, 60).blue() < 200 and comp.pixelColor(80, 200).name() == "#0000ff"
    assert w.doc.layer.image.pixelColor(80, 60).name() == "#0000ff"     # pixels untouched
    w.undo()
    assert w.doc.composite().pixelColor(80, 60).name() == "#0000ff"
    w.invert_layer_mask()
    assert w.doc.composite().pixelColor(80, 200).name() != "#0000ff"
    w.delete_mask()
    assert w.doc.layer.mask is None and not w.painting_mask()
    w.delete_layer()
    assert w.new_adjustment_layer("Hue/Saturation…", {"hue": 0, "saturation": -100, "lightness": 0})
    c = w.doc.composite().pixelColor(160, 120)
    assert abs(c.red() - c.green()) < 3              # grey: the disc lost its colour
    assert F.to_array(w.doc.layers[0].image)[120, 160, 0] > 180    # but the photo layer is unchanged
    drag(w, "heal", [(10, 10), (20, 10)])            # healing refuses adjustment layers
    assert w.write(tmp_path / "w.myphoto")
    w2 = PhotoWindow(str(tmp_path / "w.myphoto"))
    assert w2.doc.layers[-1].adjust["name"] == "Hue/Saturation…"
    w.doc.active = 0
    w.remove_background()
    assert w.doc.layers[0].mask is not None
    m = F.mask_array(w.doc.layers[0].mask) > 0.5
    assert iou(m, disc) > 0.9
    for x in (w, w2):
        x.modified = False
        x.close()
