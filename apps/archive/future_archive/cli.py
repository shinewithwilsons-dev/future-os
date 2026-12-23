"""Command line: future-archive list|extract|create."""
import argparse
import getpass
import sys

from . import __version__
from .core import ArchiveError, create, extract, list_entries


def main(argv=None):
    p = argparse.ArgumentParser(prog="future-archive", description="Future OS zip and unzip tool")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list", help="show what is inside an archive")
    ls.add_argument("archive")
    ex = sub.add_parser("extract", help="unpack an archive")
    ex.add_argument("archive")
    ex.add_argument("-o", "--output", default=".")
    ex.add_argument("-p", "--password", action="store_true", help="ask for a password")
    ex.add_argument("--no-scan", action="store_true", help="skip the Future Shield scan")
    cr = sub.add_parser("create", help="make a new archive")
    cr.add_argument("archive", help="output file, e.g. photos.zip or backup.tar.xz")
    cr.add_argument("sources", nargs="+")
    cr.add_argument("-p", "--password", action="store_true", help="encrypt with AES-256")
    cr.add_argument("-l", "--level", type=int, default=6, choices=range(0, 10))
    a = p.parse_args(argv)
    try:
        pw = getpass.getpass("Password: ") if getattr(a, "password", False) else None
        if a.cmd == "list":
            for e in list_entries(a.archive):
                print(f"{'DIR ' if e.is_dir else '    '}{e.size:>12,}  {e.name}")
        elif a.cmd == "extract":
            print(f"Extracted to {extract(a.archive, a.output, pw, scan=not a.no_scan)}")
        else:
            print(f"Created {create(a.sources, a.archive, password=pw, level=a.level)}")
    except ArchiveError as exc:
        print(f"future-archive: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
