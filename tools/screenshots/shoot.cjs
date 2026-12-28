// Takes the documentation screenshots. Run through shoot.sh, which starts a demo server first:
//   node shoot.cjs BASE_URL ADMIN_TOKEN OUT_DIR PROFILE_DIR WORK_DIR
// Uses a fresh, throwaway Chromium profile and talks only to BASE_URL (a local demo server). The cloud-storage
// wizard is shown in its local states only: no sign-in is ever started.
const { chromium } = require("playwright");
require("./allsec.cjs")(chromium);   // every Settings section on one page (one at a time is checked in layout.cjs)
const { routePicker, unroutePicker } = require("./picker_demo.cjs");
const { routeFolders, makePicks } = require("./folders_demo.cjs");
const { shotWithoutPath } = require("./workpath.cjs");

const [base, token, out, profile, work] = process.argv.slice(2);
const FAKE_SHARE_KEY = "chs_EXAMPLE-made-up-share-key-for-the-docs-0000";
const FAKE_FINGERPRINT = "SHA256:EXAMPLEmadeUpFingerprintForTheDocs0000000000";

async function main() {
  const ctx = await chromium.launchPersistentContext(profile, {
    headless: true,
    viewport: { width: 1280, height: 900 },
    deviceScaleFactor: 1,
    colorScheme: "light",
    timezoneId: "America/Denver",
    locale: "en-US",
  });
  // never let the page reach anything but the local demo server
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const page = ctx.pages()[0] || (await ctx.newPage());
  const shot = async (name, el) => {
    // re-rendered parts (the storage picker, cards that load late) show the temporary folder again: scrubbed, and
    // the shot refused or taken again if the page shows it (workpath.cjs)
    // An element taller than the viewport is captured while scrolled, and the sticky tab bar would be drawn
    // across it: element shots get the tab bar back in the normal flow, just for the capture.
    // Toasts left from earlier steps are hidden: a shot that is about a toast takes it itself (settings-restore-wrong-password).
    await shotWithoutPath(page, work, name, scrub, () => (el || page).screenshot({ path: `${out}/${name}.png`,
      animations: "disabled", style: (el ? "nav.tabs{position:static !important}" : "") + "#toasts{display:none !important}" }));
  };
  const card = (title) => page.locator("#setgrid .scard").filter({ has: page.locator(`h3:text-is("${title}")`) });
  const settle = () => page.waitForLoadState("networkidle").then(() => page.waitForTimeout(400));
  // The demo server runs from a temporary folder: show the paths a Docker install has instead (/photos, /data).
  const scrub = () => page.evaluate((w) => {
    const swap = (t) => t.split(w + "/data/photos").join("/photos").split(w + "/models").join("/data/models")
      .split(w + "/data").join("/data").split(w).join("/data");
    const it = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = it.nextNode());) if (n.nodeValue.includes(w)) n.nodeValue = swap(n.nodeValue);
    document.querySelectorAll("input, textarea").forEach((i) => { if (i.value.includes(w)) i.value = swap(i.value); });
  }, work);

  // the busiest of the calendar's last 7 days with a count (early in the day, today has hardly any photos yet)
  const busyDay = async (p) => {
    const cells = p.locator("#cal td.cd .cn"), counts = (await cells.allTextContents()).map(Number);
    const from = Math.max(0, counts.length - 7), last = counts.slice(from);
    await cells.nth(from + last.indexOf(Math.max(...last))).click();
  };
  // The visit forms offer This morning only once it's past 8:30: they are shot on a second page whose clock says
  // 1:47 PM in the demo's time zone, whatever time the shots are taken.
  const afternoon = async (hash, go) => {
    const p = await ctx.newPage();
    await p.setViewportSize({ width: 1280, height: 1000 });
    await p.addInitScript(() => {
      const Real = Date, d = new Real();
      d.setHours(13, 47, 0, 0);
      const off = d.getTime() - Real.now();
      window.Date = class extends Real {
        constructor(...a) { if (a.length) super(...a); else super(Real.now() + off); }
        static now() { return Real.now() + off; }
      };
    });
    await p.goto(base + "/" + hash);
    await go(p);
    await p.close();
  };

  // ---------------------------------------------------------------- sign-in screen
  await page.goto(base + "/");
  await page.locator("#token").waitFor();
  await shot("web-sign-in", page.locator("#login"));
  // a mistyped token: what the sign-in screen says
  await page.fill("#token", "not-the-right-token");
  await page.click("#loginform button[type=submit]");
  await page.locator("#loginerr:not(:empty)").waitFor();
  await shot("web-sign-in-error", page.locator("#login"));

  await page.fill("#token", token);
  await page.click("#loginform button[type=submit]");
  await page.locator("#app:not([hidden])").waitFor();
  await page.locator("#weekgrid table, #weeklist .wa").first().waitFor();
  await settle();

  // ---------------------------------------------------------------- report
  await page.setViewportSize({ width: 1280, height: 1000 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await shot("web-report-hero");
  await shot("web-best-sits-and-week", page.locator("#week"));
  await shot("web-today", page.locator("#today"));

  // the camera picker's custom tree (a native <select> list doesn't show in screenshots)
  await page.selectOption("#selpick", "custom");
  await page.locator("#selcustom:not([hidden])").waitFor();
  await page.evaluate(() => window.scrollTo(0, 0));
  const top = await page.locator("header.top").boundingBox();
  const tree = await page.locator("#selcustom").boundingBox();
  await page.screenshot({ path: `${out}/web-camera-picker.png`,
    clip: { x: 0, y: top.y - 8, width: 1280, height: tree.y + tree.height - top.y + 16 } });
  await page.click("#selcancel");

  // season log: it opens on Last 14 days (the animals spotted, then the visits newest first); Custom's From and To
  await page.locator("#log").scrollIntoViewIfNeeded();
  await page.locator("#rangecard .dayhead h3").waitFor();
  await page.waitForFunction(() => !document.querySelector("#rangecard .frame.busy"), null, { timeout: 15000 }).catch(() => {});
  await shot("web-season-range", page.locator("#log"));
  await page.click('#logview [data-view="custom"]');
  await page.locator("#logcustom:not([hidden])").waitFor();
  {
    const to = await page.locator("#logto").inputValue(), d = new Date(to + "T00:00:00Z");
    const back = (n) => new Date(d.getTime() - n * 864e5).toISOString().slice(0, 10);
    await page.locator("#logto").fill(back(7)); await page.locator("#logto").dispatchEvent("change");
    await page.locator("#logfrom").fill(back(13)); await page.locator("#logfrom").dispatchEvent("change");
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
  }
  await settle();
  await page.waitForFunction(() => !document.querySelector("#rangecard .frame.busy"), null, { timeout: 15000 }).catch(() => {});
  await shot("web-season-custom", page.locator("#log"));
  // the calendar, with a busy day opened
  await page.click('#logview [data-view="calendar"]');
  await busyDay(page);
  await settle();
  await shot("web-season-log", page.locator("#log"));
  // I was at a camera, open under the Season log's heading: a camera and what was done picked (nothing is sent)
  await afternoon("", async (p) => {
    await p.locator("#rangecard .dayhead h3").waitFor();
    await p.click('#logview [data-view="calendar"]');
    await p.locator("#cal td.cd .cn").last().waitFor();
    await p.click("#logvisit");
    await p.locator("#logvisitform").waitFor();
    await p.locator('#logvisitform [name="where"]').selectOption("c:creek");
    await p.locator('#logvisitform label.vchip:has(input[value="card"])').click();
    await p.locator('#logvisitform [name="note"]').fill("new batteries");
    await p.locator("#log .sechead").scrollIntoViewIfNeeded();
    const a = await p.locator("#log .sechead").boundingBox(), b = await p.locator("#logvisitbox").boundingBox();
    await p.screenshot({ path: `${out}/web-log-visit.png`, clip: { x: Math.max(0, a.x - 8), y: a.y - 8, width: Math.min(1280, a.width + 16), height: b.y + b.height - a.y + 16 } });
  });
  // a photo on its way from a slow photo source: held back inside the browser, so "Loading photo…" shows
  let release;
  const held = new Promise((res) => { release = res; });
  await page.route(/\/web\/api\/photos\/\d+$/, async (r) => { await held; await r.continue().catch(() => {}); });
  await page.locator("#daycard a.shot").first().click();
  await page.locator("#lightbox .lbwait").waitFor();
  await shot("web-photo-loading");
  release();
  await page.keyboard.press("Escape");
  await page.unroute(/\/web\/api\/photos\/\d+$/);
  await shot("web-patterns", page.locator("#patterns"));
  // the demo server only reads its photos; the owner's own storage can also be written to, so Delete copies shows
  await page.evaluate(() => document.querySelectorAll("#cameras .copiesbtn").forEach((b) => { b.textContent = "Delete copies"; }));
  await shot("web-cameras", page.locator("#cameras"));
  await shot("web-method", page.locator("#method"));
  await shot("web-footer", page.locator("#foot"));        // the Open-Meteo credit, the as-is line and the optional tip link
  // Upload photos when the photo folder can only be read (the demo's is a folder that isn't the server's own): plain
  // words and Keep uploads on this server / Not now. Not pressed here: the demo keeps reading its folder.
  await page.locator("#upopen").scrollIntoViewIfNeeded();
  await page.click("#upopen");
  await page.locator("dialog.updlg .upfix").waitFor();
  await shot("web-upload-read-only", page.locator("dialog.updlg"));
  await page.click("dialog.updlg #upnotnow");
  await page.locator("dialog.updlg").waitFor({ state: "detached", timeout: 3000 });

  // ---------------------------------------------------------------- settings
  // The demo's model files are placeholders: the Detection models card is shown as an install with the release's
  // files would show it, answered inside the browser from the manifest (nothing is downloaded or checked).
  const mf = require("../../src/chforecast/models_manifest.json");
  await page.route("**/web/api/admin/models", (r) => r.fulfill({ contentType: "application/json", body: JSON.stringify({
    release: mf.release, title: mf.title, total_size: mf.files.reduce((a, f) => a + f.size, 0), installed: true,
    source: mf.base_url, hosts: mf.hosts,
    files: mf.files.map((f) => ({ ...f, url: mf.base_url.replace(/[^/]+$/, f.release || mf.release) + "/" + f.name, state: "ok", partial: 0 })),
    job: { state: "idle" }, detector_installed: true, classifier: "Classifier", models_dir: "/data/models",
    embedder: { id: "bioclip2", name: "BioCLIP 2" }, labels: { head: "starter", classified: true, own_model: false } }) }));
  await page.goto(base + "/#settings");
  await page.locator("#srccard dl").waitFor();
  await page.locator("#server dl").waitFor();
  await page.locator("#share #sknew").waitFor();
  await page.locator("#config form").waitFor();
  await settle();
  await scrub();
  // the demo runs with WEATHER_ENABLED=false (no network); show the default, on
  await page.locator('#setform [name="weather_enabled"]').check();

  await page.locator("#srclive .srcnow").waitFor();
  await shot("settings-photo-source", card("Photo source"));
  // "is it working?": the Photo source card and the page banner while photos are being checked, and while they
  // wait for the models. Made-up progress the browser answers itself for the page's status calls; nothing runs.
  const working = (detector) => async (r) => {
    const res = await r.fetch(), j = await res.json();
    const waiting = 13240, done = 5600;
    j.detector_installed = detector;
    j.queue = { ...j.queue, pending: waiting };
    j.activity = { ...j.activity, phase: detector ? "spotting" : "waiting_models", checking: false,
      pass: detector ? { done, total: done + waiting, percent: 29 } : null, rate_per_min: detector ? 101.6 : null,
      eta_seconds: detector ? 7800 : null, counts: { ...j.activity.counts, done: j.activity.counts.done + (detector ? done : 0), waiting },
      last_check_ago_s: 180, next_check_in_s: 120, error: null };
    r.fulfill({ response: res, json: j });
  };
  for (const [name, detector] of [["settings-photo-source-working", true], ["settings-photo-source-models", false]]) {
    await page.route("**/api/v1/status", working(detector));
    await page.reload();
    await page.locator("#srclive .srcnow").waitFor();
    await settle();
    await scrub();
    await shot(name, card("Photo source"));
    if (detector) await shot("web-banner-progress", page.locator("#banners"));
    await page.unroute("**/api/v1/status");
  }
  // several jobs at once, stacked in the banner and the card: made-up numbers the browser answers itself, nothing runs
  const J = (kind, label, done, total, eta, rate, cancel) => ({ kind, label, note: "", done, total,
    percent: total ? Math.floor(done * 100 / total) : null, rate_per_min: rate, eta_seconds: eta, cancel: cancel || null });
  await page.route("**/api/v1/status", async (r) => {
    const res = await r.fetch(), j = await res.json();
    j.queue = { ...j.queue, pending: 17600 };
    j.activity = { ...j.activity, phase: "spotting", checking: false, pass: { done: 1240, total: 18840, percent: 6 },
      rate_per_min: 95, eta_seconds: 7200, counts: { ...j.activity.counts, waiting: 17600 }, error: null,
      jobs: [J("spotting", "Spotting animals", 1240, 18840, 7200, 95),
        J("linkcheck", "Checking storage", 9000, 18840, 240, null, "web/api/admin/photos/check/cancel"),
        J("merge", "Bringing in results", 600, 2400, 180, null)] };
    r.fulfill({ response: res, json: j });
  });
  await page.reload();
  await page.locator("#srclive .job").first().waitFor();
  await settle();
  await scrub();
  await shot("web-banner-jobs", page.locator("#banners"));
  await page.unroute("**/api/v1/status");
  // Check for new versions: made-up versions (0.1.30 is out, you have 0.1.29: the same in every release's pictures) that the browser
  // answers itself in the status; the
  // demo server's check stays off and GitHub is never asked (every other host is blocked above)
  await page.route("**/api/v1/status", async (r) => {
    const res = await r.fetch(), j = await res.json();
    r.fulfill({ response: res, json: { ...j, version: "0.1.29", update_check: true, update_available: true, latest_version: "0.1.30",
      checked_at: "2026-11-02T06:00:00", release_url: "https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/v0.1.30" } });
  });
  await page.reload();
  await page.locator("#updban").waitFor();
  await page.locator("#updcard [data-test=update-found]").waitFor();
  await settle();
  await scrub();
  await shot("settings-updates", card("Updates"));
  // the banner alone, at a tablet's width, so it stays readable as a how-to picture on a phone
  await page.setViewportSize({ width: 720, height: 900 });
  await page.evaluate(() => scrollTo(0, 0));
  await page.waitForTimeout(400);
  await shot("web-banner-update", page.locator("#updban"));
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.unroute("**/api/v1/status");
  // "Sync photos with storage" after a check: a made-up result with two made-up missing files and the preview of its
  // folders, answered inside the browser (nothing is checked or synced, no thumbnail is rebuilt)
  await page.route("**/web/api/admin/photos/check", (r) => r.request().method() !== "GET" ? r.abort() : r.fulfill({
    contentType: "application/json", body: JSON.stringify({ state: "done", running: false, percent: null,
      total: 18840, checked: 18840, found: 18838, missing: 2, changed: 0, thumbs_total: 0, thumbs_done: 0,
      in_storage: 18850, new: 12, can_sync: true, sync: null, folders_more: 0,
      error: null, started_at: "2026-11-02T06:10:00", finished_at: "2026-11-02T06:11:00",
      missing_paths: ["Ridge cam/IMG_0412.JPG", "Ridge cam/IMG_0413.JPG"], changed_paths: [],
      folders: [
        { folder: "Ridge cam", name: "Ridge cam", files: 12400, found: 12400, changed: 0, new: 0, cameras: { "Ridge cam": 12400 }, camera: "Ridge cam" },
        { folder: "Water hole", name: "Water hole", files: 6438, found: 6438, changed: 0, new: 0, cameras: { "Water hole": 6438 }, camera: "Water hole" },
        { folder: "WaterHole2", name: "WaterHole2", files: 12, found: 0, changed: 0, new: 12, cameras: {}, camera: "WaterHole2" }],
      cameras: [
        { camera: "Ridge cam", name: "Ridge cam", property: "Main property", photos: 12402, sd_card: false },
        { camera: "Water hole", name: "Water hole", property: "Main property", photos: 6438, sd_card: false }] }) }));
  await page.reload();
  await page.locator("#set-advanced").waitFor({ state: "attached" });
  await page.evaluate(() => { document.getElementById("set-advanced").open = true; });   // Sync is in Advanced, folded
  await page.locator("#chkout b").first().waitFor();
  await page.locator("#chkout details summary").click();
  await page.locator("#srcwizard").evaluate((e) => { e.innerHTML = ""; });   // as the chooser's Close button does
  await settle();
  await scrub();
  await shot("settings-photo-check", card("Sync photos with storage"));
  await page.unroute("**/web/api/admin/photos/check");
  // Folders & cameras with made-up storages (folders_demo.cjs, answered inside the browser): a library on this
  // server, a NAS share that is the default and an S3 bucket that isn't answering, with two picks made
  await routeFolders(page);
  await page.reload();
  await page.locator("#fccard .fcstore").first().waitFor();
  await makePicks(page);
  await settle();
  await shot("settings-folders", page.locator("#fccard").locator("xpath=.."));
  for (const u of ["**/web/api/admin/folders**", "**/web/api/admin/storages/**", "**/web/api/admin/sources"]) await page.unroute(u);
  await page.reload();
  await page.locator("#srclive .srcnow").waitFor();
  await page.locator("#config form").waitFor();
  await settle();
  await scrub();
  await page.locator('#setform [name="weather_enabled"]').check();
  await page.locator("#srcwizard").evaluate((e) => { e.innerHTML = ""; });   // the storage chooser closed, as Close does
  await page.evaluate(() => window.scrollTo(0, 0));
  await shot("settings-overview");                  // the section list and the first sections
  // Properties: a short list, one line each; the first one opened with Edit, as the owner sees it to change it. The
  // demo's part of New Mexico has no typical rut date: the first property is given its owner's own date for the shots
  const api = (path, init) => fetch(base + path, { ...init, headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" } })
    .then((r) => { if (!r.ok) throw new Error(path + ": " + r.status); return r.json(); });
  const pid = Number(await card("Properties").locator(".proprow").first().getAttribute("data-id"));
  const rut = (v) => api("/api/v1/properties/" + pid, { method: "PATCH", body: JSON.stringify({ rut_peak: v }) });
  await rut("01-15");
  const settings = async () => {
    await page.reload();
    await page.locator("#srclive .srcnow").waitFor();
    await page.locator("#config form").waitFor();
    await settle();
    await scrub();
  };
  await settings();
  await card("Properties").locator(".proprow [data-propedit]").first().click();
  await card("Properties").locator("form.propform").waitFor();
  await page.evaluate(() => { document.activeElement.blur(); window.scrollTo(0, 0); });
  await shot("settings-properties", card("Properties"));
  // the open property by itself: its Rut peak line (where the date comes from, the date on the right) and pickers
  await shot("settings-property-rut", card("Properties").locator(".proprow.open"));
  await rut("");
  await settings();
  // the cameras folded, as the owner sees them, with the first one open and its Photo times wrong? open
  await page.evaluate(() => document.querySelectorAll("details.camrow").forEach((d, i) => { d.open = i === 0; }));
  await shot("settings-cameras", card("Cameras"));
  await page.evaluate(() => document.querySelectorAll("details.camrow").forEach((d) => { d.open = true; }));
  await page.locator("#species .spcheck").waitFor();
  await page.locator('#species input[value="bear"]').uncheck();     // shown unchecked, not saved
  await page.locator('#species input[value="elk"]').uncheck();
  await shot("settings-species", card("Animals in your area"));
  await shot("settings-feeder", card("Feeder"));
  await afternoon("#settings", async (p) => {
    const c = p.locator("#setgrid .scard").filter({ has: p.locator('h3:text-is("Visits to the spot")') });
    await c.locator("form.visitform").waitFor();
    await p.waitForLoadState("networkidle");
    await p.waitForTimeout(400);
    await c.screenshot({ path: `${out}/settings-visits.png`, animations: "disabled", style: "nav.tabs{position:static !important}" });
  });
  await shot("settings-pairing", card("Connect your phone (CheapHunter app)"));   // the QR code first, the rest folded
  await page.evaluate(() => { document.getElementById("pairtype").open = true; });
  await shot("settings-pairing-type", card("Connect your phone (CheapHunter app)"));   // Type the address instead, opened
  await page.evaluate(() => { document.getElementById("pairtype").open = false; document.getElementById("pairaddr").open = true; });
  await shot("settings-server-status", card("Server"));
  await shot("settings-location-time", card("Location and time zone"));
  await shot("settings-server-address", page.locator("#config-addr"));
  await page.evaluate(() => { document.getElementById("set-advanced").open = true; });   // Advanced starts folded
  // background thumbnails are off in the demo (THUMB_WARMUP=false, see shoot.sh): shown at the default, not saved
  await page.locator('[name="thumb_warmup"]').evaluate((e) => { e.checked = true; });
  await shot("settings-detection", card("Detection and counting"));
  await page.locator("#mdcard details summary").click();
  await shot("settings-models", card("Detection models"));
  // after a switch to BioCLIP 2: the notice, the background re-check half way (Pause), the Expert threshold with its
  // count, and an earlier run under See what changed. All made up and answered in the browser; the demo server has no
  // re-check running
  const RC = {
    job: { id: 2, job: "recheck:2", embed: true, phase: "below", below: 0.6, done: 1240, total: 3100, photos_total: 980,
      changed: 212, photos: 0, failed: 0, reason: "model", started_at: "2026-11-20T14:00:00", paused: false, minutes_left: 8 },
    notice: { from: "bioclip", to: "bioclip2", name: "BioCLIP 2", from_name: "BioCLIP", at: "2026-11-20T14:00:00" },
    below: 0.6, model: { id: "bioclip2", name: "BioCLIP 2" }, learns: true,
    runs: [{ job: "recheck:1", boxes: 36, photos: 21, at: "2026-11-12T19:40:00", undone: false }],
  };
  await page.route(/\/api\/v1\/recheck(\?.*)?$/, (r) => r.fulfill({ contentType: "application/json", body: JSON.stringify(RC) }));
  await page.route("**/api/v1/recheck/estimate*", (r) => r.fulfill({ contentType: "application/json",
    body: JSON.stringify({ boxes: 3100, photos: 980, owner: 140, below: 0.6, minutes: 13 }) }));
  await page.evaluate(() => window.chfModels.recheck(document.querySelector('#mdcard [data-m="recheck"]')));
  await page.locator('#mdcard .mrecheck').waitFor();
  await page.evaluate(() => document.querySelectorAll('#mdcard details[data-r]').forEach((d) => { d.open = true; }));
  await page.locator('#mdcard [data-r="est"]', { hasText: "This would read" }).waitFor();
  await shot("settings-models-recheck", card("Detection models"));
  await page.unroute(/\/api\/v1\/recheck(\?.*)?$/);
  await page.unroute("**/api/v1/recheck/estimate*");
  await page.evaluate(() => window.chfModels.recheck(document.querySelector('#mdcard [data-m="recheck"]')));
  await page.unroute("**/web/api/admin/models");

  // share keys: one list, one row open at a time. An existing key opened to edit it; then + Share with a buddy, where
  // checking Which days animals came asks first (the state-law notice, then "Turn on") and the notice stays on the form
  const sharecard = card("Share read-only access");
  await sharecard.locator(".skhead", { hasText: "Neighbor" }).click();
  await sharecard.locator(".skrow.open form.sharekey").waitFor();
  await shot("settings-share-key-edit", sharecard);
  await sharecard.locator(".skrow.open .skhead").click();
  await page.click("#sknew");
  const nf = page.locator("#newshare");
  await nf.locator("input[name=label]").fill("Cousin");
  await nf.locator('[name=scope][value="activity"]').click();
  await page.locator("dialog.confirm").waitFor();
  await shot("settings-share-activity", page.locator("dialog.confirm"));
  await page.locator('dialog.confirm button[value="on"]').click();
  await nf.locator('[name=scope][value="activity"]:checked').waitFor();
  await shot("settings-share-keys", sharecard);
  await nf.locator("button[type=submit]").click();
  await page.locator("#share .skmade").waitFor();
  // the demo server made a real (throwaway) key: show an obviously made-up one instead
  await page.evaluate((k) => { document.getElementById("freshkey").textContent = k;
    const n = document.querySelector("#share .skrow.open form.sharekey .note"); n.textContent = n.textContent.replace(/…\S+/, "…" + k.slice(-4)); }, FAKE_SHARE_KEY);
  await shot("settings-new-share-key", page.locator("#share .skrow.open"));
  // Trail-camera photos on a server that hasn't accepted the photos note yet (the demo has: its list is answered as a
  // fresh server's would be, photos_accepted null): the short note on the form, with its box; nothing is saved
  await page.route(/\/api\/v1\/share-keys$/, async (r) => {
    if (r.request().method() !== "GET") return r.continue();
    const res = await r.fetch();
    return r.fulfill({ response: res, json: { ...(await res.json()), photos_accepted: null } });
  });
  await page.reload();
  await page.locator("#share #sknew").waitFor();
  await page.waitForLoadState("networkidle");
  await page.click("#sknew");
  await page.locator("#newshare input[name=label]").fill("Cousin");
  await page.locator('#newshare [name=scope][value="photos"]').click();
  await page.locator("#newshare .photoackbox").waitFor();
  await shot("settings-share-photos-note", page.locator("#newshare"));
  await page.click("#sknewcancel");
  await page.unroute(/\/api\/v1\/share-keys$/);
  // a property owner's Privileged key: the checklist and its own note (the demo hasn't accepted that one); nothing is saved
  await page.click("#sknew");
  await page.locator("#newshare input[name=label]").fill("Clear Creek key");
  await page.locator("#newshare .relchips .chip").first().click();
  await page.locator('#newshare [name=tier][value="privileged"]').check();
  await page.locator('#newshare select[name=places]').selectOption("p2");
  await page.locator("#newshare .privackbox").waitFor();
  await shot("settings-share-privileged", page.locator("#newshare"));
  await page.click("#sknewcancel");

  // cloud storage wizard, local states only. Clicking a provider just shows its form; "Start sign-in" is never
  // pressed. Step 2 is revealed in the page without contacting anyone, with a dummy button in place of the link.
  const chooser = async (more = true) => {     // the picker, with "More choices for tech folks" opened
    await page.waitForLoadState("networkidle");
    if (!(await page.locator("#chooser").count())) await page.click("#srcadd");
    await page.locator("#chooser").waitFor();
    if (more) await page.evaluate(() => { const d = document.getElementById("chmore"); if (d) d.open = true; });
  };
  await chooser(false);
  await shot("settings-storage-picker", page.locator("#chooser"));
  await chooser();
  await shot("settings-storage-picker-more", page.locator("#chooser"));
  await page.click('[data-oauth="drive"]');
  await page.locator("#oastart").waitFor();
  await shot("settings-cloud-drive-start", page.locator("#srcwizard .card"));
  await chooser();
  await page.click('[data-oauth="onedrive"]');
  await page.locator("#oastart").waitFor();
  await shot("settings-cloud-onedrive-start", page.locator("#srcwizard .card"));
  await page.evaluate(() => {
    document.getElementById("oastart").hidden = true;
    document.getElementById("oastep2").hidden = false;
    document.getElementById("oalink").innerHTML = '<a class="btn primary" href="#" onclick="return false">Open the OneDrive sign-in page</a>';
  });
  await shot("settings-cloud-signin-finish", page.locator("#srcwizard .card"));
  // password and key forms: filled with example values only; "Test connection" is never pressed
  await chooser();
  await page.click('[data-prov="nextcloud"]');
  await page.locator("#kform").waitFor();
  await page.fill('#kform [name="url"]', "https://cloud.example.com/remote.php/dav/files/hunter/");
  await page.fill('#kform [name="user"]', "hunter");
  await shot("settings-cloud-nextcloud", page.locator("#srcwizard .card"));
  // SFTP's fingerprint step: the host-key request is answered in the page with a made-up key, no server is asked
  await page.route("**/web/api/admin/sources/sftp/hostkey", (r) => r.fulfill({ contentType: "application/json",
    body: JSON.stringify({ host: "nas.example.lan", port: 22, key_type: "ssh-ed25519", fingerprint: FAKE_FINGERPRINT }) }));
  await chooser();
  await page.click('[data-prov="sftp"]');
  await page.locator("#kform").waitFor();
  await page.fill('#kform [name="host"]', "nas.example.lan");
  await page.fill('#kform [name="user"]', "trailcam");
  await page.click("#ksubmit");
  await page.locator("#hkok").waitFor();
  await shot("settings-cloud-sftp-fingerprint", page.locator("#srcwizard .card"));
  // plain http:// to a home-network address: the milder warning and the checkbox (asked of the local demo server only)
  await chooser();
  await page.click('[data-prov="webdav"]');
  await page.locator("#kform").waitFor();
  await page.fill('#kform [name="url"]', "http://192.168.50.20/photos/");
  await page.locator('#kform [name="url"]').press("Tab");
  await page.locator("#plainbox:not([hidden])").waitFor();
  await shot("settings-cloud-http-plain", page.locator("#srcwizard .card"));
  await page.click("#kcancel");
  // "Paste a share link": the server only classifies the link (no network); "Connect" is never pressed
  await page.locator("#srccard dl").waitFor();
  await chooser();
  await page.click("[data-link]");
  await page.fill('#lcheck [name="url"]', "https://cloud.example.com/s/AbCdEfExample");
  await page.click("#lcheck button[type=submit]");
  await page.locator("#ladd").waitFor();
  await shot("settings-share-link", page.locator("#srcwizard .card"));
  await page.fill('#lcheck [name="url"]', "https://drive.google.com/drive/folders/example");
  await page.click("#lcheck button[type=submit]");
  await page.locator("#lneeds").waitFor();
  await shot("settings-share-link-signin", page.locator("#srcwizard .card"));
  await page.fill('#lcheck [name="url"]', "https://www.dropbox.com/scl/fo/example/folder");
  await page.click("#lcheck button[type=submit]");
  await page.waitForFunction(() => /Dropbox/.test(document.querySelector("#lneeds").textContent));
  await shot("settings-share-link-unsupported", page.locator("#srcwizard .card"));
  // the reminder a share-link source keeps showing: the sources answer is dressed up in the page, made up
  await page.route("**/web/api/admin/sources", async (r) => {
    const res = await r.fetch(), j = await res.json();
    j.current_text = "Shared link · Nextcloud or ownCloud share · cloud.example.com · folder Trailcams";
    j.share_link = { name: "publink", ok: true, accepted_at: "2026-12-01T15:00:00+00:00", paused: false,
      reminder: "Your photos come from a public share link: anyone who has the link can see them. You're responsible for who has it and for following your state's laws." };
    j.remotes = [{ name: "publink", type: "webdav", connected: true, label: "Shared link · Nextcloud or ownCloud share",
      detail: "cloud.example.com", secret_set: true, share_link: true, can_password: true, has_password: true, edit: "link",
      current: true, folder: "Trailcams", accepted_at: "2026-12-01T15:00:00+00:00", accepted_ok: true }];
    r.fulfill({ response: res, json: j });
  });
  await page.reload();
  await page.locator("#linkreminder").waitFor();
  await settle();
  await shot("settings-share-link-reminder", card("Photo source"));
  await page.unroute("**/web/api/admin/sources");
  // a connection from before photo sources were limited: its notice and the one-click removal (made up in the page,
  // nothing is removed), and a Google Drive sign-in that needs reconnecting read-only
  const OLD = "Dropbox is no longer supported because this server only connects where you can give limited, cancelable access, or to your own hardware. Your photos already on this server stay. Switch to one of: your own server or NAS (SFTP, SMB or WebDAV), Nextcloud or ownCloud (an app password or a share link), S3-compatible or Backblaze B2 storage (a read-only key for one bucket), Google Drive (read-only) or OneDrive (read-only).";
  await page.route("**/web/api/admin/sources", async (r) => {
    const res = await r.fetch(), j = await res.json();
    j.current_text = "Dropbox · folder Trailcams";
    j.source_problem = { service: "Dropbox", action: "remove", provider: "", message: OLD };
    j.remotes = [{ name: "dropbox", type: "dropbox", connected: true, label: "Dropbox", detail: "", secret_set: true,
      current: true, folder: "Trailcams", problem: j.source_problem },
      { name: "gdrive", type: "drive", connected: true, client_id: "", client_secret_set: false, label: "Google Drive",
        problem: { service: "Google Drive", action: "reconnect", provider: "drive", message: "Google Drive needs reconnecting (read-only): it was connected with permission to change files, and this server now only accepts read-only access. It isn't used until you connect it again. Your photos already on this server stay." } }];
    r.fulfill({ response: res, json: j });
  });
  await page.reload();
  await page.locator("#srcproblem").waitFor();
  await settle();
  await shot("settings-source-unsupported", card("Photo source"));
  await page.unroute("**/web/api/admin/sources");
  await page.reload();
  await page.locator("#srccard dl").waitFor();
  // the folder picker on a folder of this server, with made-up answers (picker_demo.cjs): the wrapper folder, the
  // "did you mean the folder inside?" warning, and the camera preview with the choice to keep results
  await routePicker(page);
  await page.reload();
  await chooser();
  await page.click("[data-here-step]");
  await page.click('[data-pick="local"]');
  await page.locator("#picker .folderrow").waitFor();
  await shot("settings-folder-picker", page.locator("#srcwizard .card"));
  await page.click("#pktest");
  await page.locator("#pkwrap").waitFor();
  await shot("settings-folder-picker-wrapper", page.locator("#srcwizard .card"));
  await page.click("#pkinside");
  await page.locator("#pkchange").waitFor();
  await shot("settings-folder-picker-preview", page.locator("#srcwizard .card"));
  await unroutePicker(page);
  await page.reload();
  await page.locator("#srccard dl").waitFor();
  await settle();              // the other cards load on their own, after the Photo source card

  // backup and restore. The download is a real backup of the demo data, made by the demo server and saved only in
  // the throwaway profile's download folder; the password is a made-up example. The restore shows its big confirm
  // with that file (never "Replace everything" for real), a real wrong-password answer (nothing is replaced),
  // and the success message answered inside the browser, so the demo server never restarts.
  const DEMO_PW = "example-password-for-the-docs";
  const bk = card("Backup and restore");
  await bk.locator("#bkprotect").uncheck();
  await shot("settings-backup-no-password", bk);
  await bk.locator("#bkprotect").check();
  await bk.locator("#bkpass").fill(DEMO_PW);
  await bk.locator("#bkpass2").fill(DEMO_PW);
  await shot("settings-backup", bk);
  const [dl] = await Promise.all([page.waitForEvent("download"), bk.locator("#bkgo").click()]);
  await bk.locator("#bkmsg.okmsg").waitFor();
  await shot("settings-backup-downloaded", bk);
  const file = await dl.path();
  // the download as the browser saved it, under its own name (Playwright keeps it under a random one)
  await bk.locator("#rsfile").setInputFiles({ name: dl.suggestedFilename(), mimeType: "application/octet-stream",
    buffer: require("fs").readFileSync(file) });
  await bk.locator("#rsgo").click();
  await bk.locator("#rsconfirm:not([hidden])").waitFor();
  await shot("settings-restore-confirm", bk);
  await bk.locator("#rspass").fill("not-the-password");
  await bk.locator("#rsyes").click();
  await page.locator("#toasts .toast.err").waitFor({ timeout: 30000 });
  // the restore form with its red toast as it shows on the page (the other toasts closed)
  await page.locator("#toasts .toast.ok .toastx").evaluateAll((xs) => xs.forEach((x) => x.click()));
  await bk.locator("#rsform").evaluate((e) => e.scrollIntoView({ block: "end" }));
  await page.waitForTimeout(300);
  {
    const f = await bk.locator("#rsform").boundingBox(), t = await page.locator("#toasts .toast.err").last().boundingBox();
    const x = Math.min(f.x, t.x) - 8, y = Math.min(f.y, t.y) - 8;
    await page.screenshot({ path: `${out}/settings-restore-wrong-password.png`, animations: "disabled",
      clip: { x, y, width: Math.max(f.x + f.width, t.x + t.width) + 8 - x, height: Math.max(f.y + f.height, t.y + t.height) + 8 - y } });
  }
  await page.route("**/web/api/admin/restore", (r) => r.fulfill({ contentType: "application/json",
    body: JSON.stringify({ ok: true, restarting: true, token_changes: true, env_token: false, files: [] }) }));
  await bk.locator("#rspass").fill(DEMO_PW);
  await bk.locator("#rsgo").click();
  await bk.locator("#rsyes").click();
  await bk.locator("#rsmsg.okmsg").waitFor();
  await shot("settings-restore-restarting", bk);
  await page.unroute("**/web/api/admin/restore");
  // Bring in results from another server: the demo server has nothing left to process, so the page's merge calls
  // are answered inside the browser with made-up numbers (the demo backup is chosen but never sent).
  const preview = { photos_in_file: 1840, match: 1812, already: 0, different: 0, unseen: 28, not_processed: 0,
    add_unseen: false, schema: 5, path_change: null, cameras_to_add: [], properties_to_add: [],
    camera_locations_to_fill: [], with_unseen: { cameras_to_add: [], properties_to_add: [] } };
  const job = (state, extra) => JSON.stringify({ state, id: "0".repeat(32), done: 0, total: 0, summary: null,
    error: null, preview, ...extra });
  await page.route("**/web/api/admin/merge/check", (r) => r.fulfill({ contentType: "application/json", body: job("idle") }));
  await page.route("**/web/api/admin/merge/apply", (r) => r.fulfill({ contentType: "application/json",
    body: job("running", { done: 600, total: 1812 }) }));
  await page.route("**/web/api/admin/merge", (r) => r.fulfill({ contentType: "application/json", body: job("done", {
    done: 1812, total: 1812, summary: { ...preview, merged: 1812, duplicates: 0, boxes: 2950, embeddings: 2950,
      needs_models: 0, changed_meanwhile: 0, cameras_added: [], properties_added: [] } }) }));
  await bk.locator("#mgfile").setInputFiles({ name: "forecast-backup-20261220-120000.tar.gz.enc",
    mimeType: "application/octet-stream", buffer: Buffer.from("made-up, never sent") });
  await bk.locator("#mgpass").fill(DEMO_PW);
  await shot("settings-merge-file", bk.locator("#mgform"));
  await bk.locator("#mggo").click();
  await bk.locator("#mgpreview:not([hidden])").waitFor();
  await shot("settings-merge-preview", bk.locator("#mgform"));
  await bk.locator("#mgyes").click();
  await bk.locator("#mgmsg progress").waitFor();
  await shot("settings-merge-progress", bk.locator("#mgform"));
  await bk.locator("#mgmsg.okmsg").waitFor({ timeout: 10000 });
  await shot("settings-merge-done", bk.locator("#mgform"));
  await page.unroute("**/web/api/admin/merge/check");
  await page.unroute("**/web/api/admin/merge/apply");
  await page.unroute("**/web/api/admin/merge");
  await page.goto(base + "/#week");                 // leave the page, and its wait for a restart that won't come

  // dark theme, for the README; the messages left from the backup and restore shots closed first
  await page.goto(base + "/#week");
  await page.locator("#toasts .toast .toastx").evaluateAll((xs) => xs.forEach((x) => x.click()));
  await page.waitForFunction(() => !document.querySelector("#toasts .toast"), null, { timeout: 5000 });
  await page.click("#theme");
  await page.locator("#weekgrid table, #weeklist .wa").first().waitFor();
  await settle();
  await page.evaluate(() => window.scrollTo(0, 0));
  await shot("web-report-dark");
  // the season log in the dark: its calendar, a busy day opened with its photos
  await page.locator("#log").scrollIntoViewIfNeeded();
  await page.click('#logview [data-view="calendar"]');
  await busyDay(page);
  await page.waitForFunction(() => !document.querySelector("#daycard .frame.busy"), null, { timeout: 15000 });
  await settle();
  await shot("web-season-log-dark", page.locator("#log"));
  await page.click("#theme");   // leave the (throwaway) profile in light mode

  await ctx.close();

  // the owner's page at phone size (390 px, 2x, a fresh throwaway context): the top of the report
  const browser = await chromium.launch({ headless: true });
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true,
    hasTouch: true, colorScheme: "light", timezoneId: "America/Denver", locale: "en-US" });
  await phone.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const pp = await phone.newPage();
  await pp.goto(base + "/");
  await pp.fill("#token", token);
  await pp.click("#loginform button[type=submit]");
  await pp.locator("#weekgrid table, #weeklist .wa").first().waitFor();
  await pp.waitForLoadState("networkidle");
  await pp.waitForTimeout(400);
  await pp.screenshot({ path: `${out}/web-report-phone.png`, animations: "disabled" });
  // a touch screen's week grid: tomorrow's row tapped opens its hours as big blocks; one hour's words open
  await pp.locator("#weekgrid tbody tr[data-d], #weeklist [data-wd]").nth(1).tap();
  await pp.locator("#weekday [data-hb], #weekday .dffacts").first().waitFor();
  if (await pp.locator("#weekday [data-hb]").count()) await pp.locator("#weekday [data-hb]").nth(1).tap();
  await pp.waitForTimeout(300);
  await pp.locator("#week .wkcard").screenshot({ path: `${out}/web-week-day-phone.png`, animations: "disabled", style: "nav.tabs{position:static !important}" });
  await browser.close();
}

main().catch((e) => { console.error(e); process.exit(1); });
