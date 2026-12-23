"""Future Welcome: the first-run setup of Future OS."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPixmap, QRadialGradient
from PySide6.QtWidgets import (QApplication, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import system, theme

STEPS = ["Hello", "Look", "Wi-Fi", "Privacy", "From Windows", "Safety", "Assistant", "Ready"]


def sunrise(size: int, accent: str = "#f26b3a") -> QPixmap:
    """The Future OS sunrise mark, drawn so it scales cleanly."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r = QRectF(0, 0, size, size)
    bg = QLinearGradient(0, 0, 0, size)
    bg.setColorAt(0, QColor("#1b2a4a"))
    bg.setColorAt(1, QColor("#3b2d5c"))
    path = QPainterPath()
    path.addRoundedRect(r, size * 0.22, size * 0.22)
    p.fillPath(path, bg)
    p.setClipPath(path)
    sun = QRadialGradient(QPointF(size / 2, size * 0.72), size * 0.36)
    sun.setColorAt(0, QColor("#ffd27a"))
    sun.setColorAt(0.6, QColor(accent))
    sun.setColorAt(1, QColor(accent).darker(130))
    p.setBrush(sun)
    p.setPen(Qt.NoPen)
    p.drawEllipse(QPointF(size / 2, size * 0.72), size * 0.30, size * 0.30)
    p.fillRect(QRectF(0, size * 0.72, size, size), QColor(0, 0, 0, 90))
    p.setPen(QColor(255, 255, 255, 60))
    for i in range(3):
        y = size * (0.79 + i * 0.07)
        p.drawLine(QPointF(size * (0.25 + i * 0.05), y), QPointF(size * (0.75 - i * 0.05), y))
    p.end()
    return pm


def label(text: str, role: str | None = None, wrap: bool = True) -> QLabel:
    lb = QLabel(text)
    lb.setWordWrap(wrap)
    if role:
        lb.setProperty("role", role)
    return lb


class Card(QFrame):
    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "card")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)            # reachable with Tab; Space or Enter picks it

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.clicked.emit()
            return
        super().keyPressEvent(e)

    def set_selected(self, on: bool) -> None:
        self.setProperty("selected", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, e) -> None:
        self.clicked.emit()


class Preview(QWidget):
    """A small drawing of the desktop in light or dark."""

    def __init__(self, mode: str, owner: "Welcome") -> None:
        super().__init__()
        self.mode, self.owner = mode, owner
        self.setFixedSize(220, 130)

    def paintEvent(self, _e) -> None:
        look = theme.Look(self.mode, self.owner.look.accent)
        c = look.colours
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, 220, 130)
        g.setColorAt(0, QColor("#1b2a4a" if self.mode == "dark" else "#9ec5f0"))
        g.setColorAt(1, QColor("#3b2d5c" if self.mode == "dark" else "#f8c9a8"))
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, 220, 130), 8, 8)
        p.fillPath(path, g)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["surface"]))
        p.drawRoundedRect(QRectF(24, 18, 140, 84), 6, 6)
        p.setBrush(QColor(c["accent"]))
        p.drawRoundedRect(QRectF(24, 18, 140, 14), 6, 6)
        p.setBrush(QColor(c["line"]))
        for i in range(3):
            p.drawRoundedRect(QRectF(34, 42 + i * 14, 90 - i * 20, 6), 3, 3)
        p.setBrush(QColor(c["accent"]))
        p.drawRoundedRect(QRectF(118, 84, 36, 10), 4, 4)
        p.setBrush(QColor(c["bg"]))
        p.drawRect(QRectF(0, 116, 220, 14))
        p.setBrush(QColor(c["accent"]))
        p.drawEllipse(QPointF(12, 123), 4, 4)
        p.end()


class CopyWorker(QObject):
    progress = Signal(float, str)
    finished = Signal(dict)

    def __init__(self, items, home) -> None:
        super().__init__()
        self.items, self.home, self.stop = items, home, False

    def run(self) -> None:
        res = system.copy_items(self.items, self.home, lambda f, n: self.progress.emit(f, n), lambda: self.stop)
        self.finished.emit(res)


