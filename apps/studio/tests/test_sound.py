import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from future_studio import audiocore as A  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
R = A.RATE


def noisy_tone(sec=2.0, hz=440.0):
    rng = np.random.default_rng(1)
    return A.tone(sec, hz, 0.5) + rng.standard_normal((int(sec * R), 2)).astype(np.float32) * 0.02


def test_levels_and_simple_edits():
    x = A.tone(1.0, 440, 0.5)
    assert abs(A.peak_db(x) - A.db(0.5)) < 0.01
    assert abs(A.peak_db(A.normalize(x, -1)) + 1) < 0.01
    assert abs(A.peak_db(A.gain(x, -6)) - (A.db(0.5) - 6)) < 0.01
    rest, piece = A.cut(x, 1000, 3000)
    assert len(rest) == R - 2000 and len(piece) == 2000
    assert len(A.insert(rest, 1000, piece)) == R
    f = A.fade(x, "in")
    assert abs(f[0]).max() < 1e-6 and abs(f[-200:]).max() > 0.4
    assert np.allclose(A.reverse(A.reverse(x)), x)
    lim = A.limit(x * 4, -1)
    assert A.peak_db(lim) <= -0.99
    m = A.match_loudness(x, -20)
    assert abs(A.rms_db(m) + 20) < 1.0
    freqs, lv = A.spectrum(x)
    assert abs(freqs[lv.argmax()] - 440) < 15


def test_filters_and_dynamics():
    low, high = A.tone(1, 60, 0.5), A.tone(1, 8000, 0.5)
    assert A.rms_db(A.filter_pass(low, "highpass", 300)) < A.rms_db(low) - 20
    assert A.rms_db(A.filter_pass(high, "lowpass", 1000)) < A.rms_db(high) - 20
    boosted = A.equalize(A.tone(1, 1000, 0.1), [0, 0, 6, 0, 0])
    assert abs(A.rms_db(boosted) - A.rms_db(A.tone(1, 1000, 0.1)) - 6) < 0.6
    loud = A.tone(1, 440, 0.9)
    assert A.rms_db(A.compress(loud, -20, 4, 5, 100)) < A.rms_db(loud) - 6
    quiet = np.random.default_rng(2).standard_normal((R, 2)).astype(np.float32) * 0.001
    assert A.rms_db(A.gate(quiet, -40)) < A.rms_db(quiet) - 20
    noise = np.random.default_rng(3).standard_normal((R * 2, 2)).astype(np.float32) * 0.02
    cleaned = A.reduce_noise(noise, A.noise_profile(noise[:R]), 18)
    assert A.rms_db(cleaned) < A.rms_db(noise) - 6
    assert len(A.echo(loud)) == len(loud) and len(A.reverb(loud)) == len(loud)
    gaps = A.find_silences(np.concatenate([loud, A.silence_of(1.0), loud]))
    assert len(gaps) == 1 and abs(gaps[0][0] - R) < R // 50


@needs_ffmpeg
def test_files_pitch_and_tempo(tmp_path):
    x = noisy_tone(1.0)
    for suf in (".wav", ".flac", ".mp3", ".ogg"):
        p = A.encode(x, tmp_path / f"t{suf}")
        back = A.decode(p)
        assert abs(len(back) - len(x)) < R * 0.06, suf
    faster = A.change_tempo(x, 2.0)
    assert abs(len(faster) - R / 2) < R * 0.02
    up = A.change_pitch(A.tone(1, 440, 0.5), 12)
    f, lv = A.spectrum(up)
    assert len(up) == R and abs(f[lv.argmax()] - 880) < 25
    with pytest.raises(A.AudioError):
        A.decode(tmp_path / "missing.wav")
    with pytest.raises(A.AudioError):
        A.encode(x, tmp_path / "x.xyz")


