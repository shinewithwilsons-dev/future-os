"""Future Office hub: one window that opens every Future Office app."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton,
                               QVBoxLayout, QWidget)

ACCENT = "#f26b3a"

# key, name, letter, colour, description, own command, interim fallback (LibreOffice)
APPS = [
    ("write", "Future Write", "W", "#2f5496", "Documents, letters and reports",
     [sys.executable, "-m", "future_office.writer"], None),
    ("sheets", "Future Sheets", "S", "#2e7d32", "Spreadsheets, formulas and charts",
     [sys.executable, "-m", "future_office.sheets"], None),
    ("slides", "Future Slides", "P", "#e65a2a", "Presentations, themes and slide shows",
     [sys.executable, "-m", "future_office.slides"], None),
    ("draw", "Future Draw", "D", "#7b1fa2", "Diagrams, flyers and posters",
     [sys.executable, "-m", "future_office.draw"], None),
    ("notes", "Future Notes", "N", "#c2185b", "Notebooks, to-do lists and ideas",
     [sys.executable, "-m", "future_office.notes"], None),
    ("mail", "Future Mail", "M", "#00897b", "Email for every account, with scam warnings",
     [sys.executable, "-m", "future_office.mail"], None),
    ("calendar", "Future Calendar", "C", "#1e88e5", "Appointments, reminders and holidays",
     [sys.executable, "-m", "future_office.planner"], None),
    ("archive", "Future Archive", "Z", "#5d4037", "Zip and unzip files",
     ["future-archive-gui"], None),
]


def launch(cmd: list[str], *files: str) -> bool:
    if cmd[0] != sys.executable and not shutil.which(cmd[0]):
        return False
    subprocess.Popen(cmd + list(files), start_new_session=True)
    return True


class Tile(QPushButton):
    def __init__(self, name: str, letter: str, colour: str, desc: str, ready: bool, c: dict) -> None:
        super().__init__()
        self.setFixedSize(200, 150)
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        badge = QLabel(letter)
        badge.setFixedSize(52, 52)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(f"background:{colour}; color:white; font-size:26px; font-weight:bold; border-radius:10px;")
        title = QLabel(name)
        title.setStyleSheet(f"font-size:15px; font-weight:bold; color:{c['ink']};")
        sub = QLabel(desc if ready else desc + "\nopens LibreOffice for now")
        sub.setWordWrap(True)
        sub.setStyleSheet(f"color:{c['muted']}; font-size:11px;")
        for w in (badge, title, sub):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
            lay.addWidget(w)
        self.setStyleSheet(f"QPushButton {{ background:{c['surface']}; border:1px solid {c['line']}; border-radius:12px; text-align:left; }}"
                           f"QPushButton:hover {{ border:2px solid {c['accent']}; }}")


class Hub(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Future Office")
        self.settings = QSettings("Future OS", "Future Office")
        c = _look.colours()
        root = QWidget()
        root.setObjectName("hubroot")
        root.setStyleSheet(f"#hubroot {{ background:{c['bg']}; }} QLabel {{ background: transparent; }}")
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        head = QFrame()
        head.setStyleSheet(f"background:{c['accent']};")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(24, 14, 24, 14)
        t = QLabel("Future Office")
        t.setStyleSheet("color:white; font-size:24px; font-weight:bold;")
        hello = QLabel(f"Good to see you, {os.environ.get('USER', 'friend').capitalize()}")
        hello.setStyleSheet("color:rgba(255,255,255,0.85); font-size:13px;")
        hl.addWidget(t); hl.addStretch(); hl.addWidget(hello)
        v.addWidget(head)

        body = QHBoxLayout()
        body.setContentsMargins(24, 18, 24, 18)
        body.setSpacing(24)
        left = QVBoxLayout()
        cap = QLabel("Apps")
        cap.setStyleSheet(f"font-size:16px; font-weight:bold; color:{c['ink']};")
        left.addWidget(cap)
        grid = QGridLayout()
        grid.setSpacing(14)
        for i, (key, name, letter, colour, desc, cmd, fallback) in enumerate(APPS):
            tile = Tile(name, letter, colour, desc, cmd is not None, c)
            tile.setObjectName(f"tile-{key}")
            tile.clicked.connect(lambda _=False, c=cmd, f=fallback, n=name: self.open_app(n, c, f))
            grid.addWidget(tile, i // 3, i % 3)
        left.addLayout(grid)
        left.addStretch()
        body.addLayout(left, 3)

        right = QVBoxLayout()
        cap2 = QLabel("Recent documents")
        cap2.setStyleSheet(f"font-size:16px; font-weight:bold; color:{c['ink']};")
        right.addWidget(cap2)
        self.recent = QListWidget()
        self.recent.setStyleSheet(f"QListWidget {{ background:{c['surface']}; color:{c['ink']}; border:1px solid {c['line']}; border-radius:10px; }}"
                                  "QListWidget::item { padding:6px; }")
        self.recent.itemActivated.connect(lambda it: self.open_doc(it.data(Qt.UserRole)))
        right.addWidget(self.recent, 1)
        row = QHBoxLayout()
        new = QPushButton("New document")
        opn = QPushButton("Open…")
        for b in (new, opn):
            b.setStyleSheet(f"QPushButton {{ background:{c['accent']}; color:white; border:none; border-radius:8px; padding:8px 14px; font-weight:bold; }}")
        new.clicked.connect(lambda: launch(APPS[0][5]))
        opn.clicked.connect(self.browse)
        row.addWidget(new); row.addWidget(opn)
        right.addLayout(row)
        body.addLayout(right, 2)
        v.addLayout(body, 1)
        self.setCentralWidget(root)
        self.resize(1020, 700)
        self.refresh()

    def refresh(self) -> None:
        self.recent.clear()
        docs = Path.home() / "Documents"
        files = sorted((p for ext in ("*.mydoc", "*.mysheet", "*.myslides", "*.mydraw", "*.mynotes") for p in docs.glob(ext)),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:15] if docs.is_dir() else []
        for p in files:
            it = QListWidgetItem(f"{p.stem}\n{p.parent}")
            it.setData(Qt.UserRole, str(p))
            self.recent.addItem(it)
        if not files:
            it = QListWidgetItem("No documents yet. Click New document to start.")
            it.setFlags(Qt.NoItemFlags)
            self.recent.addItem(it)

    def open_app(self, name: str, cmd, fallback) -> None:
        if cmd and launch(cmd):
            return
        if fallback and launch(fallback):
            return
        QMessageBox.information(self, "Future Office", f"{name} is not installed yet.")

    def open_doc(self, path: str | None) -> None:
        if path:
            ext = Path(path).suffix.lower()
            if ext == ".mynotes":
                launch(APPS[4][5], path)
            elif ext == ".mydraw":
                launch(APPS[3][5], path)
            elif ext in (".myslides", ".pptx", ".odp", ".ppt"):
                launch(APPS[2][5], path)
            elif ext in (".mysheet", ".xlsx", ".xlsm", ".csv", ".ods", ".xls"):
                launch(APPS[1][5], path)
            else:
                launch(APPS[0][5], path)

    def browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open", str(Path.home() / "Documents"),
                                              "Documents (*.mydoc *.mysheet *.myslides *.mydraw *.mynotes *.odt *.docx *.doc *.rtf *.html *.md *.txt *.xlsx *.ods *.csv *.pptx *.odp)")
        if path:
            self.open_doc(path)

    def showEvent(self, e) -> None:
        self.refresh()
        super().showEvent(e)


def main() -> int:
    app = QApplication(sys.argv)
    _look.apply(app, None)
    app.setApplicationName("Future Office")
    app.setDesktopFileName("future-office")
    hub = Hub()
    hub.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
