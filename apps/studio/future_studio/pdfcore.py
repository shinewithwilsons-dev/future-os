"""Future PDF engine: page tools, notes, highlights, text, signatures, forms and passwords.

Built on pypdf (BSD) for the file and reportlab (BSD) for drawn content. All positions are in
PDF points, measured from the top-left corner of the page as it is shown (rotation already applied),
which is what the Future PDF window works in.
"""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Highlight, Text
from pypdf.generic import ArrayObject, FloatObject, NameObject, TextStringObject

try:   # PyMuPDF (AGPL-3.0): true redaction, editing existing text, OCR fallback
    import pymupdf
except ImportError:  # pragma: no cover - the OS always installs it
    pymupdf = None

FONTS = {"Sans": "Helvetica", "Serif": "Times-Roman", "Mono": "Courier"}
# base-14 short names used by PyMuPDF: family -> (regular, bold, italic, bold italic)
BASE14 = {"Sans": ("helv", "hebo", "heit", "hebi"), "Serif": ("tiro", "tibo", "tiit", "tibi"),
          "Mono": ("cour", "cobo", "coit", "cobi")}


class PdfError(Exception):
    """A PDF could not be read or written; the message is shown to the user."""


# ---- reading -------------------------------------------------------------------------------
def open_pdf(path: str | Path, password: str = "") -> PdfReader:
    try:
        r = PdfReader(str(path))
    except Exception as e:  # pypdf raises many kinds
        raise PdfError(f"This file could not be opened as a PDF ({e}).") from e
    if r.is_encrypted:
        if not password or not r.decrypt(password):
            raise PdfError("This PDF is locked with a password.")
    return r


def needs_password(path: str | Path) -> bool:
    try:
        return PdfReader(str(path)).is_encrypted
    except Exception:
        return False


@dataclass
class Info:
    pages: int
    title: str
    author: str
    encrypted: bool
    has_form: bool
    sizes: list = field(default_factory=list)   # (width, height) in points, as shown


def info(path: str | Path, password: str = "") -> Info:
    r = open_pdf(path, password)
    meta = r.metadata or {}
    return Info(len(r.pages), str(meta.get("/Title", "") or ""), str(meta.get("/Author", "") or ""),
                PdfReader(str(path)).is_encrypted, bool(r.get_fields()),
                [shown_size(p) for p in r.pages])


def shown_size(page) -> tuple[float, float]:
    w, h = float(page.mediabox.width), float(page.mediabox.height)
    return (h, w) if (page.get("/Rotate", 0) or 0) % 180 else (w, h)


def page_texts(path: str | Path, password: str = "") -> list[str]:
    out = []
    for p in open_pdf(path, password).pages:
        try:
            out.append(p.extract_text() or "")
        except Exception:
            out.append("")
    return out


def search(path: str | Path, term: str, password: str = "") -> list[tuple[int, str]]:
    """Pages (0-based) that contain term, with a short snippet around the first hit."""
    term = term.strip()
    if not term:
        return []
    hits = []
    for i, t in enumerate(page_texts(path, password)):
        flat = re.sub(r"\s+", " ", t)
        k = flat.lower().find(term.lower())
        if k >= 0:
            hits.append((i, "…" + flat[max(0, k - 30):k + len(term) + 30] + "…"))
    return hits


# ---- writing helpers -----------------------------------------------------------------------
def _write(w: PdfWriter, out: str | Path) -> Path:
    out = Path(out)
    tmp = out.with_name(out.name + ".part")
    try:
        with open(tmp, "wb") as f:
            w.write(f)
        tmp.replace(out)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise PdfError(f"Could not save {out.name}: {e.strerror or e}") from e
    return out


def _writer_from(r: PdfReader) -> PdfWriter:
    w = PdfWriter(clone_from=r)
    return w


