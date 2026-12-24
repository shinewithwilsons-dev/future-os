"""Music commands for Ultron, answered by Future Music without the AI (so they're instant, even on 4 GB).

"play something relaxing", "play my liked songs", "pause", "next song", "what's playing?"…
Future Music listens on a socket in $XDG_RUNTIME_DIR that only this user can open.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess

APP = os.environ.get("FUTURE_ORB_MUSIC", "future-music")

_PLAY = re.compile(r"^(?:please\s+|can you\s+|could you\s+)?(?:play|put on|listen to)\s+(?P<q>.+?)"
                   r"(?:\s+(?:on|in)\s+future music)?[.!?]*$", re.I)
_SIMPLE = [
    (re.compile(r"^(?:please\s+)?(?:pause|stop)(?:\s+(?:the\s+)?(?:music|song|playing))?[.!]*$", re.I), "pause"),
    (re.compile(r"^(?:please\s+)?(?:resume|continue|unpause|play)(?:\s+(?:the\s+)?(?:music|song))?[.!]*$", re.I), "resume"),
    (re.compile(r"^(?:please\s+)?(?:next|skip)(?:\s+(?:this|the))?(?:\s+(?:song|track))?[.!]*$", re.I), "next"),
    (re.compile(r"^(?:please\s+)?(?:previous|go back|last)(?:\s+(?:song|track))?[.!]*$", re.I), "previous"),
    (re.compile(r"^(?:what(?:'s| is)\s+(?:this|that|playing|this song|the song)|what song is (?:this|playing)|"
                r"who(?:'s| is) (?:this|singing))[?.!]*$", re.I), "now"),
    (re.compile(r"^(?:show|open)\s+(?:the\s+)?mini(?:\s|-)?player[.!]*$", re.I), "mini"),
]


def socket_path() -> str:
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/future-music-{os.getuid()}"
    return os.path.join(run, "future-music.sock")


_PLAYLIST = re.compile(r"^(?:please\s+|can you\s+|could you\s+)?(?:make|create|build|put together)\s+(?:me\s+)?"
                       r"(?:a\s+)?(?:new\s+)?playlist\s+(?:of|for|with|called)\s+(?P<q>.+?)[.!?]*$", re.I)


def parse(text: str) -> dict | None:
    """The music request in what was typed, or None if it isn't one."""
    t = " ".join(text.strip().split())
    m = _PLAYLIST.match(t)
    if m:
        return {"cmd": "playlist", "query": m.group("q").strip()}
    for rx, cmd in _SIMPLE:
        if rx.match(t):
            return {"cmd": cmd}
    m = _PLAY.match(t)
    if m:
        q = m.group("q").strip()
        if re.search(r"\b(game|games|video|videos|movie|film|chess|role|part|trick)\b", q, re.I):
            return None                       # "play a game", "play a video": not for Future Music
        q = re.sub(r"^(?:some|me some|me)\s+", "", q, flags=re.I)
        q = re.sub(r",?\s+(?:please|for me|thanks)$", "", q, flags=re.I)
        return {"cmd": "play", "query": q}
    return None


def send(msg: dict, timeout: float = 4.0) -> dict | None:
    """Ask the running Future Music. None if it isn't running."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(socket_path())
            s.sendall((json.dumps(msg) + "\n").encode())
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
    except OSError:
        return None
    try:
        return json.loads(buf.decode() or "{}")
    except ValueError:
        return {}


def handle(text: str) -> str | None:
    """Ultron's answer to a music request, or None to let the AI answer."""
    msg = parse(text)
    if msg is None:
        return None
    reply = send(msg)
    if reply is not None:
        return reply.get("say") or "Done."
    if msg["cmd"] in ("play", "mini", "playlist"):
        if not shutil.which(APP):
            return "Future Music isn't installed on this PC."
        args = [APP, f"--{msg['cmd']}", msg["query"]] if msg["cmd"] != "mini" else [APP, "--mini"]
        if msg["cmd"] == "playlist":
            subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            return f"Opening Future Music to make a playlist of {msg['query']}."
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return f"Opening Future Music to play {msg['query']}." if msg["cmd"] == "play" else "Opening Future Music."
    return "Future Music isn't playing anything right now."
