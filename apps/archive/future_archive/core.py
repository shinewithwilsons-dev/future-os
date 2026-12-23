"""Archive engine: list, extract and create zip, 7z and tar archives safely."""
from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

try:
    import pyzipper  # AES-256 zip encryption
except ImportError:  # pragma: no cover
    pyzipper = None
try:
    import py7zr
except ImportError:  # pragma: no cover
    py7zr = None

TAR_MODES = {
    ".tar": "", ".tar.gz": "gz", ".tgz": "gz", ".tar.bz2": "bz2",
    ".tbz2": "bz2", ".tar.xz": "xz", ".txz": "xz",
}
FORMATS = ["zip", "7z", "tar", "tar.gz", "tar.bz2", "tar.xz"]


class ArchiveError(Exception):
    """A user-facing problem with an archive."""


@dataclass
class Entry:
    name: str
    size: int
    is_dir: bool
    encrypted: bool = False


def detect_format(path: str | os.PathLike, must_exist: bool = False) -> str:
    p = Path(path)
    if must_exist and not p.is_file():
        raise ArchiveError(f"Not found: {p}")
    name = p.name.lower()
    for ext in sorted(TAR_MODES, key=len, reverse=True):
        if name.endswith(ext):
            return "tar"
    if name.endswith(".7z"):
        return "7z"
    if name.endswith(".zip"):
        return "zip"
    if p.exists():
        if zipfile.is_zipfile(p):
            return "zip"
        if py7zr and py7zr.is_7zfile(p):
            return "7z"
        if tarfile.is_tarfile(p):
            return "tar"
    raise ArchiveError(f"Unsupported or unknown archive type: {p.name}")


def _safe_target(dest: Path, member: str) -> Path:
    """Refuse entries that would escape the destination (zip-slip)."""
    target = (dest / member).resolve()
    root = dest.resolve()
    if target != root and root not in target.parents:
        raise ArchiveError(f"Blocked unsafe path in archive: {member}")
    return target


def list_entries(path, password: str | None = None) -> list[Entry]:
    fmt = detect_format(path, must_exist=True)
    if fmt == "zip":
        with zipfile.ZipFile(path) as zf:
            return [Entry(i.filename, i.file_size, i.is_dir(), bool(i.flag_bits & 0x1))
                    for i in zf.infolist()]
    if fmt == "7z":
        _need_7z()
        try:
            with py7zr.SevenZipFile(path, password=password) as zf:
                return [Entry(i.filename, i.uncompressed or 0, i.is_directory, zf.needs_password())
                        for i in zf.list()]
        except py7zr.exceptions.PasswordRequired as exc:
            raise ArchiveError("Wrong or missing password") from exc
        except (TypeError, ValueError, KeyError, py7zr.exceptions.Bad7zFile) as exc:
            # py7zr reports a wrong password on encrypted headers as a parse error
            raise ArchiveError("Wrong or missing password, or a damaged 7z file") from exc
    with tarfile.open(path) as tf:
        return [Entry(m.name, m.size, m.isdir()) for m in tf.getmembers()]


def extract(path, dest, password: str | None = None, scan: bool = True) -> Path:
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    fmt = detect_format(path)
    names = [e.name for e in list_entries(path, password)]
    for n in names:
        _safe_target(dest, n)
    pw = password.encode() if password else None
    try:
        if fmt == "zip":
            opener = pyzipper.AESZipFile if pyzipper else zipfile.ZipFile
            with opener(path) as zf:
                if pw:
                    zf.setpassword(pw)
                zf.extractall(dest)
        elif fmt == "7z":
            with py7zr.SevenZipFile(path, password=password) as zf:
                zf.extractall(dest)
        else:
            with tarfile.open(path) as tf:
                tf.extractall(dest, filter="data")
    except ArchiveError:
        raise
    except RuntimeError as exc:  # zipfile raises RuntimeError for bad/missing passwords
        raise ArchiveError("Wrong or missing password") from exc
    except Exception as exc:
        if "password" in str(exc).lower() or type(exc).__name__ in {"Bad7zFile", "PasswordRequired"}:
            raise ArchiveError("Wrong or missing password") from exc
        raise
    if scan:
        scan_with_shield(dest)
    return dest


def create(sources, out, fmt: str | None = None, password: str | None = None,
           level: int = 6) -> Path:
    out = Path(out)
    fmt = fmt or detect_format(out)
    if fmt == "tar":
        name = out.name.lower()
        fmt = next((f for f in ("tar.gz", "tar.bz2", "tar.xz") if name.endswith(f)), "tar")
        if name.endswith(".tgz"):
            fmt = "tar.gz"
    if fmt not in FORMATS:
        raise ArchiveError(f"Cannot create {fmt} archives")
    if password and fmt.startswith("tar"):
        raise ArchiveError("Tar archives cannot be password protected; use zip or 7z")
    files = _walk(sources)
    if fmt == "zip":
        if password:
            if not pyzipper:
                raise ArchiveError("AES encryption needs the pyzipper library")
            zf = pyzipper.AESZipFile(out, "w", compression=zipfile.ZIP_DEFLATED,
                                     compresslevel=level, encryption=pyzipper.WZ_AES)
            zf.setpassword(password.encode())
        else:
            zf = zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=level)
        with zf:
            for src, arc in files:
                zf.write(src, arc)
    elif fmt == "7z":
        _need_7z()
        with py7zr.SevenZipFile(out, "w", password=password,
                                header_encryption=bool(password)) as zf:
            for src, arc in files:
                zf.write(src, arc)
    else:
        mode = "w:" + fmt.split(".")[1] if "." in fmt else "w"
        with tarfile.open(out, mode) as tf:
            for src, arc in files:
                tf.add(src, arc, recursive=False)
    return out


def _walk(sources):
    items = []
    for s in sources:
        s = Path(s)
        if not s.exists():
            raise ArchiveError(f"Not found: {s}")
        if s.is_dir():
            items.append((s, s.name))
            for root, dirs, fs in os.walk(s):
                dirs.sort()
                for d in dirs:
                    p = Path(root) / d
                    items.append((p, str(Path(s.name) / p.relative_to(s))))
                for f in sorted(fs):
                    p = Path(root) / f
                    items.append((p, str(Path(s.name) / p.relative_to(s))))
        else:
            items.append((s, s.name))
    return items


def _need_7z():
    if not py7zr:
        raise ArchiveError("7z support needs the py7zr library")


def scan_with_shield(folder) -> str | None:
    """Scan extracted files with Future Shield (ClamAV) when it is installed."""
    tool = shutil.which("clamdscan") or shutil.which("clamscan")
    if not tool:
        return None
    result = subprocess.run([tool, "--infected", "--no-summary", str(folder)],
                            capture_output=True, text=True)
    if result.returncode == 1:
        raise ArchiveError("Future Shield found a threat in the extracted files:\n" + result.stdout)
    return result.stdout
