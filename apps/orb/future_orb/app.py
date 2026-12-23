"""The orb: a round, always-on-top button. Click it to talk to Ultron.

Left-click: open or close the chat panel.  Drag: move it.
Right-click: menu (Ultron in a terminal, stop/resume Future Pilot, quit). Ultron's engine is Goose.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import sys

import os

from PySide6.QtCore import QObject, QPoint, QPointF, Qt, QThread, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtGui import (QColor, QGuiApplication, QPainter, QPen,
                           QRadialGradient)
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLineEdit, QMenu,
                               QPushButton, QTextBrowser, QVBoxLayout, QWidget)

from . import aiconfig
from .client import LOADING, UltronClient, UltronError

ORB = 76
SUN = QColor("#ffb547")
SKY = QColor("#1b2a4a")


WARM_AFTER_MS = 180_000   # let the desktop settle after login before loading the offline AI


class Warmer(QObject):
    """Loads the offline model in the background (Ollama runs at low priority, so the desktop comes first)."""
    done = Signal(bool)

    def __init__(self, client: UltronClient) -> None:
        super().__init__()
        self.client = client

    def run(self) -> None:
        self.done.emit(self.client.warm())


def keep_awake(on: bool, cookie: int | None = None) -> int | None:
    """Stop the screen locking while Ultron works (the 0.6.3 test locked mid-answer). Returns the cookie."""
    try:
        from PySide6.QtDBus import QDBusConnection, QDBusInterface
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            return None
        ss = QDBusInterface("org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver", bus)
        if not ss.isValid():
            return None
        if on:
            reply = ss.call("Inhibit", "future-orb", "Ultron is answering a question")
            args = reply.arguments()
            return int(args[0]) if args else None
        if cookie is not None:
            ss.call("UnInhibit", cookie)
    except Exception:
        pass
    return None


class Worker(QObject):
    done = Signal(str, bool)

    def __init__(self, client: UltronClient, text: str) -> None:
        super().__init__()
        self.client, self.text = client, text

    def run(self) -> None:
        try:
            self.done.emit(self.client.ask(self.text), True)
        except UltronError as exc:
            self.done.emit(str(exc), False)


class Panel(QFrame):
    def __init__(self, client: UltronClient) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.client = client
        self.setObjectName("panel")
        self.setStyleSheet("""
            #panel { background: #111a2e; border: 1px solid #ffb547; border-radius: 14px; }
            QTextBrowser { background: transparent; color: #e8ecf5; border: none; font-size: 14px; }
            QLineEdit { background: #1e2a44; color: white; border-radius: 8px; padding: 8px; font-size: 14px; }
            QPushButton { background: #ffb547; color: #111a2e; border-radius: 8px; padding: 8px 14px; font-weight: bold; }
        """)
        self.resize(380, 440)
        lay = QVBoxLayout(self)
        self.log = QTextBrowser()
        self.log.setOpenExternalLinks(False)
        self.entry = QLineEdit(placeholderText="Ask Ultron…")
        send = QPushButton("Ask")
        row = QHBoxLayout()
        row.addWidget(self.entry)
        row.addWidget(send)
        lay.addWidget(self.log)
        lay.addLayout(row)
        self.entry.returnPressed.connect(self.submit)
        send.clicked.connect(self.submit)
        self._thread: QThread | None = None
        self.on_loading = None          # set by the orb: start loading the offline AI now
        self.before_ask = None          # set by the orb: make sure the offline AI is loading
        self.say("Ultron", "Hi. Ask me anything. If you let me use Future Pilot, "
                 "I will ask before every click.", "#ffb547")
        self.say("Tip", "Music: try \u201cplay something relaxing\u201d, \u201cplay my liked songs\u201d, "
                 "\u201cnext song\u201d or \u201cwhat's playing?\u201d", "#7fd1ff")
        if aiconfig.current() is None and aiconfig.mode() == "auto":
            self.say("Ultron", aiconfig.OFF_HINT, "#9fb3d9")

    def say(self, who: str, text: str, colour: str = "#9fb3d9") -> None:
        safe = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace("\n", "<br>"))
        self.log.append(f'<p><b style="color:{colour}">{who}</b><br>{safe}</p>')

    def submit(self) -> None:
        text = self.entry.text().strip()
        if not text or self._thread is not None:
            return
        self.entry.clear()
        self.say("You", text, "#7fd1ff")
        if self.before_ask:
            self.before_ask()
        self.entry.setPlaceholderText("Ultron is thinking…")
        self._awake = keep_awake(True)
        self._thread = QThread(self)
        self._worker = Worker(self.client, text)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._answer)
        self._thread.start()

    def _answer(self, text: str, ok: bool) -> None:
        loading = not ok and text == LOADING
        if not ok and text in (aiconfig.OFF_HINT, aiconfig.OFF_BY_USER):
            ok = True       # not a fault: say it in Ultron's voice
        self.say("Ultron" if ok or loading else "Problem", text, "#ffb547" if ok or loading else "#ff6b6b")
        self.entry.setPlaceholderText("Ask Ultron…")
        keep_awake(False, getattr(self, "_awake", None))
        self._awake = None
        if loading and self.on_loading:
            self.on_loading()
        if self._thread:
            self._thread.quit()
            self._thread.wait()
            self._thread = None

    def keyPressEvent(self, e) -> None:  # Esc hides the panel
        if e.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)


class Orb(QWidget):
    def __init__(self) -> None:
        # the orb never takes keyboard focus (at login or when clicked); only the chat panel does
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAccessibleName("Future Orb")
        self.setAccessibleDescription("Click to talk to Ultron. Meta+Space also opens it.")
        self.setFixedSize(ORB + 12, ORB + 12)
        self.setToolTip("Future Orb: click to talk to Ultron")
        # the lighter model on a small PC can take minutes per answer while memory is tight: wait longer
        self.client = UltronClient(timeout=300.0 if aiconfig.big_enough() else 900.0)
        self.panel = Panel(self.client)
        self.panel.on_loading = lambda: self.warm()
        self.panel.before_ask = self._before_ask
        self.online = False
        self.phase = 0.0
        self._press: QPoint | None = None
        self._moved = False
        anim = QTimer(self)
        anim.timeout.connect(self._tick)
        anim.start(50)
        health = QTimer(self)
        health.timeout.connect(self._check)
        health.start(5000)
        QTimer.singleShot(200, self._check)
        self.warming = False
        self._warm_thread: QThread | None = None
        QTimer.singleShot(WARM_AFTER_MS, self.warm)
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.right() - self.width() - 24, geo.bottom() - self.height() - 24)

    def _before_ask(self) -> None:
        """First question before the offline AI is in memory: start loading it now (not in 3 minutes)
        and say that this answer will be slow."""
        if aiconfig.current() is None or self.client.model_loaded():
            return
        first = self._warm_thread is None
        self.warm()
        if first:
            self.panel.say("Ultron", "Loading the offline AI first. On this PC that can take a few minutes, "
                           "so this answer may be slow. Later answers are quicker.", "#9fb3d9")

    def warm(self) -> None:
        # Below 6 GB the offline AI stays off unless the user chose the lighter model (aiconfig).
        if self._warm_thread is not None or aiconfig.current() is None:
            return
        self.warming = True
        self._warm_thread = QThread(self)
        self._warmer = Warmer(self.client)
        self._warmer.moveToThread(self._warm_thread)
        self._warm_thread.started.connect(self._warmer.run)
        self._warmer.done.connect(self._warmed)
        self._warm_thread.start()
        self._check()

    def _warmed(self, _ok: bool) -> None:
        self.warming = False
        if self._warm_thread:
            self._warm_thread.quit()
            self._warm_thread.wait()
            self._warm_thread = None
        self._check()

    def _check(self) -> None:
        self.online = self.client.healthy()
        state = ("loading its offline AI" if self.warming else "ready") if self.online else "not running"
        if self.online and not self.warming and aiconfig.current() is None:
            state = "ready (offline AI off on this PC)"
        self.setToolTip("Future Orb: Ultron is " + state)

    def _tick(self) -> None:
        self.phase = (self.phase + 0.08) % (2 * math.pi)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        glow = 4 + 2 * math.sin(self.phase)
        ring = SUN if self.online else QColor("#7b8496")
        p.setPen(QPen(QColor(ring.red(), ring.green(), ring.blue(), 110), glow))
        p.drawEllipse(c, ORB / 2, ORB / 2)
        g = QRadialGradient(c + QPointF(0, ORB * 0.18), ORB / 2)
        g.setColorAt(0, ring)
        g.setColorAt(0.55, QColor("#c0603a") if self.online else QColor("#3b4252"))
        g.setColorAt(1, SKY)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, ORB / 2 - 3, ORB / 2 - 3)
        # Three horizon lines, as in the Future OS logo
        p.setPen(QPen(QColor(255, 255, 255, 170), 2))
        for i, w in enumerate((0.55, 0.42, 0.28)):
            y = c.y() + ORB * (0.10 + 0.09 * i)
            p.drawLine(QPointF(c.x() - ORB * w / 2, y), QPointF(c.x() + ORB * w / 2, y))

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self._press = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._moved = False
            # On Wayland, let the compositor move the window.
            handle = self.windowHandle()
            if QGuiApplication.platformName().startswith("wayland") and handle:
                self._moved = handle.startSystemMove()

    def mouseMoveEvent(self, e) -> None:
        if self._press is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._press)
            self._moved = True

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and not self._moved:
            self.toggle_panel()
        self._press = None

    def toggle_panel(self) -> None:
        if self.panel.isVisible():
            self.panel.hide()
            return
        geo = QGuiApplication.primaryScreen().availableGeometry()
        x = max(geo.left(), min(self.x() + self.width() - self.panel.width(), geo.right() - self.panel.width()))
        y = self.y() - self.panel.height() - 8
        if y < geo.top():
            y = self.y() + self.height() + 8
        self.panel.move(x, y)
        self.panel.show()
        self.panel.raise_()
        self.panel.activateWindow()
        self.panel.entry.setFocus()

    def contextMenuEvent(self, e) -> None:
        m = QMenu(self)
        m.addAction("Talk to Ultron", self.toggle_panel)
        m.addAction("New conversation", self._new)
        m.addAction("Open Ultron in a terminal", lambda: _launch(["konsole", "-e", "goose", "session"]))
        if shutil.which("future-pilot"):
            m.addSeparator()
            m.addAction("Stop Future Pilot now", lambda: _launch(["future-pilot", "stop"]))
            m.addAction("Allow Future Pilot again", lambda: _launch(["future-pilot", "resume"]))
        m.addSeparator()
        m.addAction("Hide orb", QApplication.quit)
        m.exec(e.globalPos())

    def _new(self) -> None:
        self.client.reset()
        self.panel.log.clear()
        self.panel.say("Ultron", "New conversation started.", "#ffb547")


def _launch(cmd: list[str]) -> None:
    if shutil.which(cmd[0]):
        subprocess.Popen(cmd, start_new_session=True)


def instance_name() -> str:
    return f"future-orb-{os.getuid()}"


def already_running(name: str, message: bytes) -> bool:
    """True if another orb answers on our socket; it is sent `message` ("open" or "ping")."""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(500):
        return False
    sock.write(message + b"\n")
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def listen(name: str, orb: "Orb") -> QLocalServer:
    """Become the one orb for this user. A second start (for example after unlocking) just
    asks this one to open its panel when started with --open, and then quits."""
    server = QLocalServer(orb)
    server.setSocketOptions(QLocalServer.UserAccessOption)
    if not server.listen(name):
        QLocalServer.removeServer(name)     # stale socket left by a crash
        server.listen(name)

    def accept() -> None:
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()

            def read(c=conn) -> None:
                if b"open" in bytes(c.readAll()) and not orb.panel.isVisible():
                    orb.toggle_panel()
            conn.readyRead.connect(read)
            conn.disconnected.connect(conn.deleteLater)
    server.newConnection.connect(accept)
    return server


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Future Orb")
    app.setDesktopFileName("future-orb")
    app.setQuitOnLastWindowClosed(False)
    name = instance_name()
    if already_running(name, b"open" if "--open" in sys.argv else b"ping"):
        return 0
    orb = Orb()
    orb._server = listen(name, orb)
    orb.show()
    if "--open" in sys.argv:
        orb.toggle_panel()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
