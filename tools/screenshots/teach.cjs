// Screenshots of the Teach page at phone size, from teach_demo.py's made-up data. Run through teach.sh:
//   node teach.cjs BASE_URL ADMIN_TOKEN OUT_DIR PROFILE_DIR
// A fresh, throwaway Chromium profile that may only reach BASE_URL (the local demo server).
const { chromium } = require("playwright");

const [base, token, out, profile] = process.argv.slice(2);

async function main() {
  const ctx = await chromium.launchPersistentContext(profile, {
    headless: true, viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    colorScheme: "light", timezoneId: "America/Denver", locale: "en-US",
  });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const page = ctx.pages()[0] || (await ctx.newPage());
  const settle = () => page.waitForLoadState("networkidle").then(() => page.waitForTimeout(500));
  const shot = (name, el) => (el || page).screenshot({ path: `${out}/${name}.png`, animations: "disabled",
    style: "nav.tabs{position:static !important} #toasts{display:none !important}" });

  await page.goto(base + "/");
  await page.fill("#token", token);
  await page.click("#loginform button[type=submit]");
  await page.locator("#app:not([hidden])").waitFor();
  await page.goto(base + "/#teach");
  await page.locator(".tcrop img").waitFor();
  await settle();
  // label a few made-up crops so the progress bars show something
  for (const lab of ["buck", "doe", "doe", "buck", "doe", "fawn", "doe", "buck"]) {
    await page.click(`button[data-label="${lab}"]`);
    await page.locator(".tcrop img").waitFor();
    await settle();
  }
  await page.locator("#teach").scrollIntoViewIfNeeded();
  await shot("web-teach-label", page.locator("#teach > .card").first());
  await page.click("#ttrain");
  await page.locator("#toasts .toast.ok").waitFor();
  await page.waitForTimeout(4000);
  await settle();
  await shot("web-teach-train", page.locator("#teach > .card").nth(1));
  await ctx.close();

  // Desktop shots that need animal-looking photos (the cartoon silhouettes): the Bucks and Photos sections and the
  // photo viewer opened from the season log.
  const browser = await chromium.launch({ headless: true });
  const dctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: "light", timezoneId: "America/Denver", locale: "en-US" });
  await dctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const d = await dctx.newPage();
  const dsettle = () => d.waitForLoadState("networkidle").then(() => d.waitForTimeout(800));
  await d.goto(base + "/");
  await d.fill("#token", token);
  await d.click("#loginform button[type=submit]");
  await d.locator("#app:not([hidden])").waitFor();
  await d.locator("#weekgrid table, #week .note").first().waitFor();
  await dsettle();
  // a section from its top down to the bottom of `last` (the galleries are long, and their photos load lazily)
  const clipShot = async (name, section, last) => {
    await last.scrollIntoViewIfNeeded();
    await dsettle();
    await d.waitForFunction((sel) => [...document.querySelectorAll(sel + " img")].filter((i) => i.getBoundingClientRect().top < innerHeight)
      .every((i) => i.complete), section);
    await d.addStyleTag({ content: "nav.tabs{position:static !important}" });
    const top = await d.locator(section).boundingBox(), end = await last.boundingBox();
    await d.screenshot({ path: `${out}/${name}.png`, animations: "disabled", fullPage: true,
      clip: { x: top.x, y: top.y + (await d.evaluate(() => scrollY)), width: top.width, height: end.y + end.height - top.y + 6 } });
  };
  if (await d.locator("#bucks h2").count()) await clipShot("web-bucks", "#bucks", d.locator("#bucks a.shot").nth(5));
  await clipShot("web-photos", "#photos", d.locator("#photos [data-more]").first());
  // the photo viewer: a busy day in the season log, then its first photo
  await d.locator("#cal td.cd .cn").last().click();
  await d.locator("#daycard img").first().waitFor();
  await d.locator("#daycard img").first().click();
  await d.locator("#lightbox:not([hidden]) img").waitFor();
  await d.waitForFunction(() => document.querySelector("#lightbox img").complete);
  await d.waitForTimeout(300);
  await d.screenshot({ path: `${out}/web-lightbox.png`, animations: "disabled" });
  // its Wrong animal?: Teach with that photo's animal first, under a note naming the photo, with a way back
  await d.click("#lbwrong");
  await d.locator("#tmine").waitFor();
  await d.locator(".tcrop img").waitFor();
  await d.waitForFunction(() => document.querySelector(".tcrop img").complete);
  await dsettle();
  await d.addStyleTag({ content: "nav.tabs{position:static !important} #toasts{display:none !important}" });
  { const a = await d.locator("#teach h2").boundingBox(), b = await d.locator("#teach .tbtns").boundingBox();
    await d.screenshot({ path: `${out}/web-teach-from-photo.png`, animations: "disabled",
      clip: { x: a.x - 8, y: a.y - 8, width: Math.min(1280 - a.x + 8, Math.max(a.width, b.width) + 16), height: b.y + b.height - a.y + 16 } }); }
  await browser.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
