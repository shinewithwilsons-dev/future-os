/* Future Shield for Future Browser: background worker.
   Blocking itself is done by Chromium from the rule files. This worker keeps a 30-day report of what was
   blocked, turns protection off per site or per category, checks finished downloads with Future Shield
   (through the native helper) and shares totals with the Shield app. */
"use strict";

const HOST = "org.futureos.shield.browser";
const CATS = ["ads", "trackers", "social", "protect"];
const RISKY = /\.(exe|msi|bat|cmd|scr|com|pif|vbs|js|jse|wsf|ps1|jar|apk|appimage|deb|rpm|sh|run|dmg|iso|img|lnk|hta|docm|xlsm|pptm)$/i;
const ALLOW_BASE = 900000;        // dynamic "allow this site" rule ids start here
let companies = {};
const ruleDomain = {};            // "ruleset:id" -> the domain that rule blocks

const ready = Promise.all([
  fetch(chrome.runtime.getURL("companies.json")).then(r => r.json()).then(c => { companies = c; }),
  ...CATS.map(c => fetch(chrome.runtime.getURL(`rules/${c}.json`)).then(r => r.json()).then(rules => {
    for (const r of rules) if ((r.condition.requestDomains || []).length === 1) ruleDomain[`${c}:${r.id}`] = r.condition.requestDomains[0];
  })),
]);

function today() { return new Date().toISOString().slice(0, 10); }
function hostOf(url) { try { return new URL(url).hostname.replace(/^www\./, ""); } catch (e) { return ""; } }
function companyFor(host) {
  for (let h = host; h.includes("."); h = h.slice(h.indexOf(".") + 1)) if (companies[h]) return companies[h];
  return ["Unknown", "trackers"];
}
function getState() {
  // Ads are off by default: Future Browser also has uBlock Origin Lite, whose much larger lists block ads
  // better. Shield keeps trackers, social pixels, miners, dangerous sites, downloads and the report.
  return chrome.storage.local.get({ days: {}, who: {}, allow: [], off: ["ads"], downloads: [] });
}

/* ----- counting: Chromium's own record of matched rules (5 minutes of history, ~20 reads per 10 minutes).
   Read once a minute and when a Shield page opens; serialised so nothing is counted twice. ----- */
let syncing = Promise.resolve();
function sync() { syncing = syncing.then(syncNow).catch(() => {}); return syncing; }

async function syncNow() {
  await ready;
  const { last = 0 } = await chrome.storage.session.get("last");
  let info;
  try { info = await chrome.declarativeNetRequest.getMatchedRules({ minTimeStamp: last + 1 }); }
  catch (e) { return; }                                   // over the limit: the next alarm catches up
  const matches = (info.rulesMatchedInfo || []).filter(m => m.timeStamp > last);
  if (!matches.length) return;
  const s = await getState();
  let newest = last;
  for (const { rule, timeStamp } of matches) {
    newest = Math.max(newest, timeStamp);
    if (!CATS.includes(rule.rulesetId)) continue;         // our own allow rules
    const day = new Date(timeStamp).toISOString().slice(0, 10);
    const d = s.days[day] || { ads: 0, trackers: 0, social: 0, protect: 0 };
    d[rule.rulesetId] = (d[rule.rulesetId] || 0) + 1;
    s.days[day] = d;
    const [company] = companyFor(ruleDomain[`${rule.rulesetId}:${rule.ruleId}`] || "");
    s.who[company] = (s.who[company] || 0) + 1;
  }
  const keep = Object.keys(s.days).sort().slice(-30);
  await chrome.storage.local.set({ days: Object.fromEntries(keep.map(k => [k, s.days[k]])), who: s.who });
  await chrome.storage.session.set({ last: newest });
}

async function tabView(tabId, url) {
  const t = { host: hostOf(url), cats: {}, who: {} };
  let info = { rulesMatchedInfo: [] };
  try { info = await chrome.declarativeNetRequest.getMatchedRules({ tabId }); } catch (e) { /* over the limit */ }
  for (const { rule } of info.rulesMatchedInfo || []) {
    if (!CATS.includes(rule.rulesetId)) continue;
    t.cats[rule.rulesetId] = (t.cats[rule.rulesetId] || 0) + 1;
    const [company] = companyFor(ruleDomain[`${rule.rulesetId}:${rule.ruleId}`] || "");
    t.who[company] = (t.who[company] || 0) + 1;
  }
  return t;
}

async function dangerHost(tabId) {
  try {
    const info = await chrome.declarativeNetRequest.getMatchedRules({ tabId });
    const hit = (info.rulesMatchedInfo || []).filter(m => m.rule.rulesetId === "protect").pop();
    return hit ? ruleDomain[`protect:${hit.rule.ruleId}`] || "" : "";
  } catch (e) { return ""; }
}

/* ----- per-site switch: an allowAllRequests rule for that site (and its frames) ----- */
async function allowRules() {
  return (await chrome.declarativeNetRequest.getDynamicRules()).filter(r => r.id >= ALLOW_BASE);
}
async function setSite(host, on) {
  const rules = await allowRules();
  const existing = rules.find(r => (r.condition.requestDomains || [])[0] === host);
  if (on && existing) await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds: [existing.id] });
  if (!on && !existing) {
    const id = Math.max(ALLOW_BASE - 1, ...rules.map(r => r.id)) + 1;
    await chrome.declarativeNetRequest.updateDynamicRules({ addRules: [{
      id, priority: 100, action: { type: "allowAllRequests" },
      condition: { requestDomains: [host], resourceTypes: ["main_frame", "sub_frame"] } }] });
  }
  const s = await getState();
  const allow = new Set(s.allow);
  on ? allow.delete(host) : allow.add(host);
  await chrome.storage.local.set({ allow: [...allow].sort() });
}

