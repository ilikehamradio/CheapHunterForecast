// The drive, the SFTP inbox, SD cards and uploads, from a pretend Raspberry Pi (shoot.sh). In order: each step needs the last.
//   node storage.cjs PI_URL ADMIN_TOKEN OUT_DIR WORK_DIR SETUP_URL SETUP_CODE
"use strict";
const fs = require("node:fs"), path = require("node:path"), crypto = require("node:crypto");
const { Shots, sec, T } = require("./kit.cjs");
const { toDrive } = require("./setup_steps.cjs");
const [base, token, out, work, setupBase, code, ...only] = process.argv.slice(2);
const S = new Shots({ out, work, only });
const FAKE_PW = "abcd-efgh-jkmn-pqrs-tuvw";
const done = (p) => p.context().close();

const JOBS = {
  async pi() {
    const p = await S.open(base, { key: token, path: "/settings/photos" });
    await S.part(p, "settings-storage", sec(p, "Photos kept on this server"));
    await p.locator(T("sftp-on")).click(); await S.rest(p, 1200);
    if (!(await p.locator(T("sftp-newpw")).count())) await p.locator(T("sftp-newpw-go")).click();
    await p.locator(T("sftp-newpw")).waitFor();
    await p.locator(`${T("sftp-newpw")} code`).evaluate((e, pw) => { e.textContent = pw; }, FAKE_PW);
    await S.part(p, "settings-sftp-password", sec(p, "SFTP inbox"));
    await S.go(p, base + "/forecast/storage");
    await S.part(p, "settings-sftp-connect", sec(p, "SFTP inbox"));
    await S.go(p, base + "/settings/photos");
    await p.locator(T("sd-on")).click(); await S.rest(p, 1200);
    await S.part(p, "settings-sdcard", sec(p, "SD card import"));
    // a made-up card goes in: files named like a camera's, holding nothing
    const dir = path.join(work, "cards", "card1");
    fs.mkdirSync(path.join(dir, "files", "DCIM", "100MEDIA"), { recursive: true });
    for (let i = 1; i <= 12; i++) fs.writeFileSync(path.join(dir, "files", "DCIM", "100MEDIA", `IMAG${String(i).padStart(4, "0")}.JPG`), crypto.randomBytes(1024 * 1024));
    fs.writeFileSync(path.join(dir, "card.json"), JSON.stringify({ label: "TRAILCAM", uuid: "1A2B-3C4D", fs: "vfat" }));
    await S.go(p, base + "/forecast/storage");
    const api = (u, o = {}) => fetch(base + u, { ...o, headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" } }).then((r) => r.json());
    for (let i = 0; i < 40 && !JSON.stringify(await api("/api/v1/admin/imports")).includes("TRAILCAM"); i++) await p.waitForTimeout(500);
    await S.rest(p, 1500);
    await p.locator(T("card-camera")).waitFor();
    await S.screen(p, "import-card-found");
    // asked once: the camera is picked, the copy runs (slowed: CHF_DEMO_SLOW) and says when the card may come out
    await p.locator(T("card-camera-pick")).selectOption({ index: 1 });
    await p.locator(T("card-camera-go")).click();
    await p.getByText(/Files: [3-9] of/).waitFor({ timeout: 30000 }); await S.screen(p, "import-copying");
    await p.getByText("safe to remove the card").first().waitFor({ timeout: 60000 }); await S.rest(p, 800); await S.screen(p, "import-done");
    await done(p);
  },
  async upload() {
    const p = await S.open(base, { key: token, path: "/forecast/upload" });
    await S.screen(p, "settings-upload-start");
    await p.locator(T("camera")).selectOption({ index: 1 });
    const files = Array.from({ length: 6 }, (_, i) => ({ name: `IMG_${String(i + 1).padStart(4, "0")}.JPG`, mimeType: "image/jpeg", buffer: photo(i) }));
    const [chooser] = await Promise.all([p.waitForEvent("filechooser"), p.locator(T("choose")).click()]);
    await chooser.setFiles(files); await p.locator(T("picked")).waitFor(); await S.rest(p, 900);
    await S.screen(p, "settings-upload-picked");
    await p.locator(T("upload")).click(); await S.rest(p, 500);
    if (await p.locator(T("accept")).count()) {
      await p.locator(T("warning")).scrollIntoViewIfNeeded(); await S.screen(p, "settings-upload-warning"); await p.locator(T("accept")).check();
      // each photo held back a moment, so the picture shows it at work
      await p.route(/\/api\/v1\/admin\/uploads\/.+/, async (r) => { await new Promise((ok) => setTimeout(ok, 700)); await r.continue().catch(() => {}); });
      await p.locator(T("upload")).click();
    }
    await p.locator(T("running")).waitFor(); await p.waitForTimeout(1300); await S.screen(p, "settings-upload-progress");
    await p.locator(T("summary")).waitFor({ timeout: 40000 }); await S.rest(p, 500); await S.screen(p, "settings-upload-done");
    await done(p);
  },
  async driveStep() {
    const p = await S.open(setupBase, { path: `/setup?code=${code}` });
    await toDrive(p, T);
    await p.locator(T("setup-drive-steps")).click();
    await S.part(p, "setup-storage", "setup");
    await done(p);
  },
};
// a real JPEG of the demo photos, a different one each time
function photo(i) {
  const dir = path.join(work, "drive/CheapHunter/photos"), all = [];
  (function walk(d) { for (const f of fs.readdirSync(d, { withFileTypes: true })) f.isDirectory() ? walk(path.join(d, f.name)) : /\.jpe?g$/i.test(f.name) && all.push(path.join(d, f.name)); })(dir);
  const f = fs.readFileSync(all[i * 7]);
  return Buffer.concat([f.subarray(0, 2), exifDate(`2025:11:${String(10 + i)} 07:${String(12 + i * 3)}:00`), f.subarray(2), crypto.randomBytes(16)]);
}
/** The smallest EXIF block with a DateTimeOriginal: a photo without a date isn't saved. */
function exifDate(when) {
  const t = Buffer.alloc(64);
  t.write("II*\0", 0, "latin1"); t.writeUInt32LE(8, 4);
  t.writeUInt16LE(1, 8); t.writeUInt16LE(0x8769, 10); t.writeUInt16LE(4, 12); t.writeUInt32LE(1, 14); t.writeUInt32LE(26, 18); // IFD0: only where the EXIF part is
  t.writeUInt16LE(1, 26); t.writeUInt16LE(0x9003, 28); t.writeUInt16LE(2, 30); t.writeUInt32LE(20, 32); t.writeUInt32LE(44, 36); // when it was taken
  t.write(when, 44, "latin1");
  const head = Buffer.from([0xff, 0xe1, 0, 0]); head.writeUInt16BE(2 + 6 + t.length, 2);
  return Buffer.concat([head, Buffer.from("Exif\0\0", "latin1"), t]);
}
(async () => { await S.start(); await S.run(JOBS); await S.end(); })().catch((e) => { console.error(e); process.exit(1); });
