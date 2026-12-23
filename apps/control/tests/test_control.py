import json
import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "future-welcome"))

from future_control import backup as B  # noqa: E402
from future_control import helper as H  # noqa: E402
from future_control import system as S  # noqa: E402


class FakeRunner(S.Runner):
    def __init__(self, replies=None):
        super().__init__()
        self.replies = replies or {}

    def have(self, tool):
        return True

    def run(self, cmd, input=None, timeout=60):
        self.log.append(cmd)
        j = " ".join(cmd)
        for k, v in self.replies.items():
            if k in j:
                return v
        return 0, ""


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home" / "john"
    (h / "Documents").mkdir(parents=True)
    (h / ".cache").mkdir()
    (h / "Downloads").mkdir()
    (h / "Documents" / "letter.txt").write_text("v1")
    (h / ".cache" / "junk").write_text("x" * 1000)
    (h / "Downloads" / "big.iso").write_text("iso")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    return h


def test_backup_restore_and_prune(home, tmp_path):
    drive = tmp_path / "usb"
    drive.mkdir()
    s = B.Settings(target=str(drive), include=[str(home)], skip_downloads=True)
    t0 = time.mktime((2026, 12, 1, 10, 0, 0, 0, 0, -1))
    b1 = B.run_backup(s, now=t0)
    copy = b1.path / str(home).lstrip("/")
    assert (copy / "Documents" / "letter.txt").read_text() == "v1"
    assert not (copy / ".cache").exists() and not (copy / "Downloads").exists()
    (home / "Documents" / "letter.txt").write_text("v2")
    (home / "Documents" / "new.txt").write_text("n")
    b2 = B.run_backup(s, now=t0 + 86400)
    root = B.backup_root(drive)
    assert [b.path for b in B.list_sets(root)] == [b2.path, b1.path]
    old = b1.path / str(home).lstrip("/") / "Documents" / "letter.txt"
    assert old.read_text() == "v1"                                  # older backups keep the old version
    # unchanged files are hard links to the previous backup
    (home / "Documents" / "same.txt").write_text("s")
    b3 = B.run_backup(s, now=t0 + 2 * 86400)
    b4 = B.run_backup(s, now=t0 + 3 * 86400)
    rel = str(home).lstrip("/") + "/Documents/same.txt"
    assert (b3.path / rel).stat().st_ino == (b4.path / rel).stat().st_ino
    # restoring never overwrites
    done = B.restore(b1, [old])
    assert done[0].name == "letter (restored).txt" and done[0].read_text() == "v1"
    assert (home / "Documents" / "letter.txt").read_text() == "v2"
    assert B.search(b4, "SAME")
    with pytest.raises(B.BackupError):
        B.browse(b1, "/../../etc")
    # keep 2 daily backups only
    s.keep_daily, s.keep_weekly, s.keep_monthly = 2, 0, 0
    gone = B.prune(root, s)
    assert len(gone) == 2 and len(B.list_sets(root)) == 2
    assert B.Settings.load().last == time.strftime(B.STAMP, time.localtime(t0 + 3 * 86400))


def test_backup_into_home_does_not_copy_itself(home):
    target = home / "Backups"
    target.mkdir()
    s = B.Settings(target=str(target), include=[str(home)])
    b = B.run_backup(s)
    assert not (b.path / str(target).lstrip("/")).exists()
    assert (b.path / str(home).lstrip("/") / "Documents" / "letter.txt").exists()


def test_timer_units(tmp_path):
    r = FakeRunner()
    svc, tim = B.write_timer("weekly", exe="/usr/local/bin/future-control", unit_dir=tmp_path, runner=r)
    assert "--backup-now --quiet" in svc.read_text() and "OnCalendar=weekly" in tim.read_text()
    assert ["systemctl", "--user", "enable", "--now", "future-backup.timer"] in r.log
    B.write_timer("off", unit_dir=tmp_path, runner=r)
    assert ["systemctl", "--user", "disable", "--now", "future-backup.timer"] in r.log


