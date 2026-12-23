"""Future Vector tests (run offscreen)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QPainterPath  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_studio import svgio  # noqa: E402
from future_studio.vector import VectorWindow, VGroup, VPath, VText  # noqa: E402

app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    w = VectorWindow()
    w.resize(1400, 900)
    w.show()
    QTest.qWaitForWindowExposed(w)
    w.view.resetTransform()
    w.view.centerOn(500, 350)
    app.processEvents()
    yield w
    w.modified = False
    w.close()


def vp(w, x, y) -> QPoint:
    return w.view.mapFromScene(QPointF(x, y))


def drag(w, a, b, mods=Qt.NoModifier, steps=6):
    vpw = w.view.viewport()
    QTest.mousePress(vpw, Qt.LeftButton, mods, vp(w, *a))
    for k in range(1, steps + 1):
        x = a[0] + (b[0] - a[0]) * k / steps
        y = a[1] + (b[1] - a[1]) * k / steps
        QTest.mouseMove(vpw, vp(w, x, y))
    QTest.mouseRelease(vpw, Qt.LeftButton, mods, vp(w, *b))
    app.processEvents()


def test_svg_roundtrip_and_safety():
    src = """<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 200 100' width='400' height='200'>
      <defs><linearGradient id='g'><stop offset='0' stop-color='#ff0000'/></linearGradient></defs>
      <rect id='background' width='200' height='100' fill='#eeeeee'/>
      <rect x='10' y='10' width='50' height='30' fill='url(#g)'/>
      <path d='M100 10 a20 20 0 1 0 40 0z' fill='blue' stroke='black' stroke-width='2'/>
      <text x='10' y='90' font-size='12'>Hi</text></svg>"""
    d = svgio.read_svg(src)
    assert (d.width, d.height) == (200, 100) and d.background == "#eeeeee"
    assert isinstance(d.shapes[0].fill, svgio.Gradient) and d.shapes[0].fill.first() == "#ff0000"
    assert d.shapes[2].kind == "text" and d.shapes[2].text == "Hi"
    d2 = svgio.read_svg(svgio.write_svg(d))
    assert len(d2.shapes) == 3
    r1, r2 = d.shapes[1].path.boundingRect(), d2.shapes[1].path.boundingRect()
    assert abs(r1.width() - r2.width()) < 0.5 and abs(r1.left() - r2.left()) < 0.5
    with pytest.raises(svgio.SvgError):
        svgio.read_svg("<!DOCTYPE x [<!ENTITY a 'b'>]><svg xmlns='http://www.w3.org/2000/svg'/>")


def test_shape_tools_and_handles(win):
    win.set_tool("rect")
    drag(win, (100, 100), (200, 160))
    objs = win.objects()
    assert len(objs) == 1 and isinstance(objs[0], VPath)
    r = objs[0].sceneBoundingRect()
    assert abs(r.width() - 100 - objs[0].width) < 3
    win.set_tool("select")
    objs[0].setSelected(True)
    win.handles.refresh()
    br = win.handles.handles()["br"].center()
    drag(win, (br.x(), br.y()), (br.x() + 100, br.y() + 60))
    r2 = objs[0].path().boundingRect()
    assert abs(r2.width() - 200) < 3 and abs(r2.height() - 120) < 3
    win.undo()
    assert abs(win.objects()[0].path().boundingRect().width() - 100) < 1
    # move by dragging the body
    it = win.objects()[0]
    it.setSelected(True)
    drag(win, (150, 130), (250, 230))
    assert abs(win.objects()[0].path().boundingRect().left() - 200) < 2
    assert win.objects()[0].pos() == QPointF(0, 0)


def test_rotate_handle(win):
    win.set_tool("rect")
    drag(win, (300, 300), (400, 340))
    win.set_tool("select")
    it = win.objects()[0]
    it.setSelected(True)
    win.handles.refresh()
    rot = win.handles.handles()["rot"].center()
    c = it.sceneBoundingRect().center()
    # drag from the rotate handle (straight above) to straight right => 90°
    drag(win, (rot.x(), rot.y()), (c.x() + 80, c.y()), steps=10)
    r = win.objects()[0].path().boundingRect()
    assert abs(r.width() - 40) < 3 and abs(r.height() - 100) < 3


def test_pen_pencil_text(win):
    win.set_tool("pen")
    vpw = win.view.viewport()
    for x, y in [(100, 100), (200, 100), (200, 200)]:
        QTest.mouseClick(vpw, Qt.LeftButton, Qt.NoModifier, vp(win, x, y))
    QTest.mouseClick(vpw, Qt.LeftButton, Qt.NoModifier, vp(win, 100, 100))  # closes
    p = win.objects()[0]
    assert isinstance(p, VPath) and p.fill is not None
    assert abs(p.path().boundingRect().width() - 100) < 1
    win.set_tool("pencil")
    QTest.mousePress(vpw, Qt.LeftButton, Qt.NoModifier, vp(win, 300, 300))
    for k in range(30):
        QTest.mouseMove(vpw, vp(win, 300 + k * 5, 300 + (k % 5) * 3))
    QTest.mouseRelease(vpw, Qt.LeftButton, Qt.NoModifier, vp(win, 450, 300))
    assert len(win.objects()) == 2 and win.objects()[1].fill is None
    win.set_tool("text")
    QTest.mouseClick(vpw, Qt.LeftButton, Qt.NoModifier, vp(win, 500, 500))
    t = win.objects()[-1]
    assert isinstance(t, VText) and t.toPlainText() == "Text"


def test_booleans_group_align(win):
    a = QPainterPath()
    a.addRect(0, 0, 100, 100)
    b = QPainterPath()
    b.addRect(50, 0, 100, 100)
    for op, area_w in [("unite", 150), ("intersect", 50), ("subtract", 50)]:
        for it in win.objects():
            win.scene.removeItem(it)
        p1, p2 = win.add_path(QPainterPath(a)), win.add_path(QPainterPath(b))
        p1.setSelected(True)
        p2.setSelected(True)
        win.boolean(op)
        objs = win.objects()
        assert len(objs) == 1
        assert abs(objs[0].path().boundingRect().width() - area_w) < 1, op
    for it in win.objects():
        win.scene.removeItem(it)
    p1, p2 = win.add_path(QPainterPath(a)), win.add_path(QPainterPath(b))
    win.scene.clearSelection()
    p1.setSelected(True)
    p2.setSelected(True)
    win.align("top")
    win.group()
    g = win.objects()
    assert len(g) == 1 and isinstance(g[0], VGroup)
    win.transform_sel(flip="h")
    win.ungroup()
    assert len(win.objects()) == 2


def test_node_drag(win):
    a = QPainterPath()
    a.addRect(100, 100, 100, 100)
    p = win.add_path(a)
    win.set_tool("node")
    win.nodes.set_target(p)
    drag(win, (100, 100), (80, 70))
    r = win.objects()[0].path().boundingRect()
    assert abs(r.left() - 80) < 1 and abs(r.top() - 70) < 1
    assert abs(r.right() - 200) < 1


def test_save_reload_export(win, tmp_path):
    win.set_tool("ellipse")
    drag(win, (100, 100), (300, 200))
    win.add_text(QPointF(50, 400), "Future")
    win.scene.clearFocus()
    f = tmp_path / "a.svg"
    assert win.write(f)
    w2 = VectorWindow(str(f))
    try:
        assert len(w2.objects()) == 2
        assert isinstance(w2.objects()[1], VText) and w2.objects()[1].toPlainText() == "Future"
        assert w2.export_png(str(tmp_path / "a.png"), 1)
        assert w2.export_pdf(str(tmp_path / "a.pdf"))
        img = w2.render_image(1)
        assert img.width() == 1000
        assert img.pixelColor(200, 150).name() == "#c0603a"
        assert (tmp_path / "a.pdf").stat().st_size > 500
    finally:
        w2.modified = False
        w2.close()


def test_gradients_read_write_render(win, tmp_path):
    src = """<svg xmlns='http://www.w3.org/2000/svg' xmlns:xlink='http://www.w3.org/1999/xlink' width='400' height='200'>
      <defs>
        <linearGradient id='base'><stop offset='0%' stop-color='#ff0000'/><stop offset='100%' stop-color='#0000ff'
            stop-opacity='0.5'/></linearGradient>
        <linearGradient id='user' xlink:href='#base' gradientUnits='userSpaceOnUse' x1='0' y1='0' x2='0' y2='100'/>
        <radialGradient id='rad'><stop offset='0' stop-color='white'/><stop offset='1' stop-color='black'/></radialGradient>
      </defs>
      <rect x='0' y='0' width='200' height='100' fill='url(#base)'/>
      <rect x='0' y='0' width='200' height='100' transform='translate(200 0)' fill='url(#user)'/>
      <circle cx='100' cy='150' r='50' fill='url(#rad)'/></svg>"""
    d = svgio.read_svg(src)
    lin, user, rad = (s.fill for s in d.shapes)
    assert lin.kind == "linear" and (lin.x1, lin.x2) == (0, 1) and lin.stops[1][2] == 0.5
    assert user.stops[0][1] == "#ff0000" and abs(user.y2 - 1) < 1e-6 and abs(user.x2) < 1e-6   # vertical
    assert rad.kind == "radial" and abs(rad.r - 0.5) < 1e-6
    d2 = svgio.read_svg(svgio.write_svg(d))
    assert [s.fill.kind for s in d2.shapes] == ["linear", "linear", "radial"]
    assert abs(d2.shapes[1].fill.y2 - 1) < 1e-6 and d2.shapes[0].fill.stops[1][2] == 0.5
    # the editor draws it: red on the left, blue-ish on the right
    f = tmp_path / "g.svg"
    f.write_text(src)
    assert win.open_path(f)
    img = win.render_image(1)
    left, right = img.pixelColor(5, 50), img.pixelColor(195, 50)
    assert left.red() > 200 and left.blue() < 60
    assert right.blue() > right.red()
    top, bottom = img.pixelColor(300, 3), img.pixelColor(300, 97)
    assert top.red() > 200 and bottom.blue() > bottom.red()
    centre, edge = img.pixelColor(100, 150), img.pixelColor(100, 198)
    assert centre.lightness() > 200 and edge.lightness() < 80


def test_gradient_fill_from_panel(win, tmp_path):
    win.set_tool("rect")
    drag(win, (100, 100), (300, 200))
    win.objects()[0].setSelected(True)
    win.set_style(fill=svgio.Gradient.linear("#ffffff", "#000000", 0))
    win.undo()
    assert isinstance(win.objects()[0].fill, str)
    win.redo()
    g = win.objects()[0].fill
    assert isinstance(g, svgio.Gradient)
    f = tmp_path / "p.svg"
    assert win.write(f) and "linearGradient" in f.read_text()


def test_gradient_text_and_outline(win, tmp_path):
    from PySide6.QtGui import QFont
    from future_studio.vector import lighter
    assert lighter("#000000") == "#8c8c8c"
    p = QPainterPath()
    p.moveTo(50, 300)
    p.lineTo(450, 300)
    line = win.add_path(p, closed=False)
    line.stroke, line.width = svgio.Gradient.linear("#ff0000", "#0000ff", 0), 20
    line.restyle()
    t = win.add_text(QPointF(50, 50), "WWWWWW")
    win.scene.clearFocus()
    f = QFont("DejaVu Sans")
    f.setPixelSize(100)
    f.setBold(True)
    t.setFont(f)
    t.fill = svgio.Gradient.linear("#ff0000", "#0000ff", 0)
    t.restyle()
    img = win.render_image(1)
    a, b = img.pixelColor(60, 300), img.pixelColor(440, 300)
    assert a.red() > 200 and b.blue() > 200
    box = t.sceneBoundingRect()

    def ink(x0, x1):        # the most saturated pixel in a vertical strip of the text
        best = None
        for x in range(int(x0), int(x1)):
            for y in range(int(box.top()), int(box.bottom()), 3):
                c = img.pixelColor(x, y)
                if c.lightness() < 240 and (best is None or c.saturation() > best.saturation()):
                    best = c
        return best
    left, right = ink(box.left(), box.left() + 60), ink(box.right() - 60, box.right())
    assert left.red() > left.blue() and right.blue() > right.red()
    f = tmp_path / "t.svg"
    assert win.write(f)
    w2 = VectorWindow(str(f))
    try:
        kinds = [type(o).__name__ for o in w2.objects()]
        assert kinds == ["VPath", "VText"]
        assert isinstance(w2.objects()[0].stroke, svgio.Gradient)
        assert isinstance(w2.objects()[1].fill, svgio.Gradient)
    finally:
        w2.modified = False
        w2.close()
