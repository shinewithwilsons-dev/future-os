import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from future_link import core  # noqa: E402

LIST = """- Pixel 8: 1a2b_3c4d (paired and reachable)
- Galaxy Tab S9: tab_99 (reachable)
- Old phone: f00d (paired)
garbage line
2 devices found"""


class Fake(core.Runner):
    def __init__(self, replies=None):
        self.log, self.replies = [], replies or {}

    def run(self, cmd, timeout=20):
        self.log.append(cmd)
        j = " ".join(cmd)
        for k, v in self.replies.items():
            if k in j:
                return v
        return 0, ""


def test_parse_devices():
    d = core.parse_devices(LIST)
    assert [(x.name, x.id, x.paired, x.reachable) for x in d] == [
        ("Pixel 8", "1a2b_3c4d", True, True), ("Galaxy Tab S9", "tab_99", False, True), ("Old phone", "f00d", True, False)]
    assert [x.status for x in d] == ["Connected", "Ready to pair", "Paired, not nearby"]


def test_commands_and_shortcuts(tmp_path):
    r = Fake({"--list-devices": (0, LIST)})
    link = core.Link(r, config=tmp_path)
    assert len(link.devices()) == 3
    assert link.pair("tab_99")[0] and ["kdeconnect-cli", "--pair", "-d", "tab_99"] in r.log
    link.ping("1a2b_3c4d", "x" * 5000)
    assert len(r.log[-1][-1]) == 1500
    # existing user commands survive; ours are fixed and only call future-link-ask
    f = tmp_path / "1a2b_3c4d" / "kdeconnect_runcommand" / "config"
    f.parent.mkdir(parents=True)
    mine = {"abc": {"name": "Suspend", "command": "systemctl suspend"}}
    f.write_text("[General]\ncommands=@ByteArray(" + json.dumps(mine).replace('"', '\\"') + ")\n")
    link.set_shortcuts("1a2b_3c4d", True)
    assert link.shortcuts_on("1a2b_3c4d")
    cmds = json.loads(f.read_text().split("@ByteArray(", 1)[1].rsplit(")", 1)[0].replace('\\"', '"'))
    assert cmds["abc"]["command"] == "systemctl suspend"
    ours = [c for c in cmds.values() if "future-link-ask" in c["command"]]
    assert len(ours) == 4 and all(c["command"].endswith(" 1a2b_3c4d") for c in ours)
    link.set_shortcuts("1a2b_3c4d", True)          # idempotent
    assert f.read_text().count("future-link-ask") == 4
    link.set_shortcuts("1a2b_3c4d", False)
    assert not link.shortcuts_on("1a2b_3c4d") and "systemctl suspend" in f.read_text()


def test_answers():
    class U:
        def __init__(self): self.q = []
        def ask(self, q): self.q.append(q); return "Sunny, two meetings."
    u = U()
    assert core.answer("brief", Fake(), u) == "Sunny, two meetings." and "my day" in u.q[0]
    r = Fake({"wl-paste": (0, "E = mc^2")})
    core.answer("clipboard", r, u)
    assert u.q[-1].endswith("E = mc^2")
    assert core.answer("clipboard", Fake({"wl-paste": (1, ""), "xclip": (1, "")}), u) == "Nothing is copied on your PC."
    s = core.answer("status", Fake({"is-active": (0, "active"), "apt list": (0, "a [upgradable from: 1]")}))
    assert s.startswith("Your PC: Virus protection on") and "1 update waiting" in s
    assert core.answer("lock", Fake()) == "Your PC is locked."
    assert core.answer("rm -rf", Fake()) == "Unknown Future Link shortcut."

    class Broken:
        def ask(self, q): raise RuntimeError("still loading")
    assert core.answer("brief", Fake(), Broken()) == "Ultron: still loading"


def test_ask_cli_sends_reply(monkeypatch):
    from future_link import ask
    sent = []
    monkeypatch.setattr(ask, "answer", lambda key, r: f"reply for {key}")
    monkeypatch.setattr(core.Link, "ping", lambda self, dev, msg: sent.append((dev, msg)) or True)
    assert ask.main(["status", "dev1"]) == 0 and sent == [("dev1", "reply for status")]
    assert ask.main(["status"]) == 2


def test_window(tmp_path):
    from PySide6.QtWidgets import QApplication
    from future_link.app import LinkWindow
    app = QApplication.instance() or QApplication([])
    r = Fake({"--list-devices": (0, LIST)})
    w = LinkWindow(core.Link(r, config=tmp_path))
    assert w.list.count() == 3 and w.current().name == "Pixel 8"
    assert w.b_send.isEnabled() and not w.b_pair.isEnabled() and w.shortcuts.isEnabled()
    w.shortcuts.setChecked(True)
    assert w.link.shortcuts_on("1a2b_3c4d")
    w.list.setCurrentRow(1)
    assert w.b_pair.isEnabled() and not w.b_send.isEnabled() and not w.shortcuts.isEnabled()
    w.pair()
    assert "Accept" in w.msg.text()
    w.list.setCurrentRow(0)
    f = tmp_path / "a.txt"; f.write_text("hi")
    w.send_files([str(f)])
    assert "Sent 1 of 1 file" in w.msg.text()
    w.text.setText("hello"); w.send_text()
    assert ["kdeconnect-cli", "-d", "1a2b_3c4d", "--share-text", "hello"] in r.log
    w.refresh()
    assert w.current().id == "1a2b_3c4d"      # selection kept across refreshes
    w.grab().save(str(tmp_path / "link.png"))
    missing = LinkWindow(core.Link(Fake({"--version": (127, "")}), config=tmp_path))
    assert not missing.missing.isHidden() and missing.list.count() == 0
