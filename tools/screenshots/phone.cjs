// Optional: screenshots of the CheapHunter phone app's web build, paired with the local demo server.
// Run through shoot.sh with CHEAPHUNTER_APP set:
//   node phone.cjs APP_URL SERVER_URL ADMIN_TOKEN OUT_DIR PROFILE_DIR UNCLAIMED_SERVER_URL
// Fresh, throwaway Chromium profiles at a phone-sized viewport with a drawn status bar; only the three URLs (all
// local) are reachable. The app is paired by hand with the example address http://192.168.50.50 (as in the guides):
// every request to it is answered by Playwright from SERVER_URL, so the browser never contacts that address.
// It leaves the demo server with a "Hunting buddy" share key of its own: run it after every other shot.
const { chromium } = require("playwright");

const [app, server, token, out, profile, unclaimed] = process.argv.slice(2);
const SHOWN = "http://192.168.50.50";
const NEVER = "https://forecast.example.com/setup?code=XXX-XXX-XXX";   // a made-up setup link, never opened
const INSETS = { top: 28, topMax: 28, bottom: 20, bottomMax: 20, left: 0, leftMax: 0, right: 0, rightMax: 0 };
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
// Check for new versions: a made-up newer release in the server's status, answered in the browser
const UPDATE = { version: "0.1.29", update_check: true, update_available: true, latest_version: "0.1.30", checked_at: "2026-11-20T06:00:00",
  release_url: "https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/v0.1.30" };