class SafetyWorker(QObject):
    finished = Signal(list)

    def __init__(self, choices, runner) -> None:
        super().__init__()
        self.choices, self.runner = choices, runner

    def run(self) -> None:
        self.finished.emit(system.apply_safety(self.choices, self.runner))


class Welcome(QMainWindow):
    def __init__(self, runner: system.Runner | None = None, home: Path | None = None,
                 windows_extra: list[Path] | None = None) -> None:
        super().__init__()
        self.r = runner or system.Runner()
        self.home = home or Path.home()
        self.windows_extra = windows_extra
        self.look = theme.load()
        self.choices = system.Choices()
        self.items: list[system.Item] = []
        self.copy_result: dict | None = None
        self.thread = None
        self.setWindowTitle("Welcome to Future OS")
        self.build()
        self.restyle()
        self.go(0)
        self.resize(1040, 680)

    # ----- frame -----
    def build(self) -> None:
        root = QWidget(objectName="page")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.rail = QFrame(objectName="rail")
        self.rail.setFixedWidth(230)
        rl = QVBoxLayout(self.rail)
        rl.setContentsMargins(22, 26, 18, 22)
        self.logo = QLabel()
        rl.addWidget(self.logo)
        brand = QLabel("Future OS")
        brand.setStyleSheet("font-size:18px; font-weight:700; color:white;")
        rl.addWidget(brand)
        rl.addSpacing(22)
        self.step_labels = []
        for i, s in enumerate(STEPS):
            lb = QLabel(s)
            self.step_labels.append(lb)
            rl.addWidget(lb)
        rl.addStretch()
        self.skip_all = QPushButton("Skip setup")
        self.skip_all.setProperty("role", "link")
        self.skip_all.setStyleSheet("QPushButton { color:#c9cfdb; }"
                                    " QPushButton:focus { border:2px dotted #ffffff; border-radius:6px; }")
        self.skip_all.clicked.connect(self.skip_setup)
        rl.addWidget(self.skip_all, 0, Qt.AlignLeft)
        h.addWidget(self.rail)

        right = QVBoxLayout()
        right.setContentsMargins(48, 40, 48, 28)
        self.stack = QStackedWidget()
        self.pages = [self.page_hello(), self.page_look(), self.page_wifi(), self.page_privacy(),
                      self.page_windows(), self.page_safety(), self.page_ai(), self.page_ready()]
        for pg in self.pages:
            self.stack.addWidget(pg)
        right.addWidget(self.stack, 1)
        nav = QHBoxLayout()
        self.back = QPushButton("Back")
        self.back.clicked.connect(lambda: self.go(self.stack.currentIndex() - 1))
        self.dots = QLabel()
        self.dots.setProperty("role", "muted")
        self.next = QPushButton("Next")
        self.next.setProperty("role", "primary")
        self.next.clicked.connect(self.forward)
        nav.addWidget(self.back)
        nav.addStretch()
        nav.addWidget(self.dots)
        nav.addStretch()
        nav.addWidget(self.next)
        right.addLayout(nav)
        h.addLayout(right, 1)
        self.setCentralWidget(root)

    def restyle(self) -> None:
        c = self.look.colours
        self.setStyleSheet(theme.stylesheet(self.look) + """
            #rail { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1b2a4a, stop:1 #3b2d5c); }
        """)
        self.logo.setPixmap(sunrise(56, c["accent"]))
        for w in getattr(self, "previews", []):
            w.update()
        self.paint_steps()

    def paint_steps(self) -> None:
        cur = self.stack.currentIndex() if hasattr(self, "stack") else 0
        for i, lb in enumerate(self.step_labels):
            if i == cur:
                lb.setStyleSheet(f"color:white; font-weight:700; padding:7px 10px; border-radius:8px;"
                                 f" background:{self.look.accent_hex};")
            else:
                lb.setStyleSheet(f"color:{'#ffffff' if i < cur else '#9aa5b8'}; padding:7px 10px;")
                lb.setText(("\u2713  " if i < cur else "") + STEPS[i])
            if i == cur:
                lb.setText(STEPS[i])

    def go(self, i: int) -> None:
        i = max(0, min(i, len(self.pages) - 1))
        self.stack.setCurrentIndex(i)
        self.back.setVisible(i > 0)
        self.next.setText({0: "Let's go", len(STEPS) - 1: "Start using Future OS"}.get(i, "Next"))
        self.dots.setText(f"Step {i + 1} of {len(STEPS)}")
        self.skip_all.setVisible(i < len(STEPS) - 1)
        self.paint_steps()
        enter = getattr(self, f"enter_{i}", None)
        if enter:
            enter()
        self.next.setFocus(Qt.TabFocusReason)

    def keyPressEvent(self, e) -> None:
        """Enter presses the focused button (or ticks the focused box); anywhere else it means Next.
        Escape goes back a step."""
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            f = self.focusWidget()
            if isinstance(f, QPushButton) and f.isEnabled():
                f.click()
            elif isinstance(f, QCheckBox):
                f.toggle()
            elif self.next.isEnabled():
                self.forward()
            return
        if e.key() == Qt.Key_Escape and self.back.isVisible():
            self.go(self.stack.currentIndex() - 1)
            return
        super().keyPressEvent(e)

    def skip_setup(self) -> None:
        """Skipping is one click from anywhere, so check first (Enter answers No)."""
        if not getattr(self, "testing", False):
            box = QMessageBox(QMessageBox.Question, "Skip setup?",
                              "Skip the rest of setup? Future OS keeps its standard settings, and you can "
                              "open Welcome again from the app menu at any time.", parent=self)
            skip = box.addButton("Skip setup", QMessageBox.AcceptRole)
            box.setDefaultButton(box.addButton("Keep going", QMessageBox.RejectRole))
            box.exec()
            if box.clickedButton() is not skip:
                return
        self.finish()

    def forward(self) -> None:
        i = self.stack.currentIndex()
        leave = getattr(self, f"leave_{i}", None)
        if leave and leave() is False:
            return
        if i == len(STEPS) - 1:
            self.finish()
        else:
            self.go(i + 1)

    def page(self, title: str, sub: str) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        v.addWidget(label(title, "title"))
        v.addWidget(label(sub, "subtitle"))
        v.addSpacing(14)
        return w, v

    # ----- 1 hello -----
    def page_hello(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.addStretch()
        art = QLabel()
        art.setPixmap(sunrise(140, self.look.accent_hex))
        self.hello_art = art
        v.addWidget(art, 0, Qt.AlignHCenter)
        v.addSpacing(18)
        t = label("Welcome to Future OS", "title")
        t.setAlignment(Qt.AlignCenter)
        s = label("Let's make it yours. Setup takes about three minutes, and you can change everything later in Settings.",
                  "subtitle")
        s.setAlignment(Qt.AlignCenter)
        v.addWidget(t)
        v.addWidget(s)
        v.addStretch()
        return w

    # ----- 2 look -----
    def page_look(self) -> QWidget:
        w, v = self.page("Choose your look", "Light or dark, and a colour for buttons, highlights and the start menu.")
        row = QHBoxLayout()
        self.mode_cards = {}
        self.previews = []
        for mode, name in (("light", "Light"), ("dark", "Dark")):
            card = Card()
            cl = QVBoxLayout(card)
            pv = Preview(mode, self)
            self.previews.append(pv)
            cl.addWidget(pv, 0, Qt.AlignHCenter)
            cl.addWidget(label(name), 0, Qt.AlignHCenter)
            card.setAccessibleName(f"{name} mode")
            card.clicked.connect(lambda m=mode: self.set_mode(m))
            self.mode_cards[mode] = card
            row.addWidget(card)
        row.addStretch()
        v.addLayout(row)
        v.addSpacing(10)
        v.addWidget(label("Accent colour"))
        swatches = QHBoxLayout()
        self.accent_buttons = {}
        for name, hexv in theme.ACCENTS.items():
            b = QPushButton()
            b.setFixedSize(40, 40)
            b.setToolTip(name)
            b.setAccessibleName(f"{name} accent colour")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, n=name: self.set_accent(n))
            self.accent_buttons[name] = b
            swatches.addWidget(b)
        self.accent_name = label("", "muted")
        swatches.addSpacing(10)
        swatches.addWidget(self.accent_name)
        swatches.addStretch()
        v.addLayout(swatches)
        v.addSpacing(10)
        v.addWidget(label("Wallpaper"))
        self.walls = QListWidget()
        self.walls.setViewMode(QListWidget.IconMode)
        self.walls.setIconSize(QSize(150, 90))
        self.walls.setFixedHeight(130)
        self.walls.setFlow(QListWidget.LeftToRight)
        self.walls.setWrapping(False)
        self.walls.currentItemChanged.connect(lambda it, _p: it and setattr(self.look, "wallpaper", it.data(Qt.UserRole)))
        # the list keeps Enter for itself, so Enter (or a double-click) on a wallpaper picks it and goes on
        self.walls.itemActivated.connect(lambda it: (setattr(self.look, "wallpaper", it.data(Qt.UserRole)),
                                                     self.forward()))
        v.addWidget(self.walls)
        v.addStretch()
        return w

    def enter_1(self) -> None:
        self.sync_look_controls()
        if not self.walls.count():
            for p in system.wallpapers():
                pm = QPixmap(str(p))
                if pm.isNull():
                    continue
                it = QListWidgetItem(pm.scaled(150, 90, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation), "")
                it.setData(Qt.UserRole, str(p))
                it.setToolTip(p.stem)
                self.walls.addItem(it)
            if not self.walls.count():
                self.walls.hide()

    def sync_look_controls(self) -> None:
        for m, card in self.mode_cards.items():
            card.set_selected(m == self.look.mode)
        for n, b in self.accent_buttons.items():
            hexv = theme.ACCENTS[n]
            ring = "3px solid " + ("#ffffff" if self.look.mode == "dark" else "#16191d") if n == self.look.accent else "none"
            focus = "#ffffff" if self.look.mode == "dark" else "#16191d"
            b.setStyleSheet(f"QPushButton {{ background:{hexv}; border-radius:20px; border:{ring}; }}"
                            f"QPushButton:focus {{ border:3px dotted {focus}; }}")
            b.setChecked(n == self.look.accent)
        self.accent_name.setText(self.look.accent)

    def set_mode(self, mode: str) -> None:
        self.look.mode = mode
        self.restyle()
        self.sync_look_controls()

    def set_accent(self, name: str) -> None:
        self.look.accent = name
        self.restyle()
        self.sync_look_controls()
        self.hello_art.setPixmap(sunrise(140, self.look.accent_hex))

    def leave_1(self) -> None:
        problems = system.apply_look(self.look, self.r)
        if problems:
            self.statusBar().showMessage("Couldn't change: " + ", ".join(problems), 6000)

    # ----- 3 wifi -----
    def page_wifi(self) -> QWidget:
        w, v = self.page("Connect to the internet", "For updates, the store and your email. You can skip this and connect later.")
        self.nets = QListWidget()
        self.nets.currentItemChanged.connect(self.net_chosen)
        v.addWidget(self.nets, 1)
        row = QHBoxLayout()
        self.wifi_pw = QLineEdit(echoMode=QLineEdit.Password, placeholderText="Wi-Fi password")
        self.wifi_pw.returnPressed.connect(self.connect_wifi)
        self.wifi_go = QPushButton("Connect")
        self.wifi_go.setProperty("role", "primary")
        self.wifi_go.clicked.connect(self.connect_wifi)
        rescan = QPushButton("Look again")
        rescan.clicked.connect(self.enter_2)
        row.addWidget(self.wifi_pw, 1)
        row.addWidget(self.wifi_go)
        row.addWidget(rescan)
        v.addLayout(row)
        self.wifi_msg = label("", "muted")
        v.addWidget(self.wifi_msg)
        return w

    def enter_2(self) -> None:
        self.nets.clear()
        nets = system.wifi_networks(self.r)
        if nets is None:
            self.wifi_msg.setText("No Wi-Fi here. If you use a network cable, you're already connected.")
            self.wifi_pw.setEnabled(False)
            self.wifi_go.setEnabled(False)
            return
        for n in nets:
            bars = "\u2582\u2584\u2586\u2588"[: max(1, min(4, n.signal // 25 + 1))]
            it = QListWidgetItem(f"{bars}   {n.ssid}" + ("   \U0001f512" if n.secure else "") +
                                 ("   \u2014 connected" if n.active else ""))
            it.setData(Qt.UserRole, n)
            self.nets.addItem(it)
        self.wifi_msg.setText("Connected." if any(n.active for n in nets) else
                              ("Choose your network." if nets else "No networks found. Try Look again."))

    def net_chosen(self, it) -> None:
        n = it.data(Qt.UserRole) if it else None
        self.wifi_pw.setEnabled(bool(n and n.secure and not n.active))
        self.wifi_go.setEnabled(bool(n and not n.active))
        if n and n.secure and not n.active:
            self.wifi_pw.setFocus()

    def connect_wifi(self) -> bool:
        it = self.nets.currentItem()
        n = it.data(Qt.UserRole) if it else None
        if not n:
            return False
        self.wifi_msg.setText(f"Connecting to {n.ssid}\u2026")
        QApplication.processEvents()
        ok, msg = system.wifi_connect(n.ssid, self.wifi_pw.text(), self.r)
        self.wifi_pw.clear()
        self.wifi_msg.setText(msg)
        if ok:
            self.enter_2()
        return ok

    # ----- 4 privacy -----
    def page_privacy(self) -> QWidget:
        w, v = self.page("Your privacy", "Future OS doesn't track you or show ads. These are the only choices to make.")
        self.cb_crash = QCheckBox("Send anonymous crash reports to help fix problems")
        self.cb_recent = QCheckBox("Remember recently opened files, for quick access")
        self.cb_cloud = QCheckBox("Let the assistant use online AI when you add a key (it's offline otherwise)")
        notes = ["Off by default. Reports never include your files.", "Kept only on this PC.",
                 "Offline answers stay on this PC. Online AI sends your question to the provider you choose."]
        for cb, note in zip((self.cb_crash, self.cb_recent, self.cb_cloud), notes):
            v.addWidget(cb)
            n = label(note, "muted")
            n.setContentsMargins(32, 0, 0, 8)
            v.addWidget(n)
        v.addSpacing(10)
        v.addWidget(label("Your browser searches with DuckDuckGo, blocks third-party cookies and blocks ads.", "muted"))
        v.addStretch()
        return w

    def enter_3(self) -> None:
        self.cb_crash.setChecked(self.choices.crash_reports)
        self.cb_recent.setChecked(self.choices.recent_files)
        self.cb_cloud.setChecked(self.choices.ai_cloud)

    def leave_3(self) -> None:
        self.choices.crash_reports = self.cb_crash.isChecked()
        self.choices.recent_files = self.cb_recent.isChecked()
        self.choices.ai_cloud = self.cb_cloud.isChecked()
        system.apply_privacy(self.choices, self.r)

    # ----- 5 from windows -----
    def page_windows(self) -> QWidget:
        w, v = self.page("Bring your things from Windows",
                         "If Windows is on this PC, or on a drive you've plugged in, Future OS can copy your files and "
                         "browser bookmarks. Windows itself is never changed.")
        self.win_status = label("", "muted")
        v.addWidget(self.win_status)
        self.win_users = QListWidget()
        self.win_users.setFixedHeight(80)
        self.win_users.currentItemChanged.connect(lambda it, _p: self.show_survey(it.data(Qt.UserRole) if it else None))
        v.addWidget(self.win_users)
        self.win_items = QListWidget()
        self.win_items.itemChanged.connect(self.item_toggled)
        v.addWidget(self.win_items, 1)
        row = QHBoxLayout()
        self.win_copy = QPushButton("Copy to Future OS")
        self.win_copy.setProperty("role", "primary")
        self.win_copy.clicked.connect(self.start_copy)
        self.win_find = QPushButton("Look for Windows")
        self.win_find.clicked.connect(self.find_windows)
        self.win_bar = QProgressBar()
        self.win_bar.setRange(0, 1000)
        self.win_bar.hide()
        row.addWidget(self.win_find)
        row.addWidget(self.win_bar, 1)
        row.addStretch()
        row.addWidget(self.win_copy)
        v.addLayout(row)
        v.addSpacing(10)
        return w

    def enter_4(self) -> None:
        if not self.win_users.count() and self.copy_result is None:
            self.find_windows()

    def find_windows(self) -> None:
        roots = system.windows_roots(self.windows_extra)
        if not roots:
            for part in system.windows_partitions(self.r):
                m = system.mount_readonly(part["path"], self.r)
                if m:
                    roots.append(m)
            roots = system.windows_roots(self.windows_extra) or roots
        self.win_users.clear()
        self.win_items.clear()
        users = [u for root in roots for u in system.windows_users(root)]
        for u in users:
            it = QListWidgetItem(f"\U0001f464  {u.name}   on {u.parent.parent}")
            it.setData(Qt.UserRole, u)
            self.win_users.addItem(it)
        found = bool(users)
        self.win_users.setVisible(found)
        self.win_items.setVisible(found)
        self.win_copy.setVisible(found)
        self.win_status.setText("Choose your Windows account, then tick what to bring over." if found else
                                "No Windows found. Plug in your old drive and press Look for Windows, or press Next to skip.")
        if found:
            self.win_users.setCurrentRow(0)

    def show_survey(self, user: Path | None) -> None:
        self.win_items.blockSignals(True)
        self.win_items.clear()
        self.items = system.survey(user) if user else []
        for item in self.items:
            size = item.size / 2**20
            n = f"{item.files} {'bookmark' if 'bookmarks' in item.name else 'file'}{'' if item.files == 1 else 's'}"
            what = f"{n}, {size:,.0f} MB" if size >= 1 and "bookmarks" not in item.name else n
            it = QListWidgetItem(f"{item.name}   \u2014 {what}")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if item.chosen else Qt.Unchecked)
            self.win_items.addItem(it)
        self.win_items.blockSignals(False)
        base = self.home if self.home.exists() else Path.home()
        free = shutil.disk_usage(base).free
        need = sum(i.size for i in self.items if i.chosen and "bookmarks" not in i.name)
        if need > free:
            self.win_status.setText(f"These need {need / 2**30:.1f} GB but there's {free / 2**30:.1f} GB free. Untick some.")

    def item_toggled(self, it) -> None:
        self.items[self.win_items.row(it)].chosen = it.checkState() == Qt.Checked

    def start_copy(self, blocking: bool = False) -> None:
        self.win_copy.setEnabled(False)
        self.next.setEnabled(False)
        self.win_bar.show()
        worker = CopyWorker(list(self.items), self.home)
        worker.progress.connect(self.copy_progress)
        worker.finished.connect(self.copy_done)
        if blocking:
            worker.run()
            return
        self.thread = QThread(self)
        worker.moveToThread(self.thread)
        self.thread.started.connect(worker.run)
        worker.finished.connect(self.thread.quit)
        self._worker = worker
        self.thread.start()

    def copy_progress(self, f: float, name: str) -> None:
        self.win_bar.setValue(int(f * 1000))
        self.win_status.setText(f"Copying {name}")

    def copy_done(self, res: dict) -> None:
        self.copy_result = res
        self.win_bar.setValue(1000)
        self.next.setEnabled(True)
        self.win_copy.setEnabled(True)
        msg = f"Done: {res['copied']} files copied"
        if res["skipped"]:
            msg += f", {res['skipped']} already here"
        if res["bookmarks"]:
            msg += f", {res['bookmarks']} bookmarks " + ("saved in Documents (close the browser and run this again to add "
                                                         "them to its bookmarks bar)" if system.browser_running()
                                                         else "added to Future Browser")
        if res["errors"]:
            msg += f". {len(res['errors'])} couldn't be read."
        self.win_status.setText(msg + ".")

    # ----- 6 safety -----
    def page_safety(self) -> QWidget:
        w, v = self.page("Stay safe without thinking about it", "Recommended settings are already on.")
        self.cb_updates = QCheckBox("Install security updates automatically")
        self.cb_scan = QCheckBox("Scan for viruses once a week, quietly in the background")
        for cb, note in ((self.cb_updates, "Asks for your password once to switch this on."),
                         (self.cb_scan, "Future Shield also checks new downloads and USB drives as they arrive.")):
            v.addWidget(cb)
            n = label(note, "muted")
            n.setContentsMargins(32, 0, 0, 8)
            v.addWidget(n)
        v.addSpacing(8)
        v.addWidget(label("Firewall: on. Incoming connections are blocked.", "muted"))
        v.addWidget(label("Disk encryption: chosen when Future OS was installed.", "muted"))
        self.safety_msg = label("", "muted")
        v.addWidget(self.safety_msg)
        v.addStretch()
        return w

    def enter_5(self) -> None:
        self._safety_skip = False
        self.safety_msg.setText("")
        self.cb_updates.setChecked(self.choices.auto_updates)
        self.cb_scan.setChecked(self.choices.weekly_scan)

    def leave_5(self) -> bool:
        if getattr(self, "_safety_skip", False):        # they closed the password box and pressed Next again
            self._safety_skip = False
            self.safety_msg.setText("")
            return True
        self.choices.auto_updates = self.cb_updates.isChecked()
        self.choices.weekly_scan = self.cb_scan.isChecked()
        if getattr(self, "testing", False):
            self.safety_done = [d for d in system.apply_safety(self.choices, self.r) if d != system.CANCELLED]
            return True
        # pkexec waits for the password box: run it in the background so the window keeps responding
        self.next.setEnabled(False)
        self.back.setEnabled(False)
        self.safety_msg.setText("Waiting for your password in the box that just opened…")
        QTimer.singleShot(15000, lambda: self.stack.currentIndex() == 5 and not self.next.isEnabled() and
                          self.safety_msg.setText("Waiting for your password… Can't see the box? Press Alt+Tab "
                                                  "and choose the box with the padlock."))
        self._safety = QThread(self)
        self._safety_worker = SafetyWorker(self.choices, self.r)
        self._safety_worker.moveToThread(self._safety)
        self._safety.started.connect(self._safety_worker.run)
        self._safety_worker.finished.connect(self._safety_done)
        self._safety_worker.finished.connect(self._safety.quit)
        self._safety.start()
        return False

    def _safety_done(self, done: list) -> None:
        self.next.setEnabled(True)
        self.back.setEnabled(True)
        if system.CANCELLED in done and not getattr(self, "_safety_skip", False):
            # say so instead of moving on as if it worked; the next Next carries on without it
            self.safety_done = [d for d in done if d != system.CANCELLED]
            self._safety_skip = True
            self.safety_msg.setText("The password box was closed, so automatic updates were not changed. "
                                    "Press Next to carry on without them, or Back and Next to try again.")
            self.next.setFocus(Qt.TabFocusReason)
            return
        self.safety_done = [d for d in done if d != system.CANCELLED]
        self.safety_msg.setText("")
        if self.stack.currentIndex() == 5:
            self.go(6)

    # ----- 7 assistant -----
    def page_ai(self) -> QWidget:
        w, v = self.page("Meet your assistant",
                         "Click the orb at the edge of the screen, or press Meta+Space, and ask Ultron anything: "
                         "\u201csummarise this document\u201d, \u201cwhy is my PC slow?\u201d, \u201copen my photos from June\u201d.")
        grid = QGridLayout()
        for i, (t, d) in enumerate((("Works offline", "A small AI model runs on this PC, so it works with no internet and no account."),
                                    ("You stay in control", "Before it changes anything on screen, it asks you first."),
                                    ("Smarter when you want", "Add an AI key in Ultron for longer, smarter answers."))):
            card = QFrame()
            card.setProperty("role", "card")
            cl = QVBoxLayout(card)
            tl = label(t)
            tl.setStyleSheet("font-weight:700; font-size:15px;")
            cl.addWidget(tl)
            cl.addWidget(label(d, "muted"))
            grid.addWidget(card, 0, i)
        v.addLayout(grid)
        open_btn = QPushButton("Open Ultron")
        open_btn.clicked.connect(lambda: self.launch(["future-orb", "--open"]))
        v.addSpacing(8)
        v.addWidget(open_btn, 0, Qt.AlignLeft)
        v.addStretch()
        return w

    # ----- 8 ready -----
    def page_ready(self) -> QWidget:
        w, v = self.page("You're all set", "Here's where to start.")
        grid = QGridLayout()
        grid.setSpacing(12)
        tiles = [("Future Office", "Write, Sheets, Slides, Mail and more", ["future-office"]),
                 ("Future Browser", "Fast, private browsing", ["chromium"]),
                 ("Future Shield", "Your security at a glance", ["future-shield"]),
                 ("Future Studio", "Photos, drawings and video", ["future-photo"]),
                 ("Apps", "Get more apps and games", ["plasma-discover"]),
                 ("Settings", "Change anything later", ["systemsettings"])]
        for i, (t, d, cmd) in enumerate(tiles):
            card = Card()
            cl = QVBoxLayout(card)
            tl = label(t)
            tl.setStyleSheet("font-weight:700; font-size:15px;")
            cl.addWidget(tl)
            cl.addWidget(label(d, "muted"))
            card.clicked.connect(lambda c=cmd: self.launch(c))
            grid.addWidget(card, i // 3, i % 3)
        v.addLayout(grid)
        self.summary = label("", "muted")
        v.addSpacing(8)
        v.addWidget(self.summary)
        v.addStretch()
        self.cb_again = QCheckBox("Show this welcome next time I sign in")
        v.addWidget(self.cb_again)
        return w

    def enter_7(self) -> None:
        lines = [f"Look: {self.look.mode}, {self.look.accent}"]
        if self.copy_result:
            lines.append(f"From Windows: {self.copy_result['copied']} files, {self.copy_result['bookmarks']} bookmarks")
        lines += getattr(self, "safety_done", [])
        self.summary.setText("   \u00b7   ".join(lines))

    def launch(self, cmd: list[str]) -> None:
        if getattr(self, "testing", False):
            self.r.log.append(["launch", *cmd])
            return
        if shutil.which(cmd[0]):
            subprocess.Popen(cmd, start_new_session=True)

    def finish(self) -> None:
        if not self.cb_again.isChecked():
            system.mark_done()
        if self.thread is not None:
            self._worker.stop = True
            self.thread.quit()
            self.thread.wait(3000)
        self.close()


def main() -> int:
    if "--if-first-run" in sys.argv and system.first_run_done():
        return 0
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Future Welcome")
    app.setDesktopFileName("future-welcome")
    f = QFont(theme.FONT)
    f.setPointSize(10)
    app.setFont(f)
    w = Welcome()
    w.show()
    return app.exec()


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORMTHEME", "")
    sys.exit(main())
