// Optional: screenshots of the CheapHunter phone app's web build, paired with the local demo server.
// Run through shoot.sh with CHEAPHUNTER_APP set:
//   node phone.cjs APP_URL SERVER_URL ADMIN_TOKEN OUT_DIR PROFILE_DIR
// A fresh, throwaway Chromium profile at a phone-sized viewport; only APP_URL and SERVER_URL (both local) are reachable.
const { chromium } = require("playwright");

const [app, server, token, out, profile] = process.argv.slice(2);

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
  // Local only. The app tries https first: that request fails here (the demo server speaks plain http), which is
  // what brings up the one-time http question.
  const local = (u) => u.startsWith(app) || u.startsWith(server) || u.startsWith(server.replace("http:", "https:"));
  await ctx.route("**/*", (r) => (local(r.request().url()) ? r.continue() : r.abort()));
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

  const payload = JSON.stringify({ v: 1, kind: "cheaphunter-forecast", url: server, token, role: "admin" });
  await page.locator("textarea").fill(payload);
  await page.getByRole("button", { name: "Pair" }).first().click();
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
