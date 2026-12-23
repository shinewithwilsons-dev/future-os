# Future OS: Milestone 1 build kit

Builds a bootable Future OS live ISO (Debian 13 base, KDE Plasma desktop,
office, imaging and security apps preinstalled) that you can try in a
virtual machine or from a USB stick.

## What you need
- A Linux machine or VM running Debian 13 or Ubuntu 24.04+ (WSL2 on Windows
  does not work well for this; use a VM such as VirtualBox).
- About 25 GB free disk space and a good connection (downloads ~2-3 GB).

## Build
    sudo ./build.sh

The ISO appears as `future-os-amd64.hybrid.iso`.

## Test
- VM: boot the ISO in VirtualBox, GNOME Boxes or QEMU with 4 GB RAM.
- USB: write it with balenaEtcher or `dd`, then boot from USB.

## What is inside
- Desktop: KDE Plasma (Wayland) with Future OS name and settings
- Future Office: LibreOffice
- Future Studio: GIMP, Krita, darktable
- Future Shield: ClamAV with on-access scanning, UFW firewall, AppArmor
- Flatpak with Flathub for more apps
