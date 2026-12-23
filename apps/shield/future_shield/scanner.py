"""Malware scanning with ClamAV, with progress, cancel and a parsed list of threats.

The scanner walks the chosen folders itself (so it can count files, skip exclusions and show
progress), writes the list to a temporary file and runs `clamdscan --fdpass --file-list` (fast,
uses the running daemon) or falls back to `clamscan --file-list`. Every output line is
"<path>: OK", "<path>: <Signature> FOUND" or "<path>: <reason> ERROR".
"""
from __future__ import annotations

import errno
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

HOME = Path.home()

# Places malware most often lands. Missing ones are skipped.
QUICK_TARGETS = [
    HOME / "Downloads", HOME / "Desktop", HOME / "Documents", HOME / ".local/bin",
    HOME / ".config/autostart", HOME / ".local/share/applications", HOME / ".wine/drive_c/users",
    Path("/tmp"), Path("/var/tmp"),
]
FULL_TARGETS = [HOME, Path("/media"), Path("/tmp"), Path("/var/tmp"), Path("/opt"), Path("/usr/local")]
SKIP_DIRS = {".cache", "node_modules", ".git", "__pycache__", ".Trash-1000", "proc", "sys"}
MAX_SCAN_BYTES = 400 * 1024 * 1024      # same idea as ClamAV's MaxFileSize: skip huge files


@dataclass
class Threat:
    path: str
    name: str
    action: str = ""                      # "", "vault", "deleted", "ignored", "failed: ..."

    @property
    def severity(self) -> str:
        n = self.name.lower()
        if any(k in n for k in ("ransom", "trojan", "backdoor", "rootkit", "exploit", "miner", "coinminer")):
            return "High"
        if any(k in n for k in ("pua", "adware", "heuristics", "phishing", "test-signature", "eicar")):
            return "Low"
        return "Medium"


@dataclass
class ScanResult:
    kind: str
    targets: list[str]
    started: float
    finished: float = 0.0
    files_total: int = 0
    files_scanned: int = 0
    threats: list[Threat] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
    engine: str = ""

    @property
    def seconds(self) -> float:
        return max(0.0, (self.finished or time.time()) - self.started)


def parse_line(line: str) -> tuple[str, str, str] | None:
    """Split one ClamAV output line into (path, status, detail). status is OK/FOUND/ERROR."""
    line = line.rstrip("\r\n")
    if not line or line.startswith("-") or ": " not in line:
        return None
    if line.endswith(" FOUND"):
        path, _, sig = line[: -len(" FOUND")].rpartition(": ")
        return path, "FOUND", sig.strip()
    if line.endswith(": OK"):
        return line[:-4], "OK", ""
    if line.endswith(" ERROR"):
        path, _, why = line[: -len(" ERROR")].rpartition(": ")
        return path, "ERROR", why.strip()
    # clamdscan --fdpass prints this (with no "ERROR") when it cannot open a file itself,
    # for example because real-time protection has already blocked it.
    for why in ("Failed to open file", "Access denied"):
        if line.endswith(": " + why):
            return line[: -len(why) - 2], "ERROR", why
    return None


# A file that real-time protection (clamonacc) has blocked cannot be opened at all: the kernel
# answers EPERM, not the EACCES of ordinary file permissions. Such a file is a threat.
BLOCKED_NAME = "Blocked.By-Real-Time-Protection"


def blocked_by_realtime(path: str) -> bool:
    try:
        with open(path, "rb"):
            return False
    except PermissionError as exc:
        return exc.errno == errno.EPERM
    except OSError:
        return False


def is_excluded(path: str, exclusions: Iterable[str]) -> bool:
    p = os.path.normcase(os.path.abspath(path))
    for ex in exclusions:
        e = os.path.normcase(os.path.abspath(os.path.expanduser(ex)))
        if p == e or p.startswith(e.rstrip(os.sep) + os.sep):
            return True
    return False


