"""future-pilot command line."""
from __future__ import annotations

import argparse
import sys

from . import pilot as P
from .backend import PilotError


def _make() -> P.Pilot:
    from .approve import qt_approver
    from .backend import AtspiBackend
    return P.Pilot(AtspiBackend(), qt_approver)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="future-pilot",
                                 description="Approval-gated screen control for Future OS")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("apps", help="list apps")
    d = sub.add_parser("describe", help="list an app's controls"); d.add_argument("app", type=int)
    c = sub.add_parser("click", help="press a control"); c.add_argument("app", type=int)
    c.add_argument("element"); c.add_argument("--action", default="")
    t = sub.add_parser("type", help="set text in a field"); t.add_argument("app", type=int)
    t.add_argument("element"); t.add_argument("text")
    sub.add_parser("stop", help="stop all Pilot actions now")
    sub.add_parser("resume", help="allow Pilot again")
    sub.add_parser("status", help="show whether Pilot is stopped")
    sub.add_parser("mcp", help="run as an MCP server for Open Ultron")
    a = ap.parse_args(argv)

    if a.cmd == "stop":
        P.stop(); print("Future Pilot stopped."); return 0
    if a.cmd == "resume":
        P.resume(); print("Future Pilot can act again (each action still needs your OK)."); return 0
    if a.cmd == "status":
        print("stopped" if P.is_stopped() else "ready"); return 0
    if a.cmd == "mcp":
        from .mcp_server import serve
        serve(_make); return 0
    try:
        pilot = _make()
        if a.cmd == "apps":
            print(pilot.list_apps())
        elif a.cmd == "describe":
            print(pilot.describe(a.app))
        elif a.cmd == "click":
            print(pilot.click(a.app, a.element, a.action))
        elif a.cmd == "type":
            print(pilot.type_text(a.app, a.element, a.text))
    except PilotError as exc:
        print(f"future-pilot: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
