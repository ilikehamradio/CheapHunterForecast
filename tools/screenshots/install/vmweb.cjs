// Browser shots of a server running in a throwaway VM, for the install guides.
//   node vmweb.cjs ORIGIN REAL OUT_DIR SCRIPT
// ORIGIN is the address the guide shows (e.g. http://192.168.1.50); REAL is where the VM's port is forwarded on
// this computer (e.g. http://127.0.0.1:18082). Every request the page makes to ORIGIN is fetched from REAL by
// Playwright itself, and everything else is refused, so the browser never opens a connection to ORIGIN or to any
// other address. SCRIPT is a list of steps, one per line:
//   size phone|desktop          viewport (phone: 390 px at 2x; desktop: 1280x600)
//   goto PATH                   open ORIGIN + PATH
//   wait SELECTOR               wait for an element
//   fill SELECTOR TEXT          type into a field
//   click SELECTOR              press a button
//   pause MS                    wait a moment
//   press KEY                   press a key (Playwright key names, e.g. Enter, Control+End)
//   insertfile SELECTOR FILE    click into an editor and type FILE's text into it
//   check SELECTOR              check a checkbox
//   scroll SELECTOR             scroll an element into view
//   type TEXT                   type text with the keyboard where the cursor is
//   eval JS                     run a line of JavaScript in the page (e.g. reset a scroll position)
//   elshot SELECTOR NAME        just one element, without the window frame
//   shot NAME                   the page as it looks, in a browser window frame showing the address
//   card NAME                   just the setup card (as the shared setup shots are taken)
// A fresh, throwaway browser profile is used each run.
const fs = require("fs");
const { chromium } = require("playwright");

const [origin, real, out, scriptFile] = process.argv.slice(2);
// Guards: the VM is only ever reached through its forwarded port on this computer, and nothing the browser does may
// go to a private 192.168.x.x address (a home network) for real: those addresses are only shown, never contacted.
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(real)) { console.error("REAL must be http://127.0.0.1:PORT"); process.exit(2); }
const PRIVATE = (u) => { try { return /^192\.168\./.test(new URL(u).hostname); } catch { return false; } };
const SIZES = {
  phone: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
  desktop: { viewport: { width: 1280, height: 600 }, deviceScaleFactor: 1 },
  tall: { viewport: { width: 1280, height: 760 }, deviceScaleFactor: 1 },
};

async function frame(browser, png, url, name) {
  const b64 = fs.readFileSync(png).toString("base64");
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await page.route("**/*", (r) => r.abort());
  const esc = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;");
  await page.setContent(`<!doctype html><meta charset="utf-8"><style>
    body{margin:0;padding:20px;background:#f4f5f7;display:inline-block}
    .w{border-radius:10px;overflow:hidden;box-shadow:0 6px 24px rgba(0,0,0,.22);background:#fff;display:inline-block}
    .bar{background:#e8eaed;padding:8px 12px;display:flex;align-items:center;gap:10px;font:14px sans-serif}
    .dots span{width:12px;height:12px;border-radius:50%;display:inline-block;margin-right:6px}
    .url{flex:1;background:#fff;border-radius:16px;padding:6px 14px;color:#202124}
    .url b{font-weight:normal;color:#5f6368}
    img{display:block}
  </style><div class="w"><div class="bar"><span class="dots"><span style="background:#ed6a5e"></span><span
  style="background:#f5bf4f"></span><span style="background:#62c554"></span></span><span class="url">${esc(url)}</span></div>
  <img src="data:image/png;base64,${b64}"></div>`);
  await page.locator("body").screenshot({ path: `${out}/${name}.png` });
  await page.close();
}

