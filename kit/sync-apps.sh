#!/bin/sh
# Copy the apps from apps/ into the desktop kit before building.
set -e
here=$(cd "$(dirname "$0")/.." && pwd)
opt="$here/kit/desktop/config/includes.chroot/opt"
for app in archive control link music office orb pilot shield studio welcome; do
    rm -rf "$opt/future-$app"
    cp -a "$here/apps/$app" "$opt/future-$app"
    find "$opt/future-$app" -name __pycache__ -prune -exec rm -rf {} +
done
echo "Apps copied into $opt"
