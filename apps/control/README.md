# Future Control Centre 0.1

Everyday settings for Future OS in one window (`future-control`), plus system snapshots and file backup.

- **Overview**: memory, storage, processor, last backup, snapshots, protection, with shortcuts.
- **Look**: light/dark and accent colour (shared with Future Welcome and all Future apps), wallpaper.
- **Wi-Fi**: networks and joining (NetworkManager). **Display and sound**: volume and mute (PipeWire),
  scale per screen and night light (KDE).
- **Updates**: what's waiting (security ones marked), install with a snapshot before and after, automatic
  security updates on/off.
- **Snapshots** (Btrfs + snapper): make one, delete, or go back to one. Going back makes a snapshot of "now" first,
  so it can be undone too. Only system files change; Home is left alone.
- **Backup**: copies Home to a USB drive or any folder with rsync. Each backup looks like a full copy, but files that
  didn't change are hard links, so daily backups are small. Keeps 7 daily, 4 weekly, 6 monthly. A user timer runs it
  daily or weekly when the drive is plugged in. Restore browses or searches any backup and never overwrites: a file
  that exists comes back as "name (restored).ext".
- **Privacy and security**: firewall switch, Future Shield status, privacy choices.
- **About**: system details and renaming the computer.

Changes that need administrator rights go through `/usr/libexec/future-control-helper` with pkexec. It accepts only
a fixed list of actions with checked arguments (polkit action `org.futureos.control.helper`, admin password, kept for
a few minutes).

## Not yet
- No printers, Bluetooth, users or keyboard pages: "More settings…" opens KDE System Settings for those.
- Snapshots need Future OS installed on Btrfs; the live session can't keep them.
- Backups are not encrypted (use an encrypted USB drive for now).

## Tests
    QT_QPA_PLATFORM=offscreen python3 -m pytest tests     # 6 tests (needs rsync)
