// Screenshots of the new pages (/next/, tools/build_next_ui.sh) for the guide that says how to try them and get back.
// Run through shoot.sh:  node newpages.cjs BASE_URL ADMIN_TOKEN OUT_DIR WORK_DIR
// Fresh, throwaway contexts that may only reach BASE_URL. Nothing is saved: the switch is only looked at.
const { chromium } = require("playwright");
const { shows } = require("./workpath.cjs");

const [base, token, out, work] = process.argv.slice(2);
const PHONE = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true };
const DESKTOP = { viewport: { width: 1280, height: 860 }, deviceScaleFactor: 1 };

async function main() {
  const browser = await chromium.launch({ headless: true });
  for (const size of [DESKTOP, PHONE]) {
    const ctx = await browser.newContext({ ...size, colorScheme: "light", timezoneId: "America/Denver", locale: "en-US" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    // (the new pages keep an event stream open, so the network never goes idle)
    const settle = (ms = 1500) => page.waitForLoadState("load").then(() => page.waitForTimeout(ms));
    const shot = async (name) => {
      if (await shows(page, work)) throw new Error(`${name}: the page shows the work folder path`);
      await page.screenshot({ path: `${out}/${name}.png`, animations: "disabled" });
      console.log("  shot", name);
    };
    await page.goto(base + "/");                           // sign in on the older pages, then follow their own link
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.getByRole("link", { name: "Open the new pages" }).filter({ visible: true }).first().click();
    await page.waitForURL(/\/next\//);
    await page.getByText(/when (deer|animals) are moving/i).first().waitFor();
    await settle(2000);
    await shot(size === PHONE ? "new-pages-phone" : "new-pages");
    if (size === PHONE) {
      await page.goto(base + "/next/account");
      const back = page.locator("[data-test=set-old]");
      await back.waitFor();
      await settle();
      await back.scrollIntoViewIfNeeded();
      await shot("new-pages-back");
    }
    await ctx.close();
  }
  await browser.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
