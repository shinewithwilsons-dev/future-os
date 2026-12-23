"""Future Shield window: dashboard, scans, vault, removal tools, protection, history, settings."""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QListWidget, QMainWindow, QMenu, QMessageBox,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTextEdit, QToolButton, QVBoxLayout, QWidget, QDialog, QDialogButtonBox,
)

from . import __version__, checks, privileged, scanner, tools

# ------------------------------------------------------------------ look
BG, PANEL, CARD, LINE = "#161b22", "#1f2630", "#263040", "#33404f"
TEXT, MUTED, ACCENT = "#e6edf3", "#8b98a8", "#3aa3e3"
COLOURS = {checks.GOOD: "#2ea86b", checks.WARN: "#e8a23a", checks.BAD: "#e5534b", checks.UNKNOWN: "#7d8a99"}
HEADLINES = {checks.GOOD: "You're protected", checks.WARN: "Needs your attention", checks.BAD: "Your PC is at risk"}

QSS = f"""
QWidget {{ background: {BG}; color: {TEXT}; font-size: 10pt; }}
QFrame#Sidebar {{ background: {PANEL}; border-right: 1px solid {LINE}; }}
QPushButton#Nav {{ background: transparent; border: none; border-left: 3px solid transparent; border-radius: 0;
                   color: {MUTED}; text-align: left; padding: 10px 16px; font-size: 10.5pt; }}
QPushButton#Nav:hover {{ color: {TEXT}; background: #242d39; }}
QPushButton#Nav:checked {{ color: white; background: #22394d; border-left: 3px solid {ACCENT}; }}
QFrame#Card, QFrame#Panel {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px; }}
QFrame#Tile {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 10px; }}
QFrame#Tile:hover {{ border: 1px solid {ACCENT}; }}
QLabel {{ background: transparent; }}
QLabel#H1 {{ font-size: 18pt; font-weight: 600; }}
QLabel#H2 {{ font-size: 12.5pt; font-weight: 600; }}
QLabel#Muted {{ color: {MUTED}; }}
QPushButton {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 6px; padding: 7px 14px; color: {TEXT}; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: #5b6675; border-color: #2a3340; }}
QPushButton#Primary {{ background: {ACCENT}; border: none; color: white; font-weight: 600; padding: 9px 22px; }}
QPushButton#Primary:hover {{ background: #4fb3f0; }}
QPushButton#Danger {{ background: #5a2326; border: 1px solid #8c3a3f; }}
QTableWidget {{ background: {PANEL}; alternate-background-color: #1b222b; gridline-color: {LINE};
               border: 1px solid {LINE}; border-radius: 8px; selection-background-color: #24405a; }}
QHeaderView::section {{ background: {CARD}; color: {MUTED}; border: none; border-bottom: 1px solid {LINE}; padding: 6px; }}
QProgressBar {{ background: {CARD}; border: none; border-radius: 5px; height: 10px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 5px; }}
QComboBox, QListWidget, QTextEdit {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 6px; padding: 4px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
QScrollArea {{ border: none; }}
QMenu {{ background: {PANEL}; border: 1px solid {LINE}; }}
QMenu::item:selected {{ background: #24405a; }}
"""


def human_time(ts: float) -> str:
    if not ts:
        return "never"
    d = datetime.fromtimestamp(ts)
    today = datetime.now().date()
    if d.date() == today:
        return f"today, {d:%H:%M}"
    if (today - d.date()).days == 1:
        return f"yesterday, {d:%H:%M}"
    return f"{d:%d %b %Y, %H:%M}"


class Worker(QThread):
    done = Signal(object)
    progress = Signal(object, str)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.done.emit(self.fn(*self.args))
        except Exception as exc:  # shown to the user
            self.done.emit(exc)


# ------------------------------------------------------------------ painted widgets
def shield_path(r: QRectF) -> QPainterPath:
    p = QPainterPath()
    x, y, w, h = r.x(), r.y(), r.width(), r.height()
    p.moveTo(x + w / 2, y)
    p.cubicTo(x + w * 0.72, y + h * 0.10, x + w * 0.88, y + h * 0.10, x + w, y + h * 0.12)
    p.cubicTo(x + w, y + h * 0.62, x + w * 0.78, y + h * 0.86, x + w / 2, y + h)
    p.cubicTo(x + w * 0.22, y + h * 0.86, x, y + h * 0.62, x, y + h * 0.12)
    p.cubicTo(x + w * 0.12, y + h * 0.10, x + w * 0.28, y + h * 0.10, x + w / 2, y)
    return p


