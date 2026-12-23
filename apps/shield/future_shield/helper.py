"""future-shield-helper: the only part of Future Shield that runs as root.

Started with pkexec (polkit action org.futureos.shield.manage, administrator password, kept for a
few minutes). The calling user is PKEXEC_UID; a user can only see, restore or delete their own
vault items. Every command prints one JSON object on stdout: {"ok": true, ...} or
{"ok": false, "error": "..."}.

    future-shield-helper vault-add --threat NAME PATH [PATH...]
    future-shield-helper vault-restore ID [--dest PATH] [--overwrite]
    future-shield-helper vault-delete ID [ID...]
    future-shield-helper vault-rescan ID
    future-shield-helper delete PATH [PATH...]
    future-shield-helper rkhunter
    future-shield-helper update-definitions
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from .vault import Vault, VaultError

SYSTEM_ROOT = Path("/var/lib/future-shield")
# Never touched by "delete", whatever the scanner says (a false positive here breaks the PC).
PROTECTED_PREFIXES = ("/bin/", "/boot/", "/etc/", "/lib/", "/lib64/", "/sbin/", "/usr/bin/", "/usr/lib/",
                      "/usr/sbin/", "/usr/share/", "/proc/", "/sys/", "/dev/", "/run/")


def state_root() -> Path:
    return Path(os.environ.get("FUTURE_SHIELD_STATE", SYSTEM_ROOT))


def caller_uid() -> int:
    v = os.environ.get("PKEXEC_UID")
    if v and v.isdigit():
        return int(v)
    return os.getuid() if hasattr(os, "getuid") else 0


def write_index(vault: Vault, uid: int) -> None:
    """Per-user, read-only copy of the user's vault list, so the app can show it without root."""
    idx_dir = state_root() / "index"
    idx_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(idx_dir, 0o755)
    items = [i.public() for i in vault.items(uid)]
    tmp = idx_dir / f".{uid}.json.tmp"
    tmp.write_text(json.dumps(items, indent=1), encoding="utf-8")
    if os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0:
        os.chown(tmp, uid, -1)
        os.chmod(tmp, 0o400)
    os.replace(tmp, idx_dir / f"{uid}.json")


def _scanner_for(path: str) -> list[str]:
    override = os.environ.get("FUTURE_SHIELD_SCANNER")
    if override:
        return [*override.split("|"), path]
    if shutil.which("clamdscan"):
        return ["clamdscan", "--fdpass", "--no-summary", path]
    return ["clamscan", "--no-summary", path]


def cmd_vault_add(vault: Vault, uid: int, a) -> dict:
    done, failed = [], []
    for p in a.paths:
        try:
            item = vault.add(Path(p), a.threat, owner_uid=uid)
            done.append(item.public())
        except (VaultError, OSError) as exc:
            failed.append({"path": p, "error": str(exc)})
    write_index(vault, uid)
    return {"ok": not failed, "added": done, "failed": failed,
            **({"error": "; ".join(f["error"] for f in failed)} if failed else {})}


def cmd_vault_restore(vault: Vault, uid: int, a) -> dict:
    target = vault.restore(a.id, owner_uid=uid, dest=Path(a.dest) if a.dest else None, overwrite=a.overwrite)
    write_index(vault, uid)
    return {"ok": True, "restored": str(target)}


def cmd_vault_delete(vault: Vault, uid: int, a) -> dict:
    for i in a.ids:
        vault.delete(i, owner_uid=uid)
    write_index(vault, uid)
    return {"ok": True, "deleted": a.ids}


def cmd_vault_rescan(vault: Vault, uid: int, a) -> dict:
    item = vault.get(a.id, owner_uid=uid)
    tmpdir = Path(tempfile.mkdtemp(prefix="rescan-", dir=state_root()))
    try:
        if os.name == "posix":
            os.chmod(tmpdir, 0o711)
        plain = tmpdir / "sample"
        from .vault import _unxor_stream
        with open(vault._dir(item.id) / "data", "rb") as src, open(plain, "wb") as dst:
            _unxor_stream(src, dst, bytes.fromhex(item.key))
        if os.name == "posix":
            os.chmod(plain, 0o644)        # clamd (user clamav) must be able to read it
        p = subprocess.run(_scanner_for(str(plain)), capture_output=True, text=True, timeout=300)
        out = p.stdout + p.stderr
        found = [ln.rsplit(": ", 1)[-1].removesuffix(" FOUND") for ln in out.splitlines() if ln.endswith(" FOUND")]
        return {"ok": True, "still_infected": bool(found), "threat": found[0] if found else ""}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def safe_to_delete(path: str, uid: int) -> str | None:
    """Return a reason the file may not be deleted, or None if it may."""
    p = os.path.normpath(path) if path.startswith("/") else os.path.abspath(path)
    p = p.replace("\\", "/") if path.startswith("/") else p
    if any(p.startswith(x) for x in PROTECTED_PREFIXES):
        return "it is part of the operating system (update Future OS instead)"
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        return "it no longer exists"
    if not (stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)):
        return "it is not a file"
    if uid != 0 and hasattr(st, "st_uid") and st.st_uid not in (uid, 0) and not p.startswith(("/tmp/", "/var/tmp/")):
        return "it belongs to another user"
    return None


