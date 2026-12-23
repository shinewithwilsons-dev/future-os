"""Minimal MCP server (JSON-RPC 2.0 over stdio, one JSON object per line).

Open Ultron starts it from ~/.openjarvis/config.toml:
  [tools.mcp]
  servers = '[{"name": "future-pilot", "command": "future-pilot", "args": ["mcp"]}]'
"""
from __future__ import annotations

import json
import sys
from typing import Any, Callable, Optional, TextIO

from . import __version__
from .backend import PilotError
from .pilot import Pilot

TOOLS = [
    {"name": "pilot_list_apps",
     "description": "List the open desktop apps that Future Pilot can see, with their index numbers.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "pilot_describe",
     "description": "List the buttons, menus, links and text fields showing in one app. "
                    "Use the element ids with pilot_click and pilot_type.",
     "inputSchema": {"type": "object", "properties": {"app": {"type": "integer"}},
                     "required": ["app"]}},
    {"name": "pilot_click",
     "description": "Press a button, menu item, link or similar element. The user must approve it on screen.",
     "inputSchema": {"type": "object",
                     "properties": {"app": {"type": "integer"},
                                    "element": {"type": "string"},
                                    "action": {"type": "string",
                                               "description": "Optional action name; defaults to the first."}},
                     "required": ["app", "element"]}},
    {"name": "pilot_type",
     "description": "Replace the text in an editable field. Never used for passwords. The user must approve it.",
     "inputSchema": {"type": "object",
                     "properties": {"app": {"type": "integer"},
                                    "element": {"type": "string"},
                                    "text": {"type": "string"}},
                     "required": ["app", "element", "text"]}},
]


class _Unavailable:
    def __init__(self, why: str) -> None:
        self.why = why

    def __getattr__(self, _name: str) -> Any:
        def fail(*_a: Any, **_k: Any) -> str:
            raise PilotError(f"Future Pilot is unavailable: {self.why}")
        return fail


def _call(pilot: Pilot, name: str, args: dict[str, Any]) -> str:
    if name == "pilot_list_apps":
        return pilot.list_apps()
    if name == "pilot_describe":
        return pilot.describe(int(args["app"]))
    if name == "pilot_click":
        return pilot.click(int(args["app"]), str(args["element"]), str(args.get("action", "")))
    if name == "pilot_type":
        return pilot.type_text(int(args["app"]), str(args["element"]), str(args["text"]))
    raise PilotError(f"Unknown tool {name}")


def handle(pilot: Pilot, msg: dict[str, Any]) -> Optional[dict[str, Any]]:
    method = msg.get("method")
    mid = msg.get("id")
    if mid is None:          # notification
        return None
    if method == "initialize":
        ver = (msg.get("params") or {}).get("protocolVersion", "2024-11-05")
        result: Any = {"protocolVersion": ver,
                       "capabilities": {"tools": {}},
                       "serverInfo": {"name": "future-pilot", "version": __version__}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        p = msg.get("params") or {}
        try:
            text, err = _call(pilot, p.get("name", ""), p.get("arguments") or {}), False
        except (PilotError, KeyError, ValueError) as exc:
            text, err = f"Error: {exc}", True
        result = {"content": [{"type": "text", "text": text}], "isError": err}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve(pilot_factory: Callable[[], Pilot], stdin: TextIO = sys.stdin,
          stdout: TextIO = sys.stdout) -> None:
    try:
        pilot: Any = pilot_factory()
    except PilotError as exc:          # e.g. no AT-SPI bus; report it per call
        pilot = _Unavailable(str(exc))
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        reply = handle(pilot, msg)
        if reply is not None:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()
