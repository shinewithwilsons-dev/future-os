"""Track changes: insertions are underlined in blue, deletions are struck
through in red until someone accepts or rejects them."""
from __future__ import annotations

from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor, QTextDocument, QTextFormat

INS = QTextFormat.UserProperty + 10
DEL = QTextFormat.UserProperty + 11
OLD_COLOUR = QTextFormat.UserProperty + 12
AUTHOR = QTextFormat.UserProperty + 13
INS_COLOUR = QColor("#1565c0")
DEL_COLOUR = QColor("#c62828")


def ins_format(base: QTextCharFormat, author: str) -> QTextCharFormat:
    f = QTextCharFormat(base)
    own = ""                                  # the text's real colour, if it has one
    if base.boolProperty(DEL):                # typing next to struck-through text
        own = base.stringProperty(OLD_COLOUR)
        f.setFontStrikeOut(False)
    elif base.hasProperty(QTextFormat.ForegroundBrush):
        own = base.foreground().color().name()
    for p in (DEL, OLD_COLOUR):
        f.clearProperty(p)
    f.setProperty(INS, True)
    f.setProperty(AUTHOR, author)
    f.setFontUnderline(True)
    f.setUnderlineColor(INS_COLOUR)
    f.setForeground(INS_COLOUR)               # shown in blue until accepted
    f.setProperty(OLD_COLOUR, own)            # real colour comes back on accept
    return f


def _fragments(doc: QTextDocument):
    b = doc.begin()
    while b.isValid():
        it = b.begin()
        while not it.atEnd():
            yield it.fragment()
            it += 1
        b = b.next()


def mark_deleted(cursor: QTextCursor, author: str) -> int:
    """Strike through the selection instead of deleting it. Text the same
    session inserted (still tracked) is removed for real. Returns the
    position the caret should go to."""
    doc = cursor.document()
    start, end = cursor.selectionStart(), cursor.selectionEnd()
    edit = QTextCursor(doc)
    edit.beginEditBlock()
    # Walk fragments overlapping the range, from the end so positions stay valid.
    frags = [(max(f.position(), start), min(f.position() + f.length(), end), f.charFormat())
             for f in _fragments(doc) if f.position() < end and f.position() + f.length() > start]
    removed = 0
    for a, z, fmt in reversed(frags):
        c = QTextCursor(doc)
        c.setPosition(a)
        c.setPosition(z, QTextCursor.KeepAnchor)
        if fmt.boolProperty(INS):
            c.removeSelectedText()
            removed += z - a
        elif not fmt.boolProperty(DEL):
            f = QTextCharFormat()
            f.setProperty(DEL, True)
            f.setProperty(AUTHOR, author)
            f.setProperty(OLD_COLOUR, fmt.foreground().color().name() if fmt.hasProperty(QTextFormat.ForegroundBrush) else "")
            f.setFontStrikeOut(True)
            f.setForeground(DEL_COLOUR)
            c.mergeCharFormat(f)
    edit.endEditBlock()
    return start


def _resolve(doc: QTextDocument, keep_ins: bool) -> int:
    """keep_ins=True: accept all. False: reject all."""
    edit = QTextCursor(doc)
    edit.beginEditBlock()
    frags = [(f.position(), f.position() + f.length(), f.charFormat()) for f in _fragments(doc)
             if f.charFormat().boolProperty(INS) or f.charFormat().boolProperty(DEL)]
    for a, z, fmt in reversed(frags):
        c = QTextCursor(doc)
        c.setPosition(a)
        c.setPosition(z, QTextCursor.KeepAnchor)
        is_ins = fmt.boolProperty(INS)
        if is_ins != keep_ins:       # rejected insertion or accepted deletion
            c.removeSelectedText()
            continue
        f = QTextCharFormat(fmt)
        old = f.stringProperty(OLD_COLOUR)
        for p in (INS, DEL, OLD_COLOUR, AUTHOR):
            f.clearProperty(p)
        if is_ins:
            f.setFontUnderline(False)
            f.clearProperty(QTextFormat.TextUnderlineColor)
        else:
            f.setFontStrikeOut(False)
        if fmt.hasProperty(OLD_COLOUR):
            if old:
                f.setForeground(QColor(old))
            else:
                f.clearForeground()
        c.setCharFormat(f)
    edit.endEditBlock()
    return len(frags)


def accept_all(doc: QTextDocument) -> int:
    return _resolve(doc, True)


def reject_all(doc: QTextDocument) -> int:
    return _resolve(doc, False)


def export_marks(doc: QTextDocument) -> list[dict]:
    """Tracked ranges for saving (HTML cannot hold custom properties)."""
    out = []
    for f in _fragments(doc):
        fmt = f.charFormat()
        for kind, prop in (("ins", INS), ("del", DEL)):
            if fmt.boolProperty(prop):
                out.append({"kind": kind, "start": f.position(), "end": f.position() + f.length(),
                            "author": fmt.stringProperty(AUTHOR),
                            "old": fmt.stringProperty(OLD_COLOUR) if fmt.hasProperty(OLD_COLOUR) else None})
    return out


def import_marks(doc: QTextDocument, marks: list[dict]) -> None:
    n = doc.characterCount()
    for m in marks:
        a, z = int(m.get("start", 0)), int(m.get("end", 0))
        if not 0 <= a < z <= n:
            continue
        c = QTextCursor(doc)
        c.setPosition(a)
        c.setPosition(z, QTextCursor.KeepAnchor)
        f = QTextCharFormat()
        f.setProperty(INS if m.get("kind") == "ins" else DEL, True)
        f.setProperty(AUTHOR, m.get("author") or "")
        if m.get("old") is not None:
            f.setProperty(OLD_COLOUR, m["old"])
        c.mergeCharFormat(f)


def count(doc: QTextDocument) -> int:
    return sum(1 for f in _fragments(doc) if f.charFormat().boolProperty(INS) or f.charFormat().boolProperty(DEL))
