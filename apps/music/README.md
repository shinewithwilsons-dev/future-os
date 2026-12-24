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
- **0.4, the streaming-app layout (`ui.py`):** Your Library on the left (filter chips, folds to pictures, drop songs on a playlist or Liked songs), rounded panels on a near-black window, back/forward history (Alt+Left/Right and mouse buttons), a centred search box that searches as you type with Browse-all genre tiles, Top result and recent searches, Home with quick-pick tiles, shelves of cards with a hover play button and "Your Mix" mixes, playlist/album/artist pages with a big header coloured from the cover and a round play button, song rows with a hover play symbol, heart and playing bars, a Now playing panel (cover, about the artist, lyrics preview, next in queue), a coloured lyrics page, a full-screen player (F11), drag-to-reorder queue, follow artists, toasts instead of a status bar, and the usual streaming-app keyboard shortcuts (Ctrl+/ lists them). Pages scroll as a whole and long names are shortened, so the window never grows past the screen. Our own sunrise orange, icons and names, no other app's branding.
- **0.5, pictures, info and AI playlists (`info.py`, `ai.py`):** artist photos, fan counts, origin, start year, genres and a short Wikipedia biography on artist pages and in the Now playing panel (Deezer, Wikipedia, MusicBrainz, all keyless; cached in the library's `info` table for 30 days, offline answers aren't cached). Covers for your files that have none and square album covers for YouTube songs (Deezer, then iTunes), with the album name in the Album column. "Find pictures and info for all my music now" in ⋯ › Pictures and info. "Make a playlist with AI" (Home, +, Ctrl+Shift+N, a playlist's ⋯ › Add songs with AI, `future-music --playlist "…"`, and Ultron "make me a playlist of …"): asks the best installed Ollama model (qwen3 8b/4b/1.7b/0.6b, honouring Control Centre's offline-AI switch) for JSON, finds each song in your music then on YouTube, and falls back to matching your library and a search when the AI is off.
- **Icons:** every button uses drawn line icons (`icons.py`), not text symbols.

Run the tests with `python3 -m pytest` (they use fakes and need no internet).

The kit hook `1670-future-music` installs the app, adds a weekly timer that updates yt-dlp, and checks at build time that the window and sound engine open. `libmpv2` is in `future-apps.list.chroot`.
