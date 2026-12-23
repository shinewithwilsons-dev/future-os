"""Future Cut tests (offscreen; they make their own media with ffmpeg)."""
import json
import os
import shutil
import subprocess

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_studio import timeline as T  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
app = QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    d = tmp_path_factory.mktemp("media")
    run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)  # noqa: E731
    run("-f", "lavfi", "-i", "color=c=0x00ff00:s=320x180:r=25:d=4", "-f", "lavfi", "-i", "sine=f=440:d=4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "green.mp4"))
    run("-f", "lavfi", "-i", "color=c=red:s=200x200", "-frames:v", "1", str(d / "red.png"))
    run("-f", "lavfi", "-i", "sine=f=220:d=6", str(d / "tone.wav"))
    return d


def px(path, t, x, y):
    img = QImage()
    img.loadFromData(T.frame_png(str(path), t, 320))
    return img.pixelColor(x, y)


def loudness(path, a, b):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", f"atrim={a}:{b},volumedetect", "-f",
                        "null", "-"], capture_output=True, text=True)
    line = next(ln for ln in r.stderr.splitlines() if "mean_volume" in ln)
    return float(line.split("mean_volume:")[1].split()[0])


def test_probe_and_model(media, tmp_path):
    v, i, a = (T.probe(media / n) for n in ("green.mp4", "red.png", "tone.wav"))
    assert (v.kind, i.kind, a.kind) == ("video", "image", "audio")
    assert abs(v.duration - 4) < 0.1 and v.has_audio and a.duration > 5.9
    p = T.Project(640, 360, 25)
    c1 = p.add(T.clip_from_media(v, "V1", 0))
    c2 = p.add(T.clip_from_media(i, "V1", 1))          # overlaps c1, so it is pushed after it
    assert c2.start == pytest.approx(c1.end)
    right = p.split(c1, 1.5)
    assert (c1.end, right.start, right.inp) == (1.5, 1.5, 1.5)
    p.trim(right, "right", 99)                          # cannot go past the source or the next clip
    assert right.end == pytest.approx(4.0)
    p.trim(right, "left", 0.2)                          # cannot overlap c1
    assert right.start == pytest.approx(1.5)
    p.remove(c1, ripple=True)
    assert right.start == pytest.approx(0) and c2.start == pytest.approx(2.5)
    f = tmp_path / "x.mycut"
    p.save(f)
    d = json.loads(f.read_text())
    assert d["mimetype"] == T.MIMETYPE
    q = T.Project.load(f)
    assert sorted(os.path.basename(c.path) for c in q.clips) == ["green.mp4", "red.png"]
    assert all(os.path.isabs(c.path) and os.path.exists(c.path) for c in q.clips)
    bad = tmp_path / "bad.mycut"
    bad.write_text('{"mimetype": "text/plain"}')
    with pytest.raises(T.CutError):
        T.Project.load(bad)


def test_export_picture_and_sound(media, tmp_path):
    from future_studio.cut import title_png
    p = T.Project(320, 180, 25)
    g = p.add(T.clip_from_media(T.probe(media / "green.mp4"), "V1", 0))
    g.fade_in = 1.0
    r = p.add(T.clip_from_media(T.probe(media / "red.png"), "V1", 4))
    r.out = 2
    t = p.add(T.title_clip("V2", 1, "HELLO"))
    t.fade_in = t.fade_out = 0
    t.box = True
    a = p.add(T.clip_from_media(T.probe(media / "tone.wav"), "A1", 4))
    a.out = 2
    a.volume = 0.25
    out = tmp_path / "out.mp4"
    seen = []
    T.export(p, str(out), title_png=title_png, progress=seen.append)
    info = T.probe(out)
    assert abs(info.duration - 6) < 0.15 and info.has_audio and (info.width, info.height) == (320, 180)
    assert seen and seen[-1] > 0.9
    assert px(out, 0.05, 10, 10).green() < 60                  # fading in from black
    assert px(out, 0.6, 10, 10).green() > 100 and px(out, 3.5, 10, 10).green() > 200
    c = px(out, 2, 160, 90)                                       # dark title band over the green
    assert c.green() < 150
    assert px(out, 5, 160, 90).red() > 200                        # the picture, centred
    assert px(out, 5, 10, 90).red() < 40                          # with black bars at the sides
    assert loudness(out, 4.2, 5.8) < loudness(out, 1.2, 3.8)     # quieter music after the clip


def test_window_edit_preview_and_proxy(media, tmp_path):
    from future_studio.cut import CutWindow, compose
    w = CutWindow()
    w.resize(1400, 900)
    w.show()
    QTest.qWaitForWindowExposed(w)
    try:
        clips = w.add_media_to_timeline([str(media / "green.mp4"), str(media / "red.png")])
        assert [c.track for c in clips] == ["V1", "V1"] and clips[1].start == pytest.approx(clips[0].end)
        w.add_media_to_timeline([str(media / "tone.wav")])
        assert w.prj.track_clips("A1")[0].kind == "audio"
        # drag the picture clip to the right along the timeline
        item = w.tl.clip_items[clips[1].id]
        vp = w.tl.viewport()
        start = w.tl.mapFromScene(item.sceneBoundingRect().center())
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, start)
        for k in range(1, 7):
            QTest.mouseMove(vp, start + QPointF(k * 20, 0).toPoint())
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, start + QPointF(120, 0).toPoint())
        moved = w.prj.get(clips[1].id)
        assert moved.start == pytest.approx(4 + 120 / w.tl.pps, abs=0.05)
        w.undo()
        assert w.prj.get(clips[1].id).start == pytest.approx(4)
        # trim the right edge of the video clip
        item = w.tl.clip_items[clips[0].id]
        r = item.sceneBoundingRect()
        edge = w.tl.mapFromScene(QPointF(r.right() - 5, r.center().y()))
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, edge)
        for k in range(1, 7):
            QTest.mouseMove(vp, edge - QPointF(k * 10, 0).toPoint())
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, edge - QPointF(60, 0).toPoint())
        assert w.prj.get(clips[0].id).length == pytest.approx(4 - 60 / w.tl.pps, abs=0.05)
        # split, title, preview
        w.seek(1.0)
        w.tl.select([])
        w.split()
        assert len(w.prj.track_clips("V1")) == 3
        w.add_title()
        assert w.tl.selected_clips()[0].kind == "title"
        w.set_clip(text="Hi")
        img = compose(w.prj, 0.5, 320, 180)
        assert img.pixelColor(5, 90).green() > 200
        # the playable preview is rendered by ffmpeg in the background
        w.make_proxy(w._state())
        for _ in range(600):
            if w.proc is None:
                break
            QTest.qWait(50)
        assert w.proxy and os.path.getsize(w.proxy) > 1000
        f = tmp_path / "p.mycut"
        assert w.write(f)
        w2 = CutWindow(str(f))
        assert len(w2.prj.clips) == len(w.prj.clips) and w2.bin.count() == 3
        w2.modified = False
        w2.close()
    finally:
        w.modified = False
        w.close()
