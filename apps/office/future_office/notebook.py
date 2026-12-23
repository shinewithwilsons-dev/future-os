""".mynotes: Future Notes' notebook format.

A .mynotes file is a ZIP archive holding:
  mimetype          "application/x-future-mynotes" (stored first, uncompressed)
  notebook.json     {"format": "mynotes", "version": 1, "title", "created", "modified",
                     "sections": [{"id", "title", "colour", "pages": [{"id", "title",
                     "created", "modified", "tags": [...]}]}]}
  pages/<id>.html   each page's body as Qt rich-text HTML
  media/<name>      pictures, referenced from pages as "media/<name>"
"""
from __future__ import annotations

import html as htmlmod
import json
import os
import re
import secrets
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

MIMETYPE = "application/x-future-mynotes"
VERSION = 1
MAX_MEMBER = 200 * 1024 * 1024
COLOURS = ["#7b1fa2", "#2f5496", "#2e7d32", "#c0603a", "#00838f", "#ad1457", "#f9a825", "#5d4037"]
TAGS = {"todo": "To do", "important": "Important", "question": "Question", "idea": "Idea"}


class NotebookError(Exception):
    pass


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _id() -> str:
    return secrets.token_hex(6)


def plain_text(html: str) -> str:
    text = re.sub(r"(?is)<(style|head)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</tr>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = htmlmod.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r" *\n *", "\n", text).strip()


@dataclass
class Page:
    title: str = "Untitled page"
    html: str = ""
    tags: list[str] = field(default_factory=list)
    id: str = field(default_factory=_id)
    created: str = field(default_factory=_now)
    modified: str = field(default_factory=_now)

    def text(self) -> str:
        return plain_text(self.html)

    def todo_counts(self) -> tuple[int, int]:
        """(ticked, total) to-do boxes on the page."""
        t = self.text()
        done = t.count("\u2611")
        return done, done + t.count("\u2610")


@dataclass
class Section:
    title: str = "New section"
    colour: str = COLOURS[0]
    pages: list[Page] = field(default_factory=list)
    id: str = field(default_factory=_id)


@dataclass
class Hit:
    section: Section
    page: Page
    snippet: str


@dataclass
class Notebook:
    title: str = "My notebook"
    sections: list[Section] = field(default_factory=list)
    media: dict[str, bytes] = field(default_factory=dict)
    created: str = field(default_factory=_now)

    @classmethod
    def starter(cls, title: str = "My notebook") -> "Notebook":
        nb = cls(title)
        s = nb.add_section("Quick notes")
        s.pages.append(Page("Welcome to Future Notes",
                            "<p>Type anywhere on this page. Notes save by themselves.</p>"
                            "<p>\u2610 Add a section for each part of your life</p>"
                            "<p>\u2610 Press Ctrl+1 to add a to-do box, then click it to tick</p>"
                            "<p>\u2610 Search every page with Ctrl+E</p>"))
        return nb

    def add_section(self, title: str = "New section") -> Section:
        s = Section(title, COLOURS[len(self.sections) % len(COLOURS)])
        self.sections.append(s)
        return s

    def find_page(self, page_id: str) -> tuple[Section, Page] | None:
        for s in self.sections:
            for p in s.pages:
                if p.id == page_id:
                    return s, p
        return None

    def search(self, query: str, tag: str | None = None) -> list[Hit]:
        q = query.strip().lower()
        hits = []
        for s in self.sections:
            for p in s.pages:
                if tag and tag not in p.tags:
                    continue
                text = p.text()
                hay = f"{p.title}\n{text}".lower()
                if q and q not in hay:
                    continue
                i = text.lower().find(q) if q else 0
                if i < 0:
                    i = 0
                start = max(0, i - 30)
                snippet = ("…" if start else "") + text[start:start + 90].replace("\n", " ")
                hits.append(Hit(s, p, snippet))
        return hits

    def move_page(self, page_id: str, section: Section, index: int | None = None) -> None:
        found = self.find_page(page_id)
        if not found:
            raise KeyError(page_id)
        src, page = found
        src.pages.remove(page)
        section.pages.insert(len(section.pages) if index is None else index, page)

    def add_media(self, name: str, data: bytes) -> str:
        stem, dot, ext = _safe(name).rpartition(".")
        base = stem if dot else ext
        ext = ext if dot else "png"
        n, candidate = 1, f"{base}.{ext}"
        while candidate in self.media and self.media[candidate] != data:
            n += 1
            candidate = f"{base}-{n}.{ext}"
        self.media[candidate] = data
        return "media/" + candidate

    # ----- file -----
    def to_json(self) -> dict:
        return {"format": "mynotes", "version": VERSION, "title": self.title, "created": self.created,
                "modified": _now(),
                "sections": [{"id": s.id, "title": s.title, "colour": s.colour,
                              "pages": [{"id": p.id, "title": p.title, "created": p.created,
                                         "modified": p.modified, "tags": p.tags} for p in s.pages]}
                             for s in self.sections]}

    def save(self, path: str | Path) -> None:
        path = Path(path)
        used = set()
        for s in self.sections:
            for p in s.pages:
                used.update(re.findall(r'media/([^"\'\s)>]+)', p.html))
        tmp = path.with_name(path.name + ".tmp")
        with zipfile.ZipFile(tmp, "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, compress_type=zipfile.ZIP_STORED)
            z.writestr("notebook.json", json.dumps(self.to_json(), indent=1), compress_type=zipfile.ZIP_DEFLATED)
            for s in self.sections:
                for p in s.pages:
                    z.writestr(f"pages/{p.id}.html", p.html, compress_type=zipfile.ZIP_DEFLATED)
            for name, data in self.media.items():
                if name in used:
                    z.writestr(f"media/{_safe(name)}", data, compress_type=zipfile.ZIP_DEFLATED)
        with open(tmp, "rb+") as fh:
            os.fsync(fh.fileno())
        tmp.replace(path)

    @classmethod
    def load(cls, path: str | Path) -> "Notebook":
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise NotebookError(f"Not a .mynotes file: {exc}") from exc
        with z:
            names = set(z.namelist())

            def read(name: str) -> bytes:
                info = z.getinfo(name)
                if info.file_size > MAX_MEMBER:
                    raise NotebookError(f"{name} is too large")
                return z.read(name)

            if "mimetype" not in names or read("mimetype").decode(errors="replace").strip() != MIMETYPE:
                raise NotebookError("Not a Future Notes notebook")
            try:
                meta = json.loads(read("notebook.json"))
            except (KeyError, ValueError) as exc:
                raise NotebookError(f"Damaged notebook: {exc}") from exc
            nb = cls(meta.get("title", "Notebook"), created=meta.get("created", _now()))
            for sd in meta.get("sections", []):
                s = Section(sd.get("title", "Section"), sd.get("colour", COLOURS[0]), id=_clean_id(sd.get("id")))
                for pd in sd.get("pages", []):
                    pid = _clean_id(pd.get("id"))
                    member = f"pages/{pid}.html"
                    body = read(member).decode("utf-8", errors="replace") if member in names else ""
                    s.pages.append(Page(pd.get("title", "Page"), body, [t for t in pd.get("tags", []) if t in TAGS],
                                        pid, pd.get("created", _now()), pd.get("modified", _now())))
                nb.sections.append(s)
            for name in names:
                if name.startswith("media/") and not name.endswith("/"):
                    nb.media[_safe(PurePosixPath(name).name)] = read(name)
        return nb


def _clean_id(value) -> str:
    v = str(value or "")
    return v if re.fullmatch(r"[0-9a-f]{4,32}", v) else _id()


def _safe(name: str) -> str:
    name = PurePosixPath(name.replace("\\", "/")).name
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name).lstrip(".")
    return name or "image.png"
