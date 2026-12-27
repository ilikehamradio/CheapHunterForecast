// Screenshots of the Teach page at phone size, from teach_demo.py's made-up data. Run through teach.sh:
//   node teach.cjs BASE_URL ADMIN_TOKEN OUT_DIR PROFILE_DIR
// A fresh, throwaway Chromium profile that may only reach BASE_URL (the local demo server).
const { chromium } = require("playwright");

const [base, token, out, profile] = process.argv.slice(2);

async function main() {
  const ctx = await chromium.launchPersistentContext(profile, {
    headless: true, viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    colorScheme: "light", timezoneId: "America/Denver", locale: "en-US",
  });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const page = ctx.pages()[0] || (await ctx.newPage());
  const settle = () => page.waitForLoadState("networkidle").then(() => page.waitForTimeout(500));
  const shot = (name, el) => (el || page).screenshot({ path: `${out}/${name}.png`, animations: "disabled",
    style: "nav.tabs{position:static !important} #toasts{display:none !important}" });

  await page.goto(base + "/");
  await page.fill("#token", token);
  await page.click("#loginform button[type=submit]");
  await page.locator("#app:not([hidden])").waitFor();
  await page.goto(base + "/#teach");
  await page.locator(".tfull img").waitFor();
  await settle();
  // label a few made-up crops so the progress bars show something
  for (const lab of ["buck", "doe", "doe", "buck", "doe", "fawn", "doe", "buck"]) {
    await page.click(`button[data-label="${lab}"]`);
    await page.locator(".tfull img").waitFor();
    await settle();
  }
  // on to a photo of several animals, one of them answered, for the picture
  for (let i = 0; i < 40 && !(await page.locator("#tof").textContent()); i++) { await page.click('button[data-label="skip"]'); await settle(); }
  if (await page.locator("#tof").textContent()) { await page.click('button[data-label="buck"]'); await settle(); }
  await page.locator("#teach").scrollIntoViewIfNeeded();
  await shot("web-teach-label", page.locator("#teach .tmain"));
  await page.click("#ttrain");
  await page.locator("#toasts .toast.ok").waitFor();
  await page.waitForTimeout(4000);
  await settle();
  await shot("web-teach-train", page.locator("#ttraincard"));
  await ctx.close();

  // Desktop shots that need animal-looking photos (the cartoon silhouettes): the Bucks and Photos sections and the
  // photo viewer opened from the season log.
  const browser = await chromium.launch({ headless: true });
  const dctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: "light", timezoneId: "America/Denver", locale: "en-US" });
  await dctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const d = await dctx.newPage();
  const dsettle = () => d.waitForLoadState("networkidle").then(() => d.waitForTimeout(800));
  await d.goto(base + "/");
  await d.fill("#token", token);
  await d.click("#loginform button[type=submit]");
  await d.locator("#app:not([hidden])").waitFor();
  await d.locator("#weekgrid table, #week .note").first().waitFor();
  await dsettle();
  // a section from its top down to the bottom of `last` (the galleries are long, and their photos load lazily)
  const clipShot = async (name, section, last) => {
    await last.scrollIntoViewIfNeeded();
    await dsettle();
    await d.waitForFunction((sel) => [...document.querySelectorAll(sel + " img")].filter((i) => i.getBoundingClientRect().top < innerHeight)
      .every((i) => i.complete), section);
    await d.addStyleTag({ content: "nav.tabs{position:static !important}" });
    const top = await d.locator(section).first().boundingBox(), end = await last.boundingBox();
    await d.screenshot({ path: `${out}/${name}.png`, animations: "disabled", fullPage: true,
      clip: { x: top.x, y: top.y + (await d.evaluate(() => scrollY)), width: top.width, height: end.y + end.height - top.y + 6 } });
  };
  // Photos (U3): its top with the bucks (the "When bucks show up" line and the first row), then a less common visitor
  if (await d.locator('#photos [data-gal="buck"]').count()) await clipShot("web-bucks", "#photos", d.locator('#photos [data-gal="buck"] .shotbox').nth(5));
  const rare = '#photos [data-gal]:not([data-gal="buck"])';
  await clipShot("web-photos", rare, d.locator(rare + " [data-more]").first());
  // the photo viewer: a busy day in the season log, then a visit's photos
  await d.locator('#logview [data-view="calendar"]').click();        // the season log opens on the last 14 days
  await d.locator("#cal td.cd .cn").last().click();
  await d.locator("#daycard img").first().waitFor();
  // a visit of several photos if the day has one: its small pictures are under the photo
  const many = d.locator("#daycard a.shot:has(.nphotos)");
  await ((await many.count()) ? many.first() : d.locator("#daycard a.shot").first()).click();
  await d.locator("#lightbox:not([hidden]) .stage img").waitFor();
  await d.waitForFunction(() => document.querySelector("#lightbox .stage img").complete && document.getElementById("lbmore").hidden
    && [...document.querySelectorAll("#lbstrip img")].every((i) => i.naturalWidth));
  await d.waitForTimeout(300);
  await d.screenshot({ path: `${out}/web-lightbox.png`, animations: "disabled" });
  // Wrong animal? on a season-log day card: the picker opens right under the card (no pop-up). A tap on an animal
  // closes it, the card shows the new animal at once with a spinner on that card only, and nothing else is drawn
  // again (every other card is the same node, no forecast or page reload is asked for); no Undo or Close step
  // after. A failed save puts the card back. "Wrong animal?" again right after fixes it again.
  await d.keyboard.press("Escape");
  await d.addStyleTag({ content: "nav.tabs{position:static !important} #toasts{display:none !important}" });
  const fail = (m) => { throw new Error("Wrong animal?: " + m); };
  const fixShot = async (name) => {
    const panel = d.locator("#daycard .fixpanel");
    await panel.scrollIntoViewIfNeeded(); await d.mouse.move(1, 1); await dsettle();
    const box = d.locator("#daycard .shotbox.fixing"), p = await panel.boundingBox(), card = (await box.count()) ? await box.boundingBox() : p, sy = await d.evaluate(() => scrollY);
    const x = Math.min(card.x, p.x) - 8, top = card.y - (card === p ? 2 : 8);
    await d.screenshot({ path: `${out}/${name}.png`, animations: "disabled", fullPage: true,
      clip: { x, y: top + sy, width: Math.max(card.x + card.width, p.x + p.width) - x + 8, height: p.y + p.height - top + 8 } });
  };
  // a card with one animal (a Buck + Doe card first asks which one is wrong)
  const key = await d.locator("#daycard .shotbox").filter({ hasNotText: "Buck + Doe" }).first().getAttribute("data-fixkey");
  const card = d.locator(`#daycard .shotbox[data-fixkey="${key}"]`);
  const saving = () => d.waitForFunction((k) => !document.querySelector(`.shotbox[data-fixkey="${k}"].saving`), key);
  await d.evaluate(() => { window.__cards = [...document.querySelectorAll(".shotbox")]; });
  const asked = [];
  d.on("request", (r) => { const u = new URL(r.url()).pathname; if (/\/api\/v1\/(forecast|corrections)|\/web\/api\/season/.test(u)) asked.push(r.method() + " " + u); });
  await card.locator(".fixbtn").click();
  await d.locator("#daycard .fixpanel .fixpick").first().waitFor();
  await fixShot("web-fix-animal");
  // the save held back a moment, so the spinner can be checked before the server answers
  let release; const held = new Promise((r) => { release = r; });
  await d.route("**/api/v1/corrections", async (r) => { if (r.request().method() === "POST") await held; await r.continue(); });
  const doe = d.locator('#daycard .fixpanel .fixpick[data-label="doe"]:not([disabled])');
  const pick = (await doe.count()) ? doe : d.locator('#daycard .fixpanel .fixpick[data-label="fawn"]');
  const label = await pick.getAttribute("data-label"), name = (await pick.textContent()).trim();
  const t0 = Date.now();
  await pick.click();
  if (await d.locator("#daycard .fixpanel").count()) fail("the picker is still open after the pick");
  await card.locator(".fixspin").waitFor({ timeout: 2000 });
  if (!(await card.locator(".badge.ok").count())) fail("the card doesn't show the fix at once");
  const shownIn = Date.now() - t0;
  release();
  await saving();
  const savedIn = Date.now() - t0;
  await d.unroute("**/api/v1/corrections");
  await d.waitForTimeout(800);       // the quiet refresh after the save
  if (await d.locator(".fixundo, .fixpanel.done").count()) fail("there's still an Undo or Close step after a fix");
  if (!(await d.evaluate(() => window.__cards.every((c) => c.isConnected)))) fail("cards were drawn again after the fix");
  if (asked.some((a) => a.includes("/api/v1/forecast"))) fail("the fix reloaded the forecast: " + asked.join(", "));
  // the saved look, for the guides: the card with its new animal, no panel under it
  await card.scrollIntoViewIfNeeded(); await d.mouse.move(1, 1); await dsettle();
  await card.screenshot({ path: `${out}/web-fix-animal-saved.png`, animations: "disabled" });
  // fixed again straight away: the picker knows what was just picked ("(now)")
  await card.locator(".fixbtn").click();
  await d.locator(`#daycard .fixpanel .fixpick[data-label="${label}"][disabled]`).waitFor({ timeout: 3000 })
    .catch(() => fail("a second fix right after doesn't know the first"));
  // a failed save: the card goes back to what it showed
  await d.route("**/api/v1/corrections", (r) => r.request().method() === "POST"
    ? r.fulfill({ status: 500, contentType: "application/json", body: '{"detail":"test failure"}' }) : r.continue());
  const before = await card.locator(".shot").innerHTML();
  await d.locator("#daycard .fixpanel .fixpick:not([disabled])").first().click();
  await saving();
  if ((await card.locator(".shot").innerHTML()) !== before) fail("a failed save didn't put the card back");
  await d.unroute("**/api/v1/corrections");
  // and a real second fix goes through
  await card.locator(".fixbtn").click();
  await d.locator("#daycard .fixpanel .fixpick:not([disabled])").first().click();
  await saving();
  if (!(await d.evaluate(() => window.__cards.filter((c) => !c.matches(".saving")).length > 0))) fail("no cards left");
  console.log(JSON.stringify({ fix: label, name, shown_ms: shownIn, saved_ms: savedIn, requests: asked }));
  await dsettle();
  await browser.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
