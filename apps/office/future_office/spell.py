"""Spell checking for Future Write (Enchant/Hunspell, British English first)."""
from __future__ import annotations

import os
import re
from pathlib import Path

from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCharFormat

WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)


def personal_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "future-office" / "words.txt"


class Checker:
    """Wraps an Enchant dictionary plus the user's own word list."""

    def __init__(self, lang: str | None = None, backend=None) -> None:
        self.extra: set[str] = set()
        self.ignored: set[str] = set()
        self.lang = ""
        self.dict = backend
        if self.dict is None:
            try:
                import enchant
                for cand in [lang] if lang else ["en_GB", "en_US", "en"]:
                    if cand and enchant.dict_exists(cand):
                        self.dict = enchant.Dict(cand)
                        self.lang = cand
                        break
            except Exception:       # library or dictionaries missing
                self.dict = None
        p = personal_path()
        if p.exists():
            self.extra = {w.strip() for w in p.read_text(encoding="utf-8").splitlines() if w.strip()}

    @property
    def available(self) -> bool:
        return self.dict is not None

    def ok(self, word: str) -> bool:
        if not self.available or len(word) < 2 or word in self.extra or word in self.ignored:
            return True
        if word.isupper():          # acronyms
            return True
        w = word.replace("’", "'")
        return bool(self.dict.check(w))

    def suggest(self, word: str, n: int = 6) -> list[str]:
        return list(self.dict.suggest(word.replace("’", "'")))[:n] if self.available else []

    def add(self, word: str) -> None:
        self.extra.add(word)
        p = personal_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(word + "\n")

    def ignore(self, word: str) -> None:
        self.ignored.add(word)

    def misspelled(self, text: str) -> list[tuple[int, int, str]]:
        return [(m.start(), m.end() - m.start(), m.group()) for m in WORD.finditer(text) if not self.ok(m.group())]


class SpellHighlighter(QSyntaxHighlighter):
    """Red wavy underline under unknown words. Display only: never saved."""

    def __init__(self, doc, checker: Checker) -> None:
        super().__init__(doc)
        self.checker = checker
        self.enabled = checker.available
        self.fmt = QTextCharFormat()
        self.fmt.setUnderlineStyle(QTextCharFormat.SpellCheckUnderline)
        self.fmt.setUnderlineColor(QColor("#e01b24"))

    def set_enabled(self, on: bool) -> None:
        self.enabled = on and self.checker.available
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        if not self.enabled:
            return
        for start, length, _w in self.checker.misspelled(text):
            self.setFormat(start, length, self.fmt)