/* ----- category switches ----- */
async function setCategory(cat, on) {
  if (!CATS.includes(cat)) return;
  await chrome.declarativeNetRequest.updateEnabledRulesets(on ? { enableRulesetIds: [cat] } : { disableRulesetIds: [cat] });
  const s = await getState();
  const off = new Set(s.off);
  on ? off.delete(cat) : off.add(cat);
  await chrome.storage.local.set({ off: [...off] });
}

/* ----- downloads: ask Future Shield to check each finished download ----- */
function native(msg) {
  return new Promise(resolve => {
    try {
      chrome.runtime.sendNativeMessage(HOST, msg, reply => {
        resolve(chrome.runtime.lastError ? { ok: false, error: chrome.runtime.lastError.message } : (reply || { ok: false }));
      });
    } catch (e) { resolve({ ok: false, error: String(e) }); }
  });
}

async function noteDownload(item, verdict) {
  const s = await getState();
  s.downloads.unshift({ name: item.filename.split(/[\\/]/).pop(), from: hostOf(item.finalUrl || item.url),
                        when: Date.now(), risky: RISKY.test(item.filename), verdict });
  await chrome.storage.local.set({ downloads: s.downloads.slice(0, 50) });
}

chrome.downloads.onChanged.addListener(async delta => {
  if (!delta.state || delta.state.current !== "complete") return;
  const [item] = await chrome.downloads.search({ id: delta.id });
  if (!item || !item.filename) return;
  const r = await native({ type: "scan", path: item.filename });
  const verdict = r.ok ? r.result : "not checked";          // clean | infected | not checked
  await noteDownload(item, verdict);
  const name = item.filename.split(/[\\/]/).pop();
  if (verdict === "infected") {
    chrome.notifications.create({ type: "basic", iconUrl: "icons/shield-128.png", priority: 2,
      title: "Future Shield stopped a dangerous download",
      message: `${name} contains ${r.threat || "malware"}. ` +
               (r.vault ? "It has been moved to the vault and can't run." : "It has been blocked so it can't run.") });
  } else if (RISKY.test(name) && verdict === "clean") {
    chrome.notifications.create({ type: "basic", iconUrl: "icons/shield-128.png",
      title: "Download checked", message: `${name}: no threats found by Future Shield.` });
  }
});

/* ----- share totals with the Future Shield app (once an hour, and when the report opens) ----- */
async function report() {
  const s = await getState();
  const total = c => Object.values(s.days).reduce((a, d) => a + (d[c] || 0), 0);
  const top = Object.entries(s.who).sort((a, b) => b[1] - a[1]).slice(0, 10);
  return native({ type: "stats", updated: new Date().toISOString(),
    blocked: { ads: total("ads"), trackers: total("trackers"), social: total("social"), dangerous: total("protect") },
    today: s.days[today()] || {}, top_companies: top, sites_allowed: s.allow, categories_off: s.off,
    downloads: s.downloads.slice(0, 10) });
}

chrome.alarms.create("sync", { periodInMinutes: 1 });
chrome.alarms.create("report", { periodInMinutes: 60 });
chrome.alarms.onAlarm.addListener(a => {
  if (a.name === "sync") sync();
  if (a.name === "report") sync().then(report);
});

chrome.runtime.onInstalled.addListener(async () => {
  await chrome.declarativeNetRequest.setExtensionActionOptions({ displayActionCountAsBadgeText: true });
  chrome.action.setBadgeBackgroundColor({ color: "#2e7d32" });
  const s = await getState();                 // re-apply switched-off categories after an update
  if (s.off.length) await chrome.declarativeNetRequest.updateEnabledRulesets({ disableRulesetIds: s.off });
});

/* ----- messages from the popup, report page and warning page ----- */
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (async () => {
    await ready;
    if (msg.type === "tab") {
      const t = await tabView(msg.tabId, msg.url);
      await sync();
      const s = await getState();
      reply({ host: t.host, cats: t.cats, who: t.who, allowed: s.allow.includes(t.host), today: s.days[today()] || {}, off: s.off });
    } else if (msg.type === "site") { await setSite(msg.host, msg.on); reply({ ok: true }); }
    else if (msg.type === "category") { await setCategory(msg.cat, msg.on); reply({ ok: true }); }
    else if (msg.type === "state") { await sync(); reply(await getState()); }
    else if (msg.type === "report") { reply(await report()); }
    else if (msg.type === "danger") { reply({ host: sender.tab ? await dangerHost(sender.tab.id) : "" }); }
    else if (msg.type === "continue") {          // "continue anyway" on the warning page: this browser session only
      const id = Math.floor(Math.random() * 1e6) + 1;
      await chrome.declarativeNetRequest.updateSessionRules({ addRules: [{ id, priority: 200, action: { type: "allow" },
        condition: { requestDomains: [msg.host], resourceTypes: ["main_frame"] } }] });
      reply({ ok: true });
    } else if (msg.type === "reset") {
      await chrome.storage.local.set({ days: {}, who: {}, downloads: [] }); reply({ ok: true });
    } else reply({ ok: false });
  })();
  return true;
});
