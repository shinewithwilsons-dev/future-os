"""Future Control Centre: the everyday settings for Future OS in one place, plus snapshots and backup."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QSize, Qt, QThread, Signal
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
                               QFileDialog, QFrame, QGridLayout, QHeaderView, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QScrollArea, QSlider, QStackedWidget, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from . import backup as B
from . import hardware as HW
from . import software as SW
from . import system as S

try:
    from future_welcome import system as WS
    from future_welcome import theme
except ImportError:  # pragma: no cover
    WS = theme = None

try:
    from future_orb import aiconfig as AI
except ImportError:  # pragma: no cover
    AI = None

APP = "Future Control Centre"
PAGES = [  # key, icon, title
    ("home", "⌂", "Overview"),
    ("look", "◐", "Look"),
    ("wifi", "📶", "Wi-Fi"),
    ("screen", "🖵", "Display and sound"),
    ("apps", "▦", "Apps"),
    ("hardware", "⚙", "Hardware and drivers"),
    ("updates", "⟳", "Updates"),
    ("snapshots", "⏱", "Snapshots"),
    ("backup", "⛁", "Backup"),
    ("security", "🛡", "Privacy and security"),
    ("tools", "🛠", "System tools"),
    ("about", "ⓘ", "About"),
]

# System tools: (title, what it's for, command). KDE settings modules open through systemsettings.
TOOLS = [
    ("System Monitor", "See what's running, and how busy the processor, memory, disk and network are. "
     "End a program that has stopped responding.", ["plasma-systemmonitor"]),
    ("System information", "Full details of the processor, memory, graphics, firmware and devices.", ["kinfocenter"]),
    ("Disks and partitions", "See drives, format a USB stick, resize or create partitions.", ["partitionmanager"]),
    ("Install apps", "Find and install more apps from Debian and Flathub.", ["plasma-discover"]),
    ("Printers", "Add a printer and manage print jobs.", ["systemsettings", "kcm_printer_manager"]),
    ("Bluetooth", "Pair headphones, mice, keyboards and phones.", ["systemsettings", "kcm_bluetooth"]),
    ("Users", "Add people to this PC, change passwords and pictures.", ["systemsettings", "kcm_users"]),
    ("Network", "Wired, Wi-Fi, VPN and mobile connections in full.", ["systemsettings", "kcm_networkmanagement"]),
    ("Power", "Sleep, screen off and battery settings.", ["systemsettings", "kcm_powerdevilprofilesconfig"]),
    ("Keyboard", "Layouts, languages and key repeat.", ["systemsettings", "kcm_keyboard"]),
    ("Mouse and touchpad", "Pointer speed, scrolling and tap-to-click.", ["systemsettings", "kcm_touchpad"]),
    ("Date and time", "Time zone and clock.", ["systemsettings", "kcm_clock"]),
    ("Default apps", "Which apps open web links, mail, files and pictures.", ["systemsettings", "kcm_componentchooser"]),
    ("Start-up apps", "Programs that start when you log in.", ["systemsettings", "kcm_autostart"]),
    ("Terminal", "The command line, for advanced users.", ["konsole"]),
    ("All settings", "Every setting of the desktop.", ["systemsettings"]),
]
KCM_DIRS = ("/usr/lib/*/qt6/plugins/plasma/kcms/systemsettings", "/usr/lib/*/qt6/plugins/plasma/kcms/systemsettings_qwidgets",
            "/usr/lib/*/qt6/plugins/plasma/kcms", "/usr/share/applications")


def tool_available(cmd: list[str], have=None) -> bool:
    import glob
    import shutil
    have = have or (lambda t: shutil.which(t) is not None)
    if not have(cmd[0]):
        return False
    if cmd[0] == "systemsettings" and len(cmd) > 1:
        return any(glob.glob(f"{d}/{cmd[1]}.so") or glob.glob(f"{d}/{cmd[1]}.desktop") for d in KCM_DIRS)
    return True


def label(text: str, role: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    if role:
        lab.setProperty("role", role)
    return lab


def card() -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setProperty("role", "card")
    v = QVBoxLayout(f)
    v.setContentsMargins(18, 14, 18, 14)
    v.setSpacing(8)
    return f, v


def button(text: str, primary: bool = False, fn=None) -> QPushButton:
    b = QPushButton(text)
    if primary:
        b.setProperty("role", "primary")
    b.setCursor(Qt.PointingHandCursor)
    if fn:
        b.clicked.connect(lambda *_: fn())
    return b


class Switch(QCheckBox):
    """A tick box drawn as an on/off switch."""

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("role", "switch")


class Meter(QProgressBar):
    def __init__(self, value: float, total: float) -> None:
        super().__init__()
        self.setRange(0, 1000)
        self.setValue(round(1000 * value / total) if total else 0)
        self.setTextVisible(False)
        self.setFixedHeight(8)


class BackupWorker(QObject):
    progress = Signal(int, str)
    done = Signal(object, str)

    def __init__(self, settings: B.Settings, target: Path | None) -> None:
        super().__init__()
        self.settings, self.target = settings, target

    def run(self) -> None:
        try:
            b = B.run_backup(self.settings, self.target, progress=self.progress.emit)
            self.done.emit(b, "")
        except B.BackupError as e:
            self.done.emit(None, str(e))
        except OSError as e:
            self.done.emit(None, f"The backup stopped: {e.strerror or e}")


class LogDialog(QDialog):
    """Runs an administrator action (pkexec) and shows what it does."""

    def __init__(self, parent, title: str, cmd: list[str]) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 420)
        v = QVBoxLayout(self)
        self.status = label(f"{title}… You may be asked for your password.")
        v.addWidget(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        f = QFont(theme.MONO if theme else "monospace")
        f.setPointSize(9)
        self.log.setFont(f)
        v.addWidget(self.log, 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        v.addWidget(self.bar)
        self.close_btn = button("Close", fn=self.accept)
        self.close_btn.setEnabled(False)
        v.addWidget(self.close_btn, 0, Qt.AlignRight)
        self.code = None
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.read)
        self.proc.finished.connect(self.finish)
        self.proc.errorOccurred.connect(lambda _e: self.finish(127, None))
        self.proc.start(cmd[0], cmd[1:])

    def read(self) -> None:
        self.log.appendPlainText(bytes(self.proc.readAllStandardOutput()).decode(errors="replace").rstrip())

    def finish(self, code, _status) -> None:
        if self.code is not None:
            return
        self.code = code
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        self.close_btn.setEnabled(True)
        self.status.setText("Done." if code == 0 else
                            "Cancelled." if code in (126, 127) else f"Something went wrong (code {code}). See the details below.")

    def closeEvent(self, e) -> None:
        if self.code is None:
            e.ignore()
        else:
            super().closeEvent(e)


class RestoreDialog(QDialog):
    def __init__(self, parent, bset: B.BackupSet) -> None:
        super().__init__(parent)
        self.bset = bset
        self.setWindowTitle(f"Restore from {bset.label}")
        self.resize(760, 520)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.up = button("↑ Up", fn=self.go_up)
        self.where = label("", "muted")
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find a file by name")
        self.find.returnPressed.connect(self.search)
        top.addWidget(self.up)
        top.addWidget(self.where, 1)
        top.addWidget(self.find)
        v.addLayout(top)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.itemDoubleClicked.connect(self.open_item)
        v.addWidget(self.list, 1)
        v.addWidget(label("Restored files go back where they were. Nothing is overwritten: if a file is already "
                          "there, the old copy comes back as “name (restored)”.", "muted"))
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("Restore to a folder…", fn=lambda: self.restore(True)))
        row.addWidget(button("Restore", True, fn=lambda: self.restore(False)))
        row.addWidget(button("Close", fn=self.reject))
        v.addLayout(row)
        home = str(Path.home())
        start = home if (bset.path / home.lstrip("/")).is_dir() else ""
        self.show_dir(start)

    def show_dir(self, rel: str) -> None:
        self.rel = rel
        try:
            path, items = B.browse(self.bset, rel)
        except B.BackupError:
            path, items = B.browse(self.bset, "")
            self.rel = ""
        self.where.setText(rel or "/")
        self.list.clear()
        for it in items:
            li = QListWidgetItem(("📁  " if it.is_dir() else "📄  ") + it.name)
            li.setData(Qt.UserRole, str(it))
            self.list.addItem(li)
        if not items:
            li = QListWidgetItem("(empty)")
            li.setFlags(Qt.NoItemFlags)
            self.list.addItem(li)

    def go_up(self) -> None:
        if self.rel:
            self.show_dir(str(Path(self.rel).parent) if Path(self.rel).parent != Path("/") else "")

    def open_item(self, li: QListWidgetItem) -> None:
        p = li.data(Qt.UserRole)
        if p and Path(p).is_dir():
            self.show_dir(str(B.original_path(self.bset, Path(p))))

    def search(self) -> None:
        hits = B.search(self.bset, self.find.text())
        self.list.clear()
        self.where.setText(f"Found {len(hits)}" if hits else "Nothing found")
        for h in hits:
            li = QListWidgetItem(("📁  " if h.is_dir() else "📄  ") + str(B.original_path(self.bset, h)))
            li.setData(Qt.UserRole, str(h))
            self.list.addItem(li)

    def restore(self, choose: bool) -> None:
        items = [Path(li.data(Qt.UserRole)) for li in self.list.selectedItems() if li.data(Qt.UserRole)]
        if not items:
            QMessageBox.information(self, APP, "Choose the files or folders to bring back.")
            return
        to = None
        if choose:
            d = QFileDialog.getExistingDirectory(self, "Restore into", str(Path.home()))
            if not d:
                return
            to = Path(d)
        try:
            done = B.restore(self.bset, items, to)
        except (B.BackupError, OSError) as e:
            QMessageBox.warning(self, APP, f"Couldn't restore: {e}")
            return
        QMessageBox.information(self, APP, f"Restored {len(done)} item{'s' if len(done) != 1 else ''}:\n" +
                                "\n".join(str(p) for p in done[:8]) + ("\n…" if len(done) > 8 else ""))


class ControlCentre(QMainWindow):
    def __init__(self, runner: S.Runner | None = None, start: str = "home") -> None:
        super().__init__()
        self.r = runner or S.Runner()
        self.look = theme.load() if theme else None
        self.settings = B.Settings.load()
        self.thread: QThread | None = None
        self.setWindowTitle(APP)
        self.resize(1080, 720)
        root = QWidget()
        root.setObjectName("page")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(240)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 18, 14, 14)
        brand = QLabel("Control Centre")
        brand.setObjectName("brand")
        sv.addWidget(brand)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find a setting")
        self.find.textChanged.connect(self.filter_pages)
        sv.addWidget(self.find)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        for key, icon, title in PAGES:
            it = QListWidgetItem(f"{icon}   {title}")
            it.setData(Qt.UserRole, key)
            self.nav.addItem(it)
        self.nav.currentRowChanged.connect(self.show_page)
        sv.addWidget(self.nav, 1)
        sv.addWidget(button("More settings…", fn=lambda: self.launch(["systemsettings"])))
        h.addWidget(side)
        self.stack = QStackedWidget()
        h.addWidget(self.stack, 1)
        self.pages: dict[str, QWidget] = {}
        self.builders = {"home": self.page_home, "look": self.page_look, "wifi": self.page_wifi,
                         "screen": self.page_screen, "updates": self.page_updates, "snapshots": self.page_snapshots,
                         "backup": self.page_backup, "security": self.page_security, "about": self.page_about,
                         "apps": self.page_apps, "hardware": self.page_hardware, "tools": self.page_tools}
        self.setCentralWidget(root)
        self._style()
        keys = [p[0] for p in PAGES]
        self.nav.setCurrentRow(keys.index(start) if start in keys else 0)

    # ---------------------------------------------------------------- frame
    def _style(self) -> None:
        if not theme:
            return
        c = self.look.colours
        self.setStyleSheet(theme.stylesheet(self.look) + f"""
            #side {{ background: {c['surface']}; border-right: 1px solid {c['line']}; }}
            #brand {{ font-size: 19px; font-weight: 700; padding: 2px 6px 10px 6px; }}
            #nav {{ border: none; background: transparent; font-size: 14px; }}
            #nav::item {{ padding: 9px 8px; border-radius: 8px; margin: 1px 0; }}
            #nav::item:selected {{ background: {c['accent_soft']}; color: {c['ink']}; font-weight: 600; }}
            QCheckBox[role="switch"]::indicator {{ width: 38px; height: 22px; border-radius: 11px; border: none;
                background: {c['line']}; image: none; }}
            QCheckBox[role="switch"]::indicator:checked {{ background: {c['accent']}; }}
            QTableWidget {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 10px;
                gridline-color: {c['line']}; selection-background-color: {c['accent_soft']}; selection-color: {c['ink']}; }}
            QHeaderView::section {{ background: {c['bg']}; border: none; border-bottom: 1px solid {c['line']}; padding: 6px; font-weight: 600; }}
            QSlider::groove:horizontal {{ height: 6px; background: {c['line']}; border-radius: 3px; }}
            QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 3px; }}
            QSlider::handle:horizontal {{ background: {c['surface']}; border: 2px solid {c['accent']}; width: 16px; margin: -7px 0; border-radius: 9px; }}
            QLabel[role="big"] {{ font-size: 22px; font-weight: 700; }}
            QLabel[role="ok"] {{ color: #2e7d32; font-weight: 600; }}
            QLabel[role="warn"] {{ color: #c62828; font-weight: 600; }}
        """)

    def filter_pages(self, text: str) -> None:
        words = {"look": "dark light colour color accent wallpaper theme", "wifi": "wifi wireless internet network",
                 "screen": "display screen scale resolution night light volume sound speaker mute brightness",
                 "updates": "update upgrade security patches", "snapshots": "snapshot restore roll back rollback undo",
                 "backup": "backup usb drive copy restore files", "security": "privacy firewall virus shield security",
                 "about": "about version computer name hostname", "home": "overview memory disk battery assistant ai",
                 "apps": "apps programs software uninstall remove installed flatpak windows programs add",
                 "hardware": "hardware devices drivers gpu graphics card nvidia amd intel usb disk ssd device manager",
                 "tools": "system tools monitor task manager processes printers bluetooth users power keyboard mouse "
                          "terminal partitions disks date time default apps startup control panel"}
        t = text.lower().strip()
        first = None
        for i, (key, _icon, title) in enumerate(PAGES):
            hit = not t or t in title.lower() or t in words.get(key, "")
            self.nav.item(i).setHidden(not hit)
            if hit and first is None:
                first = i
        if t and first is not None:
            self.nav.setCurrentRow(first)

    def show_page(self, row: int) -> None:
        if row < 0:
            return
        key = PAGES[row][0]
        old = self.pages.pop(key, None)
        if old is not None:                    # rebuild so it shows fresh information
            self.stack.removeWidget(old)
            old.deleteLater()
        page = self.builders[key]()
        self.pages[key] = page
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)

    def frame(self, title: str, subtitle: str = "") -> tuple[QScrollArea, QVBoxLayout]:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("page")
        v = QVBoxLayout(inner)
        v.setContentsMargins(34, 26, 34, 26)
        v.setSpacing(14)
        v.addWidget(label(title, "title"))
        if subtitle:
            v.addWidget(label(subtitle, "subtitle"))
        sa.setWidget(inner)
        return sa, v

    def launch(self, cmd: list[str]) -> bool:
        try:
            subprocess.Popen(cmd, start_new_session=True)
            return True
        except OSError:
            QMessageBox.information(self, APP, f"{cmd[0]} isn't installed.")
            return False

    def admin(self, title: str, *args: str) -> int | None:
        return self.run_log(title, S.helper_cmd(*args))

    def run_log(self, title: str, cmd: list[str]) -> int | None:
        dlg = LogDialog(self, title, cmd)
        dlg.exec()
        return dlg.code

    def wait(self, fn, *args):
        """Run a blocking call (usually pkexec, which waits for the password) on a worker thread while the
        window keeps drawing, so the desktop doesn't mark Control Centre as "Not Responding"."""
        import threading
        import time
        from PySide6.QtCore import QEventLoop
        box: dict = {}

        def work() -> None:
            try:
                box["value"] = fn(*args)
            except Exception as exc:  # noqa: BLE001 - shown to the caller below
                box["error"] = exc
        t = threading.Thread(target=work, daemon=True)
        QApplication.setOverrideCursor(Qt.BusyCursor)
        self.setEnabled(False)
        try:
            t.start()
            while t.is_alive():
                QApplication.processEvents(QEventLoop.AllEvents, 50)
                time.sleep(0.02)
        finally:
            self.setEnabled(True)
            QApplication.restoreOverrideCursor()
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def refresh(self) -> None:
        self.show_page(self.nav.currentRow())

    # ---------------------------------------------------------------- apps
    def page_apps(self) -> QWidget:
        w, v = self.frame("Apps", "The programs on this PC. Remove the ones you don't need.")
        apps = SW.installed_apps(self.r)
        top = QHBoxLayout()
        search = QLineEdit()
        search.setPlaceholderText("Search apps")
        search.setAccessibleName("Search apps")
        top.addWidget(search, 1)
        show_core = Switch("Show parts of Future OS")
        top.addWidget(show_core)
        top.addWidget(button("Get more apps", primary=True, fn=lambda: self.launch(["plasma-discover"])))
        v.addLayout(top)
        mine = sum(a.removable for a in apps)
        v.addWidget(label(f"{len(apps)} apps, {mine} of them can be removed. Removing an app keeps your own "
                          "files and settings. A snapshot is taken first, so you can undo it.", "muted"))
        t = QTableWidget(len(apps), 5)
        t.setHorizontalHeaderLabels(["App", "Type", "Version", "Size", ""])
        t.verticalHeader().hide()
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setAccessibleName("Installed apps")
        for i, a in enumerate(apps):
            name = QTableWidgetItem(a.name)
            name.setToolTip(a.comment or a.name)
            t.setItem(i, 0, name)
            t.setItem(i, 1, QTableWidgetItem(a.kind_label))
            t.setItem(i, 2, QTableWidgetItem(a.version))
            t.setItem(i, 3, QTableWidgetItem(a.size_text))
            if a.removable:
                b = button("Uninstall", fn=lambda a=a: self.uninstall(a))
                b.setAccessibleName(f"Uninstall {a.name}")
                t.setCellWidget(i, 4, b)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for j in (1, 2, 3, 4):
            hh.setSectionResizeMode(j, QHeaderView.ResizeToContents)
        t.setMinimumHeight(420)
        v.addWidget(t, 1)

        def apply() -> None:
            q = search.text().lower().strip()
            for i, a in enumerate(apps):
                hide = (a.protected and not show_core.isChecked()) or (q and q not in a.name.lower()
                                                                        and q not in a.ident.lower())
                t.setRowHidden(i, bool(hide))
        search.textChanged.connect(lambda *_: apply())
        show_core.toggled.connect(lambda *_: apply())
        apply()
        self.apps_table, self.apps_list, self.apps_search, self.apps_core = t, apps, search, show_core
        return w

    def uninstall(self, app: "SW.App") -> None:
        cmd = SW.uninstall_cmd(app)
        if cmd is None:
            return
        if app.kind == "windows":
            QMessageBox.information(self, APP, f"{app.name} is a Windows program. Wine's uninstaller opens next: "
                                    "choose it in the list and click Remove.")
            self.launch(cmd)
            return
        extra = ""
        if app.kind == "deb":
            ok, gone, why = SW.removal_preview(self.r, app.ident)
            if not ok:
                QMessageBox.warning(self, APP, why)
                return
            others = [g for g in gone if g != app.ident]
            if others:
                extra = ("\n\nThese parts go with it: " + ", ".join(others[:12]) + ("…" if len(others) > 12 else ""))
        if QMessageBox.question(self, APP, f"Remove {app.name}?{extra}\n\nYour own files and settings are kept.",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        if self.run_log(f"Removing {app.name}", cmd) == 0:
            self.refresh()

    # ---------------------------------------------------------------- hardware
    def page_hardware(self) -> QWidget:
        hw = HW.read_hardware(self.r)
        w, v = self.frame("Hardware and drivers", "What's inside this PC, and the driver that runs each part.")
        f, cv = card()
        cv.addWidget(label("Graphics"))
        if not hw.gpus:
            cv.addWidget(label("No graphics card found.", "muted"))
        for g in hw.gpus:
            cv.addWidget(label(g.name, "big"))
            cv.addWidget(label(f"Driver: {HW.driver_text(g)}", "ok" if g.driver else "warn"))
        if hw.graphics.get("renderer"):
            cv.addWidget(label(f"Drawing with: {hw.graphics['renderer']}  ·  OpenGL {hw.graphics.get('opengl', '')}", "muted"))
        if hw.nvidia_needs_driver:
            cv.addWidget(label("This NVIDIA card is using the basic open driver. NVIDIA's own driver is faster for "
                               "games and video. If your PC uses Secure Boot, you may need to turn it off for this "
                               "driver to load.", "muted"))
            cv.addWidget(button("Install the NVIDIA driver", primary=True, fn=self.install_nvidia), 0, Qt.AlignLeft)
        v.addWidget(f)
        missing = hw.missing_drivers
        if missing:
            f2, cv2 = card()
            cv2.addWidget(label(f"{len(missing)} part{'s' if len(missing) != 1 else ''} without a driver", "warn"))
            for d in missing:
                cv2.addWidget(label(f"{d.kind}: {d.name}", "muted"))
            cv2.addWidget(label("Most work after updates. Wi-Fi and some cameras may need a driver from the "
                                "hardware's maker.", "muted"))
            v.addWidget(f2)
        f3, cv3 = card()
        cv3.addWidget(label("Devices"))
        t = QTableWidget(len(hw.pci), 3)
        t.setHorizontalHeaderLabels(["Type", "Device", "Driver"])
        t.verticalHeader().hide()
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setAccessibleName("Devices and drivers")
        for i, d in enumerate(sorted(hw.pci, key=lambda d: (d.kind, d.name))):
            for j, x in enumerate((d.kind, d.name, HW.driver_text(d))):
                t.setItem(i, j, QTableWidgetItem(x))
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for j in (0, 2):
            t.horizontalHeader().setSectionResizeMode(j, QHeaderView.ResizeToContents)
        t.setMinimumHeight(min(360, 34 + 30 * max(1, len(hw.pci))))
        cv3.addWidget(t)
        v.addWidget(f3)
        row = QHBoxLayout()
        f4, cv4 = card()
        cv4.addWidget(label("Drives"))
        for d in hw.disks:
            cv4.addWidget(label(f"{d.model}  ·  {d.size}  ·  {d.kind}"))
        if not hw.disks:
            cv4.addWidget(label("No drives found.", "muted"))
        cv4.addStretch()
        row.addWidget(f4, 1)
        f5, cv5 = card()
        cv5.addWidget(label("Plugged in (USB)"))
        for u in hw.usb[:12]:
            cv5.addWidget(label(u.name, "muted"))
        if not hw.usb:
            cv5.addWidget(label("Nothing plugged in.", "muted"))
        cv5.addStretch()
        row.addWidget(f5, 1)
        v.addLayout(row)
        more = QHBoxLayout()
        more.addWidget(button("Full system information", fn=lambda: self.launch(["kinfocenter"])))
        more.addWidget(button("Check for driver updates", fn=lambda: self.go("updates")))
        more.addStretch()
        v.addLayout(more)
        v.addStretch()
        self.hw = hw
        return w

    def install_nvidia(self) -> None:
        if QMessageBox.question(self, APP, "Install NVIDIA's driver? It downloads about 400 MB and takes a few "
                                "minutes. A snapshot is taken first. Restart the PC when it's done.",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        if self.run_log("Installing the NVIDIA driver", HW.install_nvidia_cmd()) == 0:
            QMessageBox.information(self, APP, "Done. Restart the PC to start using the NVIDIA driver.")

    # ---------------------------------------------------------------- tools
    def page_tools(self) -> QWidget:
        w, v = self.frame("System tools", "The PC's own tools, for when you need more than Control Centre.")
        grid = QGridLayout()
        grid.setSpacing(14)
        for n, (title, what, cmd) in enumerate(TOOLS):
            f, cv = card()
            cv.addWidget(label(title))
            cv.addWidget(label(what, "muted"))
            cv.addStretch()
            ok = tool_available(cmd, self.r.have)
            b = button("Open" if ok else "Not installed", fn=lambda c=cmd: self.launch(c))
            b.setEnabled(ok)
            b.setAccessibleName(f"Open {title}")
            cv.addWidget(b, 0, Qt.AlignLeft)
            grid.addWidget(f, n // 3, n % 3)
        v.addLayout(grid)
        v.addStretch()
        return w

    # ---------------------------------------------------------------- overview
    def page_home(self) -> QWidget:
        o = S.overview()
        w, v = self.frame("Overview", f"{o.os}  ·  {o.hostname}")
        grid = QGridLayout()
        grid.setSpacing(14)

        def tile(r, col, title, big, sub="", meter=None, action=None):
            f, cv = card()
            cv.addWidget(label(title, "muted"))
            cv.addWidget(label(big, "big"))
            if meter:
                cv.addWidget(Meter(*meter))
            if sub:
                cv.addWidget(label(sub, "muted"))
            if action:
                cv.addWidget(button(action[0], fn=action[1]), 0, Qt.AlignLeft)
            cv.addStretch()
            grid.addWidget(f, r, col)

        tile(0, 0, "Memory", f"{o.ram_used_gb:g} of {o.ram_gb:g} GB", "in use", (o.ram_used_gb, o.ram_gb))
        tile(0, 1, "Storage", f"{o.disk_free_gb:g} GB free", f"of {o.disk_gb:g} GB",
             (o.disk_gb - o.disk_free_gb, o.disk_gb))
        tile(0, 2, "Processor", f"{o.cores} cores", o.cpu)
        sets = []
        tgt = B.find_target(self.settings)
        if tgt:
            sets = B.list_sets(B.backup_root(tgt))
        last = sets[0].label if sets else (self.settings.last and self.settings.last.replace("_", " ")) or "Never"
        tile(1, 0, "Last backup", last, "Backup drive plugged in" if tgt else "Backup drive not plugged in",
             action=("Back up", lambda: self.go("backup")))
        ok, why = S.snapshots_available(self.r)
        snaps = S.list_snapshots(self.r) if ok else []
        tile(1, 1, "Snapshots", f"{len(snaps)} saved" if ok else "Not available", snaps[0].date if snaps else why,
             action=("Open", lambda: self.go("snapshots")))
        prot = S.firewall_on(self.r)
        tile(1, 2, "Protection", "Firewall on" if prot else "Firewall off",
             "Future Shield is scanning" if S.shield_active(self.r) else "Future Shield isn't running",
             action=("Open", lambda: self.go("security")))
        v.addLayout(grid)
        if AI is not None:
            v.addWidget(self.assistant_card())
        if o.battery or o.uptime:
            v.addWidget(label("  ·  ".join(x for x in (f"Battery {o.battery}" if o.battery else "",
                                                         f"Up for {o.uptime}" if o.uptime else "") if x), "muted"))
        v.addStretch()
        return w

    def assistant_card(self) -> QFrame:
        """Offline AI on or off. Below 6 GB of memory it is off unless chosen, then a lighter model."""
        f, cv = card()
        cv.addWidget(label("Assistant"))
        big = AI.big_enough()
        row = QHBoxLayout()
        row.addWidget(label("Offline AI for Ultron (works with no internet)"), 1)
        combo = QComboBox()
        combo.setAccessibleName("Offline AI")
        names = {"auto": "Automatic", "on": "On", "off": "Off"}
        combo.addItems([names[m] for m in AI.MODES])
        combo.setCurrentIndex(AI.MODES.index(AI.mode()))
        row.addWidget(combo)
        cv.addLayout(row)
        state = label(AI.describe(), "muted")
        cv.addWidget(state)
        cv.addWidget(label("Automatic turns it on with 6 GB of memory or more." if big else
                           "This PC has less than 6 GB of memory. \"On\" uses a lighter model, so the PC "
                           "stays quick. Answers are shorter.", "muted"))

        def changed(i: int) -> None:
            AI.set_mode(AI.MODES[i])
            if hasattr(AI, "write_goose_config"):
                AI.write_goose_config()
            state.setText(AI.describe() + "  It takes effect the next time you log in.")
        combo.currentIndexChanged.connect(changed)
        self.ai_combo = combo
        strong = AI.strong_model() if hasattr(AI, "strong_model") else None
        if strong:
            r2 = QHBoxLayout()
            if AI.strong_on():
                r2.addWidget(label("Using the stronger offline AI: better at tasks with several steps."), 1)
                r2.addWidget(button("Remove it", fn=lambda: self.remove_strong(strong)))
            else:
                r2.addWidget(label("Stronger offline AI: better answers and better at doing tasks for you. "
                                   f"One download of about {AI.STRONG_SIZE.get(strong, 'a few GB')}.", "muted"), 1)
                r2.addWidget(button("Download it", primary=True, fn=lambda: self.download_strong(strong)))
            cv.addLayout(r2)
        return f

    def download_strong(self, model: str) -> None:
        from future_orb.client import UltronClient, UltronError
        size = AI.STRONG_SIZE.get(model, "a few GB")
        if QMessageBox.question(self, APP, f"Download the stronger offline AI ({model}, about {size})? "
                                "It can take a while on a slow connection. You can keep using the PC meanwhile.",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Downloading the stronger offline AI")
        dv = QVBoxLayout(dlg)
        status = label("Starting…")
        bar = QProgressBar()
        bar.setRange(0, 1000)
        dv.addWidget(status)
        dv.addWidget(bar)
        dlg.resize(460, 120)
        dlg.show()
        prog = {"f": 0.0, "s": ""}

        def work() -> bool:
            return UltronClient(timeout=60).pull(model, lambda f, st: prog.update(f=f, s=st))

        import threading
        import time
        from PySide6.QtCore import QEventLoop
        box: dict = {}
        t = threading.Thread(target=lambda: box.update(ok=self._try(work, UltronError)), daemon=True)
        t.start()
        while t.is_alive():
            bar.setValue(int(prog["f"] * 1000))
            status.setText({"success": "Done."}.get(prog["s"], f"{prog['s'].capitalize() or 'Working'}… "
                                                                   f"{prog['f'] * 100:.0f} %"))
            QApplication.processEvents(QEventLoop.AllEvents, 100)
            time.sleep(0.1)
        dlg.close()
        ok, err = box.get("ok", (False, "stopped"))
        if not ok:
            QMessageBox.warning(self, APP, f"The download didn't finish. {err}\n\nCheck the internet connection "
                                "and try again.")
            return
        AI.set_strong(True)
        AI.write_goose_config()
        QMessageBox.information(self, APP, "The stronger offline AI is ready. Ultron uses it from the next time "
                                "you log in.")
        self.refresh()

    @staticmethod
    def _try(fn, errors) -> tuple[bool, str]:
        try:
            return bool(fn()), ""
        except errors as exc:
            return False, str(exc)

    def remove_strong(self, model: str) -> None:
        from future_orb.client import UltronClient
        if QMessageBox.question(self, APP, "Remove the stronger offline AI and go back to the standard one?",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        AI.set_strong(False)
        AI.write_goose_config()
        self.wait(UltronClient(timeout=60).remove_model, model)
        self.refresh()

    def go(self, key: str) -> None:
        self.nav.setCurrentRow([p[0] for p in PAGES].index(key))

    # ---------------------------------------------------------------- look
    def page_look(self) -> QWidget:
        w, v = self.frame("Look", "Light or dark, your accent colour and wallpaper. Future apps follow these too.")
        if not theme:
            v.addWidget(label("Future Welcome isn't installed, so the look can't be changed here."))
            return w
        f, cv = card()
        row = QHBoxLayout()
        self.mode_btns = {}
        for mode, name in (("light", "☀  Light"), ("dark", "☾  Dark")):
            b = button(name, self.look.mode == mode, fn=lambda m=mode: self.set_look(mode=m))
            self.mode_btns[mode] = b
            row.addWidget(b)
        row.addStretch()
        cv.addWidget(label("Mode"))
        cv.addLayout(row)
        cv.addWidget(label("Accent colour"))
        sw = QHBoxLayout()
        for name, hexv in theme.ACCENTS.items():
            b = QPushButton()
            b.setFixedSize(36, 36)
            b.setToolTip(name)
            ring = f"3px solid {self.look.colours['ink']}" if name == self.look.accent else "none"
            b.setStyleSheet(f"QPushButton {{ background:{hexv}; border-radius:18px; border:{ring}; padding:0; }}")
            b.clicked.connect(lambda _=False, n=name: self.set_look(accent=n))
            sw.addWidget(b)
        sw.addStretch()
        cv.addLayout(sw)
        v.addWidget(f)
        f2, cv2 = card()
        cv2.addWidget(label("Wallpaper"))
        walls = QListWidget()
        walls.setViewMode(QListWidget.IconMode)
        walls.setIconSize(QSize(176, 99))
        walls.setFixedHeight(260)
        walls.setSpacing(8)
        for p in (WS.wallpapers() if WS else []):
            pm = QPixmap(str(p))
            if pm.isNull():
                continue
            it = QListWidgetItem(pm.scaled(176, 99, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation), "")
            it.setData(Qt.UserRole, str(p))
            it.setToolTip(p.stem)
            walls.addItem(it)
            if str(p) == self.look.wallpaper:
                walls.setCurrentItem(it)
        walls.itemClicked.connect(lambda it: self.set_look(wallpaper=it.data(Qt.UserRole)))
        if walls.count():
            cv2.addWidget(walls)
        else:
            cv2.addWidget(label("No wallpapers found.", "muted"))
        cv2.addWidget(button("Choose a picture…", fn=self.pick_wallpaper), 0, Qt.AlignLeft)
        v.addWidget(f2)
        v.addStretch()
        return w

    def pick_wallpaper(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Wallpaper", str(Path.home() / "Pictures"),
                                           "Pictures (*.png *.jpg *.jpeg *.webp)")
        if p:
            self.set_look(wallpaper=p)

    def set_look(self, **changes) -> None:
        for k, val in changes.items():
            setattr(self.look, k, val)
        problems = WS.apply_look(self.look, self.r) if WS else []
        theme.apply(QApplication.instance(), self.look)
        self._style()
        self.show_page(self.nav.currentRow())
        if problems:
            self.statusBar().showMessage("Couldn't change: " + ", ".join(problems), 6000)

    # ---------------------------------------------------------------- Wi-Fi
    def page_wifi(self) -> QWidget:
        w, v = self.frame("Wi-Fi", "Choose a network to connect.")
        nets = WS.wifi_networks(self.r) if WS else None
        if nets is None:
            v.addWidget(label("No Wi-Fi adapter found. A network cable works without any setup.", "muted"))
            v.addStretch()
            return w
        f, cv = card()
        lst = QListWidget()
        lst.setMinimumHeight(320)
        for n in nets:
            bars = "▂▄▆█"[: max(1, min(4, n.signal // 25 + 1))]
            it = QListWidgetItem(f"{bars}   {n.ssid}{'   🔒' if n.secure else ''}{'   ✓ connected' if n.active else ''}")
            it.setData(Qt.UserRole, n)
            lst.addItem(it)
        lst.itemDoubleClicked.connect(lambda it: self.join_wifi(it.data(Qt.UserRole)))
        cv.addWidget(lst)
        row = QHBoxLayout()
        row.addWidget(button("Refresh", fn=lambda: self.show_page(self.nav.currentRow())))
        row.addStretch()
        row.addWidget(button("Connect", True, fn=lambda: lst.currentItem() and self.join_wifi(lst.currentItem().data(Qt.UserRole))))
        cv.addLayout(row)
        v.addWidget(f)
        v.addStretch()
        return w

    def join_wifi(self, n) -> None:
        pw = ""
        if n.secure and not n.active:
            pw, ok = QInputDialog.getText(self, "Wi-Fi", f"Password for {n.ssid}:", QLineEdit.Password)
            if not ok:
                return
        ok, msg = WS.wifi_connect(n.ssid, pw, self.r)
        QMessageBox.information(self, APP, msg)
        self.show_page(self.nav.currentRow())

    # ---------------------------------------------------------------- display and sound
    def page_screen(self) -> QWidget:
        w, v = self.frame("Display and sound")
        f, cv = card()
        cv.addWidget(label("Volume"))
        vol = S.volume(self.r)
        row = QHBoxLayout()
        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, 150)
        mute = Switch("Mute")
        if vol is None:
            slider.setEnabled(False)
            mute.setEnabled(False)
            cv.addWidget(label("No sound output found.", "muted"))
        else:
            slider.setValue(vol[0])
            mute.setChecked(vol[1])
        val = label(f"{slider.value()} %")
        val.setFixedWidth(60)
        slider.valueChanged.connect(lambda x: (val.setText(f"{x} %"), S.set_volume(self.r, x)))
        mute.toggled.connect(lambda on: S.set_mute(self.r, on))
        row.addWidget(slider, 1)
        row.addWidget(val)
        row.addWidget(mute)
        cv.addLayout(row)
        v.addWidget(f)
        f2, cv2 = card()
        cv2.addWidget(label("Screens"))
        outs = S.outputs(self.r)
        if not outs:
            cv2.addWidget(label("Screen settings are available in the Future OS desktop session.", "muted"))
        for o in outs:
            r2 = QHBoxLayout()
            r2.addWidget(label(f"{o.name}   {o.mode}"), 1)
            r2.addWidget(label("Size of text and apps"))
            combo = QComboBox()
            scales = [1.0, 1.25, 1.5, 1.75, 2.0]
            combo.addItems([f"{round(s * 100)} %" for s in scales])
            combo.setCurrentIndex(min(range(len(scales)), key=lambda i: abs(scales[i] - o.scale)))
            combo.currentIndexChanged.connect(lambda i, name=o.name: S.set_scale(self.r, name, scales[i]))
            r2.addWidget(combo)
            cv2.addLayout(r2)
        night = Switch("Night light: warmer colours in the evening")
        night.setChecked(S.night_light_on(self.r))
        night.toggled.connect(lambda on: S.night_light(self.r, on))
        cv2.addWidget(night)
        v.addWidget(f2)
        f3, cv3 = card()
        cv3.addWidget(label("Tablet and touch"))
        r3 = QHBoxLayout()
        r3.addWidget(label("Tablet mode: bigger buttons and spacing for fingers"), 1)
        tm = QComboBox()
        tm.setAccessibleName("Tablet mode")
        names = {"auto": "Automatic", "on": "Always on", "off": "Off"}
        tm.addItems([names[m] for m in S.TABLET_MODES])
        tm.setCurrentIndex(S.TABLET_MODES.index(S.tablet_mode(self.r)))
        tm.currentIndexChanged.connect(lambda i: S.set_tablet_mode(self.r, S.TABLET_MODES[i]))
        r3.addWidget(tm)
        cv3.addLayout(r3)
        osk = Switch("On-screen keyboard when you tap a text box")
        osk.setChecked(S.keyboard_on(self.r))
        osk.toggled.connect(lambda on: S.set_keyboard(self.r, on))
        cv3.addWidget(osk)
        cv3.addWidget(label("Automatic switches to tablet mode when you fold or detach the keyboard. "
                            "The screen turns with the device when it has a rotation sensor.", "muted"))
        v.addWidget(f3)
        v.addStretch()
        return w

    # ---------------------------------------------------------------- updates
    def page_updates(self) -> QWidget:
        w, v = self.frame("Updates", "Security fixes and new versions of the apps and the system.")
        f, cv = card()
        ups = S.list_updates(self.r)
        sec = sum(u.security for u in ups)
        cv.addWidget(label("You're up to date" if not ups else
                           f"{len(ups)} update{'s' if len(ups) != 1 else ''} ready" +
                           (f", {sec} for security" if sec else ""), "big"))
        if ups:
            t = QTableWidget(len(ups), 3)
            t.setHorizontalHeaderLabels(["App or part", "New version", "Now"])
            t.verticalHeader().hide()
            t.setEditTriggers(QAbstractItemView.NoEditTriggers)
            for i, u in enumerate(ups):
                for j, x in enumerate((("🛡 " if u.security else "") + u.package, u.new, u.old)):
                    t.setItem(i, j, QTableWidgetItem(x))
            hh = t.horizontalHeader()
            hh.setSectionResizeMode(0, QHeaderView.Stretch)
            for j in (1, 2):
                hh.setSectionResizeMode(j, QHeaderView.ResizeToContents)
            t.resizeColumnsToContents()
            t.setMinimumHeight(min(360, 40 + 30 * len(ups)))
            cv.addWidget(t)
        row = QHBoxLayout()
        row.addWidget(button("Check again", fn=lambda: self.show_page(self.nav.currentRow())))
        row.addStretch()
        inst = button("Install updates", True, fn=self.install_updates)
        inst.setEnabled(bool(ups))
        row.addWidget(inst)
        cv.addLayout(row)
        cv.addWidget(label("A snapshot is taken first, so you can go back if an update causes trouble.", "muted"))
        v.addWidget(f)
        f2, cv2 = card()
        auto = Switch("Install security updates automatically")
        auto.setChecked(S.auto_updates_on(self.r))
        auto.toggled.connect(lambda on: self.wait(S.set_auto_updates, self.r, on) or self.statusBar().showMessage(
            "Couldn't change automatic updates", 5000))
        cv2.addWidget(auto)
        v.addWidget(f2)
        v.addStretch()
        return w

    def install_updates(self) -> None:
        self.admin("Installing updates", "update")
        self.show_page(self.nav.currentRow())

    # ---------------------------------------------------------------- snapshots
    def page_snapshots(self) -> QWidget:
        w, v = self.frame("Snapshots", "A snapshot saves how the system is right now. If something goes wrong "
                                       "after an update or a change, go back to how it was. Your own files in Home "
                                       "aren't touched: use Backup for those.")
        ok, why = S.snapshots_available(self.r)
        if not ok:
            f, cv = card()
            cv.addWidget(label(why))
            v.addWidget(f)
            v.addStretch()
            return w
        f, cv = card()
        snaps = S.list_snapshots(self.r)
        t = QTableWidget(len(snaps), 3)
        t.setHorizontalHeaderLabels(["When", "What", "#"])
        t.verticalHeader().hide()
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for i, s in enumerate(snaps):
            what = s.description or {"pre": "Before a change", "post": "After a change"}.get(s.kind, "Snapshot")
            for j, x in enumerate((s.date, ("★ " if s.important else "") + what, str(s.number))):
                it = QTableWidgetItem(x)
                it.setData(Qt.UserRole, s.number)
                t.setItem(i, j, it)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        for j in (0, 2):
            hh.setSectionResizeMode(j, QHeaderView.ResizeToContents)
        t.setColumnWidth(0, 170)
        t.setColumnWidth(1, 420)
        t.setMinimumHeight(300)
        cv.addWidget(t if snaps else label("No snapshots yet. Make one now, and one is made before every update.", "muted"))
        row = QHBoxLayout()
        row.addWidget(button("Make a snapshot", True, fn=self.make_snapshot))
        row.addStretch()

        def chosen():
            items = t.selectedItems()
            return items[0].data(Qt.UserRole) if items else None
        row.addWidget(button("Delete", fn=lambda: self.delete_snapshot(chosen())))
        row.addWidget(button("Go back to this…", fn=lambda: self.rollback(chosen())))
        cv.addLayout(row)
        v.addWidget(f)
        v.addStretch()
        return w

    def make_snapshot(self) -> None:
        text, ok = QInputDialog.getText(self, "Make a snapshot", "Describe it (optional):", text="Manual snapshot")
        if ok:
            good, out = self.wait(S.create_snapshot, self.r, text)
            if not good:
                QMessageBox.warning(self, APP, f"Couldn't make the snapshot.\n\n{out[-400:]}")
            self.show_page(self.nav.currentRow())

    def delete_snapshot(self, n) -> None:
        if n is None:
            return
        if QMessageBox.question(self, APP, f"Delete snapshot {n}?") == QMessageBox.Yes:
            good, out = self.wait(S.delete_snapshot, self.r, n)
            if not good:
                QMessageBox.warning(self, APP, f"Couldn't delete it.\n\n{out[-400:]}")
            self.show_page(self.nav.currentRow())

    def rollback(self, n) -> None:
        if n is None:
            QMessageBox.information(self, APP, "Choose a snapshot first.")
            return
        r = QMessageBox.question(self, "Go back to a snapshot",
                                 f"System files go back to how they were in snapshot {n}. Your files in Home stay as "
                                 "they are. A snapshot of how things are now is made first, so you can undo this.\n\n"
                                 "Restart afterwards. Go ahead?")
        if r == QMessageBox.Yes and self.admin(f"Going back to snapshot {n}", "snapshot-rollback", str(n)) == 0:
            if QMessageBox.question(self, APP, "Done. Restart now?") == QMessageBox.Yes:
                self.launch(["systemctl", "reboot"])
        self.show_page(self.nav.currentRow())

    # ---------------------------------------------------------------- backup
    def page_backup(self) -> QWidget:
        w, v = self.frame("Backup", "Copies of your files on a USB drive. Each backup only stores what changed, "
                                    "so it's quick and you can go back to any day.")
        s = self.settings
        tgt = B.find_target(s)
        f, cv = card()
        cv.addWidget(label("Backup drive"))
        row = QHBoxLayout()
        self.drive_box = QComboBox()
        self.drive_box.setMinimumWidth(380)
        ds = B.drives()
        if s.target:
            self.drive_box.addItem(f"{s.target}" + ("" if tgt else "  (not plugged in)"), (s.target, s.drive_uuid))
        for d in ds:
            path = str(Path(d.mount) / "FutureBackup")
            if path != s.target:
                self.drive_box.addItem(f"{'🔌 ' if d.removable else ''}{d.label}  ({d.free_gb:g} GB free of {d.size_gb:g})",
                                       (path, d.uuid))
        if not self.drive_box.count():
            self.drive_box.addItem("Plug in a USB drive, or choose a folder", None)
        self.drive_box.currentIndexChanged.connect(self.drive_changed)
        row.addWidget(self.drive_box, 1)
        row.addWidget(button("Choose a folder…", fn=self.pick_target))
        cv.addLayout(row)
        sched = QComboBox()
        sched.addItems(["Every day", "Every week", "Only when I click Back up now"])
        sched.setCurrentIndex({"daily": 0, "weekly": 1, "off": 2}.get(s.schedule, 0))
        sched.currentIndexChanged.connect(lambda i: self.set_schedule(["daily", "weekly", "off"][i]))
        r2 = QHBoxLayout()
        r2.addWidget(label("Back up automatically"))
        r2.addWidget(sched)
        r2.addStretch()
        cv.addLayout(r2)
        skip = Switch("Leave out the Downloads folder")
        skip.setChecked(s.skip_downloads)
        skip.toggled.connect(lambda on: (setattr(s, "skip_downloads", on), s.save()))
        cv.addWidget(skip)
        self.bk_progress = QProgressBar()
        self.bk_progress.hide()
        self.bk_status = label("", "muted")
        cv.addWidget(self.bk_progress)
        cv.addWidget(self.bk_status)
        r3 = QHBoxLayout()
        r3.addStretch()
        self.bk_btn = button("Back up now", True, fn=self.backup_now)
        r3.addWidget(self.bk_btn)
        cv.addLayout(r3)
        v.addWidget(f)
        f2, cv2 = card()
        cv2.addWidget(label("Your backups"))
        sets = B.list_sets(B.backup_root(tgt)) if tgt else []
        lst = QListWidget()
        lst.setMinimumHeight(220)
        for b in sets:
            it = QListWidgetItem(f"🗂  {b.label}")
            it.setData(Qt.UserRole, str(b.path))
            lst.addItem(it)
        if not sets:
            it = QListWidgetItem("No backups on this drive yet." if tgt else "Plug in your backup drive to see its backups.")
            it.setFlags(Qt.NoItemFlags)
            lst.addItem(it)
        lst.itemDoubleClicked.connect(lambda it: self.open_restore(it))
        cv2.addWidget(lst)
        r4 = QHBoxLayout()
        r4.addWidget(label("Keeps one backup a day for a week, one a week for a month, and one a month for 6 months.",
                           "muted"), 1)
        r4.addWidget(button("Restore files…", fn=lambda: self.open_restore(lst.currentItem())))
        cv2.addLayout(r4)
        v.addWidget(f2)
        v.addStretch()
        if self.thread is not None:
            self.bk_btn.setEnabled(False)
            self.bk_progress.show()
            self.bk_status.setText("Backing up…")
        return w

    def drive_changed(self, i: int) -> None:
        data = self.drive_box.itemData(i)
        if data:
            self.settings.target, self.settings.drive_uuid = data
            self.settings.save()

    def pick_target(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Back up into", "/media")
        if d:
            self.settings.target = str(Path(d) / "FutureBackup") if Path(d).name != "FutureBackup" else d
            self.settings.drive_uuid = next((x.uuid for x in B.drives() if d.startswith(x.mount)), "")
            self.settings.save()
            self.show_page(self.nav.currentRow())

    def set_schedule(self, sched: str) -> None:
        self.settings.schedule = sched
        self.settings.save()
        B.write_timer(sched, runner=self.r)

    def backup_now(self) -> None:
        s = self.settings
        if not s.target:
            QMessageBox.information(self, APP, "Choose where to back up first: plug in a USB drive or choose a folder.")
            return
        target = Path(s.target)
        if not B.find_target(s):
            try:
                target.mkdir(parents=True, exist_ok=True)
            except OSError:
                QMessageBox.information(self, APP, "The backup drive isn't plugged in.")
                return
        self.bk_btn.setEnabled(False)
        self.bk_progress.setRange(0, 100)
        self.bk_progress.setValue(0)
        self.bk_progress.show()
        self.bk_status.setText("Backing up…")
        self.thread = QThread(self)
        self.worker = BackupWorker(s, target)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.backup_progress)
        self.worker.done.connect(self.backup_done)
        self.thread.start()

    def backup_progress(self, pct: int, text: str) -> None:
        if self.pages.get("backup") is self.stack.currentWidget():
            self.bk_progress.setValue(pct)
            self.bk_status.setText(f"Backing up… {pct} %")

    def backup_done(self, bset, error: str) -> None:
        self.thread.quit()
        self.thread.wait()
        self.thread = None
        if error:
            QMessageBox.warning(self, APP, error)
        else:
            self.statusBar().showMessage(f"Backup finished: {bset.label}", 8000)
        if self.nav.currentRow() == [p[0] for p in PAGES].index("backup"):
            self.show_page(self.nav.currentRow())

    def open_restore(self, it) -> None:
        if not it or not it.data(Qt.UserRole):
            QMessageBox.information(self, APP, "Choose a backup in the list first.")
            return
        p = Path(it.data(Qt.UserRole))
        import time
        RestoreDialog(self, B.BackupSet(p, time.mktime(time.strptime(p.name, B.STAMP)))).exec()

    # ---------------------------------------------------------------- privacy and security
    def page_security(self) -> QWidget:
        w, v = self.frame("Privacy and security")
        f, cv = card()
        fw = Switch("Firewall: block connections nobody asked for")
        fw.setChecked(S.firewall_on(self.r))
        fw.toggled.connect(lambda on: self.wait(S.set_firewall, self.r, on) or (
            QMessageBox.warning(self, APP, "Couldn't change the firewall."), fw.blockSignals(True),
            fw.setChecked(not on), fw.blockSignals(False)))
        cv.addWidget(fw)
        shield = S.shield_active(self.r)
        r = QHBoxLayout()
        r.addWidget(label("Future Shield is protecting this computer" if shield else
                          "Future Shield's scanner isn't running", "ok" if shield else "warn"), 1)
        r.addWidget(button("Open Future Shield", fn=lambda: self.launch(["future-shield"])))
        cv.addLayout(r)
        v.addWidget(f)
        f2, cv2 = card()
        cv2.addWidget(label("Privacy"))
        choices = self.load_choices()
        recent = Switch("Remember recently opened files")
        recent.setChecked(choices.recent_files)
        crash = Switch("Send crash reports to help fix bugs")
        crash.setChecked(choices.crash_reports)
        ai = Switch("Let the assistant use online AI services (it works offline without this)")
        ai.setChecked(choices.ai_cloud)
        for sw in (recent, crash, ai):
            cv2.addWidget(sw)

        def save_privacy(*_):
            choices.recent_files, choices.crash_reports, choices.ai_cloud = (recent.isChecked(), crash.isChecked(),
                                                                             ai.isChecked())
            if WS:
                WS.apply_privacy(choices, self.r)
        for sw in (recent, crash, ai):
            sw.toggled.connect(save_privacy)
        cv2.addWidget(label("Future OS sends nothing about you unless you turn it on here.", "muted"))
        v.addWidget(f2)
        v.addStretch()
        return w

    def load_choices(self):
        if not WS:
            class C:  # noqa: D401 - simple stand-in
                recent_files, crash_reports, ai_cloud = True, False, False
            return C()
        import json
        c = WS.Choices()
        try:
            for k, val in json.loads((theme.config_dir() / "choices.json").read_text()).items():
                if hasattr(c, k):
                    setattr(c, k, val)
        except (OSError, ValueError):
            pass
        return c

    # ---------------------------------------------------------------- about
    def page_about(self) -> QWidget:
        o = S.overview()
        w, v = self.frame("About this computer")
        f, cv = card()
        rows = [("System", o.os), ("Computer name", o.hostname), ("Processor", f"{o.cpu} ({o.cores} cores)"),
                ("Memory", f"{o.ram_gb:g} GB"), ("Storage", f"{o.disk_gb:g} GB ({o.disk_free_gb:g} GB free)")]
        g = QGridLayout()
        for i, (k, val) in enumerate(rows):
            g.addWidget(label(k, "muted"), i, 0)
            g.addWidget(label(val), i, 1)
        cv.addLayout(g)
        cv.addWidget(button("Rename this computer…", fn=self.rename), 0, Qt.AlignLeft)
        v.addWidget(f)
        v.addWidget(label("Future OS is free software built on Debian, KDE Plasma and many open-source projects.", "muted"))
        v.addStretch()
        return w

    def rename(self) -> None:
        name, ok = QInputDialog.getText(self, APP, "New computer name (letters, numbers and dashes):")
        if ok and name.strip():
            good, msg = self.wait(S.set_hostname, self.r, name.strip())
            if not good:
                QMessageBox.warning(self, APP, msg or "Couldn't rename the computer.")
            self.show_page(self.nav.currentRow())

    def closeEvent(self, e) -> None:
        if self.thread is not None:
            QMessageBox.information(self, APP, "A backup is still running. Please wait for it to finish "
                                               "before closing Control Centre.")
            e.ignore()
            return
        super().closeEvent(e)


def backup_now_cli(quiet: bool) -> int:
    """Used by the backup timer: back up if the drive is plugged in, else do nothing."""
    s = B.Settings.load()
    if not s.target or s.schedule == "off" and quiet:
        return 0
    target = B.find_target(s)
    if not target:
        if not quiet:
            print("The backup drive isn't plugged in.")
        return 0
    try:
        b = B.run_backup(s, target)
    except B.BackupError as e:
        print(e, file=sys.stderr)
        subprocess.run(["notify-send", "-a", "Future Backup", "Backup didn't finish", str(e)], check=False)
        return 1
    if not quiet:
        print(f"Backed up to {b.path}")
    subprocess.run(["notify-send", "-a", "Future Backup", "-i", "drive-removable-media", "Backup finished",
                    f"Your files were copied to the backup drive ({b.label})."], check=False)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    if "--backup-now" in argv:
        return backup_now_cli("--quiet" in argv)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP)
    app.setDesktopFileName("future-control")
    if theme:
        theme.apply(app)
        theme.apply_app(app)
    start = next((a.split("=", 1)[1] for a in argv[1:] if a.startswith("--page=")), "home")
    w = ControlCentre(start=start)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
