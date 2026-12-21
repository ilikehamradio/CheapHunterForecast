// Takes the documentation screenshots. Run through shoot.sh, which starts a demo server first:
//   node shoot.cjs BASE_URL ADMIN_TOKEN OUT_DIR PROFILE_DIR WORK_DIR
// Uses a fresh, throwaway Chromium profile and talks only to BASE_URL (a local demo server). The cloud-storage
// wizard is shown in its local states only: no sign-in is ever started.
const { chromium } = require("playwright");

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
    // refuse to save a shot that shows the temporary folder (it holds the local user's home path)
    const leak = await page.evaluate((w) => document.body.innerText.includes(w)
      || [...document.querySelectorAll("input")].some((i) => i.value.includes(w)), work);
    if (leak) throw new Error(`${name}: the page shows the work folder path`);
    // An element taller than the viewport is captured while scrolled, and the sticky tab bar would be drawn
    // across it: element shots get the tab bar back in the normal flow, just for the capture.
    await (el || page).screenshot({ path: `${out}/${name}.png`, animations: "disabled",
      style: el ? "nav.tabs{position:static !important}" : undefined });
  };
  const card = (title) => page.locator("#setgrid > .card").filter({ has: page.locator(`h3:text-is("${title}")`) });
  const settle = () => page.waitForLoadState("networkidle").then(() => page.waitForTimeout(400));
  // The demo server runs from a temporary folder: show the paths a Docker install has instead (/photos, /data).
  const scrub = () => page.evaluate((w) => {
    const swap = (t) => t.split(w + "/data/photos").join("/photos").split(w + "/models").join("/data/models")
      .split(w + "/data").join("/data").split(w).join("/data");
    const it = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = it.nextNode());) if (n.nodeValue.includes(w)) n.nodeValue = swap(n.nodeValue);
    document.querySelectorAll("input").forEach((i) => { if (i.value.includes(w)) i.value = swap(i.value); });
  }, work);

  // ---------------------------------------------------------------- sign-in screen
  await page.goto(base + "/");
  await page.locator("#token").waitFor();
  await shot("web-sign-in", page.locator("#login"));

  await page.fill("#token", token);
  await page.click("#loginform button[type=submit]");
  await page.locator("#app:not([hidden])").waitFor();
  await page.locator("#weekgrid table").waitFor();
  await settle();

  // ---------------------------------------------------------------- report
  await page.setViewportSize({ width: 1280, height: 1000 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await shot("web-report-hero");
  await shot("web-best-sits-and-week", page.locator("#week"));

  // the camera picker's custom tree (a native <select> list doesn't show in screenshots)
  await page.selectOption("#selpick", "custom");
  await page.locator("#selcustom:not([hidden])").waitFor();
  await page.evaluate(() => window.scrollTo(0, 0));
  const top = await page.locator("header.top").boundingBox();
  const tree = await page.locator("#selcustom").boundingBox();
  await page.screenshot({ path: `${out}/web-camera-picker.png`,
    clip: { x: 0, y: top.y - 8, width: 1280, height: tree.y + tree.height - top.y + 16 } });
  await page.click("#selcancel");

  // season log, with a busy day opened
  await page.locator("#log").scrollIntoViewIfNeeded();
  const busy = page.locator("#cal td.cd .cn").last();
  await busy.click();
  await settle();
  await shot("web-season-log", page.locator("#log"));
  await shot("web-patterns", page.locator("#patterns"));

  // ---------------------------------------------------------------- settings
  // The demo's model files are placeholders: the Detection models card is shown as an install with the release's
  // files would show it, answered inside the browser from the manifest (nothing is downloaded or checked).
  const mf = require("../../src/chforecast/models_manifest.json");
  await page.route("**/web/api/admin/models", (r) => r.fulfill({ contentType: "application/json", body: JSON.stringify({
    release: mf.release, title: mf.title, total_size: mf.files.reduce((a, f) => a + f.size, 0), installed: true,
    source: mf.base_url, hosts: mf.hosts, files: mf.files.map((f) => ({ ...f, state: "ok", partial: 0 })),
    job: { state: "idle" }, detector_installed: true, classifier: "Classifier", models_dir: "/data/models" }) }));
  await page.goto(base + "/#settings");
  await page.locator("#srccard dl").waitFor();
  await page.locator("#server dl").waitFor();
  await page.locator("#share form#newshare").waitFor();
  await page.locator("#config form").waitFor();
  await settle();
  await scrub();
  // the demo runs with WEATHER_ENABLED=false (no network); show the default, on
  await page.locator('#setform [name="weather_enabled"]').check();

  await shot("settings-photo-source", card("Photo source"));
  await shot("settings-properties", card("Properties"));
  await shot("settings-cameras", card("Cameras"));
  await page.locator("#species .spcheck").waitFor();
  await page.locator('#species input[value="bear"]').uncheck();     // shown unticked, not saved
  await page.locator('#species input[value="elk"]').uncheck();
  await shot("settings-species", card("Animals in your area"));
  await shot("settings-feeder", card("Feeder"));
  await shot("settings-visits", card("Visits to the spot"));
  await shot("settings-pairing", card("Pair CheapHunter (admin)"));
  await shot("settings-server-status", card("Server"));
  await shot("settings-server-settings", card("Server settings"));
  await page.locator("#mdcard details summary").click();
  await shot("settings-models", card("Detection models"));
  await page.unroute("**/web/api/admin/models");

  // share keys: the activity notice shows when the scope is ticked on the new-key form
  const nf = page.locator("#newshare");
  await nf.locator('input[name=label]').fill("Hunting buddy 2");
  await nf.locator('[name=scope][value="activity"]').check();
  await shot("settings-share-keys", card("Share read-only access"));
  await nf.locator("button[type=submit]").click();
  await page.locator("#newkey .banner").waitFor();
  // the demo server made a real (throwaway) key: show an obviously made-up one instead
  await page.evaluate((k) => { document.querySelector("#newkey code.tok").textContent = k; }, FAKE_SHARE_KEY);
  await shot("settings-new-share-key", page.locator("#newkey .banner"));

  // cloud storage wizard, local states only. Clicking a provider just shows its form; "Start sign-in" is never
  // pressed. Step 2 is revealed in the page without contacting anyone, with a dummy button in place of the link.
  await page.click('[data-oauth="dropbox"]');
  await page.locator("#oastart").waitFor();
  await shot("settings-cloud-dropbox-start", page.locator("#srcwizard .card"));
  await page.evaluate(() => {
    document.getElementById("oastart").hidden = true;
    document.getElementById("oastep2").hidden = false;
    document.getElementById("oalink").innerHTML = '<a class="btn primary" href="#" onclick="return false">Open the Dropbox sign-in page</a>';
  });
  await shot("settings-cloud-dropbox-finish", page.locator("#srcwizard .card"));
  await page.click('[data-oauth="drive"]');
  await page.locator("#oastart").waitFor();
  await shot("settings-cloud-drive-start", page.locator("#srcwizard .card"));
  // password and key forms: filled with example values only; "Test connection" is never pressed
  await page.click('[data-prov="nextcloud"]');
  await page.locator("#kform").waitFor();
  await page.fill('#kform [name="url"]', "https://cloud.example.com/remote.php/dav/files/hunter/");
  await page.fill('#kform [name="user"]', "hunter");
  await shot("settings-cloud-nextcloud", page.locator("#srcwizard .card"));
  // SFTP's fingerprint step: the host-key request is answered in the page with a made-up key, no server is asked
  await page.route("**/web/api/admin/sources/sftp/hostkey", (r) => r.fulfill({ contentType: "application/json",
    body: JSON.stringify({ host: "nas.example.lan", port: 22, key_type: "ssh-ed25519", fingerprint: FAKE_FINGERPRINT }) }));
  await page.click('[data-prov="sftp"]');
  await page.locator("#kform").waitFor();
  await page.fill('#kform [name="host"]', "nas.example.lan");
  await page.fill('#kform [name="user"]', "trailcam");
  await page.click("#ksubmit");
  await page.locator("#hkok").waitFor();
  await shot("settings-cloud-sftp-fingerprint", page.locator("#srcwizard .card"));
  // plain FTP to a home-network address: the milder warning and the tick box (asked of the local demo server only)
  await page.click('[data-prov="ftp"]');
  await page.locator("#kform").waitFor();
  await page.fill('#kform [name="host"]', "192.168.1.20");
  await page.selectOption('#kform [name="security"]', "none");
  await page.locator("#plainbox:not([hidden])").waitFor();
  await shot("settings-cloud-ftp-plain", page.locator("#srcwizard .card"));
  await page.click("#kcancel");

  // dark theme, for the README
  await page.goto(base + "/#week");
  await page.click("#theme");
  await page.locator("#weekgrid table").waitFor();
  await settle();
  await page.evaluate(() => window.scrollTo(0, 0));
  await shot("web-report-dark");
  await page.click("#theme");   // leave the (throwaway) profile in light mode

  await ctx.close();
}

main().catch((e) => { console.error(e); process.exit(1); });
