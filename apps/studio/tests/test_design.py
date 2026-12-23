import os
import sys
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_studio import designdoc as D  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_templates_render_and_link(app):
    for kind in D.TEMPLATES:
        d = D.template(kind)
        assert d.screens_only() and d.screen(d.home)
        for s in d.screens:
            img = d.render(s, 0.5)
            assert img.width() == round(s.w * 0.5)
    d = D.template("app")
    sign, home, det = d.screens_only()
    assert [t.name if t else "back" for _s, _e, t in d.links()] == ["Home", "Details", "back"]
    assert d.hotspots(sign)[0][1] == home.id                  # the button copy is clickable
    assert d.render(sign).pixelColor(200, 600).name() == D.ACCENT    # button drawn from its component


def test_components_follow_their_main_copy(app):
    d = D.Design()
    s = d.add_screen("S", 200, 200)
    a = d.add(s, "rect", x=10, y=10, w=80, h=30, fill="#ff0000")
    t = d.add(s, "text", x=10, y=10, w=80, h=30, text="Go")
    comp, inst = d.make_component(s, [a, t], "Pill")
    assert s.elements == [inst] and (inst.x, inst.y, inst.w, inst.h) == (10, 10, 80, 30)
    assert d.render(s).pixelColor(15, 35).name() == "#ff0000"
    comp.elements[0].fill = "#00ff00"                            # change the main copy
    assert d.render(s).pixelColor(15, 35).name() == "#00ff00"
    inst.overrides[t.id] = "Stop"
    s2 = d.add_screen("S2", 200, 200)
    inst2 = d.add(s2, "instance", component=comp.id, x=0, y=0, w=160, h=60)     # scaled copy
    assert d.render(s2).pixelColor(150, 55).name() == "#00ff00"
    with pytest.raises(D.DesignError):
        d.make_component(comp, [d.add(comp, "instance", component=comp.id)])  # can't contain itself
    comp.elements.pop()
    out = d.detach(s, inst)
    assert [e.kind for e in out] == ["rect", "text"] and out[1].text == "Stop" and out[0].x == 10
    d.remove_screen(comp)
    assert inst2 not in s2.elements


def test_save_load_and_exports(app, tmp_path):
    pic = tmp_path / "p.png"
    img = QImage(60, 40, QImage.Format_ARGB32)
    img.fill(QColor("#123456"))
    img.save(str(pic))
    d = D.template("app")
    s = d.screens_only()[0]
    key = d.add_media(pic)
    d.add(s, "image", image=key, x=0, y=0, w=60, h=40, fill="")
    path = d.save(tmp_path / "a.mydesign")
    with zipfile.ZipFile(path) as z:
        assert z.read("mimetype").decode() == D.MIME and f"media/{key}" in z.namelist()
    e = D.Design.load(path)
    assert len(e.screens) == len(d.screens) and e.home == d.home and e.image(key).width() == 60
    assert e.render(e.screens_only()[0]).pixelColor(30, 20).name() == "#123456"
    bad = tmp_path / "bad.mydesign"
    bad.write_bytes(b"no")
    with pytest.raises(D.DesignError):
        D.Design.load(bad)
    png = d.export_png(s, tmp_path / "s.png", 2)
    assert QImage(str(png)).width() == s.w * 2
    svg = d.export_svg(s, tmp_path / "s.svg").read_text()
    assert 'viewBox="0 0 393 852"' in svg and "Welcome back" in svg
    from pypdf import PdfReader
    r = PdfReader(str(d.export_pdf(tmp_path / "s.pdf")))
    assert len(r.pages) == 3 and abs(float(r.pages[0].mediabox.width) - 393 * 0.75) < 1
    assert "Discover" in r.pages[1].extract_text()


def test_window_editing_and_preview(app, tmp_path):
    from PySide6.QtTest import QTest
    from future_studio import design
    w = design.DesignWindow()
    w.resize(1400, 860)
    w.show()
    app.processEvents()
    w.canvas.fit()
    cv = w.canvas
    home = w.doc.screens_only()[1]
    # draw a rectangle with the tool
    w.set_tool("rect")
    a = cv.to_view(QPointF(home.x + 40, home.y + 704)).toPoint()
    b = cv.to_view(QPointF(home.x + 200, home.y + 744)).toPoint()
    QTest.mousePress(cv, Qt.LeftButton, Qt.NoModifier, a)
    QTest.mouseMove(cv, b)
    QTest.mouseRelease(cv, Qt.LeftButton, Qt.NoModifier, b)
    r = w.selected()[0]
    assert r.kind == "rect" and (r.x, r.y, r.w, r.h) == (40, 704, 160, 40) and w.tool == "select"
    # drag it
    c = cv.to_view(QPointF(home.x + 120, home.y + 724)).toPoint()
    QTest.mousePress(cv, Qt.LeftButton, Qt.NoModifier, c)
    QTest.mouseMove(cv, c + QPoint(10, 0))
    QTest.mouseMove(cv, c + QPoint(int(48 * cv.zoom), 0))
    QTest.mouseRelease(cv, Qt.LeftButton, Qt.NoModifier, c + QPoint(int(48 * cv.zoom), 0))
    assert r.x == 88
    # link it to Details and make it a component; undo brings it back
    w.link_box.setCurrentIndex(w.link_box.findData(w.doc.screens_only()[2].id))
    w.set_link(w.link_box.currentIndex())
    assert r.link == w.doc.screens_only()[2].id
    n = len(w.doc.components())
    w.make_component()
    assert len(w.doc.components()) == n + 1 and w.selected()[0].kind == "instance"
    w.undo()
    assert len(w.doc.components()) == n
    w.redo()
    # the prototype: Sign in -> Home -> back
    pv = w.preview()
    pl = pv.player
    assert pl.cur.name == "Sign in"
    hr = pl.doc.hotspots(pl.cur)[0][0]
    f = pl.frame()
    k = f.width() / pl.cur.w
    QTest.mouseClick(pl, Qt.LeftButton, Qt.NoModifier, (f.topLeft() + hr.center() * k).toPoint())
    assert pl.cur.name == "Home"
    assert pl.go("back") and pl.cur.name == "Sign in"
    pv.close()
    path = tmp_path / "w.mydesign"
    assert w.write(path) and not w.modified
    assert len(w.export_to(str(tmp_path / "out"), w.doc.screens_only(), "png1")) == 3
    w2 = design.DesignWindow(str(path))
    assert len(w2.doc.screens) == len(w.doc.screens)
    w.modified = w2.modified = False
