""".mydoc: Future Write's own document format.

A .mydoc file is a ZIP archive (like .docx/.odt) holding:
  mimetype          "application/x-future-mydoc" (stored first, uncompressed)
  meta.json         {"format": "mydoc", "version": 1, title, author, created, modified,
                     page: {size, orientation, margins_mm}, words}
  content.html      the document body as Qt rich-text HTML
  media/<name>      embedded images, referenced from content.html as "media/<name>"
"""
from __future__ import annotations

import json
import os
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

MIMETYPE = "application/x-future-mydoc"
VERSION = 1
MAX_MEMBER = 200 * 1024 * 1024   # refuse absurd members (zip bombs)


class MyDocError(Exception):
    pass


@dataclass
class MyDoc:
    html: str = ""
    meta: dict = field(default_factory=dict)
    media: dict[str, bytes] = field(default_factory=dict)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def save(path: str | Path, doc: MyDoc) -> None:
    meta = {"format": "mydoc", "version": VERSION, "created": _now(), **doc.meta}
    meta["modified"] = _now()
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, compress_type=zipfile.ZIP_STORED)
        z.writestr("meta.json", json.dumps(meta, indent=2), compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("content.html", doc.html, compress_type=zipfile.ZIP_DEFLATED)
        for name, data in doc.media.items():
            z.writestr(f"media/{_safe(name)}", data, compress_type=zipfile.ZIP_DEFLATED)
    with open(tmp, "rb+") as fh:          # flush to disk before the rename
        os.fsync(fh.fileno())
    tmp.replace(path)          # atomic: never leaves a half-written file


def load(path: str | Path) -> MyDoc:
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise MyDocError(f"Not a .mydoc file: {exc}") from exc
    with z:
        names = set(z.namelist())
        if "mimetype" not in names or z.read("mimetype").decode(errors="replace") != MIMETYPE:
            raise MyDocError("Not a .mydoc file (missing or wrong mimetype)")
        for info in z.infolist():
            if info.file_size > MAX_MEMBER:
                raise MyDocError(f"{info.filename} is too large")
        meta = json.loads(z.read("meta.json")) if "meta.json" in names else {}
        if int(meta.get("version", 1)) > VERSION:
            raise MyDocError("This document was made by a newer Future Write")
        html = z.read("content.html").decode("utf-8") if "content.html" in names else ""
        media = {}
        for n in names:
            if n.startswith("media/") and not n.endswith("/"):
                media[_safe(n[6:])] = z.read(n)
    return MyDoc(html, meta, media)


def _safe(name: str) -> str:
    """Flatten a member name so it can never escape media/."""
    base = PurePosixPath(name.replace("\\", "/")).name
    if not base or base in (".", ".."):
        raise MyDocError(f"Bad media name {name!r}")
    return base


def count_words(text: str) -> int:
    return len(text.split())
