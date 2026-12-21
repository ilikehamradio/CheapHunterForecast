// The shared view's documentation shots: a made-up demo share key (forecast and activity, one property) signed in
// on the web page. Run through shoot.sh, which starts the demo server and makes the key:
//   GUEST_ACT_KEY=chs_... node guest.cjs BASE_URL OUT_DIR
// A fresh, throwaway Chromium context that may only reach the local demo server.
const { chromium } = require("playwright");

const [base, out] = process.argv.slice(2);
const key = process.env.GUEST_ACT_KEY;

async function main() {
  if (!key) throw new Error("GUEST_ACT_KEY isn't set (shoot.sh makes it)");
  const browser = await chromium.launch({ headless: true });
  for (const [width, name] of [[1280, "web-guest-view"], [360, "web-guest-phone"]]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, deviceScaleFactor: width < 500 ? 2 : 1,
      colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + "/");
    await page.locator("#token").waitFor();
    await page.fill("#token", key);
    await page.click("#loginform button[type=submit]");
    await page.locator("#gbest .sit").first().waitFor({ timeout: 15000 });
    await page.locator("#gactbody .card").first().waitFor({ timeout: 15000 });
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(300);
    const style = "nav.tabs{position:static !important}";
    if (width > 500) {
      // the top of the page: header, notice, pickers and This week
      const top = await page.locator("#guest").boundingBox(), week = await page.locator("#gweek").boundingBox();
      await page.screenshot({ path: `${out}/${name}.png`, fullPage: true, animations: "disabled", style,
        clip: { x: 0, y: Math.max(0, top.y - 8), width, height: week.y + week.height - top.y + 16 } });
      await page.locator("#gact").screenshot({ path: `${out}/web-guest-activity.png`, animations: "disabled", style });
    } else {
      await page.screenshot({ path: `${out}/${name}.png`, animations: "disabled" });
    }
    await ctx.close();
  }
  await browser.close();
}

main().catch((e) => { console.error(e); process.exit(1); });
