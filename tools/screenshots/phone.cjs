// Optional: screenshots of the CheapHunter phone app's web build, paired with the local demo server.
// Run through shoot.sh with CHEAPHUNTER_APP set:
//   node phone.cjs APP_URL SERVER_URL ADMIN_TOKEN OUT_DIR PROFILE_DIR
// A fresh, throwaway Chromium profile at a phone-sized viewport; only APP_URL and SERVER_URL (both local) are reachable.
// The app is paired by hand with the example address http://192.168.1.50 (as in the guides): every request to it is
// answered by Playwright from SERVER_URL, so the browser never contacts that address.
const { chromium } = require("playwright");

const [app, server, token, out, profile] = process.argv.slice(2);
const SHOWN = "http://192.168.1.50";

async function main() {
  const ctx = await chromium.launchPersistentContext(profile, {
    headless: true,
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    colorScheme: "light",
    timezoneId: "America/Denver",
    locale: "en-US",
  });
  // Local only. The app tries https first: that request fails here (aborted, as the demo server speaks plain http),
  // which is what brings up the one-time http question. The example address is answered from the demo server, in the
  // browser: nothing is ever sent to it.
  const local = (u) => u.startsWith(app) || u.startsWith(server);
  await ctx.route("**/*", async (r) => {
    const u = r.request().url();
    if (u === SHOWN || u.startsWith(SHOWN + "/")) {
      const resp = await r.fetch({ url: server + u.slice(SHOWN.length), maxRedirects: 0 }).catch(() => null);
      return resp ? r.fulfill({ response: resp }) : r.abort();
    }
    return local(u) ? r.continue() : r.abort();
  });
  const page = ctx.pages()[0] || (await ctx.newPage());
  const shot = (name) => page.screenshot({ path: `${out}/${name}.png`, animations: "disabled" });
  const settle = (ms = 800) => page.waitForLoadState("networkidle").then(() => page.waitForTimeout(ms));

  if (process.env.SHOTS_DEBUG) {
    page.on("console", (m) => console.error("console:", m.text()));
    page.on("requestfailed", (r) => console.error("failed:", r.url()));
  }
  try { await steps(page, shot, settle); }
  catch (e) { if (process.env.SHOTS_DEBUG) await page.screenshot({ path: process.env.SHOTS_DEBUG + "/phone-error.png" }); throw e; }
  await ctx.close();
}

async function steps(page, shot, settle) {
  await page.goto(app + "/forecast/pair");
  // first start: the app's disclaimer, accepted in this throwaway profile (scroll to the end, then accept)
  const gate = page.locator('[data-testid="disclaimer-scroll"]');
  const pairText = page.getByText("Pair with your server");
  await Promise.race([gate.waitFor(), pairText.waitFor()]);
  if (await gate.isVisible()) {
    await gate.evaluate((el) => el.scrollTo(0, el.scrollHeight));
    await page.waitForTimeout(500);
    await page.locator(".accept").click();
  }
  await pairText.waitFor();
  await settle();
  await shot("app-pair");

  // by hand, so the key shows only as dots
  await page.getByText("Enter by hand").click();
  await page.getByLabel("Server address").fill(SHOWN);
  await page.getByLabel("Access key", { exact: true }).fill(token);
  await page.locator(".actions").filter({ has: page.getByLabel("Server address") }).getByRole("button", { name: "Pair" }).click();
  const alert = page.locator("ion-alert");
  await alert.waitFor({ state: "visible", timeout: 30000 });
  await settle(600);
  await shot("app-http-question");
  await alert.getByRole("button", { name: "Use http" }).click();
  // after pairing the app opens its Forecast screen; wait for the "Paired" toast to go away
  await page.getByText(/^Best sits/i).first().waitFor({ timeout: 30000 });
  await page.locator("ion-toast").waitFor({ state: "hidden", timeout: 15000 }).catch(() => {});
  await settle(1500);
  await shot("app-forecast");
}

main().catch((e) => { console.error(e); process.exit(1); });
