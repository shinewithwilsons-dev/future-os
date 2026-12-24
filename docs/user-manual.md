# Future OS User Manual

Version 0.6.1. This manual is for people who use Future OS every day. It covers installing it, the desktop, the built-in apps, staying safe, and getting help.

---

## Contents

1. [What Future OS is](#1-what-future-os-is)
2. [What you need](#2-what-you-need)
3. [Installing Future OS](#3-installing-future-os)
4. [First start: the Welcome wizard](#4-first-start-the-welcome-wizard)
5. [The desktop](#5-the-desktop)
6. [Ultron, your assistant](#6-ultron-your-assistant)
7. [Future Office](#7-future-office)
8. [Future Studio](#8-future-studio)
9. [The internet and email](#9-the-internet-and-email)
10. [Your phone and tablet: Future Link](#10-your-phone-and-tablet-future-link)
11. [Windows programs and games](#11-windows-programs-and-games)
12. [Staying safe: Future Shield](#12-staying-safe-future-shield)
13. [Control Centre](#13-control-centre)
14. [Snapshots and backup](#14-snapshots-and-backup)
15. [Future OS Server](#15-future-os-server)
16. [Keyboard shortcuts](#16-keyboard-shortcuts)
17. [Troubleshooting](#17-troubleshooting)
18. [File types](#18-file-types)
19. [Licences and credits](#19-licences-and-credits)

---

## 1. What Future OS is

Future OS is a complete operating system for PCs and laptops. It is built on Debian 13 with the KDE Plasma desktop, and it comes with its own apps:

| Area | What's included |
|---|---|
| Office | Future Write, Sheets, Slides, Draw, Notes, Calendar and Mail |
| Creative | Future Photo, Vector, Cut, PDF, Layout, Sound, Motion and Design |
| Safety | Future Shield: real-time antivirus, a vault for dangerous files, malware removal, firewall, disk encryption |
| Assistant | Ultron, powered by Goose, with an offline AI that runs on your PC, plus the Future Orb and Future Pilot |
| Everyday | Future Browser, Future Archive (zip and 7z), Control Centre, Backup, Future Link |
| Compatibility | Windows programs through Wine, and games through Steam |

Everything runs on your own PC. Nothing is sent to an online account unless you choose to add one.

---

## 2. What you need

| | Minimum | Recommended |
|---|---|---|
| Processor | 64-bit Intel or AMD, 2 cores | 4 cores or more |
| Memory (RAM) | 4 GB | 6 GB or more for the offline AI, 8 GB for the best experience |
| Disk | 64 GB | 128 GB SSD or larger |
| Graphics | Any that works with Linux | Intel or AMD graphics work best out of the box |
| To install | A USB stick of 8 GB or more | |

**Which devices it runs on**
- **PCs and laptops:** most 64-bit Intel and AMD machines.
- **Tablets with a detachable keyboard (Surface-style):** supported. See tablet mode in [section 13](#13-control-centre).
- **Intel Macs (2006 to 2020):** usually work. Some models need extra Wi-Fi drivers.
- **Apple-chip Macs (M1 and later):** can't install it directly. An ARM version for running in a virtual machine is planned.
- **Android phones and tablets:** they can't run Future OS, but they can link to it. See [Future Link](#10-your-phone-and-tablet-future-link).

**With less than 6 GB of RAM:** the offline AI is off by default, so the PC stays quick. You can turn on a lighter offline AI in **Control Centre > Overview > Assistant**. Everything else works normally.

---

## 3. Installing Future OS

### Make a USB stick
1. Download the Future OS ISO file, plus its SHA-256 checksum.
2. Write the ISO to a USB stick with a USB-writing tool such as balenaEtcher, Rufus (in "DD image" mode) or GNOME Disks. **This erases the stick.**

### Start from the USB stick
1. Plug in the stick and restart the PC.
2. Open the boot menu while the PC starts. The key is usually F12, F11, F10, Esc or F8, depending on the maker.
3. Choose the USB stick. The Future OS boot menu appears.
4. Choose **Try or install Future OS**. You get a full live desktop, and nothing is changed on your PC yet.

### Install
1. On the live desktop, open **Install Future OS**.
2. Choose your language, time zone and keyboard.
3. Choose how to use the disk:
   - **Erase disk:** the whole disk is used for Future OS.
   - **Install alongside:** keeps Windows, and you choose which system to use at each start.
   - **Manual:** for experts.
4. **Encryption** is turned on by default. Choose a strong passphrase and **write it down somewhere safe.** If you lose it, nobody can recover your files, not even us.
5. Create your user account.
6. Press **Install**. It takes 20 to 40 minutes. Restart when asked, and remove the USB stick.

At every start you'll be asked for the encryption passphrase, then shown the login screen.

---

## 4. First start: the Welcome wizard

The first time you log in, **Welcome to Future OS** opens. It has 8 short steps, and you can go back or skip any of them. You can use only the keyboard:
- Tab moves between items.
- Space ticks or chooses.
- Enter means Next.
- Esc goes back.

The steps are:
1. **Hello**
2. **Look:** light or dark, an accent colour and a wallpaper. Every Future app follows your choice.
3. **Wi-Fi:** choose a network and type its password.
4. **Privacy:** crash reports, location and diagnostics. Each is off unless you turn it on.
5. **From Windows:** if Windows is still on this PC, copy your Desktop, Documents, Pictures, Music, Videos and browser bookmarks across.
6. **Safety:**
   - Automatic security updates and a weekly virus scan, both recommended.
   - Your password is asked for once to switch these on. If you close the password box, Welcome tells you and you can carry on without them.
7. **Assistant:** meet Ultron.
8. **Ready**

To open Welcome again, find it in the app menu.

---

## 5. The desktop

- **App menu (bottom left):** start typing to search apps, files and settings.
- **Taskbar:** shows open windows. Right-click an app to pin it.
- **System tray (bottom right):** Wi-Fi, sound, battery, Future Shield, notifications and the clock.
- **Future Orb:** the round sunrise button at the screen's edge, which opens Ultron. You can drag it anywhere.
- **Workspaces:** press Meta+Tab to see all windows and desktops.

"Meta" is the key with the Windows logo on most keyboards.

---

## 6. Ultron, your assistant

Ultron answers questions, explains errors and can help you use the PC. Its engine is **Goose**, an open-source AI assistant.

- **To ask:** click the Orb or press **Meta+Space**, type a question and press Enter. Esc hides the panel.
- **Offline AI:**
  - A small AI model runs on your PC, so Ultron works with no internet and no account.
  - It loads in the background a few minutes after you log in, or as soon as you ask your first question. Until it's ready, Ultron says "still loading". Try again shortly.
  - It needs 6 GB of memory or more. On smaller PCs it's off by default. To use it anyway, open **Control Centre > Overview > Assistant** and choose **On**. Ultron then uses a lighter model that's quicker but gives shorter answers.
  - Choose **Off** there to never use the offline AI, for example when you use an online AI.
- **What Ultron can do depends on your PC's memory:**

  | Memory | What Ultron can do |
  |---|---|
  | 8 GB or more | Full access: it can run commands and edit files when you ask, and use the screen through Future Pilot |
  | 6 to 8 GB | It can use the screen through Future Pilot, which asks before every click. It can't run commands or change files. |
  | Under 6 GB, with Assistant set to On | Chat only |

  With full access, Ultron acts without asking first. If something goes wrong, you can undo system changes with a snapshot ([section 14](#14-snapshots-and-backup)).
- **Stronger offline AI (8 GB or more):**
  - In **Control Centre > Overview > Assistant**, click **Download it** to get a stronger offline AI. It gives better answers and is better at doing tasks for you.
  - It's a one-time download: about 2.5 GB on 8 GB PCs, and about 5.2 GB on PCs with 12 GB or more.
  - Ultron uses it from your next log-in. **Remove it** goes back to the standard model and frees the space.
- **Smarter answers with an online AI:**
  1. Right-click the Orb and choose **Open Ultron in a terminal**.
  2. Type `exit`.
  3. Run `goose configure` and choose your AI service. Your questions then go to that service.

  From then on Future OS leaves Ultron's settings to you.
- **Longer conversations:** **Open Ultron in a terminal** shows the full conversation, with every step Ultron takes.

### Future Pilot: let Ultron use the screen
Ultron can click and type for you through **Future Pilot**:
- **Every action is shown first.** You press **Allow** or **Stop**.
- It never types into password boxes or terminals.
- **To stop it at any time:** press **Meta+Esc**, choose "Stop Pilot" in the approval box, or open "Stop Future Pilot" from the menu.

---

## 7. Future Office

Open **Future Office** for the hub, or open each app from the menu. Files save in Future OS's own formats, and each app also opens and saves the common office formats.

### Future Write: documents
- A ribbon with Home, Insert, Layout, Review and View tabs.
- Styles, headings, tables, pictures, columns, and headers and footers with page numbers.
- **Spelling:** red underlines. Right-click a word for suggestions.
- **Track changes:** in Review. Accept or reject each change.
- **Mail merge:** in Mailings. Fill letters from a CSV list.
- **Reading and printing:** navigation pane, read mode, print preview, and export to PDF.
- **AutoRecover** saves a copy every few minutes. After a crash you're offered the recovered file.
- **Formats:** saves as .mydoc. Opens and saves .docx and .odt.

### Future Sheets: spreadsheets
- Formulas such as `=SUM(A1:A10)`, `=AVERAGE()`, `=IF()` and `=VLOOKUP()`.
- Charts: bar, line, pie and more.
- Sorting, filters and number formats.
- Saves as .mysheet. Opens and saves .xlsx.

### Future Slides: presentations
- 6 layouts and 6 themes.
- Transitions: Fade, Push and Wipe.
- Press **F5** to start the show.
- Export to PDF or pictures.
- Saves as .myslides. Opens and saves .pptx.

### Future Draw: diagrams and flyers
- Shapes, arrows, dashed lines and text.
- Align and distribute, with a grid and snapping.
- Export to SVG, PNG or PDF.

### Future Notes: notebooks
- Sections and pages.
- To-do boxes, tags, pictures and search.
- Everything saves by itself.

### Future Calendar
- Day, week, month and agenda views.
- Repeating events.
- Reminders while the app is open.
- UK bank holidays built in.
- Imports and exports .ics files.

### Future Mail
- Works with most email accounts (IMAP and SMTP). Your mail is kept on the PC, so you can read it offline.
- **Safety:**
  - Pictures from senders are blocked until you allow them.
  - Links that pretend to go somewhere else get a warning.
  - Every attachment is virus-scanned before it opens.
- Passwords are kept in the system's password store, not in a file.

---

## 8. Future Studio

Creative apps for pictures, video, sound and design. Each one has its own icon in the menu.

| App | Use it for | Saves as | Also opens or exports |
|---|---|---|---|
| **Future Photo** | Editing photos and pictures | .myphoto | .ora, PNG, JPEG |
| **Future Vector** | Logos, icons, illustrations | SVG | PNG, PDF |
| **Future Cut** | Editing video | .mycut | MP4, WebM |
| **Future PDF** | Reading and changing PDF files | PDF | |
| **Future Layout** | Brochures, magazines, posters, cards | .mylayout | print-ready PDF |
| **Future Sound** | Recording and mixing sound | .mysound | WAV, FLAC |
| **Future Motion** | Animated titles and overlays | .mymotion | MP4, WebM with transparency, GIF |
| **Future Design** | App and website screens, clickable prototypes | .mydesign | PNG, SVG, PDF |

**Future Photo**
- Layers with 12 blend modes, layer masks and adjustment layers.
- Adjustments: Levels, Curves, Exposure and Photo Filter.
- Smart select: pick the subject or quick-select an area.
- Healing brush and remove-object.
- A full history, so you can undo many steps.

**Future Vector**
- Pen, pencil, shapes and text.
- Edit points (nodes) directly.
- Combine shapes: union, subtract and intersect.
- Gradients on fills, text and outlines.

**Future Cut**
- Trim, split, titles, fades, and music tracks.
- Export when you're done.

**Future PDF**
- Highlight and add notes.
- Sign, fill in forms, and edit existing text.
- **Redact:** removes the text for real, not just hides it under a box.
- Combine, split and rearrange pages.
- Add or remove passwords, compress, read scanned pages (OCR), and print.

**Future Layout**
- Templates and linked text frames.
- Styles, and master pages with page numbers.
- Export a print PDF with bleed and crop marks.

**Future Sound**
- Multitrack recording.
- Cut, fade and normalise.
- Noise reduction and effects.

**Future Motion**
- Keyframes with easing.
- Ready-made in and out animations.
- Templates for lower thirds and logo reveals.

**Future Design**
- Screens for phone, tablet and desktop.
- Reusable components with per-copy text.
- Link screens, then press **Preview** to click through your prototype.

### Future Music

Future Music plays music from the internet, free albums, live radio, podcasts and your own music files. It needs no account, has no adverts and uses no API keys. It is laid out like the big streaming apps: **Your Library** on the left, what you're looking at in the middle, **Now playing** on the right, and the player along the bottom.

- **Search:** click the search box at the top (or press Ctrl+L) and start typing. Results appear as you type: the **Top result**, the best four **Songs**, then **All results**. With the box empty, **Browse all** shows coloured tiles for genres, moods, Podcasts and Radio, and your **Recent searches**.
- **Home:** quick picks at the top (Liked songs, your playlists, your mixes and recent songs), then **Recently played**, **Your top songs**, **Made for you** mixes, **Your favourite artists** and **Your shows**. Point at any picture and press the round play button to play it straight away. The chips at the top switch between All, Music, Podcasts and Radio.
- **Your Library:** Liked songs, your playlists, the Made for you playlists, artists and shows you follow, Downloads and Your files. The chips filter it (Playlists, Artists, Shows, This PC). Click **Your Library** to fold it into a thin strip of pictures, and again to open it (Alt+Shift+L). It folds by itself on small windows.
- **Playlist, album and artist pages:** a big header takes its colour from the cover. The round orange button plays it (or pauses it if it's already playing), next to shuffle, download and **⋯** for more. Point at a song to see a play symbol by its number, and a heart to like it. The song that's playing is shown in orange.
- **Drag and drop:** drag songs onto a playlist or onto Liked songs in Your Library to add them. Drag songs up and down in the queue to change the order.
- **Back and forward:** the arrows at the top left (or Alt+Left and Alt+Right, or the back and forward buttons on your mouse) go back through the pages you've opened. The house button goes Home.
- **Now playing panel:** the button at the bottom right (or Alt+Shift+R, or clicking the small cover) opens a panel with a large cover, **About the artist** (Go to artist, Follow), a few lines of the lyrics and the next song. Click the song's title at the bottom left to go back to where it's playing from.
- **Queue:** the queue button (Alt+Shift+Q) shows what's playing and what's next. Right-click any song for **Play next** or **Add to queue**.
- **Lyrics:** the lyrics button (Alt+Shift+J) fills the middle with the lyrics in big type on the song's colour. Synced lyrics follow the song; click a line to jump to it. Lyrics come from LRCLIB.
- **Full screen:** the corner button or F11 shows the cover large, with lyrics and the controls. Esc goes back.
- **Mixes:** **Your Mix 1, 2, …** are made from the artists you play most, with songs like theirs added when songs from YouTube are on.
- **Follow artists and shows:** press **Follow** on an artist's page or a podcast. They appear in Your Library.
- **Liked songs and playlists:** press the heart to like a song or station. Make a playlist with **+** in Your Library; the same button opens an .m3u file or imports a link to a public playlist.
- **Make a playlist with AI:** press **Make a playlist with AI** on Home (or **+** in Your Library, or Ctrl+Shift+N) and describe what you want, such as "upbeat songs for a road trip" or "90s rock classics". Choose how many songs, and whether your liked and most played songs should guide it. The built-in offline AI (the same one the Orb uses) suggests the songs, and Future Music finds them in your own music first, then online. What you type stays on your PC; only the song searches go online. If the offline AI is off on this PC, songs are picked from your music and a search instead (turn it on in Control Centre › Overview › Assistant). On a playlist's **⋯** menu, **Add songs with AI** adds more songs like the ones already in it. You can also ask Ultron: "make me a playlist of chilled Sunday songs".
- **Artist pictures, covers and info:** artist pages show the artist's photo, how many fans they have, where they're from, when they started, their genres and a short biography with a link to read more on Wikipedia. The Now playing panel shows the same, and artists you follow get their photo in Your Library. Songs in your files that have no cover get their album cover, and songs from YouTube get the square album cover instead of the video picture. To look everything up at once, open the **⋯** menu, **Pictures and info**, **Find pictures and info for all my music now**. Only the artist, album or song name is sent, to Deezer, Wikipedia, MusicBrainz and iTunes (no account or key), and what's found is kept on your PC. Turn it off in the same menu.
- **Song radio and autoplay:** right-click a song and choose **Start song radio** to hear songs like it. When the queue runs out, Future Music keeps playing similar songs. Turn this off in the **⋯** menu at the top left with **Keep playing similar songs when the queue ends**.
- **Sound:** press the sliders button in the bottom bar. Pick an equaliser preset such as Bass boost, Vocal or Small speakers, or move the ten sliders yourself. **Even volume** stops one song being much louder than the next. **Crossfade** blends the end of a song into the start of the next one (up to 12 seconds). Click the speaker to mute.
- **Made for you playlists:** **Most played**, **Recently added**, **Not played lately** and **Liked this month** make themselves from what you play on this PC.
- **Playlist files:** right-click a playlist in Your Library and choose **Save as a playlist file** to make an .m3u.
- **Sleep timer:** in the **⋯** menu, choose **Sleep timer** and how long. The music fades out and stops. **Stop after this song** (Ctrl+Shift+S) stops at the end of the song that's playing.
- **Mini player:** press the small-window button in the bottom bar, or Ctrl+M. A small player stays on top of your other windows. Its arrows button brings back the full window.
- **Keep liked songs downloaded:** turn it on in the **⋯** menu, and songs you like are saved for offline listening by themselves. **Space for downloads** sets the most space they may use (5 GB to start with).
- **Ask Ultron:** say "play something relaxing", "play my liked songs", "play the last album I downloaded", "next song", "pause" or "what's playing?". Music requests are answered at once, without the AI.
- **Media keys:** the play, pause and skip keys on your keyboard or headphones work, even when Future Music is in the background. The song also shows in the desktop's sound menu and on the lock screen.
- **Offline:** right-click a song and choose **Download for offline**. Songs are saved as .m4a files in Music › Future Music and play without the internet. Please only download music you have the right to keep.
- **Your files:** Future Music finds songs in your Music folder. Use **Choose folders** on the Your files page to add more.
- **Keys:** Space plays or pauses, Ctrl+Right and Ctrl+Left skip, Shift+Right and Shift+Left jump 5 seconds, Ctrl+Up and Ctrl+Down change the volume, Ctrl+S shuffles, Ctrl+R repeats, Alt+Shift+B likes the song, Ctrl+L searches, Ctrl+N makes a playlist and Ctrl+Shift+N makes one with AI. Press Ctrl+/ (or the keyboard button at the top right) to see them all.

Songs from YouTube are found and played with yt-dlp, the same way Spotube does it. YouTube's terms don't allow this, so you can turn it off in the **Music** menu. yt-dlp updates itself once a week, because YouTube changes often. If YouTube songs stop playing, wait for the next update.

GIMP, Krita and darktable are also installed for people who already know them.

---

## 9. The internet and email

- **Future Browser** is fast and secure, and works with Chrome Web Store extensions. Your bookmarks from Windows can be copied by the Welcome wizard.
- **Ad blocking:** **uBlock Origin Lite** is built in and blocks ads.
- **Future Shield in the browser** is also built in:
  - It blocks trackers, social-media tracking and coin miners.
  - It warns you before you open a known dangerous site.
  - It scans your downloads.
  - It shows who tried to track you.
  - Its own ad list is off by default because uBlock Origin Lite already covers ads. You can turn it on in Shield's report page.
  - Click the green shield on the toolbar to see who tried to track you on the current site.
  - The switch in that box turns protection off for just that site, if the site doesn't work properly.
  - **Full report and settings** shows 30 days of totals and the companies blocked most. You can also choose what to block there.
  - Every download is checked by Future Shield when it finishes. Dangerous files go to the vault.
- **Future Archive** opens and creates .zip, .7z and other archives, including password-protected ones. Double-click an archive to open it.
- **Email:** see [Future Mail](#future-mail).

---

## 10. Your phone and tablet: Future Link

Future Link connects Android phones and tablets (and iPhones, with fewer features) to your PC over your home Wi-Fi.

**Set it up once**
1. On the phone or tablet, install the free **KDE Connect** app from Google Play or F-Droid.
2. Connect it to the same Wi-Fi as the PC, and open the app.
3. On the PC, open **Future Link**, choose the device and press **Pair**. Tap **Accept** on the phone.

**What you can do**
- **Send files:** press Send files… to send to the phone, or use Share → KDE Connect on the phone to send to the PC.
- **Send text:** type or paste text into Future Link to send it. Copy-and-paste can also be shared between the two.
- **Ring it:** makes a lost phone ring, even on silent.
- **See phone notifications** on the PC.
- **Ultron shortcuts:**
  - Tick "Ultron shortcuts", then on the phone open the PC in KDE Connect and tap **Run command**.
  - There are four shortcuts:
    - My day
    - Explain what I copied
    - Is my PC OK?
    - Lock my PC
  - The answer appears on the phone as a notification.
  - The phone can only run these four. It can't run anything else on your PC.

Future Link only works on your local network. To stop it, choose the device and press **Forget**.

---

## 11. Windows programs and games

### Windows programs
- **Double-click any .exe or .msi file.** Future Shield scans it first, then it runs.
- Many programs work well, but not all. Programs that need deep system access, such as some anti-cheat tools and drivers, won't run.
- To remove a Windows program, use **Wine uninstaller** in the menu. **Wine settings** changes Windows versions and options.

### Games
- Open **Get Steam** from the menu. Steam needs your password once to install.
- Steam's own installer window then opens. Sign in with your Steam account.
- Steam's Proton runs most Windows games, and GameMode boosts performance while you play.

---

## 12. Staying safe: Future Shield

Future Shield is on from the first start.

- **Real-time protection:** files are checked as they arrive, for example downloads, USB sticks and email attachments. A dangerous file is blocked straight away.
- **Vault:**
  - Dangerous files are moved here, scrambled so they can't run.
  - You can delete them, or restore one if you're sure it's safe.
- **Scans:** Quick scan, Full scan, or right-click a file or folder in the file manager and choose **Scan with Future Shield**.
- **Weekly scan:** runs quietly in the background when it's turned on.
- **Malware removal:** checks for hidden coin miners, programs that start by themselves, and disguised downloads.
- **Definitions** update by themselves every day.
- **Firewall:** blocks connections coming in from outside. Turn it on or off in Control Centre → Security.
- **Disk encryption:** chosen when you install. It protects your files if the PC is lost or stolen.
- **Automatic security updates:** turn them on or off in Control Centre → Updates.

**If Shield warns you:** leave the file in the vault unless you're certain it's safe. When in doubt, delete it.

---

## 13. Control Centre

**Control Centre** holds all everyday settings. You can search it from the top.

| Page | What's there |
|---|---|
| Home | Your PC at a glance: memory, disk, battery, protection, and the offline AI setting (Assistant) |
| Look | Light or dark, accent colour, wallpaper |
| Wi-Fi | Networks and passwords |
| Display and sound | Volume, screens, text size, night light, tablet and touch |
| Apps | Every program on the PC, with **Uninstall** for the ones you added |
| Hardware and drivers | Graphics card, devices, drives and USB, with the driver each one uses |
| Updates | Install updates, turn automatic security updates on or off |
| Snapshots | Save and restore the system's state ([section 14](#14-snapshots-and-backup)) |
| Backup | Copy your files to a USB drive ([section 14](#14-snapshots-and-backup)) |
| Security | Firewall, Future Shield, privacy |
| System tools | Shortcuts to System Monitor, system information, disks, printers, Bluetooth, users and more |
| About | Version, PC name, hardware |

### Apps: view and uninstall programs
- **Apps** lists every program in the app menu with its type, version and size.
  - **App:** installed from Debian.
  - **App from Flathub:** installed from the Flathub store.
  - **Windows program:** installed with Wine.
- Click **Uninstall** to remove one:
  - Your own files and settings are kept.
  - A snapshot is taken first, so you can undo the removal in **Snapshots**.
  - If other parts would go with it, they're listed before you agree.
- Parts of Future OS itself, such as the desktop, the browser and Shield, can't be removed here. Tick **Show parts of Future OS** to see them.
- **Get more apps** opens the app store.

### Hardware and drivers
- **Graphics:** your graphics card and the driver it uses.
  - If you have an NVIDIA card, **Install the NVIDIA driver** adds NVIDIA's own faster driver. Restart afterwards.
  - With Secure Boot on, you may need to turn Secure Boot off for the NVIDIA driver to load.
- **Parts without a driver** are listed in red. Most start working after updates. Some Wi-Fi cards and cameras need a driver from the maker.
- **Devices:** every part inside the PC and its driver.
- **Drives** and **Plugged in (USB)** show your disks and USB devices.

### System tools
One-click links to the PC's own tools:
- System Monitor, to see what's running and end a frozen program
- System information
- Disks and partitions
- Printers, Bluetooth and users
- Network, power, keyboard, mouse and touchpad
- Date and time, default apps and start-up apps
- Terminal and all settings

### Tablet and touch
- **Tablet mode:**
  - **Automatic** (the default) switches to bigger buttons and spacing when you fold or detach the keyboard.
  - You can also choose **Always on** or **Off**.
- **On-screen keyboard:** pops up when you tap a text box and no keyboard is attached.
- **Rotation:** the screen turns with the device when it has a rotation sensor.

---

## 14. Snapshots and backup

### Snapshots: undo changes to the system
- A snapshot saves the state of the system (not your personal files) at a moment in time.
- One is taken automatically before and after every update.
- **To go back:** Control Centre → Snapshots, choose a snapshot, then **Restore**. Restart when asked.
- Use this if an update or a new program causes problems.

### Backup: keep copies of your files
1. Plug in a USB drive. Then open **Backup**, or go to Control Centre → Backup.
2. Choose the drive and how often: every day, every week, or only when you click.
3. Press **Back up now**.

Then:
- After the first backup, only changed files are copied, so it's quick.
- Old backups are thinned out: daily ones for a week, weekly ones for a month, and monthly ones for 6 months.
- **To restore:** choose a backup, then tick the files you want. A restored file never overwrites your current one; it's saved as "name (restored)".

**Snapshots are not backups.** If the disk fails, only a backup on another drive saves your files.

---

## 15. Future OS Server

Future OS Server is a separate edition for servers. It has no desktop and is managed from a web browser.

- **Install:** the same as [section 3](#3-installing-future-os), with a text installer.
- **Manage it:** open `https://SERVER-ADDRESS:9090` in a browser on another computer and log in with a user account on the server. The **Future OS** page shows:
  - **Future Shield:** real-time protection, scanner, definitions, firewall and vault. **Scan now** checks /home, /srv, /var/www and /tmp.
  - **Updates:** automatic security updates and updates waiting. **Install updates** takes a snapshot first.
  - **Snapshots:** the latest snapshots, plus **Take a snapshot**.
  - **This server:** uptime, memory, disk and encryption.
- **Remote login:** SSH on port 22.
- **Firewall:** only SSH (22) and the control panel (9090) are open by default.

Every action that changes the server asks for an administrator password.

---

## 16. Keyboard shortcuts

| Keys | What they do |
|---|---|
| Meta | Open the app menu |
| Meta+Space | Ask Ultron (open the Orb panel) |
| Meta+Esc | Stop Future Pilot immediately |
| Meta+Tab | Overview of windows and desktops |
| Meta+L | Lock the screen |
| Meta+E | File manager |
| Alt+Tab | Switch windows |
| Meta+Left / Right | Snap a window to half the screen |
| Meta+Up | Maximise a window |
| Print Screen | Take a screenshot |
| Ctrl+Alt+T | Terminal |
| Ctrl+S / Ctrl+Z / Ctrl+Y | Save / Undo / Redo in every Future app |
| F5 | Start a slide show (Future Slides) |

---

## 17. Troubleshooting

**Ultron says "still loading" or is slow.**
The offline AI needs a few minutes after login. Wait and ask again. For faster answers, add more RAM or set up an online AI (section 6).

**Ultron says the offline AI is off.**
Your PC has less than 6 GB of memory, or the offline AI was turned off. Open **Control Centre > Overview > Assistant** and choose **On** for the lighter model, or set up an online AI (section 6).

**The PC asks for a passphrase at start-up.**
That's your disk encryption passphrase from installation, not your login password.

**No Wi-Fi.**
Open Control Centre → Wi-Fi. A few Wi-Fi cards, including some in Macs, need an extra driver that isn't included yet; a USB Wi-Fi adapter or a network cable works meanwhile.

**Something broke after an update.**
Go to Control Centre → Snapshots, restore the snapshot from before the update, and restart.

**A Windows program won't start.**
Try **Wine settings** and set the Windows version to Windows 10. Some programs, such as anti-cheat tools and drivers, can't run.

**My phone doesn't appear in Future Link.**
Check that both are on the same Wi-Fi with the KDE Connect app open. Then press **Look again**. Guest and public Wi-Fi networks often block devices from seeing each other.

**Future Shield blocked a file I trust.**
Open Future Shield → Vault, choose the file and press Restore. Only do this if you are sure where the file came from.

**I want to start fresh.**
Back up your files, then reinstall from the USB stick and choose **Erase disk**.

---

## 18. File types

| Extension | App |
|---|---|
| .mydoc | Future Write |
| .mysheet | Future Sheets |
| .myslides | Future Slides |
| .mydraw | Future Draw |
| .mynotes | Future Notes |
| .myphoto | Future Photo |
| .mycut | Future Cut |
| .mylayout | Future Layout |
| .mysound | Future Sound |
| .mymotion | Future Motion |
| .mydesign | Future Design |
| .exe, .msi | Run Windows Program (scanned first) |

These files are ZIP or JSON containers, so your work is never locked in.

---

## 19. Licences and credits

- Future OS is built on free and open-source software, including:
  - Debian
  - KDE Plasma and KDE Connect
  - Qt and PySide6
  - ClamAV
  - Wine
  - FFmpeg
  - Ollama
  - Goose (Apache-2.0), Ultron's engine
  - Cockpit
  - yt-dlp and Mutagen (Future Music)
  - many others
- Each keeps its own licence. You can see them in `/usr/share/doc/` on an installed system.
- Future PDF's advanced editing uses PyMuPDF, which is licensed under the AGPL.
- Future Music's free albums come from the Internet Archive, radio stations from radio-browser.info, and lyrics from LRCLIB. Podcasts are found with the free iTunes directory and played from their own feeds.
- Steam is installed only when you choose **Get Steam**, and is covered by Valve's own terms.
- Future OS is not connected with Microsoft, Apple, Google or Adobe. Names of other products are used only to describe compatibility.
