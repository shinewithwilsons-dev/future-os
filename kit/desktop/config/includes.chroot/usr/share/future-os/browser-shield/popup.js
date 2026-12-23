"use strict";
const $ = id => document.getElementById(id);
const send = m => chrome.runtime.sendMessage(m);

async function load() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !/^https?:/.test(tab.url || "")) {
    $("site").textContent = "Open a website to see what's blocked.";
    $("sw").disabled = true;
    return;
  }
  const st = await send({ type: "tab", tabId: tab.id, url: tab.url });
  $("site").textContent = st.host;
  for (const c of ["ads", "trackers", "social", "protect"]) $("c-" + c).textContent = String(st.cats[c] || 0);
  $("sw").checked = !st.allowed;
  $("sw-note").textContent = st.allowed ? "Off here: this site sees ads and trackers." : "Ads and trackers are blocked here.";
  const who = Object.entries(st.who).sort((a, b) => b[1] - a[1]);
  const ul = $("who");
  if (who.length) {
    ul.replaceChildren(...who.map(([name, n]) => {
      const li = document.createElement("li");
      const a = document.createElement("span"); a.textContent = name;
      const b = document.createElement("span"); b.className = "muted"; b.textContent = `${n} blocked`;
      li.append(a, b); return li;
    }));
  }
  const t = st.today, sum = (t.ads || 0) + (t.trackers || 0) + (t.social || 0) + (t.protect || 0);
  $("today").textContent = `Today Future Shield blocked ${sum} ads, trackers and threats across all sites.`;
  $("sw").onchange = async e => {
    await send({ type: "site", host: st.host, on: e.target.checked });
    chrome.tabs.reload(tab.id);
    load();
  };
}
load();
