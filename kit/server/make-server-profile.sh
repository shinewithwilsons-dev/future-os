#!/bin/sh
# Make ~/future-os-server, the Future OS Server profile: the master kit (~/future-os-0.5) with no desktop,
# plus the web control panel, SSH, firewall, virus protection and snapshots. Run from this folder.
set -e
SRC="$HOME/future-os-0.5"
DST="$HOME/future-os-server"
HERE="$(cd "$(dirname "$0")" && pwd)"
[ ! -e "$DST" ] || { echo "$DST already exists; move it away first" >&2; exit 1; }
mkdir -p "$DST"
cp -a "$SRC/build.sh" "$SRC/auto-config" "$DST/"
cp -a "$SRC/config" "$DST/config"
cd "$DST/config"

# 1. Packages: no desktop, office, studio, apps, phone link, Calamares or boot animation.
for l in desktop office studio future-apps future-link welcome control boot installer; do
  rm -f "package-lists/$l.list.chroot"
done
sed -i '/^clamtk$/d' package-lists/security.list.chroot
cp "$HERE/files/package-lists/"*.list.chroot package-lists/

# 2. Files in the system: only the server's own (the desktop's apps, browser and login files stay out).
rm -rf includes.chroot
mkdir -p includes.chroot/etc/live
cp "$SRC/config/includes.chroot/etc/live/tools.conf" includes.chroot/etc/live/
cp -a "$HERE/files/includes.chroot/." includes.chroot/
cp "$HERE/files/includes.installer/preseed.cfg" includes.installer/

# 3. Hooks: Debian's own and the server's; none of the desktop ones.
for h in hooks/normal/*; do
  case "$(basename "$h")" in
    *future-*|*open-ultron*|*windows-apps*|*wine-*) rm -f "$h" ;;
  esac
done
cp "$HERE/files/hooks/"*.hook.chroot hooks/normal/
for h in "$HERE/files/hooks/"*.hook.chroot; do chmod 755 "hooks/normal/$(basename "$h")"; done

# 4. Names: boot menus, the ISO and the live system.
find bootloaders -type f \( -name '*.cfg' -o -name '*.cfg.in' -o -name '*.txt' \) \
  -exec sed -i 's/Future OS 0\.6\.[0-9]*/Future OS Server 0.6.3/g' {} +
cd "$DST"
sed -i -e 's/--iso-application "Future OS"/--iso-application "Future OS Server"/' \
  -e 's/--iso-volume "FutureOS"/--iso-volume "FutureOSServer"/' \
  -e 's/--image-name future-os /--image-name future-os-server /' \
  -e 's/quiet splash loglevel=3 hostname=futureos /quiet loglevel=3 hostname=futureos-server /' auto-config

# Checks
grep -q 'image-name future-os-server' auto-config
grep -q 'hostname=futureos-server' auto-config
! ls config/package-lists | grep -q 'desktop\|office\|studio\|installer'
! grep -rq 'Future OS 0\.6' config/bootloaders
ls config/hooks/normal | grep -c . >/dev/null
echo "Server profile ready in $DST:"
ls config/package-lists; ls config/hooks/normal | grep -v '^[0-9]*-\(remove\|create\|update\|truncate\|reproducible\|enable\)'
