// The web pages' pictures, from the demo server. Run through shoot.sh:
//   node web.cjs BASE_URL ADMIN_TOKEN OUT_DIR WORK_DIR [JOB ...]
// Settings and forms are at phone size, one section at a time; the main screens are at computer size. Answers the demo can't
// give (a running job, a NAS, a cloud sign-in) are made up inside the browser: nothing is signed in to, moved or replaced.
"use strict";
const fs = require("node:fs");
const { Shots, sec, T, json, DESKTOP } = require("./kit.cjs");
const { routePicker } = require("./picker_demo.cjs");
const { routeFolders } = require("./folders_demo.cjs");

const [base, token, out, work, ...only] = process.argv.slice(2);
const S = new Shots({ out, work, only });
const PW = "example-password-for-the-docs";
const phone = (path, o = {}) => S.open(base, { key: token, path, ...o });
const desk = (path, o = {}) => S.open(base, { key: token, path, size: DESKTOP, ...o });
const done = (p) => p.context().close();
// the server's status with some of it made up
const status = (page, change) => page.route("**/api/v1/status", async (r) => { const res = await r.fetch(), j = await res.json(); change(j); await r.fulfill({ response: res, json: j }); });
const sources = (page, change) => page.route("**/web/api/admin/sources", async (r) => { const res = await r.fetch(), j = await res.json(); change(j); await r.fulfill({ response: res, json: j }); });
const J = (kind, label, dn, total, eta, rate, cancel) => ({ kind, label, note: "", done: dn, total, percent: Math.floor((dn * 100) / total), rate_per_min: rate, eta_seconds: eta, cancel: cancel || null });

