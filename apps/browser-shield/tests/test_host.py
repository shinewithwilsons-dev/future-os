import importlib.machinery
import importlib.util
import io
import json
import struct
import subprocess
from pathlib import Path

HOST = Path(__file__).resolve().parent.parent / "native" / "future-shield-browser-host"


def load(home):
    loader = importlib.machinery.SourceFileLoader("fshost", str(HOST))
    spec = importlib.util.spec_from_loader("fshost", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    m.HOME = home
    m.DATA = home / ".local/share/future-shield"
    m.HELPER = str(home / "no-such-helper")
    return m


def fake_run(code, out=""):
    def run(cmd, **kw):
        run.cmd = cmd
        return subprocess.CompletedProcess(cmd, code, out, "")
    return run


def test_scan_and_quarantine(tmp_path):
    m = load(tmp_path)
    f = tmp_path / "Downloads" / "setup.exe"
    f.parent.mkdir()
    f.write_text("x")
    assert m.scan(str(f), fake_run(0)) == {"ok": True, "result": "clean"}
    r = m.scan(str(f), fake_run(1, f"{f}: Win.Test.EICAR_HDB-1 FOUND\n"))
    assert r["result"] == "infected" and r["threat"] == "Win.Test.EICAR_HDB-1" and r["vault"] is False
    assert not f.exists()
    blocked = f.with_name("setup.exe.blocked-by-future-shield")
    assert blocked.exists() and (blocked.stat().st_mode & 0o777) == 0
    blocked.chmod(0o600)
    # outside home, relative paths and folders are refused
    assert m.scan("/etc/passwd", fake_run(0))["ok"] is False
    assert m.scan("Downloads/setup.exe", fake_run(0))["ok"] is False
    assert m.scan(str(tmp_path), fake_run(0))["ok"] is False
    assert m.scan(str(tmp_path / ".." / "x"), fake_run(0))["ok"] is False


def test_stats_and_protocol(tmp_path):
    m = load(tmp_path)
    assert m.handle({"type": "stats", "blocked": {"ads": 3}, "evil": "x"}) == {"ok": True}
    saved = json.loads((tmp_path / ".local/share/future-shield/browser.json").read_text())
    assert saved["blocked"] == {"ads": 3} and "evil" not in saved
    assert m.handle({"type": "run", "cmd": "rm -rf ~"})["ok"] is False
    assert m.handle("nope")["ok"] is False
    body = json.dumps({"type": "stats"}).encode()
    msg = m.read_msg(io.BytesIO(struct.pack("<I", len(body)) + body))
    assert msg == {"type": "stats"}
    out = io.BytesIO()
    m.write_msg({"ok": True}, out)
    assert out.getvalue()[4:] == b'{"ok": true}' and struct.unpack("<I", out.getvalue()[:4])[0] == 12
    assert m.read_msg(io.BytesIO(struct.pack("<I", 5_000_000))) is None


def test_vault_through_helper(tmp_path, monkeypatch):
    m = load(tmp_path)
    helper = tmp_path / "helper"; helper.write_text("#!/bin/sh\n"); helper.chmod(0o755)
    m.HELPER = str(helper)
    monkeypatch.setattr(m.shutil, "which", lambda n: "/usr/bin/" + n)
    f = tmp_path / "Downloads" / "bad.exe"; f.parent.mkdir(); f.write_text("x")
    calls = []
    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[0] == "pkexec":
            f.unlink()                      # the helper moved it into the vault
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return subprocess.CompletedProcess(cmd, 1, f"{f}: Eicar FOUND\n", "")
    r = m.scan(str(f), run)
    assert r["vault"] is True and calls[-1] == ["pkexec", str(helper), "vault-add", "--threat", "Eicar", str(f)]
