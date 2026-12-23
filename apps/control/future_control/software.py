"""Installed programs: list them, and remove the ones that are safe to remove.

Three kinds of program show up in the app menu:
  deb      installed with the system's package manager (apt); removed through future-control-helper
  flatpak  installed from Flathub (Discover); removed with flatpak itself, as the user
  windows  installed into Wine; removed with Wine's own uninstaller
Programs that are part of Future OS itself (the desktop, our own apps, the browser, Shield) are shown but
can't be removed here, so nobody can uninstall their own desktop by accident.
"""
from __future__ import annotations

import os
import re
from configparser import ConfigParser, Error as ConfigError
from dataclasses import dataclass, field
from pathlib import Path

from .system import Runner, helper_cmd

PKG = re.compile(r"^[a-z0-9][a-z0-9+.-]{1,80}$")
FLATPAK_ID = re.compile(r"^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+){2,}$")

# Never removable here: the desktop, login, networking, sound, installer and Future OS's own parts.
PROTECTED = {
    "plasma-desktop", "plasma-workspace", "kwin-wayland", "kwin-x11", "sddm", "systemsettings", "dolphin",
    "konsole", "plasma-discover", "network-manager", "plasma-nm", "pipewire", "wireplumber", "pulseaudio",
    "chromium", "clamav", "clamav-daemon", "ufw", "snapper", "policykit-1", "polkitd", "pkexec", "sudo",
    "apt", "dpkg", "systemd", "grub-efi-amd64", "grub-pc", "linux-image-amd64", "calamares", "kdeconnect",
    "plasma-systemmonitor", "kinfocenter", "kde-cli-tools", "xdg-utils", "flatpak", "wine", "ollama",
}
PROTECTED_PREFIX = ("future-", "plasma-workspace", "kwin", "linux-image-", "systemd")


def app_dirs(home: Path | None = None) -> list[Path]:
    home = home or Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    return [Path("/usr/share/applications"), Path("/usr/local/share/applications"),
            Path("/var/lib/flatpak/exports/share/applications"),
            data / "flatpak/exports/share/applications", data / "applications"]


@dataclass
class App:
    name: str
    desktop: str
    kind: str = "system"          # deb | flatpak | windows | system
    ident: str = ""               # package name, flatpak id, or Wine program key
    version: str = ""
    size_kb: int = 0
    icon: str = ""
    comment: str = ""
    protected: bool = False
    scope: str = ""               # flatpak: "user" or "system"
    paths: list[str] = field(default_factory=list)

    @property
    def kind_label(self) -> str:
        if self.protected:
            return "Part of Future OS"
        return {"deb": "App", "flatpak": "App from Flathub", "windows": "Windows program"}.get(self.kind, "Part of Future OS")

    @property
    def removable(self) -> bool:
        return not self.protected and self.kind in ("deb", "flatpak", "windows")

    @property
    def size_text(self) -> str:
        if not self.size_kb:
            return ""
        mb = self.size_kb / 1024
        return f"{mb / 1024:.1f} GB" if mb >= 1024 else f"{mb:.0f} MB" if mb >= 1 else "under 1 MB"


def read_desktop(path: Path) -> dict | None:
    cp = ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    try:
        cp.read_string(path.read_text(errors="replace"))
        d = dict(cp["Desktop Entry"])
    except (OSError, ConfigError, KeyError, UnicodeError):
        return None
    if d.get("Type", "Application") != "Application" or d.get("NoDisplay") == "true" or d.get("Hidden") == "true":
        return None
    if d.get("OnlyShowIn") and "KDE" not in d["OnlyShowIn"].split(";"):
        return None
    if not d.get("Name"):
        return None
    return d


def is_protected(package: str) -> bool:
    return package in PROTECTED or package.startswith(PROTECTED_PREFIX)


def _apps_from_files(dirs: list[Path]) -> list[App]:
    seen: dict[str, App] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.desktop")):
            entry = read_desktop(p)
            if entry is None:
                continue
            # a user's own copy of a desktop file hides the system one with the same name
            key = p.name if "wine" not in p.parts else str(p)
            app = App(name=entry["Name"], desktop=str(p), icon=entry.get("Icon", ""),
                      comment=entry.get("Comment", ""))
            execline = entry.get("Exec", "")
            if entry.get("X-Flatpak"):
                app.kind, app.ident = "flatpak", entry["X-Flatpak"]
            elif "wine" in p.parts or re.search(r"\b(wine|future-winrun)\b", execline):
                app.kind = "windows"
                app.ident = p.stem
            if key in seen and seen[key].kind != "system":
                continue
            seen[key] = app
    return list(seen.values())