const JOBS = {
  async signin() {
    const p = await S.open(base, { path: "/signin" });
    await S.screen(p, "web-sign-in");
    await p.locator(T("signin-key")).fill("not-the-right-key");
    await p.locator(T("signin-go")).click();
    await p.locator(T("signin-error")).waitFor();
    await S.screen(p, "web-sign-in-error");
    await S.go(p, base + "/signin");
    await p.locator(T("signin-key")).fill("ABCD-EFGH-JKMN");
    await S.screen(p, "web-sign-in-code");
    await done(p);
  },
  async week() {
    const p = await desk("/forecast");
    await p.locator(T("day-chance")).waitFor();
    await S.screen(p, "web-report-hero");
    await S.part(p, "forecast-day-chance", p.locator(T("day-chance")).locator("xpath=ancestor::section[1]"));
    await S.part(p, "forecast-hours", p.locator(T("hour-chances")).locator("xpath=ancestor::section[1]"));
    await S.part(p, "web-best-sits-and-week", "filters", "week-ahead", { max: 1700 });
    await p.locator(T("pick-cameras")).selectOption({ label: "Pick cameras…" });
    await S.screen(p, "web-camera-picker");
    await done(p);
    const d = await desk("/forecast", { theme: "dark" });
    await S.screen(d, "web-report-dark");
    await done(d);
    const f = await phone("/forecast");
    await S.screen(f, "web-report-phone");
    await f.locator(T("week-row")).nth(1).tap();
    await S.rest(f);
    await S.screen(f, "web-week-day-phone");
    await done(f);
  },
  async needs() {
    const p = await phone(null, { before: (q) => status(q, (j) => Object.assign(j, { version: "0.1.29", update_check: true, update_available: true, latest_version: "0.1.30",
      checked_at: "2026-11-02T06:00:00", release_url: "https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/v0.1.30" })) });
    await S.go(p, base + "/forecast");
    await S.screen(p, "web-banner-update");
    await S.go(p, base + "/settings/status");
    await S.part(p, "settings-updates", sec(p, "This server"), sec(p, "Updates"));
    await done(p);
  },
  async season() {
    const p = await desk("/forecast/season");
    await p.locator(T("range-custom")).waitFor();
    await S.screen(p, "web-season-range");
    await p.locator(T("range-custom")).click();
    await p.locator(T("custom-from")).waitFor();
    const to = new Date(Date.now() - 7 * 864e5), day = (d) => d.toISOString().slice(0, 10);
    await p.locator(T("custom-from")).fill(day(new Date(to - 6 * 864e5)));
    await p.locator(T("custom-to")).fill(day(to));
    await S.screen(p, "web-season-custom");
    await p.locator(T("view-calendar")).click();
    await S.rest(p);
    await S.screen(p, "web-season-log");
    await done(p);
    const d = await desk("/forecast/season", { theme: "dark" });
    await d.locator(T("view-calendar")).click();
    await S.screen(d, "web-season-log-dark");
    await done(d);
    const f = await phone("/forecast/season");
    await S.screen(f, "web-season-phone");
    await done(f);
  },
  async trip() {
    const p = await phone("/settings/cameras");
    await S.part(p, "settings-visits", sec(p, "Trips to your cameras"));
    await S.go(p, base + "/forecast");
    await p.locator(T("menu-button")).click();
    await S.screen(p, "web-menu");
    await p.locator(T("log-visit")).click();
    await S.rest(p);
    await S.screen(p, "web-log-visit");
    await done(p);
  },
  async patterns() { const p = await desk("/patterns"); await S.screen(p, "web-patterns"); await done(p); },
  async method() { const p = await phone("/how-it-works"); await S.screen(p, "web-method"); await done(p); },
  async howto() {
    const p = await desk("/howto");
    await p.locator(T("howto-q")).fill("camra direction");
    await p.locator(T("howto-result")).first().waitFor();
    await S.screen(p, "web-howto");
    await p.locator(T("howto-result")).first().click();
    await p.locator(`${T("howto-article")} img`).first().waitFor();
    await S.screen(p, "web-howto-article");
    await done(p);
  },
  async overview() { const p = await phone("/account"); await S.screen(p, "settings-overview"); await S.part(p, "settings-server-list", sec(p, "On this server"), "sign-out"); await done(p); },
  async statusPage() {
    const p = await phone("/settings/status");
    await p.locator(T("status-total")).waitFor();
    await S.part(p, "settings-server-status", sec(p, "Right now"), sec(p, "Photos"));
    await S.part(p, "settings-job-history", sec(p, "Job history"));
    await done(p);
    const busy = (detector) => (j) => {
      j.detector_installed = detector; j.queue = { ...j.queue, pending: 13240 };
      j.activity = { ...j.activity, phase: detector ? "spotting" : "waiting_models", checking: false, pass: detector ? { done: 5600, total: 18840, percent: 29 } : null,
        rate_per_min: detector ? 101.6 : null, eta_seconds: detector ? 7800 : null, counts: { ...j.activity.counts, done: j.activity.counts.done + (detector ? 5600 : 0), waiting: 13240 },
        last_check_ago_s: 180, next_check_in_s: 120, error: null };
    };
    for (const [name, how] of [["settings-photo-source-working", busy(true)], ["settings-photo-source-models", busy(false)], ["web-banner-jobs", (j) => {
      j.queue = { ...j.queue, pending: 17600 };
      j.activity = { ...j.activity, phase: "spotting", checking: false, pass: { done: 1240, total: 18840, percent: 6 }, rate_per_min: 95, eta_seconds: 7200, counts: { ...j.activity.counts, waiting: 17600 }, error: null,
        jobs: [J("spotting", "Spotting animals", 1240, 18840, 7200, 95), J("linkcheck", "Checking storage", 9000, 18840, 240, null, "web/api/admin/photos/check/cancel"), J("merge", "Bringing in results", 600, 2400, 180, null)] };
    }]]) {
      const q = await phone(null, { before: (x) => status(x, how) });
      await S.go(q, base + "/settings/status");
      await S.part(q, name, sec(q, "Right now"), sec(q, "Photos"));
      await done(q);
    }
  },
  async storages() {
    const p = await phone("/settings/photos");
    await S.part(p, "settings-photo-source", sec(p, "Where your photos are"));
    await done(p);
    const f = await phone(null, { before: routeFolders });
    await S.go(f, base + "/settings/photos");
    await f.locator(T("storage-3")).click();
    await S.part(f, "settings-storages", sec(f, "Where your photos are"));
    await S.go(f, base + "/settings/photos/folders");
    // as an owner would: WaterHole2 goes to Water hole, Food plot gets a new camera
    const row = (d) => f.locator(T(`folder-row-${d}`)).locator("xpath=..");
    await row("WaterHole2").locator(T("folder-camera")).last().selectOption({ label: "Water hole" }).catch(() => {});
    await f.locator(T("folder-new-name")).first().fill("Back forty");
    await S.part(f, "settings-folders", f.locator(".ion-page:not(.ion-page-hidden) section.section").first(), "folders-save", { max: 1700 });
    await done(f);
    // photos that would be lost with the container: the server's own warning, made up here
    const { photosAtRisk } = require("./web_demo.cjs");
    const r = await phone(null, { before: (q) => photosAtRisk(q) });
    await S.go(r, base + "/settings/photos");
    await S.go(r, base + "/account"); await r.locator(T("need-keep")).waitFor();
    await S.part(r, "settings-photos-at-risk", sec(r, "Needs a look"));
    await S.go(r, base + "/settings/photos");
    await S.part(r, "web-photos-at-risk", sec(r, "This server’s disk"));
    await done(r);
  },
  async connections() {
    const p = await phone(null, { before: (q) => sources(q, (j) => {
      j.remotes = [{ name: "publink", type: "webdav", connected: true, label: "Shared link · Nextcloud or ownCloud share", detail: "cloud.example.com", secret_set: true, share_link: true,
        can_password: true, has_password: true, edit: "link", current: false, folder: "Trailcams", accepted_at: "2026-12-01T15:00:00+00:00", accepted_ok: false }];
      j.storages = [...(j.storages || []), { id: 90, kind: "link", short: "Shared link", where: "On a shared link", name: "Shared link", detail: "cloud.example.com · folder Trailcams", default: false, enabled: true,
        state: "paused", error: "Paused: accept its warning again", photos: 0, writable: false, spec: "rclone:publink:Trailcams" }];
    }) });
    await S.go(p, base + "/settings/photos");
    await p.locator(T("storage-90")).click();
    await S.part(p, "settings-share-link-reminder", sec(p, "Where your photos are"));
    await done(p);
    const o = await phone(null, { before: (q) => sources(q, (j) => {
      const message = "Dropbox is no longer supported because this server only connects where you can give limited, cancelable access, or to your own hardware. Your photos already on this server stay.";
      j.source_problem = { service: "Dropbox", action: "remove", provider: "", message };
      j.remotes = [{ name: "dropbox", type: "dropbox", connected: true, label: "Dropbox", detail: "", secret_set: true, current: true, folder: "Trailcams", problem: j.source_problem }];
      j.storages = [{ id: 1, kind: "dropbox", short: "Dropbox", where: "On Dropbox", name: "Dropbox", detail: "folder Trailcams", default: true, enabled: true, state: "paused", error: "No longer supported",
        photos: 1200, writable: false, spec: "rclone:dropbox:Trailcams" }];
    }) });
    await S.go(o, base + "/settings/photos");
    await o.locator(T("remote-change")).or(o.locator(T("remote-remove"))).first().waitFor();
    await S.part(o, "settings-source-unsupported", "photos-problem", sec(o, "Where your photos are"));
    await done(o);
  },
  async addStorage() {
    const p = await phone(null, { before: async (q) => {
      await q.route("**/web/api/admin/sources/sftp/hostkey", (r) => json(r, { host: "nas.example.lan", port: 22, key_type: "ssh-ed25519", fingerprint: "SHA256:EXAMPLEmadeUpFingerprintForTheDocs0000000000" }));
      await q.route(/\/sources\/oauth\/[a-z]+$/, (r) => (r.request().method() === "POST" ? json(r, { auth_url: "https://login.example.com/made-up" }) : r.continue()));
    } });
    const step = async (pick) => { await S.go(p, base + "/settings/photos/add"); if (pick) { await p.locator(T(pick)).click(); await S.rest(p, 300); } };
    await step();
    await S.part(p, "settings-storage-picker", p.locator(".ion-page:not(.ion-page-hidden) .lead"), sec(p, "Your own server or NAS"));
    await S.part(p, "settings-storage-picker-more", sec(p, "Nextcloud or ownCloud"), sec(p, "Cloud sign-in, read-only"));
    // the last step of a sign-in: the link is this demo server's own page, and is never opened
    const oauth = async (k) => step(`add-oauth-${k}`);
    await oauth("drive"); await S.part(p, "settings-cloud-drive-start", "add-signin");
    await p.locator(T("signin-advanced")).click(); await S.part(p, "settings-cloud-own-app", "add-signin");
    await oauth("onedrive"); await S.part(p, "settings-cloud-onedrive-start", "add-signin");
    await p.locator(T("signin-start")).click(); await p.locator(T("signin-link")).waitFor(); await S.part(p, "settings-cloud-signin-finish", "add-signin");
    const prov = async (k) => { await S.go(p, base + "/settings/photos/add"); await p.locator(`[data-test^="add-"][data-test$="-${k}"]:not([data-test^="add-here"])`).first().click(); await p.locator(T("add-form")).waitFor(); };
    await prov("nextcloud");
    await p.locator(T("field-url")).fill("https://cloud.example.com/remote.php/dav/files/hunter/"); await p.locator(T("field-user")).fill("hunter");
    await S.part(p, "settings-cloud-nextcloud", "add-form");
    await prov("webdav");
    await p.locator(T("field-url")).fill("http://192.168.50.20/photos/"); await p.locator(T("add-connect")).click();
    await p.locator(T("add-plain")).waitFor(); await S.part(p, "settings-cloud-http-plain", "add-form");
    await prov("sftp");
    await p.locator(T("field-host")).fill("nas.example.lan"); await p.locator(T("field-user")).fill("trailcam");
    await p.locator(T("field-pass")).fill("example").catch(() => {});
    await p.locator(T("add-connect")).click(); await p.locator(T("add-hostkey")).waitFor(); await S.part(p, "settings-cloud-sftp-fingerprint", "add-form");
    // a share link: the server only looks at the link itself (nothing is contacted); Connect is never pressed
    await step("add-link");
    for (const [url, name, wait] of [["https://cloud.example.com/s/AbCdEfExample", "settings-share-link", "link-warning"], ["https://drive.google.com/drive/folders/example", "settings-share-link-signin", "link-no"],
      ["https://www.dropbox.com/scl/fo/example/folder", "settings-share-link-unsupported", "link-no"]]) {
      if (await p.locator(T("link-url")).count() === 0) await step("add-link");
      await p.locator(T("link-url")).fill(url); await p.locator(T("link-check")).click(); await p.locator(T(wait)).waitFor(); await S.part(p, name, "add-linkstep");
    }
    await done(p);
  },
  async folderPicker() {
    const p = await phone(null, { before: (q) => routePicker(q) });
    await S.go(p, base + "/settings/photos/add");
    await p.locator(T("add-local")).click();
    await p.locator(T("folder-use")).waitFor();
    await S.part(p, "settings-folder-picker", p.locator(".ion-page:not(.ion-page-hidden) .lead"), p.locator(".ion-page:not(.ion-page-hidden) section.section"));
    await p.locator(T("folder-use")).click(); await p.locator(T("add-looked")).waitFor();
    await S.part(p, "settings-folder-picker-wrapper", "add-looked");
    await p.locator(`${T("add-looked")} button`, { hasText: "Back" }).click(); await p.locator(T("folder-Trailcams")).click();
    await p.locator(T("folder-Creek stand")).waitFor(); await p.locator(T("folder-use")).click(); await p.locator(T("add-looked")).waitFor();
    await S.part(p, "settings-folder-picker-preview", "add-looked");
    await done(p);
  },
  async sync() {
    const { syncResult } = require("./web_demo.cjs");
    const p = await phone(null, { before: (q) => q.route("**/web/api/admin/photos/check", (r) => (r.request().method() === "GET" ? json(r, syncResult) : r.abort())) });
    await S.go(p, base + "/settings/sync");
    await S.part(p, "settings-photo-check", sec(p, "Check your storage"), sec(p, "Sync now will do this"), { max: 1700 });
    await done(p);
  },
  async copies() {      // the demo server only reads its photos; the owner's own storage can also be written to
    const p = await phone(null, { before: (q) => q.route("**/web/api/admin/copies", async (r) => {
      const res = await r.fetch(), j = await res.json(); j.cameras.forEach((c) => { c.copies_deletable = true; }); await r.fulfill({ response: res, json: j });
    }) });
    await S.go(p, base + "/settings/cameras");
    await S.part(p, "web-cameras", sec(p, "Cameras"));
    await done(p);
  },
  async tidy() {         // tidy_demo.cjs: loose photos on a made-up NAS; nothing is moved
    const { routeTidy } = require("./tidy_demo.cjs");
    for (const [state, name] of [["offer", "settings-folders-tidy-offer"], ["progress", "settings-folders-tidy-progress"], ["done", "settings-folders-tidy-done"], ["readonly", "settings-folders-tidy-read-only"]]) {
      const p = await phone(null, { before: (q) => routeTidy(q, state) });
      await S.go(p, base + "/settings/photos/folders");
      await p.locator(T("tidy-2")).waitFor();
      await S.part(p, name, "tidy-2");
      if (state === "offer") { await p.locator(T("tidy-go")).click(); await p.locator(T("tidy-accept")).check(); await S.part(p, "settings-folders-tidy-warning", "tidy-2"); }
      await done(p);
    }
  },
  async places() {
    const api = (path, init) => fetch(base + path, { ...init, headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" } }).then((r) => { if (!r.ok) throw new Error(path + ": " + r.status); return r.json(); });
    await api("/api/v1/properties/1", { method: "PATCH", body: JSON.stringify({ rut_peak: "01-15" }) });
    const p = await phone("/settings/cameras");
    await S.part(p, "settings-properties", sec(p, "Properties"));
    await p.locator(T("prop-1")).click(); await p.locator(T("prop-form-1")).waitFor();
    await S.part(p, "settings-property-rut", "prop-1", "prop-form-1", { pad: 1 });
    await S.go(p, base + "/settings/cameras");
    await p.locator(T("cam-creek")).click(); await p.locator(T("cam-form-creek")).waitFor();
    await S.part(p, "settings-cameras", "cam-creek", "cam-form-creek", { max: 1900, pad: 1 });
    await S.part(p, "settings-camera-views", "cam-same");
    await S.go(p, base + "/settings/cameras");
    await p.locator(T("feeder-1")).click(); await p.locator(T("feeder-form-1")).waitFor();
    await p.locator(T("feeder-on")).click().catch(() => {});
    await S.part(p, "settings-feeder", sec(p, "Feeder"));
    await done(p);
    await api("/api/v1/properties/1", { method: "PATCH", body: JSON.stringify({ rut_peak: "" }) });
  },
  async small() {
    const p = await phone("/settings/animals");
    await S.screen(p, "settings-species");
    await S.go(p, base + "/settings/location");
    await p.locator(T("loc-spot")).fill("33.30, -108.45");
    await p.locator(T("loc-weather")).click();                       // on, as it starts; not saved
    await S.part(p, "settings-location-time", "loc-form");
    await S.go(p, base + "/settings/advanced");
    await S.part(p, "settings-detection", sec(p, "Checking and counting"), sec(p, "More"));
    await S.go(p, base + "/settings/sharing");
    await S.part(p, "settings-server-address", sec(p, "This server’s address"), sec(p, "Your admin access key"));
    await done(p);
  },
  async phonePair() {
    const p = await phone("/settings/phone");
    await S.screen(p, "settings-pairing");
    await p.locator(T("connect-go")).click(); await p.locator(T("connect-num")).waitFor();
    await p.locator(T("connect-num")).evaluate((e) => { e.textContent = "ABCD-EFGH-JKMN"; });
    // (the code itself is replaced, and the one in the QR picture is stopped right after: neither works)
    await S.part(p, "settings-add-device", p.locator(".ion-page:not(.ion-page-hidden) .lead"), "connect-code");
    await p.locator(T("connect-cancel")).click();
    await done(p);
  },
  async models() {
    const { modelsInstalled, RECHECK } = require("./web_demo.cjs");
    const p = await phone(null, { before: async (q) => {
      await q.route("**/web/api/admin/models", (r) => json(r, modelsInstalled()));
      await q.route(/\/api\/v1\/recheck(\?.*)?$/, (r) => json(r, RECHECK));
      await q.route("**/api/v1/recheck/estimate*", (r) => json(r, { boxes: 3100, photos: 980, owner: 140, below: 0.6, minutes: 13 }));
    } });
    await S.go(p, base + "/settings/models");
    await S.part(p, "settings-models", sec(p, "Animal-spotting models"), sec(p, "More"));
    await S.go(p, base + "/settings/models/species");
    await S.part(p, "settings-models-recheck", "recheck-notice", sec(p, "What changed"), { max: 1700 });
    await S.part(p, "settings-species-model", sec(p, "Species model"));
    await done(p);
    const d = await phone(null, { before: (q) => q.route("**/web/api/admin/models", (r) => json(r, modelsInstalled("missing"))) });
    await S.go(d, base + "/settings/models");
    await S.part(d, "settings-models-download", sec(d, "Animal-spotting models"), sec(d, "The files"));
    await done(d);
  },
  async share() {
    const p = await phone("/forecast/share");
    const form = () => p.locator(".ion-page:not(.ion-page-hidden) section.section").filter({ hasText: "Share with a buddy" });
    await S.part(p, "settings-share-keys", sec(p, "Your share keys"));
    await sec(p, "Your share keys").getByText("Neighbor", { exact: true }).click(); await S.rest(p, 400);
    await S.part(p, "settings-share-key-edit", sec(p, "Your share keys"), undefined, { max: 1700 });
    await S.go(p, base + "/forecast/share");
    p.on("dialog", (d) => d.accept());
    const name = p.getByLabel("Buddy's name").first();
    await name.fill("Cousin");
    await p.getByLabel("Which days animals came").first().click(); await S.rest(p, 500);
    await S.screen(p, "settings-share-activity");
    const ok = p.locator("ion-alert button, [role=alertdialog] button, dialog button").last(); if (await ok.count()) await ok.click();
    await S.rest(p, 400);
    await S.part(p, "settings-new-share-form", form());
    await p.getByRole("button", { name: "Make a key to send" }).click(); await S.rest(p, 1200);
    await S.screen(p, "settings-new-share-key");
    await done(p);
    // on a server that hasn't said yes to the photos note yet
    const q = await phone(null, { before: (x) => x.route(/\/api\/v1\/share-keys$/, async (r) => { if (r.request().method() !== "GET") return r.continue(); const res = await r.fetch(); return r.fulfill({ response: res, json: { ...(await res.json()), photos_accepted: null } }); }) });
    await S.go(q, base + "/forecast/share");
    await q.getByLabel("Buddy's name").first().fill("Cousin");
    await q.getByLabel("Trail-camera photos").first().click(); await q.locator(T("photos-note")).first().waitFor();
    await S.part(q, "settings-share-photos-note", q.locator("legend", { hasText: "What can they see?" }), "photos-note");
    await q.locator(T("relation-chip")).first().click(); await q.locator(T("tier-privileged")).first().click(); await S.rest(q, 400);
    await S.part(q, "settings-share-privileged", "tiers", q.locator("fieldset .grid"), { max: 1900 });
    await done(q);
  },
  async backup() {
    const p = await phone("/settings/backup");
    await p.locator(T("backup-protect")).click(); await S.rest(p, 200);
    await S.part(p, "settings-backup-no-password", sec(p, "Make a backup"));
    await p.locator(T("backup-protect")).click();
    await p.locator(T("backup-pass")).fill(PW); await p.locator(T("backup-pass2")).fill(PW);
    await S.part(p, "settings-backup", sec(p, "Make a backup"));
    const [dl] = await Promise.all([p.waitForEvent("download"), p.locator(T("backup-make")).click()]);
    await p.locator(T("backup-note")).waitFor(); await S.part(p, "settings-backup-downloaded", sec(p, "Make a backup"));
    const buffer = fs.readFileSync(await dl.path());
    await p.locator(T("restore-file")).setInputFiles({ name: dl.suggestedFilename(), mimeType: "application/octet-stream", buffer });
    await p.locator(T("restore-go")).click(); await p.locator(T("restore-ask")).waitFor();
    await S.part(p, "settings-restore-confirm", sec(p, "Restore a backup"));
    // a wrong password: the server's own answer, nothing is replaced
    await p.locator(T("restore-pass")).fill("not-the-password"); if (await p.locator(T("restore-yes")).count() === 0) await p.locator(T("restore-go")).click();
    await p.locator(T("restore-yes")).click(); await p.locator(T("restore-problem")).waitFor({ timeout: 40000 });
    await S.part(p, "settings-restore-wrong-password", sec(p, "Restore a backup"));
    // the answer after a good one is made up here, so the demo server is never replaced
    await p.route("**/web/api/admin/restore", (r) => json(r, { ok: true, restarting: true, token_changes: true, env_token: false, files: [] }));
    await p.locator(T("restore-pass")).fill(PW); if (await p.locator(T("restore-yes")).count() === 0) await p.locator(T("restore-go")).click();
    await p.locator(T("restore-yes")).click(); await p.locator(T("restore-done")).waitFor();
    await S.part(p, "settings-restore-restarting", sec(p, "Restore a backup"));
    await done(p);
  },
  async merge() {
    const preview = { photos_in_file: 1840, match: 1812, already: 0, different: 0, unseen: 28, not_processed: 0, add_unseen: false, schema: 5, path_change: null, cameras_to_add: [], properties_to_add: [],
      camera_locations_to_fill: [], with_unseen: { cameras_to_add: [], properties_to_add: [] } };
    let state = "none";
    const job = (s, x) => ({ state: s, id: "0".repeat(32), done: 0, total: 0, summary: null, error: null, preview, ...x });
    const now = () => (state === "running" ? job("running", { done: 600, total: 1812 }) : state === "done" ? job("done", { done: 1812, total: 1812, summary: { ...preview, merged: 1812, duplicates: 0, boxes: 2950, embeddings: 2950,
      needs_models: 0, changed_meanwhile: 0, cameras_added: [], properties_added: [] } }) : { state: "none" });
    const p = await phone(null, { before: async (q) => {
      await q.route("**/web/api/admin/merge/check", (r) => json(r, job("idle")));
      await q.route("**/web/api/admin/merge/apply", (r) => { state = "running"; return json(r, now()); });
      await q.route("**/web/api/admin/merge", (r) => json(r, now()));
    } });
    await S.go(p, base + "/settings/merge");
    await p.locator(T("merge-file")).setInputFiles({ name: "forecast-backup-20261220-120000.tar.gz.enc", mimeType: "application/octet-stream", buffer: Buffer.from("made-up, never sent") });
    await p.locator(T("merge-pass")).fill(PW);
    await S.part(p, "settings-merge-file", sec(p, "The other server’s backup"));
    await p.locator(T("merge-check")).click(); await p.locator(T("merge-preview")).waitFor();
    await S.part(p, "settings-merge-preview", sec(p, "What would come in"));
    await p.locator(T("merge-bring")).click(); await p.locator(T("merge-running")).waitFor();
    await S.part(p, "settings-merge-progress", sec(p, "Bringing in the results"));
    state = "done"; await p.locator(T("merge-done")).waitFor();
    await S.part(p, "settings-merge-done", sec(p, "The other server’s backup"));
    await done(p);
  },
  async upload() {
    const p = await phone("/forecast/upload"); await S.screen(p, "web-upload-read-only"); await done(p);
  },
  async gallery() {
    const p = await desk("/forecast/gallery");
    const tile = p.locator(T("gallery-tile"));
    await tile.first().waitFor(); await S.screen(p, "web-gallery");
    await p.locator(T("gallery-select")).click(); for (const n of [0, 2, 3]) await tile.nth(n).click();
    await S.screen(p, "web-gallery-select"); await p.locator(T("gallery-cancel")).click();
    await p.locator(T("gallery-animals")).locator("xpath=descendant-or-self::select").first().selectOption({ index: 2 }); await S.rest(p, 900);
    await S.screen(p, "web-gallery-animal");
    await tile.nth(1).click(); await S.rest(p, 1200); await S.screen(p, "web-gallery-photo");
    await p.locator(T("gallery-wrong-animal")).first().click(); await S.rest(p, 700); await S.screen(p, "web-gallery-fix");
    await done(p);
    const f = await phone("/forecast/gallery"); await S.screen(f, "web-gallery-phone"); await done(f);
  },
  async guest() {
    const act = process.env.GUEST_ACT_KEY, pics = process.env.GUEST_PHOTO_KEY, owner = process.env.OWNER_KEY;
    const g = (key, path, size) => S.open(base, { key, path, ...(size ? { size } : {}) });
    let p = await g(act, "/forecast", DESKTOP); await S.screen(p, "web-guest-view"); await S.go(p, base + "/forecast/season"); await S.screen(p, "web-guest-activity"); await done(p);
    p = await g(act, "/forecast"); await S.screen(p, "web-guest-phone"); await done(p);
    p = await g(pics, "/forecast/season", DESKTOP); await S.screen(p, "web-guest-photos"); await done(p);
    p = await g(owner, "/forecast/gallery", DESKTOP); await S.screen(p, "web-owner-gallery"); await done(p);
    p = await g(owner, "/forecast/gallery"); await S.screen(p, "web-owner-phone"); await done(p);
  },
};

(async () => { await S.start(); await S.run(JOBS); await S.end(); })().catch((e) => { console.error(e); process.exit(1); });
