"""What Future Welcome changes on the system. Every outside command goes through `Runner`,
so the wizard can be tested without touching the machine."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import theme


class Runner:
    def __init__(self) -> None:
        self.log: list[list[str]] = []

    def have(self, tool: str) -> bool:
        return shutil.which(tool) is not None

    def run(self, cmd: list[str], input: str | None = None, timeout: int = 60) -> tuple[int, str]:
        self.log.append(cmd)
        if not self.have(cmd[0]):
            return 127, f"{cmd[0]} is not installed"
        try:
            r = subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=timeout)
            return r.returncode, (r.stdout + r.stderr).strip()
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 1, str(exc)


# ------------------------------------------------------------------ look
WALLPAPER_DIRS = [Path("/usr/share/backgrounds/future-os"), Path("/usr/share/wallpapers")]


def wallpapers(dirs=None) -> list[Path]:
    out = []
    for d in dirs or WALLPAPER_DIRS:
        if d.is_dir():
            for p in sorted(d.rglob("*")):
                if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and p.stat().st_size > 5_000:
                    out.append(p)
    # prefer the Future OS ones, then one image per KDE wallpaper package
    seen, picked = set(), []
    for p in out:
        key = p.parts[-4] if "contents" in p.parts else p.stem
        if key not in seen:
            seen.add(key)
            picked.append(p)
    return picked[:12]


def apply_look(look: theme.Look, r: Runner) -> list[str]:
    """Apply light/dark, accent and wallpaper to the desktop. Returns problems, if any."""
    theme.save(look)
    problems = []
    scheme = "BreezeDark" if look.mode == "dark" else "BreezeLight"
    if r.run(["plasma-apply-colorscheme", scheme])[0] not in (0, 127):
        problems.append("colour scheme")
    h = look.accent_hex
    rgb = ",".join(str(int(h[i:i + 2], 16)) for i in (1, 3, 5))
    r.run(["kwriteconfig6", "--file", "kdeglobals", "--group", "General", "--key", "AccentColor", rgb])
    r.run(["plasma-apply-lookandfeel", "--apply",
           "org.kde.breezedark.desktop" if look.mode == "dark" else "org.kde.breeze.desktop"])
    if look.wallpaper and Path(look.wallpaper).exists():
        if r.run(["plasma-apply-wallpaperimage", look.wallpaper])[0] not in (0, 127):
            problems.append("wallpaper")
    return problems


# ------------------------------------------------------------------ Wi-Fi
@dataclass
class Network:
    ssid: str
    signal: int
    secure: bool
    active: bool = False


def _split_terse(line: str) -> list[str]:
    return [x.replace("\\:", ":") for x in re.split(r"(?<!\\):", line)]


def wifi_networks(r: Runner) -> list[Network] | None:
    """None when there's no Wi-Fi (or no NetworkManager)."""
    code, out = r.run(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "auto"])
    if code != 0:
        return None
    best: dict[str, Network] = {}
    for line in out.splitlines():
        parts = _split_terse(line)
        if len(parts) < 4 or not parts[1]:
            continue
        n = Network(parts[1], int(parts[2] or 0), parts[3] not in ("", "--"), parts[0] == "yes")
        old = best.get(n.ssid)
        if not old or n.signal > old.signal or n.active:
            best[n.ssid] = n
    return sorted(best.values(), key=lambda n: (not n.active, -n.signal))


def wifi_connect(ssid: str, password: str, r: Runner) -> tuple[bool, str]:
    cmd = ["nmcli", "--wait", "30"]
    if password:
        cmd += ["--ask"]          # password goes in on stdin, never on the command line
    cmd += ["device", "wifi", "connect", ssid]
    code, out = r.run(cmd, input=(password + "\n") if password else None, timeout=45)
    if code == 0:
        return True, f"Connected to {ssid}"
    if "Secrets were required" in out or "password" in out.lower():
        return False, "The Wi-Fi password wasn't accepted."
    return False, out or "Couldn't connect."


def online(r: Runner) -> bool:
    code, out = r.run(["nmcli", "networking", "connectivity"])
    return code == 0 and out.strip() == "full"


# ------------------------------------------------------------------ privacy and safety
@dataclass
class Choices:
    crash_reports: bool = False
    recent_files: bool = True
    ai_cloud: bool = False
    auto_updates: bool = True
    weekly_scan: bool = True
    show_tips: bool = True
    extra: dict = field(default_factory=dict)


def save_choices(c: Choices) -> Path:
    p = theme.config_dir() / "choices.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(c.__dict__, indent=1))
    return p


def apply_privacy(c: Choices, r: Runner) -> None:
    save_choices(c)
    r.run(["kwriteconfig6", "--file", "kdeglobals", "--group", "RecentDocuments", "--key", "UseRecent",
           "true" if c.recent_files else "false"])
    r.run(["kwriteconfig6", "--file", "drkonqirc", "--group", "General", "--key", "AutomaticReporting",
           "true" if c.crash_reports else "false"])


CANCELLED = "!password-cancelled"   # pkexec: 126 = box closed, 127 = not authorised