def shield_icon(colour: str, size: int = 64, mark: str = "check") -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r = QRectF(size * 0.14, size * 0.08, size * 0.72, size * 0.84)
    p.setPen(QPen(QColor(colour), size * 0.05))
    p.setBrush(QColor(colour).darker(260))
    p.drawPath(shield_path(r))
    pen = QPen(QColor("white"), size * 0.07, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    cx, cy = size / 2, size * 0.5
    if mark == "check":
        p.drawPolyline([QRectF(cx - size * .14, cy, 0, 0).topLeft(), QRectF(cx - size * .03, cy + size * .11, 0, 0).topLeft(),
                        QRectF(cx + size * .16, cy - size * .12, 0, 0).topLeft()])
    elif mark == "warn":
        p.drawLine(int(cx), int(cy - size * .16), int(cx), int(cy + size * .04))
        p.drawPoint(int(cx), int(cy + size * .14))
    elif mark == "bad":
        d = size * .12
        p.drawLine(int(cx - d), int(cy - d), int(cx + d), int(cy + d))
        p.drawLine(int(cx + d), int(cy - d), int(cx - d), int(cy + d))
    else:
        f = QFont()
        f.setPixelSize(int(size * .36))
        f.setBold(True)
        p.setFont(f)
        p.drawText(r, Qt.AlignCenter, mark)
    p.end()
    return pm


MARKS = {checks.GOOD: "check", checks.WARN: "warn", checks.BAD: "bad", checks.UNKNOWN: "?"}


class StatusRing(QWidget):
    """The big shield in the middle of the dashboard: a ring (status or scan progress) round a shield."""

    def __init__(self):
        super().__init__()
        self.level = checks.UNKNOWN
        self.fraction = 1.0
        self.busy = False
        self._spin = 0
        self.setMinimumSize(190, 190)
        self._timer = QTimer(self, interval=30, timeout=self._tick)

    def set_state(self, level: str, fraction: float = 1.0, busy: bool = False):
        self.level, self.fraction, self.busy = level, max(0.0, min(1.0, fraction)), busy
        self._timer.start() if busy else self._timer.stop()
        self.update()

    def _tick(self):
        self._spin = (self._spin + 6) % 360
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height()) - 12
        r = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        colour = QColor(ACCENT if self.busy else COLOURS[self.level])
        p.setPen(QPen(QColor(LINE), 10, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(r, 0, 360 * 16)
        p.setPen(QPen(colour, 10, Qt.SolidLine, Qt.RoundCap))
        if self.busy and self.fraction <= 0:
            p.drawArc(r, -self._spin * 16, 90 * 16)
        else:
            p.drawArc(r, 90 * 16, -int(360 * 16 * self.fraction))
        inner = r.adjusted(side * .16, side * .16, -side * .16, -side * .16)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#f4f7fa"))
        p.drawEllipse(inner)
        sh = inner.adjusted(inner.width() * .24, inner.height() * .18, -inner.width() * .24, -inner.height() * .16)
        p.setBrush(colour)
        p.drawPath(shield_path(sh))
        p.setPen(QPen(QColor("white"), side * .03, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        cx, cy, s = sh.center().x(), sh.center().y(), sh.width()
        if self.busy:
            f = QFont()
            f.setPixelSize(int(s * .32))
            f.setBold(True)
            p.setFont(f)
            p.drawText(sh, Qt.AlignCenter, f"{int(self.fraction * 100)}%")
        elif self.level == checks.GOOD:
            p.drawPolyline([QRectF(cx - s * .2, cy, 0, 0).topLeft(), QRectF(cx - s * .05, cy + s * .16, 0, 0).topLeft(),
                            QRectF(cx + s * .22, cy - s * .16, 0, 0).topLeft()])
        else:
            p.drawLine(int(cx), int(cy - s * .22), int(cx), int(cy + s * .06))
            p.drawPoint(int(cx), int(cy + s * .2))
        p.end()


class ModuleTile(QFrame):
    """One protection on the dashboard: shield icon, name, one-line status."""

    def __init__(self, name: str):
        super().__init__()
        self.setObjectName("Tile")
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignCenter)
        self.name = QLabel(name)
        self.name.setAlignment(Qt.AlignCenter)
        self.name.setStyleSheet("font-weight: 600;")
        self.name.setWordWrap(True)  # 0.2.1: long names (Real-time protection) wrap instead of being cut off
        self.state = QLabel("Checking…")
        self.state.setObjectName("Muted")
        self.state.setAlignment(Qt.AlignCenter)
        self.state.setWordWrap(True)
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 12, 10, 10)
        v.addStretch(1)
        v.addWidget(self.icon)
        v.addWidget(self.name)
        v.addWidget(self.state)
        v.addStretch(1)
        self.setMinimumWidth(130)
        self.set(checks.UNKNOWN, "Checking…")

    def set(self, level: str, text: str):
        self.icon.setPixmap(shield_icon(COLOURS[level], 52, MARKS[level]))
        self.state.setText(text)
        self.setToolTip(text)


def table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.horizontalHeader().setStretchLastSection(True)
    t.setShowGrid(False)
    t.setWordWrap(False)
    t.setTextElideMode(Qt.ElideMiddle)
    return t


def cell(text: str, data=None, colour: str | None = None, check: bool | None = None) -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    it.setToolTip(text)
    if data is not None:
        it.setData(Qt.UserRole, data)
    if colour:
        it.setForeground(QColor(colour))
    if check is not None:
        it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
        it.setCheckState(Qt.Checked if check else Qt.Unchecked)
    return it


def page(title: str, subtitle: str = "") -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(26, 22, 26, 22)
    v.setSpacing(12)
    h = QLabel(title)
    h.setObjectName("H1")
    v.addWidget(h)
    if subtitle:
        s = QLabel(subtitle)
        s.setObjectName("Muted")
        s.setWordWrap(True)
        v.addWidget(s)
    return w, v


# ------------------------------------------------------------------ main window
class Window(QMainWindow):
    def __init__(self, results=None, start_scan: list[str] | None = None):
        super().__init__()
        self.setWindowTitle("Future Shield")
        self.setWindowIcon(QIcon.fromTheme("future-shield", QIcon(shield_icon(ACCENT, 64))))
        self.resize(1120, 720)
        self.setStyleSheet(QSS)
        self.settings = tools.load_settings()
        self.statuses: list[checks.Status] = []
        self.job: scanner.ScanJob | None = None
        self.result: scanner.ScanResult | None = None

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._sidebar())
        self.stack = QStackedWidget()
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self.pages = {}
        for key, builder in (("dashboard", self._dashboard), ("scan", self._scan_page), ("vault", self._vault_page),
                             ("tools", self._tools_page), ("protection", self._protection_page),
                             ("web", self._web_page), ("history", self._history_page), ("settings", self._settings_page)):
            w = builder()
            self.pages[key] = w
            self.stack.addWidget(w)
        self.go("dashboard")
        if results is not None:
            self.show_status(results)
        else:
            self.refresh_status()
        self.refresh_vault()
        if start_scan:
            QTimer.singleShot(200, lambda: self.start_scan("custom", [Path(p) for p in start_scan]))

    # ============================================================ sidebar
    def _sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(210)
        v = QVBoxLayout(side)
        v.setContentsMargins(0, 16, 0, 12)
        v.setSpacing(2)
        logo = QHBoxLayout()
        logo.setContentsMargins(16, 0, 0, 14)
        ic = QLabel()
        ic.setPixmap(shield_icon(ACCENT, 34))
        name = QLabel("<b>Future Shield</b><br><span style='color:#8b98a8'>Security</span>")
        logo.addWidget(ic)
        logo.addWidget(name, 1)
        v.addLayout(logo)
        self.nav = {}
        group = QButtonGroup(self)
        for key, label, glyph in (("dashboard", "Dashboard", "⌂"), ("scan", "Scan", "⟳"), ("vault", "Vault", "▣"),
                                  ("tools", "Removal tools", "✚"), ("protection", "Protection", "⛨"),
                                  ("web", "Web protection", "◎"), ("history", "History", "☰"), ("settings", "Settings", "⚙")):
            b = QPushButton(f"{glyph}    {label}")
            b.setObjectName("Nav")
            b.setCheckable(True)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(lambda _c=False, k=key: self.go(k))
            group.addButton(b)
            v.addWidget(b)
            self.nav[key] = b
        v.addStretch(1)
        self.side_status = QLabel()
        self.side_status.setObjectName("Muted")
        self.side_status.setWordWrap(True)
        self.side_status.setContentsMargins(16, 0, 12, 4)
        v.addWidget(self.side_status)
        ver = QLabel(f"Version {__version__}")
        ver.setObjectName("Muted")
        ver.setContentsMargins(16, 0, 0, 0)
        v.addWidget(ver)
        return side

    def go(self, key: str):
        self.nav[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])
        if key == "history":
            self.refresh_history()
        elif key == "vault":
            self.refresh_vault()
        elif key == "web":
            self.refresh_web()

    # ============================================================ dashboard
    def _dashboard(self) -> QWidget:
        w, v = page("Dashboard")
        panel = QFrame()
        panel.setObjectName("Panel")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(22, 18, 22, 18)
        top = QHBoxLayout()
        self.headline = QLabel("Checking your PC…")
        self.headline.setObjectName("H2")
        top.addWidget(self.headline, 1)
        recheck = QPushButton("Check again")
        recheck.clicked.connect(self.refresh_status)
        top.addWidget(recheck)
        pv.addLayout(top)
        row = QHBoxLayout()
        row.setSpacing(14)
        self.tiles = {}
        left, right = ["Antivirus", "Real-time protection"], ["Firewall", "App protection", "Updates"]
        for name in left:
            self.tiles[name] = ModuleTile(name)
            row.addWidget(self.tiles[name])
        centre = QVBoxLayout()
        self.ring = StatusRing()
        centre.addWidget(self.ring, 1)
        self.ring_text = QLabel("")
        self.ring_text.setAlignment(Qt.AlignCenter)
        self.ring_text.setObjectName("Muted")
        centre.addWidget(self.ring_text)
        row.addLayout(centre, 2)
        for name in right:
            self.tiles[name] = ModuleTile(name)
            row.addWidget(self.tiles[name])
        pv.addLayout(row, 1)
        panel.setMaximumHeight(380)
        v.addWidget(panel, 1)

        row2 = QHBoxLayout()
        row2.setSpacing(14)
        for name in ("Secure Boot", "Disk encryption"):
            self.tiles[name] = ModuleTile(name)
            row2.addWidget(self.tiles[name])
        self.vault_tile = ModuleTile("Vault")
        self.vault_tile.mousePressEvent = lambda _e: self.go("vault")
        row2.addWidget(self.vault_tile)
        self.last_tile = ModuleTile("Last scan")
        row2.addWidget(self.last_tile)
        v.addLayout(row2)

        bar = QFrame()
        bar.setObjectName("Panel")
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(16, 12, 16, 12)
        quick = QPushButton("Quick scan")
        quick.setObjectName("Primary")
        quick.clicked.connect(lambda: self.start_scan("quick"))
        bh.addWidget(quick)
        self.dash_scan_text = QLabel("")
        self.dash_scan_text.setObjectName("Muted")
        bh.addWidget(self.dash_scan_text, 1, Qt.AlignCenter)
        full = QPushButton("Full scan")
        full.clicked.connect(lambda: self.start_scan("full"))
        bh.addWidget(full)
        custom = QPushButton("Scan a folder…")
        custom.clicked.connect(self.choose_custom_scan)
        bh.addWidget(custom)
        v.addWidget(bar)
        self._update_last_scan()
        return w

    def refresh_status(self):
        self.headline.setText("Checking your PC…")
        self.ring.set_state(checks.UNKNOWN, 0, busy=True)
        self.status_worker = Worker(checks.run_all)
        self.status_worker.done.connect(self.show_status)
        self.status_worker.start()

    def show_status(self, results):
        if isinstance(results, Exception):
            self.headline.setText(f"Check failed: {results}")
            self.ring.set_state(checks.UNKNOWN)
            return
        self.statuses = results
        for s in results:
            if s.name in self.tiles:
                self.tiles[s.name].set(s.level, s.message)
        level = checks.overall(results)
        problems = [s for s in results if s.level in (checks.BAD, checks.WARN)]
        self.headline.setText(HEADLINES[level])
        self.headline.setStyleSheet(f"color: {COLOURS[level]};")
        if not self.job:
            self.ring.set_state(level)
            self.ring_text.setText("All protections are on" if not problems else
                                   f"{len(problems)} item{'s' if len(problems) != 1 else ''} to look at — see Protection")
        self.side_status.setText(f"<span style='color:{COLOURS[level]}'>●</span> {HEADLINES[level]}")
        self._fill_protection()

    def _update_last_scan(self):
        rec = tools.last_scan()
        if not rec:
            self.last_tile.set(checks.WARN, "No scan yet — run a quick scan")
            self.dash_scan_text.setText("You haven't scanned this PC yet.")
            return
        n = rec.get("threats", 0)
        old = time.time() - rec["time"] > 8 * 86400
        level = checks.BAD if n and rec.get("unresolved") else checks.WARN if old else checks.GOOD
        txt = f"{(rec.get('scan') or 'Last').title()} scan {human_time(rec['time'])}: " + \
              (f"{n} threat{'s' if n != 1 else ''}" if n else "no threats")
        self.last_tile.set(level, txt)
        self.dash_scan_text.setText(txt)

    # ============================================================ scanning
    def _scan_page(self) -> QWidget:
        w, v = page("Scan", "Look for viruses, trojans, ransomware and other malware with ClamAV. "
                            "Threats you choose go to the Vault, where they can't do any harm.")
        choose = QHBoxLayout()
        for kind, label, tip in (("quick", "Quick scan", "Downloads, Desktop, Documents, startup folders and temporary files"),
                                 ("full", "Full scan", "Your whole home folder, USB drives, /opt, /usr/local and temporary files"),
                                 ("custom", "Custom scan…", "Choose a folder or file")):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.setObjectName("Primary" if kind == "quick" else "")
            b.clicked.connect(lambda _c=False, k=kind: self.choose_custom_scan() if k == "custom" else self.start_scan(k))
            choose.addWidget(b)
        choose.addStretch(1)
        self.cancel_btn = QPushButton("Stop scan")
        self.cancel_btn.setObjectName("Danger")
        self.cancel_btn.hide()
        self.cancel_btn.clicked.connect(self.cancel_scan)
        choose.addWidget(self.cancel_btn)
        v.addLayout(choose)
        self.scan_title = QLabel("Ready to scan.")
        self.scan_title.setObjectName("H2")
        v.addWidget(self.scan_title)
        self.scan_bar = QProgressBar()
        self.scan_bar.setRange(0, 1000)
        self.scan_bar.setValue(0)
        v.addWidget(self.scan_bar)
        self.scan_file = QLabel("")
        self.scan_file.setObjectName("Muted")
        v.addWidget(self.scan_file)
        self.threat_table = table(["", "Threat", "File", "Risk", "Result"])
        self.threat_table.setColumnWidth(0, 28)
        self.threat_table.setColumnWidth(1, 230)
        self.threat_table.setColumnWidth(2, 380)
        self.threat_table.setColumnWidth(3, 70)
        v.addWidget(self.threat_table, 1)
        acts = QHBoxLayout()
        self.to_vault_btn = QPushButton("Move to Vault")
        self.to_vault_btn.setObjectName("Primary")
        self.to_vault_btn.clicked.connect(lambda: self.act_on_threats("vault"))
        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setObjectName("Danger")
        self.delete_btn.clicked.connect(lambda: self.act_on_threats("delete"))
        self.allow_btn = QPushButton("Allow (not a threat)")
        self.allow_btn.clicked.connect(lambda: self.act_on_threats("allow"))
        for b in (self.to_vault_btn, self.delete_btn, self.allow_btn):
            b.setEnabled(False)
            acts.addWidget(b)
        acts.addStretch(1)
        self.scan_summary = QLabel("")
        self.scan_summary.setObjectName("Muted")
        acts.addWidget(self.scan_summary)
        v.addLayout(acts)
        return w

    def choose_custom_scan(self):
        menu = QMenu(self)
        menu.addAction("Scan a folder…", lambda: self._pick(folder=True))
        menu.addAction("Scan files…", lambda: self._pick(folder=False))
        menu.exec(self.cursor().pos())

    def _pick(self, folder: bool):
        start = str(Path.home() / "Downloads")
        if folder:
            d = QFileDialog.getExistingDirectory(self, "Folder to scan", start)
            paths = [d] if d else []
        else:
            paths, _ = QFileDialog.getOpenFileNames(self, "Files to scan", start)
        if paths:
            self.start_scan("custom", [Path(p) for p in paths])

    def start_scan(self, kind: str, targets: list[Path] | None = None):
        if self.job:
            self.go("scan")
            return
        targets = targets or (scanner.QUICK_TARGETS if kind == "quick" else scanner.FULL_TARGETS)
        self.go("scan")
        self.threat_table.setRowCount(0)
        self.scan_summary.setText("")
        for b in (self.to_vault_btn, self.delete_btn, self.allow_btn):
            b.setEnabled(False)
        self.cancel_btn.show()
        self.scan_title.setText(f"{kind.title()} scan: finding files…")
        self.scan_bar.setValue(0)
        self.job = scanner.ScanJob(kind, targets, self.settings["exclusions"], self.settings["allowed_hashes"])
        self.scan_worker = Worker(self.job.run)
        self.job.progress = lambda r, p: self.scan_worker.progress.emit(r, p)
        self.scan_worker.progress.connect(self._scan_progress)
        self.scan_worker.done.connect(self._scan_done)
        self.scan_worker.start()
        self.ring.set_state(checks.UNKNOWN, 0, busy=True)

    def _scan_progress(self, r: scanner.ScanResult, path: str):
        frac = r.files_scanned / r.files_total if r.files_total else 0
        self.scan_bar.setValue(int(frac * 1000))
        if r.files_total:
            self.scan_title.setText(f"{r.kind.title()} scan: {r.files_scanned:,} of {r.files_total:,} files"
                                    f" · {len(r.threats)} threat{'s' if len(r.threats) != 1 else ''}")
        self.scan_file.setText(path)
        self.ring.set_state(checks.UNKNOWN, frac, busy=True)
        self.ring_text.setText(f"Scanning… {int(frac * 100)}%")
        self.dash_scan_text.setText(self.scan_title.text())
        if self.threat_table.rowCount() != len(r.threats):
            self._fill_threats(r.threats)

    def _fill_threats(self, threats: list[scanner.Threat]):
        t = self.threat_table
        t.setRowCount(len(threats))
        for i, th in enumerate(threats):
            colour = {"High": "#e5534b", "Medium": "#e8a23a", "Low": "#8b98a8"}[th.severity]
            t.setItem(i, 0, cell("", data=i, check=not th.action))
            t.setItem(i, 1, cell(th.name, colour=colour))
            t.setItem(i, 2, cell(th.path))
            t.setItem(i, 3, cell(th.severity, colour=colour))
            t.setItem(i, 4, cell(th.action or "Waiting for you",
                                 colour="#2ea86b" if th.action in ("Moved to Vault", "Deleted", "Allowed") else None))

    def cancel_scan(self):
        if self.job:
            self.job.cancel()
            self.scan_title.setText("Stopping…")

    def _scan_done(self, r):
        self.job = None
        self.cancel_btn.hide()
        self.scan_file.setText("")
        if isinstance(r, Exception):
            self.scan_title.setText(f"The scan could not run: {r}")
            self.show_status(self.statuses) if self.statuses else self.refresh_status()
            return
        self.result = r
        self.scan_bar.setValue(1000 if not r.cancelled else self.scan_bar.value())
        n = len(r.threats)
        mins, secs = divmod(int(r.seconds), 60)
        dur = f"{mins} min {secs} s" if mins else f"{secs} s"
        if r.cancelled:
            self.scan_title.setText(f"Scan stopped after {r.files_scanned:,} files.")
        elif n:
            self.scan_title.setText(f"{n} threat{'s' if n != 1 else ''} found in {r.files_scanned:,} files.")
            self.scan_title.setStyleSheet(f"color: {COLOURS[checks.BAD]};")
        else:
            self.scan_title.setText(f"No threats found. {r.files_scanned:,} files scanned in {dur}.")
            self.scan_title.setStyleSheet(f"color: {COLOURS[checks.GOOD]};")
        self.scan_summary.setText(f"{r.files_scanned:,} files · {dur} · engine: {r.engine or '—'}"
                                  + (f" · {len(r.errors)} could not be read" if r.errors else ""))
        self._fill_threats(r.threats)
        for b in (self.to_vault_btn, self.delete_btn, self.allow_btn):
            b.setEnabled(bool(n))
        tools.log_event("scan", self.scan_title.text(), scan=r.kind, threats=n, unresolved=n,
                        files=r.files_scanned, cancelled=r.cancelled, targets=r.targets[:10],
                        found=[{"path": t.path, "name": t.name} for t in r.threats[:50]])
        self._update_last_scan()
        self.show_status(self.statuses) if self.statuses else self.refresh_status()
        if n:
            self.ring.set_state(checks.BAD)
            self.ring_text.setText(f"{n} threat{'s' if n != 1 else ''} need your decision — see Scan")
            QApplication.alert(self)

    def _checked_threats(self) -> list[scanner.Threat]:
        if not self.result:
            return []
        out = []
        for i in range(self.threat_table.rowCount()):
            it = self.threat_table.item(i, 0)
            if it and it.checkState() == Qt.Checked and not self.result.threats[i].action:
                out.append(self.result.threats[i])
        return out

    def act_on_threats(self, how: str):
        chosen = self._checked_threats()
        if not chosen:
            QMessageBox.information(self, "Future Shield", "Tick the threats you want to deal with first.")
            return
        if how == "delete":
            if QMessageBox.warning(self, "Delete threats",
                                   f"Delete {len(chosen)} file{'s' if len(chosen) != 1 else ''} for good?\n\n"
                                   "Deleted files can't be brought back. Move to Vault keeps a safe copy instead.",
                                   QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
                return
        if how == "allow":
            if QMessageBox.question(self, "Allow files",
                                    "Only allow files you trust completely. Future Shield will stop reporting "
                                    "these exact files (by their fingerprint).") != QMessageBox.Yes:
                return
            from .vault import sha256_file
            for th in chosen:
                try:
                    h = sha256_file(Path(th.path))
                    if h not in self.settings["allowed_hashes"]:
                        self.settings["allowed_hashes"].append(h)
                    th.action = "Allowed"
                except OSError as exc:
                    th.action = f"Failed: {exc.strerror}"
            tools.save_settings(self.settings)
            tools.log_event("allow", f"Allowed {len(chosen)} file(s)", files=[t.path for t in chosen])
            self._after_action()
            return
        self.setEnabled(False)
        results = []
        for threat_name in sorted({t.name for t in chosen}):
            paths = [t.path for t in chosen if t.name == threat_name]
            if how == "vault":
                res = privileged.call("vault-add", "--threat", threat_name, *paths)
            else:
                res = privileged.call("delete", *paths)
            results.append(res)
            if res.get("cancelled"):
                break
            failed = {f["path"]: f["error"] for f in res.get("failed", [])}
            for t in chosen:
                if t.name == threat_name:
                    if res.get("cancelled"):
                        continue
                    t.action = f"Failed: {failed[t.path]}" if t.path in failed else \
                        ("Moved to Vault" if how == "vault" else "Deleted")
        self.setEnabled(True)
        errs = [r.get("error") for r in results if not r.get("ok") and r.get("error")]
        done = [t for t in chosen if t.action in ("Moved to Vault", "Deleted")]
        tools.log_event("vault" if how == "vault" else "delete",
                        f"{'Moved' if how == 'vault' else 'Deleted'} {len(done)} threat(s)"
                        + (" to the Vault" if how == "vault" else ""), files=[t.path for t in done])
        if errs:
            QMessageBox.warning(self, "Future Shield", "\n".join(errs)[:1500])
        self._after_action()
        self.refresh_vault()

    def _after_action(self):
        if self.result:
            self._fill_threats(self.result.threats)
            left = sum(1 for t in self.result.threats if not t.action or t.action.startswith("Failed"))
            hist = tools.history()
            if hist and hist[0].get("kind") != "scan":
                pass
            if left == 0:
                self.scan_title.setText("All threats have been dealt with.")
                self.scan_title.setStyleSheet(f"color: {COLOURS[checks.GOOD]};")
                self.ring.set_state(checks.overall(self.statuses) if self.statuses else checks.GOOD)
                self._mark_resolved()
            self._update_last_scan()

    def _mark_resolved(self):
        # record that the latest scan's threats are handled, so the dashboard turns green again
        tools.log_event("scan", "Threats from the last scan were dealt with", scan=self.result.kind if self.result else "",
                        threats=len(self.result.threats) if self.result else 0, unresolved=0,
                        files=self.result.files_scanned if self.result else 0, cancelled=False)

    # ============================================================ vault
    def _vault_page(self) -> QWidget:
        w, v = page("Vault", "Files in the Vault are locked away and scrambled, so they can't run or spread. "
                             "Restore a file only if you are sure it is safe.")
        self.vault_info = QLabel("")
        self.vault_info.setObjectName("Muted")
        v.addWidget(self.vault_info)
        self.vault_table = table(["", "File", "Threat", "Was in", "Moved to Vault", "Size"])
        self.vault_table.setColumnWidth(0, 28)
        self.vault_table.setColumnWidth(1, 200)
        self.vault_table.setColumnWidth(2, 210)
        self.vault_table.setColumnWidth(3, 260)
        self.vault_table.setColumnWidth(4, 150)
        v.addWidget(self.vault_table, 1)
        row = QHBoxLayout()
        for label, slot, obj in (("Restore", lambda: self.vault_action("restore"), ""),
                                 ("Restore to…", lambda: self.vault_action("restore-to"), ""),
                                 ("Scan again", lambda: self.vault_action("rescan"), ""),
                                 ("Delete for good", lambda: self.vault_action("delete"), "Danger")):
            b = QPushButton(label)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        empty = QPushButton("Empty the Vault")
        empty.setObjectName("Danger")
        empty.clicked.connect(lambda: self.vault_action("empty"))
        row.addWidget(empty)
        v.addLayout(row)
        return w

    def refresh_vault(self):
        items = privileged.vault_items()
        self.vault_items = items
        t = self.vault_table
        t.setRowCount(len(items))
        for i, it in enumerate(items):
            p = Path(it["original_path"])
            t.setItem(i, 0, cell("", data=it["id"], check=False))
            t.setItem(i, 1, cell(p.name))
            t.setItem(i, 2, cell(it["threat"], colour="#e8a23a"))
            t.setItem(i, 3, cell(str(p.parent)))
            t.setItem(i, 4, cell(human_time(it["added"])))
            t.setItem(i, 5, cell(tools.human_size(it["size"])))
        total = sum(i["size"] for i in items)
        self.vault_info.setText(f"{len(items)} item{'s' if len(items) != 1 else ''} in the Vault · {tools.human_size(total)}"
                                if items else "The Vault is empty.")
        self.vault_tile.set(checks.GOOD if not items else checks.WARN,
                            "Empty" if not items else f"{len(items)} locked away · {tools.human_size(total)}")

    def _vault_selected(self) -> list[dict]:
        out = []
        for i in range(self.vault_table.rowCount()):
            it = self.vault_table.item(i, 0)
            if it.checkState() == Qt.Checked or self.vault_table.item(i, 1).isSelected():
                out.append(self.vault_items[i])
        return out

    def vault_action(self, how: str):
        chosen = self.vault_items if how == "empty" else self._vault_selected()
        if not chosen:
            QMessageBox.information(self, "Vault", "Tick or select a Vault item first." if how != "empty"
                                    else "The Vault is already empty.")
            return
        names = "\n".join(Path(c["original_path"]).name for c in chosen[:10]) + ("\n…" if len(chosen) > 10 else "")
        if how in ("delete", "empty"):
            if QMessageBox.warning(self, "Delete for good", f"Delete these {len(chosen)} item(s) permanently?\n\n{names}",
                                   QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
                return
            res = privileged.call("vault-delete", *[c["id"] for c in chosen])
            tools.log_event("vault-delete", f"Deleted {len(chosen)} item(s) from the Vault")
        elif how in ("restore", "restore-to"):
            if QMessageBox.warning(self, "Restore", "These files were found to be malware. Restoring puts a working "
                                   f"copy back on your PC.\n\n{names}\n\nRestore anyway?",
                                   QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
                return
            res = {"ok": True}
            for c in chosen:
                args = ["vault-restore", c["id"]]
                if how == "restore-to":
                    dest, _ = QFileDialog.getSaveFileName(self, "Restore to", str(Path.home() / Path(c["original_path"]).name))
                    if not dest:
                        continue
                    args += ["--dest", dest]
                res = privileged.call(*args)
                if not res.get("ok"):
                    break
                tools.log_event("restore", f"Restored {Path(c['original_path']).name} from the Vault",
                                path=res.get("restored"))
        else:  # rescan
            lines = []
            for c in chosen:
                res = privileged.call("vault-rescan", c["id"])
                if not res.get("ok"):
                    break
                lines.append(f"{Path(c['original_path']).name}: " +
                             (f"still infected ({res['threat']})" if res.get("still_infected") else
                              "no longer detected — it may have been a false alarm"))
            if res.get("ok"):
                QMessageBox.information(self, "Scan again", "\n".join(lines))
        if not res.get("ok") and not res.get("cancelled"):
            QMessageBox.warning(self, "Vault", res.get("error", "That didn't work."))
        self.refresh_vault()

    # ============================================================ removal tools
    def _tools_page(self) -> QWidget:
        w, v = page("Removal tools", "Extra tools for cleaning up after malware or a suspicious program.")
        grid = QGridLayout()
        grid.setSpacing(14)
        tiles = [
            ("Rootkit check", "Look for hidden rootkits and changed system programs (rkhunter). Takes a few minutes.",
             "Run check", self.run_rkhunter),
            ("Startup programs", "See everything that starts when you log in, and switch off anything you don't trust.",
             "Review", lambda: self.tool_stack.setCurrentIndex(1)),
            ("Browser extensions", "Find and remove extensions that can read your browsing or redirect your searches.",
             "Review", lambda: self.tool_stack.setCurrentIndex(2)),
            ("Junk cleaner", "Clear caches, temporary files and the Trash, where malware likes to hide.",
             "Review", lambda: self.tool_stack.setCurrentIndex(3)),
            ("Update virus definitions", "Get the newest virus definitions now instead of waiting for the hourly update.",
             "Update now", self.update_definitions),
            ("Suspicious activity", "Look for hidden miners, harmful lines in login files, bad scheduled tasks and fake file types.",
             "Check now", lambda: self.tool_stack.setCurrentIndex(4)),
            ("Scan USB drives", "Scan every USB stick and external drive that is plugged in.",
             "Scan drives", lambda: self.start_scan("custom", [p for p in Path("/media").glob("*/*") if p.is_dir()]
                                                    or [Path("/media")])),
        ]
        for i, (title, desc, btn, slot) in enumerate(tiles):
            f = QFrame()
            f.setObjectName("Tile")
            fv = QVBoxLayout(f)
            t = QLabel(title)
            t.setObjectName("H2")
            d = QLabel(desc)
            d.setObjectName("Muted")
            d.setWordWrap(True)
            b = QPushButton(btn)
            b.clicked.connect(slot)
            fv.addWidget(t)
            fv.addWidget(d, 1)
            fv.addWidget(b, 0, Qt.AlignLeft)
            grid.addWidget(f, i // 4, i % 4)
        v.addLayout(grid)
        self.tool_stack = QStackedWidget()
        self.tool_stack.addWidget(QWidget())
        self.tool_stack.addWidget(self._startup_panel())
        self.tool_stack.addWidget(self._extensions_panel())
        self.tool_stack.addWidget(self._junk_panel())
        self.tool_stack.addWidget(self._suspicious_panel())
        self.tool_stack.currentChanged.connect(self._tool_panel_shown)
        v.addWidget(self.tool_stack, 1)
        return w

    def _tool_panel_shown(self, i):
        if i == 1:
            self.refresh_startup()
        elif i == 2:
            self.refresh_extensions()
        elif i == 3:
            self.refresh_junk()
        elif i == 4:
            self.refresh_suspicious()

    def _startup_panel(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        self.startup_table = table(["On", "Name", "Runs", "From", "Warning"])
        self.startup_table.setColumnWidth(0, 40)
        self.startup_table.setColumnWidth(1, 180)
        self.startup_table.setColumnWidth(2, 330)
        self.startup_table.setColumnWidth(3, 150)
        self.startup_table.itemChanged.connect(self._startup_toggled)
        v.addWidget(self.startup_table)
        note = QLabel("Untick to stop a program starting at login. Nothing is deleted, so you can switch it back on.")
        note.setObjectName("Muted")
        v.addWidget(note)
        return w

    def refresh_startup(self):
        self.startup_items = tools.startup_items()
        t = self.startup_table
        t.blockSignals(True)
        t.setRowCount(len(self.startup_items))
        for i, s in enumerate(self.startup_items):
            t.setItem(i, 0, cell("", data=i, check=s.enabled))
            t.setItem(i, 1, cell(s.name))
            t.setItem(i, 2, cell(s.command))
            t.setItem(i, 3, cell(s.source))
            t.setItem(i, 4, cell(s.suspicious, colour="#e5534b" if s.suspicious else None))
        t.blockSignals(False)

    def _startup_toggled(self, it: QTableWidgetItem):
        if it.column() != 0:
            return
        s = self.startup_items[it.data(Qt.UserRole)]
        on = it.checkState() == Qt.Checked
        try:
            tools.set_startup_enabled(s, on)
            tools.log_event("startup", f"{'Turned on' if on else 'Turned off'} startup item {s.name}", path=s.path)
        except Exception as exc:
            QMessageBox.warning(self, "Startup programs", f"Could not change {s.name}: {exc}")
            self.refresh_startup()

    def _extensions_panel(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        self.ext_table = table(["", "Extension", "Browser", "Version", "Can do"])
        self.ext_table.setColumnWidth(0, 28)
        self.ext_table.setColumnWidth(1, 230)
        self.ext_table.setColumnWidth(2, 130)
        self.ext_table.setColumnWidth(3, 80)
        v.addWidget(self.ext_table)
        row = QHBoxLayout()
        rm = QPushButton("Remove ticked extensions")
        rm.setObjectName("Danger")
        rm.clicked.connect(self.remove_extensions)
        row.addWidget(rm)
        note = QLabel("Close the browser first. Extensions installed by Future OS (like uBlock Origin Lite) are kept.")
        note.setObjectName("Muted")
        row.addWidget(note, 1)
        v.addLayout(row)
        return w

    def refresh_extensions(self):
        self.policy_ids = tools.policy_extension_ids()
        self.exts = tools.browser_extensions()
        t = self.ext_table
        t.setRowCount(len(self.exts))
        for i, e in enumerate(self.exts):
            managed = e.id in self.policy_ids
            t.setItem(i, 0, cell("", data=i, check=False))
            t.setItem(i, 1, cell(e.name + ("  (Future OS)" if managed else "")))
            t.setItem(i, 2, cell(e.browser))
            t.setItem(i, 3, cell(e.version))
            t.setItem(i, 4, cell(e.risky or "Nothing unusual", colour="#e8a23a" if e.risky and not managed else None))
        if not self.exts:
            t.setRowCount(1)
            t.setItem(0, 1, cell("No browser extensions found."))

    def remove_extensions(self):
        chosen = [self.exts[i] for i in range(self.ext_table.rowCount())
                  if self.ext_table.item(i, 0) and self.ext_table.item(i, 0).checkState() == Qt.Checked]
        if not chosen:
            return
        errs = []
        for e in chosen:
            try:
                tools.remove_extension(e, self.policy_ids)
                tools.log_event("extension", f"Removed browser extension {e.name}", id=e.id)
            except Exception as exc:
                errs.append(f"{e.name}: {exc}")
        if errs:
            QMessageBox.warning(self, "Browser extensions", "\n".join(errs))
        self.refresh_extensions()

    def _junk_panel(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        self.junk_table = table(["", "What", "Where", "Size"])
        self.junk_table.setColumnWidth(0, 28)
        self.junk_table.setColumnWidth(1, 200)
        self.junk_table.setColumnWidth(2, 360)
        v.addWidget(self.junk_table)
        b = QPushButton("Clean ticked items")
        b.setObjectName("Primary")
        b.clicked.connect(self.clean_junk)
        v.addWidget(b, 0, Qt.AlignLeft)
        return w

    def refresh_junk(self):
        self.junk = tools.junk_locations()
        t = self.junk_table
        t.setRowCount(len(self.junk))
        for i, (name, p) in enumerate(self.junk):
            size = tools.folder_size(p, only_owner=str(p) == "/tmp") if p.exists() else 0
            t.setItem(i, 0, cell("", data=i, check=size > 0 and name != "Trash"))
            t.setItem(i, 1, cell(name))
            t.setItem(i, 2, cell(str(p)))
            t.setItem(i, 3, cell(tools.human_size(size)))

    def clean_junk(self):
        freed = 0
        for i in range(self.junk_table.rowCount()):
            if self.junk_table.item(i, 0).checkState() == Qt.Checked:
                name, p = self.junk[i]
                if p.exists():
                    freed += tools.clean_folder(p, only_owner=str(p) == "/tmp",
                                                older_than_s=3600 if str(p) == "/tmp" else 0)
        tools.log_event("clean", f"Junk cleaner freed {tools.human_size(freed)}")
        QMessageBox.information(self, "Junk cleaner", f"Freed {tools.human_size(freed)}.")
        self.refresh_junk()

    def _suspicious_panel(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        self.sus_table = table(["", "What", "Where", "Why it looks bad"])
        self.sus_table.setColumnWidth(0, 28)
        self.sus_table.setColumnWidth(1, 330)
        self.sus_table.setColumnWidth(2, 260)
        v.addWidget(self.sus_table)
        row = QHBoxLayout()
        b = QPushButton("Fix ticked items")
        b.setObjectName("Primary")
        b.clicked.connect(self.fix_suspicious)
        row.addWidget(b)
        note = QLabel("Programs are stopped, login-file and cron lines are switched off (a backup is kept), "
                      "fake downloads go to the Vault.")
        note.setObjectName("Muted")
        row.addWidget(note, 1)
        v.addLayout(row)
        return w

    def refresh_suspicious(self):
        self.findings = tools.suspicious_activity()
        t = self.sus_table
        t.setRowCount(max(1, len(self.findings)))
        if not self.findings:
            t.setItem(0, 1, cell("Nothing suspicious found.", colour=COLOURS[checks.GOOD]))
            for c in (0, 2, 3):
                t.setItem(0, c, cell(""))
            return
        labels = {"process": "Running program", "shell": "Login file", "cron": "Scheduled task", "download": "Download"}
        for i, f in enumerate(self.findings):
            t.setItem(i, 0, cell("", data=i, check=True))
            t.setItem(i, 1, cell(f"{labels[f.kind]}: {f.detail}"))
            t.setItem(i, 2, cell(f.where))
            t.setItem(i, 3, cell(f.why, colour="#e5534b"))

    def fix_suspicious(self):
        chosen = [self.findings[i] for i in range(self.sus_table.rowCount())
                  if self.findings and self.sus_table.item(i, 0).checkState() == Qt.Checked]
        if not chosen:
            return
        errs, done = [], 0
        downloads = [f.ref["path"] for f in chosen if f.kind == "download"]
        for f in chosen:
            try:
                if f.kind == "process":
                    if f.ref["mine"]:
                        tools.stop_process(f)
                    else:
                        res = privileged.call("kill", str(f.ref["pid"]))
                        if not res.get("ok"):
                            raise RuntimeError(res.get("error", "not stopped"))
                elif f.kind == "shell":
                    tools.neutralise_shell_line(f)
                elif f.kind == "cron":
                    tools.neutralise_cron_line(f)
                else:
                    continue
                done += 1
            except Exception as exc:
                errs.append(f"{f.where}: {exc}")
        if downloads:
            res = privileged.call("vault-add", "--threat", "Suspicious.FakeFileType", *downloads)
            done += len(res.get("added", []))
            errs += [x["error"] for x in res.get("failed", [])]
            if res.get("error") and not res.get("failed"):
                errs.append(res["error"])
        tools.log_event("suspicious", f"Suspicious activity: fixed {done} item(s)")
        if errs:
            QMessageBox.warning(self, "Suspicious activity", "\n".join(errs)[:1500])
        self.refresh_suspicious()
        self.refresh_vault()

    def run_rkhunter(self):
        self.go("tools")
        dlg = QMessageBox(QMessageBox.Information, "Rootkit check", "Checking for rootkits… this takes a few minutes.",
                          QMessageBox.NoButton, self)
        dlg.setStandardButtons(QMessageBox.NoButton)
        dlg.show()
        self.rk_worker = Worker(privileged.call, "rkhunter")
        self.rk_worker.done.connect(lambda res: self._rk_done(res, dlg))
        self.rk_worker.start()

    def _rk_done(self, res, dlg):
        dlg.done(0)
        if isinstance(res, Exception) or not res.get("ok"):
            if not (isinstance(res, dict) and res.get("cancelled")):
                QMessageBox.warning(self, "Rootkit check", str(res if isinstance(res, Exception) else res.get("error")))
            return
        warnings = res.get("warnings", [])
        tools.log_event("rootkit", "Rootkit check: " + (f"{len(warnings)} warning line(s)" if warnings else "nothing found"))
        d = QDialog(self)
        d.setWindowTitle("Rootkit check")
        d.resize(700, 420)
        lay = QVBoxLayout(d)
        lay.addWidget(QLabel("No rootkits or warnings found." if not warnings else
                             "rkhunter reported the lines below. Many are harmless (for example after updates); "
                             "anything mentioning a rootkit by name needs attention."))
        if warnings:
            txt = QTextEdit()
            txt.setReadOnly(True)
            txt.setPlainText("\n".join(warnings))
            lay.addWidget(txt)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        d.exec()

    def update_definitions(self):
        self.def_worker = Worker(privileged.call, "update-definitions")
        self.def_worker.done.connect(self._defs_done)
        self.def_worker.start()

    def _defs_done(self, res):
        if isinstance(res, dict) and res.get("ok"):
            tools.log_event("definitions", "Virus definitions update started")
            QMessageBox.information(self, "Virus definitions", "Updating. The new definitions are used within a minute.")
            QTimer.singleShot(5000, self.refresh_status)
        elif not (isinstance(res, dict) and res.get("cancelled")):
            QMessageBox.warning(self, "Virus definitions", str(res.get("error") if isinstance(res, dict) else res))

    # ============================================================ protection
    def _protection_page(self) -> QWidget:
        w, v = page("Protection", "Every part of Future OS that keeps you safe, and a button to fix anything that's off.")
        self.prot_box = QVBoxLayout()
        self.prot_box.setSpacing(8)
        holder = QWidget()
        holder.setLayout(self.prot_box)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        v.addWidget(scroll, 1)
        return w

    def _fill_protection(self):
        while self.prot_box.count():
            item = self.prot_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        order = {checks.BAD: 0, checks.WARN: 1, checks.UNKNOWN: 2, checks.GOOD: 3}
        for s in sorted(self.statuses, key=lambda s: order[s.level]):
            f = QFrame()
            f.setObjectName("Tile")
            h = QHBoxLayout(f)
            ic = QLabel()
            ic.setPixmap(shield_icon(COLOURS[s.level], 40, MARKS[s.level]))
            h.addWidget(ic)
            tv = QVBoxLayout()
            tv.addWidget(QLabel(f"<b>{s.name}</b>"))
            m = QLabel(s.message)
            m.setObjectName("Muted")
            m.setWordWrap(True)
            tv.addWidget(m)
            h.addLayout(tv, 1)
            if s.fix_command:
                b = QPushButton(s.fix)
                b.clicked.connect(lambda _c=False, st=s: self.fix(st))
                h.addWidget(b)
            elif s.fix:
                tip = QLabel(s.fix)
                tip.setObjectName("Muted")
                h.addWidget(tip)
            self.prot_box.addWidget(f)
        self.prot_box.addStretch(1)

    def fix(self, status):
        import subprocess
        subprocess.run(["pkexec", *status.fix_command])   # the system's own administrator prompt
        tools.log_event("fix", f"Fixed: {status.name}")
        self.refresh_status()

    # ============================================================ web protection
    def _web_page(self) -> QWidget:
        w, v = page("Web protection",
                    "What Future Shield blocked in Future Browser: adverts, trackers, social widgets and "
                    "dangerous sites, plus downloads it checked.")
        top = QHBoxLayout()
        self.web_updated = QLabel("")
        self.web_updated.setObjectName("Muted")
        self.web_updated.setWordWrap(True)  # long messages wrap instead of making the window wider than the screen
        top.addWidget(self.web_updated, 1)
        again = QPushButton("Refresh")
        again.clicked.connect(self.refresh_web)
        top.addWidget(again)
        rep = QPushButton("Open full report and switches")
        rep.setObjectName("Primary")
        rep.setToolTip("Opens the Future Shield report in Future Browser, where you can turn each kind of blocking on or off.")
        rep.clicked.connect(self.open_web_report)
        top.addWidget(rep)
        v.addLayout(top)

        row = QHBoxLayout()
        row.setSpacing(14)
        self.web_tiles = {}
        for key, name in (("ads", "Adverts"), ("trackers", "Trackers"), ("social", "Social widgets"),
                          ("dangerous", "Dangerous sites")):
            f = QFrame()
            f.setObjectName("Tile")
            fv = QVBoxLayout(f)
            fv.setContentsMargins(14, 12, 14, 12)
            n = QLabel("–")
            n.setObjectName("H1")
            n.setAlignment(Qt.AlignCenter)
            t = QLabel(name)
            t.setAlignment(Qt.AlignCenter)
            t.setStyleSheet("font-weight: 600;")
            today = QLabel("")
            today.setObjectName("Muted")
            today.setAlignment(Qt.AlignCenter)
            fv.addWidget(n)
            fv.addWidget(t)
            fv.addWidget(today)
            row.addWidget(f)
            self.web_tiles[key] = (n, today)
        v.addLayout(row)

        self.web_off = QLabel("")
        self.web_off.setWordWrap(True)
        self.web_off.setStyleSheet(f"color: {COLOURS[checks.WARN]};")
        self.web_off.hide()
        v.addWidget(self.web_off)

        mid = QHBoxLayout()
        mid.setSpacing(14)
        left = QVBoxLayout()
        h = QLabel("Companies that tried to track you")
        h.setObjectName("H2")
        left.addWidget(h)
        self.web_companies = table(["Company", "Blocked"])
        self.web_companies.setColumnWidth(0, 260)
        left.addWidget(self.web_companies, 1)
        mid.addLayout(left, 1)
        right = QVBoxLayout()
        h = QLabel("Sites where blocking is off")
        h.setObjectName("H2")
        right.addWidget(h)
        self.web_allowed = QListWidget()
        right.addWidget(self.web_allowed, 1)
        mid.addLayout(right, 1)
        v.addLayout(mid, 1)

        h = QLabel("Downloads checked")
        h.setObjectName("H2")
        v.addWidget(h)
        self.web_downloads = table(["When", "File", "From", "Result"])
        for i, wd in enumerate((150, 260, 260)):
            self.web_downloads.setColumnWidth(i, wd)
        v.addWidget(self.web_downloads, 1)
        return w

    WEB_EXTENSION_ID = "fgkdhdkpfnapenhkbjfbgmnmjheoplfo"

    @staticmethod
    def _web_stats_path() -> Path:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        return Path(base) / "future-shield" / "browser.json"

    def refresh_web(self):
        import json
        p = self._web_stats_path()
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError
        except FileNotFoundError:
            d = None
            self.web_updated.setText("Future Browser hasn't sent a report yet. Open Future Browser and browse for a "
                                     "while; the numbers appear here within the hour, or straight away when you "
                                     "open the full report.")
        except (OSError, ValueError):
            d = None
            self.web_updated.setText("The browser report couldn't be read. It will be written again soon.")
        d = d or {}

        def num(x):
            try:
                return int(x)
            except (TypeError, ValueError):
                return 0

        upd = d.get("updated")
        if d:
            when = ""
            if isinstance(upd, (int, float)):
                when = human_time(upd / 1000 if upd > 1e11 else upd)
            elif isinstance(upd, str):
                try:
                    when = human_time(datetime.fromisoformat(upd.replace("Z", "+00:00")).timestamp())
                except ValueError:
                    when = upd
            self.web_updated.setText(f"Last 30 days. Report updated {when}." if when else "Last 30 days.")
        blocked = d.get("blocked") if isinstance(d.get("blocked"), dict) else {}
        today = d.get("today") if isinstance(d.get("today"), dict) else {}
        for key, (n, t) in self.web_tiles.items():
            n.setText(f"{num(blocked.get(key)):,}" if d else "–")
            tk = "protect" if key == "dangerous" else key
            t.setText(f"{num(today.get(tk)):,} today" if d else "")

        names = {"ads": "Adverts", "trackers": "Trackers", "social": "Social widgets", "protect": "Dangerous sites",
                 "dangerous": "Dangerous sites"}
        off = [names.get(str(c), str(c)) for c in (d.get("categories_off") or []) if isinstance(c, str)]
        if off:
            self.web_off.setText("Blocking is turned off for: " + ", ".join(off) +
                                 ". Turn it back on in the full report, under “What to block”.")
            self.web_off.show()
        else:
            self.web_off.hide()

        comps = [c for c in (d.get("top_companies") or []) if isinstance(c, (list, tuple)) and len(c) >= 2]
        t = self.web_companies
        t.setRowCount(len(comps))
        for i, (name, count, *_rest) in enumerate(comps):
            t.setItem(i, 0, cell(str(name)))
            t.setItem(i, 1, cell(f"{num(count):,}"))

        self.web_allowed.clear()
        allowed = [str(s) for s in (d.get("sites_allowed") or [])]
        self.web_allowed.addItems(allowed or (["None: Future Shield is blocking on every site."] if d else []))

        downs = [x for x in (d.get("downloads") or []) if isinstance(x, dict)]
        t = self.web_downloads
        t.setRowCount(len(downs))
        for i, x in enumerate(downs):
            w = x.get("when")
            if isinstance(w, (int, float)):
                w = human_time(w / 1000 if w > 1e11 else w)
            t.setItem(i, 0, cell(str(w or "")))
            t.setItem(i, 1, cell(str(x.get("name", ""))))
            t.setItem(i, 2, cell(str(x.get("from", ""))))
            v = str(x.get("verdict") or "not checked").strip().lower()
            if v == "infected":
                text, colour = "Threat found, blocked", COLOURS[checks.BAD]
            elif v == "clean":
                text, colour = ("Clean (program file)", COLOURS[checks.WARN]) if x.get("risky") else ("Clean", None)
            else:
                text, colour = "Not checked", COLOURS[checks.UNKNOWN]
            t.setItem(i, 3, cell(text, colour=colour))

    def open_web_report(self):
        import shutil
        import subprocess
        url = f"chrome-extension://{self.WEB_EXTENSION_ID}/report.html"
        for exe in ("chromium", "future-browser", "x-www-browser"):
            path = shutil.which(exe)
            if path:
                subprocess.Popen([path, url], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
        QMessageBox.information(self, "Future Shield", "Future Browser isn't installed, so the report can't be opened.")

    # ============================================================ history
    def _history_page(self) -> QWidget:
        w, v = page("History", "Scans and everything Future Shield has done, newest first.")
        self.hist_table = table(["When", "What"])
        self.hist_table.setColumnWidth(0, 180)
        v.addWidget(self.hist_table, 1)
        return w

    def refresh_history(self):
        h = tools.history()
        t = self.hist_table
        t.setRowCount(len(h))
        for i, rec in enumerate(h):
            t.setItem(i, 0, cell(human_time(rec.get("time", 0))))
            bad = rec.get("kind") == "scan" and rec.get("threats") and rec.get("unresolved")
            t.setItem(i, 1, cell(rec.get("summary", ""), colour="#e5534b" if bad else None))

    # ============================================================ settings
    def _settings_page(self) -> QWidget:
        w, v = page("Settings")
        s = self.settings
        self.sched_box = QCheckBox("Scan my PC automatically")
        self.sched_box.setChecked(s["scheduled_scan"])
        self.sched_freq = QComboBox()
        self.sched_freq.addItems(["daily", "weekly", "monthly"])
        self.sched_freq.setCurrentText(s["schedule"])
        row = QHBoxLayout()
        row.addWidget(self.sched_box)
        row.addWidget(self.sched_freq)
        row.addStretch(1)
        v.addLayout(row)
        hint = QLabel("A quick scan runs in the background at low priority. You get a notification if it finds anything.")
        hint.setObjectName("Muted")
        v.addWidget(hint)
        v.addSpacing(10)
        ex_t = QLabel("Exclusions")
        ex_t.setObjectName("H2")
        v.addWidget(ex_t)
        ex_h = QLabel("Folders and files that are never scanned. Only add places you trust.")
        ex_h.setObjectName("Muted")
        v.addWidget(ex_h)
        self.ex_list = QListWidget()
        self.ex_list.addItems(s["exclusions"])
        self.ex_list.setMaximumHeight(140)
        v.addWidget(self.ex_list)
        exr = QHBoxLayout()
        add = QPushButton("Add folder…")
        add.clicked.connect(self._add_exclusion)
        rem = QPushButton("Remove")
        rem.clicked.connect(lambda: [self.ex_list.takeItem(self.ex_list.row(i)) for i in self.ex_list.selectedItems()])
        exr.addWidget(add)
        exr.addWidget(rem)
        exr.addStretch(1)
        v.addLayout(exr)
        v.addSpacing(10)
        self.allowed_label = QLabel()
        self.allowed_label.setObjectName("Muted")
        al = QHBoxLayout()
        al.addWidget(self.allowed_label, 1)
        clear = QPushButton("Forget allowed files")
        clear.clicked.connect(self._clear_allowed)
        al.addWidget(clear)
        v.addLayout(al)
        self._update_allowed_label()
        v.addStretch(1)
        save = QPushButton("Save settings")
        save.setObjectName("Primary")
        save.clicked.connect(self.save_settings)
        v.addWidget(save, 0, Qt.AlignRight)
        return w

    def _update_allowed_label(self):
        n = len(self.settings["allowed_hashes"])
        self.allowed_label.setText(f"{n} file{'s' if n != 1 else ''} marked as allowed (not reported by scans).")

    def _add_exclusion(self):
        d = QFileDialog.getExistingDirectory(self, "Never scan this folder", str(Path.home()))
        if d:
            self.ex_list.addItem(d)

    def _clear_allowed(self):
        self.settings["allowed_hashes"] = []
        tools.save_settings(self.settings)
        self._update_allowed_label()

    def save_settings(self):
        s = self.settings
        s["scheduled_scan"] = self.sched_box.isChecked()
        s["schedule"] = self.sched_freq.currentText()
        s["exclusions"] = [self.ex_list.item(i).text() for i in range(self.ex_list.count())]
        tools.save_settings(s)
        try:
            tools.apply_schedule(s["scheduled_scan"], s["schedule"])
        except OSError as exc:
            QMessageBox.warning(self, "Settings", f"Saved, but the schedule could not be set: {exc}")
            return
        tools.log_event("settings", "Settings changed")
        QMessageBox.information(self, "Settings", "Saved.")


# ------------------------------------------------------------------ headless scheduled scan
def scheduled_scan() -> int:
    s = tools.load_settings()
    job = scanner.ScanJob("quick", scanner.QUICK_TARGETS, s["exclusions"], s["allowed_hashes"])
    try:
        r = job.run()
    except RuntimeError as exc:
        tools.log_event("scan", f"Scheduled scan could not run: {exc}", scan="scheduled", threats=0, cancelled=True)
        return 1
    n = len(r.threats)
    tools.log_event("scan", f"Scheduled quick scan: {n} threat(s) in {r.files_scanned:,} files", scan="quick",
                    threats=n, unresolved=n, files=r.files_scanned, cancelled=False,
                    found=[{"path": t.path, "name": t.name} for t in r.threats[:50]])
    if n:
        tools.notify("Future Shield found threats",
                     f"{n} threat{'s' if n != 1 else ''} found. Open Future Shield to move them to the Vault.", urgent=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="future-shield")
    ap.add_argument("--scheduled-scan", action="store_true", help="run a quick scan without a window")
    ap.add_argument("--scan", nargs="+", metavar="PATH", help="open and scan these files or folders")
    a, qt_args = ap.parse_known_args(argv if argv is not None else sys.argv[1:])
    if a.scheduled_scan:
        return scheduled_scan()
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("Future Shield")
    app.setDesktopFileName("future-shield")
    w = Window(start_scan=a.scan)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
