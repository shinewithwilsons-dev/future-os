"""Ultron's engine: Goose, run locally. With the offline model nothing leaves this computer."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid

from . import aiconfig, music

GOOSE = os.environ.get("FUTURE_ORB_GOOSE", "goose")
OLLAMA = os.environ.get("FUTURE_ORB_OLLAMA", "http://127.0.0.1:11434")
LOADING = ("The offline AI is still loading. On a slower PC this can take a few minutes, "
           "and it keeps going in the background. Please ask again in a little while.")
NOT_INSTALLED = "Ultron's AI engine (Goose) isn't installed on this PC."
PERSONA = ("You are Ultron, the assistant built into Future OS, a Linux operating system. Answer briefly and "
           "plainly, in British English. If the user wants you to click or type on screen, use the future-pilot "
           "tools: the user approves every action in a box first.")
LOCKED = " You can't run commands or change files on this PC."
UNLOCKED = (" You may run commands and edit files when the user asks. Never delete or overwrite the user's files, "
            "change passwords, or use sudo without the user saying so in this conversation.")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
THINK = re.compile(r"<think>.*?(</think>|$)", re.S)
# The lighter model answers straight from Ollama, without Goose: Goose's long instructions and tool list take
# many minutes to read on a 4 GB PC with no graphics card (0.6.3 test: no answer after 15 minutes).
DIRECT_PERSONA = ("You are Ultron, the assistant built into Future OS, a Linux operating system. Answer briefly "
                  "and plainly, in British English, in a few sentences. You can't click, type, run commands or "
                  "change files on this PC.")
DIRECT_OPTIONS = {"num_ctx": 2048, "num_predict": 512, "temperature": 0.4}
DIRECT_HISTORY = 6          # earlier messages sent along, so short follow-ups still make sense


class UltronError(Exception):
    pass


def _local_only(url: str) -> str:
    host = urllib.request.urlparse(url).hostname
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise UltronError("Future Orb only talks to an assistant on this computer")
    return url


class UltronClient:
    """Ultron's answers come from Goose (`goose run`), with the offline model through Ollama or an online
    provider the user set up in Goose. Each conversation is one named Goose session, so Goose keeps the history."""

    def __init__(self, timeout: float = 300.0, ollama: str = OLLAMA, goose: str = GOOSE) -> None:
        self.ollama = _local_only(ollama.rstrip("/"))
        self.goose = goose
        self.timeout = timeout
        self.messages: list[dict[str, str]] = []
        self.reset()
        # Bypass any proxy: Ollama is a loopback call.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def healthy(self) -> bool:
        return shutil.which(self.goose) is not None

    # ----- the offline model (Ollama), loaded ahead of the first question -----
    def _get(self, path: str, timeout: float = 3) -> dict:
        with self._opener.open(self.ollama + path, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")

    def installed_models(self) -> list[str]:
        try:
            models = self._get("/api/tags").get("models") or []
        except (urllib.error.URLError, OSError, ValueError):
            return []
        return [str(m.get("name")) for m in models if m.get("name")]

    def local_model(self) -> str | None:
        """The offline model this PC should use (see aiconfig), or None when the offline AI is off."""
        installed = self.installed_models()
        return aiconfig.current(installed) if installed else None

    def model_loaded(self) -> bool:
        try:
            return bool(self._get("/api/ps").get("models"))
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def warm(self, keep_alive: str = "30m", timeout: float = 3600.0) -> bool:
        """Load the offline model with no time limit worth hitting. Ollama gives up a load when the
        caller hangs up, so a short wait (Ultron's own) never finishes on a slow PC; this one does."""
        model = self.local_model()
        if not model:
            return False
        if self.model_loaded():
            return True
        body = json.dumps({"model": model, "keep_alive": keep_alive}).encode()   # no prompt = load only
        req = urllib.request.Request(self.ollama + "/api/generate", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with self._opener.open(req, timeout=timeout) as r:
                r.read()
            return True
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def pull(self, model: str, progress=None, timeout: float = 7200.0) -> bool:
        """Download a model through Ollama. progress(fraction 0..1, status) is called as it goes."""
        body = json.dumps({"model": model, "stream": True}).encode()
        req = urllib.request.Request(self.ollama + "/api/pull", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        ok = False
        try:
            with self._opener.open(req, timeout=timeout) as r:
                for line in r:
                    try:
                        msg = json.loads(line.decode() or "{}")
                    except ValueError:
                        continue
                    if msg.get("error"):
                        raise UltronError(str(msg["error"]))
                    total, done = msg.get("total") or 0, msg.get("completed") or 0
                    if progress:
                        progress(done / total if total else 0.0, str(msg.get("status", "")))
                    ok = ok or msg.get("status") == "success"
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise UltronError(f"The download stopped: {exc}") from exc
        return ok

    def remove_model(self, model: str) -> bool:
        req = urllib.request.Request(self.ollama + "/api/delete", data=json.dumps({"model": model}).encode(),
                                     method="DELETE", headers={"Content-Type": "application/json"})
        try:
            with self._opener.open(req, timeout=60) as r:
                return r.status == 200
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def _loading(self) -> bool:
        return self.local_model() is not None and not self.model_loaded()

    def _offline_off(self) -> bool:
        return bool(self.installed_models()) and self.local_model() is None

    def _command(self, text: str) -> list[str]:
        cmd = [self.goose, "run", "--quiet", "--name", self.conversation_id, "--max-turns", "8",
               "--system", PERSONA + (UNLOCKED if aiconfig.unlocked(aiconfig.current()) else LOCKED), "--text", text]
        if self.messages:
            cmd.insert(2, "--resume")
        return cmd

    def direct(self) -> bool:
        """True when the lighter offline model should answer straight from Ollama (no Goose, no tools)."""
        if not aiconfig.managed_goose():
            return False                 # the user set Goose up themselves (an online AI, say): keep using it
        model = aiconfig.current()
        return model is not None and not aiconfig.capable(model)

    def _ask_direct(self, text: str) -> str:
        model = self.local_model() or aiconfig.current()
        if not model:
            raise UltronError(aiconfig.off_hint())
        msgs = [{"role": "system", "content": DIRECT_PERSONA}] + self.messages[-DIRECT_HISTORY:] + \
               [{"role": "user", "content": text}]
        body = json.dumps({"model": model, "messages": msgs, "stream": True, "think": False,
                           "keep_alive": "30m", "options": DIRECT_OPTIONS}).encode()
        req = urllib.request.Request(self.ollama + "/api/chat", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        parts: list[str] = []
        deadline = time.monotonic() + self.timeout
        try:
            # the read timeout is per chunk: a loading model may be slow to start, then words arrive steadily
            with self._opener.open(req, timeout=min(self.timeout, 600)) as r:
                for line in r:
                    try:
                        msg = json.loads(line.decode() or "{}")
                    except ValueError:
                        continue
                    if msg.get("error"):
                        raise UltronError(f"Ultron had a problem answering. ({msg['error']})")
                    parts.append((msg.get("message") or {}).get("content") or "")
                    if msg.get("done"):
                        break
                    if time.monotonic() > deadline:
                        parts.append(" …")
                        break
        except (TimeoutError, OSError, urllib.error.URLError) as exc:
            if self._loading():
                raise UltronError(LOADING) from exc
            raise UltronError("Ultron took too long to answer. The offline AI is slow on a PC with less than "
                              "6 GB of memory. Try a shorter question or close some apps.") from exc
        reply = THINK.sub("", "".join(parts)).strip()
        if not reply:
            raise UltronError("Ultron had a problem answering. Please try again.")
        self.messages.append({"role": "user", "content": text})
        self.messages.append({"role": "assistant", "content": reply})
        return reply

    def ask(self, text: str) -> str:
        said = music.handle(text)            # "play something relaxing", "pause", "what's playing?"
        if said is not None:
            return said
        if aiconfig.managed_goose() and aiconfig.current() is None:
            raise UltronError(aiconfig.off_hint())       # offline AI off and no online AI set up in Goose
        if self.direct():
            return self._ask_direct(text)
        env = {**os.environ, "OLLAMA_HOST": self.ollama, "NO_COLOR": "1", "GOOSE_CLI_THEME": "ansi",
               "GOOSE_TELEMETRY_OFF": "1"}
        try:
            r = subprocess.run(self._command(text), capture_output=True, text=True, timeout=self.timeout,
                               stdin=subprocess.DEVNULL, env=env)
        except FileNotFoundError as exc:
            raise UltronError(NOT_INSTALLED) from exc
        except subprocess.TimeoutExpired as exc:
            raise UltronError(LOADING if self._loading() else
                              "Ultron took too long to answer. Please try again." if aiconfig.big_enough() else
                              "Ultron took too long to answer. The offline AI is slow on a PC with less than "
                              "6 GB of memory. Try a shorter question, close some apps, or add an online AI "
                              "key (see the user manual, section 6).") from exc
        reply = ANSI.sub("", r.stdout or "").strip()
        if (r.returncode != 0 or not reply) and not self.messages:
            # the failed first run may have left a half-made session under this name: start the next one fresh
            self.conversation_id = f"orb-{uuid.uuid4().hex[:12]}"
        if r.returncode != 0 or not reply:
            if self._loading():
                raise UltronError(LOADING)
            if self._offline_off():
                raise UltronError(aiconfig.off_hint())
            detail = ANSI.sub("", (r.stderr or r.stdout or "").strip())[-200:]
            raise UltronError("Ultron had a problem answering." + (f" ({detail})" if detail else ""))
        self.messages.append({"role": "user", "content": text})
        self.messages.append({"role": "assistant", "content": reply})
        return reply

    def reset(self) -> None:
        self.messages = []
        self.conversation_id = f"orb-{uuid.uuid4().hex[:12]}"
