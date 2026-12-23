"""What Future Control Centre reads from and changes on the system.

Every outside command goes through a Runner (from Future Welcome), so the logic is testable without a
real machine. Changes that need administrator rights go through future-control-helper via pkexec.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import socket
from dataclasses import dataclass
from pathlib import Path

try:
    from future_welcome.system import Runner
except ImportError:  # pragma: no cover - Welcome is always installed on Future OS
    import subprocess

    class Runner:  # minimal copy
        def __init__(self) -> None:
            self.log: list[list[str]] = []

        def have(self, tool: str) -> bool:
            return shutil.which(tool) is not None

        def run(self, cmd, input=None, timeout=60):
            self.log.append(cmd)
            if not self.have(cmd[0]):
                return 127, f"{cmd[0]} is not installed"
            try:
                r = subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=timeout)
                return r.returncode, (r.stdout + r.stderr).strip()
            except (OSError, subprocess.TimeoutExpired) as exc:
                return 1, str(exc)

HELPER = "/usr/libexec/future-control-helper"


def helper_cmd(*args: str) -> list[str]:
    return ["pkexec", HELPER, *args]


# ---------------------------------------------------------------- overview
@dataclass
class Overview:
    name: str
    os: str
    version: str
    hostname: str
    cpu: str
    cores: int
    ram_gb: float
    ram_used_gb: float
    disk_gb: float
    disk_free_gb: float
    uptime: str
    battery: str


def os_release(path: Path = Path("/etc/os-release")) -> dict:
    out = {}
    try:
        for line in path.read_text().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k] = v.strip().strip('"')
    except OSError:
        pass
    return out


def _meminfo() -> tuple[float, float]:
    try:
        d = {k: int(v.split()[0]) for k, v in (ln.split(":", 1) for ln in Path("/proc/meminfo").read_text().splitlines())}
        total = d.get("MemTotal", 0) / 1048576
        return total, total - d.get("MemAvailable", 0) / 1048576
    except (OSError, ValueError):
        return 0.0, 0.0


def _cpu() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return re.sub(r"\s+", " ", line.split(":", 1)[1]).strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def _uptime() -> str:
    try:
        secs = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError):
        return ""
    d, rem = divmod(int(secs), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return (f"{d} day{'s' if d != 1 else ''}, " if d else "") + f"{h} h {m} min"


def battery(root: Path = Path("/sys/class/power_supply")) -> str:
    try:
        for p in sorted(root.iterdir()):
            if (p / "type").read_text().strip() == "Battery":
                cap = (p / "capacity").read_text().strip()
                status = (p / "status").read_text().strip()
                return f"{cap} % ({status.lower()})"
    except OSError:
        pass
    return ""


def overview() -> Overview:
    rel = os_release()
    total, used = _meminfo()
    du = shutil.disk_usage("/")
    return Overview(rel.get("NAME", "Future OS"), rel.get("PRETTY_NAME", "Future OS"), rel.get("VERSION", ""),
                    socket.gethostname(), _cpu(), os.cpu_count() or 1, round(total, 1), round(used, 1),
                    round(du.total / 1e9, 1), round(du.free / 1e9, 1), _uptime(), battery())


# ---------------------------------------------------------------- snapshots (Snapper on Btrfs)
@dataclass
class Snapshot:
    number: int
    kind: str          # single | pre | post
    date: str
    description: str
    important: bool


def root_is_btrfs(r: Runner) -> bool:
    code, out = r.run(["findmnt", "-n", "-o", "FSTYPE", "/"])
    return code == 0 and out.strip() == "btrfs"


def snapshots_available(r: Runner) -> tuple[bool, str]:
    if not r.have("snapper"):
        return False, "Snapshots need the snapper package."
    if os.path.isdir("/run/live/medium"):
        return False, "Snapshots start working once Future OS is installed. The live session can't keep them."
    if not root_is_btrfs(r):
        return False, "Snapshots need Future OS installed on Btrfs (the installer's default)."
    return True, ""


SNAP_DIR = Path("/.snapshots")


def read_snapshot_infos(root: Path = SNAP_DIR) -> list[Snapshot]:
    """Read /.snapshots/N/info.xml directly. Every user may read these, while `snapper list` needs
    permission that we don't give ordinary users (it would also let them create and roll back)."""
    import xml.etree.ElementTree as ET
    from datetime import datetime, timezone
    snaps = []
    try:
        dirs = [d for d in root.iterdir() if d.name.isdigit()]
    except OSError:
        return []
    for d in dirs:
        try:
            x = ET.parse(d / "info.xml").getroot()
        except (OSError, ET.ParseError):
            continue
        n = int(x.findtext("num") or d.name)
        if n == 0:
            continue
        date = (x.findtext("date") or "").strip()
        try:                          # info.xml keeps UTC; show local time like snapper does
            date = (datetime.strptime(date, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                    .astimezone().strftime("%Y-%m-%d %H:%M"))
        except ValueError:
            date = date[:16]
        userdata = {}
        for ud in x.findall("userdata"):
            userdata[(ud.findtext("key") or "").strip()] = (ud.findtext("value") or "").strip()
        snaps.append(Snapshot(n, (x.findtext("type") or "single").strip(), date,
                              (x.findtext("description") or "").strip(), userdata.get("important") == "yes"))
    return sorted(snaps, key=lambda s: s.number, reverse=True)


def list_snapshots(r: Runner, root: Path = SNAP_DIR) -> list[Snapshot]:
    code, out = r.run(["snapper", "--jsonout", "-c", "root", "list"], timeout=30)
    if code != 0:                      # "No permissions." for ordinary users: read the snapshot files instead
        return read_snapshot_infos(root)
    try:
        rows = json.loads(out).get("root", [])
    except ValueError:
        return read_snapshot_infos(root)
    snaps = []
    for row in rows:
        n = int(row.get("number", 0))
        if n == 0:
            continue
        snaps.append(Snapshot(n, row.get("type", "single"), str(row.get("date", ""))[:16], row.get("description", ""),
                              (row.get("userdata") or {}).get("important") == "yes"))
    return sorted(snaps, key=lambda s: s.number, reverse=True)


def create_snapshot(r: Runner, description: str) -> tuple[bool, str]:
    description = re.sub(r"[^\w .,:()'+-]", "", description).strip()[:80] or "Manual"
    code, out = r.run(helper_cmd("snapshot-create", description), timeout=300)
    return code == 0, out


def delete_snapshot(r: Runner, number: int) -> tuple[bool, str]:
    code, out = r.run(helper_cmd("snapshot-delete", str(int(number))), timeout=300)
    return code == 0, out


def rollback(r: Runner, number: int) -> tuple[bool, str]:
    code, out = r.run(helper_cmd("snapshot-rollback", str(int(number))), timeout=3600)
    return code == 0, out


# ---------------------------------------------------------------- updates
@dataclass
class Update:
    package: str
    new: str
    old: str
    security: bool


def list_updates(r: Runner) -> list[Update]:
    code, out = r.run(["apt", "list", "--upgradable"], timeout=120)
    ups = []
    for line in out.splitlines():
        m = re.match(r"^([^/\s]+)/(\S+)\s+(\S+)\s+\S+\s+\[upgradable from: ([^\]]+)\]", line)
        if m:
            ups.append(Update(m.group(1), m.group(3), m.group(4), "security" in m.group(2)))
    return ups


def auto_updates_on(r: Runner) -> bool:
    return r.run(["systemctl", "is-enabled", "apt-daily-upgrade.timer"])[1].strip() == "enabled"


def set_auto_updates(r: Runner, on: bool) -> bool:
    return r.run(helper_cmd("auto-updates", "on" if on else "off"), timeout=120)[0] == 0


# ---------------------------------------------------------------- sound (PipeWire)
def volume(r: Runner) -> tuple[int, bool] | None:
    code, out = r.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
    m = re.search(r"Volume:\s*([\d.]+)", out)
    if code != 0 or not m:
        return None
    return round(float(m.group(1)) * 100), "MUTED" in out


def set_volume(r: Runner, percent: int) -> bool:
    percent = max(0, min(150, int(percent)))
    return r.run(["wpctl", "set-volume", "-l", "1.5", "@DEFAULT_AUDIO_SINK@", f"{percent}%"])[0] == 0


def set_mute(r: Runner, mute: bool) -> bool:
    return r.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if mute else "0"])[0] == 0


