"""Future Backup: copies of your home folder on a USB drive (or any folder), kept as dated snapshots.

Each backup is a full-looking folder, but files that did not change are hard links to the previous backup,
so a daily backup only takes the space of what changed. Uses rsync. Restoring never overwrites: a file that
already exists comes back as "name (restored).ext".
"""
from __future__ import annotations

import filecmp
import json
import os
import re
import shutil
import socket
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

STAMP = "%Y-%m-%d_%H%M%S"
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}$")
DEFAULT_EXCLUDES = [".cache/", ".local/share/Trash/", ".thumbnails/", "Downloads/*.part", ".local/share/baloo/",
                    ".var/app/*/cache/", ".steam/", ".local/share/Steam/", ".ollama/models/", "snap/",
                    ".mozilla/firefox/*/cache2/", ".config/chromium/*/Cache/", ".config/chromium/*/Code Cache/",
                    "*.tmp", "*.swp", ".future-backup-*"]
MOUNT_ROOTS = [Path("/media"), Path("/run/media")]


def config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "future-os" / "backup.json"


@dataclass
class Settings:
    target: str = ""                 # folder on the drive that holds FutureBackup
    drive_uuid: str = ""             # so a scheduled backup finds the drive wherever it mounts
    include: list = field(default_factory=lambda: [str(Path.home())])
    exclude: list = field(default_factory=lambda: list(DEFAULT_EXCLUDES))
    skip_downloads: bool = False
    keep_daily: int = 7
    keep_weekly: int = 4
    keep_monthly: int = 6
    schedule: str = "daily"          # off | daily | weekly
    last: str = ""
    last_result: str = ""

    @classmethod
    def load(cls) -> "Settings":
        try:
            d = json.loads(config_path().read_text())
            return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self) -> None:
        p = config_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), indent=1))


class BackupError(Exception):
    pass


# ---------------------------------------------------------------- drives
@dataclass
class Drive:
    label: str
    mount: str
    uuid: str
    size_gb: float
    free_gb: float
    removable: bool


def drives(runner=None) -> list[Drive]:
    """Mounted drives a backup could go to (USB drives first)."""
    try:
        out = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,LABEL,MOUNTPOINT,UUID,SIZE,RM,HOTPLUG,TYPE"],
                             capture_output=True, text=True, timeout=10).stdout
        data = json.loads(out)
    except (OSError, ValueError, subprocess.SubprocessError):
        data = {"blockdevices": []}
    found = []

    def walk(devs, removable=False):
        for d in devs:
            rm = removable or bool(d.get("rm")) or bool(d.get("hotplug"))
            mp = d.get("mountpoint")
            if mp and any(mp.startswith(str(r) + "/") for r in MOUNT_ROOTS):
                try:
                    du = shutil.disk_usage(mp)
                except OSError:
                    continue
                found.append(Drive(d.get("label") or Path(mp).name, mp, d.get("uuid") or "", round(du.total / 1e9, 1),
                                   round(du.free / 1e9, 1), rm))
            walk(d.get("children") or [], rm)
    walk(data.get("blockdevices", []))
    return sorted(found, key=lambda d: (not d.removable, d.label.lower()))


def find_target(s: Settings) -> Path | None:
    """Where backups go now: the saved folder, or the same drive mounted somewhere else."""
    if s.target and Path(s.target).is_dir():
        return Path(s.target)
    if s.drive_uuid:
        for d in drives():
            if d.uuid == s.drive_uuid:
                p = Path(d.mount) / "FutureBackup"
                if p.is_dir():
                    return p
    return None


def backup_root(target: Path) -> Path:
    """FutureBackup/<computer>-<user> inside the chosen folder."""
    who = f"{socket.gethostname()}-{os.environ.get('USER') or Path.home().name}"
    base = target if target.name == "FutureBackup" else target / "FutureBackup"
    return base / re.sub(r"[^\w.-]", "_", who)