def parse_ranges(text: str, count: int) -> list[int]:
    """'1-3, 5, 8-' -> 0-based page indexes, in order, without repeats."""
    pages: list[int] = []
    for part in re.split(r"[,\s]+", text.strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", part)
        if m:
            a = int(m.group(1) or 1)
            b = int(m.group(2) or count)
        elif part.isdigit():
            a = b = int(part)
        else:
            raise PdfError(f"'{part}' is not a page number or range (use e.g. 1-3, 5).")
        if a < 1 or b > count or a > b:
            raise PdfError(f"Pages {part} are outside 1-{count}.")
        for n in range(a, b + 1):
            if n - 1 not in pages:
                pages.append(n - 1)
    if not pages:
        raise PdfError("No pages chosen.")
    return pages


# ---- page tools ----------------------------------------------------------------------------
def merge(files: list[str | Path], out: str | Path) -> Path:
    if not files:
        raise PdfError("Choose at least one PDF to combine.")
    w = PdfWriter()
    for f in files:
        w.append(open_pdf(f))
    return _write(w, out)


def extract(path: str | Path, pages: list[int], out: str | Path, password: str = "") -> Path:
    r = open_pdf(path, password)
    w = PdfWriter()
    for i in pages:
        w.add_page(r.pages[i])
    return _write(w, out)


def split(path: str | Path, folder: str | Path, every: int = 1, password: str = "") -> list[Path]:
    """Split into files of `every` pages: name-1.pdf, name-2.pdf, …"""
    r = open_pdf(path, password)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    every = max(1, every)
    outs = []
    for n, start in enumerate(range(0, len(r.pages), every), 1):
        w = PdfWriter()
        for i in range(start, min(start + every, len(r.pages))):
            w.add_page(r.pages[i])
        outs.append(_write(w, folder / f"{Path(path).stem}-{n}.pdf"))
    return outs


def arrange(path: str | Path, order: list[int], out: str | Path, rotations: dict[int, int] | None = None,
            password: str = "") -> Path:
    """New file with the pages in `order` (0-based, pages left out are deleted) and extra rotation per page."""
    r = open_pdf(path, password)
    w = _writer_from(r)
    rotations = rotations or {}
    keep = []
    for i in order:
        keep.append((i, w.pages[i]))
    # rebuild page list in the new order (clone keeps forms, outlines and metadata)
    for idx in range(len(w.pages) - 1, -1, -1):
        w.remove_page(idx)
    for i, page in keep:
        p = w.add_page(page)
        turn = rotations.get(i, 0) % 360
        if turn:
            p.rotate(turn)
    return _write(w, out)


# ---- marks drawn onto pages ----------------------------------------------------------------
@dataclass
class Mark:
    """One change to a page. kind: highlight | note | text | whiteout | image | ink | redact | edit.
    redact removes everything under rect from the file (text, picture pixels), then writes `text` if given.
    edit replaces a line of the page's own text (rect = the line) with `text` in a matching standard font.
    rect = (x, y, w, h) in points from the top-left of the page as shown."""
    kind: str
    page: int
    rect: tuple[float, float, float, float]
    text: str = ""
    colour: str = "#ffeb3b"
    size: float = 12
    font: str = "Sans"
    image: bytes = b""          # PNG for kind=image (signatures, pictures)
    points: list = field(default_factory=list)   # ink strokes: [[(x, y), …], …]
    bold: bool = False
    italic: bool = False


def _rgb(hexcol: str) -> tuple[float, float, float]:
    h = hexcol.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _to_pdf(page, x: float, y: float) -> tuple[float, float]:
    """Top-left page coordinates -> PDF user space (page already has rotation moved into content)."""
    box = page.mediabox
    return float(box.left) + x, float(box.top) - y


def _overlay(page, marks: list[Mark]):
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    box = page.mediabox
    c = canvas.Canvas(buf, pagesize=(float(box.width), float(box.height)))
    c.translate(-float(box.left), -float(box.bottom))
    for m in marks:
        x, y, w, h = m.rect
        px, py = _to_pdf(page, x, y + h)            # bottom-left corner in PDF space
        if m.kind == "whiteout":
            c.setFillColorRGB(*_rgb(m.colour or "#ffffff"))
            c.setStrokeColorRGB(*_rgb(m.colour or "#ffffff"))
            c.rect(px, py, w, h, stroke=0, fill=1)
            if m.text:
                _draw_text(c, m, px, py, w, h)
        elif m.kind == "text":
            _draw_text(c, m, px, py, w, h)
        elif m.kind == "image" and m.image:
            c.drawImage(ImageReader(io.BytesIO(m.image)), px, py, w, h, mask="auto", preserveAspectRatio=True,
                        anchor="c")
        elif m.kind == "ink":
            c.setStrokeColorRGB(*_rgb(m.colour))
            c.setLineWidth(max(0.5, m.size))
            c.setLineCap(1)
            c.setLineJoin(1)
            for stroke in m.points:
                if len(stroke) < 2:
                    continue
                path = c.beginPath()
                sx, sy = _to_pdf(page, *stroke[0])
                path.moveTo(sx, sy)
                for pt in stroke[1:]:
                    path.lineTo(*_to_pdf(page, *pt))
                c.drawPath(path, stroke=1, fill=0)
    c.save()
    return PdfReader(io.BytesIO(buf.getvalue())).pages[0]


def _draw_text(c, m: Mark, px: float, py: float, w: float, h: float) -> None:
    font = FONTS.get(m.font, "Helvetica")
    c.setFillColorRGB(*_rgb(m.colour if m.kind == "text" else "#000000"))
    c.setFont(font, m.size)
    lines = wrap(m.text, font, m.size, w)
    top = py + h - m.size
    for i, line in enumerate(lines):
        yy = top - i * m.size * 1.2
        if yy < py - m.size * 0.2 and i:
            break
        c.drawString(px + 1, yy, line)


def wrap(text: str, font: str, size: float, width: float) -> list[str]:
    from reportlab.pdfbase.pdfmetrics import stringWidth
    out: list[str] = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            trial = f"{line} {word}" if line else word
            if stringWidth(trial, font, size) <= width - 2 or not line:
                line = trial
            else:
                out.append(line)
                line = word
        out.append(line)
    return out


def _annot(page, m: Mark):
    x, y, w, h = m.rect
    x1, y1 = _to_pdf(page, x, y + h)
    x2, y2 = _to_pdf(page, x + w, y)
    rect = (x1, y1, x2, y2)
    if m.kind == "highlight":
        quad = ArrayObject([FloatObject(v) for v in (x1, y2, x2, y2, x1, y1, x2, y1)])
        a = Highlight(rect=rect, quad_points=quad, highlight_color=m.colour.lstrip("#"))
    else:  # sticky note shown as a small box of text the reader can open
        a = Text(rect=(x1, y2 - 24, x1 + 24, y2), text=m.text, open=False)
        a[NameObject("/C")] = ArrayObject([FloatObject(v) for v in _rgb(m.colour)])
    a[NameObject("/T")] = TextStringObject("Future PDF")
    return a


def apply_marks(path: str | Path, marks: list[Mark], out: str | Path, password: str = "") -> Path:
    """Write a copy of the PDF with the marks added: highlights and notes become real PDF
    annotations (other apps can edit them); text, whiteout, pictures and ink are drawn into the page."""
    deep = [m for m in marks if m.kind in ("redact", "edit")]
    if deep:
        tmp = Path(tempfile.mkdtemp(prefix="future-pdf-")) / "redacted.pdf"
        try:
            _apply_deep(path, deep, tmp, password)
            rest = [m for m in marks if m not in deep]
            if not rest:
                return _write(_writer_from(open_pdf(tmp)), out)
            return apply_marks(tmp, rest, out)
        finally:
            shutil.rmtree(tmp.parent, ignore_errors=True)
    r = open_pdf(path, password)
    w = _writer_from(r)
    by_page: dict[int, list[Mark]] = {}
    for m in marks:
        if not 0 <= m.page < len(w.pages):
            raise PdfError(f"Page {m.page + 1} does not exist.")
        by_page.setdefault(m.page, []).append(m)
    for i, ms in by_page.items():
        page = w.pages[i]
        if (page.get("/Rotate", 0) or 0) % 360:
            page.transfer_rotation_to_content()
        drawn = [m for m in ms if m.kind in ("text", "whiteout", "image", "ink")]
        if drawn:
            page.merge_page(_overlay(page, drawn))
        for m in ms:
            if m.kind in ("highlight", "note"):
                w.add_annotation(i, _annot(page, m))
    return _write(w, out)


# ---- true redaction and editing the page's own text (PyMuPDF) -----------------------------
def _need_mupdf() -> None:
    if pymupdf is None:
        raise PdfError("Redaction and text editing need PyMuPDF (python package 'pymupdf').")


def _fz_open(path, password: str = ""):
    _need_mupdf()
    try:
        doc = pymupdf.open(str(path))
    except Exception as e:
        raise PdfError(f"This file could not be opened as a PDF ({e}).") from e
    if doc.needs_pass and not doc.authenticate(password):
        raise PdfError("This PDF is locked with a password.")
    return doc


def _unrotated(page, rect) -> "pymupdf.Rect":
    """(x, y, w, h) as shown -> PyMuPDF's unrotated page coordinates."""
    x, y, w, h = rect
    r = pymupdf.Rect(x, y, x + w, y + h) * page.derotation_matrix
    r.normalize()
    return r


def _shown(page, r) -> tuple[float, float, float, float]:
    r = pymupdf.Rect(r) * page.rotation_matrix
    r.normalize()
    return (r.x0, r.y0, r.width, r.height)


def _family(flags: int, font: str) -> str:
    name = font.lower()
    if flags & 8 or "mono" in name or "courier" in name:
        return "Mono"
    if flags & 4 or any(k in name for k in ("times", "serif", "roman", "georgia", "garamond", "cambria")):
        return "Serif"
    return "Sans"


def text_at(path: str | Path, page: int, x: float, y: float, password: str = "") -> dict | None:
    """The line of text under a point (as shown), or None: text, rect, size, colour, font, bold, italic."""
    doc = _fz_open(path, password)
    try:
        pg = doc[page]
        pt = pymupdf.Point(x, y) * pg.derotation_matrix
        best = None
        for block in pg.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                bb = pymupdf.Rect(line["bbox"])
                if bb.contains(pt) or (pymupdf.Rect(bb.x0 - 2, bb.y0 - 2, bb.x1 + 2, bb.y1 + 2)).contains(pt):
                    spans = [sp for sp in line["spans"] if sp["text"].strip()]
                    if spans:
                        best = (line, spans)
                        break
            if best:
                break
        if not best:
            return None
        line, spans = best
        sp = max(spans, key=lambda s: len(s["text"]))
        name = sp["font"].lower()
        return {"text": "".join(s["text"] for s in line["spans"]).strip(), "rect": _shown(pg, line["bbox"]),
                "size": round(sp["size"], 1), "colour": "#%06x" % sp["color"], "font": _family(sp["flags"], sp["font"]),
                "bold": bool(sp["flags"] & 16) or "bold" in name, "italic": bool(sp["flags"] & 2) or "italic" in name
                or "oblique" in name}
    finally:
        doc.close()


def _apply_deep(path, marks: list[Mark], out, password: str = "") -> None:
    doc = _fz_open(path, password)
    try:
        by_page: dict[int, list[Mark]] = {}
        for m in marks:
            if not 0 <= m.page < doc.page_count:
                raise PdfError(f"Page {m.page + 1} does not exist.")
            by_page.setdefault(m.page, []).append(m)
        for i, ms in by_page.items():
            pg = doc[i]
            for m in ms:
                r = _unrotated(pg, m.rect)
                if m.kind == "edit":    # a hair larger so no slivers of old letters remain
                    r = pymupdf.Rect(r.x0 - 0.5, r.y0 - 0.5, r.x1 + 0.5, r.y1 + 0.5)
                fill = _rgb(m.colour) if m.kind == "redact" and m.colour else (1, 1, 1)
                pg.add_redact_annot(r, fill=fill)
            pg.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=0)
            for m in ms:
                if m.text.strip():
                    _write_text(pg, m)
        doc.save(str(out), garbage=4, deflate=True)
    except PdfError:
        raise
    except Exception as e:
        raise PdfError(f"Could not change the page ({e}).") from e
    finally:
        doc.close()


