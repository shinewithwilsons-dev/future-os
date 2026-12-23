# Future Music

A music player for Future OS with no accounts, adverts or API keys.

- **Songs from YouTube:** search, stream and download with [yt-dlp](https://github.com/yt-dlp/yt-dlp), like Spotube. On by default; the Music menu turns it off, since YouTube's terms don't allow it. The stream address of the next song is looked up early, so it starts straight away.
- **Free albums:** live recordings, netlabels and public-domain music from the [Internet Archive](https://archive.org).
- **Podcasts:** found with the keyless iTunes Search directory, played from their public RSS feeds. Shows can be followed.
- **Radio:** live stations from the free [radio-browser.info](https://www.radio-browser.info) directory, by name, genre or country.
- **Lyrics:** time-synced lyrics from [LRCLIB](https://lrclib.net). Click a line to jump to it.
- **Library:** liked songs, playlists, listening history and downloads are kept in `~/.local/share/future-os/music/library.db`. Public playlists can be imported by link.
- **Your files:** MP3, M4A, FLAC, Ogg, Opus and WAV files in `~/Music`, read with Mutagen.
- **Queue:** play next, add to queue, shuffle, and repeat all or one.
- **Song radio and autoplay:** songs like a chosen one, from YouTube's public mix for it. The queue tops itself up when it runs low (can be turned off).
- **Artist and album pages:** songs and albums from YouTube Music search, the Internet Archive and your own files.
- **Sound:** played with libmpv (`engine.py`). A 10-band equaliser with presets, even volume (`dynaudnorm`) and crossfade of up to 12 seconds, using two players that fade into each other. Without libmpv it falls back to Qt Multimedia, without the sound settings.
- **Media keys and desktop controls:** MPRIS on the D-Bus session bus (`mpris.py`, with jeepney), so keyboard keys, headphones, the GNOME sound menu and the lock screen control it.
- **0.3:** smart playlists (`Library.smart`), .m3u open and save, sleep timer with fade-out, stop after this song, a mini player, keep liked songs downloaded within a GB limit, and a local socket (`$XDG_RUNTIME_DIR/future-music.sock`) so the Orb and `future-music --play "…"` / `--command pause|next|now|mini` control the running app. Opening files while it runs reuses the same window.
- **Icons:** every button uses drawn line icons (`icons.py`), not text symbols.

Run the tests with `python3 -m pytest` (they use fakes and need no internet).

The kit hook `1670-future-music` installs the app, adds a weekly timer that updates yt-dlp, and checks at build time that the window and sound engine open. `libmpv2` is in `future-apps.list.chroot`.
