import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_studio import motiondoc as M  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_easing_and_keyframes():
    for k in M.EASES:
        assert abs(M.ease(k, 0.0)) < 1e-9 and abs(M.ease(k, 1.0) - 1) < 1e-9, k
    assert M.ease("Overshoot", 0.7) > 1.0                      # goes past the end, then settles
    p = M.Prop(value=10)
    assert not p.animated and p.at(3) == 10
    p.keys = [[0.0, 0.0, "Linear"], [2.0, 100.0, "Linear"]]
    assert p.at(-1) == 0 and p.at(1) == 50 and p.at(5) == 100
    p.set(1.0, 70)                                             # set on an animated prop adds a key
    assert [k[0] for k in p.keys] == [0.0, 1.0, 2.0] and p.at(1) == 70
    p.remove_key(1.0)
    assert p.at(1) == 50


def test_templates_render(app):
    for kind in M.TEMPLATES:
        c = M.template(kind)
        img = c.render(min(1.5, c.duration), 0.25)
        assert img.width() == round(c.w * 0.25) and not img.isNull()
        if kind == "lower third":
            assert not c.bg and img.pixelColor(2, 2).alpha() == 0     # transparent overlay
        else:
            assert c.bg


def test_presets_and_reveal(app):
    c = M.Comp(640, 360, 25, 3.0, "#000000")
    L = c.add("rect", w=200, h=100, fill="#ff0000")
    M.apply_preset(c, L, "Fade in", 0.0)
    assert L.value("opacity", 0) == 0 and L.value("opacity", 1.0) == 100
    M.apply_preset(c, L, "Fade out", 3.0)
    assert L.value("opacity", 3.0) == 0 and L.value("opacity", 1.5) == 100
    assert c.render(1.5).pixelColor(320, 180).red() > 200
    assert c.render(0.0).pixelColor(320, 180).red() < 10
    M.apply_preset(c, L, "Slide in from left", 0.0)
    M.apply_preset(c, L, "Slide in from left", 0.0)            # applying twice does not double the move
    assert abs(L.value("x", 1.5) - 320) < 0.01
    for name in M.PRESETS_IN + M.PRESETS_OUT:
        M.apply_preset(c, L, name, 1.0)
        c.render(1.2, 0.25)
    T = c.add("text", text="Typewriter", size=40, colour="#ffffff")
    T.props["reveal"].keys = [[0.0, 0.0, "Linear"], [1.0, 100.0, "Linear"]]
    assert c.render(0.0).copy(c.layer_bounds(T, 0).toRect()) != c.render(1.0).copy(c.layer_bounds(T, 1).toRect())


def test_save_load_and_picture(app, tmp_path):
    pic = tmp_path / "p.png"
    img = QImage(40, 30, QImage.Format_ARGB32)
    img.fill(QColor("#00ff00"))
    img.save(str(pic))
    c = M.template("title")
    key = c.add_media(pic)
    c.add("image", image=key, w=40, h=30)
    c.layers[0].props["x"].keys = [[0.0, 10.0, "Bounce"], [1.0, 500.0, "Linear"]]
    path = c.save(tmp_path / "a.mymotion")
    with zipfile.ZipFile(path) as z:
        assert z.read("mimetype").decode() == M.MIME
    d = M.Comp.load(path)
    assert len(d.layers) == len(c.layers) and d.image(key).width() == 40
    assert d.layers[0].props["x"].keys[0][2] == "Bounce"
    bad = tmp_path / "bad.mymotion"
    bad.write_bytes(b"not a zip")
    with pytest.raises((M.MotionError, zipfile.BadZipFile, OSError, ValueError)):
        M.Comp.load(bad)


@needs_ffmpeg
def test_export_formats(app, tmp_path):
    c = M.template("lower third")
    c.duration = 1.0
    for L in c.layers:
        L.end = min(L.end, 1.0)
    for suf in (".mp4", ".webm", ".gif"):
        out = M.export(c, tmp_path / ("o" + suf))
        assert out.stat().st_size > 1000
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height,nb_read_frames", "-count_frames", "-of", "csv=p=0",
                            str(tmp_path / "o.mp4")], capture_output=True, text=True).stdout.strip()
    w, h, n = probe.split(",")[:3]
    assert (int(w), int(h)) == (c.w, c.h) and int(n) == c.frames()


def test_window_editing(app, tmp_path):
    from PySide6.QtTest import QTest
    from future_studio import motion
    w = motion.MotionWindow()
    w.resize(1400, 860)
    w.show()
    app.processEvents()
    n = len(w.comp.layers)
    L = w.add_layer("star")
    assert len(w.comp.layers) == n + 1 and w.selected() is L
    assert w.text_edit.toPlainText() == ""                     # not a text layer
    w.seek(0.0)
    w.preset("Pop in")
    assert min(L.key_times()) >= L.start                       # kept inside the layer's time
    w.seek(2.0)
    w.toggle_key("x")
    x0 = L.value("x", 2.0)
    v = w.viewer
    b, r, s = w.comp.layer_bounds(L, w.t), v.frame_rect(), v.scale()
    c = QPoint(int(r.x() + b.center().x() * s), int(r.y() + b.center().y() * s))
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, c)
    QTest.mouseMove(v, c + QPoint(40, 0))
    QTest.mouseMove(v, c + QPoint(90, 0))
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, c + QPoint(90, 0))
    assert L.value("x", 2.0) > x0 + 50
    w.undo()
    assert abs(w.selected().value("x", 2.0) - x0) < 0.5
    w.redo()
    path = tmp_path / "w.mymotion"
    assert w.write(path) and not w.modified
    w2 = motion.MotionWindow(str(path))
    assert len(w2.comp.layers) == n + 1
    w2.modified = False
    w.modified = False
