"""Removal tools that run as the user, plus history, settings and the scheduled scan."""
from __future__ import annotations

import configparser
import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or (Path.home() / default))


def config_dir() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config")


def data_dir() -> Path:
    d = _xdg("XDG_DATA_HOME", ".local/share") / "future-shield"
    d.mkdir(parents=True, exist_ok=True)
    return d


# =========================================================================== settings
DEFAULTS = {"scheduled_scan": True, "schedule": "weekly", "exclusions": [], "allowed_hashes": [],
            "auto_vault": True, "scan_archives": True}


def settings_path() -> Path:
    return config_dir() / "future-shield" / "settings.json"


def load_settings() -> dict:
    s = dict(DEFAULTS)
    try:
        loaded = json.loads(settings_path().read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            s.update({k: v for k, v in loaded.items() if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    except (OSError, ValueError):
        pass
    return s


def save_settings(s: dict) -> None:
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1), encoding="utf-8")
    os.replace(tmp, p)


# =========================================================================== history
def history_path() -> Path:
    return data_dir() / "history.jsonl"


def log_event(kind: str, summary: str, **details) -> None:
    rec = {"time": time.time(), "kind": kind, "summary": summary, **details}
    with open(history_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    _trim_history()


def history(limit: int = 500) -> list[dict]:
    try:
        lines = history_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for ln in reversed(lines[-limit:]):
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


def _trim_history(keep: int = 2000) -> None:
    p = history_path()
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    if len(lines) > keep * 1.2:
        p.write_text("\n".join(lines[-keep:]) + "\n", encoding="utf-8")


def last_scan() -> dict | None:
    for rec in history():
        if rec.get("kind") == "scan" and not rec.get("cancelled"):
            return rec
    return None


# =========================================================================== startup items
@dataclass
class StartupItem:
    name: str
    command: str
    source: str              # "autostart (you)", "autostart (all users)", "systemd (you)", "cron (you)"
    path: str
    enabled: bool
    can_disable: bool
    suspicious: str = ""     # plain-language reason, or ""


SUSPICIOUS_HINTS = (("/tmp/", "runs from a temporary folder"), ("/dev/shm", "runs from shared memory"),
                    ("curl ", "downloads something when you log in"), ("wget ", "downloads something when you log in"),
                    ("base64", "runs hidden (encoded) commands"), ("| sh", "pipes a download into the shell"),
                    ("|sh", "pipes a download into the shell"), ("xmrig", "looks like a cryptocurrency miner"),
                    ("nohup", "keeps running hidden in the background"))


def _suspicious(cmd: str) -> str:
    c = cmd.lower()
    for needle, why in SUSPICIOUS_HINTS:
        if needle in c:
            return why
    return ""


def _desktop_entry(path: Path) -> tuple[str, str, bool]:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read(path, encoding="utf-8")
        e = cp["Desktop Entry"]
    except (configparser.Error, KeyError, UnicodeDecodeError):
        return path.stem, "", True
    hidden = e.get("Hidden", "false").lower() == "true" or e.get("X-GNOME-Autostart-enabled", "true").lower() == "false"
    return e.get("Name", path.stem), e.get("Exec", ""), not hidden


def startup_items(home: Path | None = None, system_dirs: list[Path] | None = None) -> list[StartupItem]:
    home = home or Path.home()
    user_auto = home / ".config/autostart"
    system_dirs = system_dirs if system_dirs is not None else [Path("/etc/xdg/autostart")]
    out: list[StartupItem] = []
    user_names = set()
    if user_auto.is_dir():
        for f in sorted(user_auto.glob("*.desktop")):
            name, cmd, on = _desktop_entry(f)
            user_names.add(f.name)
            out.append(StartupItem(name, cmd, "autostart (you)", str(f), on, True, _suspicious(cmd)))
    for d in system_dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.desktop")):
            if f.name in user_names:
                continue           # overridden by the user's copy, already listed
            name, cmd, on = _desktop_entry(f)
            out.append(StartupItem(name, cmd, "autostart (all users)", str(f), on, True, _suspicious(cmd)))
    units = home / ".config/systemd/user"
    if units.is_dir():
        for f in sorted(units.glob("*.service")):
            text = f.read_text(errors="replace")
            cmd = next((ln.split("=", 1)[1] for ln in text.splitlines() if ln.startswith("ExecStart=")), "")
            wants = any(units.glob(f"*.wants/{f.name}"))
            out.append(StartupItem(f.stem, cmd, "systemd (you)", str(f), wants, True, _suspicious(cmd)))
    if shutil.which("crontab"):
        try:
            p = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
            for ln in p.stdout.splitlines():
                s = ln.strip()
                if s and not s.startswith("#") and not s.split()[0].count("=") and len(s.split()) > 5:
                    cmd = " ".join(s.split()[5:]) if not s.startswith("@") else " ".join(s.split()[1:])
                    out.append(StartupItem(cmd[:60], cmd, "cron (you)", "crontab", True, True, _suspicious(cmd)))
        except (OSError, subprocess.TimeoutExpired):
            pass
    return out


def set_startup_enabled(item: StartupItem, enabled: bool, home: Path | None = None) -> None:
    """Turn a startup item on or off without deleting anything (reversible)."""
    home = home or Path.home()
    if item.source.startswith("autostart"):
        user_auto = home / ".config/autostart"
        user_auto.mkdir(parents=True, exist_ok=True)
        target = user_auto / Path(item.path).name
        if not target.exists():
            shutil.copyfile(item.path, target)       # user override of a system entry
        lines = [ln for ln in target.read_text(encoding="utf-8", errors="replace").splitlines()
                 if not ln.startswith(("Hidden=", "X-GNOME-Autostart-enabled="))]
        i = next((n for n, ln in enumerate(lines) if ln.strip() == "[Desktop Entry]"), 0)
        lines.insert(i + 1, f"Hidden={'false' if enabled else 'true'}")
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    elif item.source.startswith("systemd"):
        subprocess.run(["systemctl", "--user", "enable" if enabled else "disable", "--now", Path(item.path).name],
                       capture_output=True, timeout=30)
    elif item.source.startswith("cron"):
        p = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
        new = []
        for ln in p.stdout.splitlines():
            if item.command in ln:
                if enabled and ln.startswith("#future-shield-off# "):
                    ln = ln[len("#future-shield-off# "):]
                elif not enabled and not ln.startswith("#"):
                    ln = "#future-shield-off# " + ln
            new.append(ln)
        subprocess.run(["crontab", "-"], input="\n".join(new) + "\n", text=True, timeout=10)
    item.enabled = enabled


# =========================================================================== browser extensions
BROWSER_PROFILES = [(".config/chromium", "Future Browser"), (".config/google-chrome", "Google Chrome"),
                    (".mozilla/firefox", "Firefox")]


@dataclass
class Extension:
    browser: str
    id: str
    name: str
    version: str
    path: str
    permissions: list
    risky: str = ""


RISKY_PERMS = {"<all_urls>": "can read and change every website", "webRequest": "can watch your web traffic",
               "nativeMessaging": "can talk to programs on your PC", "proxy": "can redirect your web traffic",
               "debugger": "can control other tabs", "cookies": "can read your login cookies"}


def browser_extensions(home: Path | None = None) -> list[Extension]:
    home = home or Path.home()
    out = []
    for rel, browser in BROWSER_PROFILES[:2]:
        base = home / rel
        if not base.is_dir():
            continue
        for ext_dir in base.glob("*/Extensions/*"):
            versions = sorted(p for p in ext_dir.iterdir() if p.is_dir()) if ext_dir.is_dir() else []
            if not versions:
                continue
            man = versions[-1] / "manifest.json"
            try:
                m = json.loads(man.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            name = m.get("name", ext_dir.name)
            if name.startswith("__MSG_"):
                name = _localised_name(versions[-1], name, m.get("default_locale", "en")) or ext_dir.name
            perms = [p for p in m.get("permissions", []) + m.get("host_permissions", []) if isinstance(p, str)]
            risky = "; ".join(sorted({why for p, why in RISKY_PERMS.items() if p in perms or
                                      (p == "<all_urls>" and any(x in ("*://*/*", "http://*/*", "https://*/*") for x in perms))}))
            out.append(Extension(browser, ext_dir.name, name, m.get("version", ""), str(ext_dir), perms, risky))
    return out


def _localised_name(root: Path, key: str, locale: str) -> str:
    k = key[len("__MSG_"):-2]
    for loc in (locale, "en", "en_US", "en_GB"):
        try:
            msgs = json.loads((root / "_locales" / loc / "messages.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        for mk, mv in msgs.items():
            if mk.lower() == k.lower():
                return mv.get("message", "")
    return ""


def remove_extension(ext: Extension, policy_ids: set[str] | None = None) -> None:
    """Delete an unpacked/installed extension folder (the browser must be closed)."""
    if policy_ids and ext.id in policy_ids:
        raise RuntimeError("This extension is installed by Future OS policy and cannot be removed here.")
    shutil.rmtree(ext.path)


def policy_extension_ids(policy_dir: Path = Path("/etc/chromium/policies/managed")) -> set[str]:
    ids = set()
    for f in policy_dir.glob("*.json") if policy_dir.is_dir() else []:
        try:
            pol = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for entry in pol.get("ExtensionInstallForcelist", []):
            ids.add(str(entry).split(";")[0])
    return ids


# =========================================================================== junk cleanup
def junk_locations(home: Path | None = None) -> list[tuple[str, Path]]:
    home = home or Path.home()
    return [("Thumbnail cache", home / ".cache/thumbnails"),
            ("Browser cache", home / ".cache/chromium"),
            ("Old crash reports", home / ".local/share/drkonqi"),
            ("Trash", home / ".local/share/Trash/files"),
            ("Temporary files you own", Path("/tmp"))]


def folder_size(path: Path, only_owner: bool = False) -> int:
    total = 0
    uid = os.getuid() if hasattr(os, "getuid") else None
    for dirpath, dirnames, files in os.walk(path, followlinks=False):
        for f in files:
            try:
                st = os.lstat(os.path.join(dirpath, f))
            except OSError:
                continue
            if only_owner and uid is not None and st.st_uid != uid:
                continue
            total += st.st_size
    return total


def clean_folder(path: Path, only_owner: bool = False, older_than_s: float = 0) -> int:
    """Delete files inside path (not path itself). Returns bytes freed."""
    freed = 0
    uid = os.getuid() if hasattr(os, "getuid") else None
    now = time.time()
    for dirpath, dirnames, files in os.walk(path, topdown=False, followlinks=False):
        for f in files:
            p = os.path.join(dirpath, f)
            try:
                st = os.lstat(p)
                if only_owner and uid is not None and st.st_uid != uid:
                    continue
                if older_than_s and now - st.st_mtime < older_than_s:
                    continue
                os.unlink(p)
                freed += st.st_size
            except OSError:
                continue
        if dirpath != str(path):
            try:
                os.rmdir(dirpath)
            except OSError:
                pass
    if path.name == "files" and path.parent.name == "Trash":
        shutil.rmtree(path.parent / "info", ignore_errors=True)
        (path.parent / "info").mkdir(exist_ok=True)
    return freed


# =========================================================================== scheduled scan (systemd user timer)
TIMER_NAME = "future-shield-scan"


def schedule_units(schedule: str) -> dict[str, str]:
    cal = {"daily": "daily", "weekly": "Mon *-*-* 12:00:00", "monthly": "monthly"}.get(schedule, "weekly")
    return {
        f"{TIMER_NAME}.service": "[Unit]\nDescription=Future Shield scheduled quick scan\n\n[Service]\n"
                                 "Type=oneshot\nNice=15\nIOSchedulingClass=idle\n"
                                 "ExecStart=/usr/bin/future-shield --scheduled-scan\n",
        f"{TIMER_NAME}.timer": f"[Unit]\nDescription=Future Shield scheduled quick scan\n\n[Timer]\n"
                               f"OnCalendar={cal}\nPersistent=true\nRandomizedDelaySec=15m\n\n"
                               "[Install]\nWantedBy=timers.target\n",
    }


def apply_schedule(enabled: bool, schedule: str) -> None:
    units = config_dir() / "systemd/user"
    units.mkdir(parents=True, exist_ok=True)
    for name, text in schedule_units(schedule).items():
        (units / name).write_text(text, encoding="utf-8")
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, timeout=30)
        subprocess.run(["systemctl", "--user", "enable" if enabled else "disable", "--now", f"{TIMER_NAME}.timer"],
                       capture_output=True, timeout=30)


def notify(title: str, body: str, urgent: bool = False) -> None:
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Future Shield", "-i", "future-shield",
                        "-u", "critical" if urgent else "normal", title, body], capture_output=True, timeout=10)


def human_size(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# =========================================================================== suspicious activity
import re

MINER_NAMES = ("xmrig", "xmr-stak", "minerd", "cpuminer", "cgminer", "bfgminer", "ethminer", "t-rex", "nbminer",
               "kdevtmpfsi", "kinsing", "phoenixminer", "lolminer", "srbminer")
BAD_SHELL = [
    (re.compile(r"(curl|wget)[^\n|;]*\|\s*(ba|z|da)?sh\b"), "downloads a script and runs it"),
    (re.compile(r"base64\s+(-d|--decode)[^\n]*\|\s*(ba|z|da)?sh\b"), "runs hidden (base64) commands"),
    (re.compile(r"/dev/tcp/"), "opens a hidden network connection (reverse shell)"),
    (re.compile(r"\b(nc|ncat|netcat)\b[^\n]*\s-e\s"), "gives a remote computer a shell (netcat -e)"),
    (re.compile(r"\bLD_PRELOAD="), "injects code into every program (LD_PRELOAD)"),
    (re.compile(r"stratum\+tcp://"), "connects to a cryptocurrency mining pool"),
]
SHELL_FILES = (".bashrc", ".bash_profile", ".bash_login", ".profile", ".zshrc", ".zprofile", ".xprofile", ".xsessionrc")
RISKY_EXTS = {".exe", ".scr", ".com", ".bat", ".cmd", ".pif", ".msi", ".js", ".vbs", ".jar", ".sh", ".desktop", ".lnk"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".jpg", ".jpeg", ".png", ".mp3", ".mp4", ".txt", ".zip", ".odt"}
RLO = "\u202e"


@dataclass
class Finding:
    kind: str          # "process", "shell", "cron", "download"
    where: str         # pid, file:line, crontab, path
    detail: str        # what it is
    why: str           # plain-language reason
    ref: object = None


def _shell_reason(text: str) -> str:
    for rx, why in BAD_SHELL:
        if rx.search(text):
            return why
    return ""


def suspicious_processes(proc: Path = Path("/proc")) -> list[Finding]:
    out = []
    if not proc.is_dir():
        return out
    me = os.getuid() if hasattr(os, "getuid") else None
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
            name = (d / "comm").read_text().strip()
            try:
                exe = os.readlink(d / "exe")
            except OSError:
                exe = ""
            uid = (d / "status").read_text().split("Uid:")[1].split()[0] if (d / "status").exists() else ""
        except (OSError, IndexError):
            continue
        why = ""
        low = (name + " " + cmd).lower()
        if any(m in low for m in MINER_NAMES):
            why = "has the name of a cryptocurrency miner"
        elif "stratum+tcp://" in low or "stratum+ssl://" in low:
            why = "connects to a cryptocurrency mining pool"
        elif exe.startswith(("/tmp/", "/var/tmp/", "/dev/shm/")):
            why = "runs from a temporary folder"
        elif exe.endswith(" (deleted)") and not exe.startswith(("/usr/", "/opt/", "/app/")):
            why = "runs from a file that has been deleted (a common way to hide)"
        if why:
            mine = me is not None and uid == str(me)
            out.append(Finding("process", d.name, f"{name}: {cmd[:160] or exe}", why, {"pid": int(d.name), "mine": mine}))
    return out


def suspicious_shell_lines(home: Path | None = None) -> list[Finding]:
    home = home or Path.home()
    out = []
    for name in SHELL_FILES:
        f = home / name
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for n, ln in enumerate(lines, 1):
            if ln.lstrip().startswith("#"):
                continue
            why = _shell_reason(ln)
            if why:
                out.append(Finding("shell", f"{f}:{n}", ln.strip()[:200], why, {"file": str(f), "line": n, "text": ln}))
    return out


def suspicious_cron(crontab_text: str | None = None) -> list[Finding]:
    if crontab_text is None:
        if not shutil.which("crontab"):
            return []
        try:
            crontab_text = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            return []
    out = []
    for n, ln in enumerate(crontab_text.splitlines(), 1):
        if ln.lstrip().startswith("#"):
            continue
        why = _shell_reason(ln) or _suspicious(ln)
        if why:
            out.append(Finding("cron", f"crontab line {n}", ln.strip()[:200], why, {"text": ln}))
    return out


def suspicious_downloads(folders: list[Path] | None = None) -> list[Finding]:
    folders = folders or [Path.home() / "Downloads", Path.home() / "Desktop"]
    out = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for dirpath, _dirs, files in os.walk(folder):
            for f in files:
                p = Path(dirpath) / f
                why = ""
                if RLO in f:
                    why = "hides its real file type with a right-to-left character"
                else:
                    suffixes = [s.lower() for s in Path(f).suffixes]
                    if len(suffixes) >= 2 and suffixes[-1] in RISKY_EXTS and suffixes[-2] in DOC_EXTS:
                        why = f"pretends to be a {suffixes[-2]} file but is really a {suffixes[-1]} program"
                    elif re.search(r"\s{5,}\.\w+$", f):
                        why = "hides its real file type behind many spaces"
                if why:
                    out.append(Finding("download", str(p), f.replace(RLO, "⟨RLO⟩"), why, {"path": str(p)}))
    return out


def suspicious_activity(home: Path | None = None) -> list[Finding]:
    return (suspicious_processes() + suspicious_shell_lines(home) + suspicious_cron()
            + suspicious_downloads([(home or Path.home()) / "Downloads", (home or Path.home()) / "Desktop"]))


def neutralise_shell_line(finding: Finding) -> None:
    """Comment out the line (keeps a backup next to the file)."""
    f = Path(finding.ref["file"])
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    i = finding.ref["line"] - 1
    if i >= len(lines) or lines[i].rstrip("\r\n") != finding.ref["text"]:
        raise RuntimeError("The file has changed since the check; run it again.")
    shutil.copy2(f, f.with_name(f.name + ".future-shield-backup"))
    lines[i] = "# disabled by Future Shield: " + lines[i]
    f.write_text("".join(lines), encoding="utf-8")


def neutralise_cron_line(finding: Finding) -> None:
    text = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10).stdout
    new = [("#future-shield-off# " + ln) if ln == finding.ref["text"] else ln for ln in text.splitlines()]
    subprocess.run(["crontab", "-"], input="\n".join(new) + "\n", text=True, timeout=10, check=True)


def stop_process(finding: Finding) -> None:
    import signal
    os.kill(finding.ref["pid"], signal.SIGTERM)