// the phone's status bar and gesture bar, drawn over the page's safe areas
function phoneChrome() {
  const add = () => {
    if (document.getElementById("shot-status")) return;
    const css = document.createElement("style");
    css.textContent = `#shot-status{position:fixed;top:0;left:0;right:0;height:28px;z-index:2147483647;pointer-events:none;display:flex;
      align-items:center;justify-content:space-between;padding:0 16px;font:500 13px Roboto,'Noto Sans',sans-serif;color:#1b1b1b}
      #shot-status svg{fill:currentColor;height:13px;margin-left:4px}
      #shot-gesture{position:fixed;bottom:6px;left:50%;width:108px;margin-left:-54px;height:4px;border-radius:2px;background:#1b1b1b;opacity:.75;z-index:2147483647;pointer-events:none}
      html.ion-palette-dark #shot-status,html.dark #shot-status{color:#f2f2f2} html.ion-palette-dark #shot-gesture,html.dark #shot-gesture{background:#f2f2f2}`;
    document.head.appendChild(css);
    const bar = document.createElement("div");
    bar.id = "shot-status";
    bar.innerHTML = '<span>7:30</span><span><svg viewBox="0 0 24 24"><path d="M12 21 23.6 7A17 17 0 0 0 .4 7z"/></svg>'
      + '<svg viewBox="0 0 26 13"><rect x="0" y="0" width="22" height="13" rx="3"/><rect x="23" y="4" width="2.5" height="5" rx="1"/></svg></span>';
    document.body.appendChild(bar);
    const g = document.createElement("div");
    g.id = "shot-gesture";
    document.body.appendChild(g);
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", add); else add();
}

// One phone: a fresh profile. to: the local server behind the example address; up: false = it doesn't answer;
// ownPhotos: the app is paired with its own address (the look with photos the Android app has), answered from the demo
async function phone(name) {
  const state = { to: server, up: true, update: false, ownPhotos: false };
  const ctx = await chromium.launchPersistentContext(`${profile}-${name}`, LAUNCH);
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: app });
  await ctx.addInitScript(phoneChrome);
  // Local only. The app tries https first: that request fails here (aborted, as the demo server speaks plain http),
  // which is what brings up the one-time http question. The example address is answered from the demo server, in the
  // browser: nothing is ever sent to it.
  await ctx.route("**/*", async (r) => {
    const u = r.request().url(), own = state.ownPhotos && u.startsWith(app + "/") && /^\/(api|web\/api)\//.test(new URL(u).pathname);
    if (own || u === SHOWN || u.startsWith(SHOWN + "/")) {
      if (!state.up) return r.abort("connectionrefused");
      const p = new URL(u);
      // the server's event streams never end (fetching one would wait forever): a quiet, empty one stands in
      if (p.pathname.endsWith("/events")) return r.fulfill({ status: 200, contentType: "text/event-stream", body: ": quiet\n\n", headers: { "access-control-allow-origin": app } });
      const resp = await r.fetch({ url: state.to + p.pathname + p.search, maxRedirects: 0 }).catch(() => null);
      if (!resp) return r.abort();
      if (state.update && r.request().method() === "GET" && p.pathname === "/api/v1/status" && resp.ok())
        return r.fulfill({ response: resp, json: { ...(await resp.json()), ...UPDATE } });
      return r.fulfill({ response: resp });
    }
    return u.startsWith(app + "/") ? r.continue() : r.abort();
  });
  const page = ctx.pages()[0] || (await ctx.newPage());
  const cdp = await ctx.newCDPSession(page);
  await cdp.send("Emulation.setSafeAreaInsetsOverride", { insets: INSETS });
  if (process.env.SHOTS_DEBUG) {
    page.on("console", (m) => console.error("console:", m.text()));
    page.on("requestfailed", (r) => console.error("failed:", r.url()));
  }
  const see = (sel) => page.locator(sel).filter({ visible: true }).first();
  const settle = (ms = 1200) => page.waitForLoadState("networkidle").then(() => page.waitForTimeout(ms));
  const t = {
    ctx, page, state, see, settle,
    shot: async (file, ms = 800) => {
      await page.locator("ion-toast").first().waitFor({ state: "hidden", timeout: 15000 }).catch(() => {});
      await settle(ms);
      await page.screenshot({ path: `${out}/${file}.png`, animations: "disabled" });
      console.log("  shot", file);
    },
    open: async (path) => { await page.goto(app + path); await settle(); },
    top: async (loc) => { await loc.evaluate((e) => e.scrollIntoView({ block: "start" })); await page.waitForTimeout(500); },
    answer: (text) => page.locator("ion-alert").filter({ visible: true }).getByRole("button", { name: text, exact: true }).click(),
    connectButton: () => see("ion-content").getByRole("button", { name: "Connect", exact: true }),
    // the disclaimer of a first start, accepted in this throwaway profile (scroll to the end, then accept)
    start: async () => {
      await page.goto(app + "/forecast");
      const gate = page.locator('[data-testid="disclaimer-scroll"]');
      await gate.or(see('[data-test="connect-choices"]')).first().waitFor();
      if (await gate.isVisible()) {
        await gate.evaluate((el) => el.scrollTo(0, el.scrollHeight));
        await page.waitForTimeout(500);
        await page.locator(".accept").click();
      }
      await see('[data-test="connect-choices"]').waitFor();
    },
    // The question before plain http: one step for a home address, two for any other ("Continue", then "Use http
    // anyway"). shotOf: a picture of the first question.
    allowHttp: async (shotOf) => {
      const alert = page.locator("ion-alert").filter({ visible: true });
      await alert.first().waitFor({ timeout: 30000 });
      if (shotOf) await t.shot(shotOf, 600);
      const home = alert.getByRole("button", { name: "Use http", exact: true });
      if (await home.count()) return home.click();
      await alert.getByRole("button", { name: "Continue", exact: true }).click();
      await page.getByRole("button", { name: "Use http anyway", exact: true }).click();
    },
    // after connecting the app opens its Forecast screen
    connected: async () => { await page.getByText(/^(Best sits|When (deer|animals) are moving)/i).first().waitFor({ timeout: 30000 }); await settle(3000); },
    // Type the address. The key box is "Access key or pairing code" (it also takes a code from the server's Add
    // another device); it's found by its type, so a reworded label doesn't stop the run. The key shows only as dots.
    typeAddress: async (key) => {
      await see('[data-test="connect-type"]').click();
      const typed = see('[data-test="step-type"]');
      await typed.locator('input[type="url"]').fill(SHOWN.replace("http://", ""));
      await typed.locator('input[type="password"]').fill(key);
      await typed.getByRole("button", { name: "Connect", exact: true }).click();
    },
    paste: async (message) => {
      if (!page.url().includes("way=paste")) await t.open("/forecast/pair?way=paste");
      await see("textarea").fill(message);
      await see("textarea").evaluate((e) => { e.scrollTop = 0; e.blur(); });
    },
  };
  t.run = async (steps) => {
    try { await steps(t); }
    catch (e) { if (process.env.SHOTS_DEBUG) await page.screenshot({ path: `${process.env.SHOTS_DEBUG}/phone-error.png` }); throw e; }
    await ctx.close();
  };
  return t;
}