def collect_files(targets: Iterable[Path], exclusions: Iterable[str] = (),
                  cancel: threading.Event | None = None) -> list[str]:
    exclusions = list(exclusions)
    seen, out = set(), []
    for t in targets:
        t = Path(t)
        if cancel is not None and cancel.is_set():
            break
        if t.is_file() and not t.is_symlink():
            if not is_excluded(str(t), exclusions) and str(t) not in seen:
                seen.add(str(t))
                out.append(str(t))
            continue
        if not t.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(t, followlinks=False):
            if cancel is not None and cancel.is_set():
                break
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS
                           and not is_excluded(os.path.join(dirpath, d), exclusions)]
            for f in filenames:
                p = os.path.join(dirpath, f)
                if p in seen or is_excluded(p, exclusions):
                    continue
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if not (st.st_mode & 0o170000 == 0o100000) or st.st_size > MAX_SCAN_BYTES:
                    continue        # regular files only
                seen.add(p)
                out.append(p)
    return out


def scanner_command(list_file: str) -> tuple[list[str], str]:
    """Pick the scanner. FUTURE_SHIELD_SCANNER overrides it (used by the tests)."""
    override = os.environ.get("FUTURE_SHIELD_SCANNER")
    if override:
        return [*override.split("|"), f"--file-list={list_file}"], "test"
    if shutil.which("clamdscan") and _daemon_up():
        return ["clamdscan", "--fdpass", "--no-summary", f"--file-list={list_file}"], "clamd"
    if shutil.which("clamscan"):
        return ["clamscan", "--no-summary", "--stdout", f"--file-list={list_file}"], "clamscan"
    raise RuntimeError("The virus scanner (ClamAV) is not installed.")


def _daemon_up() -> bool:
    return any(os.path.exists(p) for p in ("/run/clamav/clamd.ctl", "/var/run/clamav/clamd.ctl"))


class ScanJob:
    """Runs a scan in the calling thread; call cancel() from another thread to stop it."""

    def __init__(self, kind: str, targets: list[Path], exclusions: Iterable[str] = (),
                 allowed_hashes: Iterable[str] = (),
                 progress: Callable[[ScanResult, str], None] | None = None):
        self.kind = kind
        self.targets = [Path(t) for t in targets]
        self.exclusions = list(exclusions)
        self.allowed = set(allowed_hashes)
        self.progress = progress or (lambda r, p: None)
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None

    def cancel(self) -> None:
        self._cancel.set()
        p = self._proc
        if p and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass

    def run(self) -> ScanResult:
        r = ScanResult(self.kind, [str(t) for t in self.targets], time.time())
        self.progress(r, "Finding files…")
        files = collect_files(self.targets, self.exclusions, self._cancel)
        r.files_total = len(files)
        if self._cancel.is_set():
            r.cancelled, r.finished = True, time.time()
            return r
        if not files:
            r.finished = time.time()
            return r
        fd, list_file = tempfile.mkstemp(prefix="future-shield-", suffix=".lst")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write("\n".join(files) + "\n")
            cmd, r.engine = scanner_command(list_file)
            self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          text=True, errors="replace", bufsize=1)
            last = 0.0
            assert self._proc.stdout is not None
            for line in self._proc.stdout:
                parsed = parse_line(line)
                if not parsed:
                    continue
                path, status, detail = parsed
                r.files_scanned += 1
                if status == "FOUND":
                    if not self._allowed(path):
                        r.threats.append(Threat(path, detail))
                        self.progress(r, path)
                elif status == "ERROR" and "Excluded" not in detail:
                    if blocked_by_realtime(path) and not self._allowed(path):
                        r.threats.append(Threat(path, BLOCKED_NAME))
                        self.progress(r, path)
                    else:
                        r.errors.append(f"{path}: {detail}")
                now = time.monotonic()
                if now - last > 0.1:
                    last = now
                    self.progress(r, path)
            self._proc.wait()
            if self._cancel.is_set():
                r.cancelled = True
        finally:
            try:
                os.unlink(list_file)
            except OSError:
                pass
        r.files_scanned = min(r.files_scanned, r.files_total)
        r.finished = time.time()
        self.progress(r, "")
        return r

    def _allowed(self, path: str) -> bool:
        if not self.allowed:
            return False
        try:
            from .vault import sha256_file
            return sha256_file(Path(path)) in self.allowed
        except OSError:
            return False
