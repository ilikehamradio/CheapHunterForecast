// Screenshots of the things that aren't animals (same.js), from objects_demo.py's made-up data:
//   node objects.cjs BASE_URL ADMIN_TOKEN OUT_DIR
// At 320, 360 and 390 px and on a tablet, light and dark. A fresh browser that may only reach BASE_URL. Fails when
// something sticks out sideways, or text and a button touch.
const { chromium } = require("playwright");
const [base, token, out] = process.argv.slice(2);
const SIZES = [["320", 320, 700], ["360", 360, 760], ["390", 390, 844], ["tablet", 820, 1100]].filter((s) => !process.env.ONLY || s[0] === process.env.ONLY);

(async () => {
  const browser = await chromium.launch({ headless: true });
  const bad = [];
  const H = { "X-API-Token": token, "Content-Type": "application/json" };
  const call = (p, o = {}) => fetch(base + p, { ...o, headers: H }).then(async (r) => (r.status === 204 ? null : r.json()));
  for (const [name, width, height] of SIZES) for (const scheme of ["light", "dark"]) {
    const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 2, colorScheme: scheme, isMobile: width < 700, hasTouch: true, timezoneId: "America/Denver", locale: "en-US" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const p = await ctx.newPage(), tag = `${name}-${scheme}`;
    p.on("pageerror", (e) => bad.push(`${tag}: ${e.message}`));
    const settle = () => p.waitForLoadState("networkidle").then(() => p.waitForTimeout(500));
    const check = async (what, sel) => {
      const r = await p.evaluate((q) => {
        const o = [], el = document.querySelector(q);
        if (document.documentElement.scrollWidth > innerWidth + 1) o.push("page wider than the screen");
        const box = el.getBoundingClientRect();
        for (const x of el.querySelectorAll("*")) { const b = x.getBoundingClientRect(); if (b.width && (b.right > box.right + 1 || b.left < box.left - 1)) o.push("sticks out: " + x.className); }
        const bs = [...el.querySelectorAll("button:not(.samepick), .note, h4, .samemaybe")].map((x) => [x, x.getBoundingClientRect()]).filter((x) => x[1].width);
        for (const [a, A] of bs) for (const [b, B] of bs) if (a !== b && !a.contains(b) && !b.contains(a) && A.bottom <= B.top + 1 && A.left < B.right && B.left < A.right && B.top - A.bottom < 4) o.push("touch: " + a.textContent.slice(0, 20) + " / " + b.textContent.slice(0, 20));
        return o;
      }, sel);
      r.forEach((x) => bad.push(`${tag} ${what}: ${x}`));
    };
    await p.goto(base + "/");
    await p.fill("#token", token);
    await p.click("#loginform button[type=submit]");
    await p.locator("#app:not([hidden])").waitFor();
    await p.goto(base + "/#log");
    await settle();
    const card = p.locator(`.shotbox:has(a.shot[data-pid="${process.env.STUMP_PID}"])`).first();
    await card.scrollIntoViewIfNeeded();
    await card.locator(".fixbtn").click();
    await p.locator('.fixpanel [data-label="none"]').click();
    await p.locator(".samepanel").waitFor();
    await settle();
    await p.locator(".samepanel").scrollIntoViewIfNeeded();
    await settle();
    await check("offer", ".samepanel");
    await p.screenshot({ path: `${out}/offer-${tag}.png` });
    await p.locator(".samepanel").screenshot({ path: `${out}/offer-panel-${tag}.png`, style: "nav.tabs{position:static !important}" });
    await p.locator(".sameall").click(); await settle();
    await p.locator(".samepanel").screenshot({ path: `${out}/offer-all-${tag}.png`, style: "nav.tabs{position:static !important}" });
    await check("offer all", ".samepanel");
    await p.locator(".samego").click();
    await p.locator(".toastundo").waitFor();
    await p.waitForTimeout(1500);
    await p.screenshot({ path: `${out}/cleared-${tag}.png` });
    await p.goto(base + "/#settings/cameras"); await p.reload(); await p.locator("#samecard .samerow").first().waitFor(); await settle();
    await p.locator("#samecard").scrollIntoViewIfNeeded(); await settle();
    await check("settings", "#samecard");
    await p.locator(".card:has(> #samecard)").screenshot({ path: `${out}/settings-${tag}.png`, style: "nav.tabs,#setnav{position:static !important} #toasts{display:none !important}" });
    const more = p.locator(".samemore").first();
    if (await more.count()) { await more.click(); await p.locator("#samecard .samepanel").waitFor(); await settle(); await check("settings offer", "#samecard");
      await p.locator(".card:has(> #samecard)").screenshot({ path: `${out}/settings-more-${tag}.png`, style: "nav.tabs,#setnav{position:static !important} #toasts{display:none !important}" }); }
    // the same from the photo viewer
    const reset = async () => { for (const c of (await call("/api/v1/corrections")).corrections) if (!c.undone) await call(`/api/v1/corrections/${c.correction_id}`, { method: "DELETE" }); await p.waitForTimeout(2500); };
    await reset();
    await p.goto(base + "/#log"); await p.reload(); await settle();
    await p.locator(`a.shot[data-pid="${process.env.STUMP_PID}"]`).first().click();
    await p.locator("#lbwrong").click();
    await p.locator('#lbmsg [data-label="none"]').click();
    await p.locator("#lbmsg .samepanel").waitFor(); await settle();
    await check("viewer", "#lbmsg .samepanel");
    await p.locator("#lbmsg .samepanel").scrollIntoViewIfNeeded(); await settle();
    await p.screenshot({ path: `${out}/viewer-${tag}.png` });
    // as it was, for the next size
    await reset();
    await ctx.close();
  }
  await browser.close();
  if (bad.length) { console.error(bad.join("\n")); process.exit(1); }
  console.log("ok");
})();