# ---------------------------------------------------------------- display (KDE)
@dataclass
class Output:
    name: str
    enabled: bool
    scale: float
    mode: str


def outputs(r: Runner) -> list[Output]:
    code, out = r.run(["kscreen-doctor", "-j"])
    if code != 0:
        return []
    try:
        data = json.loads(out[out.index("{"):])
    except ValueError:
        return []
    res = []
    for o in data.get("outputs", []):
        if not o.get("connected"):
            continue
        mode = next((m for m in o.get("modes", []) if m.get("id") == o.get("currentModeId")), {})
        size = mode.get("size", {})
        res.append(Output(o.get("name", "?"), bool(o.get("enabled")), float(o.get("scale", 1)),
                          f"{size.get('width', '?')}×{size.get('height', '?')} @ {round(mode.get('refreshRate', 0))} Hz"))
    return res


def set_scale(r: Runner, name: str, scale: float) -> bool:
    if not re.fullmatch(r"[\w.-]+", name):
        return False
    return r.run(["kscreen-doctor", f"output.{name}.scale.{scale:g}"])[0] == 0


def night_light(r: Runner, on: bool) -> bool:
    ok = r.run(["kwriteconfig6", "--file", "kwinrc", "--group", "NightColor", "--key", "Active",
                "true" if on else "false"])[0] == 0
    r.run(["qdbus6", "org.kde.KWin", "/KWin", "reconfigure"])
    return ok


