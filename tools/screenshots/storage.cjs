// Screenshots of the drive, SFTP inbox and SD-card import, at phone size. Run through storage.sh:
//   node storage.cjs BASE_URL ADMIN_TOKEN OUT_DIR WORK_DIR SETUP_URL SETUP_CODE
// Fresh, throwaway browser contexts that may only reach the local demo servers. The SFTP password and host-key
// fingerprint of the throwaway server are replaced by obviously made-up ones before any shot.
const { chromium } = require("playwright");
require("./allsec.cjs")(chromium);   // every Settings section on one page (one at a time is checked in layout.cjs)
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");

const [base, token, out, work, setupBase, setupCode] = process.argv.slice(2);
const PHONE = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true };
const FAKE_PW = "abcd-efgh-jkmn-pqrs-tuvw";
const FAKE_FP = "SHA256:EXAMPLEmadeUpFingerprintForTheDocs0000000000";

async function main() {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ ...PHONE, colorScheme: "light", timezoneId: "America/Denver", locale: "en-US" });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) || r.request().url().startsWith(setupBase) ? r.continue() : r.abort()));
  const page = await ctx.newPage();
  const card = (title) => page.locator("#setgrid .scard").filter({ has: page.locator(`h3:text-is("${title}")`) });
  // the throwaway secrets, and the temporary folder shown as the Docker paths (/drive, /data)
  const scrub = (p) => p.evaluate(([pw, fp, w]) => {
    document.querySelectorAll("#sfpw").forEach((e) => { e.textContent = pw; });
    const it = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = it.nextNode());) {
      if (/SHA256:[A-Za-z0-9+/]{20,}/.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(/SHA256:[A-Za-z0-9+/=]+/g, fp);
      if (n.nodeValue.includes("127.0.0.1")) n.nodeValue = n.nodeValue.split("127.0.0.1").join("192.168.50.50");   // an example home address
      if (n.nodeValue.includes(w)) n.nodeValue = n.nodeValue.split(w + "/drive").join("/drive").split(w).join("/data");
    }
    document.querySelectorAll("input").forEach((i) => { if (i.value.includes(w)) i.value = i.value.split(w + "/drive").join("/drive").split(w).join("/data"); });
  }, [FAKE_PW, FAKE_FP, work]);
  const shot = async (p, name, el) => {
    await scrub(p);
    const leak = await p.evaluate((w) => document.body.innerText.includes(w), work);
    if (leak) throw new Error(`${name}: the page shows the work folder path`);
    // the layout check's rule (layout.cjs): nothing sticks out of the card, buttons don't touch, no sideways page
    const bad = await el.evaluate((box) => {
      const b = box.getBoundingClientRect(), out = [];
      for (const x of box.querySelectorAll("*")) {
        const r = x.getBoundingClientRect();
        if (!r.width || !r.height) continue;
        let a = x.parentElement, clipped = false;
        for (; a && a !== box; a = a.parentElement) if (getComputedStyle(a).overflowX !== "visible") clipped = true;
        if (!clipped && (r.right > b.right + 1 || r.left < b.left - 1)) out.push(x.tagName + " " + (x.textContent || "").slice(0, 30));
      }
      const bs = [...box.querySelectorAll("button")].filter((x) => x.checkVisibility()).map((x) => x.getBoundingClientRect());
      for (let i = 0; i < bs.length; i++) for (let j = i + 1; j < bs.length; j++) {
        const [a, c] = [bs[i], bs[j]];
        if (Math.max(c.left - a.right, a.left - c.right, c.top - a.bottom, a.top - c.bottom) < 4) out.push("buttons touch");
      }
      if (document.documentElement.scrollWidth > innerWidth + 1) out.push("page scrolls sideways");
      return out.slice(0, 5);
    });
    if (bad.length) throw new Error(`${name}: ${bad.join(" | ")}`);
    // a card taller than the window: make the window as tall as the page, so the capture isn't scrolled
    const vp = p.viewportSize(), full = await p.evaluate(() => document.documentElement.scrollHeight);
    if (full > vp.height) await p.setViewportSize({ width: vp.width, height: full });
    await el.screenshot({ path: `${out}/${name}.png`, animations: "disabled", style: "nav.tabs{position:static !important}" });
    await p.setViewportSize(vp);
    console.log("  shot", name);
  };

  await page.goto(base + "/");
  await page.fill("#token", token);
  await page.click("#loginform button[type=submit]");
  await page.locator("#app:not([hidden])").waitFor();
  await page.goto(base + "/#settings");
  await page.locator("#stcard dl").waitFor();
  await page.waitForLoadState("networkidle");
  await shot(page, "settings-storage", card("Storage"));

  // the SFTP inbox, turned on: the password is shown once
  await page.click("#sfon");
  await page.locator("#sfpw").waitFor();
  await shot(page, "settings-sftp-password", card("SFTP inbox"));
  await page.reload();
  await page.locator("#sfcard dl").waitFor();
  await page.waitForLoadState("networkidle");
  await page.locator("#sfcard details summary").click();
  await shot(page, "settings-sftp-connect", card("SFTP inbox"));

  // SD-card import: on, then a made-up card goes in
  await page.locator("#sdon").check();
  await page.locator("#toasts .toast.ok").waitFor();
  await shot(page, "settings-sdcard", card("SD-card import"));
  const dir = path.join(work, "cards", "card1");
  fs.mkdirSync(path.join(dir, "files", "DCIM", "100MEDIA"), { recursive: true });
  for (let i = 1; i <= 24; i++) fs.writeFileSync(path.join(dir, "files", "DCIM", "100MEDIA", `IMAG${String(i).padStart(4, "0")}.JPG`), crypto.randomBytes(1024 * 1024));
  fs.writeFileSync(path.join(dir, "card.json"), JSON.stringify({ label: "TRAILCAM", uuid: "1A2B-3C4D", fs: "vfat" }));
  await page.locator("#impcard form.pickcam").waitFor({ timeout: 20000 });
  await card("Import").scrollIntoViewIfNeeded();
  await shot(page, "import-card-found", card("Import"));
  await page.fill("#impcard form.pickcam input[name=camera]", "North feeder");
  await page.click("#impcard form.pickcam button[type=submit]");
  await page.waitForFunction(() => { const b = document.querySelector("#impcard .pbar i"); return b && parseInt(b.style.width) >= 20; }, null, { timeout: 60000 });
  await shot(page, "import-copying", card("Import"));
  await page.locator("#impcard .imp.big .ok").waitFor({ timeout: 120000 });
  await shot(page, "import-done", card("Import"));
  await ctx.close();

  // the setup wizard on a Raspberry Pi without a drive yet
  const sctx = await browser.newContext({ ...PHONE, colorScheme: "light", timezoneId: "America/Denver", locale: "en-US" });
  await sctx.route("**/*", (r) => (r.request().url().startsWith(setupBase) ? r.continue() : r.abort()));
  const sp = await sctx.newPage();
  sp.on("dialog", (d) => d.accept());
  await sp.goto(`${setupBase}/setup?code=${setupCode}`);
  await sp.click("#sclaim");
  await sp.locator("#slat").waitFor();
  await sp.fill("#slat", "33.30");
  await sp.fill("#slon", "-108.45");
  await sp.click("#snext");
  await sp.locator("#stz").waitFor();
  await sp.click("#snext");
  await sp.locator("#swhere").waitFor();
  await sp.click("#sskip");
  await sp.locator("#sdrive").waitFor();
  await sp.locator("#sdrive details summary").click();
  await sp.waitForTimeout(300);
  await shot(sp, "setup-storage", sp.locator("#setup"));
  await sctx.close();
  await browser.close();
}

main().catch((e) => { console.error(e); process.exit(1); });
