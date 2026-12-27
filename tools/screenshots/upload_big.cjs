// A big upload through the real page (tests/test_upload_big.py): hundreds of made-up photos in Settings → Photos →
// Upload photos, in a fresh, throwaway headless Chromium that may only reach the local test server.
//   node upload_big.cjs BASE_URL ADMIN_TOKEN PHOTO_DIR
// Checks, and exits 1 with the reason when one fails:
// - feedback at once when the photos are picked, and progress with bytes, speed and time left while they go;
// - the page's memory stays small (photos are streamed from the disk, never read into the page) and its main thread never
//   blocks for a second (the longest task, so a busy test machine doesn't count);
// - a summary and a toast at the end; picking the same photos again sends only the new ones;
// - a dropped connection is waited out and tried again (nothing fails), and a reload mid-upload says what got through;
// - a photo whose read never gets going (a cloud folder's placeholder that never downloads: here its upload is held
//   by the test and never let through, with the page's stall time cut to a few seconds) brings up the slow-folder
//   hint and "waiting for a slow photo…" in place of the time left, is tried again, then marked failed with the reason,
//   while the rest finish and the page never hangs; a photo stuck only once brings the speed and time left back.
// STALL_ONLY=1 runs only the last; SHOTS_OUT=<dir> also saves it, desktop and phone, light and dark (slow-*.png).
// With SHOTS_OUT it first saves an ordinary upload too, for the user guide (upload-progress/summary-desktop-light.png).
const { chromium } = require("playwright");
require("./allsec.cjs")(chromium);   // every Settings section on one page (one at a time is checked in layout.cjs)
const fs = require("fs"), path = require("path");

const [base, token, dir] = process.argv.slice(2);
const HEAP_MB = 64, FREEZE_MS = 1000;
const all = fs.readdirSync(dir).filter((f) => /\.jpe?g$/i.test(f)).sort().map((f) => path.join(dir, f));
const fail = (why) => { throw new Error(why); };

// How long the page's main thread was blocked: the longest task it ran (Long Tasks API). Unlike gaps in a timer,
// this doesn't count the time a busy machine leaves the browser waiting for a CPU, so a loaded test machine can't
// fail it, while page code that freezes the page for a second still does. The timer gaps are kept for the record.
const meter = (page) => page.evaluate(() => {
  window.__long = 0; window.__ticks = [];
  new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__long = Math.max(window.__long, e.duration); }).observe({ type: "longtask" });
  setInterval(() => window.__ticks.push(performance.now()), 100);
  setTimeout(() => { const t = performance.now(); while (performance.now() - t < 150); }, 0);   // the meter's own check: one 150 ms task
});
const blocked = async (page) => {
  const b = await page.evaluate(() => { let w = 0; const t = window.__ticks; for (let i = 1; i < t.length; i++) w = Math.max(w, t[i] - t[i - 1]);
    return { task: Math.round(window.__long), gap: Math.round(w) }; });
  if (b.task < 140) fail(`the long-task meter saw ${b.task} ms for its own 150 ms task: it isn't working`);
  return b;
};

const login = async (page) => {
  await page.goto(base + "/");
  await page.fill("#token", token);
  await page.click("#loginform button[type=submit]");
  await page.locator("#app:not([hidden])").waitFor();
};

// made-up photos no camera has yet: copies of the test ones, each made unique by a comment segment
// with several cameras and no default one, the page starts on "Pick a camera…"
const pickCamera = async (page) => { if (!(await page.locator("#upcam").inputValue())) await page.selectOption("#upcam", "creek"); };
function fresh(from, n) {
  const where = path.join(path.dirname(dir), "stall-" + from);
  fs.mkdirSync(where, { recursive: true });
  return all.slice(0, n).map((f, k) => {
    const b = fs.readFileSync(f), c = Buffer.from(`made-up stalled-read test photo ${from + k} ${Date.now()}`);
    const len = Buffer.alloc(2); len.writeUInt16BE(c.length + 2);
    const to = path.join(where, `IMG_${String(from + k + 1).padStart(4, "0")}.JPG`);
    fs.writeFileSync(to, Buffer.concat([b.subarray(0, 2), Buffer.from([0xff, 0xfe]), len, c, b.subarray(2)]));
    return to;
  });
}