def night_light_on(r: Runner) -> bool:
    return r.run(["kreadconfig6", "--file", "kwinrc", "--group", "NightColor", "--key", "Active"])[1].strip() == "true"


# ---------------------------------------------------------------- tablet and touch
TABLET_MODES = ("auto", "on", "off")      # KWin: auto = switch when the keyboard is folded away or detached
OSK = "/usr/share/applications/com.github.maliit.keyboard.desktop"


def tablet_mode(r: Runner) -> str:
    v = r.run(["kreadconfig6", "--file", "kwinrc", "--group", "Input", "--key", "TabletMode"])[1].strip().lower()
    return v if v in TABLET_MODES else "auto"


def set_tablet_mode(r: Runner, mode: str) -> bool:
    if mode not in TABLET_MODES:
        return False
    ok = r.run(["kwriteconfig6", "--file", "kwinrc", "--group", "Input", "--key", "TabletMode", mode])[0] == 0
    r.run(["qdbus6", "org.kde.KWin", "/KWin", "reconfigure"])
    return ok


def keyboard_on(r: Runner) -> bool:
    return r.run(["kreadconfig6", "--file", "kwinrc", "--group", "Wayland", "--key", "InputMethod"])[1].strip() == OSK


def set_keyboard(r: Runner, on: bool) -> bool:
    """On-screen keyboard (Maliit) that pops up when you tap a text box with no keyboard attached."""
    cmd = ["kwriteconfig6", "--file", "kwinrc", "--group", "Wayland", "--key", "InputMethod"]
    ok = r.run(cmd + ([OSK] if on else ["--delete"]))[0] == 0
    r.run(["qdbus6", "org.kde.KWin", "/KWin", "reconfigure"])
    return ok


# ---------------------------------------------------------------- security
def firewall_on(r: Runner, conf: Path = Path("/etc/ufw/ufw.conf")) -> bool:
    """ufw.service stays 'active' even when the firewall is off, so read ufw's own switch."""
    try:
        return re.search(r"^ENABLED=yes", conf.read_text(), re.M) is not None
    except OSError:
        return False


def set_firewall(r: Runner, on: bool) -> bool:
    return r.run(helper_cmd("firewall", "on" if on else "off"), timeout=60)[0] == 0


def shield_active(r: Runner) -> bool:
    return r.run(["systemctl", "is-active", "clamav-daemon"])[1].strip() == "active"


def set_hostname(r: Runner, name: str) -> tuple[bool, str]:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", name):
        return False, "Use letters, numbers and dashes (no spaces)."
    code, out = r.run(helper_cmd("hostname", name), timeout=60)
    return code == 0, out