const admin = (method, path, body) => fetch(server + path, { method, headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
  body: body && JSON.stringify(body) }).then(async (r) => { if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${await r.text()}`); return r.status === 204 ? null : r.json().catch(() => null); });

async function main() {
  // the demo's own Hunting buddy and Photo buddy keys make room for the one the app makes here
  const keys = await admin("GET", "/api/v1/share-keys");
  for (const k of keys.keys || keys) if (/buddy$/.test(k.label)) for (const go of ["revoke", "delete"])
    await (go === "revoke" ? admin("POST", `/api/v1/share-keys/${k.key_id}/revoke`) : admin("DELETE", `/api/v1/share-keys/${k.key_id}`));
  let message = "", made = null;   // the key made for the buddy, and the app's message with it

  // before setup: a pasted setup link, and pairing with a server nobody has set up yet
  await (await phone("new")).run(async (t) => {
    await t.start();
    await t.shot("app-pair");      // "How do you want to connect?" with its three choices
    await t.paste(NEVER);
    await t.connectButton().click();
    await t.page.locator("ion-alert").waitFor();
    await t.shot("app-setup-link", 600);
    await t.answer("Cancel");
    t.state.to = unclaimed;
    await t.open("/forecast");
    await t.typeAddress("made-up-key-for-the-picture");
    await t.allowHttp();
    await t.page.locator("ion-alert", { hasText: "isn't set up yet" }).waitFor();
    await t.shot("app-setup-required", 600);
  });

  // the owner's phone
  await (await phone("owner")).run(async (t) => {
    const { page, see } = t;
    await t.start();
    await t.typeAddress(token);
    await t.allowHttp("app-http-question");
    await t.connected();
    await t.shot("app-forecast");
    const oneCamera = async () => { await see('[data-test="pick-cameras"]').selectOption({ label: "Water hole" }); await t.settle(1500); };
    await oneCamera();
    await t.shot("app-forecast-camera");
    const look = (appearance) => page.evaluate((a) => {
      const k = "CapacitorStorage.cheaphunter-settings", s = JSON.parse(localStorage.getItem(k) || "{}");
      localStorage.setItem(k, JSON.stringify({ ...s, appearance: a }));
    }, appearance);
    await page.goto(app + "/favicon.png");
    await look("dark");
    await t.open("/forecast");
    await oneCamera();
    await t.shot("app-forecast-dark");
    await see('[data-test="pick-cameras"]').selectOption("all");
    await t.settle();
    await page.goto(app + "/favicon.png");
    await look("light");
    // no signal: the forecast it saved last
    await t.open("/forecast");
    t.state.up = false;
    await t.open("/forecast");
    await see('[data-test="saved-copy-banner"]').waitFor({ timeout: 30000 });
    await t.shot("app-offline");
    t.state.up = true;

    await t.open("/forecast/pair");
    await see('[data-test="connected-section"]').waitFor();
    await t.shot("app-paired");
    t.state.update = true;
    await t.open("/forecast/pair");
    await see('[data-test="update-notice"]').waitFor({ timeout: 30000 });
    await t.top(see('[data-test="server-tools"]'));
    await t.shot("app-update-check");
    t.state.update = false;

    // Share with someone: the form, the first time days are shared, the key made, a key opened, revoking one
    await t.open("/forecast/share");
    await see("#new-label").fill("Hunting buddy");
    await see("#new-label").evaluate((e) => e.blur());
    await t.shot("app-share-make");
    await see('input[aria-label="Which days animals came"]').click();
    await page.locator("ion-alert").waitFor();
    await t.shot("app-share-activity", 600);
    await t.answer("Cancel");
    const answer = page.waitForResponse((r) => r.request().method() === "POST" && /share-keys$/.test(new URL(r.url()).pathname));
    await see("ion-content").getByRole("button", { name: "Make a key to send" }).click();
    made = await (await answer).json();
    await page.getByText("Key made for Hunting buddy").waitFor();
    await t.shot("app-share-created");
    await see("ion-content").getByRole("button", { name: "Copy", exact: true }).click();
    message = (await page.evaluate(() => navigator.clipboard.readText())).split("https://forecast.example.com").join(SHOWN);
    if (!message.includes(SHOWN)) throw new Error("the copied share message holds no server address");
    await t.open("/forecast/share");
    const row = page.locator(".keyrow").filter({ hasText: "Neighbor", visible: true }).first();
    await row.click();
    await see(".stack.edit").waitFor();
    await t.top(page.getByText("Your share keys", { exact: true }).filter({ visible: true }).first());
    await t.shot("app-share-edit");
    await see(".stack.edit").getByRole("button", { name: "Revoke key" }).click();
    await page.locator("ion-alert").waitFor();
    await t.shot("app-share-revoke", 600);
    await t.answer("Cancel");

    // Last 14 days with photos, as the Android app shows it: paired with the app's own address
    t.state.ownPhotos = true;
    await page.evaluate(() => localStorage.removeItem("CapacitorStorage.cheaphunter-forecast-server"));
    await t.paste(JSON.stringify({ v: 1, kind: "cheaphunter-forecast", url: app, token, role: "admin" }));
    await t.connectButton().click();
    const asked = page.locator("ion-alert"), up = page.getByText(/^(Best sits|When (deer|animals) are moving)/i).first();
    await asked.or(up).first().waitFor({ timeout: 30000 });
    if (await asked.isVisible()) await t.allowHttp();
    await t.connected();
    await t.open("/forecast/season");
    await see('[data-test="recent"]').waitFor({ timeout: 30000 });
    await t.settle(2500);
    await t.top(see('[data-test="cams"]'));
    await t.shot("app-activity", 1000);
    // the forecast's menu, then the Gallery in it (every photo by date)
    await t.open("/forecast");
    await see('[data-test="menu-button"]').click();
    await see('[data-test="gallery"]').waitFor();
    await t.shot("app-menu", 800);
    await see('[data-test="gallery"]').click();
    await page.locator(".tile img.on").nth(8).waitFor({ timeout: 30000 });
    await t.settle(1500);
    await t.shot("app-gallery");
  });

  // the buddy's phone: the app's own message pasted (with the example home address), connected, then revoked
  await (await phone("buddy")).run(async (t) => {
    await t.start();
    await t.paste(message);
    await t.shot("app-share-paste");
    await t.connectButton().click();
    await t.allowHttp();
    await t.connected();
    await t.open("/forecast/pair");
    await t.see('[data-test="connected-section"]').waitFor();
    await t.shot("app-guest-key");
    await admin("POST", `/api/v1/share-keys/${made.key_id}/revoke`);
    await t.open("/forecast");
    await t.page.getByText(/didn't accept this key/).first().waitFor({ timeout: 30000 });
    await t.shot("app-revoked");
  });
}

module.exports = { LAUNCH, SHOWN };
if (require.main === module) main().catch((e) => { console.error(e); process.exit(1); });
