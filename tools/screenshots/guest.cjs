// The shared view's documentation shots: made-up demo share keys signed in on the web page, which then shows the
// owner's page, read-only (app.js guest mode). Run through shoot.sh, which starts the demo server and makes the keys:
//   GUEST_ACT_KEY=chs_... GUEST_PHOTO_KEY=chs_... [OWNER_KEY=chs_...] node guest.cjs BASE_URL OUT_DIR
// With COMPARE_DIR (and ADMIN_TOKEN) set it also saves full pages of the owner's page and the shared view (with
// and without photos) at 1280 px dark and 360 px light, to look at side by side (not for the docs).
// A fresh, throwaway Chromium context that may only reach the local demo server.
const { chromium } = require("playwright");

const [base, out] = process.argv.slice(2);
const key = process.env.GUEST_ACT_KEY, photoKey = process.env.GUEST_PHOTO_KEY;

async function open(browser, width, k, theme, sel) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, deviceScaleFactor: width < 500 ? 2 : 1,
    colorScheme: theme || "light", locale: "en-US", timezoneId: "America/Denver" });
  if (theme) await ctx.addInitScript((t) => localStorage.setItem("chf-theme", t), theme);
  if (sel) await ctx.addInitScript((v) => localStorage.setItem("chf-sel", v), sel);
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const page = await ctx.newPage();
  await page.goto(base + "/");
  await page.locator("#token").waitFor();
  await page.fill("#token", k);
  await page.click("#loginform button[type=submit]");
  if (k.startsWith("chs_")) await page.locator("#app:not([hidden]) .gbadge").waitFor({ timeout: 15000 });
  await page.locator("#app:not([hidden]) #best .sit, #app:not([hidden]) #best .mv").first().waitFor({ timeout: 15000 });
  await page.waitForLoadState("networkidle");
  return { ctx, page };
}

async function main() {
  if (!key || !photoKey) throw new Error("GUEST_ACT_KEY or GUEST_PHOTO_KEY isn't set (shoot.sh makes them)");
  const browser = await chromium.launch({ headless: true });
  const style = "nav.tabs{position:static !important}";
  for (const [width, name] of [[1280, "web-guest-view"], [360, "web-guest-phone"]]) {
    const { ctx, page } = await open(browser, width, key);
    await page.waitForTimeout(300);
    if (width > 500) {
      // the top of the page: header, notices, status cards and This week
      const week = await page.locator("#week").boundingBox();
      await page.screenshot({ path: `${out}/${name}.png`, fullPage: true, animations: "disabled", style,
        clip: { x: 0, y: 0, width, height: week.y + week.height + 16 } });
      // the season log: the day's visits as text, without photos
      await page.locator("#log").screenshot({ path: `${out}/web-guest-activity.png`, animations: "disabled", style });
    } else {
      await page.screenshot({ path: `${out}/${name}.png`, animations: "disabled" });
    }
    await ctx.close();
  }
  // with the opt-in Photos permission: the season log with its thumbnails, as on the owner's page
  const { ctx, page } = await open(browser, 1280, photoKey);
  await page.locator("#log").scrollIntoViewIfNeeded();
  // the season log opens on Last 14 days, a page of cards: each thumbnail comes as it nears the screen, so go past them all
  await page.evaluate(async () => { const r = document.querySelector("#log").getBoundingClientRect();
    for (let y = scrollY + r.top; y < scrollY + r.bottom; y += 500) { scrollTo(0, y); await new Promise((go) => setTimeout(go, 60)); } });
  await page.waitForFunction(() => !document.querySelector("#log .frame.busy"), null, { timeout: 15000 });
  await page.locator("#log").scrollIntoViewIfNeeded();
  await page.locator("#log").screenshot({ path: `${out}/web-guest-photos.png`, animations: "disabled", style });
  await ctx.close();
  // a property owner's Privileged key: its Gallery, on a computer (the notice and the photos) and on a phone (the tabs)
  const ownerKey = process.env.OWNER_KEY;
  if (ownerKey) for (const [width, name] of [[1280, "web-owner-gallery"], [390, "web-owner-phone"]]) {
    const { ctx: c, page: p } = await open(browser, width, ownerKey);
    await p.click('nav.tabs a[data-view="gallery"]');
    await p.locator(".gt img").first().waitFor();
    await p.evaluate(() => scrollTo(0, 0));
    await p.waitForLoadState("networkidle");
    await p.waitForTimeout(800);
    await p.screenshot({ path: `${out}/${name}.png`, animations: "disabled" });
    await c.close();
  }
  const cmp = process.env.COMPARE_DIR, admin = process.env.ADMIN_TOKEN;
  if (cmp && admin) for (const [width, theme] of [[1280, "dark"], [360, "light"]])
    for (const [who, k] of [["owner", admin], ["guest-photos", photoKey], ["guest-nophotos", key]]) {
      // the demo keys see property 2: the owner's page is shown for the same property, to compare like with like
      const { ctx: c, page: p } = await open(browser, width, k, theme, who === "owner" ? '{"properties":[2],"cameras":[]}' : null);
      const h = await p.evaluate(() => document.documentElement.scrollHeight);       // bring every thumbnail in
      for (let y = 0; y < h; y += 600) { await p.evaluate((v) => scrollTo(0, v), y); await p.waitForTimeout(40); }
      await p.evaluate(() => scrollTo(0, 0));
      await p.waitForFunction(() => !document.querySelector("#app .frame.busy"), null, { timeout: 20000 }).catch(() => {});
      await p.screenshot({ path: `${cmp}/${width}-${theme}-${who}.png`, fullPage: true, animations: "disabled", style });
      await c.close();
    }
  await browser.close();
}

main().catch((e) => { console.error(e); process.exit(1); });
