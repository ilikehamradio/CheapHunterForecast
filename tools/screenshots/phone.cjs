// Optional: screenshots of the CheapHunter phone app's web build, paired with the local demo server.
// Run through shoot.sh with CHEAPHUNTER_APP set:
//   node phone.cjs APP_URL SERVER_URL ADMIN_TOKEN OUT_DIR PROFILE_DIR
// A fresh, throwaway Chromium profile at a phone-sized viewport; only APP_URL and SERVER_URL (both local) are reachable.
// The app is paired by hand with the example address http://192.0.2.50 (as in the guides): every request to it is
// answered by Playwright from SERVER_URL, so the browser never contacts that address.
const { chromium } = require("playwright");

const [app, server, token, out, profile] = process.argv.slice(2);
const SHOWN = "http://192.0.2.50";
// The browser can reach this computer only. The route below answers or stops every request; under it, a dead local
// proxy (nothing listens on port 9; only 127.0.0.1 goes around it) makes anything the route missed fail
// on this computer too. So nothing can ever be sent to the example address, or to any other.
const LAUNCH = {
  headless: true,
  proxy: { server: "http://127.0.0.1:9", bypass: "127.0.0.1" },
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 2,
  isMobile: true,
  hasTouch: true,
  colorScheme: "light",
  timezoneId: "America/Denver",
  locale: "en-US",
};

async function main() {
  const ctx = await chromium.launchPersistentContext(profile, LAUNCH);
  // Local only. The app tries https first: that request fails here (aborted, as the demo server speaks plain http),
  // which is what brings up the one-time http question. The example address is answered from the demo server, in the
  // browser: nothing is ever sent to it.
  const local = (u) => u.startsWith(app) || u.startsWith(server);
  await ctx.route("**/*", async (r) => {
    const u = r.request().url();
    if (u === SHOWN || u.startsWith(SHOWN + "/")) {
      // the server's event streams never end (fetching one would wait forever): a quiet, empty one stands in
      if (new URL(u).pathname.endsWith("/events")) return r.fulfill({ status: 200, contentType: "text/event-stream", body: ": quiet\n\n", headers: { "access-control-allow-origin": app } });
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
  await page.goto(app + "/forecast");
  // first start: the app's disclaimer, accepted in this throwaway profile (scroll to the end, then accept)
  const gate = page.locator('[data-testid="disclaimer-scroll"]');
  const choices = page.locator('[data-test="connect-choices"]').filter({ visible: true });
  await Promise.race([gate.waitFor(), choices.waitFor()]);
  if (await gate.isVisible()) {
    await gate.evaluate((el) => el.scrollTo(0, el.scrollHeight));
    await page.waitForTimeout(500);
    await page.locator(".accept").click();
  }
  // not connected: "How do you want to connect?" with Scan the code, Someone sent me a key and Type the address
  await choices.waitFor();
  await settle();
  await shot("app-pair");

  // Type the address, so the key shows only as dots (no prefix: the app tries https first, then asks about http).
  // The key box is "Access key or pairing code" (it also takes a code from the server's Add another device); it's
  // found by its type, so a reworded label doesn't stop the run.
  await choices.locator('[data-test="connect-type"]').click();
  const typed = page.locator('[data-test="step-type"]').filter({ visible: true });
  await typed.locator('input[type="url"]').fill(SHOWN.replace("http://", ""));
  await typed.locator('input[type="password"]').fill(token);
  await typed.getByRole("button", { name: "Connect", exact: true }).click();
  const alert = page.locator("ion-alert");
  await alert.waitFor({ state: "visible", timeout: 30000 });
  await settle(600);
  await shot("app-http-question");
  await alert.getByRole("button", { name: "Use http" }).click();
  // after connecting the app opens its Forecast screen; wait for the toast to go away
  await page.getByText(/^(Best sits|When (deer|animals) are moving)/i).first().waitFor({ timeout: 30000 });
  await page.locator("ion-toast").waitFor({ state: "hidden", timeout: 15000 }).catch(() => {});
  await settle(1500);
  await shot("app-forecast");
}

module.exports = { LAUNCH, SHOWN };
if (require.main === module) main().catch((e) => { console.error(e); process.exit(1); });
