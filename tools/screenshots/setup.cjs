// The first-run setup's pictures, at phone size, from a new, unclaimed demo server. Run through shoot.sh:
//   node setup.cjs BASE_URL SETUP_CODE OUT_DIR WORK_DIR
// Location: the docs' demo spot on public land (README.md). Address: an example home-network address.
"use strict";
const { Shots, sec, T, json, DESKTOP } = require("./kit.cjs");
const steps = require("./setup_steps.cjs");
const { setupModels } = require("./web_demo.cjs");
const [base, code, out, work, ...only] = process.argv.slice(2);
const S = new Shots({ out, work, only });
const done = (p) => p.context().close();
// always the seven steps of the guides, and the guides' example home address
const info = (page) => page.route("**/web/api/setup/info", async (r) => {
  const res = await r.fetch(), info = steps.withoutDriveStep(await res.json());
  await r.fulfill({ response: res, json: steps.withExampleAddress(info) });
});

const JOBS = {
  async setup() {
    // from the home network, no code: pretend to be a proxy passing on a home-network client. Only looked at
    for (const [size, name] of [[undefined, "setup-home-network"], [DESKTOP, "browser-home-network"]]) {
      const h = await S.open(base, { path: "/", ...(size ? { size } : {}), extra: { extraHTTPHeaders: { "X-Forwarded-For": "192.168.50.20" } } });
      await h.locator(T("setup-claim-home")).waitFor(); await S.part(h, name, "setup"); await done(h);
    }
    const b = await S.open(base, { path: `/setup?code=${code}`, size: DESKTOP }); await b.locator(T("setup-code")).evaluate((e) => { e.value = "ABC-DEF-GHJ"; }); await S.part(b, "browser-setup-code", "setup"); await done(b);

    const p = await S.open(base, { path: null, before: info });
    const next = () => p.locator(T("setup-next")).click(), shot = (name, o) => S.part(p, name, "setup", undefined, o);
    await S.go(p, `${base}/setup?code=${code}`);
    await p.locator(T("setup-code")).evaluate((e) => { e.value = "ABC-DEF-GHJ"; });       // shown only: the real one is still what's sent
    await shot("setup-code");
    await p.locator(T("setup-claim")).click();
    await p.locator(T("setup-spot")).fill("33.30, -108.45"); await shot("setup-location");
    await p.locator(T("setup-restore")).click(); await p.locator(T("restore-file")).waitFor(); await S.screen(p, "setup-restore");
    await p.locator(T("restore-back")).click(); await p.locator(T("setup-spot")).fill("33.30, -108.45"); await next();
    await p.locator(T("setup-zone")).or(p.locator(T("setup-zone-fixed"))).first().waitFor(); await S.rest(p, 300); await shot("setup-timezone"); await next();
    await p.locator(T("setup-phone-home")).waitFor(); await S.rest(p, 500); await shot("setup-address");
    await p.locator(T("setup-phone-away")).click(); await p.locator(T("setup-away")).or(p.locator("#setup-away")).first().fill("https://forecast.example.com"); await shot("setup-address-anywhere");
    await p.locator(T("setup-phone-home")).click();
    // no photos yet: the check is answered here with an empty folder; then Back and on again finds the demo's
    await p.route("**/web/api/admin/sources/test", (r) => json(r, { ok: true, photos: 0, cameras: {} }));
    await next(); await steps.toPhotos(p, T("setup-way-upload")); await shot("setup-photos-empty");
    await p.unroute("**/web/api/admin/sources/test");
    await p.locator(T("setup-back")).click(); await p.locator(T("setup-phone-home")).waitFor(); await next();
    await steps.toPhotos(p, T("setup-found")); await shot("setup-photos"); await next();
    await p.locator(T("setup-animal-bear")).uncheck(); await p.locator(T("setup-animal-elk")).uncheck(); await shot("setup-species"); await next();
    // the models: as they are (none; Download is never pressed), then half way and ready, made up
    await p.locator(T("setup-download")).waitFor(); await shot("setup-models");
    const models = async (state, name) => {
      await p.route("**/web/api/admin/models", (r) => json(r, setupModels(state)));
      await p.locator(T("setup-back")).click(); await p.locator(T("setup-animal-bear")).waitFor(); await next(); await p.locator(T("setup-models")).waitFor(); await S.rest(p, 800);
      await shot(name); await p.unroute("**/web/api/admin/models");
    };
    await models("running", "setup-models-progress"); await models("ready", "setup-models-ready"); await next();
    await p.locator(T("setup-key")).waitFor(); await S.rest(p, 1200);
    await p.locator(T("setup-pair-code")).evaluateAll((es) => es.forEach((e) => { e.textContent = "ABCD-EFGH-JKMN"; }));
    await shot("setup-done");
    await p.locator(T("setup-key-saved")).check(); await p.locator(T("setup-finish")).click(); await p.waitForURL(/\/forecast|\/settings/);
    // right after setup: no models yet, photos waiting
    await S.go(p, base + "/forecast"); await S.screen(p, "web-new-server");
    await S.go(p, base + "/account"); await S.screen(p, "web-new-server-settings");
    // a server at home: pairing over plain http
    await S.go(p, base + "/settings/sharing"); await S.part(p, "settings-pairing-http", sec(p, "This server’s address"));
    await done(p);
  },
};
(async () => { await S.start(); await S.run(JOBS); await S.end(); })().catch((e) => { console.error(e); process.exit(1); });
