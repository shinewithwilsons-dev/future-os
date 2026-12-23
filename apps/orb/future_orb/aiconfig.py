"""Which offline AI model this PC should use.

Future OS has two offline models. The bigger one gives better answers but needs a PC with
6 GB of memory or more. Below that, loading it together with the desktop can fill the memory
and freeze the PC, so the offline AI is off unless the user turns on the lighter model.

The choice lives in ~/.config/future-os/ai.json as {"offline": "auto" | "on" | "off"}:
  auto  on with the bigger model at 6 GB or more, off below (the default)
  on    always on: the bigger model at 6 GB or more, the lighter model below
  off   never load an offline model (an online AI key in Ultron still works)

`future-ai model` prints the model to use, or "none", for the Ultron start-up script.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

BIG = os.environ.get("FUTURE_AI_BIG", "qwen3:1.7b")
SMALL = os.environ.get("FUTURE_AI_SMALL", "qwen3:0.6b")
# Optional stronger models, downloaded on request in Control Centre (8 GB PCs get 4B, 12 GB and more 8B).
STRONG_4B = os.environ.get("FUTURE_AI_STRONG_4B", "qwen3:4b")      # about 2.5 GB download
STRONG_8B = os.environ.get("FUTURE_AI_STRONG_8B", "qwen3:8b")      # about 5.2 GB download
STRONG_SIZE = {STRONG_4B: "2.5 GB", STRONG_8B: "5.2 GB"}
MIN_GB = 6.0
UNLOCK_GB = 7.5      # an "8 GB" PC reports about 7.6-7.8 GB: Goose gets its full toolset there (John, 2026-12-23)
MODES = ("auto", "on", "off")
OFF_HINT = ("The offline AI is off on this PC because it has less than 6 GB of memory. "
            "To use a lighter offline AI, open Control Centre, Overview, Assistant, and choose "
            "\"On\". Or set up an online AI (user manual, section 6).")
OFF_BY_USER = ("The offline AI is turned off. To turn it back on, open Control Centre, Overview, "
               "Assistant. Or set up an online AI (user manual, section 6).")


def off_hint() -> str:
    return OFF_BY_USER if mode() == "off" else OFF_HINT


def config_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "future-os" / "ai.json"


def mode() -> str:
    try:
        value = json.loads(config_file().read_text()).get("offline", "auto")
    except (OSError, ValueError, AttributeError):
        return "auto"
    return value if value in MODES else "auto"


def _load() -> dict:
    try:
        data = json.loads(config_file().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def strong_model(gb: float | None = None) -> str | None:
    """The stronger model this PC can run, or None under 8 GB."""
    gb = memory_gb() if gb is None else gb
    return STRONG_8B if gb >= 11.5 else STRONG_4B if gb >= 7.5 else None


def strong_on() -> bool:
    return bool(_load().get("strong"))


def set_strong(on: bool) -> None:
    data = _load()
    data["strong"] = bool(on)
    _save(data)


def set_mode(value: str) -> bool:
    if value not in MODES:
        return False
    path = config_file()
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    data["offline"] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)
    return True


def memory_gb(meminfo: str = "/proc/meminfo") -> float:
    """Installed memory in GB. MemTotal is a little under the real size, so round up a touch."""
    try:
        for line in Path(meminfo).read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) / 1024 / 1024 + 0.3
    except (OSError, ValueError, IndexError):
        pass
    return 0.0


def big_enough(gb: float | None = None) -> bool:
    return (memory_gb() if gb is None else gb) >= MIN_GB


def choose(setting: str, gb: float, installed: list[str] | None = None) -> str | None:
    """The model to load, or None for no offline AI."""
    if setting == "off" or (setting == "auto" and gb < MIN_GB):
        return None
    want = [BIG, SMALL] if gb >= MIN_GB else [SMALL]   # never the big model on a small PC
    strong = strong_model(gb)
    if strong and strong_on():
        want.insert(0, strong)                          # the downloaded stronger model comes first
    if installed is None:
        return want[0]
    names = set(installed) | {n.removesuffix(":latest") for n in installed}
    return next((m for m in want if m in names), None)


def current(installed: list[str] | None = None) -> str | None:
    return choose(mode(), memory_gb(), installed)


def describe(gb: float | None = None, setting: str | None = None) -> str:
    gb = memory_gb() if gb is None else gb
    setting = mode() if setting is None else setting
    model = choose(setting, gb)
    if model is None:
        return (f"Offline AI is off (this PC has about {gb:.0f} GB of memory)." if setting == "auto"
                else "Offline AI is off.")
    if model in (STRONG_4B, STRONG_8B):
        return "Offline AI is on with the stronger model and full access: it can run commands and edit files."
    if unlocked(model, gb):
        return "Offline AI is on with the standard model and full access: it can run commands and edit files."
    return ("Offline AI is on with the standard model." if model == BIG else
            "Offline AI is on with the lighter model: quicker on this PC, shorter answers.")


# ----- Goose, Ultron's engine -----
MARK = "# Managed by Future OS (Control Centre > Assistant). Delete this line to manage this file yourself."


def goose_config_file() -> Path:
    return config_file().parent.parent / "goose" / "config.yaml"


def managed_goose() -> bool:
    """True when Future OS writes Goose's settings (the user hasn't taken them over, e.g. for an online AI)."""
    try:
        return goose_config_file().read_text().startswith(MARK)
    except OSError:
        return True            # not written yet: it will be ours


def capable(model: str | None) -> bool:
    """Models that can use tools: the standard one and the optional stronger ones."""
    return model in (BIG, STRONG_4B, STRONG_8B)


def unlocked(model: str | None, gb: float | None = None) -> bool:
    """8 GB or more with a capable model: Goose may run commands and edit files on its own."""
    return capable(model) and (memory_gb() if gb is None else gb) >= UNLOCK_GB


def goose_config(model: str | None, gb: float | None = None) -> str:
    """Offline model through Ollama.
    - 8 GB or more (standard model): unlocked. Goose's own shell and file tools are on, plus Future Pilot.
    - 6 to 8 GB (standard model): Future Pilot only, which asks before every click; no shell or file tools.
    - lighter model: chat only."""
    tools = capable(model)
    full = unlocked(model, gb)
    return "\n".join([
        MARK,
        "GOOSE_PROVIDER: ollama",
        f"GOOSE_MODEL: {json.dumps(model or SMALL)}",
        f"GOOSE_MODE: {'auto' if tools else 'chat'}",
        "GOOSE_TEMPERATURE: 0.4",
        "GOOSE_TELEMETRY_ENABLED: false",
        "extensions:",
        "  developer:",
        "    bundled: true",
        f"    enabled: {'true' if full else 'false'}",
        "    name: developer",
        "    timeout: 300",
        "    type: builtin",
        "  future-pilot:",
        f"    enabled: {'true' if tools else 'false'}",
        "    name: future-pilot",
        "    display_name: Future Pilot",
        "    description: Click and type on screen; the user approves every action",
        "    type: stdio",
        "    cmd: future-pilot",
        "    args: [mcp]",
        "    timeout: 300",
        "",
    ])


def write_goose_config() -> bool:
    """Run at login. Leaves a config the user took over alone."""
    if not managed_goose():
        return False
    path = goose_config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(goose_config(current()))
    tmp.replace(path)
    return True


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    cmd = args[0] if args else "status"
    if cmd == "model":
        print(current() or "none")
    elif cmd == "status":
        print(f"setting: {mode()}\nmemory: {memory_gb():.1f} GB\nmodel: {current() or 'none'}\n{describe()}")
    elif cmd == "set" and len(args) == 2 and set_mode(args[1]):
        write_goose_config()
        print(describe())
    elif cmd == "goose-config":
        print("written" if write_goose_config() else "left alone: you manage Goose's settings yourself")
    else:
        print("usage: future-ai [status | model | set auto|on|off | goose-config]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
