import json
import os
import stat
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from future_orb.client import NOT_INSTALLED, UltronClient, UltronError

FAKE_GOOSE = """#!{py}
import json, os, sys
log = os.environ["FAKE_GOOSE_LOG"]
with open(log, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if os.path.exists(log + ".fail"):
    print("model load failed", file=sys.stderr); sys.exit(1)
text = sys.argv[sys.argv.index("--text") + 1]
print("\\x1b[32mHello John\\x1b[0m" if text == "hi" else "ready now")
"""


@pytest.fixture
def goose(tmp_path, monkeypatch):
    path = tmp_path / "goose"
    path.write_text(FAKE_GOOSE.format(py=sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "goose.log"
    monkeypatch.setenv("FAKE_GOOSE_LOG", str(log))
    return str(path), log


def calls(log):
    return [json.loads(l) for l in log.read_text().splitlines()]


def test_ask_through_goose(home, goose):
    path, log = goose
    c = UltronClient(goose=path, ollama="http://127.0.0.1:9")
    assert c.healthy()
    assert c.ask("hi") == "Hello John"            # colour codes stripped
    first = calls(log)[-1]
    assert first[:2] == ["run", "--quiet"] and "--resume" not in first
    assert first[first.index("--name") + 1] == c.conversation_id and "--system" in first
    c.ask("again")
    assert "--resume" in calls(log)[-1]           # same Goose session keeps the history
    old = c.conversation_id
    c.reset()
    c.ask("hi")
    assert c.conversation_id != old and "--resume" not in calls(log)[-1]


def test_goose_missing(home):
    c = UltronClient(goose="/nonexistent/goose", ollama="http://127.0.0.1:9")
    assert not c.healthy()
    with pytest.raises(UltronError, match="isn't installed"):
        c.ask("hi")
    assert c.messages == [] and NOT_INSTALLED


def test_refuses_remote_ollama():
    with pytest.raises(UltronError):
        UltronClient(ollama="http://example.com:11434")


class FakeOllama(BaseHTTPRequestHandler):
    """Ultron that fails with 500 while the model loads, and an Ollama that loads on /api/generate."""
    loaded = False
    posts = []
    models = ["qwen3:0.6b"]

    def log_message(self, *a):
        pass

    def _json(self, code, data):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        if self.path == "/api/tags":
            self._json(200, {"models": [{"name": m} for m in FakeOllama.models]})
        elif self.path == "/api/ps":
            self._json(200, {"models": [{"name": "qwen3:0.6b"}] if FakeOllama.loaded else []})
        else:
            self._json(200, {"status": "ok"})

    def do_DELETE(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.models.remove(body["model"])
        self._json(200, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.posts.append((self.path, body))
        if self.path == "/api/pull":
            self.send_response(200)
            self.end_headers()
            for line in ({"status": "pulling manifest"}, {"status": "downloading", "total": 100, "completed": 50},
                         {"status": "downloading", "total": 100, "completed": 100}, {"status": "success"}):
                self.wfile.write((json.dumps(line) + "\n").encode())
            FakeOllama.models.append(body["model"])
            return
        if self.path == "/api/generate":
            FakeOllama.loaded = True
            self._json(200, {"done": True})
        elif FakeOllama.loaded:
            self._json(200, {"text": "ready now"})
        else:
            self._json(500, {"detail": "model load timed out"})


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from future_orb import aiconfig
    monkeypatch.setattr(aiconfig, "memory_gb", lambda meminfo=None: 8.0)
    return aiconfig


def test_offline_model_loading(home, goose):
    from future_orb.client import LOADING
    path, log = goose
    FakeOllama.loaded, FakeOllama.posts = False, []
    srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        c = UltronClient(goose=path, ollama=url)
        assert c.local_model() == "qwen3:0.6b" and not c.model_loaded()
        open(str(log) + ".fail", "w").close()          # Goose fails while the model is still loading
        with pytest.raises(UltronError) as e:
            c.ask("hello")
        assert str(e.value) == LOADING and c.messages == []
        failed_name = calls(log)[-1][calls(log)[-1].index("--name") + 1]
        assert c.conversation_id != failed_name                         # next try starts a fresh session
        os.remove(str(log) + ".fail")
        assert c.warm()
        gen = [b for p, b in FakeOllama.posts if p == "/api/generate"][0]
        assert gen == {"model": "qwen3:0.6b", "keep_alive": "30m"}          # load only, no prompt
        assert c.ask("hello") == "ready now"
        assert "--resume" not in calls(log)[-1]
    finally:
        srv.shutdown()


def test_no_offline_model():
    c = UltronClient(ollama="http://127.0.0.1:9")
    assert c.local_model() is None and c.warm() is False


def test_choose_model_by_memory(home, tmp_path):
    A = home
    both = [A.BIG, A.SMALL]
    assert A.choose("auto", 8, both) == A.BIG
    assert A.choose("auto", 4, both) is None            # off below 6 GB by default
    assert A.choose("on", 4, both) == A.SMALL           # the lighter model when turned on
    assert A.choose("on", 4, [A.BIG]) is None           # never the big model on a small PC
    assert A.choose("on", 8, [A.SMALL]) == A.SMALL      # big one missing: use what is there
    assert A.choose("off", 16, both) is None
    assert A.choose("on", 4, ["other:3b"]) is None        # only our two models are used


def test_mode_saved(home):
    A = home
    assert A.mode() == "auto"
    assert A.set_mode("on") and A.mode() == "on"
    assert not A.set_mode("sometimes") and A.mode() == "on"
    A.config_file().write_text("not json")
    assert A.mode() == "auto"
    assert A.main(["set", "off"]) == 0 and A.mode() == "off"
    assert A.main(["bogus"]) == 2


def test_real_meminfo_parse(tmp_path):
    from future_orb import aiconfig
    import importlib
    fresh = importlib.reload(aiconfig)
    f = tmp_path / "meminfo"
    f.write_text("MemTotal:        3989504 kB\nMemFree: 1 kB\n")
    assert 3.9 < fresh.memory_gb(str(f)) < 4.5
    f.write_text("MemTotal:        7864320 kB\n")      # "8 GB" PC shows about 7.5
    assert fresh.memory_gb(str(f)) >= 6
    assert fresh.memory_gb(str(tmp_path / "missing")) == 0.0


def test_small_pc_offline_off(home, monkeypatch):
    A = home
    monkeypatch.setattr(A, "memory_gb", lambda meminfo=None: 4.0)
    FakeOllama.loaded, FakeOllama.posts = False, []
    srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        c = UltronClient(goose="/nonexistent/goose", ollama=url)
        assert c.local_model() is None and c.warm() is False
        assert not [p for p, _ in FakeOllama.posts if p == "/api/generate"]      # nothing loaded
        with pytest.raises(UltronError) as e:
            c.ask("hi")
        assert str(e.value) == A.OFF_HINT
        A.set_mode("on")
        assert c.local_model() == A.SMALL and c.warm()
        assert FakeOllama.posts[-1][1]["model"] == A.SMALL
    finally:
        srv.shutdown()


def test_single_instance():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication
    from future_orb import app as O
    qapp = QApplication.instance() or QApplication([])
    name = f"future-orb-test-{os.getpid()}"
    assert not O.already_running(name, b"ping")

    class FakeOrb(O.QObject):
        def __init__(self):
            super().__init__()
            self.opened = 0
            outer = self

            class P:
                def isVisible(self):
                    return outer.opened > 0
            self.panel = P()

        def toggle_panel(self):
            self.opened += 1

    orb = FakeOrb()
    server = O.listen(name, orb)
    assert server.isListening()
    assert O.already_running(name, b"open")
    for _ in range(50):
        QCoreApplication.processEvents()
        if orb.opened:
            break
        import time; time.sleep(0.02)
    assert orb.opened == 1
    server.close()


def test_goose_config(home, monkeypatch):
    A = home
    assert A.managed_goose()
    assert A.write_goose_config()
    text = A.goose_config_file().read_text()
    assert "GOOSE_TELEMETRY_ENABLED: false" in text
    assert text.startswith(A.MARK) and "GOOSE_MODEL: \"qwen3:1.7b\"" in text and "GOOSE_MODE: auto" in text
    dev = text.index("developer:")
    assert "enabled: true" in text[dev:dev + 80]                        # 8 GB: unlocked, shell/file tools on
    mid = A.goose_config(A.BIG, gb=6.5)                                 # 6-8 GB: Pilot only
    assert "enabled: false" in mid[mid.index("developer:"):][:80] and "GOOSE_MODE: auto" in mid
    assert A.unlocked(A.BIG, 7.8) and not A.unlocked(A.BIG, 7.0) and not A.unlocked(A.SMALL, 16)
    pil = text.index("future-pilot:")
    assert "enabled: true" in text[pil:pil + 60] and "args: [mcp]" in text
    monkeypatch.setattr(A, "memory_gb", lambda meminfo=None: 4.0)
    A.main(["set", "on"])                                              # lighter model: chat only, no tools
    text = A.goose_config_file().read_text()
    assert "qwen3:0.6b" in text and "GOOSE_MODE: chat" in text
    pil = text.index("future-pilot:")
    assert "enabled: false" in text[pil:pil + 60]
    A.goose_config_file().write_text("GOOSE_PROVIDER: anthropic\nGOOSE_MODEL: claude\n")   # user took over
    assert not A.managed_goose() and not A.write_goose_config()
    assert A.goose_config_file().read_text().startswith("GOOSE_PROVIDER: anthropic")


def test_stronger_model(home, monkeypatch):
    A = home
    assert A.strong_model(4) is None and A.strong_model(7.8) == A.STRONG_4B and A.strong_model(16) == A.STRONG_8B
    FakeOllama.models = ["qwen3:0.6b", "qwen3:1.7b"]
    srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        c = UltronClient(goose="/nonexistent/goose", ollama=url)
        assert c.local_model() == A.BIG
        seen = []
        assert c.pull(A.STRONG_4B, lambda f, st: seen.append(round(f, 2)))
        assert 0.5 in seen and 1.0 in seen
        A.set_strong(True)
        assert c.local_model() == A.STRONG_4B and A.unlocked(A.STRONG_4B)        # 8 GB home fixture
        assert A.mode() == "auto"                                                # other settings kept
        A.write_goose_config()
        assert "qwen3:4b" in A.goose_config_file().read_text()
        assert c.remove_model(A.STRONG_4B)
        A.set_strong(False)
        assert c.local_model() == A.BIG
    finally:
        srv.shutdown()
        FakeOllama.models = ["qwen3:0.6b"]


class ChatOllama(FakeOllama):
    """An Ollama that answers /api/chat in a stream, with a stray think block."""
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.posts.append((self.path, body))
        if self.path != "/api/chat":
            return super().do_POST()
        self.send_response(200)
        self.end_headers()
        for piece in ("<think></think>", "Hello", " there."):
            self.wfile.write((json.dumps({"message": {"role": "assistant", "content": piece}, "done": False}) + "\n").encode())
        self.wfile.write((json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode())


def test_light_model_answers_without_goose(home, goose, monkeypatch, tmp_path):
    path, log = goose
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    from future_orb import aiconfig
    monkeypatch.setattr(aiconfig, "memory_gb", lambda meminfo=None: 4.0)
    aiconfig.set_mode("on") if hasattr(aiconfig, "set_mode") else aiconfig._save({"offline": "on"})
    gc = aiconfig.goose_config_file()
    gc.parent.mkdir(parents=True, exist_ok=True)
    gc.write_text(aiconfig.goose_config(aiconfig.SMALL, 4.0))
    FakeOllama.models, FakeOllama.posts, FakeOllama.loaded = ["qwen3:0.6b"], [], True
    srv = HTTPServer(("127.0.0.1", 0), ChatOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = UltronClient(goose=path, ollama=f"http://127.0.0.1:{srv.server_port}")
        assert c.direct()
        assert c.ask("hi") == "Hello there."
        assert not log.exists()                                    # Goose was not used
        sent = [b for p, b in FakeOllama.posts if p == "/api/chat"][0]
        assert sent["model"] == "qwen3:0.6b" and sent["think"] is False and sent["options"]["num_ctx"] == 2048
        assert [m["role"] for m in sent["messages"]] == ["system", "user"]
        c.ask("and again")
        sent = [b for p, b in FakeOllama.posts if p == "/api/chat"][-1]
        assert [m["role"] for m in sent["messages"]] == ["system", "user", "assistant", "user"]
    finally:
        srv.shutdown()


def test_bigger_model_still_uses_goose(home, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    from future_orb import aiconfig
    gc = aiconfig.goose_config_file()
    gc.parent.mkdir(parents=True, exist_ok=True)
    gc.write_text(aiconfig.goose_config(aiconfig.BIG, 8.0))
    monkeypatch.setattr(aiconfig, "current", lambda installed=None: aiconfig.BIG)
    assert not UltronClient(ollama="http://127.0.0.1:9").direct()


def test_music_commands_parse():
    from future_orb.music import parse
    assert parse("Play something relaxing") == {"cmd": "play", "query": "something relaxing"}
    assert parse("put on some Arctic Monkeys please") == {"cmd": "play", "query": "Arctic Monkeys"}
    assert parse("play my liked songs") == {"cmd": "play", "query": "my liked songs"}
    assert parse("pause") == {"cmd": "pause"} and parse("Stop the music.") == {"cmd": "pause"}
    assert parse("next song") == {"cmd": "next"} and parse("skip") == {"cmd": "next"}
    assert parse("What's playing?") == {"cmd": "now"} and parse("what song is this") == {"cmd": "now"}
    assert parse("play a game of chess with me") is None
    assert parse("why is my PC slow?") is None
    assert parse("Make me a playlist of 90s rock") == {"cmd": "playlist", "query": "90s rock"}
    assert parse("create a playlist for a road trip.") == {"cmd": "playlist", "query": "a road trip"}


def test_music_commands_reach_future_music(home, goose, tmp_path, monkeypatch):
    import socket as so
    path, log = goose
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    got = []
    srv = so.socket(so.AF_UNIX, so.SOCK_STREAM)
    srv.bind(str(tmp_path / "future-music.sock"))
    srv.listen(1)

    def serve():
        conn, _ = srv.accept()
        with conn:
            got.append(json.loads(conn.recv(4096).decode()))
            conn.sendall(b'{"ok": true, "say": "Playing something relaxing."}\n')
    threading.Thread(target=serve, daemon=True).start()
    c = UltronClient(goose=path, ollama="http://127.0.0.1:9")
    assert c.ask("play something relaxing") == "Playing something relaxing."
    assert got == [{"cmd": "play", "query": "something relaxing"}]
    assert not log.exists()                       # answered without the AI
    srv.close()
    monkeypatch.setenv("FUTURE_ORB_MUSIC", "/nonexistent/future-music")
    import importlib
    from future_orb import music
    importlib.reload(music)
    assert music.handle("pause") == "Future Music isn't playing anything right now."
    assert music.handle("play jazz") == "Future Music isn't installed on this PC."
