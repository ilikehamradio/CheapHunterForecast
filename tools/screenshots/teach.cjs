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
    style: "nav.tabs{position:static !important}" });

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
  await page.locator("#tmsg.okmsg").waitFor();
  await page.waitForTimeout(4000);
  await settle();
  await shot("web-teach-train", page.locator("#teach > .card").nth(1));
  await ctx.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
