// The How to page's shots (web-howto, web-howto-article): /howto on the local demo server, searched and one how-to
// opened. Run through shoot.sh:  node howto.cjs BASE_URL OUT_DIR
// A fresh, throwaway browser that may only reach the local demo server; the page needs no token.
const { chromium } = require("playwright");

const [base, out] = process.argv.slice(2);

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const page = await ctx.newPage();
  await page.goto(base + "/howto");
  await page.locator('[data-test="howto-row"]').first().waitFor();
  await page.fill("#q", "camra direction");
  await page.locator('[data-test="howto-result"]').first().waitFor();
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${out}/web-howto.png`, animations: "disabled" });
  await page.locator('[data-test="howto-result"]').first().click();
  await page.locator('[data-test="howto-article"] img').first().waitFor();
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${out}/web-howto-article.png`, animations: "disabled" });
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
