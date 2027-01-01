// What the picture scripts share: a throwaway browser that may only reach the local demo servers, signing in, framing a
// part of a page, and keeping this computer's folders and addresses out of the pictures.
"use strict";
const { chromium } = require("playwright");
const { shotWithoutPath } = require("./workpath.cjs");

const PHONE = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true };
const DESKTOP = { viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 };
const FAKE_FP = "SHA256:EXAMPLEmadeUpFingerprintForTheDocs0000000000";
const T = (id) => `[data-test="${id}"]`;

// a made-up answer still on its way when its page closes is no failure; anything else stops the script, as usual
process.on("unhandledRejection", (e) => {
  if (/while running route callback/.test(String(e && e.message)) && /closed|disposed/i.test(String(e.message))) return;
  console.error(e); process.exit(1);
});

class Shots {
  constructor({ out, work, only }) { Object.assign(this, { out, work, only, failed: [], taken: [] }); }
  async start() { this.browser = await chromium.launch({ headless: true, ...(process.env.SHOTS_CHROMIUM ? { executablePath: process.env.SHOTS_CHROMIUM } : {}) }); }
  // each job is on its own page and server state, so four run side by side; one that fails doesn't stop the others
  async run(jobs, side = 4) {
    const todo = Object.entries(jobs).filter(([n]) => !this.only.length || this.only.includes(n));
    await Promise.all(Array.from({ length: side }, async () => {
      for (let j; (j = todo.shift());) await j[1](this).catch((e) => this.failed.push(`${j[0]}: ${e.message.split("\n").slice(0, 4).join(" | ")}`));
    }));
  }
  async end() {
    await this.browser.close();
    if (this.failed.length) { console.error("FAILED\n" + this.failed.join("\n")); process.exitCode = 1; }
  }
  async open(base, { size = PHONE, key = null, path = "/", theme = "light", before = null, extra = {} } = {}) {
    const ctx = await this.browser.newContext({ ...size, colorScheme: theme, timezoneId: "America/Denver", locale: "en-US", acceptDownloads: true, ...extra });
    ctx.setDefaultTimeout(20000);
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) || r.request().url().startsWith("blob:") ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    if (before) await before(page);
    if (key) {
      await page.goto(base + "/signin");
      await page.locator(T("signin-key")).fill(key);
      await page.locator(T("signin-go")).click();
      await page.waitForURL((u) => !u.pathname.startsWith("/signin"));
    }
    if (path) await this.go(page, base + path);
    return page;
  }
  async go(page, url) { await page.goto(url); await this.rest(page); }
  // quiet: no spinner, no picture on its way (the pages keep an event stream open, so the network is never idle)
  async rest(page, ms = 700) {
    await page.waitForTimeout(ms);
    await page.waitForFunction(() => [...document.querySelectorAll(".ion-page:not(.ion-page-hidden) img")]
      .filter((i) => { const b = i.getBoundingClientRect(); return b.width && b.top < innerHeight && b.bottom > 0; }).every((i) => i.complete), null, { timeout: 12000 }).catch(() => {});
    await page.waitForTimeout(250);
  }
  // the demo's temporary folder, addresses and computer shown as a Docker install at home has them
  scrub(page) {
    return page.evaluate(([w, fp]) => {
      const swap = (t) => t.split(w + "/data/photos").join("/photos").split(w + "/drive").join("/drive").split(w + "/data").join("/data").split(w).join("/data")
        .replace(/Folder: …\/data\/photos/g, "Folder: /photos").replace(/…\/data\/photos/gi, "/photos")
        .replace(/http:\/\/127\.0\.0\.1:\d+/g, "http://192.168.50.50:8080").replace(/127\.0\.0\.1/g, "192.168.50.50")
        .replace(/SHA256:[A-Za-z0-9+/=]{20,}/g, fp).replace(/ \(Dell[^)]*\)/g, "").replace(/\bDell Inc\. .*$/g, "Raspberry Pi 5 Model B")
        .replace(/chs_[A-Za-z0-9_-]{16,}/g, "chs_EXAMPLE-made-up-share-key-for-the-docs-0000");
      const it = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let n; (n = it.nextNode());) { const v = swap(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; }
      document.querySelectorAll("input, textarea").forEach((i) => { const v = swap(i.value); if (v !== i.value) i.value = v; });
    }, [this.work, FAKE_FP]);
  }
  /** The page as it stands in its window. */
  async screen(page, name) {
    await this.rest(page, 200);
    await shotWithoutPath(page, this.work, name, () => this.scrub(page), () => page.screenshot({ path: `${this.out}/${name}.png`, animations: "disabled" }));
    this.taken.push(name); console.log("  " + name);
  }
  /** From the top of `first` to the bottom of `last` (locators or [data-test] names), all of it in one picture, however tall. */
  async part(page, name, first, last = first, { pad = 12, max = 1500 } = {}) {
    const loc = (x) => (typeof x === "string" ? page.locator(T(x)).first() : x.first());
    const vp = page.viewportSize();
    await loc(first).waitFor(); await loc(last).waitFor();
    const tall = await page.evaluate(() => Math.max(innerHeight, ...[...document.querySelectorAll(".ion-page:not(.ion-page-hidden) ion-content")].map((c) => (c.shadowRoot?.querySelector(".inner-scroll")?.scrollHeight ?? 0) + 200)));
    await page.setViewportSize({ width: vp.width, height: Math.min(tall, 6000) });
    await this.rest(page, 400);
    await shotWithoutPath(page, this.work, name, () => this.scrub(page), async () => {
      const a = await loc(first).boundingBox(), b = await loc(last).boundingBox();
      const x = Math.max(0, Math.min(a.x, b.x) - pad), y = Math.max(0, a.y - pad);
      await page.screenshot({ path: `${this.out}/${name}.png`, animations: "disabled",
        clip: { x, y, width: Math.min(vp.width - x, Math.max(a.x + a.width, b.x + b.width) + pad - x), height: Math.min(max, b.y + b.height + pad - y) } });
    });
    await page.setViewportSize(vp);
    this.taken.push(name); console.log("  " + name);
  }
}
/** A section of a page by its heading. */
const sec = (page, title) => page.locator(".ion-page:not(.ion-page-hidden) section.section").filter({ has: page.locator("h2", { hasText: new RegExp(`^\\s*${title}\\s*$`, "i") }) });
const json = (r, body, status = 200) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

module.exports = { Shots, sec, T, json, PHONE, DESKTOP };