def cmd_delete(vault: Vault, uid: int, a) -> dict:
    deleted, failed = [], []
    for p in a.paths:
        why = safe_to_delete(p, uid)
        if why:
            failed.append({"path": p, "error": f"Not deleted: {why}."})
            continue
        try:
            os.unlink(p)
            deleted.append(p)
        except OSError as exc:
            failed.append({"path": p, "error": exc.strerror or str(exc)})
    return {"ok": not failed, "deleted": deleted, "failed": failed,
            **({"error": "; ".join(f["error"] for f in failed)} if failed else {})}


def cmd_kill(vault: Vault, uid: int, a) -> dict:
    """Stop a process that tools.suspicious_processes() flagged (miner names, /tmp, deleted exe)."""
    import signal
    from .tools import suspicious_processes
    flagged = {f.ref["pid"] for f in suspicious_processes()}
    if a.pid not in flagged:
        return {"ok": False, "error": "That program is not on the suspicious list any more."}
    os.kill(a.pid, signal.SIGTERM)
    return {"ok": True}


def cmd_rkhunter(vault: Vault, uid: int, a) -> dict:
    if not shutil.which("rkhunter"):
        return {"ok": False, "error": "The rootkit checker (rkhunter) is not installed."}
    subprocess.run(["rkhunter", "--propupd", "--nocolors", "-q"], capture_output=True, timeout=600) \
        if not Path("/var/lib/rkhunter/db/rkhunter.dat").exists() else None
    p = subprocess.run(["rkhunter", "--check", "--sk", "--rwo", "--nocolors", "--noappend-log"],
                       capture_output=True, text=True, timeout=1800)
    warnings = [ln.strip() for ln in (p.stdout + p.stderr).splitlines() if ln.strip()]
    return {"ok": True, "warnings": warnings[:200]}


def cmd_update_definitions(vault: Vault, uid: int, a) -> dict:
    if shutil.which("systemctl") and subprocess.run(["systemctl", "is-enabled", "clamav-freshclam"],
                                                    capture_output=True).returncode == 0:
        p = subprocess.run(["systemctl", "restart", "clamav-freshclam"], capture_output=True, text=True, timeout=120)
    else:
        p = subprocess.run(["freshclam", "--quiet"], capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        return {"ok": False, "error": (p.stderr or p.stdout or "Update failed.").strip()[:400]}
    return {"ok": True}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="future-shield-helper")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("vault-add")
    s.add_argument("--threat", default="Unknown")
    s.add_argument("paths", nargs="+")
    s.set_defaults(fn=cmd_vault_add)
    s = sub.add_parser("vault-restore")
    s.add_argument("id")
    s.add_argument("--dest")
    s.add_argument("--overwrite", action="store_true")
    s.set_defaults(fn=cmd_vault_restore)
    s = sub.add_parser("vault-delete")
    s.add_argument("ids", nargs="+")
    s.set_defaults(fn=cmd_vault_delete)
    s = sub.add_parser("vault-rescan")
    s.add_argument("id")
    s.set_defaults(fn=cmd_vault_rescan)
    s = sub.add_parser("delete")
    s.add_argument("paths", nargs="+")
    s.set_defaults(fn=cmd_delete)
    s = sub.add_parser("kill")
    s.add_argument("pid", type=int)
    s.set_defaults(fn=cmd_kill)
    sub.add_parser("rkhunter").set_defaults(fn=cmd_rkhunter)
    sub.add_parser("update-definitions").set_defaults(fn=cmd_update_definitions)
    sub.add_parser("vault-index").set_defaults(fn=lambda v, u, a: (write_index(v, u), {"ok": True})[1])
    return ap


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    uid = caller_uid()
    vault = Vault(state_root() / "vault")
    try:
        result = a.fn(vault, uid, a)
    except VaultError as exc:
        result = {"ok": False, "error": str(exc)}
    except subprocess.TimeoutExpired:
        result = {"ok": False, "error": "The operation took too long and was stopped."}
    except OSError as exc:
        result = {"ok": False, "error": exc.strerror or str(exc)}
    print(json.dumps(result))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
