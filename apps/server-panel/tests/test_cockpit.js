// Renders the Future OS Cockpit page with a fake cockpit.js and checks parsing, status and actions.
// Run: node tests/test_cockpit.js   (uses the pre-installed Playwright Chromium)
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const assert = require('assert');
const dir = path.join(__dirname, '..', 'cockpit', 'future-os');

const FAKE = `
window.calls = [];
const files = {
  "/etc/os-release": 'PRETTY_NAME="Future OS 0.6.1 Server"\\nID=futureos\\n',
  "/etc/hostname": "lab-server\\n",
  "/proc/uptime": "200000.5 100.0",
  "/proc/meminfo": "MemTotal:        4000000 kB\\nMemFree: 1 kB\\nMemAvailable:    3000000 kB\\n",
  "/var/lib/future-shield/last-scan.json": JSON.stringify({ time: new Date(Date.now() - 86400000 * 2).toISOString(), files_scanned: 4210, threats: 1, moved_to_vault: 1 }),
  "/etc/apt/apt.conf.d/20auto-upgrades": 'APT::Periodic::Update-Package-Lists "1";\\nAPT::Periodic::Unattended-Upgrade "1";\\n',
};
const now = Math.floor(Date.now() / 1000);
const spawnOut = (args) => {
  const a = args.join(" ");
  if (a === "systemctl is-active clamav-clamonacc") return "active\\n";
  if (a === "systemctl is-active clamav-daemon") return "active\\n";
  if (a.startsWith("df ")) return "1B-blocks Used\\n100000000000 25000000000\\n";
  if (a.startsWith("lsblk")) return "disk\\npart\\ncrypt\\nlvm\\n";
  if (a === "ufw status") return "Status: active\\n\\nTo Action From\\n22/tcp ALLOW Anywhere\\n";
  if (a.startsWith("apt list")) return "Listing...\\nopenssl/stable 3.5 amd64 [upgradable from: 3.4]\\nbash/stable 5.2 amd64 [upgradable from: 5.1]\\n";
  if (a.startsWith("snapper --csvout")) return 'number,date,description\\n0,,current\\n1,2026-12-22 10:00,"first root filesystem"\\n2,2026-12-22 11:00,Before updates\\n';
  if (a.startsWith("snapper -c root create")) return "";
  return "";
};
function promiseLike(value, chunks) {
  const p = Promise.resolve(value);
  p.stream = (fn) => { (chunks || []).forEach(fn); return p; };
  return p;
}
window.cockpit = {
  file: (p) => ({ read: () => Promise.resolve(files[p] || null) }),
  spawn: (args, opts) => { calls.push({ args, opts }); return promiseLike(spawnOut(args)); },
  script: (sh, args, opts) => {
    calls.push({ sh, opts });
    if (sh.startsWith("stat -c")) return promiseLike(String(now - 3600) + "\\n");
    if (sh.startsWith("ls -1A")) return promiseLike("2\\n");
    if (sh.includes("clamdscan")) return promiseLike("", ["/home/a/eicar.com: Eicar-Test-Signature FOUND\\n", "exit=1\\n"]);
    if (sh.includes("apt-get")) return promiseLike("", ["Reading package lists...\\n", "Done.\\n"]);
    return promiseLike("");
  },
};`;

(async () => {
  const b = await chromium.launch();
  const page = await b.newPage({ viewport: { width: 1200, height: 900 } });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.route('**/*', route => {
    const u = new URL(route.request().url());
    if (u.pathname.endsWith('/base1/cockpit.js')) return route.fulfill({ contentType: 'text/javascript', body: FAKE });
    const f = path.join(dir, path.basename(u.pathname) || 'index.html');
    if (fs.existsSync(f)) return route.fulfill({ path: f });
    return route.fulfill({ status: 404, body: '' });
  });
  await page.goto('http://future.test/cockpit/future-os/index.html');
  await page.waitForFunction(() => document.getElementById('snaps').rows.length > 0);
  const t = id => page.textContent('#' + id);
  assert.strictEqual(await t('host'), 'lab-server');
  assert.strictEqual(await t('version'), 'Future OS 0.6.1 Server');
  assert.strictEqual(await t('y-up'), '2 days, 7 h');
  assert.match(await t('y-mem'), /^1\.0 of 3\.8 GB \(25%\)$/);
  assert.strictEqual(await t('y-disk'), '25 of 100 GB used (25%)');
  assert.strictEqual(await t('y-luks'), 'On');
  assert.strictEqual(await t('s-onaccess'), 'On');
  assert.match(await t('s-defs'), /Up to date/);
  assert.match(await t('s-fw'), /^On/);
  assert.match(await t('s-vault'), /^2 /);
  assert.strictEqual(await t('s-last'), '2 days ago, 4210 files, 1 threat found, 1 moved to the vault');
  assert.strictEqual(await t('u-auto'), 'On');
  assert.strictEqual(await t('u-count'), '2');
  assert.strictEqual(await t('overall'), 'Protected');
  assert.strictEqual(await page.$$eval('#snaps tr', r => r.length), 2);          // snapshot 0 ("current") hidden
  assert.strictEqual(await page.$eval('#snaps tr td', td => td.textContent), '2'); // newest first
  await page.screenshot({ path: process.env.SHOT || '/tmp/future-cockpit.png', fullPage: true });
  await page.click('#b-scan');
  await page.waitForFunction(() => /1 infected file found\. The next/.test(document.getElementById('scan-out').textContent));
  await page.click('#b-snap');
  await page.waitForFunction(() => document.getElementById('msg').textContent === 'Snapshot taken.');
  await page.click('#b-update');
  await page.waitForFunction(() => /Done\./.test(document.getElementById('upd-out').textContent));
  const calls = await page.evaluate(() => window.calls);
  const needs = calls.filter(c => c.opts && c.opts.superuser === 'require').length;
  assert.strictEqual(needs, 3, 'each action asks for admin rights');
  // pure parsers
  const p = await page.evaluate(() => {
    const P = window.FutureOS.parse;
    return [P.ufw('Status: inactive').on, P.defsAge('', Date.now()).ok, P.defsAge(String(Math.floor(Date.now()/1000) - 5*86400), Date.now()).label,
            P.autoUpdates('APT::Periodic::Unattended-Upgrade "0";'), P.infected('/x: Foo FOUND\n/y: OK').join(), P.scanResult('exit=0\n').label, P.scanResult('/x: Foo FOUND\nexit=1\n').ok, P.scanResult('/x: Access denied. ERROR\nexit=2\n').label, P.scanResult('/a: Foo FOUND\n/b: ERROR\nexit=2').label, P.lastScan('', Date.now()).label,
            P.lastScan(JSON.stringify({when: Math.floor(Date.now()/1000), infected: []}), Date.now()).label];
  });
  assert.deepStrictEqual(p, [false, false, 'Out of date (5 days old)', false, '/x', 'No threats found.', false,
    "the scan didn't finish: some files couldn't be scanned. See the messages above.",
    "1 infected file found, but the scan didn't finish: some files couldn't be scanned. See the messages above. The next scheduled scan moves the threats to the vault.",
    'Never', 'today, no threats']);
  assert.deepStrictEqual(errors, []);
  await b.close();
  console.log('cockpit page: all checks passed');
})().catch(e => { console.error(e); process.exit(1); });