async function main() {
  // A dead local proxy: anything the route below doesn't answer fails here instead of reaching the network.
  const browser = await chromium.launch({ headless: true, proxy: { server: "http://127.0.0.1:9" },
    args: ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost"] });   // and no name resolves either
  let ctx, page, routed = 0;
  const open = async (size) => {
    if (ctx) await ctx.close();
    ctx = await browser.newContext({ ...SIZES[size], colorScheme: "light", timezoneId: "America/Denver", locale: "en-US", serviceWorkers: "block" });
    await ctx.route(() => true, async (r) => {   // every request, whatever its URL
      const u = r.request().url(); routed++; if (process.env.VMWEB_DEBUG) console.error("route", u);
      if (!u.startsWith(origin + "/") && u !== origin) {
        if (PRIVATE(u)) { console.error("refused a request to a private address:", u); process.exit(3); }
        return r.abort();
      }
      try {
        const q = r.request(), h = { ...(await q.allHeaders()) };
        delete h.host;                                 // Node sets the real one; Origin and Referer must agree with it
        if (h.origin) h.origin = real;
        if (h.referer) h.referer = h.referer.split(origin).join(real);
        const resp = await fetch(real + u.slice(origin.length), { method: q.method(), headers: h,
          body: q.postDataBuffer() || undefined, redirect: "manual" });
        const headers = {};
        resp.headers.forEach((v, k) => { if (k !== "content-encoding" && k !== "content-length") headers[k] = v; });
        if (headers.location) headers.location = headers.location.split(real).join(origin);   // redirects stay on ORIGIN
        return r.fulfill({ status: resp.status, headers, body: Buffer.from(await resp.arrayBuffer()) });
      } catch (e) { console.error("fetch failed", u, e.message); return r.abort(); }
    });
    page = await ctx.newPage();
  };
  await open("desktop");
  const lines = fs.readFileSync(scriptFile, "utf8").split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("#"));
  for (const line of lines) {
    // one-argument steps take the rest of the line; two-argument ones split at " :: " (or the first space)
    const cmd = line.split(/\s+/)[0], all = line.slice(cmd.length).trim();
    let [a, b] = all.includes(" :: ") ? all.split(" :: ") : [all.split(/\s+/)[0], all.split(/\s+/).slice(1).join(" ")];
    if (["click", "wait", "check", "goto", "shot", "card", "size", "pause", "press", "scroll", "eval", "type"].includes(cmd)) a = all;
    if (cmd === "size") await open(a);
    else if (cmd === "goto") {
      // Chromium doesn't send a redirect it got from a fulfilled route back through the route, so follow the
      // server's redirects here first and open where they end, as a browser would show it.
      let path = a;
      for (let i = 0; i < 5; i++) {
        const r = await fetch(real + path, { redirect: "manual" });
        const loc = r.headers.get("location");
        if (!loc || r.status < 300 || r.status > 399) break;
        path = new URL(loc, real + path).pathname + new URL(loc, real + path).search;
      }
      const before = routed, sameDoc = path.includes("#") && page.url().split("#")[0] === (origin + path).split("#")[0];
      await page.goto(origin + path);
      if (routed === before && !sameDoc) { console.error("the navigation was not intercepted: stopping"); process.exit(4); }
    }
    else if (cmd === "wait") await page.locator(a).first().waitFor({ timeout: 120000 });
    else if (cmd === "fill") await page.fill(a, b);
    else if (cmd === "click") await page.click(a);
    else if (cmd === "pause") await page.waitForTimeout(Number(a));
    else if (cmd === "press") await page.keyboard.press(a);
    else if (cmd === "eval") await page.evaluate(a);
    else if (cmd === "type") await page.keyboard.type(a, { delay: 20 });
    else if (cmd === "scroll") await page.locator(a).first().scrollIntoViewIfNeeded();
    else if (cmd === "insertfile") { await page.click(a); await page.keyboard.insertText(fs.readFileSync(b, "utf8")); }
    else if (cmd === "check") await page.check(a);
    else if (cmd === "inputs") console.log(await page.evaluate(() => [...document.querySelectorAll("input,textarea,button")].map((e) => `${e.tagName} id=${e.id} name=${e.name} type=${e.type} text=${(e.innerText || "").slice(0, 30)}`).join("\n")));
    else if (cmd === "elshot") { await page.waitForLoadState("networkidle"); await page.locator(a).first().screenshot({ path: `${out}/${b}.png`, animations: "disabled" }); }
    else if (cmd === "shot") {
      await page.waitForLoadState("networkidle"); await page.waitForTimeout(300);
      await page.screenshot({ path: `${out}/${a}.raw.png`, animations: "disabled" });
      await frame(browser, `${out}/${a}.raw.png`, page.url(), a);
      fs.unlinkSync(`${out}/${a}.raw.png`);
    } else if (cmd === "card") {
      await page.waitForLoadState("networkidle"); await page.waitForTimeout(300);
      const vp = page.viewportSize(), full = await page.evaluate(() => document.documentElement.scrollHeight);
      if (full > vp.height) await page.setViewportSize({ width: vp.width, height: full });
      const box = await page.locator("#setup").boundingBox();
      const pad = vp.width < 600 ? 0 : 40, x = Math.max(0, box.x - pad);
      await page.screenshot({ path: `${out}/${a}.png`, animations: "disabled", fullPage: true,
        clip: { x, y: 0, width: Math.min(vp.width - x, box.width + 2 * pad), height: box.y + box.height + 16 } });
      await page.setViewportSize(vp);
    } else throw new Error("unknown step: " + line);
    console.log("ok", line);
  }
  await browser.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