def apply_safety(c: Choices, r: Runner) -> list[str]:
    """Automatic security updates need administrator rights (pkexec asks for the password once)."""
    save_choices(c)
    done = []
    state = "enable" if c.auto_updates else "disable"
    code, _ = r.run(["pkexec", "systemctl", state, "--now", "apt-daily.timer", "apt-daily-upgrade.timer"], timeout=120)
    if code == 0:
        done.append(f"Automatic security updates {'on' if c.auto_updates else 'off'}")
    elif code in (126, 127):
        done.append(CANCELLED)
    # Future Shield ships the weekly scan as a user timer (also set from Shield's own Settings page)
    if c.weekly_scan:
        if r.run(["systemctl", "--user", "enable", "--now", "future-shield-scan.timer"])[0] == 0:
            done.append("Weekly virus scan on")
    else:
        r.run(["systemctl", "--user", "disable", "--now", "future-shield-scan.timer"])
    return done


# ------------------------------------------------------------------ bring files over from Windows
SKIP_USERS = {"default", "default user", "public", "all users", "defaultapppool", "wdagutilityaccount"}
FOLDERS = ["Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"]
SKIP_FILES = {"desktop.ini", "thumbs.db", "ntuser.dat", "ntuser.dat.log1", "ntuser.dat.log2"}
BOOKMARK_FILES = {
    "Chrome": "AppData/Local/Google/Chrome/User Data/Default/Bookmarks",
    "Edge": "AppData/Local/Microsoft/Edge/User Data/Default/Bookmarks",
    "Brave": "AppData/Local/BraveSoftware/Brave-Browser/User Data/Default/Bookmarks",
}
MOUNT_ROOTS = [Path("/media"), Path("/run/media"), Path("/mnt")]


def windows_roots(extra: list[Path] | None = None) -> list[Path]:
    """Mounted drives that hold a Windows installation (a Users folder next to a Windows folder)."""
    found = []
    candidates = list(extra or [])
    for base in MOUNT_ROOTS:
        if base.is_dir():
            for d in base.iterdir():
                candidates.append(d)
                if d.is_dir():
                    candidates += [x for x in d.iterdir() if x.is_dir()]
    for c in candidates:
        try:
            if (c / "Users").is_dir() and (c / "Windows").is_dir():
                found.append(c)
        except OSError:
            pass
    return list(dict.fromkeys(found))


def windows_partitions(r: Runner) -> list[dict]:
    """NTFS partitions that aren't mounted yet."""
    code, out = r.run(["lsblk", "-J", "-b", "-o", "PATH,FSTYPE,MOUNTPOINT,LABEL,SIZE"])
    if code != 0:
        return []
    out_list = []

    def walk(devs):
        for d in devs or []:
            if d.get("fstype") == "ntfs" and not d.get("mountpoint") and int(d.get("size") or 0) > 20 * 2**30:
                out_list.append(d)
            walk(d.get("children"))
    try:
        walk(json.loads(out).get("blockdevices"))
    except ValueError:
        pass
    return out_list


def mount_readonly(path: str, r: Runner) -> Path | None:
    code, out = r.run(["udisksctl", "mount", "--no-user-interaction", "-o", "ro", "-b", path])
    m = re.search(r" at (/\S+)", out)
    return Path(m.group(1).rstrip(".")) if code == 0 and m else None


def windows_users(root: Path) -> list[Path]:
    users = []
    for u in sorted((root / "Users").iterdir()):
        if u.is_dir() and not u.is_symlink() and u.name.lower() not in SKIP_USERS and (u / "Documents").exists():
            users.append(u)
    return users


@dataclass
class Item:
    name: str
    src: Path
    files: int
    size: int
    chosen: bool = True


def _walk(p: Path):
    for root, dirs, files in os.walk(p, followlinks=False):
        dirs[:] = [d for d in dirs if not d.startswith("$") and not (Path(root) / d).is_symlink()
                   and d.lower() not in ("my music", "my pictures", "my videos")]
        for f in files:
            fp = Path(root) / f
            if f.lower() not in SKIP_FILES and not fp.is_symlink():
                yield fp


def survey(user: Path) -> list[Item]:
    items = []
    for name in FOLDERS:
        src = user / name
        if src.is_dir():
            files = size = 0
            for f in _walk(src):
                try:
                    size += f.stat().st_size
                    files += 1
                except OSError:
                    pass
            items.append(Item(name, src, files, size, files > 0))
    for browser, rel in BOOKMARK_FILES.items():
        bm = user / rel
        if bm.is_file():
            n = len(read_bookmarks(bm))
            items.append(Item(f"{browser} bookmarks", bm, n, bm.stat().st_size, n > 0))
    return items