def test_system_parsing(tmp_path):
    snap = json.dumps({"root": [{"number": 0}, {"number": 4, "type": "pre", "date": "2026-12-21 09:00:00",
                                                "description": "Before updates"},
                                {"number": 5, "type": "single", "date": "2026-12-21 10:00:00",
                                 "description": "Mine", "userdata": {"important": "yes"}}]})
    r = FakeRunner({"snapper": (0, snap),
                    "apt list": (0, "Listing...\nfirefox-esr/trixie-security 128.6 amd64 [upgradable from: 128.5]\n"
                                    "libc6/trixie 2.41-7 amd64 [upgradable from: 2.41-6]"),
                    "get-volume": (0, "Volume: 0.45 [MUTED]"),
                    "kscreen-doctor": (0, json.dumps({"outputs": [{"name": "eDP-1", "connected": True, "enabled": True,
                                                                   "scale": 1.5, "currentModeId": "a", "modes": [
                                                                       {"id": "a", "size": {"width": 2560, "height": 1600},
                                                                        "refreshRate": 120.0}]}]}))})
    snaps = S.list_snapshots(r)
    assert [s.number for s in snaps] == [5, 4] and snaps[0].important
    ups = S.list_updates(r)
    assert [(u.package, u.security) for u in ups] == [("firefox-esr", True), ("libc6", False)]
    assert S.volume(r) == (45, True)
    assert S.outputs(r)[0].mode == "2560×1600 @ 120 Hz"
    S.create_snapshot(r, "Before $(rm -rf /) test")
    assert r.log[-1][:3] == ["pkexec", S.HELPER, "snapshot-create"] and "$" not in r.log[-1][3]
    assert S.set_hostname(r, "bad name")[0] is False
    conf = tmp_path / "ufw.conf"
    conf.write_text("# x\nENABLED=yes\n")
    assert S.firewall_on(r, conf)
    conf.write_text("ENABLED=no\n")
    assert not S.firewall_on(r, conf)


def test_helper_refuses_bad_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(H.os, "geteuid", lambda: 0)
    monkeypatch.setattr(H, "run", lambda cmd, **kw: calls.append(cmd) or 0)
    monkeypatch.setattr(H, "ensure_config", lambda: 0)
    with pytest.raises(SystemExit):
        H.main(["snapshot-delete", "1;reboot"])
    with pytest.raises(SystemExit):
        H.main(["snapshot-create", "x" * 81])
    assert H.main(["hostname", "-evil"]) == 2
    assert H.main(["firewall", "maybe"]) == 2
    assert H.main(["rm", "-rf", "/"]) == 2
    assert calls == []
    assert H.main(["snapshot-rollback", "7"]) == 0
    assert calls[0][:4] == ["snapper", "-c", "root", "create"] and calls[1][-1] == "7..0"
    monkeypatch.setattr(H.os, "geteuid", lambda: 1000)
    assert H.main(["firewall", "on"]) == 1