def _write_text(pg, m: Mark) -> None:
    fam = BASE14.get(m.font, BASE14["Sans"])
    fontname = fam[(1 if m.bold else 0) + (2 if m.italic else 0)]
    if m.kind == "edit":
        colour = _rgb(m.colour)
    else:   # words written on a redaction box: black on a light box, white on a dark one
        colour = (0, 0, 0) if sum(_rgb(m.colour or "#000000")) > 1.5 else (1, 1, 1)
    r = _unrotated(pg, m.rect)
    size = m.size
    for _ in range(12):
        if m.kind == "edit":   # same direction as the old line; longer text may run on to the right margin
            box = pymupdf.Rect(r.x0, r.y0 - size * 0.1, max(r.x1, pg.mediabox.width - 18),
                               r.y0 + max(r.height, size * 1.25) + size * 0.4)
            rotate = 0
        else:                  # words on a redaction box read the way the page is shown
            box, rotate = r, pg.rotation
        if pg.insert_textbox(box, m.text, fontsize=size, fontname=fontname, color=colour, rotate=rotate) >= 0:
            return
        size *= 0.92
    raise PdfError("The new text does not fit there. Make it shorter or the box bigger.")


def redaction_check(path: str | Path, mark: Mark, password: str = "") -> str:
    """Text still inside a redacted area (should be empty)."""
    doc = _fz_open(path, password)
    try:
        pg = doc[mark.page]
        return pg.get_text("text", clip=_unrotated(pg, mark.rect)).strip()
    finally:
        doc.close()


