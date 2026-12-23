"""Approval dialog. Runs as its own process so it always gets focus.

Exit code 0 = allow, 1 = deny (also on timeout or close), 2 = stop Pilot.
Esc denies. The dialog cannot be answered by Pilot itself: it refuses to list
its own process, and it is named so the blocked-app rule matches it.
"""
from __future__ import annotations

import subprocess
import sys

from .pilot import Request

TIMEOUT_S = 30


def qt_approver(req: Request) -> str:
    try:
        r = subprocess.run([sys.executable, "-m", "future_pilot.approve", req.sentence()],
                           timeout=TIMEOUT_S + 5)
    except subprocess.TimeoutExpired:
        return "deny"
    return {0: "allow", 2: "stop"}.get(r.returncode, "deny")


def main() -> int:  # pragma: no cover - GUI
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel,
                                   QPushButton, QVBoxLayout)

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Future Pilot approval")  # matches BLOCKED_APPS
    app.setDesktopFileName("future-pilot")
    dlg = QDialog()
    dlg.setWindowTitle("Future Pilot: allow this action?")
    dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    dlg.setMinimumWidth(460)
    lay = QVBoxLayout(dlg)
    head = QLabel("<b>Ultron wants to control your screen</b>")
    body = QLabel(sys.argv[1] if len(sys.argv) > 1 else "")
    body.setWordWrap(True)
    body.setTextInteractionFlags(Qt.TextSelectableByMouse)
    left = QLabel()
    lay.addWidget(head)
    lay.addWidget(body)
    lay.addWidget(left)
    row = QHBoxLayout()
    stop_btn = QPushButton("Stop Pilot")
    deny = QPushButton("Deny")
    allow = QPushButton("Allow once")
    deny.setDefault(True)
    for b in (stop_btn, deny, allow):
        row.addWidget(b)
    lay.addLayout(row)
    result = {"code": 1}

    def finish(code: int) -> None:
        result["code"] = code
        dlg.accept()

    allow.clicked.connect(lambda: finish(0))
    deny.clicked.connect(lambda: finish(1))
    stop_btn.clicked.connect(lambda: finish(2))
    remaining = {"s": TIMEOUT_S}

    def tick() -> None:
        remaining["s"] -= 1
        left.setText(f"Denies automatically in {remaining['s']} s")
        if remaining["s"] <= 0:
            finish(1)

    t = QTimer(dlg)
    t.timeout.connect(tick)
    t.start(1000)
    tick()
    dlg.exec()
    return result["code"]


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
