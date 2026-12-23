import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from reportlab.pdfgen import canvas  # noqa: E402

from future_studio import pdfcore as P  # noqa: E402


def make(path, n, label, size=(595, 842)):
    c = canvas.Canvas(str(path), pagesize=size)
    for i in range(n):
        c.setFont("Helvetica", 24)
        c.drawString(72, size[1] - 82, f"{label} page {i + 1}")
        c.showPage()
    c.save()
    return path


def test_merge_arrange_split_search(tmp_path):
    a, b = make(tmp_path / "a.pdf", 3, "Alpha"), make(tmp_path / "b.pdf", 2, "Bravo")
    m = P.merge([a, b], tmp_path / "m.pdf")
    assert P.info(m).pages == 5
    assert P.search(m, "bravo PAGE 2")[0][0] == 4
    assert P.parse_ranges("1-2, 4, 5-", 5) == [0, 1, 3, 4]
    with pytest.raises(P.PdfError):
        P.parse_ranges("7", 5)
    r = P.arrange(m, [4, 0], tmp_path / "r.pdf", {0: 90})
    inf = P.info(r)
    assert inf.pages == 2 and inf.sizes == [(595, 842), (842, 595)]
    assert P.page_texts(r)[0].startswith("Bravo page 2")
    assert len(P.split(m, tmp_path / "parts", 2)) == 3


def test_marks_on_plain_and_rotated_pages(tmp_path):
    src = P.arrange(make(tmp_path / "a.pdf", 2, "Alpha"), [0, 1], tmp_path / "r.pdf", {1: 90})
    from PIL import Image
    import io
    png = io.BytesIO()
    Image.new("RGBA", (60, 20), (30, 60, 140, 255)).save(png, "PNG")
    marks = [P.Mark("highlight", 0, (70, 60, 200, 30)), P.Mark("note", 0, (400, 100, 22, 22), "Check"),
             P.Mark("text", 1, (72, 100, 300, 60), "Hello from Future PDF", "#c00000", 14),
             P.Mark("whiteout", 0, (60, 300, 200, 40), "Replaced"), P.Mark("image", 0, (300, 600, 120, 40), image=png.getvalue()),
             P.Mark("ink", 0, (0, 0, 0, 0), colour="#1e3a8a", size=2, points=[[(100, 700), (150, 720)]])]
    out = P.apply_marks(src, marks, tmp_path / "marked.pdf")
    texts = P.page_texts(out)
    assert "Replaced" in texts[0] and "Hello from Future PDF" in texts[1]
    r = P.open_pdf(out)
    kinds = [a.get_object()["/Subtype"] for a in r.pages[0]["/Annots"]]
    assert kinds == ["/Highlight", "/Text"]
    # text on the rotated page lands in the top-left area as shown
    from pypdf import PdfReader
    page = PdfReader(out).pages[1]
    found = []
    page.extract_text(visitor_text=lambda t, cm, tm, fd, fs: found.append((t, tm[4], tm[5])) if "Hello" in t else None)
    assert found
    with pytest.raises(P.PdfError):
        P.apply_marks(src, [P.Mark("text", 9, (0, 0, 10, 10), "x")], tmp_path / "bad.pdf")


def test_forms_fill_and_flatten(tmp_path):
    path = tmp_path / "form.pdf"
    c = canvas.Canvas(str(path), pagesize=(595, 842))
    c.drawString(72, 760, "Name:")
    f = c.acroForm
    f.textfield(name="name", x=130, y=750, width=200, height=20)
    f.checkbox(name="agree", x=130, y=715, size=16)
    f.choice(name="colour", x=130, y=680, width=120, height=20, options=["Red", "Green", "Blue"], value="Red")
    c.save()
    kinds = {x.name: x.kind for x in P.form_fields(path)}
    assert kinds == {"name": "text", "agree": "check", "colour": "choice"}
    filled = P.fill_form(path, {"name": "John", "agree": "Yes", "colour": "Blue"}, tmp_path / "filled.pdf")
    vals = {k: v.get("/V") for k, v in P.open_pdf(filled).get_fields().items()}
    assert vals == {"name": "John", "agree": "/Yes", "colour": "Blue"}
    flat = P.fill_form(path, {"name": "John"}, tmp_path / "flat.pdf", flatten=True)
    assert not P.open_pdf(flat).get_fields() and "John" in P.page_texts(flat)[0]


def test_password_compress_pictures(tmp_path):
    src = make(tmp_path / "a.pdf", 2, "Alpha")
    lock = P.protect(src, tmp_path / "lock.pdf", "secret1")
    assert P.needs_password(lock)
    with pytest.raises(P.PdfError):
        P.open_pdf(lock)
    with pytest.raises(P.PdfError):
        P.open_pdf(lock, "wrong")
    assert not P.needs_password(P.unlock(lock, "secret1", tmp_path / "un.pdf"))
    with pytest.raises(P.PdfError):
        P.protect(src, tmp_path / "x.pdf", "abc")
    assert P.compress(src, tmp_path / "c.pdf").stat().st_size <= src.stat().st_size
    from PIL import Image
    Image.new("RGB", (400, 300), "red").save(tmp_path / "p.jpg")
    assert P.info(P.images_to_pdf([tmp_path / "p.jpg"] * 2, tmp_path / "img.pdf")).pages == 2
    with pytest.raises(P.PdfError):
        P.open_pdf(tmp_path / "p.jpg")


