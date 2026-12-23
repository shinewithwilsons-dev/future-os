"""Future Link: phones and tablets alongside Future OS.

Built on KDE Connect (installed with Future OS; the phone or tablet runs the free "KDE Connect" app).
This module wraps `kdeconnect-cli` and adds Ultron shortcuts: the phone can run a fixed list of
Future Link commands on the PC, and the answer comes back to the phone as a notification.
Nothing here opens new network ports or lets the phone run anything outside that list.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

CLI = "kdeconnect-cli"
# KDE Connect's own ports (LAN discovery and transfers); opened for the local network only
PORTS = "1714:1764"


class Runner:
    """Runs commands; tests swap in a fake."""
    def run(self, cmd: list[str], timeout: float = 20) -> tuple[int, str]:
        if not shutil.which(cmd[0]):
            return 127, f"{cmd[0]} is not installed"
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            return p.returncode, (p.stdout + p.stderr).strip()
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 1, str(exc)


@dataclass
class Device:
    id: str
    name: str
    paired: bool = False
    reachable: bool = False

    @property
    def status(self) -> str:
        if self.paired and self.reachable:
            return "Connected"
        if self.paired:
            return "Paired, not nearby"
        return "Ready to pair" if self.reachable else "Not nearby"


_LINE = re.compile(r"^-\s+(?P<name>.+?):\s+(?P<id>[0-9A-Za-z_{}-]+)\s+\((?P<flags>[^)]*)\)\s*$")


def parse_devices(text: str) -> list[Device]:
    """Parse `kdeconnect-cli --list-devices` lines like '- Pixel 8: 1a2b3c (paired and reachable)'."""
    out = []
    for line in text.splitlines():
        m = _LINE.match(line.strip())
        if not m:
            continue
        flags = m["flags"].lower()
        paired = "paired" in flags and "unpaired" not in flags and "not paired" not in flags
        reachable = "reachable" in flags and "unreachable" not in flags and "not reachable" not in flags
        out.append(Device(m["id"], m["name"].strip(), paired, reachable))
    return out


class Link:
    def __init__(self, runner: Runner | None = None, config: Path | None = None) -> None:
        self.r = runner or Runner()
        self.config = config or Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kdeconnect"

    def available(self) -> bool:
        return self.r.run([CLI, "--version"])[0] == 0

    def devices(self) -> list[Device]:
        self.r.run([CLI, "--refresh"], timeout=5)
        code, out = self.r.run([CLI, "--list-devices"])
        return parse_devices(out) if code == 0 else []

    def my_name(self) -> str:
        code, out = self.r.run([CLI, "--my-name"])
        return out.strip() if code == 0 and out.strip() else os.uname().nodename

    def pair(self, dev: str) -> tuple[bool, str]:
        code, out = self.r.run([CLI, "--pair", "-d", dev])
        return code == 0, ("Check your phone or tablet and tap Accept." if code == 0 else out)

    def unpair(self, dev: str) -> bool:
        return self.r.run([CLI, "--unpair", "-d", dev])[0] == 0

    def ping(self, dev: str, msg: str) -> bool:
        return self.r.run([CLI, "-d", dev, "--ping-msg", msg[:1500]])[0] == 0

    def send_file(self, dev: str, path: Path) -> bool:
        return self.r.run([CLI, "-d", dev, "--share", str(Path(path).resolve())], timeout=60)[0] == 0

    def send_text(self, dev: str, text: str) -> bool:
        return self.r.run([CLI, "-d", dev, "--share-text", text])[0] == 0

    def ring(self, dev: str) -> bool:
        """Make a lost phone ring."""
        return self.r.run([CLI, "-d", dev, "--ring"])[0] == 0

    # ----- Ultron shortcuts on the phone (KDE Connect "Run command") -----
    SHORTCUTS = {
        "brief": "Ultron: my day",
        "clipboard": "Ultron: explain what I copied",
        "status": "Future OS: is my PC OK?",
        "lock": "Future OS: lock my PC",
    }

    def _runcommand_file(self, dev: str) -> Path:
        return self.config / dev / "kdeconnect_runcommand" / "config"

    def shortcuts_on(self, dev: str) -> bool:
        f = self._runcommand_file(dev)
        return f.exists() and "future-link-ask" in f.read_text(errors="replace")

    def set_shortcuts(self, dev: str, on: bool) -> None:
        """Write the phone's Run command list: only these fixed commands, each running future-link-ask."""
        f = self._runcommand_file(dev)
        existing = {}
        if f.exists():
            m = re.search(r"commands=@ByteArray\((.*)\)\s*$", f.read_text(errors="replace"), re.M)
            if m:
                try:
                    existing = json.loads(m.group(1).replace('\\"', '"'))
                except ValueError:
                    existing = {}
        keep = {k: v for k, v in existing.items() if "future-link-ask" not in str(v.get("command", ""))}
        if on:
            for key, name in self.SHORTCUTS.items():
                keep[uuid.uuid5(uuid.NAMESPACE_URL, f"future-link/{key}").hex] = {
                    "name": name, "command": f"future-link-ask {key} {dev}"}
        f.parent.mkdir(parents=True, exist_ok=True)
        blob = json.dumps(keep, separators=(",", ":")).replace('"', '\\"')
        f.write_text(f"[General]\ncommands=@ByteArray({blob})\n")


