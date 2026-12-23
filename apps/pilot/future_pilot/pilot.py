"""Pilot core: every action passes the safety policy, then your approval."""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .backend import Backend, Element, PilotError, summarise

# Apps Pilot will never touch, matched against the app name (case-insensitive).
BLOCKED_APPS = re.compile(
    r"polkit|pkexec|authenticat|kwallet|keyring|password|seahorse|keepass|"
    r"future shield|future-shield|systemsettings|system settings|plasmashell|"
    r"konsole|terminal|xterm|ksshaskpass|sddm|kscreenlocker|future pilot|future orb",
    re.I,
)
# Element names Pilot will never press or type into.
BLOCKED_NAMES = re.compile(r"password|passphrase|\bpin\b|secret|private key|cvv|card number", re.I)
MAX_TEXT = 2000
MIN_GAP_SECONDS = 0.5


def state_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.cache")
    p = Path(base) / "future-pilot"
    p.mkdir(parents=True, exist_ok=True)
    return p


def stop_file() -> Path:
    return state_dir() / "STOPPED"


def is_stopped() -> bool:
    return stop_file().exists()


def stop() -> None:
    stop_file().write_text(str(time.time()))


def resume() -> None:
    stop_file().unlink(missing_ok=True)


@dataclass
class Request:
    kind: str          # "click" or "type"
    app_name: str
    element: Element
    detail: str        # action name or text preview

    def sentence(self) -> str:
        what = f"{self.element.role} '{self.element.name or self.element.id}'"
        if self.kind == "type":
            preview = self.detail if len(self.detail) <= 120 else self.detail[:117] + "..."
            return f"Type into the {what} in {self.app_name}:\n\n{preview}"
        return f"{self.detail.capitalize()} the {what} in {self.app_name}"


# An approver returns "allow", "deny" or "stop".
Approver = Callable[[Request], str]


class Pilot:
    def __init__(self, backend: Backend, approver: Approver,
                 log_path: Optional[Path] = None) -> None:
        self.backend = backend
        self.approver = approver
        self.log_path = log_path or state_dir() / "actions.log"
        self._last = 0.0

    # ---- read-only -------------------------------------------------------
    def list_apps(self) -> str:
        self._check_running()
        rows = [f"{a.index}: {a.name}" for a in self.backend.apps()
                if not BLOCKED_APPS.search(a.name)]
        return "\n".join(rows) or "(no accessible apps are open)"

    def describe(self, app: int) -> str:
        self._check_running()
        name = self._app_name(app)
        els = [e for e in self.backend.elements(app) if e.role != "password text"]
        return f"App {app}: {name}\n" + summarise(els)

    # ---- actions ---------------------------------------------------------
    def click(self, app: int, element_id: str, action: str = "") -> str:
        el, name = self._guard(app, element_id)
        if not el.actions:
            raise PilotError("That element cannot be pressed")
        action = action or el.actions[0]
        self._approve(Request("click", name, el, action))
        self.backend.do_action(app, element_id, action)
        self._log(f"{action} {name} {element_id} '{el.name}'")
        return f"Done: {action} on '{el.name or element_id}' in {name}"

    def type_text(self, app: int, element_id: str, text: str) -> str:
        el, name = self._guard(app, element_id)
        if not el.editable:
            raise PilotError("That element is not an editable text field")
        if len(text) > MAX_TEXT:
            raise PilotError(f"Text is longer than {MAX_TEXT} characters")
        self._approve(Request("type", name, el, text))
        self.backend.set_text(app, element_id, text)
        self._log(f"type {name} {element_id} '{el.name}' ({len(text)} chars)")
        return f"Typed {len(text)} characters into '{el.name or element_id}' in {name}"

    # ---- internals -------------------------------------------------------
    def _check_running(self) -> None:
        if is_stopped():
            raise PilotError("Future Pilot is stopped. The user can resume it with 'future-pilot resume'.")

    def _app_name(self, app: int) -> str:
        for a in self.backend.apps():
            if a.index == app:
                if BLOCKED_APPS.search(a.name):
                    raise PilotError(f"Future Pilot is not allowed to control {a.name}")
                return a.name
        raise PilotError(f"No app with index {app}")

    def _guard(self, app: int, element_id: str) -> tuple[Element, str]:
        self._check_running()
        name = self._app_name(app)
        el = self.backend.element(app, element_id)
        if el.role == "password text" or BLOCKED_NAMES.search(el.name):
            raise PilotError("Future Pilot never touches password or secret fields")
        if not el.showing:
            raise PilotError("That element is not on screen")
        wait = MIN_GAP_SECONDS - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        return el, name

    def _approve(self, req: Request) -> None:
        answer = self.approver(req)
        self._last = time.monotonic()
        if answer == "stop":
            stop()
            self._log(f"STOPPED by user at: {req.sentence()!r}")
            raise PilotError("The user stopped Future Pilot")
        if answer != "allow":
            self._log(f"denied: {req.sentence()!r}")
            raise PilotError("The user declined this action")

    def _log(self, line: str) -> None:
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line.replace("\n", " ") + "\n")
