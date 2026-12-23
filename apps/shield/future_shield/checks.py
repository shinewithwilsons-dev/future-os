"""Security checks. Each returns a Status with a plain-language message."""
from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

GOOD, WARN, BAD, UNKNOWN = "good", "warning", "problem", "unknown"


@dataclass
class Status:
    name: str
    level: str
    message: str
    fix: str = ""            # what the user can do, in plain words
    fix_command: list[str] = field(default_factory=list)  # run with pkexec


Runner = Callable[[list[str]], tuple[int, str]]


def run(cmd: list[str]) -> tuple[int, str]:
    if not shutil.which(cmd[0]):
        return 127, ""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def _starting(run: Runner, unit: str) -> bool:
    """True while systemd is still starting the unit (or about to restart it)."""
    _rc, out = run(["systemctl", "is-active", unit])
    return out.strip() in ("activating", "reloading")


def antivirus(run: Runner = run, db_dir: Path = Path("/var/lib/clamav"), now=None) -> Status:
    dbs = [p for p in db_dir.glob("*.c[lv]d")] if db_dir.exists() else []
    rc, _ = run(["systemctl", "is-active", "clamav-daemon"])
    if rc == 127:
        return Status("Antivirus", UNKNOWN, "Could not check the antivirus service.")
    if not dbs:
        frc, _ = run(["systemctl", "is-active", "clamav-freshclam"])
        if frc == 0:
            return Status("Antivirus", WARN, "Downloading virus definitions for the first time. "
                          "The scanner starts when they arrive.")
        return Status("Antivirus", BAD, "Virus definitions are missing.",
                      "Update now", ["systemctl", "restart", "clamav-freshclam"])
    if rc != 0 and _starting(run, "clamav-daemon"):
        return Status("Antivirus", WARN, "Starting up: loading virus definitions (about a minute).")
    if rc != 0:
        return Status("Antivirus", BAD, "The antivirus scanner is not running.",
                      "Turn it on", ["systemctl", "enable", "--now", "clamav-daemon"])
    age_h = ((now or time.time()) - max(p.stat().st_mtime for p in dbs)) / 3600
    if age_h > 72:
        return Status("Antivirus", WARN, f"Virus definitions are {age_h / 24:.0f} days old.",
                      "Update now", ["systemctl", "restart", "clamav-freshclam"])
    return Status("Antivirus", GOOD, "Running, virus definitions up to date.")


def realtime(run: Runner = run, db_dir: Path = Path("/var/lib/clamav")) -> Status:
    rc, _ = run(["systemctl", "is-active", "clamonacc"])
    if rc == 0:
        return Status("Real-time protection", GOOD, "New downloads and USB drives are scanned automatically.")
    if db_dir.exists() and not any(db_dir.glob("*.c[lv]d")):
        return Status("Real-time protection", WARN, "Starts automatically once virus definitions arrive.")
    if _starting(run, "clamonacc") or _starting(run, "clamav-daemon"):
        return Status("Real-time protection", WARN, "Starting up: it turns on as soon as the scanner is ready.")
    return Status("Real-time protection", BAD, "Files are not scanned when you open or download them.",
                  "Turn it on", ["systemctl", "enable", "--now", "clamonacc"])


def firewall(run: Runner = run, conf: Path = Path("/etc/ufw/ufw.conf")) -> Status:
    # "ufw status" needs root, so read the setting and the service state instead.
    try:
        enabled = "ENABLED=yes" in conf.read_text().replace(" ", "")
    except OSError:
        return Status("Firewall", UNKNOWN, "Could not check the firewall.")
    rc, _ = run(["systemctl", "is-active", "ufw"])
    if enabled and rc == 0:
        return Status("Firewall", GOOD, "On. Incoming connections are blocked.")
    return Status("Firewall", BAD, "The firewall is off.", "Turn it on", ["ufw", "--force", "enable"])


def app_protection(enabled_file: Path = Path("/sys/module/apparmor/parameters/enabled")) -> Status:
    try:
        on = enabled_file.read_text().strip() == "Y"
    except OSError:
        return Status("App protection", UNKNOWN, "Could not check AppArmor.")
    if on:
        return Status("App protection", GOOD, "AppArmor is limiting what system services can do.")
    return Status("App protection", BAD, "AppArmor is turned off.",
                  "Turn it on", ["systemctl", "enable", "--now", "apparmor"])


def disk_encryption(run: Runner = run) -> Status:
    rc, out = run(["lsblk", "-rno", "TYPE,MOUNTPOINT"])
    if rc != 0:
        return Status("Disk encryption", UNKNOWN, "Could not check disk encryption.")
    rows = [line.split(" ", 1) for line in out.splitlines()]
    if any(r[0] == "crypt" for r in rows):
        return Status("Disk encryption", GOOD, "Your disk is encrypted.")
    return Status("Disk encryption", WARN, "Your disk is not encrypted. A stolen laptop could be read.",
                  "Encryption is chosen when Future OS is installed")


def updates(run: Runner = run) -> Status:
    rc, out = run(["apt", "list", "--upgradable"])
    if rc == 127 or rc != 0:
        return Status("Updates", UNKNOWN, "Could not check for updates.")
    n = sum(1 for line in out.splitlines() if "upgradable from" in line)
    sec = sum(1 for line in out.splitlines() if "-security" in line)
    if sec:
        return Status("Updates", BAD, f"{sec} security update(s) waiting.",
                      "Install updates", ["unattended-upgrade"])
    if n:
        return Status("Updates", WARN, f"{n} update(s) available.", "Install updates",
                      ["apt-get", "-y", "upgrade"])
    return Status("Updates", GOOD, "Future OS is up to date.")


def secure_boot(run: Runner = run) -> Status:
    rc, out = run(["mokutil", "--sb-state"])
    if rc == 127:
        return Status("Secure Boot", UNKNOWN, "Could not check Secure Boot.")
    if "SecureBoot enabled" in out:
        return Status("Secure Boot", GOOD, "On. Only trusted software can start your PC.")
    return Status("Secure Boot", WARN, "Secure Boot is off.", "Turn it on in your PC's firmware settings")


ALL = [antivirus, realtime, firewall, app_protection, disk_encryption, updates, secure_boot]


def run_all() -> list[Status]:
    return [check() for check in ALL]


def overall(statuses: list[Status]) -> str:
    levels = {s.level for s in statuses}
    if BAD in levels:
        return BAD
    if WARN in levels or UNKNOWN in levels:
        return WARN
    return GOOD


def quick_scan(folder: Path, run: Runner = run) -> tuple[int, list[str]]:
    """Scan a folder. Returns (files with threats, lines describing them)."""
    tool = "clamdscan" if shutil.which("clamdscan") else "clamscan"
    rc, out = run([tool, "--infected", "--no-summary", "-r" if tool == "clamscan" else "--multiscan",
                   str(folder)])
    found = [line for line in out.splitlines() if line.endswith("FOUND")]
    if rc == 127:
        raise RuntimeError("The virus scanner is not installed.")
    return len(found), found