# ----- answers for the shortcuts (run by KDE Connect on the PC, reply goes back as a notification) -----
def _clipboard(r: Runner) -> str:
    for cmd in (["wl-paste", "--no-newline"], ["xclip", "-o", "-selection", "clipboard"]):
        code, out = r.run(cmd, timeout=5)
        if code == 0 and out.strip():
            return out.strip()[:4000]
    return ""


def pc_status(r: Runner) -> str:
    parts = []
    code, out = r.run(["systemctl", "is-active", "clamav-clamonacc"])
    parts.append("Virus protection on" if out.strip() == "active" else "Virus protection OFF")
    try:
        mem = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines() if ":" in l)
        tot, av = int(mem["MemTotal"].split()[0]), int(mem["MemAvailable"].split()[0])
        parts.append(f"memory {round((tot - av) * 100 / tot)}% used")
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        pass
    st = shutil.disk_usage("/")
    parts.append(f"disk {round(st.used * 100 / st.total)}% full")
    code, out = r.run(["apt", "list", "--upgradable"], timeout=30)
    n = sum("[upgradable from" in l for l in out.splitlines()) if code == 0 else 0
    parts.append(f"{n} update{'s' if n != 1 else ''} waiting" if n else "up to date")
    return "Your PC: " + ", ".join(parts) + "."


def answer(key: str, r: Runner | None = None, ultron=None) -> str:
    """Build the reply for one shortcut. `ultron` is a future_orb UltronClient (or a stand-in)."""
    r = r or Runner()
    if key == "status":
        return pc_status(r)
    if key == "lock":
        code, _ = r.run(["loginctl", "lock-session"])
        return "Your PC is locked." if code == 0 else "Could not lock your PC."
    if key not in ("brief", "clipboard"):
        return "Unknown Future Link shortcut."
    if ultron is None:
        try:
            from future_orb.client import UltronClient
            ultron = UltronClient(timeout=900)
        except ImportError:
            return "Ultron is not installed on this PC."
    if key == "brief":
        q = "Give me a short summary of my day: calendar, unread mail and anything I should know. Keep it under 80 words."
    else:
        text = _clipboard(r)
        if not text:
            return "Nothing is copied on your PC."
        q = "Explain this in plain words, in under 80 words:\n\n" + text
    try:
        return ultron.ask(q)
    except Exception as exc:          # UltronError and friends: say it, don't crash KDE Connect
        return f"Ultron: {exc}"
