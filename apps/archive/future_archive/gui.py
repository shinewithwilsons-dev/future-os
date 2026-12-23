"""Future Archive desktop window (Qt 6)."""
import sys
from pathlib import Path

from . import look as _look
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import __version__
from .core import FORMATS, ArchiveError, create, extract, list_entries


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


class Window(QMainWindow):
    def __init__(self, path=None):
        super().__init__()
        self.archive = None
        self.setWindowTitle("Future Archive")
        self.resize(820, 520)
        self.setAcceptDrops(True)

        self.info = QLabel("Drop an archive or files here, or use the buttons.")
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Name", "Size"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)

        open_btn = QPushButton("Open archive…")
        extract_btn = QPushButton("Extract…")
        create_btn = QPushButton("New archive…")
        self.fmt = QComboBox()
        self.fmt.addItems(FORMATS)
        open_btn.clicked.connect(self.choose_archive)
        extract_btn.clicked.connect(self.extract_current)
        create_btn.clicked.connect(self.choose_files)

        bar = QHBoxLayout()
        for w in (open_btn, extract_btn, create_btn, QLabel("Format:"), self.fmt):
            bar.addWidget(w)
        bar.addStretch()
        box = QVBoxLayout()
        box.addLayout(bar)
        box.addWidget(self.info)
        box.addWidget(self.table)
        root = QWidget()
        root.setLayout(box)
        self.setCentralWidget(root)
        if path:
            self.load(path)

    # Drag and drop: an archive opens; other files start a new archive.
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()]
        if len(paths) == 1 and Path(paths[0]).is_file() and self.load(paths[0], quiet=True):
            return
        self.make_archive(paths)

    def choose_archive(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open archive", str(Path.home()),
                                              "Archives (*.zip *.7z *.tar *.tar.gz *.tgz *.tar.bz2 *.tar.xz)")
        if path:
            self.load(path)

    def load(self, path, quiet=False):
        password = None
        while True:
            try:
                entries = list_entries(path, password)
                break
            except ArchiveError as exc:
                if "password" in str(exc).lower():
                    password = self.ask_password("This archive is protected")
                    if password:
                        continue
                    return False
                if not quiet:
                    QMessageBox.warning(self, "Future Archive", str(exc))
                return False
        self.archive = path
        self.password = password
        self.table.setRowCount(len(entries))
        for row, e in enumerate(entries):
            self.table.setItem(row, 0, QTableWidgetItem(("🔒 " if e.encrypted else "") + e.name))
            size = QTableWidgetItem("" if e.is_dir else human(e.size))
            size.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(row, 1, size)
        total = sum(e.size for e in entries)
        self.info.setText(f"{Path(path).name}: {len(entries)} items, {human(total)} unpacked")
        return True

    def ask_password(self, title):
        pw, ok = QInputDialog.getText(self, title, "Password (leave blank for none):",
                                      QLineEdit.Password)
        return (pw or None) if ok else False

    def extract_current(self):
        if not self.archive:
            self.choose_archive()
            if not self.archive:
                return
        dest = QFileDialog.getExistingDirectory(self, "Extract to", str(Path(self.archive).parent))
        if not dest:
            return
        password = getattr(self, "password", None)
        for _ in range(3):
            try:
                extract(self.archive, dest, password)
                QMessageBox.information(self, "Future Archive", f"Extracted to {dest}")
                return
            except ArchiveError as exc:
                if "password" not in str(exc).lower():
                    QMessageBox.warning(self, "Future Archive", str(exc))
                    return
                password = self.ask_password("This archive is protected")
                if password is False:
                    return

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Files to add", str(Path.home()))
        if paths:
            self.make_archive(paths)

    def make_archive(self, paths):
        fmt = self.fmt.currentText()
        default = str(Path(paths[0]).with_suffix("")) + "." + fmt
        out, _ = QFileDialog.getSaveFileName(self, "Save archive as", default)
        if not out:
            return
        password = None
        if fmt in ("zip", "7z"):
            password = self.ask_password("Protect with a password?")
            if password is False:
                return
        try:
            create(paths, out, fmt=fmt, password=password)
            self.load(out)
        except ArchiveError as exc:
            QMessageBox.warning(self, "Future Archive", str(exc))


def main():
    app = QApplication(sys.argv)
    _look.apply(app, "#5d4037")
    app.setApplicationName("Future Archive")
    app.setDesktopFileName("future-archive")
    app.setApplicationVersion(__version__)
    w = Window(sys.argv[1] if len(sys.argv) > 1 else None)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
