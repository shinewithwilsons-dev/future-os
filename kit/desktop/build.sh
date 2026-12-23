#!/usr/bin/env bash
# Build the Future OS live ISO with Debian live-build.
set -euo pipefail
cd "$(dirname "$0")"

if [[ $EUID -ne 0 ]]; then
  echo "Run as root: sudo ./build.sh" >&2; exit 1
fi

if ! command -v lb >/dev/null; then
  apt-get update
  apt-get install -y live-build debootstrap squashfs-tools xorriso \
    isolinux syslinux-common grub-efi-amd64-bin mtools dosfstools
fi

lb clean --purge || true
./auto-config
lb build 2>&1 | tee build.log
ls -lh ./*.iso
