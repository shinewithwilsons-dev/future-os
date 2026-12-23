import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from future_welcome import system, theme  # noqa: E402


class FakeRunner(system.Runner):
    def __init__(self, replies=None):
        super().__init__()
        self.replies = replies or {}
        self.inputs = []

    def run(self, cmd, input=None, timeout=60):
        self.log.append(cmd)
        self.inputs.append(input)
        for key, reply in self.replies.items():
            if key in " ".join(cmd):
                return reply
        return 0, ""


def make_windows(root):
    u = root / "Users" / "John"
    (root / "Windows" / "System32").mkdir(parents=True)
    for d in ("Documents/Letters", "Pictures/Holiday", "Desktop", "Downloads", "Music", "Videos"):
        (u / d).mkdir(parents=True)
    (root / "Users" / "Public" / "Documents").mkdir(parents=True)
    (u / "Documents" / "Letters" / "bank.docx").write_bytes(b"d" * 3000)
    (u / "Documents" / "desktop.ini").write_text("x")
    (u / "Pictures" / "Holiday" / "beach.jpg").write_bytes(b"j" * 5000)
    (u / "Desktop" / "todo.txt").write_text("milk")
    (u / "Downloads" / "setup.exe").write_bytes(b"MZ")
    bm = u / "AppData/Local/Google/Chrome/User Data/Default"
    bm.mkdir(parents=True)
    (bm / "Bookmarks").write_text(json.dumps({"roots": {"bookmark_bar": {"type": "folder", "name": "Bar", "children": [
        {"type": "url", "name": "BBC News", "url": "https://www.bbc.co.uk/news"},
        {"type": "folder", "name": "Shops", "children": [{"type": "url", "name": "Shop", "url": "https://shop.example"}]},
        {"type": "url", "name": "bad", "url": "javascript:alert(1)"}]}}}))
    return u


def test_theme(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert theme.load().mode == "light"
    theme.save(theme.Look("dark", "Lagoon"))
    lk = theme.load()
    assert lk.accent_hex == "#00897b" and lk.colours["bg"] == theme.PALETTES["dark"]["bg"]
    assert "#00897b" in theme.stylesheet(lk) and theme.mix("#ffffff", "#000000", 0.5) == "#808080"


def test_wifi_parsing_and_password_on_stdin():
    r = FakeRunner({"wifi list": (0, "no:Home\\: 5G:72:WPA2\nyes:Office:60:WPA2\nno:Home\\: 5G:40:WPA2\nno:Cafe:30:\nno::20:WPA2")})
    nets = system.wifi_networks(r)
    assert [n.ssid for n in nets] == ["Office", "Home: 5G", "Cafe"] and nets[0].active and not nets[2].secure
    ok, _ = system.wifi_connect("Home: 5G", "hunter22", r)
    assert ok and "hunter22" not in " ".join(r.log[-1]) and r.inputs[-1] == "hunter22\n"
    r2 = FakeRunner({"connect": (4, "Error: Secrets were required, but not provided")})
    assert system.wifi_connect("X", "bad", r2) == (False, "The Wi-Fi password wasn't accepted.")
    assert system.wifi_networks(FakeRunner({"wifi list": (10, "no wifi")})) is None


def test_windows_import(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "browser_running", lambda: False)
    root = tmp_path / "win"
    make_windows(root)
    assert system.windows_roots([root, tmp_path / "nothing"]) == [root]
    users = system.windows_users(root)
    assert [u.name for u in users] == ["John"]
    items = {i.name: i for i in system.survey(users[0])}
    assert items["Documents"].files == 1 and items["Chrome bookmarks"].files == 2
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    (home / "Desktop" / "todo.txt").write_text("different")
    res = system.copy_items(list(items.values()), home)
    assert (home / "Documents/Letters/bank.docx").stat().st_size == 3000
    assert not (home / "Documents/desktop.ini").exists()
    assert (home / "Desktop/todo.txt").read_text() == "different"                 # never overwritten
    assert (home / "Desktop/todo (from Windows).txt").read_text() == "milk"
    assert oct((home / "Downloads/setup.exe").stat().st_mode & 0o777) == "0o644"
    assert res["bookmarks"] == 2 and res["errors"] == []
    again = system.copy_items(list(items.values()), home)
    assert again["copied"] == 0 and again["skipped"] >= 4
    data = json.loads((home / ".config/chromium/Default/Bookmarks").read_text())
    folder = data["roots"]["bookmark_bar"]["children"][-1]
    assert folder["name"] == "Imported from Chrome" and [c["url"] for c in folder["children"]] == \
        ["https://www.bbc.co.uk/news", "https://shop.example"]
    assert len(data["roots"]["bookmark_bar"]["children"]) == 1                       # re-import replaces, no duplicates
    assert "bbc.co.uk" in (home / "Documents/Chrome bookmarks from Windows.html").read_text()


def test_partitions():
    out = json.dumps({"blockdevices": [{"path": "/dev/sda", "fstype": None, "size": 500 * 2**30, "children": [
        {"path": "/dev/sda1", "fstype": "vfat", "size": 2**28}, {"path": "/dev/sda3", "fstype": "ntfs", "size": 400 * 2**30,
                                                                "mountpoint": None, "label": "Windows"}]}]})
    r = FakeRunner({"lsblk": (0, out), "udisksctl": (0, "Mounted /dev/sda3 at /media/john/Windows")})
    parts = system.windows_partitions(r)
    assert [p["path"] for p in parts] == ["/dev/sda3"]
    assert str(system.mount_readonly("/dev/sda3", r)) == "/media/john/Windows" and "ro" in r.log[-1]


def test_wizard(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "browser_running", lambda: False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(system, "WALLPAPER_DIRS", [tmp_path / "walls"])
    from PySide6.QtGui import QImage
    (tmp_path / "walls").mkdir()
    img = QImage(os.urandom(300 * 200 * 4), 300, 200, QImage.Format_RGB32)
    img.save(str(tmp_path / "walls" / "dawn.png"))
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])  # noqa: F841
    from future_welcome.app import Welcome
    root = tmp_path / "win"
    make_windows(root)
    r = FakeRunner({"wifi list": (0, "no:Home:80:WPA2"), "connectivity": (0, "full")})
    w = Welcome(r, home=tmp_path / "home", windows_extra=[root])
    w.testing = True
    w.show()
    w.forward()                                 # hello -> look
    assert w.walls.count() == 1
    w.set_mode("dark")
    w.set_accent("Lagoon")
    w.walls.setCurrentRow(0)
    w.forward()                                 # applies look
    assert theme.load().accent == "Lagoon" and theme.load().wallpaper.endswith("dawn.png")
    assert ["plasma-apply-colorscheme", "BreezeDark"] in r.log and any("0,137,123" in c for c in r.log[-6:] for c in [" ".join(c)])
    assert w.nets.count() == 1
    w.nets.setCurrentRow(0)
    w.wifi_pw.setText("secret99")
    assert w.connect_wifi() and r.inputs[-2] == "secret99\n"
    w.forward()                                 # privacy
    w.cb_recent.setChecked(False)
    w.forward()                                 # windows
    assert w.win_users.count() == 1 and w.win_items.count() == 7
    w.win_items.item(5).setCheckState(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Unchecked)  # skip Videos
    w.start_copy(blocking=True)
    assert w.copy_result["copied"] == 4 and w.copy_result["bookmarks"] == 2
    w.forward()                                 # safety
    w.forward()                                 # leaves safety
    assert any(c[:3] == ["pkexec", "systemctl", "enable"] for c in r.log)
    assert ["systemctl", "--user", "enable", "--now", "future-shield-scan.timer"] in r.log
    w.forward()                                 # ready
    assert "4 files" in w.summary.text()
    w.forward()                                 # finish
    assert system.first_run_done()
    assert json.loads((tmp_path / "cfg/future-os/choices.json").read_text())["recent_files"] is False


