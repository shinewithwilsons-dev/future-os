/* Future OS page for the server's web control panel (Cockpit).
   Reads status with plain system commands; actions that change the server ask Cockpit for admin rights. */
"use strict";

const VAULT = "/var/lib/future-shield/vault";
const LAST_SCAN = "/var/lib/future-shield/last-scan.json";   // written by future-shield-scan-system.timer

/* ---------- parsing (pure, tested in tests/test_cockpit.py) ---------- */
const parse = {
  osRelease(text) {
    const out = {};
    for (const line of (text || "").split("\n")) {
      const m = line.match(/^([A-Z_]+)=(.*)$/);
      if (m) out[m[1]] = m[2].replace(/^"(.*)"$/, "$1");
    }
    return out;
  },
  uptime(text) {
    const s = Math.floor(parseFloat(text) || 0);
    const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
    if (d) return `${d} day${d > 1 ? "s" : ""}, ${h} h`;
    if (h) return `${h} h ${m} min`;
    return `${m} min`;
  },
  memory(text) {
    const kb = k => parseInt(((text || "").match(new RegExp("^" + k + ":\\s+(\\d+)", "m")) || [])[1] || "0", 10);
    const total = kb("MemTotal"), avail = kb("MemAvailable");
    if (!total) return "unknown";
    const used = total - avail;
    return `${(used / 1048576).toFixed(1)} of ${(total / 1048576).toFixed(1)} GB (${Math.round(used * 100 / total)}%)`;
  },
  disk(text) {   // df -B1 --output=size,used /  (header line, then numbers)
    const row = (text || "").trim().split("\n").pop().trim().split(/\s+/).map(Number);
    if (row.length < 2 || !row[0]) return "unknown";
    const gb = n => (n / 1e9).toFixed(0);
    return `${gb(row[1])} of ${gb(row[0])} GB used (${Math.round(row[1] * 100 / row[0])}%)`;
  },
  ufw(text) {
    if (/Status:\s*active/.test(text || "")) return { on: true, label: "On, incoming blocked" };
    return { on: false, label: "Off" };
  },
  defsAge(epochSeconds, nowMs) {
    const t = parseInt(epochSeconds, 10);
    if (!t) return { ok: false, label: "Missing" };
    const days = Math.floor((nowMs / 1000 - t) / 86400);
    if (days <= 0) return { ok: true, label: "Up to date (today)" };
    if (days <= 2) return { ok: true, label: `Up to date (${days} day${days > 1 ? "s" : ""} old)` };
    return { ok: false, label: `Out of date (${days} days old)` };
  },
  snapper(text) {   // snapper --csvout list --columns number,date,description
    const lines = (text || "").trim().split("\n").filter(Boolean);
    if (lines.length && /^number,/.test(lines[0])) lines.shift();
    return lines.map(l => {
      const m = l.match(/^(\d+),([^,]*),(.*)$/);
      return m ? { number: +m[1], date: m[2], description: m[3].replace(/^"(.*)"$/, "$1") } : null;
    }).filter(s => s && s.number !== 0);
  },
  upgradable(text) {
    return (text || "").split("\n").filter(l => /\[upgradable from/.test(l)).length;
  },
  autoUpdates(text) {
    return /APT::Periodic::Unattended-Upgrade\s+"1"/.test(text || "");
  },
  lastScan(text, nowMs) {   // {time, files scanned, threats, moved to vault}; key names vary, so look for each
    let d;
    try { d = JSON.parse(text || ""); } catch (e) { return { ok: false, label: "Never" }; }
    if (!d || typeof d !== "object") return { ok: false, label: "Never" };
    const pick = re => { const k = Object.keys(d).find(k => re.test(k)); return k === undefined ? undefined : d[k]; };
    const when = pick(/^(time|when|finished|date|ended)/i);
    const files = pick(/files/i), threats = pick(/threat|infected|found/i), moved = pick(/moved|vault/i);
    const t = typeof when === "number" ? when * (when < 1e12 ? 1000 : 1) : Date.parse(when);
    if (!t) return { ok: false, label: "Never" };
    const days = Math.floor((nowMs - t) / 86400000);
    const ago = days <= 0 ? "today" : days === 1 ? "yesterday" : `${days} days ago`;
    const n = Array.isArray(threats) ? threats.length : (parseInt(threats, 10) || 0);
    const m = Array.isArray(moved) ? moved.length : (parseInt(moved, 10) || 0);
    let label = `${ago}${files !== undefined ? `, ${files} files` : ""}, ` +
                (n ? `${n} threat${n > 1 ? "s" : ""} found${m ? `, ${m} moved to the vault` : ""}` : "no threats");
    return { ok: days <= 8 && (!n || m >= n), label };
  },
  infected(text) {
    return (text || "").split("\n").filter(l => / FOUND$/.test(l)).map(l => l.replace(/: .* FOUND$/, ""));
  },
  // clamdscan exits 0 = clean, 1 = threats found, 2 = errors (the scan didn't cover everything)
  scanResult(text) {
    const bad = parse.infected(text);
    const m = /exit=(\d+)\s*$/.exec((text || "").trimEnd());
    const code = m ? Number(m[1]) : 2;
    const n = bad.length, what = `${n} infected file${n === 1 ? "" : "s"} found`;
    if (code === 2)
      return { ok: false, label: (n ? `${what}, but ` : "") +
        "the scan didn't finish: some files couldn't be scanned. See the messages above." +
        (n ? " The next scheduled scan moves the threats to the vault." : "") };
    if (n) return { ok: false, label: `${what}. The next scheduled scan moves them to the vault.` };
    return { ok: true, label: "No threats found." };
  },
};

/* ---------- page ---------- */
const $ = id => document.getElementById(id);
function show(id, text, cls) {
  const el = $(id);
  el.textContent = text;
  el.className = cls || "";
}
function run(args, opts) {
  return cockpit.spawn(args, Object.assign({ err: "message" }, opts || {}));
}
function script(sh, opts) {
  return cockpit.script(sh, [], Object.assign({ err: "out" }, opts || {}));
}
const active = unit => run(["systemctl", "is-active", unit]).then(o => o.trim() === "active", () => false);

const problems = new Set();
function problem(key, bad) {
  if (bad) problems.add(key); else problems.delete(key);
  const p = $("overall");
  p.textContent = problems.size ? `${problems.size} thing${problems.size > 1 ? "s" : ""} need attention` : "Protected";
  p.className = "pill " + (problems.size ? "bad" : "ok");
}

function loadSystem() {
  cockpit.file("/etc/os-release").read().then(t => {
    const os = parse.osRelease(t);
    $("version").textContent = os.PRETTY_NAME || "Future OS";
  });
  cockpit.file("/etc/hostname").read().then(t => { if (t) $("host").textContent = t.trim(); });
  cockpit.file("/proc/uptime").read().then(t => show("y-up", parse.uptime(t)));
  cockpit.file("/proc/meminfo").read().then(t => show("y-mem", parse.memory(t)));
  run(["df", "-B1", "--output=size,used", "/"]).then(t => show("y-disk", parse.disk(t)));
  run(["lsblk", "-rno", "TYPE"]).then(t => {
    const crypt = /^crypt$/m.test(t);
    show("y-luks", crypt ? "On" : "Off", crypt ? "ok" : "warn");
  });
}

function loadShield() {
  active("clamav-clamonacc").then(on => { show("s-onaccess", on ? "On" : "Off", on ? "ok" : "bad"); problem("onaccess", !on); });
  active("clamav-daemon").then(on => { show("s-clamd", on ? "Running" : "Stopped", on ? "ok" : "bad"); problem("clamd", !on); });
  script("stat -c %Y /var/lib/clamav/daily.cld /var/lib/clamav/daily.cvd 2>/dev/null | sort -n | tail -1")
    .then(t => { const a = parse.defsAge(t.trim(), Date.now()); show("s-defs", a.label, a.ok ? "ok" : "bad"); problem("defs", !a.ok); });
  run(["ufw", "status"], { superuser: "try" })
    .then(t => { const f = parse.ufw(t); show("s-fw", f.label, f.on ? "ok" : "bad"); problem("fw", !f.on); },
          () => show("s-fw", "Needs admin rights to check", "warn"));
  cockpit.file(LAST_SCAN, { superuser: "try" }).read()
    .then(t => { const l = parse.lastScan(t, Date.now()); show("s-last", l.label, l.ok ? "ok" : "warn"); },
          () => show("s-last", "Never", "warn"));
  script(`ls -1A ${VAULT} 2>/dev/null | wc -l`, { superuser: "try" })
    .then(t => { const n = parseInt(t, 10) || 0; show("s-vault", n ? `${n} (kept safely, can't run)` : "Empty"); });
}

function loadUpdates() {
  cockpit.file("/etc/apt/apt.conf.d/20auto-upgrades").read()
    .then(t => { const on = parse.autoUpdates(t); show("u-auto", on ? "On" : "Off", on ? "ok" : "warn"); problem("auto", !on); });
  run(["apt", "list", "--upgradable"]).then(t => {
    const n = parse.upgradable(t);
    show("u-count", n ? `${n}` : "None, all up to date", n ? "warn" : "ok");
  }, () => show("u-count", "unknown"));
}

function loadSnapshots() {
  run(["snapper", "--csvout", "list", "--columns", "number,date,description"], { superuser: "try" }).then(t => {
    const body = $("snaps");
    body.replaceChildren();
    const snaps = parse.snapper(t).slice(-12).reverse();
    if (!snaps.length) {
      const tr = body.insertRow(), td = tr.insertCell();
      td.colSpan = 3; td.textContent = "No snapshots yet.";
    }
    for (const s of snaps) {
      const tr = body.insertRow();
      for (const v of [s.number, s.date, s.description || "—"]) tr.insertCell().textContent = String(v);
    }
  }, () => { $("snaps").replaceChildren(); const td = $("snaps").insertRow().insertCell(); td.colSpan = 3; td.textContent = "Snapshots need admin rights, or are not set up on this disk."; });
}

function busy(btn, on, text) {
  btn.disabled = on;
  if (text) btn.textContent = text;
}

function scanNow() {
  const b = $("b-scan"), out = $("scan-out");
  busy(b, true, "Scanning…");
  out.hidden = false; out.textContent = "Scanning /home, /srv, /var/www and /tmp…\n";
  const sh = "for d in /home /srv /var/www /tmp; do [ -d \"$d\" ] && set -- \"$@\" \"$d\"; done; " +
             "clamdscan --multiscan --fdpass --infected --no-summary \"$@\"; echo \"exit=$?\"";
  cockpit.script(sh, [], { superuser: "require", err: "out" })
    .stream(d => { out.textContent += d; })
    .then(() => {
      out.textContent += `\n${parse.scanResult(out.textContent).label}\n`;
    })
    .catch(e => { out.textContent += `\nThe scan could not run: ${e.message || e}\n`; })
    .finally(() => busy(b, false, "Scan now"));
}

function takeSnapshot() {
  const b = $("b-snap");
  busy(b, true, "Taking snapshot…");
  run(["snapper", "-c", "root", "create", "--cleanup-algorithm", "number", "--description", "Taken from the control panel"],
      { superuser: "require" })
    .then(() => { $("msg").textContent = "Snapshot taken."; loadSnapshots(); },
          e => { $("msg").textContent = `Could not take a snapshot: ${e.message || e}`; })
    .finally(() => busy(b, false, "Take a snapshot"));
}

function installUpdates() {
  const b = $("b-update"), out = $("upd-out");
  busy(b, true, "Installing…");
  out.hidden = false; out.textContent = "";
  const sh = "set -e; export DEBIAN_FRONTEND=noninteractive; " +
             "pre=$(snapper -c root create -t pre -p -d 'Before updates (control panel)' 2>/dev/null || true); " +
             "apt-get update; apt-get -y -o Dpkg::Options::=--force-confold full-upgrade; " +
             "[ -n \"$pre\" ] && snapper -c root create -t post --pre-number \"$pre\" -d 'After updates (control panel)' || true; " +
             "[ -f /run/reboot-required ] && echo 'RESTART NEEDED: restart the server to finish.' || echo 'Done.'";
  cockpit.script(sh, [], { superuser: "require", err: "out" })
    .stream(d => { out.textContent += d; out.scrollTop = out.scrollHeight; })
    .catch(e => { out.textContent += `\nUpdates stopped: ${e.message || e}\n`; })
    .finally(() => { busy(b, false, "Install updates"); loadUpdates(); loadSnapshots(); });
}

function refresh() { loadSystem(); loadShield(); loadUpdates(); loadSnapshots(); }

if (typeof window !== "undefined") window.FutureOS = { parse };
if (typeof document !== "undefined" && typeof cockpit !== "undefined") {
  document.addEventListener("DOMContentLoaded", () => {
    $("b-scan").addEventListener("click", scanNow);
    $("b-snap").addEventListener("click", takeSnapshot);
    $("b-update").addEventListener("click", installUpdates);
    refresh();
    setInterval(() => { loadShield(); loadSystem(); }, 30000);
  });
}