def test_session_edits_and_mix():
    s = A.Session()
    t = s.add_track()
    c = s.add_clip(t, A.tone(3, 440, 0.5), 1.0, "tone")
    assert s.length() == pytest.approx(4.0)
    right = s.split(c, 2.0)
    assert right and c.length == pytest.approx(1.0) and right.start == pytest.approx(2.0)
    s.delete_range(t, 2.5, 3.0)
    assert s.length() == pytest.approx(3.5)
    whole = s.mixdown()
    chunks = np.concatenate([s.mixdown(a, a + 0.3) for a in np.arange(0, 3.6, 0.3)])[: len(whole)]
    assert np.abs(whole - chunks).max() < 1e-6
    c.fade_in, c.gain_db = 0.5, -6
    m = s.mixdown(1.0, 1.01)
    assert np.abs(m).max() < 0.01
    s.insert_audio(t, 0.0, A.silence_of(1.0))
    assert t.clips[0].start == pytest.approx(0.0) and s.length() == pytest.approx(4.5)
    snap = s.snapshot()
    before = [c.source for c in t.clips]
    n = s.apply_effect(t, 2.0, 2.5, lambda d, a, b: A.gain(d, -12, a, b))
    assert n == 1 and [c.source for c in t.clips] != before
    s.restore(snap)
    assert [c.source for c in s.tracks[0].clips] == before
    t2 = s.add_track()
    s.add_clip(t2, A.tone(1, 220, 0.2), 0.0)
    t2.pan = -1.0
    m = s.mixdown(0, 1)
    assert np.abs(m[:, 1]).max() < 1e-6 and np.abs(m[:, 0]).max() > 0.2
    t2.solo = True
    assert s.audible() == [t2]


@needs_ffmpeg
def test_session_save_load(tmp_path):
    s = A.Session()
    t = s.add_track("Voice")
    c = s.add_clip(t, noisy_tone(2.0), 0.5, "take")
    c.fade_out = 0.3
    s.markers.append((1.0, "chorus"))
    p = s.save(tmp_path / "a.mysound")
    back = A.Session.load(p)
    assert back.tracks[0].name == "Voice" and back.markers == [(1.0, "chorus")]
    assert np.abs(back.mixdown() - s.mixdown()).max() < 1e-4
    bad = tmp_path / "b.mysound"
    bad.write_bytes(b"nope")
    with pytest.raises(A.AudioError):
        A.Session.load(bad)


@needs_ffmpeg
def test_window_editing(tmp_path):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from future_studio.sound import SoundWindow, TRACK_H
    A.encode(noisy_tone(4.0), tmp_path / "v.wav")
    w = SoundWindow()
    w.resize(1200, 700)
    w.show()
    app.processEvents()
    s = w.session
    w.import_files([str(tmp_path / "v.wav")], s.tracks[0], 1.0)
    assert s.length() == pytest.approx(5.0, abs=0.05)
    w.zoom_fit()
    app.processEvents()
    clip = s.tracks[0].clips[0]
    # drag the clip by its title bar onto the second track
    p = QPoint(int(w.x_of(2.0)), 10)
    QTest.mousePress(w.lanes, Qt.LeftButton, Qt.NoModifier, p)
    QTest.mouseMove(w.lanes, p + QPoint(int(w.pps * 0.5), TRACK_H))
    QTest.mouseRelease(w.lanes, Qt.LeftButton, Qt.NoModifier, p + QPoint(int(w.pps * 0.5), TRACK_H))
    assert clip in s.tracks[1].clips and clip.start == pytest.approx(1.5, abs=0.15)
    w.undo()
    assert s.tracks[0].clips and not s.tracks[1].clips
    # select a range in the waveform and cut / paste
    c = s.tracks[0].clips[0]
    w.sel, w.sel_tracks = (2.0, 3.0), {0}
    w.cut()
    assert s.length() == pytest.approx(4.0, abs=0.01)
    w.set_playhead(0.0)
    w.set_current_track(s.tracks[1])
    w.paste()
    assert s.tracks[1].clips[0].length == pytest.approx(1.0, abs=0.01)
    # effects through the same path the menus use
    w.sel, w.sel_tracks = (1.0, 2.0), {0}
    before = A.rms_db(s.range_audio(s.tracks[0], 1.0, 2.0))
    assert w.apply("Amplify", lambda x, a, b: A.gain(x, -10, a, b))
    after = A.rms_db(s.range_audio(s.tracks[0], 1.0, 2.0))
    assert after == pytest.approx(before - 10, abs=0.3)
    w.set_playhead(1.5)
    w.sel = None
    w.sel_clip = s.tracks[0].clips[0].id
    w.split()
    assert len(s.tracks[0].clips) >= 2
    w.add_marker()
    assert s.markers
    assert w.write(tmp_path / "w.mysound")
    assert w.export_to(str(tmp_path / "w.mp3"), True, 2, True)
    assert A.decode(tmp_path / "w.mp3").shape[0] > R * 3
    w.modified = False
    w.close()
    assert c is not None
