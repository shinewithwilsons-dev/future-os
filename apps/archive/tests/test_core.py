import tarfile
import zipfile
from pathlib import Path

import pytest

from future_archive.cli import main
from future_archive.core import ArchiveError, create, extract, list_entries


@pytest.fixture
def src(tmp_path):
    d = tmp_path / "docs"
    (d / "sub").mkdir(parents=True)
    (d / "a.txt").write_text("hello future")
    (d / "sub" / "b.txt").write_text("nested" * 100)
    return d


@pytest.mark.parametrize("name", ["out.zip", "out.7z", "out.tar", "out.tar.gz", "out.tar.bz2", "out.tar.xz"])
def test_roundtrip(tmp_path, src, name):
    arc = create([src], tmp_path / name)
    names = {e.name.rstrip("/") for e in list_entries(arc)}
    assert "docs/a.txt" in names and "docs/sub/b.txt" in names
    out = extract(arc, tmp_path / "x", scan=False)
    assert (out / "docs" / "sub" / "b.txt").read_text() == "nested" * 100


@pytest.mark.parametrize("name", ["secret.zip", "secret.7z"])
def test_password(tmp_path, src, name):
    arc = create([src], tmp_path / name, password="s3cret")
    with pytest.raises(ArchiveError):
        extract(arc, tmp_path / "bad", password="wrong", scan=False)
    out = extract(arc, tmp_path / "good", password="s3cret", scan=False)
    assert (out / "docs" / "a.txt").read_text() == "hello future"


def test_tar_password_refused(tmp_path, src):
    with pytest.raises(ArchiveError):
        create([src], tmp_path / "x.tar.gz", password="pw")


def test_zip_slip_blocked(tmp_path):
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../../escape.txt", "bad")
    with pytest.raises(ArchiveError, match="unsafe"):
        extract(evil, tmp_path / "dest", scan=False)
    assert not (tmp_path.parent / "escape.txt").exists()


def test_tar_slip_blocked(tmp_path):
    evil = tmp_path / "evil.tar"
    payload = tmp_path / "p.txt"
    payload.write_text("bad")
    with tarfile.open(evil, "w") as tf:
        tf.add(payload, "../escape.txt")
    with pytest.raises(ArchiveError):
        extract(evil, tmp_path / "dest", scan=False)


def test_unknown_format(tmp_path):
    f = tmp_path / "notes.txt"
    f.write_text("plain")
    with pytest.raises(ArchiveError):
        list_entries(f)


def test_cli(tmp_path, src, capsys):
    arc = tmp_path / "c.zip"
    assert main(["create", str(arc), str(src)]) == 0
    assert main(["list", str(arc)]) == 0
    assert "docs/a.txt" in capsys.readouterr().out
    assert main(["extract", str(arc), "-o", str(tmp_path / "o"), "--no-scan"]) == 0
    assert main(["list", str(tmp_path / "missing.zip")]) == 1