# ---------------------------------------------------------------- backups
@dataclass
class BackupSet:
    path: Path
    when: float

    @property
    def label(self) -> str:
        return time.strftime("%A %d %B %Y, %H:%M", time.localtime(self.when))


def list_sets(root: Path) -> list[BackupSet]:
    sets = []
    if root.is_dir():
        for p in root.iterdir():
            if p.is_dir() and STAMP_RE.match(p.name) and (p / ".future-backup-done").exists():
                sets.append(BackupSet(p, time.mktime(time.strptime(p.name, STAMP))))
    return sorted(sets, key=lambda b: b.when, reverse=True)


def run_backup(s: Settings, target: Path | None = None, progress=None, now: float | None = None) -> BackupSet:
    """Make one backup. progress(percent, text) is called while rsync runs."""
    if not shutil.which("rsync"):
        raise BackupError("Backups need rsync.")
    target = target or find_target(s)
    if not target:
        raise BackupError("The backup drive isn't plugged in.")
    root = backup_root(Path(target))
    root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime(STAMP, time.localtime(now or time.time()))
    dest = root / stamp
    partial = root / (stamp + ".partial")
    if partial.exists():
        shutil.rmtree(partial, ignore_errors=True)
    previous = list_sets(root)
    sources = [Path(p) for p in s.include if Path(p).exists()]
    if not sources:
        raise BackupError("None of the folders to back up exist.")
    excludes = list(s.exclude) + (["Downloads/"] if s.skip_downloads else [])
    # never back the backup up into itself
    for src in sources:
        if Path(target).resolve().is_relative_to(src.resolve()):
            excludes.append(str(Path(target).resolve()) + "/")   # anchored: --relative transfers from /
    cmd = ["rsync", "-a", "--relative", "--delete", "--no-inc-recursive", "--info=progress2", "--human-readable",
           "--partial", "--safe-links"]
    for e in excludes:
        cmd += ["--exclude", e]
    if previous:
        cmd += ["--link-dest", str(previous[0].path)]
    # --relative keeps the full path (home/john/...), so several folders can be backed up together
    cmd += [str(src.resolve()) + ("/" if src.is_dir() else "") for src in sources] + [str(partial) + "/"]
    partial.mkdir(parents=True)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    last_err = []
    buf = ""
    while True:
        ch = proc.stdout.read(1)
        if not ch:
            break
        if ch in "\r\n":
            m = re.search(r"(\d+)%", buf)
            if m and progress:
                progress(int(m.group(1)), buf.strip())
            buf = ""
        else:
            buf += ch
    err = proc.stderr.read()
    code = proc.wait()
    last_err = [ln for ln in err.splitlines() if ln.strip()]
    # 23/24: some files vanished or couldn't be read (open lock files): the backup is still good
    if code not in (0, 23, 24):
        shutil.rmtree(partial, ignore_errors=True)
        raise BackupError("The backup stopped: " + (last_err[-1] if last_err else f"rsync error {code}"))
    (partial / ".future-backup-done").write_text(json.dumps({"sources": [str(p) for p in sources],
                                                             "warnings": last_err[-20:], "code": code}))
    partial.rename(dest)
    prune(root, s)
    s.last = stamp
    s.last_result = "ok" if code == 0 else f"ok, {len(last_err)} file(s) skipped"
    s.save()
    return BackupSet(dest, time.mktime(time.strptime(stamp, STAMP)))


def prune(root: Path, s: Settings) -> list[Path]:
    """Keep the newest backup of each of the last N days, weeks and months; delete the rest."""
    sets = list_sets(root)
    keep: set[Path] = set()
    for fmt, n in (("%Y-%m-%d", s.keep_daily), ("%G-%V", s.keep_weekly), ("%Y-%m", s.keep_monthly)):
        seen = []
        for b in sets:
            key = time.strftime(fmt, time.localtime(b.when))
            if key not in seen:
                seen.append(key)
                if len(seen) <= n:
                    keep.add(b.path)
    if sets:
        keep.add(sets[0].path)
    gone = []
    for b in sets:
        if b.path not in keep:
            shutil.rmtree(b.path, ignore_errors=True)
            gone.append(b.path)
    return gone


