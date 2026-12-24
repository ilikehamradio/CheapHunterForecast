// Screenshots of the "tidy the top" offer in Folders & cameras (tidy_demo.cjs: made-up storages answered inside the
// browser), desktop and phone, light and dark: the offer, the write warning, the move in progress, done, and a
// read-only storage. Run through tidy.sh, which starts a local demo server first:
//   node tidy.cjs BASE_URL ADMIN_TOKEN OUT_DIR
// A fresh, throwaway browser context that may only reach BASE_URL. Nothing is moved: the move's calls are answered
// inside the browser, and Move/Continue are never sent to the server.
const { chromium } = require("playwright");
require("./allsec.cjs")(chromium);   // every Settings section on one page (one at a time is checked in layout.cjs)
const { routeTidy } = require("./tidy_demo.cjs");

const [base, token, out] = process.argv.slice(2);
const SIZES = { desktop: { viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 },
  phone: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true } };

async function main() {
  const browser = await chromium.launch({ headless: true });
  for (const [size, opts] of Object.entries(SIZES)) for (const theme of ["light", "dark"]) {
    const ctx = await browser.newContext({ ...opts, colorScheme: theme, locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + "/");
    await page.locator("#token").waitFor();
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    const name = (state) => `${out}/tidy-${state}-${size}-${theme}.png`;
    const box = () => page.locator('.fcstore[data-sid="2"]');
    const open = async (state) => {
      await page.unrouteAll({ behavior: "ignoreErrors" });
      await routeTidy(page, state);
      await page.goto(base + "/#settings/photos");
      await page.reload();
      await box().locator(".fctidy, .fcrow").first().waitFor();
      await page.waitForLoadState("networkidle").catch(() => {});
      await page.waitForTimeout(300);
      await box().scrollIntoViewIfNeeded();
    };
    const style = "nav.tabs,.setnav{position:static !important}#toasts{display:none !important}";
    for (const state of ["offer", "progress", "done", "readonly"]) {
      await open(state);
      await box().screenshot({ path: name(state), animations: "disabled", style });
    }
    // the offer with its destination picker: a new folder (the default), then a camera folder that's there
    await open("offer");
    await box().screenshot({ path: `${out}/offer-v2-${size}-${theme}.png`, animations: "disabled", style });
    await box().locator("[data-tidydest]").selectOption("Creek bottom");
    await box().locator(".fctinto").waitFor();
    await page.waitForTimeout(200);
    await box().screenshot({ path: `${out}/offer-v2-existing-${size}-${theme}.png`, animations: "disabled", style });
    // the write warning: Move… on the offer, the box checked (the dialog is closed again: nothing is sent)
    await open("offer");
    await box().locator("[data-tidygo]").click();
    const dlg = page.locator("dialog.photowarn");
    await dlg.waitFor();
    await dlg.locator("[name=accept]").check();
    await dlg.evaluate((d) => { d.scrollTop = 0; });
    await page.waitForTimeout(200);
    await page.screenshot({ path: name("warning"), animations: "disabled", style, fullPage: false });
    await dlg.locator('button[value="cancel"]').click();
    await ctx.close();
  }
  await browser.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
