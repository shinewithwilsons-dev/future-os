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

Run the tests with `python3 -m pytest` (they use fakes and need no internet).

The kit hook `1670-future-music` installs the app, adds a weekly timer that updates yt-dlp, and checks at build time that the window opens.
