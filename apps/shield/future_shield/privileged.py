"""Talk to the root helper (pkexec future-shield-helper) and read the user's vault index."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HELPER = "/usr/libexec/future-shield-helper"


def dev_mode() -> bool:
    """FUTURE_SHIELD_STATE set (tests, development): run the helper in-process, no root."""
    return bool(os.environ.get("FUTURE_SHIELD_STATE"))


def call(*args: str, timeout: int = 3600) -> dict:
    if dev_mode():
        cmd = [sys.executable, "-m", "future_shield.helper", *args]
    else:
        cmd = ["pkexec", HELPER, *args]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return {"ok": False, "error": "pkexec is missing; administrator actions are not available."}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "The operation took too long."}
    if p.returncode in (126, 127) and not dev_mode():
        return {"ok": False, "error": "Administrator permission was not given.", "cancelled": True}
    try:
        lines = [ln for ln in p.stdout.splitlines() if ln.startswith("{")]
        return json.loads(lines[-1])
    except (IndexError, ValueError):
        return {"ok": False, "error": (p.stderr or p.stdout or "The helper did not answer.").strip()[:400]}


def vault_items() -> list[dict]:
    root = Path(os.environ.get("FUTURE_SHIELD_STATE", "/var/lib/future-shield"))
    uid = os.getuid() if hasattr(os, "getuid") else 0
    try:
        return json.loads((root / "index" / f"{uid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