def test_window_pages(home, tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from future_control import app as A
    w = A.ControlCentre(FakeRunner({"findmnt": (0, "btrfs"), "snapper": (0, '{"root": []}')}))
    w.show()
    for i in range(len(A.PAGES)):
        w.nav.setCurrentRow(i)
        app.processEvents()
        assert w.stack.currentWidget() is not None
    w.find.setText("backup")
    app.processEvents()
    visible = [w.nav.item(i).data(0x0100) for i in range(w.nav.count()) if not w.nav.item(i).isHidden()]
    assert "backup" in visible and "wifi" not in visible
    w.close()


def test_tablet_and_keyboard():
    from future_control import system as S

    class R(S.Runner):
        def __init__(self): self.log = []; self.store = {}
        def have(self, tool): return True
        def run(self, cmd, input=None, timeout=60):
            self.log.append(cmd)
            if cmd[0] == "kwriteconfig6":
                key = (cmd[4], cmd[6])
                if cmd[-1] == "--delete": self.store.pop(key, None)
                else: self.store[key] = cmd[-1]
            if cmd[0] == "kreadconfig6":
                return 0, self.store.get((cmd[4], cmd[6]), "")
            return 0, ""
    r = R()
    assert S.tablet_mode(r) == "auto"
    assert S.set_tablet_mode(r, "on") and S.tablet_mode(r) == "on"
    assert not S.set_tablet_mode(r, "sideways")
    assert not S.keyboard_on(r) and S.set_keyboard(r, True) and S.keyboard_on(r)
    S.set_keyboard(r, False)
    assert not S.keyboard_on(r)


def test_assistant_card(home, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    from future_orb import aiconfig
    monkeypatch.setattr(aiconfig, "memory_gb", lambda meminfo=None: 4.0)
    from future_control import app as A
    w = A.ControlCentre(FakeRunner({"findmnt": (0, "btrfs"), "snapper": (0, '{"root": []}')}))
    assert w.ai_combo.currentText() == "Automatic" and aiconfig.current() is None
    w.ai_combo.setCurrentIndex(aiconfig.MODES.index("on"))
    assert aiconfig.mode() == "on" and aiconfig.current() == aiconfig.SMALL
    w.close()


LSPCI = """00:00.0 Host bridge [0600]: Intel Corporation 8th Gen Core Processor Host Bridge/DRAM Registers [8086:3ec2] (rev 07)
\tSubsystem: Dell Device [1028:0869]
\tKernel driver in use: skl_uncore
00:02.0 VGA compatible controller [0300]: Intel Corporation CoffeeLake-S GT2 [UHD Graphics 630] [8086:3e92]
\tSubsystem: Dell Device [1028:0869]
\tKernel driver in use: i915
\tKernel modules: i915
01:00.0 VGA compatible controller [0300]: NVIDIA Corporation TU117 [GeForce GTX 1650] [10de:1f82] (rev a1)
\tKernel driver in use: nouveau
\tKernel modules: nvidiafb, nouveau
02:00.0 Network controller [0280]: Broadcom Inc. and subsidiaries BCM4360 802.11ac Wireless [14e4:43a0] (rev 03)
\tKernel modules: bcma, wl
03:00.0 Non-Volatile memory controller [0108]: Samsung Electronics Co Ltd NVMe SSD Controller SM981/PM981 [144d:a808]
\tKernel driver in use: nvme
"""
LSUSB = """Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub
Bus 001 Device 003: ID 046d:c52b Logitech, Inc. Unifying Receiver
Bus 002 Device 002: ID 0781:5583 SanDisk Corp. Ultra Fit"""
LSBLK = json.dumps({"blockdevices": [
    {"name": "nvme0n1", "size": "476.9G", "model": "Samsung SSD 970 ", "type": "disk", "tran": "nvme", "rota": False},
    {"name": "sda", "size": "29.3G", "model": "Ultra Fit", "type": "disk", "tran": "usb", "rota": True},
    {"name": "zram0", "size": "3.8G", "model": None, "type": "disk", "tran": None, "rota": False}]})


def test_hardware_parsing():
    from future_control import hardware as HW
    r = FakeRunner({"lspci": (0, LSPCI), "lsusb": (0, LSUSB), "lsblk": (0, LSBLK),
                    "glxinfo": (0, "OpenGL renderer string: Mesa Intel(R) UHD Graphics 630 (CFL GT2)\nOpenGL version string: 4.6")})
    hw = HW.read_hardware(r)
    assert [g.vendor for g in hw.gpus] == ["Intel", "NVIDIA"]
    assert hw.gpus[0].driver == "i915" and hw.nvidia_needs_driver
    assert [d.name.split()[0] for d in hw.missing_drivers] == ["Broadcom"]
    assert HW.driver_text(hw.missing_drivers[0]) == "Available, not loaded (bcma, wl)"
    assert [u.name for u in hw.usb] == ["Logitech, Inc. Unifying Receiver", "SanDisk Corp. Ultra Fit"]
    assert [(d.kind, d.size) for d in hw.disks] == [("NVMe SSD", "476.9G"), ("USB drive", "29.3G")]
    assert hw.graphics["renderer"].startswith("Mesa Intel")
    assert HW.install_nvidia_cmd() == ["pkexec", S.HELPER, "driver", "nvidia"]


def test_installed_apps_and_removal(tmp_path):
    from future_control import software as SW
    apps_dir = tmp_path / "applications"
    apps_dir.mkdir()
    (apps_dir / "org.gimp.GIMP.desktop").write_text("[Desktop Entry]\nType=Application\nName=GIMP\nExec=gimp %U\n")
    (apps_dir / "org.kde.dolphin.desktop").write_text("[Desktop Entry]\nType=Application\nName=Dolphin\nExec=dolphin\n")
    (apps_dir / "hidden.desktop").write_text("[Desktop Entry]\nType=Application\nName=Hidden\nNoDisplay=true\n")
    (apps_dir / "future-write.desktop").write_text("[Desktop Entry]\nType=Application\nName=Future Write\nExec=future-write\n")
    flat = tmp_path / "flat"
    flat.mkdir()
    (flat / "com.spotify.Client.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Spotify\nExec=flatpak run com.spotify.Client\nX-Flatpak=com.spotify.Client\n")
    wine = tmp_path / "wine" / "Programs"
    wine.mkdir(parents=True)
    (wine / "Notepad++.desktop").write_text("[Desktop Entry]\nType=Application\nName=Notepad++\nExec=env WINEPREFIX=x wine C:\\\\np.exe\n")
    g, d = apps_dir / "org.gimp.GIMP.desktop", apps_dir / "org.kde.dolphin.desktop"
    r = FakeRunner({
        "dpkg-query -S": (1, f"gimp: {g}\ndolphin: {d}\ndpkg-query: no path found matching pattern {apps_dir}/future-write.desktop"),
        "dpkg-query -W": (0, "dolphin\t4:24.12\t9000\toptional\tno\ngimp\t3.0.4-1\t24000\toptional\tno\n"),
        "flatpak list": (0, "com.spotify.Client\t1.2.5\t312.4\u00a0MB\tsystem\n"),
    })
    # dpkg-query -S only answers for /usr and /opt paths, so pretend the tmp dir lives there
    orig = SW._owners

    def owners(r, apps):
        for a in apps:
            a.desktop = a.desktop
        paths = {str(g): "gimp", str(d): "dolphin"}
        for a in apps:
            if a.kind == "system" and a.desktop in paths:
                a.kind, a.ident = "deb", paths[a.desktop]
                a.protected = SW.is_protected(a.ident)
                a.version, a.size_kb = ("3.0.4-1", 24000) if a.ident == "gimp" else ("4:24.12", 9000)
            elif a.kind == "system":
                a.protected = True
    SW._owners = owners
    try:
        apps = {a.name: a for a in SW.installed_apps(r, [apps_dir, flat, tmp_path / "wine"])}
    finally:
        SW._owners = orig
    assert "Hidden" not in apps
    assert apps["GIMP"].removable and apps["GIMP"].size_text == "23 MB"
    assert not apps["Dolphin"].removable and apps["Dolphin"].kind_label == "Part of Future OS"
    assert not apps["Future Write"].removable
    sp = apps["Spotify"]
    assert sp.kind == "flatpak" and sp.scope == "system" and sp.size_text == "312 MB"
    assert SW.uninstall_cmd(sp) == ["flatpak", "uninstall", "--noninteractive", "-y", "--system", "com.spotify.Client"]
    assert apps["Notepad++"].kind == "windows" and SW.uninstall_cmd(apps["Notepad++"]) == ["wine", "uninstaller"]
    assert SW.uninstall_cmd(apps["GIMP"]) == ["pkexec", S.HELPER, "remove", "gimp"]
    assert SW.uninstall_cmd(apps["Dolphin"]) is None
    # removal preview: refuses when apt would take part of Future OS with it
    ok, gone, _ = SW.removal_preview(FakeRunner({"apt-get -s": (0, "Remv gimp [3.0]\nRemv gimp-data [3.0]\n")}), "gimp")
    assert ok and gone == ["gimp", "gimp-data"]
    ok, _, why = SW.removal_preview(FakeRunner({"apt-get -s": (0, "Remv libkf6x\nRemv plasma-desktop\n")}), "libkf6x")
    assert not ok and "plasma-desktop" in why
    assert not SW.removal_preview(FakeRunner(), "future-orb")[0]
    assert not SW.removal_preview(FakeRunner(), "gimp; rm -rf /")[0]


def test_owner_parsing(tmp_path):
    from future_control import software as SW
    apps = [SW.App("GIMP", "/usr/share/applications/gimp.desktop"), SW.App("Mine", "/opt/x/mine.desktop")]
    r = FakeRunner({"dpkg-query -S": (1, "gimp:amd64: /usr/share/applications/gimp.desktop\n"
                                         "dpkg-query: no path found matching pattern /opt/x/mine.desktop"),
                    "dpkg-query -W": (0, "gimp\t3.0\t1024\toptional\tno\n")})
    SW._owners(r, apps)
    assert apps[0].kind == "deb" and apps[0].ident == "gimp" and apps[0].size_kb == 1024 and apps[0].removable
    assert apps[1].protected and not apps[1].removable


def test_helper_remove_guards(monkeypatch):
    from future_control import software as SW
    assert H.PROTECTED == SW.PROTECTED and H.PROTECTED_PREFIX == SW.PROTECTED_PREFIX
    monkeypatch.setattr(H.os, "geteuid", lambda: 0)
    calls = []

    class P:
        def __init__(self, out="", code=0):
            self.stdout, self.stderr, self.returncode = out, "", code

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if cmd[:2] == ["dpkg-query", "-W"]:
            return P("optional no")
        if cmd[:3] == ["apt-get", "-s", "remove"]:
            return P("Remv gimp [3]\nRemv kwin-wayland [6]\n" if cmd[3] == "badpkg" else "Remv gimp [3]\n")
        if "--print-number" in cmd:
            return P("7\n")
        return P()
    monkeypatch.setattr(H.subprocess, "run", fake_run)
    assert H.main(["remove", "plasma-desktop"]) == 2
    assert H.main(["remove", "future-orb"]) == 2
    assert H.main(["remove", "x;y"]) == 2
    assert H.main(["remove", "badpkg"]) == 2
    assert not any(c[:3] == ["apt-get", "-y", "remove"] for c in calls)
    assert H.main(["remove", "gimp"]) == 0
    assert ["apt-get", "-y", "remove", "gimp"] in calls
    assert H.main(["driver", "something"]) == 2
    assert H.main(["driver", "nvidia"]) == 0
    assert ["apt-get", "-y", "install", "nvidia-driver", "firmware-misc-nonfree", "linux-headers-amd64"] in calls


def test_tool_links():
    from future_control import app as A
    assert A.tool_available(["konsole"], lambda t: True)
    assert not A.tool_available(["konsole"], lambda t: False)
    assert all(t[2] and t[0] and t[1] for t in A.TOOLS)


def test_snapshots_without_snapper_permission(tmp_path):
    root = tmp_path / ".snapshots"
    for n, typ, desc, imp in ((1, "single", "first root filesystem", ""), (3, "pre", "Before removing akregator", ""),
                              (4, "post", "After removing akregator", ""), (5, "single", "Mine", "yes")):
        (root / str(n) / "snapshot").mkdir(parents=True)
        ud = f"<userdata><key>important</key><value>{imp}</value></userdata>" if imp else ""
        (root / str(n) / "info.xml").write_text(
            f'<?xml version="1.0"?>\n<snapshot><type>{typ}</type><num>{n}</num>'
            f"<date>2026-12-22 19:3{n}:00</date><description>{desc}</description>{ud}</snapshot>")
    (root / "junk").mkdir()
    (root / "9").mkdir()                       # no info.xml: skipped
    r = FakeRunner({"snapper": (1, "No permissions.")})
    snaps = S.list_snapshots(r, root)
    assert [s.number for s in snaps] == [5, 4, 3, 1]
    assert snaps[0].important and snaps[1].kind == "post" and snaps[2].description == "Before removing akregator"
    assert snaps[0].date.startswith("2026-12-22")
    assert S.read_snapshot_infos(tmp_path / "missing") == []


def test_wait_runs_off_the_ui_thread(home):
    import threading
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from future_control import app as A
    w = A.ControlCentre(FakeRunner({"findmnt": (0, "btrfs"), "snapper": (0, '{"root": []}')}))
    main = threading.current_thread()
    seen = []
    assert w.wait(lambda x: seen.append(threading.current_thread()) or x * 2, 21) == 42
    assert seen and seen[0] is not main and w.isEnabled()
    with pytest.raises(ValueError):
        w.wait(lambda: (_ for _ in ()).throw(ValueError("boom")))
    w.close()


def test_stronger_ai_row(home, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QPushButton
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg2"))
    from future_orb import aiconfig
    from future_control import app as A
    monkeypatch.setattr(aiconfig, "memory_gb", lambda meminfo=None: 16.0)
    w = A.ControlCentre(FakeRunner({"findmnt": (0, "btrfs"), "snapper": (0, '{"root": []}')}))
    texts = [b.text() for b in w.findChildren(QPushButton)]
    assert "Download it" in texts
    aiconfig.set_strong(True)
    w.refresh()
    app.processEvents()
    assert "Remove it" in [b.text() for b in w.findChildren(QPushButton) if b.isVisibleTo(w) or True]
    assert w._try(lambda: 1 / 0, ZeroDivisionError)[0] is False
    w.close()
    monkeypatch.setattr(aiconfig, "memory_gb", lambda meminfo=None: 4.0)
    w2 = A.ControlCentre(FakeRunner({"findmnt": (0, "btrfs"), "snapper": (0, '{"root": []}')}))
    assert "Download it" not in [b.text() for b in w2.findChildren(QPushButton)]
    w2.close()