# ---------------------------------------------------------------- restoring
def browse(bset: BackupSet, rel: str = "") -> tuple[Path, list[Path]]:
    """Folder inside a backup (rel is an original absolute path like /home/john/Documents)."""
    base = bset.path
    p = base / rel.lstrip("/") if rel else base
    if not p.resolve().is_relative_to(base.resolve()):
        raise BackupError("That isn't inside the backup.")
    items = sorted((c for c in p.iterdir() if c.name != ".future-backup-done"),
                   key=lambda c: (not c.is_dir(), c.name.lower())) if p.is_dir() else []
    return p, items


def original_path(bset: BackupSet, item: Path) -> Path:
    return Path("/") / item.relative_to(bset.path)


def _free_name(p: Path) -> Path:
    if not p.exists():
        return p
    stem, suf = (p.stem, p.suffix) if p.is_file() or "." in p.name else (p.name, "")
    i = 1
    while True:
        cand = p.with_name(f"{stem} (restored{'' if i == 1 else ' ' + str(i)}){suf}")
        if not cand.exists():
            return cand
        i += 1


def restore(bset: BackupSet, items: list[Path], to: Path | None = None) -> list[Path]:
    """Copy items back to where they came from (or into `to`), never overwriting anything."""
    done = []
    for it in items:
        if not it.resolve().is_relative_to(bset.path.resolve()):
            raise BackupError("That isn't inside the backup.")
        dest = (to / it.name) if to else original_path(bset, it)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            if it.is_file() and dest.is_file() and _same(it, dest):
                done.append(dest)
                continue
            dest = _free_name(dest)
        if it.is_dir():
            shutil.copytree(it, dest, symlinks=True)
        else:
            shutil.copy2(it, dest)
        done.append(dest)
    return done


def _same(a: Path, b: Path) -> bool:
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        return filecmp.cmp(a, b, shallow=False)      # compare contents: same size and time isn't proof
    except OSError:
        return False


def search(bset: BackupSet, term: str, limit: int = 200) -> list[Path]:
    term = term.lower().strip()
    out = []
    if not term:
        return out
    for dirpath, dirs, files in os.walk(bset.path):
        for n in dirs + files:
            if term in n.lower():
                out.append(Path(dirpath) / n)
                if len(out) >= limit:
                    return out
    return out


# ---------------------------------------------------------------- schedule (systemd user timer)
UNIT_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"


def write_timer(schedule: str, exe: str = "future-control", unit_dir: Path | None = None, runner=None) -> list[Path]:
    unit_dir = unit_dir or UNIT_DIR
    unit_dir.mkdir(parents=True, exist_ok=True)
    svc = unit_dir / "future-backup.service"
    tim = unit_dir / "future-backup.timer"
    svc.write_text(f"""[Unit]
Description=Future Backup (copies your files to the backup drive if it is plugged in)

[Service]
Type=oneshot
Nice=10
IOSchedulingClass=idle
ExecStart={exe} --backup-now --quiet
""")
    when = {"daily": "daily", "weekly": "weekly"}.get(schedule, "daily")
    tim.write_text(f"""[Unit]
Description=Future Backup schedule

[Timer]
OnCalendar={when}
Persistent=true
RandomizedDelaySec=15min

[Install]
WantedBy=timers.target
""")
    if runner is not None:
        runner.run(["systemctl", "--user", "daemon-reload"])
        if schedule == "off":
            runner.run(["systemctl", "--user", "disable", "--now", "future-backup.timer"])
        else:
            runner.run(["systemctl", "--user", "enable", "--now", "future-backup.timer"])
    return [svc, tim]


def size_of(path: Path) -> int:
    total = 0
    seen = set()
    for dirpath, _, files in os.walk(path):
        for f in files:
            try:
                st = os.lstat(os.path.join(dirpath, f))
            except OSError:
                continue
            if st.st_ino in seen:
                continue
            seen.add(st.st_ino)
            total += st.st_size
    return total
