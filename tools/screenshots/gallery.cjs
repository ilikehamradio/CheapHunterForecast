// The Gallery's screenshots, from a local demo server only. Run through gallery.sh:
//   node gallery.cjs BASE_URL ADMIN_TOKEN OUT_DIR [ALL_DIR]
// OUT_DIR gets the guide's pictures (web-gallery, -select, -photo, -animal, -fix); ALL_DIR, when given, every state on both sizes.
const { chromium } = require("playwright");
const fs = require("node:fs");
const [base, token, out, all] = process.argv.slice(2);
const SIZES = { desktop: { viewport: { width: 1280, height: 900 } },
  phone: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true } };

async function main() {
  const browser = await chromium.launch({ headless: true });
  const open = async (size, theme) => {
    const ctx = await browser.newContext({ ...SIZES[size], colorScheme: theme, locale: "en-US", timezoneId: "America/Denver", acceptDownloads: true });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + "/#gallery");
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator(".gt img").first().waitFor();
    return page;
  };
  // the grid from its bar down, every small picture in it
  const grid = async (page, y) => {
    await page.evaluate((d) => scrollTo(0, document.getElementById("gallerybox").getBoundingClientRect().top + scrollY - (getComputedStyle(document.querySelector("nav.tabs")).position === "sticky" ? document.querySelector("nav.tabs").offsetHeight : 0) + d), y || 0);
    await page.waitForTimeout(400);
    await page.waitForFunction(() => [...document.querySelectorAll(".gt")].every((t) => t.querySelector("img,.gbad")));
    await page.waitForTimeout(300);
  };
  const opened = async (page, n) => { await page.locator(".gt").nth(n).click(); await page.waitForFunction(() => document.querySelectorAll(".gvslide .gvpic img").length >= 4).catch(() => {}); await page.waitForTimeout(500); };

  let page = await open("desktop", "light");
  await grid(page); await page.screenshot({ path: `${out}/web-gallery.png` });
  await page.click("#gsel"); for (const n of [0, 2, 3]) await page.locator(".gt").nth(n).click();
  await page.waitForTimeout(200); await page.screenshot({ path: `${out}/web-gallery-select.png` });
  await page.click("#gcancel"); await opened(page, 3); await page.locator("#gvwrong").waitFor(); await page.screenshot({ path: `${out}/web-gallery-photo.png` });
  await page.click("#gvx"); await page.selectOption("#ganimals", "buck"); await page.waitForFunction(() => /Buck/.test(document.querySelector("#gbar .gsay").textContent)); await page.waitForTimeout(500);
  await grid(page); await page.screenshot({ path: `${out}/web-gallery-animal.png` });
  await opened(page, 1); await page.click("#gvwrong"); await page.locator(".gvfix .fixpick").first().waitFor(); await page.waitForTimeout(400); await page.screenshot({ path: `${out}/web-gallery-fix.png` });
  await page.context().close();
  if (all) {
    fs.mkdirSync(all, { recursive: true });
    for (const size of ["desktop", "phone"]) for (const theme of ["light", "dark"]) {
      page = await open(size, theme);
      const shot = (name) => page.screenshot({ path: `${all}/server-${name}-${size}-${theme}.png` });
      await shot("top"); await grid(page); await shot("grid");
      if (theme === "light") {
        await page.click("#gdate"); await page.waitForTimeout(200); await shot("date"); await page.click(".gcalx");
        await grid(page); await page.click("#gsel"); for (const n of [0, 2, 3]) await page.locator(".gt").nth(n).click(); await shot("selecting");
        let k = 0; await page.route("**/original", async (r) => { await new Promise((ok) => setTimeout(ok, 500)); return k++ === 1 ? r.fulfill({ status: 404, json: { detail: "This photo's file isn't in the photo folder any more." } }) : r.continue(); });
        await page.click("#gsave"); await page.waitForTimeout(800); await shot("saving"); await page.locator("#gact0").waitFor(); await shot("saved"); await page.locator("#gbar button").last().click();
        await grid(page); await opened(page, 1); await shot("photo");
        await page.click("#gvshare"); await page.locator("#gvsay.on").waitFor(); await shot("share"); await page.locator("#gvsay button").last().click(); await page.click("#gvx");
        await page.selectOption("#selpick", { index: 2 }); await page.waitForTimeout(800); await page.evaluate(() => scrollTo(0, 0)); await page.waitForTimeout(300); await shot("one-camera");
        await page.route("**/api/v1/gallery/days*", (r) => r.fulfill({ json: { days: [], undated: 0 } }));
        await page.selectOption("#selpick", { index: 3 }); await page.waitForTimeout(500); await shot("empty-camera");
        await page.selectOption("#selpick", "all"); await page.waitForTimeout(500); await shot("empty");
      }
      await page.context().close();
    }
  }
  await browser.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
