Future OS 0.6.4, desktop and Server editions (Server is the 0.6.3 r3 build).

## What's new
- Ultron now runs on Goose with an offline model. On PCs with 8 GB of memory or more it has full access, and Control Centre offers an optional stronger model.
- Control Centre: installed apps with uninstall, hardware and drivers, system tools, and a working Snapshots page.
- uBlock Origin Lite blocks ads; Future Shield's browser extension blocks trackers and dangerous sites.
- New: Future Music. Songs, free albums, live radio, podcasts and lyrics with no account or keys. It has an equaliser, crossfade, song radio, artist pages and media keys.
- Ultron answers on 4 GB PCs: the lighter offline model now replies directly, without Goose's tools.
- System snapshots switch on by themselves after installing.
- Fixes to virus scanning, password prompts, the first AI answer and the screen locking while Ultron works.
- Server edition: Cockpit web panel, live virus scanning and an encrypted install.

## Downloading
GitHub limits each file to 2 GB, so the desktop ISO comes in parts. Download every part, then join them (the Server ISO is a single file):

- Windows (Command Prompt, in the download folder):
  `copy /b future-os-0.6.4-amd64.iso.part1+future-os-0.6.4-amd64.iso.part2+future-os-0.6.4-amd64.iso.part3+future-os-0.6.4-amd64.iso.part4 future-os-0.6.4-amd64.iso`
- Linux or Mac: `cat future-os-0.6.4-amd64.iso.part* > future-os-0.6.4-amd64.iso`

Then check the joined file against the `.sha256` file before writing it to a USB stick
(Windows: `certutil -hashfile future-os-0.6.4-amd64.iso SHA256`).

| File | Size | SHA-256 |
|---|---|---|
| future-os-0.6.4-amd64.iso (joined) | 7,195,668,480 | b50168800924d68eef0d9f61c6ac19d36e1b965acda98e165b907fa35d7a8883 |
| future-os-server-0.6.3-r3-amd64.hybrid.iso | 1,773,174,784 | a265510c1befea34dff815ee64833beef2dbdbf155791ade70f9894b71618ae5 |

## Known issues
- Future Music: after the first song starts, the window can grow taller than a small screen. Double-click the title bar to fit it.
- The artist page's Time column is empty for songs from YouTube Music.

## Needs
64-bit PC, 4 GB of memory (8 GB recommended), 40 GB of disk. See the user manual in `docs/`.