def _owners(r: Runner, apps: list[App]) -> None:
    paths = [a.desktop for a in apps if a.kind == "system" and a.desktop.startswith(("/usr/", "/opt/"))]
    if not paths:
        return
    owner: dict[str, str] = {}
    for i in range(0, len(paths), 200):
        _code, out = r.run(["dpkg-query", "-S", *paths[i:i + 200]], timeout=60)
        for line in out.splitlines():
            m = re.match(r"^([a-z0-9][a-z0-9+.,: -]*?): (/\S.*)$", line)
            if m and not line.startswith(("dpkg-query", "diversion")):
                owner[m.group(2).strip()] = m.group(1).split(",")[0].split(":")[0].strip()
    pkgs = sorted(set(owner.values()))
    info: dict[str, tuple[str, int, bool]] = {}
    if pkgs:
        _code, out = r.run(["dpkg-query", "-W", "-f", "${Package}\\t${Version}\\t${Installed-Size}\\t${Priority}\\t${Essential}\\n",
                            *pkgs], timeout=60)
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) == 5:
                size = int(parts[2]) if parts[2].isdigit() else 0
                core = parts[3] in ("required", "important") or parts[4] == "yes"
                info[parts[0]] = (parts[1], size, core)
    for a in apps:
        pkg = owner.get(a.desktop)
        if not pkg:
            if a.kind == "system":
                a.protected = True        # our own apps under /opt, or made by a hook
            continue
        a.kind, a.ident = "deb", pkg
        version, size, core = info.get(pkg, ("", 0, False))
        a.version, a.size_kb = version, size
        a.protected = core or is_protected(pkg)


def _flatpak_details(r: Runner, apps: list[App]) -> None:
    if not any(a.kind == "flatpak" for a in apps) or not r.have("flatpak"):
        return
    code, out = r.run(["flatpak", "list", "--app", "--columns=application,version,size,installation"], timeout=60)
    rows = {}
    for line in out.splitlines() if code == 0 else []:
        parts = line.split("\t")
        if len(parts) >= 4:
            rows[parts[0]] = parts
    for a in apps:
        if a.kind == "flatpak" and a.ident in rows:
            _id, version, size, scope = rows[a.ident][:4]
            a.version, a.scope = version, scope.strip().lower()
            a.size_kb = _size_kb(size)


def _size_kb(text: str) -> int:
    m = re.match(r"^\s*([\d.,]+)\s*([kMG]?B)", text.replace("\u00a0", " "))
    if not m:
        return 0
    n = float(m.group(1).replace(",", "."))
    return int(n * {"B": 1 / 1024, "kB": 1, "MB": 1024, "GB": 1024 * 1024}[m.group(2)])


def installed_apps(r: Runner, dirs: list[Path] | None = None) -> list[App]:
    apps = _apps_from_files(dirs or app_dirs())
    _owners(r, apps)
    _flatpak_details(r, apps)
    # one row per package: a package with several menu entries (e.g. an office suite) shows once per entry,
    # but they share the uninstall
    return sorted(apps, key=lambda a: (a.protected, a.name.lower()))


# ---------------------------------------------------------------- removal
def removal_preview(r: Runner, package: str) -> tuple[bool, list[str], str]:
    """What apt would remove with this package, without changing anything. (ok, packages, reason)"""
    if not PKG.match(package) or is_protected(package):
        return False, [], "This is part of Future OS and can't be removed here."
    code, out = r.run(["apt-get", "-s", "remove", package], timeout=120)
    gone = re.findall(r"^Remv (\S+)", out, re.M)
    if code != 0 or not gone:
        return False, [], "The package manager couldn't work out what to remove.\n\n" + out[-400:]
    risky = [p for p in gone if is_protected(p)]
    if risky:
        return False, gone, ("Removing this would also remove parts of Future OS (" + ", ".join(risky[:4]) +
                             "), so it isn't allowed here.")
    return True, gone, ""


def uninstall_cmd(app: App) -> list[str] | None:
    """The command that removes this app (run in Control Centre's log window), or None."""
    if not app.removable:
        return None
    if app.kind == "deb" and PKG.match(app.ident):
        return helper_cmd("remove", app.ident)
    if app.kind == "flatpak" and FLATPAK_ID.match(app.ident):
        return ["flatpak", "uninstall", "--noninteractive", "-y",
                "--user" if app.scope == "user" else "--system", app.ident]
    if app.kind == "windows":
        return ["wine", "uninstaller"]      # Wine's own list of installed Windows programs
    return None
