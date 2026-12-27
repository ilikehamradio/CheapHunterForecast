// Screenshots of the first-run setup, at phone size. Run through shoot.sh, which starts a second, unclaimed demo
// server for it:
//   node setup.cjs BASE_URL SETUP_CODE OUT_DIR WORK_DIR
// /setup opens the setup screen of the new pages (/next/setup, built from the CheapHunter app: tools/build_next_ui.sh),
// as it does in the released image, so that's the one shown. (/setup?old=1, the older wizard, is only layout-checked.)
// Fresh, throwaway Chromium contexts that may only reach BASE_URL (a local demo server). Location: the docs' demo
// spot on public land (tools/screenshots/README.md). Address: an example home-network address.
const { chromium } = require("playwright");
const { HOME, fit, routeSetupInfo } = require("./setup_shots.cjs");
require("./allsec.cjs")(chromium);   // every Settings section on one page (one at a time is checked in layout.cjs)

const [base, code, out, work] = process.argv.slice(2);
const PHONE = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true };
const DESKTOP = { viewport: { width: 1280, height: 860 }, deviceScaleFactor: 1 };
const t = (name) => `[data-test="${name}"]`;

async function context(browser, size, extra) {
  const ctx = await browser.newContext({ ...size, colorScheme: "light", timezoneId: "America/Denver", locale: "en-US", ...extra });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  await routeSetupInfo(ctx);   // an example home-network address, never this computer's own
  return ctx;
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  const leaks = (page) => page.evaluate((w) => document.body.innerText.includes(w)
    || [...document.querySelectorAll("input")].some((i) => i.value.includes(w)), work);
  const settle = (page) => page.waitForLoadState("networkidle").then(() => page.waitForTimeout(500));
  // the whole question, however long, without the empty page below
  const shot = async (page, name, part = t("setup")) => {
    await settle(page);
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    const back = await fit(page, part);
    if (await leaks(page)) throw new Error(`${name}: the page shows the work folder path`);
    await page.screenshot({ path: `${out}/${name}.png`, animations: "disabled" });
    await back();
    console.log("  shot", name);
  };

  // From the home network, no code: the demo server sits on 127.0.0.1, so pretend to be a proxy passing on a
  // home-network client (127.0.0.1 is a trusted proxy by default). Only looked at, never pressed.
  let ctx = await context(browser, PHONE, { extraHTTPHeaders: { "X-Forwarded-For": "192.168.50.20" } });
  let page = await ctx.newPage();
  await page.goto(base + "/");
  await page.locator(t("setup-claim-home")).waitFor();
  await shot(page, "setup-home-network");
  await ctx.close();

  // With the setup link, on a phone, through to the end
  ctx = await context(browser, PHONE);
  page = await ctx.newPage();
  const next = () => page.click(t("setup-next"));
  await page.goto(`${base}/setup?code=${code}`);
  await page.locator(t("setup-code")).waitFor();
  if (!page.url().includes("/next/setup")) throw new Error("the setup link didn't open the new setup: run tools/build_next_ui.sh first");
  await shot(page, "setup-code");
  await page.click(t("setup-claim"));
  await page.locator(t("setup-spot")).waitFor();
  await page.fill(t("setup-spot"), "33.30, -108.45");
  await shot(page, "setup-location");
  await page.click(t("setup-restore"));                    // "Restore a backup instead": only looked at, then back
  await page.waitForURL(/settings\/backup/);
  await page.locator("ion-page:not(.ion-page-hidden) input[type=file], .ion-page:not(.ion-page-hidden) input[type=file]").first().waitFor({ state: "attached" });
  await settle(page);
  await page.screenshot({ path: `${out}/setup-restore.png`, animations: "disabled" });
  await page.goto(base + "/setup");
  await page.locator(t("setup-spot")).waitFor();
  await page.fill(t("setup-spot"), "33.30, -108.45");
  await next();
  await page.locator(t("setup-zone")).waitFor();
  await shot(page, "setup-timezone");
  await next();
  await page.locator(t("setup-phone-shown")).waitFor();    // "Only at home", picked, with the address it found
  await shot(page, "setup-address");
  await page.click(t("setup-phone-away"));                 // the other choice, with a plain-http address and its warning
  await page.fill(t("setup-phone-address"), "http://forecast.example.com");
  await page.locator(t("setup-phone-note")).waitFor();
  await shot(page, "setup-address-anywhere");
  await page.click(t("setup-phone-home"));
  // the photos step on a new server with no photos yet: the photo check is answered inside the browser with an
  // empty folder (nothing is changed); then Back and Continue show the demo photos
  await page.route("**/web/api/admin/sources/test", (r) => r.fulfill({ contentType: "application/json",
    body: JSON.stringify({ ok: true, photos: 0, cameras: {} }) }));
  await next();
  await page.locator(t("setup-way-upload")).waitFor();
  await shot(page, "setup-photos-empty");
  await page.unroute("**/web/api/admin/sources/test");
  await page.click(t("setup-back"));
  await page.locator(t("setup-phone-shown")).waitFor();
  await next();
  await page.locator(t("setup-found")).waitFor({ timeout: 300000 });   // as long as the page itself waits
  await shot(page, "setup-photos");
  await next();
  await page.locator(t("setup-animal-bear")).waitFor();
  await page.locator(t("setup-animal-bear")).uncheck();    // two unchecked, to show how it looks
  await page.locator(t("setup-animal-elk")).uncheck();
  await shot(page, "setup-species");
  // The models step: as it is (no models, the Download button), then mid-download and ready without any download at
  // all: the page's model status calls are answered inside the browser with made-up progress (the demo server never
  // contacts GitHub, and Download is never pressed).
  await next();
  await page.locator(t("setup-download")).waitFor();
  await shot(page, "setup-models");
  const det = 80240969, emb = 309322239, row = (name, size, state) => ({ name, size, sha256: "0".repeat(64), what: name, state, partial: 0 });
  const models = (ready) => (r) => r.fulfill({ contentType: "application/json", body: JSON.stringify({
    total_size: det + emb, installed: ready, detector_installed: ready, classifier: ready ? "BioCLIP" : "Unclassified", embedder: { id: "bioclip2", name: "BioCLIP 2" },
    files: [row("megadetector.onnx", det, ready ? "ok" : "missing"), row("embedder-bioclip2.onnx", emb, ready ? "ok" : "missing")],
    job: ready ? { state: "done", files: {}, error: null } : { state: "running", error: null, files: {
      "megadetector.onnx": { done: det, total: det, state: "installed" }, "embedder-bioclip2.onnx": { done: 121e6, total: emb, state: "downloading" } } } }) });
  for (const [name, ready] of [["setup-models-progress", false], ["setup-models-ready", true]]) {
    await page.route("**/web/api/admin/models", models(ready));
    await page.click(t("setup-back"));
    await page.locator(t("setup-animal-bear")).waitFor();
    await next();
    await page.locator(t("setup-models")).filter({ hasText: ready ? "can spot animals" : "" }).waitFor();
    if (!ready) await page.locator(t("setup-models-going")).waitFor();
    await shot(page, name);
    await page.unroute("**/web/api/admin/models");
  }
  await next();
  await page.locator(t("setup-key")).waitFor();
  if (!(await page.locator(t("setup-finish")).isDisabled())) throw new Error("setup-done: Open my forecast works before the key is saved");
  await shot(page, "setup-done");
  await page.check(t("setup-key-saved"));                  // "I saved my key somewhere safe": Open my forecast works now
  await page.click(t("setup-finish"));
  // setup ends on This week in the new pages: what a new owner sees first (no models yet, photos waiting)
  await page.waitForURL(/\/next\/forecast/);
  await settle(page);
  await page.waitForTimeout(1500);
  await page.evaluate(([from, to]) => {   // the note under the forecast names the server: the example address, not this demo's
    const it = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = it.nextNode());) if (n.nodeValue.includes(from)) n.nodeValue = n.nodeValue.split(from).join(to);
  }, [base, `http://${HOME}`]);
  if (await leaks(page)) throw new Error("setup-finished: the page shows the work folder path");
  await page.screenshot({ path: `${out}/setup-finished.png`, animations: "disabled" });
  const state = await ctx.storageState();
  await ctx.close();

  // The server's own address opens the older pages: the same new server there, on a computer, and the two Settings
  // cards a new owner needs next: Detection models (Download never pressed) and pairing, with its plain-http note.
  ctx = await context(browser, DESKTOP, { storageState: state });
  page = await ctx.newPage();
  await page.goto(base + "/");
  await page.locator("#app:not([hidden])").waitFor();
  await page.locator("#banners .banner, #banners .startcard").first().waitFor();   // a new server: the Getting started card
  await settle(page);
  await page.evaluate(() => window.scrollTo(0, 0));
  if (await leaks(page)) throw new Error("web-new-server: the page shows the work folder path");
  await page.screenshot({ path: `${out}/web-new-server.png`, animations: "disabled" });
  const card = (title) => page.locator("#setgrid .scard").filter({ has: page.locator(`h3:text-is("${title}")`) });
  await page.goto(base + "/#settings");
  await page.locator('#mdcard button[data-m="download"]').waitFor();
  await page.locator("#pair dl").waitFor({ state: "attached" });
  await page.evaluate(() => { document.getElementById("pairaddr").open = true; });   // the address and its http note
  await settle(page);
  await page.evaluate((w) => {   // temporary demo paths as a Docker install shows them
    const it = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = it.nextNode());) if (n.nodeValue.includes(w)) n.nodeValue = n.nodeValue.split(w + "/setup-models").join("/data/models").split(w + "/data/photos").join("/photos").split(w).join("/data");
  }, work);
  if (await leaks(page)) throw new Error("settings: the page shows the work folder path");
  const elshot = (name, el) => el.screenshot({ path: `${out}/${name}.png`, animations: "disabled", style: "nav.tabs{position:static !important}" });
  await elshot("settings-models-download", card("Detection models"));
  await elshot("settings-pairing-http", card("Connect your phone (CheapHunter app)"));
  await ctx.close();
  await browser.close();
}

main().catch((e) => { console.error(e); process.exit(1); });
