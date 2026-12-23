# Future Archive

The Future OS zip and unzip app. Creates and opens zip, 7z, tar, tar.gz,
tar.bz2 and tar.xz archives, with AES-256 passwords for zip and 7z.

- Blocks "zip-slip" archives that try to write outside the chosen folder
- Scans extracted files with Future Shield (ClamAV) when it is installed
- Drag and drop: drop an archive to open it, drop files to make a new one

## Use
    pip install ".[gui]"
    future-archive create photos.zip ~/Pictures/Holiday -p
    future-archive list photos.zip
    future-archive extract photos.zip -o ~/Desktop -p
    future-archive-gui            # desktop window

## Test
    pip install pytest && pytest