// 5. one photo's read never gets going: the hint shows, it's tried TRIES times and marked failed, the rest finish
const TRIES = 4, STALL_TEST_MS = 2500;
async function stalledRead(browser, look) {
  const phone = look && look.phone;
  const ctx = await browser.newContext(phone ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    colorScheme: look.dark ? "dark" : "light" } : { viewport: { width: 1280, height: 900 }, colorScheme: look && look.dark ? "dark" : "light" });
  await ctx.addInitScript((ms) => { window.chfUploadTimes = { stall: ms, slow: ms }; }, STALL_TEST_MS);
  const list = fresh(400 + 100 * (++runs), 6);
  const stuck = path.basename(list[2]);
  let held = 0, sent = 0;
  await ctx.route("**/*", (r) => {
    const u = r.request().url();
    if (!u.startsWith(base)) return r.abort();
    if (r.request().method() === "PUT" && u.includes("/files?name=")) {
      sent++;
      if (u.includes("name=" + encodeURIComponent(stuck))) { held++; return; }     // never let through: no byte of it moves
      if (once && u.includes("name=" + encodeURIComponent(once))) { once = ""; return; }   // held on its first try only
    }
    return r.continue();
  });
  const page = await ctx.newPage();
  const errors = [];
  let crashed = false;
  page.on("crash", () => { crashed = true; });
  page.on("pageerror", (e) => errors.push(e.message));
  await login(page);
  await page.goto(base + "/#settings/photos");
  await page.locator("#upfiles").waitFor({ state: "attached", timeout: 30000 });
  await meter(page);
  const card = page.locator("#setgrid .scard").filter({ has: page.locator('h3:text-is("Upload photos")') });
  const shot = async (name) => { if (look && process.env.SHOTS_OUT) {
    await card.scrollIntoViewIfNeeded();
    await card.screenshot({ path: path.join(process.env.SHOTS_OUT, `slow-${name}-${phone ? "phone" : "desktop"}-${look.dark ? "dark" : "light"}.png`),
      animations: "disabled", style: "nav.tabs,.setnav{position:static !important}#toasts{display:none !important}" }); } };
  await page.setInputFiles("#upfiles", list);
  await pickCamera(page);
  await page.click("#upgo");
  const dlg = page.locator("dialog.photowarn");
  if (await dlg.waitFor({ timeout: 1500 }).then(() => true).catch(() => false)) {
    await dlg.locator("[name=accept]").check();
    await dlg.locator('button[value="on"]').click();
  }
  // the hint while it runs, and the page answering at once all the while
  const t0 = Date.now();
  await page.locator("#upslow:not([hidden])").waitFor({ timeout: STALL_TEST_MS * 4 }).catch(() => fail("no slow-folder hint during the run"));
  out5.hint_after_ms = Date.now() - t0;
  if (await page.locator(".upsum").count()) fail("the run ended before the hint");
  await page.waitForFunction(() => document.querySelector("#upstat") && /: 5 of 6/.test(document.querySelector("#upstat").textContent), null, { timeout: 60000, polling: 100 })
    .catch(() => fail("the other photos didn't go while one was stuck"));
  // no time left while it's stuck: "waiting for a slow photo…"
  await page.waitForFunction(() => /waiting for a slow photo/.test((document.querySelector("#upspeed") || {}).textContent || ""), null, { timeout: STALL_TEST_MS * 4, polling: 100 })
    .catch(async () => fail("the speed line while a photo is stuck: " + await page.locator("#upspeed").innerText()));
  out5.stuck_line = await page.locator("#upspeed").innerText();
  if (/left/.test(out5.stuck_line)) fail("time left while a photo is stuck: " + out5.stuck_line);
  await shot("hint");
  let worst = 0;
  for (let i = 0; i < 240 && !(await page.locator(".upsum").count()); i++) {
    const a = Date.now(); await page.evaluate(() => 1); worst = Math.max(worst, Date.now() - a);
    if (crashed) fail("the page crashed");
    if (!/waiting for a slow photo/.test(await page.locator("#upspeed").innerText({ timeout: 200 }).catch(() => "waiting for a slow photo")))
      fail("the speed line went back to time left while the photo was still stuck");
    await page.waitForTimeout(250);
  }
  const sum = await page.locator(".upsum").innerText({ timeout: 1000 }).catch(() => fail("no summary: the run never ended"));
  const busy = await blocked(page);
  if (!/5 added/.test(sum) || !/1 failed|1 didn/.test(sum)) fail("stalled read summary: " + sum);
  if (!/slow to read/.test(sum) || !/copy them to this computer first/.test(sum)) fail("the summary doesn't mention the slow folder: " + sum);
  await page.locator(".upsum details summary").click();
  const why = await page.locator(".upsum details li").innerText();
  if (!why.includes(stuck) || !/Couldn’t read this photo/.test(why) || !/copy the photos to this computer first/.test(why)) fail("the reason: " + why);
  if (held !== TRIES) fail(`the stuck photo was tried ${held} times, not ${TRIES}`);
  if (sent !== 5 + TRIES) fail(`${sent} photos sent for 5 + ${TRIES} tries`);
  if (!(await page.locator("#upagain").isVisible())) fail("no Try it again");
  if (busy.task > 1000) fail(`the page froze for ${busy.task} ms`);
  if (worst > 10000) fail(`the page didn't answer for ${worst} ms`);
  if (errors.length) fail("page errors: " + errors.join("; "));
  await shot("summary");
  out5.tries = held; out5.longest_task_ms = busy.task; out5.timer_gap_ms = busy.gap; out5.answer_ms = worst; out5.summary = sum.split("\n")[0];

  // and once bytes move again, the speed and time left come back: a photo stuck on its first try only, on a slow link
  if (!look) {
    const again = fresh(900, 3);
    once = path.basename(again[1]);
    const cdp = await ctx.newCDPSession(page);
    await cdp.send("Network.enable");
    await cdp.send("Network.emulateNetworkConditions", { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: 250e3 });
    await page.goto(base + "/#settings/photos");
    await page.reload();
    await page.locator("#upfiles").waitFor({ state: "attached", timeout: 30000 });
    await page.setInputFiles("#upfiles", again);
    await pickCamera(page);
    await page.click("#upgo");
    let waited = false, back = "";
    for (let i = 0; i < 600 && !(await page.locator(".upsum").count()); i++) {
      const line = await page.locator("#upspeed").innerText({ timeout: 200 }).catch(() => "");
      if (/waiting for a slow photo/.test(line)) { waited = true; if (/left/.test(line)) fail("time left while a photo is stuck: " + line); }
      else if (waited && /\/s · .*left/.test(line)) back = line;
      await page.waitForTimeout(100);
    }
    const sum2 = await page.locator(".upsum").innerText({ timeout: 1000 }).catch(() => fail("no summary after the slow photo"));
    if (!waited) fail("no \"waiting for a slow photo\" while it was stuck");
    if (!back) fail("the speed and time left didn't come back once the photo moved again");
    if (!/3 added/.test(sum2) || /didn’t upload/.test(sum2)) fail("after a photo stuck once: " + sum2);
    out5.line_after = back;
  }
  await ctx.close();
}
// an ordinary upload for the guide (SHOTS_OUT only): 40 photos on a throttled link, shot while they go and when done
async function guideShots(browser) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const page = await ctx.newPage();
  await login(page);
  const cdp = await ctx.newCDPSession(page);
  await cdp.send("Network.enable");
  await cdp.send("Network.emulateNetworkConditions", { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: 1.5e6 });
  await page.goto(base + "/#settings/photos");
  await page.locator("#upfiles").waitFor({ state: "attached", timeout: 30000 });
  const card = page.locator("#setgrid .scard").filter({ has: page.locator('h3:text-is("Upload photos")') });
  const shot = async (name) => {
    await card.scrollIntoViewIfNeeded();
    await card.screenshot({ path: path.join(process.env.SHOTS_OUT, `upload-${name}-desktop-light.png`), animations: "disabled",
      style: "nav.tabs,.setnav{position:static !important}#toasts{display:none !important}" });
  };
  await page.setInputFiles("#upfiles", fresh(200, 40));
  await pickCamera(page);
  await page.click("#upgo");
  const dlg = page.locator("dialog.photowarn");
  if (await dlg.waitFor({ timeout: 1500 }).then(() => true).catch(() => false)) {
    await dlg.locator("[name=accept]").check();
    await dlg.locator('button[value="on"]').click();
  }
  await page.waitForFunction(() => /: (1[2-9]|2\d) of 40/.test((document.querySelector("#upstat") || {}).textContent || "")
      && /left/.test((document.querySelector("#upspeed") || {}).textContent || ""), null, { timeout: 120000, polling: 100 })
    .catch(async () => fail("no progress with time left for the guide shot; the card says: " + (await card.innerText())));
  await shot("progress");
  await page.locator(".upsum").waitFor({ timeout: 180000 }).catch(() => fail("no summary for the guide shot"));
  await shot("summary");
  await ctx.close();
}