# ---- scanned pages: OCR ----------------------------------------------------------------------
def pages_without_text(path: str | Path, password: str = "") -> list[int]:
    return [i for i, t in enumerate(page_texts(path, password)) if len(t.strip()) < 3]


def ocr_languages() -> list[str]:
    try:
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [ln.strip() for ln in out.splitlines()[1:] if ln.strip() and ln.strip() != "osd"]


def ocr(path: str | Path, out: str | Path, language: str = "eng", password: str = "") -> Path:
    """Add an invisible text layer to scanned pages, so they can be searched, copied and edited."""
    src = Path(path)
    work = Path(tempfile.mkdtemp(prefix="future-ocr-"))
    try:
        if password:
            src = unlock(path, password, work / "plain.pdf")
        if shutil.which("ocrmypdf"):
            res = subprocess.run(["ocrmypdf", "--skip-text", "--rotate-pages", "--deskew", "-l", language,
                                  "--output-type", "pdf", "--optimize", "1", "-q", str(src), str(work / "o.pdf")],
                                 capture_output=True, text=True)
            if res.returncode == 0:
                return _write(_writer_from(open_pdf(work / "o.pdf")), out)
            # anything else (broken install, odd file): fall back to PyMuPDF + Tesseract below
        _need_mupdf()
        if not shutil.which("tesseract"):
            raise PdfError("Reading scanned text needs Tesseract (package tesseract-ocr).")
        doc = pymupdf.open(str(src))
        new = pymupdf.open()
        try:
            for i, pg in enumerate(doc):
                if len(pg.get_text().strip()) >= 3:
                    new.insert_pdf(doc, from_page=i, to_page=i)
                    continue
                pix = pg.get_pixmap(dpi=300)
                tess = _tessdata()
                one = pymupdf.open("pdf", pix.pdfocr_tobytes(language=language, **({"tessdata": tess} if tess else {})))
                new.insert_pdf(one)
                one.close()
            new.save(str(work / "o.pdf"), garbage=3, deflate=True)
        finally:
            doc.close()
            new.close()
        return _write(_writer_from(open_pdf(work / "o.pdf")), out)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _tessdata() -> str:
    for d in ("/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tesseract-ocr/4.00/tessdata", "/usr/share/tessdata"):
        if Path(d).is_dir():
            return d
    return ""


