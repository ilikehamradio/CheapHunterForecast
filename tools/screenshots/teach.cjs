// Teach, Photos, the photo viewer and Wrong animal? (teach_demo.py's data), and the things that aren't animals
// (objects_demo.py's). Run through shoot.sh:  node teach.cjs TEACH_URL OBJECTS_URL ADMIN_TOKEN OUT_DIR WORK_DIR [JOB ...]
"use strict";
const { Shots, sec, T, DESKTOP } = require("./kit.cjs");
const [base, objects, token, out, work, ...only] = process.argv.slice(2);
const S = new Shots({ out, work, only });
const done = (p) => p.context().close();

const OBJECTS_KEY = "demo-admin-token-not-a-real-secret"; // made up, like shoot.sh's
const JOBS = {
  async teach() {
    const p = await S.open(base, { key: token, path: "/teach" });
    const answer = async (k) => { await p.locator(T(`teach-${k}`)).click(); await S.rest(p, 500); await p.locator(T("teach-loading")).waitFor({ state: "detached" }).catch(() => {}); };
    for (const k of ["buck", "doe", "doe", "buck", "doe"]) await answer(k);
    for (let i = 0; i < 25 && !(await p.locator(T("teach-next")).count()); i++) await answer("skip");       // a photo of several animals
    if (await p.locator(T("teach-next")).count()) await answer("buck");
    await S.part(p, "web-teach-label", p.locator(".ion-page:not(.ion-page-hidden) section.section").first());
    await p.locator(T("teach-train")).click(); await p.locator(T("teach-train-note")).waitFor(); await S.rest(p, 3000);
    await S.part(p, "web-teach-train", sec(p, "Labeled so far"), sec(p, "Train"));
    await done(p);
  },
  // these two from the objects server: teaching changes how sure the other one is, and unsure visits are left out
  async photos() {
    const p = await S.open(objects, { key: OBJECTS_KEY, path: "/photos", size: DESKTOP });
    await S.screen(p, "web-bucks");
    const last = p.locator('[data-test^="gallery-"]').last();
    await last.scrollIntoViewIfNeeded(); await S.rest(p, 900); await S.screen(p, "web-photos");
    await done(p);
  },
  async viewer() {
    const p = await S.open(objects, { key: OBJECTS_KEY, path: "/forecast/season", size: DESKTOP });
    const shot = p.locator(T("shot")).filter({ has: p.locator(T("shot-photos")) });
    await shot.first().click(); await p.locator(T("viewer")).waitFor(); await S.rest(p, 1200); await S.screen(p, "web-lightbox");
    await done(p);
    const f = await S.open(objects, { key: OBJECTS_KEY, path: "/forecast/season" });
    await f.locator(T("shot")).filter({ has: f.locator(T("shot-photos")) }).first().click(); await f.locator(T("viewer")).waitFor(); await S.rest(f, 1200); await S.screen(f, "web-lightbox-phone");
    await done(f);
  },
  async fix() {
    const p = await S.open(base, { key: token, path: "/forecast/season" });
    await p.locator(T("fix-open")).nth(1).click(); await p.locator(T("fix-sheet")).waitFor(); await S.rest(p, 500); await S.screen(p, "web-fix-animal");
    await p.locator(`${T("fix-choices")} button:not([disabled])`).filter({ hasText: /doe|buck/i }).first().click(); await p.locator(T("fix-sheet")).waitFor({ state: "detached" }).catch(() => {});
    await S.rest(p, 1500); await S.screen(p, "web-fix-animal-saved");
    await done(p);
  },
  async same() {
    const p = await S.open(objects, { key: OBJECTS_KEY, path: "/forecast/gallery" });
    await S.go(p, objects + "/forecast/season");
    // the stump is a "doe" at 9:00 on the newest day: any card of it offers the rest
    await p.locator(T("fix-open")).first().waitFor();
    const n = await p.locator(T("fix-open")).evaluateAll((bs) => bs.findIndex((b) => {
      let card = b; // the biggest box around the button with no other card's button in it
      while (card.parentElement.querySelectorAll('[data-test="fix-open"]').length === 1) card = card.parentElement;
      return /Doe\s*·\s*9:00\sAM/.test(card.textContent);
    }));
    if (n < 0) throw new Error("the stump's card isn't in the season log");
    await p.locator(T("fix-open")).nth(n).click();
    await p.locator(T("fix-sheet")).waitFor();
    await p.locator(`${T("fix-choices")} button`).filter({ hasText: /not an animal/i }).first().click();
    await p.locator(T("same")).waitFor({ timeout: 25000 }); await S.rest(p, 1500);
    await p.locator(T("same")).scrollIntoViewIfNeeded(); await S.screen(p, "web-same-offer");
    await p.locator(T("same-clear")).click(); await S.rest(p, 1800);
    await S.go(p, objects + "/settings/cameras");
    await p.locator(T("thing")).first().waitFor();
    await S.part(p, "settings-same", sec(p, "Things that aren’t animals"));
    await done(p);
  },
};
(async () => { await S.start(); await S.run(JOBS); await S.end(); })().catch((e) => { console.error(e); process.exit(1); });
