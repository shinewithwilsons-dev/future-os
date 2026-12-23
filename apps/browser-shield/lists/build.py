"""Turn lists/blocklist.txt into the extension's rule files (Chromium declarativeNetRequest) and company map.

python3 lists/build.py   ->   extension/rules/{ads,trackers,social,protect}.json and extension/companies.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXT = HERE.parent / "extension"
RES = ["script", "image", "xmlhttprequest", "sub_frame", "ping", "media", "font", "stylesheet", "websocket", "other"]
DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9-]{1,63}\.)+[a-z]{2,63}$")


def parse(text: str) -> list[tuple[str, str, list[str]]]:
    rows, seen = [], set()
    for n, line in enumerate(text.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 3:
            raise ValueError(f"line {n}: need 'category | company | domains'")
        cat, company, doms = parts[0], parts[1], parts[2].split()
        if cat not in ("ads", "trackers", "social", "miners", "danger"):
            raise ValueError(f"line {n}: unknown category {cat}")
        good = []
        for d in doms:
            d = d.lower()
            if not DOMAIN.match(d):
                raise ValueError(f"line {n}: bad domain {d}")
            if d not in seen:           # first listing wins
                seen.add(d)
                good.append(d)
        if good:
            rows.append((cat, company, good))
    return rows


def build(rows) -> tuple[dict[str, list[dict]], dict[str, list[str]]]:
    files = {"ads": [], "trackers": [], "social": [], "protect": []}
    companies: dict[str, list[str]] = {}
    rid = {"ads": 1, "trackers": 10001, "social": 20001, "protect": 30001}
    for cat, company, doms in rows:
        target = "protect" if cat in ("miners", "danger") else cat
        if len(doms) > 50:          # a big feed: two rules covering every host, to stay inside Chromium's rule limits
            files[target].append({"id": rid[target], "priority": 1, "action": {"type": "block"},
                                  "condition": {"requestDomains": doms, "resourceTypes": RES}})
            files[target].append({"id": rid[target] + 1, "priority": 2,
                                  "action": {"type": "redirect", "redirect": {"extensionPath": "/blocked.html"}},
                                  "condition": {"requestDomains": doms, "resourceTypes": ["main_frame"]}})
            rid[target] += 2
            continue
        for d in doms:
            companies[d] = [company, cat]
            cond = {"requestDomains": [d], "resourceTypes": RES}
            if target != "protect":
                cond["domainType"] = "thirdParty"
            files[target].append({"id": rid[target], "priority": 1, "action": {"type": "block"}, "condition": cond})
            rid[target] += 1
            if cat == "danger":     # whole pages on dangerous hosts go to the warning page
                files[target].append({"id": rid[target], "priority": 2,
                                      "action": {"type": "redirect", "redirect": {"extensionPath": "/blocked.html"}},
                                      "condition": {"requestDomains": [d], "resourceTypes": ["main_frame"]}})
                rid[target] += 1
    return files, companies


def main() -> int:
    rows = parse((HERE / "blocklist.txt").read_text())
    # Optional, made at build time from a maintained feed (one host per line, e.g. URLhaus's host list):
    extra = HERE / "danger-feed.txt"
    if extra.exists():
        hosts = [h.strip().lower() for h in extra.read_text().splitlines()
                 if h.strip() and not h.startswith("#") and DOMAIN.match(h.strip().lower())]
        known = {d for _c, _n, ds in rows for d in ds}
        hosts = sorted(set(hosts) - known)[:100000]
        if hosts:
            rows.append(("danger", "Known malware or scam site", hosts))
    files, companies = build(rows)
    (EXT / "rules").mkdir(parents=True, exist_ok=True)
    for name, rules in files.items():
        (EXT / "rules" / f"{name}.json").write_text(json.dumps(rules, indent=0))
    (EXT / "companies.json").write_text(json.dumps(companies, indent=0, sort_keys=True))
    print({k: len(v) for k, v in files.items()}, len(companies), "domains")
    return 0


if __name__ == "__main__":
    sys.exit(main())
