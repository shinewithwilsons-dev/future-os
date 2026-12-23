"""future-link-ask KEY DEVICE: run one Future Link shortcut and send the answer to the phone."""
from __future__ import annotations

import sys

from .core import Link, Runner, answer


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: future-link-ask brief|clipboard|status|lock DEVICE_ID", file=sys.stderr)
        return 2
    key, dev = args
    r = Runner()
    reply = answer(key, r)
    Link(r).ping(dev, reply)
    print(reply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
