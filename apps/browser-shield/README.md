# Future Shield for Future Browser

The browser part of Future Shield. It is a Chromium extension (Manifest V3) that is built into every Future Browser profile.

## What it does

- **Blocks** the following:
  - ads
  - trackers: analytics, data brokers and session recorders
  - social-media tracking pixels on other sites
  - coin miners

  It covers about 180 domains, grouped by company. Ads and trackers are blocked only when a different site loads them, so visiting the site itself still works. Coin miners are always blocked.
- **Dangerous sites:** whole pages from known malware or scam hosts go to a warning page. The page offers "Take me back to safety" and "Continue this time" (which lasts only for this browser session). At build time the list is extended from URLhaus when it can be reached.
- **Monitoring:**
  - the toolbar badge counts what's blocked
  - the popup shows who tried to follow you on this site
  - a 30-day report shows totals per day, the top companies and the downloads that were checked
- **Switches:** turn protection off for one site, or switch whole categories on or off.
- **Downloads:** each finished download is checked with ClamAV through the native helper. An infected file goes to Future Shield's vault through its helper (one password box), or is made unrunnable if that is cancelled.
- **Future Shield app:** totals are saved hourly to `~/.local/share/future-shield/browser.json` for the Shield app to show.

## Layout

| Path | What |
|---|---|
| `lists/blocklist.txt` | The block list (category, company, domains). Edit this, then run `python3 lists/build.py` |
| `lists/build.py` | Makes `extension/rules/*.json` and `extension/companies.json` |
| `extension/` | The extension. Its fixed ID, `fgkdhdkpfnapenhkbjfbgmnmjheoplfo`, comes from the `key` in the manifest |
| `native/future-shield-browser-host` | The native messaging helper. It handles two requests only, `scan` and `stats` |
| `native/org.futureos.shield.browser.json` | The helper's manifest for `/etc/chromium/native-messaging-hosts/` |
| `tests/` | `node tests/test_extension.js` (real Chromium) and `pytest tests/test_host.py` |

## How the image installs it

Hook `1680-future-browser-shield` and `/etc/chromium.d/future-shield` load the extension from `/usr/share/future-os/browser-shield` with `--load-extension`, install the helper to `/usr/libexec/`, and run a build check.

uBlock Origin Lite stays in the browser policy and does the ad blocking: its lists are far larger. Shield's own "Ads" list is therefore off by default (it can be turned on in the report page). Shield blocks and reports trackers, social pixels, miners and dangerous sites, and scans downloads.