def test_window_marks_pages_save_undo(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    from future_studio import pdf
    app = QApplication.instance() or QApplication([])
    src = make(tmp_path / "doc.pdf", 3, "Alpha")
    w = pdf.PdfWindow(str(src))
    assert w.doc.pageCount() == 3 and len(w.view.pages) == 3 and w.thumbs.count() == 3
    w.add_mark(P.Mark("highlight", 0, (70, 60, 200, 30)))
    w.add_mark(P.Mark("text", 1, (72, 100, 300, 60), "Typed on page two", "#000000", 14))
    item = w.marks[1]
    item.setPos(item.pos().x() + 10, item.pos().y() + 20)
    assert item.current().rect[:2] == (82, 120)
    w.thumbs.item(2).setSelected(True)
    w.rotate(90)                                  # commits marks, then rotates page 3
    assert w.marks == [] and w.doc.pagePointSize(2).width() == 842
    assert "Typed on page two" in P.page_texts(w.work)[1]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    w.thumbs.clearSelection()
    w.thumbs.item(0).setSelected(True)
    w.delete_pages()
    assert w.doc.pageCount() == 2
    w.undo()
    assert w.doc.pageCount() == 3
    w.find_box.setText("alpha page 3")
    w.find()
    assert w.results.item(0).data(256) == 2
    assert w.save()
    assert not w.modified and P.info(src).pages == 3 and P.info(src).sizes[2] == (842, 595)
    w.close()
    app.processEvents()


def test_redaction_really_removes_text(tmp_path):
    src = make(tmp_path / "a.pdf", 2, "Secret")
    secret = P.text_at(src, 0, 100, 70)
    assert secret and secret["text"] == "Secret page 1" and secret["size"] == 24
    red = P.Mark("redact", 0, secret["rect"], "REDACTED", "#000000", 10)
    out = P.apply_marks(src, [red, P.Mark("highlight", 1, (70, 60, 100, 20))], tmp_path / "red.pdf")
    texts = P.page_texts(out)
    assert "Secret page 1" not in texts[0] and "REDACTED" in texts[0]
    assert P.redaction_check(out, red) == "REDACTED"
    assert "Secret page 2" in texts[1] and P.open_pdf(out).pages[1]["/Annots"]


def test_edit_existing_text_on_plain_and_turned_pages(tmp_path):
    src = P.arrange(make(tmp_path / "a.pdf", 2, "Alpha"), [0, 1], tmp_path / "r.pdf", {1: 90})
    line = P.text_at(src, 0, 100, 70)
    turned = P.text_at(src, 1, 842 - 70, 100)
    assert turned and turned["text"] == "Alpha page 2"
    marks = [P.Mark("edit", 0, line["rect"], "Bravo page one", line["colour"], line["size"], line["font"], bold=True),
             P.Mark("edit", 1, turned["rect"], "Turned and edited", turned["colour"], turned["size"], turned["font"])]
    out = P.apply_marks(src, marks, tmp_path / "e.pdf")
    t = P.page_texts(out)
    assert "Bravo page one" in t[0] and "Alpha page 1" not in t[0]
    assert "Turned and edited" in t[1] and "Alpha page 2" not in t[1]
    assert P.text_at(out, 0, 100, 70)["bold"]


@pytest.mark.skipif(not __import__("shutil").which("tesseract"), reason="needs tesseract")
def test_ocr_makes_scans_searchable(tmp_path):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 56)
    except OSError:
        font = ImageFont.load_default(56)
    d.text((120, 200), "Scanned invoice number 4821", fill="black", font=font)
    img.save(tmp_path / "scan.png")
    scan = P.images_to_pdf([tmp_path / "scan.png"], tmp_path / "scan.pdf")
    assert P.pages_without_text(scan) == [0]
    out = P.ocr(scan, tmp_path / "ocr.pdf", "eng")
    assert P.info(out).sizes == P.info(scan).sizes
    assert P.pages_without_text(out) == []
    assert P.search(out, "invoice number")


def test_window_redact_edit_print(tmp_path, monkeypatch):
    from PySide6.QtPrintSupport import QPrinter
    from PySide6.QtWidgets import QApplication
    from future_studio import pdf
    app = QApplication.instance() or QApplication([])
    src = make(tmp_path / "doc.pdf", 2, "Alpha")
    w = pdf.PdfWindow(str(src))
    line = P.text_at(w.work, 0, 100, 70)
    w.add_mark(P.Mark("redact", 0, line["rect"], "", "#000000", 10))
    w.add_mark(P.Mark("edit", 1, P.text_at(w.work, 1, 100, 70)["rect"], "Edited", "#000000", 24, "Sans"))
    assert w.write_to(tmp_path / "out.pdf")
    t = P.page_texts(tmp_path / "out.pdf")
    assert "Alpha page 1" not in t[0] and "Edited" in t[1]
    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    printer.setOutputFileName(str(tmp_path / "printed.pdf"))
    assert w.print_to(printer) == 2 and P.info(tmp_path / "printed.pdf").pages == 2
    w.modified = False
    w.close()
    app.processEvents()
