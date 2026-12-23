"""Future Link window: pair a phone or tablet, send files, ring it, and turn on Ultron shortcuts."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QPushButton, QVBoxLayout, QWidget)

from .core import Device, Link

ACCENT = "#00897b"
STEPS = ("1. On your phone or tablet, install the free \u201cKDE Connect\u201d app (Google Play or F-Droid).\n"
         "2. Connect it to the same Wi-Fi as this PC and open the app.\n"
         "3. It appears below: choose it and press Pair, then tap Accept on the phone.")


def _theme(app: QApplication) -> None:
    try:
        from future_welcome import theme
        theme.apply_app(app)
    except Exception:       # Welcome missing or old: keep Qt's look
        pass


class LinkWindow(QMainWindow):
    def __init__(self, link: Link | None = None) -> None:
        super().__init__()
        self.link = link or Link()
        self.setWindowTitle("Future Link")
        try:                    # the Future OS look (light/dark and accent) from Future Welcome
            from future_welcome import theme
            self.setStyleSheet(theme.stylesheet())
        except Exception:
            pass
        self.resize(720, 560)
        root = QWidget(); self.setCentralWidget(root)
        v = QVBoxLayout(root); v.setContentsMargins(28, 24, 28, 24); v.setSpacing(12)
        title = QLabel("Your phone and tablet, with your PC")
        title.setProperty("role", "title")
        v.addWidget(title)
        self.help = QLabel(STEPS); self.help.setWordWrap(True)
        v.addWidget(self.help)
        self.missing = QLabel("Phone linking is not installed on this PC.")
        self.missing.setStyleSheet("color:#c62828; font-weight:600;")
        v.addWidget(self.missing)

        self.list = QListWidget()
        self.list.setIconSize(QSize(24, 24))
        self.list.setAccessibleName("Phones and tablets")
        self.list.currentItemChanged.connect(lambda *_: self.update_buttons())
        v.addWidget(self.list, 1)

        row = QHBoxLayout()
        self.b_pair = QPushButton("Pair")
        self.b_pair.setProperty("role", "primary")
        self.b_pair.clicked.connect(self.pair)
        self.b_send = QPushButton("Send files…"); self.b_send.clicked.connect(self.send_files)
        self.b_ring = QPushButton("Ring it"); self.b_ring.clicked.connect(self.ring)
        self.b_unpair = QPushButton("Forget"); self.b_unpair.clicked.connect(self.unpair)
        self.b_look = QPushButton("Look again"); self.b_look.clicked.connect(self.refresh)
        for b in (self.b_pair, self.b_send, self.b_ring, self.b_unpair):
            row.addWidget(b)
        row.addStretch(); row.addWidget(self.b_look)
        v.addLayout(row)

        text_row = QHBoxLayout()
        self.text = QLineEdit(); self.text.setPlaceholderText("Type or paste text to send to the phone")
        self.text.returnPressed.connect(self.send_text)
        self.b_text = QPushButton("Send text"); self.b_text.clicked.connect(self.send_text)
        text_row.addWidget(self.text, 1); text_row.addWidget(self.b_text)
        v.addLayout(text_row)

        self.shortcuts = QCheckBox("Ultron shortcuts on this phone: \u201cmy day\u201d, \u201cexplain what I copied\u201d, "
                                   "\u201cis my PC OK?\u201d and \u201clock my PC\u201d (in the app's Run command list)")
        self.shortcuts.toggled.connect(self.toggle_shortcuts)
        v.addWidget(self.shortcuts)
        self.msg = QLabel(""); self.msg.setProperty("role", "muted"); self.msg.setWordWrap(True)
        v.addWidget(self.msg)

        self.timer = QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(10000)
        self.refresh()

    def current(self) -> Device | None:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def refresh(self) -> None:
        ok = self.link.available()
        self.missing.setVisible(not ok)
        keep = self.current().id if self.current() else None
        self.list.blockSignals(True)
        self.list.clear()
        for d in (self.link.devices() if ok else []):
            it = QListWidgetItem(f"{'\U0001f4f1'}  {d.name}   \u2014 {d.status}")
            it.setData(Qt.UserRole, d)
            self.list.addItem(it)
            if d.id == keep:
                self.list.setCurrentItem(it)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        if ok and not self.list.count():
            self.msg.setText("No phones or tablets found yet. Check they're on the same Wi-Fi with the app open.")
        self.update_buttons()

    def update_buttons(self) -> None:
        d = self.current()
        linked = bool(d and d.paired and d.reachable)
        self.b_pair.setEnabled(bool(d and not d.paired and d.reachable))
        for b in (self.b_send, self.b_ring, self.b_text):
            b.setEnabled(linked)
        self.b_unpair.setEnabled(bool(d and d.paired))
        self.shortcuts.blockSignals(True)
        self.shortcuts.setEnabled(bool(d and d.paired))
        self.shortcuts.setChecked(bool(d and d.paired and self.link.shortcuts_on(d.id)))
        self.shortcuts.blockSignals(False)

    def pair(self) -> None:
        d = self.current()
        if d:
            ok, text = self.link.pair(d.id)
            self.msg.setText(text)

    def unpair(self) -> None:
        d = self.current()
        if d and self.link.unpair(d.id):
            self.link.set_shortcuts(d.id, False)
            self.msg.setText(f"{d.name} is no longer linked.")
            self.refresh()

    def ring(self) -> None:
        d = self.current()
        if d:
            self.msg.setText(f"Ringing {d.name}…" if self.link.ring(d.id) else "Could not ring it.")

    def send_files(self, paths: list[str] | None = None) -> None:
        d = self.current()
        if not d:
            return
        if not paths:
            paths, _ = QFileDialog.getOpenFileNames(self, f"Send to {d.name}", str(Path.home()))
        sent = sum(self.link.send_file(d.id, Path(p)) for p in paths or [])
        if paths:
            self.msg.setText(f"Sent {sent} of {len(paths)} file{'s' if len(paths) != 1 else ''} to {d.name}.")

    def send_text(self) -> None:
        d, t = self.current(), self.text.text().strip()
        if d and t and self.link.send_text(d.id, t):
            self.text.clear()
            self.msg.setText(f"Text sent to {d.name}.")

    def toggle_shortcuts(self, on: bool) -> None:
        d = self.current()
        if d:
            self.link.set_shortcuts(d.id, on)
            self.msg.setText("Ultron shortcuts added: open the device in KDE Connect on the phone and tap Run command."
                             if on else "Ultron shortcuts removed.")


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Future Link")
    app.setDesktopFileName("future-link")
    _theme(app)
    w = LinkWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