let once = "";
const out5 = {};
let runs = 0;

async function main() {
  const browser = await chromium.launch({ headless: true });
  if (process.env.STALL_ONLY === "1") {
    if (process.env.SHOTS_OUT) await guideShots(browser);
    for (const look of process.env.SHOTS_OUT ? [{}, { dark: true }, { phone: true }, { phone: true, dark: true }] : [null]) await stalledRead(browser, look);
    await browser.close();
    console.log("Big upload OK (stalled read only) " + JSON.stringify(out5));
    return;
  }
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const page = await ctx.newPage();
  PAGE = page;
  let crashed = false, errors = [];
  page.on("crash", () => { crashed = true; });
  page.on("pageerror", (e) => { errors.push(e.message); ERRS.push(e.message); });
  let puts = 0;
  page.on("request", (r) => { if (r.method() === "PUT" && r.url().includes("/files?name=")) puts++; });
  await login(page);
  const cdp = await ctx.newCDPSession(page);
  await cdp.send("Performance.enable");
  await cdp.send("Network.enable");
  const net = (up) => cdp.send("Network.emulateNetworkConditions", { offline: up === 0, latency: 0, downloadThroughput: -1, uploadThroughput: up || -1 });
  const heap = async () => (await cdp.send("Performance.getMetrics")).metrics.find((m) => m.name === "JSHeapUsedSize").value / 1048576;
  const open = async () => {
    await page.goto(base + "/#settings/photos");
    await page.reload();
    await page.locator("#upfiles").waitFor({ state: "attached", timeout: 30000 });
    await meter(page);
  };
  const go = async (list) => {
    const t0 = Date.now();
    await page.setInputFiles("#upfiles", list);
    const said = await page.locator("#uppick p").innerText({ timeout: 2000 });
    if (!said.includes(list.length.toLocaleString("en-US") + " photos picked")) fail("no feedback when picked: " + said);
    const ms = Date.now() - t0;
    await pickCamera(page);
    await page.click("#upgo");
    const dlg = page.locator("dialog.photowarn");
    if (await dlg.waitFor({ timeout: 1500 }).then(() => true).catch(() => false)) {
      await dlg.locator("[name=accept]").check();
      await dlg.locator('button[value="on"]').click();
    }
    return ms;
  };
  // watch a run to its end: the most memory, whether the speed line showed, and the summary
  const watch = async (during) => {
    let most = 0, speed = "", waited = false;
    for (let i = 0; i < 1800; i++) {
      most = Math.max(most, await heap());
      const s = await page.locator("#upspeed").innerText({ timeout: 200 }).catch(() => "");
      if (/\/s · /.test(s)) speed = s;
      if (await page.locator("#upwait:not([hidden])").count()) waited = true;
      if (during) await during(i);
      if (await page.locator(".upsum").count()) break;
      if (crashed) fail("the page crashed");
      await page.waitForTimeout(500);
    }
    const sum = await page.locator(".upsum").innerText({ timeout: 1000 }).catch(() => fail("no summary at the end"));
    return { most, speed, waited, sum, toast: await page.locator("#toasts").innerText({ timeout: 1000 }).catch(() => "") };
  };
  const out = {};

  // 1. all of them, on a connection about as fast as home Wi-Fi to a small server
  await open();
  const first = all.slice(0, all.length - 25);
  await net(40e6);
  out.picked_ms = await go(first);
  const a = await watch();
  out.most_heap_mb = +a.most.toFixed(1);
  const busy = await blocked(page);
  out.longest_task_ms = busy.task; out.timer_gap_ms = busy.gap;
  out.speed_line = a.speed;
  if (!a.sum.includes(first.length.toLocaleString("en-US") + " added")) fail("summary: " + a.sum);
  if (!/Upload done/.test(a.toast)) fail("no toast at the end: " + a.toast);
  if (a.most > HEAP_MB) fail(`the page used ${a.most.toFixed(0)} MB of memory`);
  if (busy.task > FREEZE_MS) fail(`the page froze for ${busy.task} ms`);
  if (!a.speed) fail("no bytes, speed and time left while uploading");
  if (puts !== first.length) fail(`${puts} photos sent for ${first.length}`);

  // 2. the same ones again and 5 new: only the new ones are sent
  await open();
  await net(0 - 1);
  puts = 0;
  await go(all.slice(0, first.length + 5));
  const b = await watch();
  if (!b.sum.includes("5 added") || !b.sum.includes(first.length.toLocaleString("en-US") + " already there")) fail("again: " + b.sum);
  if (puts !== 5) fail(`again: ${puts} photos sent, 5 were new`);
  out.again = b.sum.split("\n")[0];

  // 3. the connection drops for a few seconds: waited out and tried again, nothing fails
  await open();
  const rest = all.slice(first.length + 5);
  await net(1e6);
  await go(rest.slice(0, 10));
  let dropped = false, c3waited = false;
  const c = await watch(async () => {
    if (!dropped && /: [1-9]\d* of /.test(await page.locator("#upstat").innerText({ timeout: 200 }).catch(() => ""))) {
      dropped = true; await net(0);
      for (let k = 0; k < 16 && !c3waited; k++) { await page.waitForTimeout(500); c3waited = await page.locator("#upwait:not([hidden])").count() > 0; }
      await net(1e6);
    }
  });
  if (!c.waited && !c3waited) fail("no word about the dropped connection");
  if (!c.sum.includes("10 added") || /didn’t upload/.test(c.sum)) fail("after a dropped connection: " + c.sum);
  out.dropped = c.sum.split("\n")[0];

  // 4. a reload mid-upload: the page says what got through, and it leaves before the browser warns
  await open();
  await net(1e6);
  await go(rest.slice(10));
  await page.waitForFunction(() => /: [1-9]\d* of /.test((document.querySelector("#upstat") || {}).textContent || ""), null, { timeout: 60000, polling: 100 });
  const asks = await page.evaluate(() => { const e = new Event("beforeunload", { cancelable: true }); window.dispatchEvent(e); return e.defaultPrevented; });
  if (!asks) fail("no warning before leaving during an upload");
  await net(-1);
  page.once("dialog", (d) => d.accept());                // "Leave the page?": yes
  await page.reload();
  await page.locator(".upresume").waitFor({ timeout: 30000 });
  out.after_reload = (await page.locator(".upresume p").first().innerText()).replace(/\s+/g, " ");
  if (!/stopped/.test(out.after_reload) || !/of 10/.test(out.after_reload)) fail("after a reload: " + out.after_reload);
  if (errors.length) fail("page errors: " + errors.join("; "));
  await ctx.close();

  // 5. a photo whose read stalls
  await stalledRead(browser, null);
  out.stalled = out5;
  await browser.close();
  console.log("Big upload OK " + JSON.stringify(out));
}
let PAGE = null, ERRS = [];
main().catch(async (e) => { console.error("Big upload FAILED: " + e.message); if (PAGE && process.env.UPLOAD_DEBUG) console.error("ERRORS: " + JSON.stringify(ERRS) + " STASH: " + await PAGE.evaluate(() => localStorage.getItem("chf-upload-run")).catch(() => "?") + " PAGE: " + await PAGE.locator("#upcard, .updlg").first().innerText().catch(() => "?")); process.exit(1); });
