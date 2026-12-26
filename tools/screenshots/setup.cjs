// Screenshots of the first-run setup wizard, at phone size and desktop size. Run through shoot.sh, which starts a
// second, unclaimed demo server for it:
//   node setup.cjs BASE_URL SETUP_CODE OUT_DIR PROFILE_DIR WORK_DIR
// Fresh, throwaway Chromium contexts that may only reach BASE_URL (a local demo server). Location: the docs' demo
// spot on public land (tools/screenshots/README.md). Address: an example home-network address.
const { chromium } = require("playwright");
require("./allsec.cjs")(chromium);   // every Settings section on one page (one at a time is checked in layout.cjs)

const [base, code, out, profile, work] = process.argv.slice(2);
const PHONE = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true };
const DESKTOP = { viewport: { width: 1280, height: 860 }, deviceScaleFactor: 1 };

async function context(browser, size, extra) {
  const ctx = await browser.newContext({ ...size, colorScheme: "light", timezoneId: "America/Denver", locale: "en-US", ...extra });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  // the address step's "Only at home" address: an example home-network address on the Docker install's port, never
  // this computer's own (the demo server runs on 127.0.0.1, so the wizard would show what it finds for itself)
  await ctx.route("**/web/api/setup/info", async (r) => {
    const res = await r.fetch(), j = await res.json();
    j.home_addresses = ["192.168.1.50"];
    if (!j.public_url) j.public_url = "http://192.168.1.50:8911";
    await r.fulfill({ response: res, json: j });
  });
  return ctx;
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  const shot = async (page, name) => {
    const leak = await page.evaluate((w) => document.body.innerText.includes(w)
      || [...document.querySelectorAll("input")].some((i) => i.value.includes(w)), work);
    if (leak) throw new Error(`${name}: the page shows the work folder path`);
    // the card and the theme button above it, without the empty page below
    const vp = page.viewportSize(), full = await page.evaluate(() => document.documentElement.scrollHeight);
    if (full > vp.height) await page.setViewportSize({ width: vp.width, height: full });   // all of a long card
    const box = await page.locator("#setup").boundingBox();
    const vw = vp.width, pad = vw < 600 ? 0 : 40;
    const x = Math.max(0, box.x - pad), w = Math.min(vw - x, box.width + 2 * pad);
    await page.screenshot({ path: `${out}/${name}.png`, animations: "disabled", fullPage: true,
      clip: { x, y: 0, width: w, height: box.y + box.height + 16 } });
    await page.setViewportSize(vp);
  };
  const settle = (page) => page.waitForLoadState("networkidle").then(() => page.waitForTimeout(300));
  // After the address step: on a Raspberry Pi, or with a drive at /drive, the wizard first asks about an external
  // drive ("Use an external drive for photos"); it's skipped here (setup-storage comes from storage.cjs). Then the
  // photos step, which first says "Looking for photos…" while the server lists the folder: that can take a while
  // on a busy computer, so the wait allows what the page itself allows (300 s), and a stop says what was on screen.
  const toPhotos = async (page, ready) => {
    const drive = page.locator("#setup h2:text-is('Use an external drive for photos')");
    const photos = page.locator(ready);
    try {
      await drive.or(photos).first().waitFor({ timeout: 60000 });
      if (await drive.isVisible()) {
        await page.locator("#setup .spin").waitFor({ state: "detached", timeout: 60000 });
        await page.click("#snext");
      }
      await photos.first().waitFor({ timeout: 300000 });
    } catch (e) {
      const text = await page.locator("#setup").innerText().catch(() => "");
      throw new Error(`the photos step didn't show ${ready}. On screen:\n${text}\n${e.message}`);
    }
  };
  const scrub = (page) => page.evaluate((w) => {   // temporary demo paths as a Docker install shows them
    const it = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = it.nextNode());) if (n.nodeValue.includes(w)) n.nodeValue = n.nodeValue.split(w + "/setup-models").join("/data/models").split(w + "/data/photos").join("/photos").split(w).join("/data");
  }, work);

  // From the home network, no code: the demo server sits on 127.0.0.1, so pretend to be a proxy passing on a
  // home-network client (127.0.0.1 is a trusted proxy by default). Only looked at, never pressed.
  let ctx = await context(browser, PHONE, { extraHTTPHeaders: { "X-Forwarded-For": "192.168.1.20" } });
  let page = await ctx.newPage();
  await page.goto(base + "/");
  await page.locator("#setup:not([hidden]) #sclaim").waitFor();
  await settle(page);
  await shot(page, "setup-home-network");
  await ctx.close();

  // With the setup link, on a phone, through to the end
  ctx = await context(browser, PHONE);
  page = await ctx.newPage();
  await page.goto(`${base}/setup?code=${code}`);
  await page.locator("#scode").waitFor();
  await settle(page);
  await shot(page, "setup-code");
  await page.click("#sclaim");
  await page.locator("#slat").waitFor();
  await page.fill("#slat", "33.30");
  await page.fill("#slon", "-108.45");
  await shot(page, "setup-location");
  await page.click("#srestore");                    // "Restore a backup instead": only looked at, then back
  await page.locator("#rsfilebtn").waitFor();
  await shot(page, "setup-restore");
  await page.click("#sback2");
  await page.locator("#slat").waitFor();
  await page.fill("#slat", "33.30");
  await page.fill("#slon", "-108.45");
  await page.click("#snext");
  await page.locator("#stz").waitFor();
  await page.fill("#stzq", "denver");
  await page.waitForTimeout(200);
  await shot(page, "setup-timezone");
  await page.click("#snext");
  await page.locator("#shomeaddr").waitFor();       // "Only at home", picked, with the address it found
  await settle(page);
  await shot(page, "setup-address");
  await page.click('[data-where="anywhere"]');      // the other choice: the address box, the guide link, the warnings
  await page.fill("#surl", "http://forecast.example.com");
  await page.waitForTimeout(700);
  await settle(page);
  await shot(page, "setup-address-anywhere");
  await page.click('[data-where="home"]');
  // the photos step on a new server with no photos yet: the photo check is answered inside the browser with an
  // empty folder (nothing is changed), then Check again shows the demo photos
  await page.route("**/web/api/admin/sources/test", (r) => r.fulfill({ contentType: "application/json",
    body: JSON.stringify({ ok: true, photos: 0, cameras: {} }) }));
  await page.click("#snext");
  await toPhotos(page, "#setup .setupways");
  await settle(page);
  await shot(page, "setup-photos-empty");
  await page.unroute("**/web/api/admin/sources/test");
  await page.click("#sagain");
  await toPhotos(page, "#setup .cams");
  await settle(page);
  await scrub(page);
  await shot(page, "setup-photos");
  await page.click("#snext");
  await page.locator("#setup .spcheck").waitFor();
  await page.locator('#setup input[value="bear"]').uncheck();        // two unchecked, to show how it looks
  await page.locator('#setup input[value="elk"]').uncheck();
  await shot(page, "setup-species");
  // The models step: as it is (no models, the Download button), then mid-download without any download at all: the
  // page's model status calls are answered inside the browser with made-up progress (the demo server never
  // contacts GitHub, and Download is never pressed).
  await page.click("#snext");
  await page.locator("#setup h2:text-is('Animal detection')").waitFor();
  await page.locator('#setup button[data-m="download"]').waitFor();
  await scrub(page);
  await shot(page, "setup-models");
  let done = 170e6;
  const det = 80240969, emb = 344948909;
  await page.route("**/web/api/admin/models", (r) => {
    done = Math.min(det + emb - 1, done + 2e6);
    const files = { "megadetector.onnx": { done: det, total: det, state: "installed" },
      "embedder.onnx": { done: done - det, total: emb, state: "downloading" } };
    r.fulfill({ contentType: "application/json", body: JSON.stringify({
      release: "models-v1", title: "Detection models v1", total_size: det + emb, installed: false,
      source: "https://github.com/ilikehamradio/CheapHunterForecast/releases/download/models-v1",
      hosts: ["github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"],
      files: [{ name: "megadetector.onnx", size: det, sha256: "0".repeat(64), what: "MegaDetector v6", state: "missing", partial: 0 },
        { name: "embedder.onnx", size: emb, sha256: "0".repeat(64), what: "BioCLIP image encoder", state: "missing", partial: 0 }],
      job: { state: "running", files, error: null }, detector_installed: false, classifier: "Unclassified",
      models_dir: "/data/models" }) });
  });
  await page.click("#sback");
  await page.click("#snext");
  await page.locator("#setup progress").waitFor();
  await page.waitForFunction(() => /about .* left/.test(document.querySelector("#setup").innerText), null, { timeout: 20000 });
  await scrub(page);
  await shot(page, "setup-models-progress");
  await page.unroute("**/web/api/admin/models");
  await page.click("#snext");
  await page.locator("#stok").waitFor();
  await settle(page);
  if (!(await page.locator("#snext").isDisabled())) throw new Error("setup-done: Open my forecast works before the key is saved");
  await shot(page, "setup-done");

  // desktop size, signed in already: the first and last steps
  const state = await ctx.storageState();
  await ctx.close();
  ctx = await context(browser, DESKTOP, { storageState: state });
  page = await ctx.newPage();
  await page.goto(base + "/setup");
  await page.locator("#slat").waitFor();
  await page.fill("#slat", "33.30");
  await page.fill("#slon", "-108.45");
  await settle(page);
  await shot(page, "setup-desktop-location");
  await page.click("#snext");
  for (const step of ["#stz", "#swhere"]) { await page.locator(step).waitFor(); await page.click("#snext"); }
  await toPhotos(page, "#setup .cams, #setup #sagain");
  await page.click("#snext");
  await page.locator("#setup .spcheck").waitFor();
  await page.click("#snext");
  await page.locator("#setup h2:text-is('Animal detection')").waitFor();
  await page.click("#snext");
  await page.locator("#stok").waitFor();
  await settle(page);
  await shot(page, "setup-desktop-done");
  await page.check("#ssaved");                      // "I saved my key somewhere safe": Open my forecast works now

  // What a brand-new server looks like right after setup (no models yet, photos waiting), and the two Settings cards
  // a new owner needs next: Detection models (Download never pressed) and pairing, with its plain-http warning.
  const work_ = (p) => p.evaluate((w) => document.body.innerText.includes(w), work);
  await page.click("#snext");
  await page.locator("#app:not([hidden])").waitFor();
  await page.locator("#banners .banner, #banners .startcard").first().waitFor();   // a new server: the Getting started card (no models banner beside it)
  await settle(page);
  await page.evaluate(() => window.scrollTo(0, 0));
  if (await work_(page)) throw new Error("web-new-server: the page shows the work folder path");
  await page.screenshot({ path: `${out}/web-new-server.png`, animations: "disabled" });
  const card = (title) => page.locator("#setgrid .scard").filter({ has: page.locator(`h3:text-is("${title}")`) });
  await page.goto(base + "/#settings");
  await page.locator('#mdcard button[data-m="download"]').waitFor();
  await page.locator("#pair dl").waitFor({ state: "attached" });
  await page.evaluate(() => { document.getElementById("pairaddr").open = true; });   // the address and its http note
  await settle(page);
  await scrub(page);
  if (await work_(page)) throw new Error("settings: the page shows the work folder path");
  const elshot = (name, el) => el.screenshot({ path: `${out}/${name}.png`, animations: "disabled", style: "nav.tabs{position:static !important}" });
  await elshot("settings-models-download", card("Detection models"));
  await elshot("settings-pairing-http", card("Connect your phone (CheapHunter app)"));
  await ctx.close();
  await browser.close();
}

main().catch((e) => { console.error(e); process.exit(1); });
