// Layout check: nothing in a Settings card or the setup wizard may stick out past its card, and no two buttons may
// touch (side by side or wrapped), at phone, tablet and
// desktop widths, with every photo-source form open in turn. Run through shoot.sh (or SHOTS_LAYOUT_ONLY=1
// shoot.sh, which only checks), which starts the demo servers first:
//   node layout.cjs BASE_URL ADMIN_TOKEN SETUP_URL SETUP_CODE
// Fresh, throwaway Chromium contexts that may only reach the local demo servers. Nothing is submitted to a
// provider: forms are only opened, and the SFTP host-key answer is made up inside the page.
const { chromium } = require("playwright");
const { routePicker, unroutePicker } = require("./picker_demo.cjs");

const [base, token, setupBase, code] = process.argv.slice(2);
const WIDTHS = [360, 768, 970, 1280];
const FAKE_FINGERPRINT = "SHA256:EXAMPLEmadeUpFingerprintForTheDocs0000000000";
const LONG = "x".repeat(140);                      // a long unbroken value, like a pasted URL or key

// Runs in the page: every visible element under each box must stay inside it, unless an ancestor in between
// scrolls (overflow-x auto/scroll/hidden) and so keeps it in. The page itself must not scroll sideways.
function inPage(sel) {
  const bad = [];
  const name = (el) => el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (el.className && typeof el.className === "string" ? "." + el.className.trim().split(/\s+/).join(".") : "")
    + (el.name ? "[name=" + el.name + "]" : "");
  for (const box of document.querySelectorAll(sel)) {
    if (!box.offsetParent && getComputedStyle(box).position !== "fixed") continue;
    const b = box.getBoundingClientRect(), title = (box.querySelector("h3,h2") || box).textContent.trim().slice(0, 40);
    const p = box.parentElement.getBoundingClientRect();   // and the card itself inside its column or the page
    if (b.right > Math.min(p.right, innerWidth) + 1 || b.left < Math.max(p.left, 0) - 1)
      bad.push(`"${title}": the card spans ${Math.round(b.left)}..${Math.round(b.right)}, its container ${Math.round(p.left)}..${Math.round(p.right)}, window 0..${innerWidth}`);
    const out = new Set();                         // report only the outermost element that sticks out
    for (const el of box.querySelectorAll("*")) {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      let skip = false;
      for (let a = el.parentElement; a && a !== box; a = a.parentElement)
        if (out.has(a) || getComputedStyle(a).overflowX !== "visible") { skip = true; break; }
      if (skip) continue;
      if (r.right > b.right + 1 || r.left < b.left - 1) {
        out.add(el);
        bad.push(`"${title}": ${name(el)} spans ${Math.round(r.left)}..${Math.round(r.right)}, card ${Math.round(b.left)}..${Math.round(b.right)}`);
      }
    }
  }
  // buttons next to each other (side by side, or one wrapped under the other) need a gap between them
  for (const box of document.querySelectorAll(sel)) {
    const title = (box.querySelector("h3,h2") || box).textContent.trim().slice(0, 40);
    const seen = (el) => {                         // the part of el not clipped by a scrolling ancestor, or null
      const r = el.getBoundingClientRect();
      let { left, right, top, bottom } = r;
      for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
        const cs = getComputedStyle(a);
        if (cs.overflowX === "visible" && cs.overflowY === "visible") continue;
        const q = a.getBoundingClientRect();
        left = Math.max(left, q.left); right = Math.min(right, q.right); top = Math.max(top, q.top); bottom = Math.min(bottom, q.bottom);
      }
      return right - left > 1 && bottom - top > 1 ? { left, right, top, bottom } : null;
    };
    const bs = [...box.querySelectorAll("button, .btn")].filter((el) => el.checkVisibility({ visibilityProperty: true })).map((el) => [el, seen(el)]).filter(([, r]) => r);
    for (let i = 0; i < bs.length; i++) for (let j = i + 1; j < bs.length; j++) {
      const [x, a] = bs[i], [y, c] = bs[j];
      if (x.contains(y) || y.contains(x)) continue;
      const hgap = Math.max(c.left - a.right, a.left - c.right), vgap = Math.max(c.top - a.bottom, a.top - c.bottom);
      if (Math.max(hgap, vgap) < 4)
        bad.push(`"${title}": buttons "${x.textContent.trim().slice(0, 30)}" and "${y.textContent.trim().slice(0, 30)}" touch (gap ${Math.round(Math.max(hgap, vgap))} px)`);
    }
  }
  const sw = document.documentElement.scrollWidth;
  if (sw > innerWidth + 1) bad.push(`page scrolls sideways: ${sw} px wide in a ${innerWidth} px window`);
  return [...new Set(bad)].slice(0, 12);
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  const problems = [];
  let setupState = null;
  const check = async (page, what, sel) => {
    await page.waitForTimeout(150);
    for (const p of await page.evaluate(inPage, sel)) problems.push(`${page.viewportSize().width} px, ${what}: ${p}`);
    if (process.env.LAYOUT_SHOTS) {                // for looking at: the box that was checked, or the Photo source card
      const el = sel === "#setup" ? page.locator("#setup") : page.locator("#srccard").locator("xpath=..");
      await el.screenshot({ path: `${process.env.LAYOUT_SHOTS}/${page.viewportSize().width}-${what.replace(/[^a-z0-9]+/gi, "_")}.png` });
    }
  };
  for (const width of WIDTHS) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) || r.request().url().startsWith(setupBase) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.route("**/web/api/admin/sources/sftp/hostkey", (r) => r.fulfill({ contentType: "application/json",
      body: JSON.stringify({ host: "nas.example.lan", port: 22, key_type: "ssh-ed25519", fingerprint: FAKE_FINGERPRINT }) }));
    await page.goto(base + "/");
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.goto(base + "/#settings");
    await page.locator("#srccard dl").waitFor();
    await page.locator("#config form").waitFor();
    await page.locator("#species .spcheck").waitFor();
    await page.waitForLoadState("networkidle");
    const cards = "#setgrid > .card";
    await check(page, "Settings", cards);
    await page.click("#showtok");                    // the admin token shown: long, so it wraps
    await check(page, "Settings, token shown", cards);
    await page.click("#showtok");
    const chooser = async () => {
      await page.waitForLoadState("networkidle");
      if (!(await page.locator("#chooser").count())) await page.click("#srcadd");
      await page.locator("#chooser").waitFor();
    };
    await chooser();
    await check(page, "storage picker", cards);

    for (const k of await page.locator("[data-oauth]").evaluateAll((bs) => bs.map((b) => b.dataset.oauth))) {
      await chooser();
      await page.click(`[data-oauth="${k}"]`);
      await page.locator("#oastart").waitFor();
      await page.evaluate(() => document.querySelectorAll("#srcwizard details").forEach((d) => { d.open = true; }));
      await check(page, `sign-in ${k}`, cards);
      await page.evaluate(() => { document.getElementById("oastart").hidden = true; document.getElementById("oastep2").hidden = false; });
      await page.fill('#oafinish [name="url"]', "http://localhost:53682/?state=" + LONG);
      await check(page, `sign-in ${k}, step 2`, cards);
    }
    await chooser();
    for (const k of await page.locator("[data-prov]").evaluateAll((bs) => bs.map((b) => b.dataset.prov))) {
      await chooser();
      await page.click(`[data-prov="${k}"]`);
      await page.locator("#kform").waitFor();
      await check(page, k, cards);
      for (const inp of await page.locator('#kform input[type=text], #kform textarea').all()) await inp.fill("https://" + LONG);
      await check(page, `${k}, long values`, cards);
      if (k === "sftp" || k === "webdav") {       // a fresh form for the next steps
        await chooser();
        await page.click(`[data-prov="${k}"]`);
        await page.locator("#kform").waitFor();
      }
      if (k === "sftp") {
        await page.fill('#kform [name="host"]', "nas.example.lan");
        await page.fill('#kform [name="port"]', "22");
        await page.click("#ksubmit");
        await page.locator("#hkok").waitFor();
        await check(page, "sftp fingerprint", cards);
      }
      if (k === "webdav") {
        await page.fill('#kform [name="url"]', "http://192.168.1.20/photos/");
        await page.locator('#kform [name="url"]').press("Tab");
        await page.locator("#plainbox:not([hidden])").waitFor();
        await check(page, "http plain warning", cards);
      }
    }
    for (const [url, what] of [["https://cloud.example.com/s/" + LONG.slice(0, 40), "#ladd"],
      ["https://www.dropbox.com/scl/fo/" + LONG, "#lneeds"], ["https://drive.google.com/drive/folders/" + LONG, "#lneeds"],
      ["https://example.com/" + LONG, "#lneeds"]]) {
      await chooser();
      await page.click("[data-link]");
      await page.fill('#lcheck [name="url"]', url);
      await page.click("#lcheck button[type=submit]");
      await page.locator(what).waitFor();
      await check(page, `share link ${what}`, cards);
    }
    await chooser();
    // the folder picker, with made-up answers and long folder names (picker_demo.cjs): every state of it
    await routePicker(page, LONG);
    await page.reload();
    await chooser();
    await page.click('[data-pick="local"]');
    await page.locator("#picker .folderrow").waitFor();
    await check(page, "folder picker", cards);
    await page.click("#pktest");
    await page.locator("#pkwrap").waitFor();
    await check(page, "folder picker: did you mean", cards);
    await page.click("#pkinside");
    await page.locator("#pkchange").waitFor();
    await page.locator("#pkup").waitFor();
    await check(page, "folder picker: preview and keep results", cards);
    await unroutePicker(page);
    await routePicker(page, LONG, true);             // the same move, with cameras on two properties
    await page.reload();
    await chooser();
    await page.click('[data-pick="local"]');
    await page.locator("#picker .folderrow").waitFor();
    await page.click("#pktest");
    await page.locator("#pkwrap").waitFor();
    await page.click("#pkinside");
    await page.locator("#pkmixed").waitFor();
    if (!(await page.locator('input[name=pkremap][value="1"]').isDisabled())) problems.push("keep results not greyed out");
    await check(page, "folder picker: can't keep results", cards);
    await unroutePicker(page);
    await page.reload();
    await page.waitForLoadState("networkidle");
    // a connection this server no longer supports, and a sign-in to reconnect read-only (made up in the page)
    await page.route("**/web/api/admin/sources", async (r) => {
      const res = await r.fetch(), j = await res.json(), msg = (svc) => svc + " is no longer supported because this server only connects where you can give limited, cancellable access, or to your own hardware. Your photos already on this server stay. Switch to one of: " + LONG;
      j.source_problem = { service: "Dropbox", action: "remove", provider: "", message: msg("Dropbox") };
      j.remotes = [{ name: "dropbox" + LONG.slice(0, 20), type: "dropbox", connected: true, label: "Dropbox", detail: "", secret_set: true, current: true, folder: LONG.slice(0, 50),
        problem: j.source_problem },
        { name: "gd", type: "drive", connected: true, client_id: "", client_secret_set: false, label: "Google Drive",
          problem: { service: "Google Drive", action: "reconnect", provider: "drive", message: "Google Drive needs reconnecting (read-only): " + LONG } }];
      r.fulfill({ response: res, json: j });
    });
    await page.reload();
    await page.locator("#srcproblem").waitFor();
    await check(page, "no longer supported", cards);
    await page.unroute("**/web/api/admin/sources");
    await page.reload();
    await page.locator("#bkcard").waitFor();
    // Backup and restore: without a password (its warning), and the big confirm with a long file name. The
    // confirm's "Replace everything" is never pressed, and the made-up file never leaves the page.
    await page.locator("#bkcard").scrollIntoViewIfNeeded();
    await page.uncheck("#bkprotect");
    await check(page, "backup, no password", cards);
    await page.check("#bkprotect");
    await page.setInputFiles("#rsfile", { name: "forecast-backup-20261221-120000-" + LONG.slice(0, 60) + ".tar.gz.enc",
      mimeType: "application/octet-stream", buffer: Buffer.from("made-up, never sent") });
    await page.click("#rsgo");
    await page.locator("#rsconfirm:not([hidden])").waitFor();
    await check(page, "restore confirm", cards);
    await page.click("#rsno");
    // Bring in results: the preview, answered in the page with long made-up names (the file never leaves it)
    await page.route("**/web/api/admin/merge/check", (r) => r.fulfill({ contentType: "application/json", body: JSON.stringify({
      state: "idle", id: "0".repeat(32), done: 0, total: 0, summary: null, error: null, preview: {
        photos_in_file: 18840, match: 18000, already: 120, different: 3, unseen: 717, not_processed: 0, add_unseen: false,
        schema: 2, path_change: { kind: "add", folder: LONG.slice(0, 50) },
        cameras_to_add: [{ id: "ridge", name: LONG.slice(0, 70) }], properties_to_add: [LONG.slice(0, 70)],
        camera_locations_to_fill: [LONG.slice(0, 70)], with_unseen: { cameras_to_add: [], properties_to_add: [] } } }) }));
    await page.route("**/web/api/admin/merge", (r) => r.fulfill({ contentType: "application/json", body: "{}" }));
    await page.setInputFiles("#mgfile", { name: "forecast-backup-" + LONG.slice(0, 60) + ".tar.gz.enc",
      mimeType: "application/octet-stream", buffer: Buffer.from("made-up, never sent") });
    await page.click("#mggo");
    await page.locator("#mgpreview:not([hidden])").waitFor();
    await check(page, "merge preview", cards);
    await page.click("#mgno");
    await ctx.close();

    // the setup wizard of the unclaimed server, every step: claimed with its code at the first width, then the
    // same session goes through it again at the others
    const sctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver",
      ...(setupState ? { storageState: setupState } : {}) });
    await sctx.route("**/*", (r) => (r.request().url().startsWith(setupBase) ? r.continue() : r.abort()));
    const sp = await sctx.newPage();
    if (!setupState) {
      await sp.goto(`${setupBase}/setup?code=${code}`);
      await sp.locator("#scode").waitFor();
      await check(sp, "setup: code", "#setup");
      await sp.click("#sclaim");
    } else await sp.goto(setupBase + "/setup");
    await sp.locator("#slat").waitFor();
    setupState = await sctx.storageState();
    await sp.fill("#slat", "33.30");
    await sp.fill("#slon", "-108.45");
    await check(sp, "setup: location", "#setup");
    await sp.click("#srestore");                      // "Restore a backup instead", then back: nothing is sent
    await sp.locator("#rsfile").waitFor();
    await check(sp, "setup: restore", "#setup");
    await sp.click("#sback2");
    await sp.locator("#slat").waitFor();
    await sp.fill("#slat", "33.30");
    await sp.fill("#slon", "-108.45");
    for (const [step, label] of [["#stz", "time zone"], ["#surl", "address"], ["#setup .cams, #setup #sagain", "photos"],
      ["#setup .spcheck", "animals"], ["#setup h2:text-is('Animal detection')", "models"], ["#stok", "done"]]) {
      await sp.click("#snext");
      await sp.locator(step).first().waitFor();
      await sp.waitForLoadState("networkidle");
      await check(sp, "setup: " + label, "#setup");
    }
    await sctx.close();
  }
  await browser.close();
  if (problems.length) { console.error("Layout problems:\n  " + problems.join("\n  ")); process.exit(1); }
  console.log(`Layout OK at ${WIDTHS.join(", ")} px`);
}

main().catch((e) => { console.error(e); process.exit(1); });
