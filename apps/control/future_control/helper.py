"""future-control-helper: the only part of Future Control Centre that runs as root (through pkexec).

It accepts a short, fixed list of actions with checked arguments, so the polkit rule can't be used to run
anything else. Installed as /usr/libexec/future-control-helper.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

SNAPPER = ["snapper", "-c", "root"]
APT_ENV = {**os.environ, "DEBIAN_FRONTEND": "noninteractive", "APT_LISTCHANGES_FRONTEND": "none"}
DESC = re.compile(r"^[\w .,:()'+-]{1,80}$")
PKG = re.compile(r"^[a-z0-9][a-z0-9+.-]{1,80}$")
# Kept in step with software.PROTECTED (a test checks): this file runs alone as root, so it can't import it.
PROTECTED = {
    "plasma-desktop", "plasma-workspace", "kwin-wayland", "kwin-x11", "sddm", "systemsettings", "dolphin",
    "konsole", "plasma-discover", "network-manager", "plasma-nm", "pipewire", "wireplumber", "pulseaudio",
    "chromium", "clamav", "clamav-daemon", "ufw", "snapper", "policykit-1", "polkitd", "pkexec", "sudo",
    "apt", "dpkg", "systemd", "grub-efi-amd64", "grub-pc", "linux-image-amd64", "calamares", "kdeconnect",
    "plasma-systemmonitor", "kinfocenter", "kde-cli-tools", "xdg-utils", "flatpak", "wine", "ollama",
}
PROTECTED_PREFIX = ("future-", "plasma-workspace", "kwin", "linux-image-", "systemd")
DRIVERS = {"nvidia": ["nvidia-driver", "firmware-misc-nonfree", "linux-headers-amd64"]}


def protected(package: str) -> bool:
    return package in PROTECTED or package.startswith(PROTECTED_PREFIX)


def essential(package: str) -> bool:
    out = subprocess.run(["dpkg-query", "-W", "-f", "${Priority} ${Essential}", package],
                         capture_output=True, text=True).stdout.split()
    return bool(out) and (out[0] in ("required", "important") or out[-1] == "yes")


def with_snapshots(label: str, cmd: list[str]) -> int:
    """Run an apt change between a pre and post snapshot, so it can be rolled back."""
    ensure_config()
    pre = subprocess.run(SNAPPER + ["create", "--type", "pre", "--print-number", "--cleanup-algorithm", "number",
                                    "--description", f"Before {label}"[:80]], capture_output=True, text=True)
    code = run(cmd, env=APT_ENV)
    if pre.returncode == 0 and pre.stdout.strip().isdigit():
        run(SNAPPER + ["create", "--type", "post", "--pre-number", pre.stdout.strip(), "--cleanup-algorithm",
                       "number", "--description", f"After {label}"[:80]])
    return code


def remove(package: str) -> int:
    if not PKG.match(package) or protected(package) or essential(package):
        print(f"{package} is part of Future OS and can't be removed here", file=sys.stderr)
        return 2
    sim = subprocess.run(["apt-get", "-s", "remove", package], capture_output=True, text=True, env=APT_ENV)
    gone = re.findall(r"^Remv (\S+)", sim.stdout, re.M)
    risky = [p for p in gone if protected(p) or essential(p)]
    if sim.returncode or not gone or risky:
        print("not removed: it would also remove " + ", ".join(risky) if risky else sim.stdout + sim.stderr,
              file=sys.stderr)
        return 2
    return with_snapshots(f"removing {package}", ["apt-get", "-y", "remove", package])


def install_driver(name: str) -> int:
    pkgs = DRIVERS.get(name)
    if not pkgs:
        return 2
    if run(["apt-get", "update"], env=APT_ENV):
        return 1
    return with_snapshots(f"installing the {name} driver", ["apt-get", "-y", "install", *pkgs])


def run(cmd: list[str], **kw) -> int:
    print("$ " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, **kw).returncode


def snapshot_number(text: str) -> str:
    if not text.isdigit() or int(text) <= 0:
        raise SystemExit(f"not a snapshot number: {text!r}")
    return text


def description(text: str) -> str:
    if not DESC.match(text):
        raise SystemExit("description may use letters, numbers and simple punctuation (up to 80)")
    return text


def ensure_config() -> int:
    """Create the snapper 'root' config once (Future OS installs on Btrfs with an @snapshots subvolume)."""
    if subprocess.run(SNAPPER + ["get-config"], capture_output=True).returncode == 0:
        return 0
    # snapper wants to create /.snapshots itself; if the installer already mounted @snapshots there, step around it
    mounted = subprocess.run(["findmnt", "-n", "/.snapshots"], capture_output=True).returncode == 0
    if mounted:
        run(["umount", "/.snapshots"])
        os.rmdir("/.snapshots")
    code = run(SNAPPER + ["create-config", "/"])
    if mounted and code == 0:
        run(["btrfs", "subvolume", "delete", "/.snapshots"])
        os.makedirs("/.snapshots", exist_ok=True)
        run(["mount", "/.snapshots"])
    if code == 0:
        run(SNAPPER + ["set-config", "TIMELINE_CREATE=no", "NUMBER_LIMIT=2-12", "NUMBER_LIMIT_IMPORTANT=4-8"])
    return code


def main(argv: list[str]) -> int:
    if os.geteuid() != 0:
        print("future-control-helper must run as root (through pkexec)", file=sys.stderr)
        return 1
    if not argv:
        print("usage: future-control-helper ACTION [ARGS]", file=sys.stderr)
        return 2
    action, args = argv[0], argv[1:]
    if action == "snapshot-setup":
        return ensure_config()
    if action == "snapshot-create":
        if ensure_config():
            return 1
        return run(SNAPPER + ["create", "--type", "single", "--cleanup-algorithm", "number",
                              "--userdata", "important=yes", "--description", description(args[0] if args else "Manual")])
    if action == "snapshot-delete":
        return run(SNAPPER + ["delete", snapshot_number(args[0])])
    if action == "snapshot-rollback":
        # put files back as they were in snapshot N; a snapshot of "now" is taken first so this can be undone too
        n = snapshot_number(args[0])
        if run(SNAPPER + ["create", "--type", "single", "--cleanup-algorithm", "number",
                          "--description", f"Before going back to {n}"]):
            return 1
        return run(SNAPPER + ["undochange", f"{n}..0"])
    if action == "update":
        ensure_config()
        pre = subprocess.run(SNAPPER + ["create", "--type", "pre", "--print-number", "--cleanup-algorithm", "number",
                                        "--description", "Before updates"], capture_output=True, text=True)
        code = run(["apt-get", "update"], env=APT_ENV)
        if code == 0:
            code = run(["apt-get", "-y", "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
                        "full-upgrade"], env=APT_ENV)
        if pre.returncode == 0 and pre.stdout.strip().isdigit():
            run(SNAPPER + ["create", "--type", "post", "--pre-number", pre.stdout.strip(), "--cleanup-algorithm",
                           "number", "--description", "After updates"])
        return code
    if action == "auto-updates":
        state = {"on": "enable", "off": "disable"}.get(args[0] if args else "")
        if not state:
            return 2
        return run(["systemctl", state, "--now", "apt-daily.timer", "apt-daily-upgrade.timer"])
    if action == "firewall":
        state = {"on": "enable", "off": "disable"}.get(args[0] if args else "")
        if not state:
            return 2
        return run(["ufw", "--force", state])
    if action == "remove":
        return remove(args[0] if args else "")
    if action == "driver":
        return install_driver(args[0] if args else "")
    if action == "hostname":
        name = args[0] if args else ""
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", name):
            print("use letters, numbers and dashes", file=sys.stderr)
            return 2
        return run(["hostnamectl", "set-hostname", name])
    print(f"unknown action {action!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
