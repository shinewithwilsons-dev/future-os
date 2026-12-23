"""Mail merge: «Field» placeholders filled from a CSV (or spreadsheet saved as CSV)."""
from __future__ import annotations

import csv
import re
from pathlib import Path

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QTextBlockFormat, QTextCursor, QTextDocument, QTextDocumentFragment, QTextFormat

FIELD = re.compile(r"«([^«»\n]{1,60})»")
QFIELD = QRegularExpression("«[^«»\\n]{1,60}»")


def read_csv(path: str | Path) -> tuple[list[str], list[dict[str, str]]]:
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(text.splitlines(), dialect=dialect)
    rows = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in reader]
    headers = [h.strip() for h in (reader.fieldnames or []) if h]
    return headers, rows


def fields_in(doc: QTextDocument) -> list[str]:
    return sorted(set(FIELD.findall(doc.toPlainText())))


def fill(template: QTextDocument, row: dict[str, str]) -> QTextDocument:
    d = template.clone()
    c = QTextCursor(d)
    while True:
        c = d.find(QFIELD, c)
        if c.isNull():
            break
        name = FIELD.fullmatch(c.selectedText()).group(1)
        c.insertText(row.get(name, ""))       # keeps the field's own formatting
    return d


def merge(template: QTextDocument, rows: list[dict[str, str]]) -> QTextDocument:
    """One copy of the document per row, each starting on a new page."""
    out = template.clone()
    out.clear()
    c = QTextCursor(out)
    for i, row in enumerate(rows):
        if i:
            bf = QTextBlockFormat()
            bf.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
            c.insertBlock(bf)
        c.insertFragment(QTextDocumentFragment(fill(template, row)))
    return out