# ---- forms ---------------------------------------------------------------------------------
@dataclass
class FormField:
    name: str
    kind: str          # text | check | choice | radio | other
    value: str
    options: list = field(default_factory=list)


def form_fields(path: str | Path, password: str = "") -> list[FormField]:
    r = open_pdf(path, password)
    out = []
    for name, f in (r.get_fields() or {}).items():
        ft = f.get("/FT")
        kind = {"/Tx": "text", "/Btn": "check", "/Ch": "choice"}.get(ft, "other")
        if ft == "/Btn" and f.get("/_States_") and len([s for s in f["/_States_"] if s != "/Off"]) > 1:
            kind = "radio"
        value = f.get("/V", "")
        opts = [str(o[0] if isinstance(o, list) else o) for o in (f.get("/Opt") or [])]
        if kind in ("check", "radio"):
            opts = [str(s).lstrip("/") for s in (f.get("/_States_") or []) if s != "/Off"]
        out.append(FormField(name, kind, str(value).lstrip("/") if value is not None else "", opts))
    return out


def fill_form(path: str | Path, values: dict[str, str], out: str | Path, flatten: bool = False,
              password: str = "") -> Path:
    r = open_pdf(path, password)
    w = _writer_from(r)
    fields = r.get_fields() or {}
    vals = {}
    for k, v in values.items():
        f = fields.get(k)
        if f is not None and f.get("/FT") == "/Btn":
            vals[k] = NameObject("/" + v) if v and v != "Off" else NameObject("/Off")
        else:
            vals[k] = v
    for page in w.pages:
        if "/Annots" in page:
            w.update_page_form_field_values(page, vals, auto_regenerate=False, flatten=flatten)
    if not flatten:
        w.set_need_appearances_writer(True)
    else:
        if "/AcroForm" in w._root_object:
            del w._root_object["/AcroForm"]
        for page in w.pages:
            if "/Annots" in page:
                page[NameObject("/Annots")] = ArrayObject(
                    [a for a in page["/Annots"] if a.get_object().get("/Subtype") != "/Widget"])
    return _write(w, out)


