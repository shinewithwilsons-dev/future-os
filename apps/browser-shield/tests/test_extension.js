// Loads the extension into Chromium and checks blocking, counting, the per-site switch and the danger page.
// Run: node tests/test_extension.js
const { chromium } = require('playwright');
const http = require('http');
const path = require('path');
const fs = require('fs');
const os = require('os');
const assert = require('assert');
const EXT = path.join(__dirname, '..', 'extension');

const hits = [];
const srv = http.createServer((req, res) => {
  hits.push(req.headers.host + req.url);
  res.setHeader('cache-control', 'no-store');
  if (req.url === '/' || req.url.startsWith('/?')) {
    res.setHeader('content-type', 'text/html');
    return res.end(`<html><body><h1>News</h1>
      <script src="http://www.google-analytics.com/analytics.js"></script>
      <script src="http://securepubads.doubleclick.net/tag.js"></script>
      <script src="http://connect.facebook.net/en_GB/fbevents.js"></script>
      <script src="http://coinhive.com/lib/miner.js"></script>
      <script src="http://cdn.friendly-cdn.org/app.js"></script>
      <img src="http://pixel.quantserve.com/p.gif"></body></html>`);
  }
  res.setHeader('content-type', 'text/javascript'); res.end('// ok');
});

(async () => {
  await new Promise(r => srv.listen(0, '127.0.0.1', r));
  const port = srv.address().port;
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'fs-ext-'));
  const ctx = await chromium.launchPersistentContext(profile, {
    headless: true, channel: 'chromium',
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`,
           `--host-resolver-rules=MAP * 127.0.0.1:${port}`, '--no-proxy-server'],
  });
  let [sw] = ctx.serviceWorkers();
  if (!sw) sw = await ctx.waitForEvent('serviceworker');
  const id = sw.url().split('/')[2];
  assert.strictEqual(id, fs.readFileSync(path.join(__dirname, '..', 'EXTENSION_ID'), 'utf8').trim(), 'fixed extension id');

  // ads are off by default (uBlock Origin Lite handles them in Future Browser); the rest is on
  await new Promise(r => setTimeout(r, 500));
  assert.deepStrictEqual((await sw.evaluate(() => chrome.declarativeNetRequest.getEnabledRulesets())).sort(),
                         ['protect', 'social', 'trackers']);
  await sw.evaluate(() => setCategory('ads', true));

  const page = await ctx.newPage();
  await page.goto('http://news-site.test/');
  await page.waitForTimeout(1500);
  const got = h => hits.some(x => x.startsWith(h));
  assert(got('news-site.test/'), 'page itself loads');
  assert(got('cdn.friendly-cdn.org'), 'unlisted third parties still load');
  for (const h of ['www.google-analytics.com', 'securepubads.doubleclick.net', 'connect.facebook.net', 'coinhive.com', 'pixel.quantserve.com'])
    assert(!got(h), `${h} should be blocked`);

  // what the popup shows for this tab
  const tabId = await sw.evaluate(async () => (await chrome.tabs.query({ url: 'http://news-site.test/*' }))[0].id);
  const ext = await ctx.newPage();
  await ext.goto(`chrome-extension://${id}/report.html`);
  const st = await ext.evaluate(t => chrome.runtime.sendMessage({ type: 'tab', tabId: t, url: 'http://news-site.test/' }), tabId);
  assert.strictEqual(st.host, 'news-site.test');
  assert.deepStrictEqual(Object.keys(st.who).sort(), ['Coin miners', 'Google Ads', 'Google Analytics', 'Meta (Facebook)', 'Quantcast']);
  assert.deepStrictEqual(st.cats, { trackers: 1, ads: 2, social: 1, protect: 1 });
  // the 30-day totals come from the match events
  for (let i = 0; i < 25; i++) {
    const p = await ext.evaluate(async () => (((await chrome.storage.local.get('days')).days || {})[new Date().toISOString().slice(0, 10)] || {}).protect || 0);
    if (p === 1) break;
    await ext.waitForTimeout(200);
  }
  await ext.reload(); await ext.waitForTimeout(500);
  assert.strictEqual(await ext.textContent('#t-protect'), '1');
  await ext.screenshot({ path: process.env.SHOT_REPORT || '/tmp/fs-report.png', fullPage: true });

  // turn protection off for the site: trackers load, miners are... also allowed (whole site trusted)
  await ext.evaluate(() => chrome.runtime.sendMessage({ type: 'site', host: 'news-site.test', on: false }));
  hits.length = 0;
  await page.goto('http://news-site.test/?' + Date.now()); await page.waitForTimeout(1000);
  // (Google Analytics and Facebook are HTTPS-only in Chromium, so they can't load from this test server either way)
  assert(got('pixel.quantserve.com') && got('securepubads.doubleclick.net') && got('coinhive.com'), 'allowed site loads everything: ' + JSON.stringify(hits));
  await ext.evaluate(() => chrome.runtime.sendMessage({ type: 'site', host: 'news-site.test', on: true }));
  hits.length = 0;
  await page.goto('http://news-site.test/?' + Date.now()); await page.waitForTimeout(1000);
  assert(!got('pixel.quantserve.com') && !got('securepubads.doubleclick.net'), 'protected again');

  // category switch
  await ext.evaluate(() => chrome.runtime.sendMessage({ type: 'category', cat: 'ads', on: false }));
  hits.length = 0; await page.goto('http://news-site.test/?' + Date.now()); await page.waitForTimeout(1000);
  const outcome = u => sw.evaluate(async ([u, t]) => (await chrome.declarativeNetRequest.testMatchOutcome({ url: u, type: 'script', initiator: 'http://news-site.test', tabId: t })).matchedRules.map(r => r.rulesetId), [u, tabId]);
  assert(got('securepubads.doubleclick.net'), 'ads off: ad loads');
  assert.deepStrictEqual(await outcome('http://www.google-analytics.com/a.js'), ['trackers'], 'trackers still blocked');
  assert.deepStrictEqual(await outcome('http://coinhive.com/m.js'), ['protect'], 'miners still blocked');
  await ext.evaluate(() => chrome.runtime.sendMessage({ type: 'category', cat: 'ads', on: true }));

  // dangerous site -> warning page, then "continue this time"
  const d = await ctx.newPage();
  await d.goto('http://testsafebrowsing.appspot.com/s/malware.html').catch(() => {});
  await d.waitForTimeout(800);
  assert(d.url().endsWith('/blocked.html'), 'dangerous page redirected: ' + d.url());
  await d.waitForFunction(() => /testsafebrowsing\.appspot\.com is known/.test(document.getElementById('what').textContent));
  await d.screenshot({ path: process.env.SHOT_BLOCKED || '/tmp/fs-blocked.png' });

  // popup renders for the news tab
  const pop = await ctx.newPage();
  await pop.setViewportSize({ width: 360, height: 520 });
  await page.bringToFront();
  await pop.goto(`chrome-extension://${id}/popup.html`);
  await pop.waitForTimeout(500);
  await pop.screenshot({ path: process.env.SHOT_POPUP || '/tmp/fs-popup.png' });

  await ctx.close(); srv.close();
  console.log('extension: all checks passed');
})().catch(e => { console.error(e); process.exit(1); });