def copy_items(items: list[Item], home: Path, progress=None, cancelled=lambda: False) -> dict:
    """Copy chosen folders into the matching Future OS folders. Existing files are never overwritten:
    a file with the same name and size is skipped, and a different one gets ' (from Windows)' added."""
    plan = [(it, f) for it in items if it.chosen and "bookmarks" not in it.name for f in _walk(it.src)]
    total = sum(f.stat().st_size for _, f in plan) or 1
    done = copied = skipped = 0
    errors = []
    for it, f in plan:
        if cancelled():
            break
        target = home / it.name / f.relative_to(it.src)
        try:
            st = f.stat()
            if target.exists() and target.stat().st_size != st.st_size:
                target = target.with_name(f"{target.stem} (from Windows){target.suffix}")
            if target.exists() and target.stat().st_size == st.st_size:
                skipped += 1
                done += st.st_size
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
            os.chmod(target, 0o644)          # Windows files never arrive as programs
            copied += 1
        except OSError as exc:
            errors.append(f"{f.name}: {exc.strerror or exc}")
        done += f.stat().st_size if f.exists() else 0
        if progress:
            progress(done / total, f.name)
    bookmarks = 0
    for it in items:
        if it.chosen and "bookmarks" in it.name:
            bookmarks += import_bookmarks(it.src, it.name.split()[0], home)
    return {"copied": copied, "skipped": skipped, "errors": errors, "bookmarks": bookmarks}


def read_bookmarks(path: Path) -> list[tuple[str, str, str]]:
    """(folder, title, url) from a Chromium-family Bookmarks file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []

    def walk(node, folder):
        if node.get("type") == "url" and str(node.get("url", "")).startswith(("http://", "https://")):
            out.append((folder, node.get("name", ""), node["url"]))
        for ch in node.get("children", []) or []:
            walk(ch, f"{folder}/{node.get('name', '')}".strip("/") if node.get("type") == "folder" else folder)
    for root in (data.get("roots") or {}).values():
        if isinstance(root, dict):
            walk(root, "")
    return out


def browser_running() -> bool:
    try:
        return subprocess.run(["pgrep", "-u", str(os.getuid()), "-x", "chromium"], capture_output=True).returncode == 0
    except OSError:
        return False


def browser_profile(home: Path) -> Path:
    return home / ".config" / "chromium" / "Default"


def import_bookmarks(src: Path, browser: str, home: Path) -> int:
    """Adds an 'Imported from <browser>' folder to the Future Browser bookmarks bar.
    Also writes a standard bookmarks.html in Documents, which any browser can import."""
    marks = read_bookmarks(src)
    if not marks:
        return 0
    # 1. HTML export (works with every browser)
    import html
    rows = "\n".join(f'    <DT><A HREF="{html.escape(u)}">{html.escape(t)}</A>' for _, t, u in marks)
    doc = home / "Documents" / f"{browser} bookmarks from Windows.html"
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text("<!DOCTYPE NETSCAPE-Bookmark-file-1>\n<META HTTP-EQUIV=\"Content-Type\" CONTENT=\"text/html; charset=UTF-8\">\n"
                   f"<TITLE>Bookmarks</TITLE>\n<H1>Bookmarks</H1>\n<DL><p>\n  <DT><H3>{browser}</H3>\n  <DL><p>\n{rows}\n  </DL><p>\n</DL><p>\n",
                   encoding="utf-8")
    # 2. Straight into Future Browser's profile (only while it's closed, or it would overwrite this on exit)
    if browser_running():
        return len(marks)
    prof = browser_profile(home)
    bm = prof / "Bookmarks"
    try:
        data = json.loads(bm.read_text()) if bm.exists() else None
    except ValueError:
        data = None
    if not data:
        data = {"roots": {"bookmark_bar": {"children": [], "name": "Bookmarks bar", "type": "folder", "id": "1"},
                          "other": {"children": [], "name": "Other bookmarks", "type": "folder", "id": "2"},
                          "synced": {"children": [], "name": "Mobile bookmarks", "type": "folder", "id": "3"}},
                "version": 1}
    data.pop("checksum", None)                   # Chromium recomputes it
    ids = [0]

    def max_id(n):
        try:
            ids.append(int(n.get("id", 0)))
        except ValueError:
            pass
        for ch in n.get("children", []) or []:
            max_id(ch)
    for root in data["roots"].values():
        if isinstance(root, dict):
            max_id(root)
    nid = max(ids) + 1
    stamp = str(int((time.time() + 11644473600) * 1_000_000))
    folder = {"type": "folder", "name": f"Imported from {browser}", "id": str(nid), "children": [],
              "date_added": stamp, "date_modified": stamp}
    bar = data["roots"]["bookmark_bar"]
    bar["children"] = [c for c in bar.get("children", []) if c.get("name") != folder["name"]]
    for _, t, u in marks:
        nid += 1
        folder["children"].append({"type": "url", "name": t or u, "url": u, "id": str(nid), "date_added": stamp})
    bar["children"].append(folder)
    prof.mkdir(parents=True, exist_ok=True)
    bm.write_text(json.dumps(data, indent=3))
    return len(marks)


def first_run_done() -> bool:
    return (theme.config_dir() / "welcome-done").exists()


def mark_done() -> None:
    p = theme.config_dir() / "welcome-done"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(time.strftime("%Y-%m-%d %H:%M"))
