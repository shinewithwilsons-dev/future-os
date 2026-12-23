"use strict";
const $ = id => document.getElementById(id);
const send = m => chrome.runtime.sendMessage(m);
const li = (a, b, cls) => { const e = document.createElement("li"); const x = document.createElement("span"); x.textContent = a;
  const y = document.createElement("span"); y.className = cls || "muted"; y.textContent = b; e.append(x, y); return e; };

async function load() {
  const s = await send({ type: "state" });
  const days = s.days || {};
  const total = c => Object.values(days).reduce((a, d) => a + (d[c] || 0), 0);
  for (const c of ["ads", "trackers", "social", "protect"]) $("t-" + c).textContent = total(c).toLocaleString();
  // 30 bars, oldest first
  const chart = $("chart"); chart.replaceChildren();
  const keys = [...Array(30)].map((_, i) => new Date(Date.now() - (29 - i) * 864e5).toISOString().slice(0, 10));
  const sums = keys.map(k => { const d = days[k] || {}; return (d.ads || 0) + (d.trackers || 0) + (d.social || 0) + (d.protect || 0); });
  const max = Math.max(1, ...sums);
  keys.forEach((k, i) => { const b = document.createElement("div"); b.className = "bar" + (i === 29 ? " today" : "");
    b.style.height = `${Math.round(sums[i] * 100 / max)}%`; b.title = `${k}: ${sums[i]} blocked`; chart.append(b); });
  const who = Object.entries(s.who || {}).sort((a, b) => b[1] - a[1]).slice(0, 12);
  if (who.length) $("who").replaceChildren(...who.map(([n, c]) => li(n, c.toLocaleString())));
  const dl = s.downloads || [];
  if (dl.length) $("downloads").replaceChildren(...dl.slice(0, 12).map(d => li(d.name,
    d.verdict === "infected" ? "Dangerous: in the vault" : d.verdict === "clean" ? "No threats" : "Not checked",
    d.verdict === "infected" ? "bad" : d.verdict === "clean" ? "ok" : "muted")));
  for (const box of document.querySelectorAll("input[data-cat]")) {
    box.checked = !(s.off || []).includes(box.dataset.cat);
    box.onchange = () => send({ type: "category", cat: box.dataset.cat, on: box.checked });
  }
  const allowed = s.allow || [];
  if (allowed.length) $("allowed").replaceChildren(...allowed.map(h => {
    const e = li(h, ""); const b = document.createElement("button"); b.textContent = "Protect again";
    b.onclick = async () => { await send({ type: "site", host: h, on: true }); load(); };
    e.lastChild.replaceWith(b); return e; }));
  else $("allowed").replaceChildren(li("None.", ""));
  const r = await send({ type: "report" });
  $("shield").textContent = r && r.ok ? "Shared with the Future Shield app." : "The Future Shield app isn't connected, so this report stays in the browser.";
}
$("reset").onclick = async () => { await send({ type: "reset" }); load(); };
load();