def test_darken_css_keeps_accents_and_light_text():
    from future_welcome.theme import darken_css
    out = darken_css("QPushButton { background:white; color:#222; border:1px solid #e0e0e0; } "
                     "QLabel { color:white; background:#00897b; font-size:12px; }")
    assert "background:white" not in out and "#00897b" in out and "color:#ffffff" in out
    assert "font-size:12px" in out and "color:#222" not in out


def test_keyboard_extras(tmp_path, monkeypatch):
    """0.6 test findings: tick image, wallpaper Enter, password box closed, skip asks first."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox
    from future_welcome.app import Welcome
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    css = theme.stylesheet(theme.Look(mode="dark"))
    assert "image: url(" in css and list((tmp_path / "cache/future-os").glob("tick-*.svg"))
    # focus rules come after the base rules that would hide them
    assert css.index("QListWidget:focus") > css.index("QListWidget {")
    w = Welcome(FakeRunner({"pkexec": (126, "")}), home=tmp_path / "home")
    w.go(1)
    from PySide6.QtWidgets import QListWidgetItem
    it = QListWidgetItem("x"); it.setData(Qt.UserRole, "/w/a.png"); w.walls.addItem(it)
    w.walls.itemActivated.emit(it)
    assert w.look.wallpaper == "/w/a.png" and w.stack.currentIndex() == 2
    w.go(5)
    w._safety_done([system.CANCELLED])           # what the worker sends when the box is closed
    assert w.stack.currentIndex() == 5 and "closed" in w.safety_msg.text()
    w.forward()                                   # Next again carries on without asking for the password
    assert w.stack.currentIndex() == 6 and system.CANCELLED not in w.safety_done
    asked = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: asked.append(1) or 0)
    finished = []
    monkeypatch.setattr(w, "finish", lambda: finished.append(1))
    w.skip_setup()
    assert asked and not finished                 # "Keep going" (nothing clicked) does not skip