# ---- security and size ---------------------------------------------------------------------
def protect(path: str | Path, out: str | Path, user_password: str, owner_password: str = "",
            allow_print: bool = True, allow_copy: bool = False, password: str = "") -> Path:
    if len(user_password) < 4:
        raise PdfError("Use a password of at least 4 characters.")
    r = open_pdf(path, password)
    w = _writer_from(r)
    perms = 0xFFFFF0C0   # base bits required by the spec
    if allow_print:
        perms |= 0x4 | 0x800
    if allow_copy:
        perms |= 0x10 | 0x200
    perms |= 0x8 | 0x20 | 0x100 | 0x400   # modify, annotate, fill forms, assemble
    w.encrypt(user_password, owner_password or user_password, permissions_flag=perms, algorithm="AES-256")
    return _write(w, out)


def unlock(path: str | Path, password: str, out: str | Path) -> Path:
    r = open_pdf(path, password)
    w = _writer_from(r)
    return _write(w, out)


def compress(path: str | Path, out: str | Path, image_quality: int = 70, password: str = "") -> Path:
    """Smaller file: compress page streams, merge identical objects, recompress big photos as JPEG."""
    r = open_pdf(path, password)
    w = _writer_from(r)
    for page in w.pages:
        try:
            page.compress_content_streams()
        except Exception:
            pass
        try:
            for img in page.images:
                if img.image is not None and img.image.width * img.image.height > 250_000:
                    img.replace(img.image.convert("RGB") if img.image.mode not in ("RGB", "L") else img.image,
                                quality=image_quality)
        except Exception:
            pass
    try:
        w.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    except TypeError:   # pypdf 5
        w.compress_identical_objects(remove_identicals=True, remove_orphans=True)
    return _write(w, out)


def set_info(path: str | Path, out: str | Path, title: str = "", author: str = "", password: str = "") -> Path:
    r = open_pdf(path, password)
    w = _writer_from(r)
    meta = {}
    if title:
        meta["/Title"] = title
    if author:
        meta["/Author"] = author
    meta["/Producer"] = "Future PDF (Future OS)"
    w.add_metadata(meta)
    return _write(w, out)


def images_to_pdf(images: list[str | Path], out: str | Path) -> Path:
    """Pictures (scans, photos) to one PDF, one picture per page."""
    from PIL import Image
    if not images:
        raise PdfError("Choose at least one picture.")
    pics = []
    for p in images:
        im = Image.open(p)
        pics.append(im.convert("RGB"))
    out = Path(out)
    pics[0].save(out, "PDF", save_all=True, append_images=pics[1:], resolution=150)
    return out


__all__ = ["PdfError", "Info", "Mark", "FormField", "open_pdf", "needs_password", "info", "shown_size",
           "page_texts", "search", "parse_ranges", "merge", "extract", "split", "arrange", "apply_marks",
           "form_fields", "fill_form", "protect", "unlock", "compress", "set_info", "images_to_pdf", "wrap",
           "text_at", "redaction_check", "pages_without_text", "ocr_languages", "ocr"]
