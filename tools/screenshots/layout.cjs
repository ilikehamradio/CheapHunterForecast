// Layout check: nothing in a Settings card or the setup wizard may stick out past its card, no two buttons may
// touch (side by side or wrapped) and no two stacked blocks may sit closer than a minimum gap, at phone, tablet and
// desktop widths, with every photo-source form open in turn. Run through shoot.sh (or SHOTS_LAYOUT_ONLY=1
// shoot.sh, which only checks), which starts the demo servers first:
//   node layout.cjs BASE_URL ADMIN_TOKEN SETUP_URL SETUP_CODE
// Fresh, throwaway Chromium contexts that may only reach the local demo servers. Nothing is submitted to a
// provider: forms are only opened, and the SFTP host-key answer is made up inside the page.
// the day card's heading with All picked (plain.js dayCaption): the calendar's number first, then the other animals
const CAL_HEAD = /^(?:(\d+) [\w ]+? visits?|No [\w ]+? visits)( · (\d+) other animal visits?)?$/;
const { chromium } = require("playwright");
require("./allsec.cjs")(chromium);   // every Settings section on one page (one at a time is checked in layout.cjs)
const { routePicker, unroutePicker } = require("./picker_demo.cjs");
const { routeFolders, makePicks } = require("./folders_demo.cjs");

const [base, token, setupBase, code] = process.argv.slice(2);
const WIDTHS = [360, 768, 970, 1280];
const FAKE_FINGERPRINT = "SHA256:EXAMPLEmadeUpFingerprintForTheDocs0000000000";
const LONG = "x".repeat(140);                      // a long unbroken value, like a pasted URL or key

// Runs in the page: every visible element under each box must stay inside it, unless an ancestor in between
// scrolls (overflow-x auto/scroll/hidden) and so keeps it in. The page itself must not scroll sideways.
// The Season log opens on Last 14 days; the checks of its calendar and day card open the page with ?view=calendar
// (the address a link to the calendar has). rangeChecks looks at the range view itself.
const CAL_VIEW = "/?view=calendar";
function inPage(sel) {
  const bad = [];
  const name = (el) => el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (el.className && typeof el.className === "string" ? "." + el.className.trim().split(/\s+/).join(".") : "")
    + (el.name ? "[name=" + el.name + "]" : "");
  for (const box of document.querySelectorAll(sel)) {
    if (!box.offsetParent && getComputedStyle(box).position !== "fixed") continue;
    const b = box.getBoundingClientRect(), title = (box.querySelector("h3,h2") || box).textContent.trim().slice(0, 40);
    const p = box.parentElement.getBoundingClientRect();   // and the card itself inside its column or the page
    if (b.right > Math.min(p.right, innerWidth) + 1 || b.left < Math.max(p.left, 0) - 1)
      bad.push(`"${title}": the card spans ${Math.round(b.left)}..${Math.round(b.right)}, its container ${Math.round(p.left)}..${Math.round(p.right)}, window 0..${innerWidth}`);
    const out = new Set();                         // report only the outermost element that sticks out
    for (const el of box.querySelectorAll("*")) {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      let skip = false;
      for (let a = el.parentElement; a && a !== box; a = a.parentElement)
        if (out.has(a) || getComputedStyle(a).overflowX !== "visible") { skip = true; break; }
      if (skip) continue;
      if (r.right > b.right + 1 || r.left < b.left - 1) {
        out.add(el);
        bad.push(`"${title}": ${name(el)} spans ${Math.round(r.left)}..${Math.round(r.right)}, card ${Math.round(b.left)}..${Math.round(b.right)}`);
      }
    }
  }
  // buttons next to each other (side by side, or one wrapped under the other) need a gap between them
  for (const box of document.querySelectorAll(sel)) {
    const title = (box.querySelector("h3,h2") || box).textContent.trim().slice(0, 40);
    const seen = (el) => {                         // the part of el not clipped by a scrolling ancestor, or null
      const r = el.getBoundingClientRect();
      let { left, right, top, bottom } = r;
      for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
        const cs = getComputedStyle(a);
        if (cs.overflowX === "visible" && cs.overflowY === "visible") continue;
        const q = a.getBoundingClientRect();
        left = Math.max(left, q.left); right = Math.min(right, q.right); top = Math.max(top, q.top); bottom = Math.min(bottom, q.bottom);
      }
      return right - left > 1 && bottom - top > 1 ? { left, right, top, bottom } : null;
    };
    const bs = [...box.querySelectorAll("button, .btn")].filter((el) => el.checkVisibility({ visibilityProperty: true })).map((el) => [el, seen(el)]).filter(([, r]) => r);
    for (let i = 0; i < bs.length; i++) for (let j = i + 1; j < bs.length; j++) {
      const [x, a] = bs[i], [y, c] = bs[j];
      if (x.contains(y) || y.contains(x)) continue;
      const hgap = Math.max(c.left - a.right, a.left - c.right), vgap = Math.max(c.top - a.bottom, a.top - c.bottom);
      if (Math.max(hgap, vgap) < 4)
        bad.push(`"${title}": buttons "${x.textContent.trim().slice(0, 30)}" and "${y.textContent.trim().slice(0, 30)}" touch (gap ${Math.round(Math.max(hgap, vgap))} px)`);
    }
  }
  const sw = document.documentElement.scrollWidth;
  if (sw > innerWidth + 1) bad.push(`page scrolls sideways: ${sw} px wide in a ${innerWidth} px window`);
  return [...new Set(bad)].slice(0, 12);
}

// Runs in the page: no two blocks stacked one above the other may sit closer than a minimum gap (legend vs chips,
// chips vs the photo grid, a heading vs its content, a chart's axis title vs the next block). Each block is measured
// by what it paints, not by its layout box, so line spacing counts as space: its words, and any box with a
// background, a whole border, a picture, a chart or a field (a divider line alone, or a background on words in a
// line, is not a box). Under every block-flow, column or grid parent in the boxes (not inside a photo tile, table or
// chart), each visible child is compared with the next one below it: MIN_GAP when either is a box (chips, charts,
// tables, buttons, fields, pictures) unless the upper one is a label over its own field, MIN_TEXT_GAP between two
// lines of words. Chips or buttons wrapping in a row are left to the "buttons touch" check.
const MIN_GAP = 8, MIN_TEXT_GAP = 2;
function gapsInPage([sel, minGap, minTextGap]) {
  const bad = [], vis = (el) => el.checkVisibility({ visibilityProperty: true, opacityProperty: true });
  const name = (el) => el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (typeof el.className === "string" && el.className.trim() ? "." + el.className.trim().split(/\s+/).join(".") : "");
  const words = (el) => (el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 32);
  const SOLID = "img,svg,canvas,video,input,select,textarea,button,progress,hr,.btn";
  const paints = (el, cs) => el.matches(SOLID) || (cs.backgroundColor !== "rgba(0, 0, 0, 0)" && cs.backgroundColor !== "transparent")
    || cs.backgroundImage !== "none" || ["Top", "Right", "Bottom", "Left"].every((s) => parseFloat(cs["border" + s + "Width"]) && cs["border" + s + "Style"] !== "none");
  // the painted extent of el: { top, bottom, left, right, solid } or null
  const ink = (el) => {
    let top = Infinity, bottom = -Infinity, left = Infinity, right = -Infinity, solid = false;
    const add = (r, s) => { if (r.width < 1 || r.height < 1) return; top = Math.min(top, r.top); bottom = Math.max(bottom, r.bottom);
      left = Math.min(left, r.left); right = Math.max(right, r.right); solid = solid || s; };
    const walk = (n) => {
      if (n.nodeType === 3) { if (n.textContent.trim()) { const g = document.createRange(); g.selectNodeContents(n); for (const r of g.getClientRects()) add(r, false); } return; }
      if (n.nodeType !== 1 || !vis(n)) return;
      const cs = getComputedStyle(n);
      if (cs.position === "fixed") return;
      if (paints(n, cs)) { add(n.getBoundingClientRect(), cs.display !== "inline"); if (n.matches(SOLID) || n.tagName === "TABLE") return; }
      if (n.tagName === "svg") return;
      for (const c of n.childNodes) walk(c);
    };
    walk(el);
    return top === Infinity ? null : { top, bottom, left, right, solid };
  };
  const stacks = (cs) => cs.display === "block" || cs.display === "flow-root" || cs.display === "list-item" || /grid/.test(cs.display)
    || (/flex/.test(cs.display) && /column/.test(cs.flexDirection));
  for (const box of document.querySelectorAll(sel)) {
    if (!vis(box)) continue;
    const where = (el) => { const c = el.closest(".scard, .card, .fcard, section, .setup, .login, header") || box, h = c.querySelector("h1,h2,h3,h4");
      return (h ? h.textContent : name(c)).trim().slice(0, 40); };
    for (const p of [box, ...box.querySelectorAll("*")]) {
      if (!vis(p) || p.closest("svg, table, button, select, .shot, .lightbox, dialog:not([open])")) continue;
      const pcs = getComputedStyle(p);
      if (!stacks(pcs)) continue;
      const kids = [...p.children].filter((c) => { if (!vis(c)) return false; const cs = getComputedStyle(c);
        return !/absolute|fixed/.test(cs.position) && cs.display !== "inline" && cs.display !== "contents"; })
        .map((c) => [c, ink(c)]).filter(([, r]) => r);
      for (let i = 0; i + 1 < kids.length; i++) {
        const [a, ra] = kids[i];
        for (let j = i + 1; j < kids.length; j++) {     // the next block below a (in a grid, beside ones are skipped)
          const [b, rb] = kids[j];
          if (rb.top < ra.bottom - 1 && rb.bottom > ra.top + 1) continue;        // side by side, not stacked
          if (rb.left >= ra.right || ra.left >= rb.right) continue;              // not over each other
          const label = a.matches("label, dt, .lbl") && !ra.solid;      // a label right above its own field or value
          const gap = rb.top - ra.bottom, need = (ra.solid || rb.solid) && !label ? minGap : minTextGap;
          if (gap < need - 0.5)
            bad.push(`"${where(a)}": ${name(a)} ("${words(a)}") and ${name(b)} ("${words(b)}") below it are ${Math.round(gap)} px apart (needs ${need})`);
          break;
        }
      }
    }
  }
  return [...new Set(bad)];
}

// Runs in the page: every file picker under each box (folded parts opened for the look, then folded again) is a
// hidden <input type=file> opened by a real button (data-for="its id"): a <button type=button> or .btn that looks
// like one (a background or a border), has a name, and can be reached and pressed from the keyboard. Never text
// or a <label> that secretly opens a picker, and never a bare browser file input.
function filePickersInPage(sel) {
  const bad = [], vis = (el) => el.checkVisibility({ visibilityProperty: true }), opened = [];
  const unfold = (d) => { if (d.tagName === "DETAILS" && !d.open) { d.open = true; opened.push(d); } };
  for (const box of document.querySelectorAll(sel)) {
    for (let a = box; a; a = a.parentElement) unfold(a);
    box.querySelectorAll("details").forEach(unfold);
    if (!vis(box)) continue;
    const title = (box.querySelector("h3,h2") || box).textContent.trim().slice(0, 40);
    for (const inp of box.querySelectorAll("input[type=file]")) {
      const what = `"${title}": the file picker ${inp.id ? "#" + inp.id : "(no id)"}`;
      if (inp.closest("label")) bad.push(`${what} is inside a <label>: make it a button`);
      if (vis(inp)) { bad.push(`${what} is a bare browser file input: hide it behind a button`); continue; }
      const t = inp.id && document.querySelector(`[data-for="${CSS.escape(inp.id)}"]`);
      if (!t) { bad.push(`${what} has no button that opens it (data-for)`); continue; }
      if (!vis(t)) { if (t.parentElement && vis(t.parentElement)) bad.push(`${what}: its button is hidden`); continue; }
      const cs = getComputedStyle(t), name = (t.getAttribute("aria-label") || t.textContent).trim();
      if (t.tagName !== "BUTTON" && !t.classList.contains("btn")) bad.push(`${what} is opened by a <${t.tagName.toLowerCase()}>, not a button`);
      else if (cs.backgroundColor === "rgba(0, 0, 0, 0)" && !parseFloat(cs.borderTopWidth)) bad.push(`${what}: "${name}" doesn't look like a button`);
      if (t.tagName === "BUTTON" && t.type !== "button") bad.push(`${what}: "${name}" is type=${t.type}, not type=button`);
      if (!name) bad.push(`${what}: its button has no name`);
      const prev = document.activeElement;
      t.focus({ preventScroll: true });
      if (t.disabled || t.tabIndex < 0 || document.activeElement !== t) bad.push(`${what}: "${name}" can't be reached with the keyboard`);
      if (prev && prev !== document.body && prev.focus) prev.focus({ preventScroll: true }); else t.blur();
    }
  }
  opened.forEach((d) => { d.open = false; });
  return bad;
}

// Runs in the page: Settings is sections of cards (app.js renderSettings). No card or section may
// be empty, nothing of zero size (a hidden leftover) may sit in a column and leave a gap, the cards of one column
// share one width, and the Location & time section shows the time zone.
function settingsInPage() {
  const bad = [], vis = (el) => el.checkVisibility({ visibilityProperty: true });
  const name = (el) => el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (typeof el.className === "string" && el.className ? "." + el.className.trim().split(/\s+/).join(".") : "");
  for (const col of document.querySelectorAll("#setgrid, #setgrid .setmain, #setgrid .setcol, #setgrid .setpart")) {
    if (!vis(col)) continue;
    for (const el of col.children) {
      const r = el.getBoundingClientRect();
      if (el.hidden || getComputedStyle(el).display === "none" || !r.width || !r.height) bad.push(`${name(el)} is in ${name(col)} with no size: remove it instead of hiding it`);
    }
    const widths = [...col.children].filter((c) => c.classList.contains("card") && vis(c)).map((c) => Math.round(c.getBoundingClientRect().width));
    if (new Set(widths).size > 1) bad.push(`the cards in ${name(col)} differ in width: ${[...new Set(widths)].join(", ")} px`);
  }
  for (const c of document.querySelectorAll("#setgrid .scard")) {
    if (!vis(c)) continue;
    const h = c.querySelector(":scope > h3"), rest = [...c.children].filter((x) => x !== h);
    const filled = rest.some((x) => x.textContent.trim() || x.querySelector("input, select, button, svg, img"));
    if (!h || !filled) bad.push(`card "${h ? h.textContent : "?"}" is empty`);
  }
  for (const sec of document.querySelectorAll("#setgrid .setsec")) {
    const id = sec.dataset.sec;
    if (!document.querySelector(`#setnav a[href="#settings/${id}"]`)) bad.push(`section ${id} has no link in the section list`);
    if (!sec.querySelector(":is(.setcol, .setpart) > .card")) bad.push(`section ${id} has no card`);
    // a section of several cards: two columns side by side on a wide screen, one after the other on others
    const [a, b] = [...sec.querySelectorAll(".setpart")].filter(vis).map((x) => x.getBoundingClientRect());
    if (b && (innerWidth >= 1100 ? Math.abs(a.top - b.top) > 1 || b.left <= a.right : b.top < a.bottom)) bad.push(`section ${id}: its two halves aren't ${innerWidth >= 1100 ? "side by side" : "one under the other"}`);
  }
  const ids = [...document.querySelectorAll("#setgrid [id]")].map((e) => e.id), dup = ids.filter((x, i) => ids.indexOf(x) !== i);
  if (dup.length) bad.push(`drawn twice: ${[...new Set(dup)].join(", ")}`);
  const tz = document.querySelector("#set-location select[name=tz]");
  if (!tz || !vis(tz)) bad.push("no time zone in Location & time");
  else if (!tz.closest("tr").textContent.includes("Time zone")) bad.push("the time zone field isn't labeled Time zone");
  if (document.documentElement.scrollWidth > innerWidth + 1) bad.push(`page scrolls sideways: ${document.documentElement.scrollWidth} px wide in a ${innerWidth} px window`);
  return bad;
}

// Settings' structure at one width, in its usual state and with every card a server can have (the SFTP inbox and
// SD cards on, so the Import card is there too: made up in the page, nothing is turned on), and every section's
// link in the section list taking you to it
async function settingsChecks(page, problems) {
  const w = page.viewportSize().width, add = (what, list) => list.forEach((p) => problems.push(`${w} px, Settings structure${what}: ${p}`));
  for (const full of [false, true]) {
    if (full) await page.route("**/web/api/admin/storage", async (r) => { const res = await r.fetch(), j = await res.json();
      j.sftp.enabled = true; j.sftp.fingerprint = FAKE_FINGERPRINT; j.sd.enabled = true; r.fulfill({ response: res, json: j }); });
    await page.goto(base + "/#settings");
    await page.reload();                             // a fresh load, so the made-up storage answer is used
    await page.locator("#config form").waitFor();
    await page.locator("#species .spcheck").waitFor();
    if (full) await page.locator("#impcard .note, #impcard .imp").first().waitFor();
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(200);
    const tag = full ? ", every card" : "";
    add(tag, await page.evaluate(settingsInPage));
    if (full && !(await page.locator("#sethere").evaluate((d) => d.open))) problems.push(`${w} px: the server's own storage cards stay folded while in use`);
    if (!full && (await page.locator("#impcard").count())) problems.push(`${w} px: an Import card with no SD cards or SFTP inbox set up`);
    if (full) await page.unroute("**/web/api/admin/storage");
  }
  for (const id of await page.locator("#setnav a").evaluateAll((as) => as.map((a) => a.dataset.sec))) {
  // twice at most: a banner at the top that goes away right after the click (the new server finishing its first
  // jobs) moves everything up by its height; the second click shows whether the link itself is wrong
  for (let attempt = 0; attempt < 2; attempt++) {
    const bannersBefore = await page.locator("#banners").evaluate((b) => b.offsetHeight);
    await page.click(`#setnav a[data-sec="${id}"]`);
    await page.waitForFunction((id) => { const t = document.getElementById("set-" + id).getBoundingClientRect().top;   // the smooth scroll got there
      return (t > -2 && t < 300) || scrollY + innerHeight >= document.documentElement.scrollHeight - 2; }, id, { timeout: 5000 }).catch(() => {});
    for (let last = -1, same = 0, k = 0; same < 3 && k < 50; k++) {   // and has stopped
      const y = await page.evaluate(() => scrollY); same = y === last ? same + 1 : 0; last = y; await page.waitForTimeout(100); }
    const r = await page.locator(`#set-${id}`).evaluate((s) => { const b = s.getBoundingClientRect(), h = s.querySelector(".sechd").getBoundingClientRect();
      const under = [...document.querySelectorAll("nav.tabs, #setnav")].filter((n) => getComputedStyle(n).position === "sticky").map((n) => n.getBoundingClientRect())
        .filter((q) => q.left < h.right && q.right > h.left);   // only bars above the heading, not the list beside it
      const stick = Math.max(0, ...under.map((q) => q.bottom));
      return { top: b.top - stick, hTop: h.top, covered: h.top < stick - 2, open: s.tagName !== "DETAILS" || s.open, hash: location.hash, end: scrollY + innerHeight >= document.documentElement.scrollHeight - 2 }; });
    const bad = r.covered || (!r.end && Math.abs(r.top) > 80) || r.hTop > 900;
    if (bad && !attempt && (await page.locator("#banners").evaluate((b) => b.offsetHeight)) !== bannersBefore) continue;
    if (!r.open) problems.push(`${w} px: the ${id} link leaves its section folded`);
    if (r.hash !== `#settings/${id}`) problems.push(`${w} px: the ${id} link doesn't link to #settings/${id} (${r.hash})`);
    if (bad) problems.push(`${w} px: the ${id} link doesn't bring its heading into view (heading at ${Math.round(r.hTop)} px)`);
    break;
  }
  }
  await page.goto(base + "/#settings/location");      // a deep link, opened fresh
  await page.reload();
  await page.locator("#config form").waitFor();
  await page.waitForTimeout(300);
  const tzTop = await page.locator("#set-location select[name=tz]").evaluate((e) => e.getBoundingClientRect().top);
  if (tzTop < 0 || tzTop > 900) problems.push(`${w} px: #settings/location doesn't show the time zone (at ${Math.round(tzTop)} px)`);
  await page.goto(base + "/#settings");
  await page.reload();
}

// Photos in the report (made-up demo photos): a made-up slow photo source, by delaying the photo routes inside the
// browser. The loading boxes show and go, a double-click opens one photo with one request, a slow photo that comes
// in after the next one was asked for is not shown, and the day's "Animals spotted" row: All first and picked, each animal switching the picker at top.
async function photoChecks(browser, problems) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const page = await ctx.newPage();
  const fail = (m) => problems.push("photos: " + m);
  const asked = new Map(), slowFor = new Map();   // photo url path -> times asked; -> delay in ms
  let delay = 1500;
  await page.route(/\/web\/api\/photos\/\d+(\/thumb)?(\?.*)?$/, async (r) => {
    const u = new URL(r.request().url()).pathname;
    asked.set(u, (asked.get(u) || 0) + 1);
    await new Promise((res) => setTimeout(res, slowFor.has(u) ? slowFor.get(u) : delay));
    await r.continue().catch(() => {});
  });
  await page.goto(base + CAL_VIEW);
  await page.fill("#token", token);
  await page.click("#loginform button[type=submit]");
  await page.locator("#app:not([hidden])").waitFor();
  await page.locator("#log").scrollIntoViewIfNeeded();
  // 0. nothing clicked yet: the page shows today (or the month's latest day with photos) and says so, with All picked
  const cap0 = page.locator("#daycard .daycap h4");
  await cap0.waitFor();
  const head0 = (await cap0.textContent()).trim(), day0 = (await page.locator("#daycard .dayhead h3").textContent()).trim();
  const note0 = ((await page.locator("#daycard .daycap .note").textContent()) || "").trim();
  if (!day0.startsWith("Photos from ") || !CAL_HEAD.test(head0) || !/^(Today is picked to start|Picked to start: the latest day in )/.test(note0))
    fail(`the default day doesn't say it was picked to start (${day0} / ${head0} / ${note0})`);
  if (!/^All \d+$/.test(((await page.locator("#cal .animals button.chip").first().textContent()) || "").trim())
    || (await page.locator("#cal .animals button.chip").first().getAttribute("aria-pressed")) !== "true") fail("All isn't the first pill, picked, on the default day");
  const calN = +(await page.locator("#cal td.cd .cn").last().textContent());
  await page.locator("#cal td.cd .cn").last().click();
  const day = page.locator("#daycard");
  const dayTitle = (await day.locator(".dayhead h3").textContent()).trim(), dayName = dayTitle.replace(/^Photos from /, "").replace(/ \(today\)$/, "");
  if (!dayTitle.startsWith("Photos from ")) fail(`a clicked day's title: ${dayTitle}`);
  const allPill = page.locator('#cal .animals [data-lg="all"]'), allN = calN;   // "Animals spotted" is over the calendar, for the whole month
  const head1 = (await day.locator(".daycap h4").textContent()).trim();
  // the heading's deer visits and other animals' visits add up to the calendar's own number for that day: a buck and a
  // doe that came together are one visit on the calendar and one card (dayCardChecks clicks such a day)
  const m1 = head1.match(CAL_HEAD);
  if (!m1 || +(m1[1] || 0) + +(m1[3] || 0) !== calN) fail(`a clicked day's heading (${head1}) doesn't add up to the calendar's ${calN}`);
  if (/calendar\)|came together/.test(head1 + ((await day.locator(".daycap .note").allTextContents()).join(" ")))) fail(`a clicked day's heading or note isn't plain: ${head1}`);
  if (/\d(st|nd|rd|th)\b/.test(day0 + head0 + dayTitle + head1)) fail("an ordinal in the day heading");
  if ((await allPill.getAttribute("aria-pressed")) !== "true") fail("All isn't picked on a clicked day");
  if ((await page.locator("#cal .animals [aria-pressed=true]").count()) !== 1) fail("more than one pill lit with All");
  if ((await day.locator(".gallery .shot").count()) !== allN) fail(`All says ${allN} but the day shows ${await day.locator(".gallery .shot").count()} visits`);
  const named = await day.locator(".gallery .shot span").evaluateAll((ss) => ss.map((s) => (s.querySelector("b") || {}).textContent || ""));
  if (named.some((x) => !x)) fail("a card under All doesn't name its animal");
  const stripSum = async () => (await day.locator("table.hstrip tr:nth-child(2) td").allTextContents()).reduce((a, x) => a + (+x || 0), 0);
  if ((await stripSum()) !== allN) fail(`the hours add up to ${await stripSum()}, not the ${allN} visits All shows`);
  // 1. thumbnails: "Loading…" in a box the card's size, then the photo
  const first = day.locator("a.shot .frame").first();
  await first.waitFor();
  if (!(await first.evaluate((f) => f.classList.contains("busy") && f.getAttribute("aria-busy") === "true")))
    fail("a slow thumbnail shows no loading box");
  else {
    if (!(await first.locator(".ph").isVisible()) || !(await first.locator(".ph").textContent()).includes("Loading"))
      fail("the loading box doesn't say Loading");
    const box = await first.boundingBox();
    if (!box || Math.abs(box.width - box.height) > 2 || box.width < 60) fail(`the loading box isn't the card's square (${JSON.stringify(box)})`);
  }
  await page.waitForFunction(() => !document.querySelector("#daycard .frame.busy"), null, { timeout: 15000 });
  if (!(await first.locator("img").evaluate((im) => im.naturalWidth > 0)) || (await first.locator(".ph").isVisible()))
    fail("the thumbnail didn't replace its loading box");
  for (const [u, n] of asked) if (n > 1) fail(`${u} asked for ${n} times`);
  // reduced motion: the words stay, the spinner doesn't turn (it isn't shown)
  await page.emulateMedia({ reducedMotion: "reduce" });
  const still = await page.evaluate(() => { const f = document.createElement("div"); f.innerHTML = '<i class="spinner"></i>'; document.body.append(f);
    const d = getComputedStyle(f.firstChild).display; f.remove(); return d; });
  if (still !== "none") fail("the spinner turns with reduced motion asked for");
  await page.emulateMedia({ reducedMotion: "no-preference" });
  // 2. a double-click on a thumbnail: one lightbox, one request, still open
  const shot = day.locator("a.shot").first();
  const href = new URL(await shot.evaluate((a) => a.href)).pathname;
  delay = 2500;
  await shot.dblclick();
  const lb = page.locator("#lightbox");
  if (!(await lb.isVisible())) fail("a double-click closed the photo again");
  if (!(await lb.locator(".lbwait").isVisible()) || (await lb.getAttribute("aria-busy")) !== "true") fail("no Loading photo while the photo comes");
  if (!(await page.locator("#lbstatus").textContent()).includes("Loading photo")) fail("the screen-reader status doesn't say Loading photo");
  await page.waitForFunction(() => !document.getElementById("lightbox").classList.contains("busy"), null, { timeout: 15000 });
  if ((await page.locator(".lightbox:not([hidden])").count()) !== 1) fail("more than one photo viewer open");
  if (asked.get(href) !== 1) fail(`a double-click asked for the photo ${asked.get(href)} times`);
  const opened = await lb.locator(".stage img").evaluate((im) => new URL(im.src).pathname);
  if (opened !== href) fail(`the opened photo isn't the one clicked (${opened}, wanted ${href})`);
  // 2b. the viewer's buttons (F15) and its focus (F37): Wrong animal?, Show this day and Download under the caption;
  // Tab and Shift+Tab stay in the viewer, Esc closes it and the keyboard is back on the thumbnail
  const acts = (await lb.locator(".lbacts .btn:visible").allInnerTexts()).map((t) => t.trim());
  if (JSON.stringify(acts) !== JSON.stringify(["Wrong animal?", "Show this day", "Download"])) fail(`the photo viewer's buttons: ${JSON.stringify(acts)}`);
  const down = await lb.locator("#lbdown").evaluate((a) => [new URL(a.href).pathname, a.download]);
  if (down[0] !== href || !/^photo-\d+.*\.jpg$/.test(down[1])) fail(`Download isn't this photo's file (${down})`);
  const capBox = await lb.locator(".cap").boundingBox(), actBox = await lb.locator(".lbacts").boundingBox();
  if (!capBox || !actBox || actBox.y < capBox.y + capBox.height - 1) fail("the viewer's buttons aren't under the caption");
  for (let i = 0; i < 12; i++) {
    await page.keyboard.press(i < 8 ? "Tab" : "Shift+Tab");
    if (!(await page.evaluate(() => document.getElementById("lightbox").contains(document.activeElement)))) { fail(`Tab ${i + 1} walked out of the photo viewer`); break; }
  }
  await page.keyboard.press("Escape");
  if (await lb.isVisible()) fail("Esc didn't close the photo viewer");
  if (!(await page.evaluate((h) => { const a = document.activeElement; return !!a && a.matches("a.shot") && new URL(a.href).pathname === h; }, href)))
    fail("closing the photo viewer didn't put the keyboard back on its thumbnail");
  // 3. step on while a slow photo loads (with the 8 s hint), then on again: only the newest is shown
  // a less common visitor's gallery, as before U3 put the bucks first (photos seen earlier in this run come from the cache)
  const gal = page.locator('#photos [data-gal]:not([data-gal="buck"])').filter({ has: page.locator("a.shot >> nth=2") }).first();
  const hrefs = await gal.locator("a.shot").evaluateAll((as) => as.slice(0, 3).map((a) => new URL(a.href).pathname));
  if (hrefs.length < 3) fail("no gallery with three photos in the demo");
  else {
    delay = 200;
    slowFor.set(hrefs[1], 10000);
    await gal.locator("a.shot").first().scrollIntoViewIfNeeded();
    await gal.locator("a.shot").first().click();
    await page.waitForFunction(() => !document.getElementById("lightbox").classList.contains("busy"), null, { timeout: 15000 });
    await lb.locator("#lbvisit .nv").click();     // the next card (‹ › on the photo stay in this one's visit)
    await lb.locator(".lbwait .slow").waitFor({ state: "visible", timeout: 12000 }).catch(() => fail("no \"Still fetching\" hint after 8 s"));
    await lb.locator("#lbvisit .nv").click();     // the next card (‹ › on the photo stay in this one's visit)
    await page.waitForFunction(() => !document.getElementById("lightbox").classList.contains("busy"), null, { timeout: 15000 });
    await page.waitForTimeout(2500);                 // the slow one comes in now
    const shown = await lb.locator(".stage img").evaluate((im) => new URL(im.src).pathname);
    if (shown !== hrefs[2]) fail(`a stale photo was shown (${shown}, wanted ${hrefs[2]})`);
    if (!(await lb.locator("#lbvisit").textContent()).includes("Visit 3 of")) fail("the viewer doesn't say it's on the third visit");
    if (await lb.locator(".lbwait").isVisible()) fail("Loading photo still shows after the photo came");
    await page.keyboard.press("Escape");
  }
  // 3b. Show this day, from the Photos gallery: the season log on that photo's day, the viewer closed
  const gshot = page.locator("#photos a.shot").first();
  if (await gshot.count()) {
    const t = await gshot.getAttribute("data-t");
    delay = 0; await gshot.scrollIntoViewIfNeeded(); await gshot.click();
    await lb.locator("#lbday").click();
    if (await lb.isVisible()) fail("Show this day left the viewer open");
    const sel = await page.locator("#cal td.cd.sel").getAttribute("data-d").catch(() => null);
    if (!t || sel !== t.slice(0, 10)) fail(`Show this day picked ${sel}, not the photo's day ${t}`);
    if (!(await page.evaluate(() => document.getElementById("cal").contains(document.activeElement)))) fail("Show this day didn't put the keyboard on the calendar");
    // Wrong animal?: the picker opens in the viewer, under the photo (no pop-up, no trip to Teach), with big
    // buttons and a Close that leaves the viewer open; Escape closes the picker first, then the viewer
    await gshot.scrollIntoViewIfNeeded(); await gshot.click();
    await lb.locator("#lbwrong").click();
    await lb.locator(".fixpanel .fixpick").first().waitFor({ timeout: 10000 }).catch(() => fail("Wrong animal? opened no picker in the viewer"));
    if (await lb.locator(".fixpanel").count()) {
      const small = await lb.locator(".fixpanel .fixpick").evaluateAll(bs => bs.filter(b => b.checkVisibility() && b.getBoundingClientRect().height < 44).length);
      if (small) fail(`${small} Wrong animal? buttons are under 44 px tall`);
      await lb.locator(".fixpanel .fixx").click();
      if (await lb.locator(".fixpanel").count()) fail("Close left the Wrong animal? picker open");
      if (!(await lb.isVisible())) fail("closing the picker closed the photo viewer too");
      await lb.locator("#lbwrong").click(); await lb.locator(".fixpanel").waitFor();
      await page.keyboard.press("Escape");
      if (await lb.locator(".fixpanel").count()) fail("Escape didn't close the Wrong animal? picker");
    }
    await page.keyboard.press("Escape");
    if (await page.locator("#calthis").isVisible()) await page.locator("#calthis").click();   // back to the clicked day for what follows
    await page.locator("#cal td.cd .cn").last().click();
  }
  // 4. "Animals spotted", over the calendar: at most two rows (the rest behind More); a picked animal changes the
  // calendar's numbers, the sentence, the day's hours and photos, and stays on another day; the picker at the top doesn't
  delay = 0;
  const cal = page.locator("#cal"), picks = cal.locator(".animals [data-lg]:not([data-lg=all])"), top = () => page.evaluate(() => (document.querySelector("#today .seg button[aria-pressed=true]") || {dataset: {}}).dataset.a);
  if (!(await cal.locator(".animals .lbl").textContent()).includes("Animals spotted:")) fail("the chip row isn't labeled Animals spotted");
  const rows = () => cal.locator(".animals .chip").evaluateAll((bs) => new Set(bs.filter((b) => !b.hidden).map((b) => Math.round(b.getBoundingClientRect().top))).size);
  if ((await rows()) > 2) fail(`Animals spotted takes ${await rows()} rows`);
  const top0 = await top(), more = cal.locator("[data-lgmore]");
  if (await more.isVisible()) await more.click();
  const n = await picks.count();
  if (n < 2) fail("no Animals spotted chips in a busy month");
  for (let i = 0; i < n; i++) {
    const c = picks.nth(i), a = await c.getAttribute("data-lg"), want = +((await c.textContent()).match(/(\d+)\s*$/) || [0, 0])[1];
    await c.click();
    const got = await cal.locator("td.cd .cn").evaluateAll((cs) => cs.reduce((s, x) => s + +x.textContent, 0));
    if (got !== want) fail(`chip ${a} says ${want} but the calendar adds up to ${got}`);
    if ((await cal.locator(".animals [aria-pressed=true]").getAttribute("data-lg")) !== a) fail(`chip ${a} isn't the one lit`);
    const here = +(await cal.locator("td.cd.sel .cn").textContent()), hd = (await day.locator(".daycap h4").textContent()).trim();
    if ((await day.locator(".gallery .shot").count()) !== here || (await stripSum()) !== here) fail(`chip ${a}: the day's photos or hours aren't the calendar's ${here}`);
    if (here ? !hd.endsWith(` · ${here} visit${here === 1 ? "" : "s"}`) : !/^No .+ on this day$/.test(hd) || !(await day.locator(".allrow button").isVisible())) fail(`chip ${a}: heading ${hd}`);
    for (const p of await page.evaluate(gapsInPage, ["#log", MIN_GAP, MIN_TEXT_GAP])) fail(`chip ${a}, spacing: ${p}`);
  }
  if ((await top()) !== top0) fail("an animal picked in the season log changed the picker at the top");
  const last = await picks.nth(n - 1).getAttribute("data-lg");
  await more.isVisible() && await more.click();
  if (!(await cal.locator(`[data-lg="${last}"]`).isVisible())) fail("Less hides the picked animal");
  if ((await rows()) > 2) fail(`Animals spotted takes ${await rows()} rows with ${last} picked`);
  await cal.locator("td.cd .cn").first().click();
  if ((await cal.locator(".animals [aria-pressed=true]").getAttribute("data-lg")) !== last) fail("the picked animal didn't stay on another day");
  await allPill.click();
  if ((await allPill.getAttribute("aria-pressed")) !== "true") fail("All doesn't light again when clicked");
  await ctx.close();
}

// The Season log's day card on a day when deer of different kinds came together (a buck and a doe: one visit on the
// "All deer" calendar): at every width, light and dark, that visit is one card named for both ("Buck + Doe"), the
// heading adds up to the calendar's number, the cards are as many, each kind's pill
// still counts the visit and shows as many cards as its number on the calendar, the day card has nothing sticking out, the heading wraps
// inside its card and keeps clear of the hours above it, and a long camera name doesn't push the page sideways.
async function dayCardChecks(browser, problems) {
  for (const width of WIDTHS) for (const theme of ["light", "dark"]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: theme, locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage(), w = `${width} px, ${theme}`, fail = (m) => problems.push(`day card, ${w}: ${m}`);
    await page.goto(base + CAL_VIEW);
    await page.evaluate((t) => localStorage.setItem("chf-theme", t), theme);
    await page.reload();
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.locator("#cal td.cd").first().waitFor();
    // the month's days where the deer kinds' visits add up to more than "All deer" (the season data, every camera)
    const d = await page.evaluate(async () => {
      const S = await (await fetch("/web/api/season", { credentials: "same-origin" })).json();
      const kinds = ["buck", "doe", "fawn", "deer"], count = (g, x) => (S.log[g] || []).filter((v) => v[0].startsWith(x)).length;
      return [...document.querySelectorAll("#cal td.cd .cn")].map((c) => c.closest("td").dataset.d)
        .filter((x) => kinds.reduce((a, g) => a + count(g, x), 0) > count("deer_all", x)).pop() || null;
    });
    if (!d) { fail("no day in the demo month where deer of different kinds came together"); await ctx.close(); continue; }
    await page.locator(`#cal td.cd[data-d="${d}"]`).click();
    const day = page.locator("#daycard");
    await day.locator(".daycap h4").waitFor();
    const calN = +(await page.locator(`#cal td.cd[data-d="${d}"] .cn`).textContent());
    const head = (await day.locator(".daycap h4").textContent()).trim(), note = ((await day.locator(".daycap .note").allTextContents()).join(" ")).trim();
    const m = head.match(CAL_HEAD);
    if (!m || +(m[1] || 0) + +(m[3] || 0) !== calN) fail(`the heading (${head}) doesn't add up to the calendar's ${calN} on ${d}`);
    if (/calendar\)|came together/.test(head + note)) fail(`the heading or its note isn't plain (${head} / ${note})`);
    const cards = await day.locator(".gallery .shot span b").allTextContents();
    if (cards.length !== calN) fail(`the calendar says ${calN} but the day shows ${cards.length} cards`);
    if (!cards.some((x) => / \+ /.test(x))) fail(`no card names both kinds of deer that came together (${cards.join(", ")})`);
    // each kind of deer counts that visit too: picked, its number on the calendar is the cards it shows
    const pick = async (a) => { const c = page.locator(`#cal .animals [data-lg="${a}"]`); if (!(await c.isVisible())) await page.locator("#cal [data-lgmore]").click(); await c.click(); };
    let kinds = 0;
    for (const a of ["buck", "doe", "fawn", "deer"]) {
      if (!(await page.locator(`#cal .animals [data-lg="${a}"]`).count())) continue;
      await pick(a);
      const k = +(await page.locator(`#cal td.cd[data-d="${d}"] .cn`).textContent()), got = await day.locator(".gallery .shot").count();
      if (got !== k) fail(`${a}: the calendar says ${k} but the day shows ${got} cards`);
      kinds += k;
    }
    if (kinds <= +(m ? m[1] || 0 : 0)) fail(`the kinds of deer add up to ${kinds}, not more than the ${head} on a day deer came together`);
    await pick("all");
    // a long camera name on the first card (made up in the page only), to see it wrap inside the card
    await day.locator(".gallery .shot small").first().evaluate((s) => { s.textContent = "North ridge feeder camera by the long creek crossing + South pond trail camera"; });
    const fit = await day.evaluate((card) => {
      const h = card.querySelector(".daycap h4"), above = card.querySelector(".legend2"), r = h.getBoundingClientRect(), c = above.getBoundingClientRect(), k = card.getBoundingClientRect();
      return { over: h.scrollWidth > h.clientWidth + 1, out: r.right > k.right + 1 || r.left < k.left - 1, clash: r.top < c.bottom, wide: document.documentElement.scrollWidth > innerWidth };
    });
    if (fit.over || fit.out) fail(`the heading (${head}) sticks out of the day card`);
    if (fit.clash) fail("the heading runs into the hours above it");
    if (fit.wide) fail("the page scrolls sideways");
    for (const p of await page.evaluate(inPage, "#daycard")) fail(p);
    for (const p of await page.evaluate(gapsInPage, ["#daycard", MIN_GAP, MIN_TEXT_GAP])) fail("spacing: " + p);
    await ctx.close();
  }
}

// The Season log's ranges: it opens on Last 14 days, each range and Calendar is one click, Custom's From and To change
// the list at once, totals add up to the cards, a long range adds cards as it scrolls without drawing the ones already
// there again, the address follows, and nothing sticks out, at every width.
async function rangeChecks(browser, problems) {
  for (const width of WIDTHS) {
    const { ctx, page, errors } = await login(browser, width);
    const fail = (m) => problems.push(`season log ranges, ${width} px: ${m}`);
    await page.goto(base + "/");      // signed in: the page as it opens, without ?view=calendar
    const card = page.locator("#rangecard");
    await card.locator(".dayhead h3").waitFor();
    const pressed = async () => page.locator('#logview [aria-pressed="true"]').allTextContents();
    if ((await pressed()).join() !== "Last 14 days") fail(`it doesn't open on Last 14 days (${(await pressed()).join()})`);
    if (await page.locator("#logwrap").isVisible()) fail("the calendar shows under the range");
    const chips = await page.locator("#logview button.chip").allTextContents();
    if (chips.join("|") !== "Last 7 days|Last 14 days|Last 30 days|Whole season|Custom|Calendar") fail(`the switch reads ${chips.join(", ")}`);
    for (const id of ["7", "30", "season", "custom", "14"]) {
      await page.locator(`#logview [data-view="${id}"]`).click();
      if (new URLSearchParams(await page.evaluate(() => location.search)).get("range") !== id) fail(`the address doesn't follow ${id}`);
      const all = await card.locator('.animals [data-lg="all"]').textContent().catch(() => null);
      if (all) {
        const n = +(all.match(/(\d+)\s*$/) || [0, 0])[1], left = +((await card.locator("#rangemore").textContent().catch(() => "")).match(/\((\d+) left\)/) || [0, 0])[1];
        const cards = await card.locator(".gallery .shot").count();
        if (cards + left !== n) fail(`${id}: All says ${n}, the list has ${cards} and ${left} left`);
      }
      for (const p of await page.evaluate(inPage, "#rangecard")) fail(`${id}: ${p}`);
      for (const p of await page.evaluate(gapsInPage, ["#rangecard", MIN_GAP, MIN_TEXT_GAP])) fail(`${id}, spacing: ${p}`);
      if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) fail(`${id}: the page scrolls sideways`);
    }
    // Custom: From and To, the list follows at once
    await page.locator('#logview [data-view="custom"]').click();
    const to = await page.locator("#logto").inputValue();
    await page.locator("#logfrom").fill(to);
    await page.locator("#logfrom").dispatchEvent("change");
    const t = (await card.locator(".dayhead h3").textContent()).trim();
    if (/–/.test(t.split(" · ")[0])) fail(`Custom from ${to} to ${to} still shows a span (${t})`);
    if (!new URLSearchParams(await page.evaluate(() => location.search)).get("from")) fail("Custom's dates aren't in the address");
    for (const p of await page.evaluate(inPage, "#logcustom")) fail(`Custom: ${p}`);
    // the whole season: the next cards come as the end nears, and the ones already there stay the same nodes
    await page.locator('#logview [data-view="season"]').click();
    if (await card.locator("#rangemore").count()) {
      await card.locator(".shotbox").first().evaluate((b) => { b.dataset.mark = "1"; });
      const before = await card.locator(".gallery .shot").count();
      await card.locator("#rangemore").scrollIntoViewIfNeeded();
      await page.waitForFunction((n) => document.querySelectorAll("#rangecard .gallery .shot").length > n, before, { timeout: 5000 }).catch(() => fail("no more cards as the list's end came near"));
      if (!(await card.locator('.shotbox[data-mark="1"]').count())) fail("the cards already shown were drawn again");
      // a tab further down jumps past the log: nothing is added above it, so its heading stays where it stopped
      const had = await card.locator(".gallery .shot").count();
      if (await card.locator("#rangemore").count()) for (const id of ["patterns", "photos"]) {
        await page.locator(`nav.tabs a[href="#${id}"]`).click();
        await page.waitForTimeout(700);
        const top = await page.locator("#" + id).evaluate((s) => Math.round(s.getBoundingClientRect().top));
        if (top < 0 || top > 300 || (await card.locator(".gallery .shot").count()) !== had) fail(`the ${id} tab doesn't stop at its heading (${top} px)`);
      }
    }
    // See this day: that day on the calendar
    const see = card.locator("[data-see]").first(), d = await see.getAttribute("data-see");
    await see.click();
    if (!(await page.locator("#logwrap").isVisible()) || (await page.locator("#cal td.cd.sel").getAttribute("data-d")) !== d) fail(`See this day doesn't open ${d} on the calendar`);
    if ((await pressed()).join() !== "Calendar") fail("Calendar isn't the pressed view after See this day");
    // back to a range: its cards are the same nodes (kept while the calendar showed)
    await page.locator('#logview [data-view="season"]').click();
    if (!(await card.locator('.shotbox[data-mark="1"]').count())) fail("switching back to the range drew its cards again");
    if (errors.length) fail("page errors: " + errors.join("; "));
    await ctx.close();
  }
}

// Share keys at phone width (360 px): + Share with a buddy, the inline name message, Pick cameras… with nothing
// checked, Make a key to send, the key shown once with Copy
// (navigator.clipboard is stubbed in the page: nothing reaches the real clipboard), one row open at a time, Save
// only after a change, Make a new key (the old one gets 401 at once), Revoke, Restore and Delete. Only keys this
// check makes are touched, and they're deleted again, so the demo's own keys stay as they were for the shots.
async function shareChecks(browser, problems, check) {
  const ctx = await browser.newContext({ viewport: { width: 360, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  await ctx.addInitScript(() => { window.__copied = null;
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (t) => { window.__copied = t; } } }); });
  const page = await ctx.newPage();
  page.on("dialog", (d) => d.accept());
  const fail = (m) => problems.push("share keys: " + m);
  const works = async (key) => (await ctx.request.get(base + "/api/v1/whoami", { headers: { Authorization: "Bearer " + key } })).status();
  await page.goto(base + CAL_VIEW);
  await page.fill("#token", token);
  await page.click("#loginform button[type=submit]");
  await page.locator("#app:not([hidden])").waitFor();
  await page.goto(base + "/#settings");
  await page.locator("#share #sknew").waitFor();
  await page.waitForLoadState("networkidle");
  const cards = "#setgrid .scard", share = page.locator("#share");
  const openRows = () => share.locator('.skhead[aria-expanded="true"]').count();
  // 1. + Share with a buddy, then Make a key to send with no name: a plain message by the field, nothing made
  const before = await share.locator(".skrow:not(.new)").count();
  await page.click("#sknew");
  if (!(await page.evaluate(() => document.activeElement && document.activeElement.id === "skname"))) fail("+ Share with a buddy doesn't put the cursor in the name");
  await share.locator("#newshare button[type=submit]").click();
  if (!(await page.locator("#sknameerr").isVisible()) || !(await page.locator("#sknameerr").textContent()).includes("your buddy’s name")) fail("no inline message for a missing name");
  if ((await page.locator("#skname").getAttribute("aria-invalid")) !== "true") fail("the empty name isn't marked aria-invalid");
  await check(page, "share: new key, no name", cards);
  // 2. Make a key to send: the row stays open with the key, Copy copies exactly it
  await page.fill("#skname", "Layout check");
  if (await page.locator("#sknameerr").isVisible()) fail("the name message stays after typing a name");
  // Pick cameras… with nothing checked: a message by the list, nothing made; All my places again clears it
  const places = share.locator("#newshare [name=places]");
  if (await places.count()) {
    await places.selectOption("pick");
    if (!(await share.locator("#newshare .pickbox").isVisible())) fail("Pick cameras… doesn't show the list");
    await share.locator("#newshare button[type=submit]").click();
    if (!(await share.locator("#newshare .pickerr").isVisible())) fail("Pick cameras… with nothing checked gives no message");
    if ((await share.locator(".skrow:not(.new)").count()) !== before) fail("a key was made with nothing picked");
    await check(page, "share: pick cameras, none checked", cards);
    await places.selectOption("all");
    if (await share.locator("#newshare .pickbox").isVisible()) fail("All my places leaves the camera list open");
  } else fail("no Which places? picker");
  await share.locator("#newshare button[type=submit]").click();
  await share.locator(".skmade").waitFor();
  if ((await share.locator(".skmade").textContent()) !== "Key made for Layout check") fail("no \"Key made for Layout check\" heading");
  if (!(await share.locator(".skwarn").textContent()).includes("scrambled copy")) fail("no copy-it-now notice");
  const key1 = (await page.locator("#freshkey").textContent()).trim();
  if (!key1.startsWith("chs_")) fail("the new key isn't shown");
  await page.click("#copykey");
  await page.waitForFunction(() => window.__copied !== null);
  if ((await page.evaluate(() => window.__copied)) !== key1) fail("Copy key copied something else");
  if ((await page.locator("#copykey").textContent()) !== "Copied ✓") fail("Copy key doesn't say Copied ✓");
  if (!(await page.locator("#copykeymsg").textContent()).includes("Copied") || (await page.locator("#copykeymsg").getAttribute("role")) !== "status") fail("no screen-reader Copied message");
  await page.waitForTimeout(2200);
  if ((await page.locator("#copykey").textContent()) !== "Copy key") fail("Copy key doesn't go back after 2 s");
  if (await page.locator("#copyshare").count()) {
    await page.click("#copyshare");
    await page.waitForFunction((k) => (window.__copied || "").includes(k) && window.__copied.length > k.length, key1);
  }
  if ((await share.locator(".skrow:not(.new)").count()) !== before + 1 || (await openRows()) !== 1) fail("the new key isn't the one open row");
  if ((await works(key1)) !== 200) fail("the new key doesn't work");
  await check(page, "share: key made", cards);
  const row = share.locator(".skrow.open");
  const kid = await row.getAttribute("data-id");
  const mine = share.locator(`.skrow[data-id="${kid}"]`);
  // 3. Save only after a change; a "Share key saved" toast
  const save = mine.locator("form.sharekey button[type=submit]");
  if (!(await save.isDisabled())) fail("Save is on before anything changed");
  await mine.locator("[name=label]").fill("Layout check 2");
  if (await save.isDisabled()) fail("Save stays off after a change");
  await mine.locator("[name=label]").fill("Layout check");
  if (!(await save.isDisabled())) fail("Save stays on after undoing the change");
  await mine.locator("[name=label]").fill("Layout check 2");
  await save.click();
  await page.locator("#toasts .toast.ok:has-text('Share key saved')").waitFor({ timeout: 5000 }).catch(() => fail("no Share key saved toast"));
  if (!(await mine.locator("form.sharekey button[type=submit]").isDisabled())) fail("Save is on again right after saving");
  if (!(await mine.locator(".skname").textContent()).includes("Layout check 2")) fail("the row's name didn't follow the save");
  // 4. one row open at a time, from the keyboard too
  const other = share.locator(`.skrow:not([data-id="${kid}"]):not(.new) .skhead`).first();
  if (await other.count()) {
    await other.focus();
    await page.keyboard.press("Enter");
    if ((await other.getAttribute("aria-expanded")) !== "true" || (await openRows()) !== 1) fail("Enter on another row doesn't make it the one open row");
    await check(page, "share: another row open", cards);
  }
  await mine.locator(".skhead").focus();
  await page.keyboard.press(" ");
  if ((await mine.locator(".skhead").getAttribute("aria-expanded")) !== "true" || (await openRows()) !== 1) fail("Space doesn't open the row");
  await page.click("#freshdone");
  if (await share.locator(".skmade").count()) fail("Done didn't hide the key");
  // 5. Make a new key: shown once, the old one stops at once
  await mine.locator("[data-rotate]").click();
  await share.locator(".skmade").waitFor();
  if (!(await share.locator(".skmade").textContent()).startsWith("New key made for Layout check 2")) fail("no \"New key made for\" heading");
  const key2 = (await page.locator("#freshkey").textContent()).trim();
  if (!key2.startsWith("chs_") || key2 === key1) fail("Make a new key didn't show a new key");
  if ((await works(key1)) !== 401) fail("the old key still works after Make a new key");
  if ((await works(key2)) !== 200) fail("the remade key doesn't work");
  await page.click("#copykey");
  await page.waitForFunction((k) => window.__copied === k, key2).catch(() => fail("Copy didn't copy the remade key"));
  // 6. Revoke: kept, grayed, cut off; Restore; Revoke again and Delete
  await mine.locator("[data-revoke]").click();
  await share.locator(`.skrow.revoked[data-id="${kid}"]`).waitFor();
  if (await share.locator(".skmade").count()) fail("a revoked key's secret is still shown");
  if ((await works(key2)) !== 401) fail("a revoked key still works");
  if (!(await mine.locator(".skbadge").isVisible())) fail("no Revoked badge");
  await check(page, "share: revoked", cards);
  await mine.locator("[data-restore]").click();
  await share.locator(`.skrow:not(.revoked)[data-id="${kid}"]`).waitFor();
  if ((await works(key2)) !== 200) fail("a restored key doesn't work");
  await mine.locator("[data-revoke]").click();
  await share.locator(`.skrow.revoked[data-id="${kid}"] [data-delete]`).click();
  await share.locator(`.skrow[data-id="${kid}"]`).waitFor({ state: "detached" });
  if ((await share.locator(".skrow:not(.new)").count()) !== before) fail("Delete left the row");
  await ctx.close();
}

// a "lat, lon" pasted into a camera's latitude box fills both boxes; a swapped pair fills neither and says so.
// The animal picker starts at All deer on every load, whatever was picked before.
async function pasteAndPickerChecks(browser, problems) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const page = await ctx.newPage();
  await page.goto(base + CAL_VIEW);
  await page.fill("#token", token);
  await page.click("#loginform button[type=submit]");
  await page.locator("#app:not([hidden])").waitFor();
  const pressed = () => page.locator('.seg [data-a][aria-pressed="true"]').first().getAttribute("data-a");
  await page.locator(".seg [data-a]").first().waitFor();
  // the banner's headline names what the camera picker shows ("All cameras"/"All properties"), never just one camera
  const head = await page.evaluate(() => {
    const s = document.querySelector("#selbox select");
    return { t: document.getElementById("title").textContent.trim(), sel: s ? s.value : "all" };
  });
  if (head.sel === "all" && !/^All (cameras|properties)$/.test(head.t))
    problems.push(`banner: the picker shows everything but the headline says "${head.t}", not "All cameras"/"All properties"`);
  // and with every camera on one property (the demo's cameras moved there, inside this page only): "All cameras"
  {
    const one = await ctx.newPage();
    let n = 0;
    await one.route("**/web/api/season*", async (r) => {
      const res = await r.fetch(), j = await res.json(), pid = (j.cameras[0] || {}).property_id;
      n = j.cameras.length;
      j.cameras.forEach((c) => { c.property_id = pid; });
      r.fulfill({ response: res, json: j });
    });
    await one.goto(base + CAL_VIEW);
    await one.locator("#app:not([hidden])").waitFor();
    await one.locator(".seg [data-a]").first().waitFor();
    const t = (await one.locator("#title").textContent()).trim();
    if (n < 2) problems.push("banner: the demo needs two cameras or more for the one-property headline check");
    else if (t !== "All cameras") problems.push(`banner: ${n} cameras on one property, but the headline says "${t}", not "All cameras"`);
    await one.close();
  }
  if (await page.locator('.seg [data-a="doe"]').count()) {
    await page.locator('.seg [data-a="doe"]').first().click();
    if ((await pressed()) !== "doe") problems.push("picker: Doe didn't get picked");
    await page.reload();
    await page.locator("#app:not([hidden])").waitFor();
    await page.locator(".seg [data-a]").first().waitFor();
    if ((await pressed()) !== "deer_all") problems.push(`picker: after a reload ${await pressed()} is picked, not All deer`);
  } else problems.push("picker: the demo data has no Doe to pick");
  // every chart names both axes
  await page.locator("#log").scrollIntoViewIfNeeded();
  const calN = +(await page.locator("#cal td.cd .cn").last().textContent());
  await page.locator("#cal td.cd .cn").last().click();
  // F8: the season calendar is a plain month (its weekday row is its title): a color, a count and a "people" tag only,
  // no week column or axis row, no camera marks, and a short key ("red = busiest", "Gray = no photos those days")
  const cal = await page.locator("#cal").evaluate((c) => ({ heads: c.querySelectorAll("table.cal thead th").length,
    extra: c.querySelectorAll("table.cal .axt, table.cal .wavg, table.cal .phm, table.cal .pmark").length,
    key: (c.querySelector(".legend2") || {}).textContent + " | " + (c.querySelector(".calkey") || {}).textContent,
    you: [...c.querySelectorAll("table.cal td.cd .ptag")].filter((y) => { const r = y.getBoundingClientRect(), td = y.closest("td").getBoundingClientRect(),
      dn = y.closest("td").querySelector(".dn").getBoundingClientRect(), cn = y.closest("td").querySelector(".cn");
      const hit = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
      return r.left < td.left - 0.5 || r.right > td.right + 0.5 || hit(r, dn) || (cn && hit(r, cn.getBoundingClientRect())); }).length }));
  if (cal.heads !== 7) problems.push(`calendar: ${cal.heads} header cells, not the 7 weekdays`);
  if (cal.extra) problems.push(`calendar: ${cal.extra} week-column, axis or camera marks left`);
  if (!/red = busiest/.test(cal.key) || !/people = someone was at the camera/.test(cal.key) || !/Gray = no photos those days/.test(cal.key) || /has photos|day shown|today/.test(cal.key))
    problems.push(`calendar: the key reads "${cal.key}"`);
  if (cal.you) problems.push(`calendar: ${cal.you} "people" tags stick out of their square or cover its date or count`);
  for (const [sel, want] of [["#weekgrid table.wk", ["Day", "Hour of day"]],
    ["#daycard table.hstrip", ["Visits in each hour", "Hour of day"]], ["#patterns table.pct", ["Animal", "Hour of day"]]]) {
    const el = page.locator(sel).first();
    if (!(await el.count())) { problems.push(`axes: no ${sel} in the demo`); continue; }
    const titles = (await el.locator(".axt").allTextContents()).join(" | ");
    for (const w of want) if (!titles.includes(w)) problems.push(`axes: ${sel} has no "${w}" axis title (has: ${titles})`);
    const box = await el.locator(".axt").first().boundingBox();
    if (!box || box.width < 10 || box.height < 6) problems.push(`axes: ${sel}'s axis title doesn't render`);
  }
  // U3: one Photos tab, bucks first with when they show up (linked to Time of day); the old Bucks address opens Photos
  if (await page.locator('nav.tabs a[href="#bucks"], #bucks').count()) problems.push("photos: a Bucks tab or section is still there");
  const buckWhen = page.locator('#photos [data-test="buck-when"]');
  if (!(await buckWhen.count()) || !/^When bucks show up: most often /.test((await buckWhen.innerText()).trim())) problems.push("photos: no \"When bucks show up\" line over the buck photos");
  else {
    const first = await page.evaluate(() => { const g = [...document.querySelectorAll("#photos [data-gal]")]; return g.length ? g[0].dataset.gal : ""; });
    if (first !== "buck") problems.push(`photos: the first gallery is ${first || "none"}, not the bucks`);
    await buckWhen.locator('a[href="#tod"]').click();
    await page.waitForTimeout(400);
    const seen = await page.evaluate(() => { const r = document.getElementById("tod").getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight; });
    if (!seen) problems.push("photos: Compare with does doesn't bring Patterns › Time of day into view");
  }
  await page.goto(base + "/#bucks");
  await page.waitForTimeout(1500);
  if ((await page.evaluate(() => location.hash)) !== "#photos") problems.push(`photos: the old #bucks address stays at ${await page.evaluate(() => location.hash)}`);
  await page.goto(base + "/#settings");
  const form = page.locator("form.camform").first();
  await form.locator('[name="lat"]').waitFor();
  const paste = (text) => form.locator('[name="lat"]').evaluate((el, t) => {
    const dt = new DataTransfer(); dt.setData("text/plain", t); el.focus();
    el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
  }, text);
  const vals = async () => [await form.locator('[name="lat"]').inputValue(), await form.locator('[name="lon"]').inputValue()];
  await paste("33.30, -108.45");
  if (JSON.stringify(await vals()) !== JSON.stringify(["33.3", "-108.45"])) problems.push(`paste: "33.30, -108.45" filled ${JSON.stringify(await vals())}`);
  await paste("33°18'00.0\"N 108°27'36.0\"W");
  if (JSON.stringify(await vals()) !== JSON.stringify(["33.3", "-108.46"])) problems.push(`paste: a DMS pair filled ${JSON.stringify(await vals())}`);
  await paste("-108.45, 33.30");
  if (JSON.stringify(await vals()) !== JSON.stringify(["33.3", "-108.46"])) problems.push("paste: a swapped pair changed the boxes");
  if (!/swapped/.test(await form.locator(".llhint").textContent())) problems.push("paste: a swapped pair shows no error");
  await ctx.close();
}

// Trail-camera photos on a share key (Settings): off unless checked, and checking it checks Which days animals came
// too, with no dialog. Until the server has the owner's one acceptance (shown here by answering the list as a fresh
// server would: photos_accepted null), the short photos note shows on the form with its own box and folded details,
// standing in for the season log's notice; saving without the box says so by it, and with it the key is made with
// photos_ack. Once accepted (the demo's own state), photos are a plain checkbox with no note. Unchecking Which days
// animals came unchecks photos. The keys made here are deleted again.
async function sharePhotoChecks(browser, problems, check) {
  const fail = (m) => problems.push("share keys, photos: " + m);
  const H = { "X-API-Token": token, "Content-Type": "application/json" };
  const list = await (await fetch(base + "/api/v1/share-keys", { headers: H })).json();
  const note = list.photos_disclaimer || {};
  if (!list.photos_accepted) fail("the demo server has no photos acceptance (shoot.sh's photo key should have made it)");
  if (!note.text || !/check your state's regulations/.test(note.text)) fail(`the photos note has no short text with "check your state's regulations"`);
  for (const [width, fresh] of [[360, true], [1280, true], [360, false]]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
    let sent = null;
    await ctx.route("**/*", async (r) => {
      const u = r.request().url();
      if (!u.startsWith(base)) return r.abort();
      if (fresh && /\/api\/v1\/share-keys$/.test(u) && r.request().method() === "GET") {
        const res = await r.fetch(), j = await res.json();
        return r.fulfill({ response: res, json: { ...j, photos_accepted: null } });
      }
      if (/\/api\/v1\/share-keys$/.test(u) && r.request().method() === "POST") sent = r.request().postDataJSON();
      return r.continue();
    });
    const page = await ctx.newPage();
    await page.goto(base + CAL_VIEW);
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.goto(base + "/#settings");
    await page.locator("#share #sknew").waitFor();
    await page.waitForLoadState("networkidle");
    await page.click("#sknew");
    const label = "Photo check " + width + (fresh ? " fresh" : "");
    await page.fill("#skname", label);
    const f = page.locator("#newshare"), act = f.locator('[name=scope][value="activity"]'), ph = f.locator('[name=scope][value="photos"]');
    const ack = f.locator(".photoack"), what = `${width} px${fresh ? " (not accepted yet)" : " (accepted)"}`;
    if (!(await ph.count())) { fail(`${what}: no Trail-camera photos box`); await ctx.close(); continue; }
    if ((await ph.isChecked()) || (await act.isChecked())) fail(`${what}: a new key starts with photos or the season log on`);
    if (fresh !== !!(await ack.count())) fail(`${what}: the photos note is ${fresh ? "missing" : "there after it was accepted"}`);
    // photos with the season log off: both on, and no dialog at all
    await ph.click();
    if (await page.locator("dialog[open]").count()) fail(`${what}: checking photos opened a dialog`);
    if (!(await ph.isChecked()) || !(await act.isChecked())) fail(`${what}: photos didn't bring Which days animals came with them`);
    if (!fresh && !(await f.locator(".photonote").isVisible())) fail(`${what}: no "Photos on." line`);
    if (fresh) {
      if (!(await ack.isVisible())) fail(`${what}: the photos note didn't show`);
      if (await f.locator(".actnote").isVisible()) fail(`${what}: the season log's notice shows too (it should ask once)`);
      const text = await ack.textContent();
      for (const t of ["Some states limit", "check your state's regulations", "my responsibility", "More about this"]) if (!text.includes(t)) fail(`${what}: the note doesn't say "${t}"`);
      if (await ack.locator("details").evaluate((d) => d.open)) fail(`${what}: the details aren't folded`);
      await check(page, "share: the photos note", "#newshare");
      await ack.locator("summary").click();
      for (const t of ["not legal advice", "GPS", "personal viewing", "once for this server"]) if (!(await ack.textContent()).includes(t)) fail(`${what}: More about this doesn't say "${t}"`);
      await check(page, "share: the photos note, opened", "#newshare");
      // saving without the box: an error by the box, nothing sent
      await f.locator("button[type=submit]").click();
      await page.waitForTimeout(300);
      if (!(await f.locator(".ackerr").isVisible())) fail(`${what}: saving without the box showed no error`);
      if (sent) fail(`${what}: the key was sent without the box`);
      if (!(await page.evaluate(() => document.activeElement && document.activeElement.name === "photoack"))) fail(`${what}: the focus didn't go to the box`);
      // unchecking the season log unchecks photos and hides the note; photos again brings both back
      await act.click();
      if ((await ph.isChecked()) || (await ack.isVisible())) fail(`${what}: unchecking Which days animals came left photos or the note on`);
      await ph.click();
      await ack.locator("[name=photoack]").check();
      if (await f.locator(".ackerr").isVisible()) fail(`${what}: the error stayed after checking the box`);
    } else {
      if (!(await f.locator(".actnote").isVisible())) fail(`${what}: the season log's notice doesn't show`);
      await act.click();
      if (await ph.isChecked()) fail(`${what}: unchecking Which days animals came left photos on`);
      await ph.click();
    }
    await check(page, "share: new key with photos", "#setgrid > .card");
    await f.locator("button[type=submit]").click();
    await page.locator("#share .skmade").waitFor();
    if (fresh && !(sent && sent.photos_ack && sent.photos_ack.accept === true && sent.photos_ack.version === note.version)) fail(`${what}: the key went without photos_ack (${JSON.stringify(sent && sent.photos_ack)})`);
    if (!fresh && sent && sent.photos_ack) fail(`${what}: photos_ack sent though the server has it already`);
    const keys = (await (await fetch(base + "/api/v1/share-keys", { headers: H })).json()).keys;
    const made = keys.find((k) => k.label === label);
    if (!made || !made.scopes.includes("photos") || !made.photos_accepted_at) fail(`${what}: the key wasn't made with photos (${JSON.stringify(made && made.scopes)})`);
    if (made) await fetch(base + "/api/v1/share-keys/" + made.key_id, { method: "DELETE", headers: H });
    await ctx.close();
  }
}

// The shared view: a share key signs in on the same page and sees the owner's page (app.js guest mode), read-only.
// Three demo keys from shoot.sh (GUEST_KEY: forecast only; GUEST_ACT_KEY: forecast and activity, one property;
// GUEST_PHOTO_KEY: the same with photos), and one more made and revoked here. The tabs follow the key's scopes;
// Settings, Teach, the Cameras table and every form are left out of the DOM (not just hidden). Every request the
// page makes is recorded: only share routes (access.SHARE_ROUTES), with photos only the two image routes, and no
// timer is started (load-on-open only).
const PHOTO_PATH = /^\/web\/api\/photos\/\d+(\/thumb)?$/;
const PHOTOS_NOTICE = "Photos are shared with you for personal viewing only. Some states restrict using or sharing trail-camera photos for hunting: you're responsible for following your state's laws. Don't pass the photos or this key on.";
const PAGE_PATHS = (p) => p === "/" || p.startsWith("/static/") || p === "/web/api/setup/status" || p === "/favicon.ico";
const OWNER_ONLY = ["#view-settings", "#view-teach", "#view-gallery", 'nav.tabs a[data-view="gallery"]', "#setgrid", "#teach", "#cameras", 'nav.tabs a[data-view="settings"]',
  'nav.tabs a[data-view="teach"]', "#app form", "#app .btn.danger", "#srccard", "#share", "#pair", "#server", ".ptag", "#upopen", "#upcard"];
const COUNT_TIMERS = () => { const si = window.setInterval; window.__iv = 0; window.setInterval = function () { window.__iv++; return si.apply(this, arguments); }; };
async function guestChecks(browser, problems, check) {
  const fail = (m) => problems.push("shared view: " + m);
  const keys = [[process.env.GUEST_KEY, false, "Hunting buddy"], [process.env.GUEST_ACT_KEY, true, "Neighbor"],
    [process.env.GUEST_PHOTO_KEY, true, "Photo buddy", true]];
  if (!keys.every(([k]) => k)) { fail("GUEST_KEY, GUEST_ACT_KEY and GUEST_PHOTO_KEY aren't set (shoot.sh makes them)"); return; }
  const open = async (width, theme) => {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: theme || "light", locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    await ctx.addInitScript(COUNT_TIMERS);
    const page = await ctx.newPage(), seen = [];
    page.on("request", (q) => seen.push(new URL(q.url()).pathname));
    return { ctx, page, seen };
  };
  // from the moment the key is entered: before that, the sign-in page only learns it isn't signed in (401)
  const signIn = async (page, key, seen) => {
    await page.goto(base + CAL_VIEW);
    await page.locator("#token").waitFor();
    await page.waitForLoadState("networkidle");
    if (seen) seen.length = 0;
    await page.fill("#token", key);
    await page.click("#loginform button[type=submit]");
  };
  const ready = async (page) => {
    await page.locator("#app:not([hidden]) .gbadge").waitFor({ timeout: 15000 });
    await page.locator("#app:not([hidden]) #today .stat").first().waitFor({ timeout: 15000 });
    await page.waitForLoadState("networkidle");
  };
  // the thumbnails come as they near the screen: scroll the page through, then wait for them
  const scrollThrough = async (page) => {
    const h = await page.evaluate(() => document.documentElement.scrollHeight);
    for (let y = 0; y < h; y += 600) { await page.evaluate((v) => scrollTo(0, v), y); await page.waitForTimeout(40); }
    await page.evaluate(() => scrollTo(0, 0));
    await page.waitForFunction(() => !document.querySelector("#app .frame.busy"), null, { timeout: 20000 }).catch(() => {});
  };
  for (const width of [360, 1280]) for (const theme of ["light", "dark"]) for (const [key, act, label, photos] of keys) {
    if (theme === "dark" && width === 360 && !photos) continue;       // both themes at both widths, with photos
    const what = `${width} px ${theme}, ${photos ? "with photos" : act ? "with activity" : "forecast only"}`;
    const { ctx, page, seen } = await open(width, theme);
    await signIn(page, key, seen);
    await ready(page);
    if (photos) await scrollThrough(page);
    const head = await page.locator("header.hero").textContent();
    if (!/Shared view · read-only/i.test(head) || !head.includes(label)) fail(`${what}: the header doesn't say "Shared view · read-only" and the key's label (${head})`);
    // F29: a key limited to one property names it in the headline, never "All cameras"
    if (act && /All (cameras|properties)/.test(await page.locator("#title").textContent())) fail(`${what}: a one-property key's headline says "${await page.locator("#title").textContent()}"`);
    if (!(await page.locator("#gout").isVisible())) fail(`${what}: no Sign out button`);
    if ((await page.locator("#best .sit").count()) < 1) fail(`${what}: no best sits`);
    // compact card: the text column (when, "2 times better than usual", weather, See …) on the left, the chance in its
    // own column on the right, vertically centered: the % big, or the no-% reason as small text (two lines at most)
    const sitBad = await page.evaluate(() => [...document.querySelectorAll("#best .sit")].map((c) => {
      const r = c.getBoundingClientRect(), rt = c.querySelector(".sbody > .rt"), pc = c.querySelector(".chance b"), body = c.querySelector(".sbody");
      if (!rt || !body || !/usual/.test(rt.textContent)) return `no "… than usual" words in the text column (${rt && rt.textContent})`;
      // the server's calibrated % or, while it has none yet, the reason in its place
      if (!pc || !/^(\d{1,2}%|\d+ of \d+|Checking…|More weeks needed|Not reliable yet|All cameras only|Location needed)$/.test(pc.textContent)) return `no headline % or reason (${pc && pc.textContent})`;
      const pr = pc.getBoundingClientRect(), b = body.getBoundingClientRect(), when = c.querySelector(".when");
      if (pr.left < b.right - 0.5) return "the % overlaps the text column";
      const col = c.querySelector(".chance").getBoundingClientRect();   // the whole right column (with its small lines)
      if (Math.abs((col.top + col.bottom) / 2 - (r.top + r.bottom) / 2) > 6) return "the right column isn't vertically centered";
      if (col.left < b.right - 0.5 || col.right > r.right + 0.5) return "the right column overlaps the text or sticks out";
      if (/%$/.test(pc.textContent) && parseFloat(getComputedStyle(pc).fontSize) <= parseFloat(getComputedStyle(when).fontSize)) return "the % isn't the biggest text";
      if (/^[A-Z]/.test(pc.textContent) && (parseFloat(getComputedStyle(pc).fontSize) > 14 || pr.height > 2.7 * parseFloat(getComputedStyle(pc).fontSize))) return "the no-% reason isn't small text on two lines at most";
      if (pr.right > r.right + 0.5) return "the % sticks out of the card";
      if (b.right > r.right + 0.5 || b.bottom > r.bottom + 0.5) return "the text sticks out of the card";
      if (r.height < 44) return "the card is under 44 px tall";
      if (c.scrollWidth > c.clientWidth) return "the card scrolls sideways";
      return "";
    }).filter(Boolean));
    if (sitBad.length) fail(`${what}: best sits: ${sitBad.join("; ")}`);
    if ((await page.locator("#weekgrid table.wk td[class^=hq]").count()) < 24) fail(`${what}: no week grid`);
    const tabs = (await page.locator("nav.tabs a:visible").allInnerTexts()).map((t) => t.trim());
    const want = ["This week", ...(act ? ["Season log", "Patterns"] : []), ...(photos ? ["Photos"] : [])];
    if (JSON.stringify(tabs) !== JSON.stringify(want)) fail(`${what}: tabs ${JSON.stringify(tabs)}, want ${JSON.stringify(want)}`);
    for (const sel of OWNER_ONLY) if (await page.locator(sel).count()) fail(`${what}: ${sel} is in the page`);
    for (const [sel, on] of [["#log", act], ["#patterns", act], ["#photos", photos]])
      if ((await page.locator(sel).count()) !== (on ? 1 : 0)) fail(`${what}: ${sel} ${on ? "missing" : "is in the page without its scope"}`);
    if (act && (await page.locator("#cal td.cd").count()) < 7) fail(`${what}: no season log calendar`);
    if (act && !(await page.locator("#patterns .tiles .tile").count())) fail(`${what}: no pattern tiles`);
    if (!photos && await page.locator("#app img, #gphotonote, #app a.shot").count()) fail(`${what}: an image or photo part on a key without photos`);
    if (act && !photos && !(await page.locator("#daycard .shot.nophoto").count())) fail(`${what}: the day's visits aren't listed without their photos`);
    if (act) {   // the heading over the day's photos: visits, not photos, and why, on a key without photos
      const cap = ((await page.locator("#daycard .daycap").textContent()) || "").trim(), title = ((await page.locator("#daycard .dayhead h3").textContent()) || "").trim();
      if (!photos && (/photo/i.test(title) || !cap.includes("Photos aren’t shared with this key."))) fail(`${what}: the day heading talks of photos (${title} / ${cap})`);
      if (photos && (cap.includes("aren’t shared") || !title.startsWith("Photos from ") || !/picked to start/i.test(cap))) fail(`${what}: the day heading (${title} / ${cap})`);
      if (!photos && !/^Visits on /.test(title) || !photos && !/Pick any day on the calendar to see its visits\./.test(cap)) fail(`${what}: the default day heading (${title} / ${cap})`);
    }
    if (photos) {
      const shots = page.locator("#daycard a.shot, #photos a.shot");
      if (!(await shots.count())) fail(`${what}: no thumbnails`);
      if (await page.locator("#app .frame.bad").count()) fail(`${what}: a thumbnail didn't load`);
      if (await page.locator("#app .frame.busy").count()) fail(`${what}: thumbnails still loading`);
      if (await page.locator("#app img[src^='web/api'], #app img[src*='/web/api/']").count()) fail(`${what}: a photo address in an <img> (it'd go without the key)`);
      const w = await page.locator("#daycard a.shot img, #photos a.shot img").first().evaluate((im) => im.naturalWidth).catch(() => 0);
      if (!w) fail(`${what}: the first thumbnail has no picture`);
      // F20: the short notice says it up front; More opens the full photo notice, word for word
      if (!/don’t pass these photos on/.test(await page.locator("#gnote").innerText())) fail(`${what}: the short notice doesn't say not to pass the photos on`);
      await page.click("#gmore");
      if (!(await page.locator("#gphotonote").isVisible()) || !(await page.locator("#gphotonote").textContent()).includes(PHOTOS_NOTICE)) fail(`${what}: More doesn't show the photos notice`);
      await page.click("#gmore");
      if (await page.locator("#gphotonote").isVisible()) fail(`${what}: Less doesn't fold the notice again`);
      // the full photo: the owner's viewer, spinner, then the picture; Esc closes it
      await shots.first().click();
      await page.locator("#lightbox:not([hidden])").waitFor();
      await page.waitForFunction(() => !document.getElementById("lightbox").classList.contains("busy"), null, { timeout: 15000 });
      if (await page.locator("#lightbox.bad").count()) fail(`${what}: the full photo didn't load`);
      const big = await page.locator("#lightbox .stage img").evaluate((im) => im.naturalWidth);
      if (!big) fail(`${what}: the full photo has no picture`);
      // a shared view's viewer: none of the owner's buttons (shared photos stay view-only: no Download either)
      if (await page.locator("#lbwrong, #lbday, #lbdown").count()) fail(`${what}: the owner's photo buttons are in the page`);
      // and focus stays in the viewer there too
      for (let i = 0; i < 6; i++) { await page.keyboard.press("Tab");
        if (!(await page.evaluate(() => document.getElementById("lightbox").contains(document.activeElement)))) { fail(`${what}: Tab walked out of the photo viewer`); break; } }
      await page.keyboard.press("Escape");
      if (await page.locator("#lightbox:visible").count()) fail(`${what}: Esc didn't close the photo`);
      // a photo id this key can't see (another property's camera): 403, no picture
      const hdr = { Authorization: "Bearer " + key };
      const mine = new Set((await (await ctx.request.get(base + "/web/api/season", { headers: hdr })).json()).cameras.map((c) => c.camera));
      const all = await (await ctx.request.get(base + "/api/v1/sightings?limit=10000", { headers: { "X-API-Token": token } })).json();
      const theirs = all.find((x) => x.photo_id && !mine.has(x.camera));
      if (!theirs) fail(`${what}: the demo has no photo on another property to try`);
      else for (const u of ["/web/api/photos/" + theirs.photo_id + "/thumb", "/web/api/photos/" + theirs.photo_id]) {
        const r = await ctx.request.get(base + u, { headers: hdr });
        if (r.status() !== 403 || (r.headers()["content-type"] || "").startsWith("image/")) fail(`${what}: another camera's photo answered ${r.status()}`);
      }
    }
    // F20: one short notice with the state-law reminder, always in view; nothing else stacked above the page
    const gn = await page.locator("#gnote").innerText().catch(() => "");
    if (!/Shared with you · read-only\./.test(gn) || !/Follow your state’s hunting and trail-camera laws/.test(gn)) fail(`${what}: the short notice says "${gn}"`);
    if ((await page.locator("#banners > .banner:visible").count()) !== 1) fail(`${what}: ${await page.locator("#banners > .banner:visible").count()} notices stacked above the page`);
    const text = await page.locator("#app").textContent();
    for (const t of ["check your state’s regulations", "not legal advice", "read-only", "Follow your state’s laws",
      "Weather data by Open-Meteo.com", "CC BY 4.0", "tip whatever it was worth to you", ...(act ? ["Some states restrict sharing recent game sightings or trail-camera data"] : []),
      ...(photos ? [PHOTOS_NOTICE, "hidden details"] : ["never photos"])])
      if (!text.includes(t)) fail(`${what}: "${t}" isn't shown`);
    for (const t of ["Settings →", "pull the cards", "People at the camera", "runs on your own server"])
      if (text.includes(t)) fail(`${what}: the owner's "${t}" is shown`);
    if (theme === "light") await check(page, "shared view, " + (photos ? "with photos" : act ? "with activity" : "forecast only"), "#app .card, #app .banner, #app .sbar, header.hero");
    if (process.env.LAYOUT_SHOTS) await page.screenshot({ path: `${process.env.LAYOUT_SHOTS}/${width}-guest-${theme}-${photos ? "photos" : act ? "activity" : "forecast"}.png`, fullPage: true, style: "nav.tabs{position:static !important}" });
    // a reload keeps the key (its own slot), and still calls nothing else
    await page.reload();
    await ready(page);
    if (photos) await scrollThrough(page);
    const ok = (p) => PAGE_PATHS(p) || ["/api/v1/whoami", "/web/api/season", "/api/v1/forecast"].includes(p) || (photos && (PHOTO_PATH.test(p) || p === "/api/v1/sightings"));   // a visit's photos, when one is opened
    const bad = [...new Set(seen.filter((p) => !ok(p)))];
    if (bad.length) fail(`${what}: the page asked for ${bad.join(", ")}`);
    if (seen.some((p) => (!photos && p.startsWith("/web/api/photos")) || p.startsWith("/web/api/admin") || p === "/api/v1/status")) fail(`${what}: a photo, status or admin route was called`);
    if (photos && !seen.some((p) => PHOTO_PATH.test(p))) fail(`${what}: no photo was asked for after the reload`);
    if (await page.evaluate(() => window.__iv)) fail(`${what}: a timer was started (the shared view loads once, it never polls)`);
    if (await ctx.cookies().then((cs) => cs.some((c) => c.name === "chf_token"))) fail(`${what}: the share key got the admin cookie`);
    await page.click("#gout");
    await page.locator("#login:not([hidden])").waitFor();
    await page.reload();
    await page.locator("#login:not([hidden])").waitFor().catch(() => fail(`${what}: Sign out didn't forget the key`));
    if (await page.locator(".gbadge").count()) fail(`${what}: the shared view is still there after Sign out`);
    await ctx.close();
  }
  // a key revoked while it's open: back to sign-in with the plain message
  const H = { "X-API-Token": token, "Content-Type": "application/json" };
  const made = await (await fetch(base + "/api/v1/share-keys", { method: "POST", headers: H,
    body: JSON.stringify({ label: "Revoked later", scopes: ["forecast"] }) })).json();
  const { ctx, page } = await open(360);
  await signIn(page, made.token);
  await ready(page);
  await fetch(base + "/api/v1/share-keys/" + made.key_id + "/revoke", { method: "POST", headers: H });
  await page.reload();
  await page.waitForFunction(() => (document.getElementById("loginerr").textContent || "").length > 0, null, { timeout: 15000 }).catch(() => {});
  const msg = (await page.locator("#loginerr").textContent()) || "";
  if (!(await page.locator("#login").isVisible()) || !msg.includes("This share key was revoked or no longer works")) fail(`a revoked key doesn't go back to sign-in with the message (${msg})`);
  if (await page.locator(".gbadge").count()) fail("a revoked key still shows the shared view");
  // a made-up share key: refused at sign-in, no shared view
  await page.fill("#token", "chs_madeUpKeyNotReal");
  await page.click("#loginform button[type=submit]");
  await page.waitForFunction(() => document.getElementById("loginerr").textContent.includes("doesn’t work"));
  if (await page.locator(".gbadge").count()) fail("a made-up share key opened the shared view");
  if (await page.locator("#toasts .toast").count()) fail("a toast on the sign-in page or in the shared view (the message goes under the field)");
  await fetch(base + "/api/v1/share-keys/" + made.key_id, { method: "DELETE", headers: H });   // the demo's keys stay as they were
  await ctx.close();
}


// Toasts (toast.js) after a Settings button, at 360 and 1280 px, light and dark: a save that works shows a green
// "Time zone saved" toast (role=status, in the polite live region); the server refusing it (a made-up zone the real
// server turns down), a made-up 500 and a made-up lost connection each show a red toast (role=alert) with the reason;
// they stack, close with ×, never make the page scroll sideways, and cover neither the sticky bars nor the button.
// Shots for looking at: TOAST_SHOTS=/some/folder.
async function toastChecks(browser, problems) {
  for (const [width, scheme] of [[360, "light"], [360, "dark"], [1280, "light"], [1280, "dark"]]) {
    const fail = (m) => problems.push(`${width} px ${scheme}, toasts: ${m}`);
    const ctx = await browser.newContext({ viewport: { width, height: 800 }, colorScheme: scheme, locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + CAL_VIEW);
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.goto(base + "/#settings/location");
    await page.locator("#setform select[name=tz]").waitFor();
    await page.waitForLoadState("networkidle");
    const before = await page.locator("#setform select[name=tz]").inputValue();
    // Location & time has no Save button: each change saves by itself. A picked zone is sent at once; again()
    // sends the zone that's in the box once more (the card sends a value again as long as it wasn't saved)
    const again = () => page.locator("#setform select[name=tz]").evaluate((x) => { x.scrollIntoView({ block: "center" }); x.dispatchEvent(new Event("change", { bubbles: true })); });
    if (await page.locator("#setform button[type=submit]").count()) fail("Location & time has a Save button: each change saves by itself");
    // Runs in the page: where the toasts are, against the sticky bars, the button and the window
    const look = () => page.evaluate(() => {
      const bad = [], hit = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
      const box = document.getElementById("toasts"), ts = [...box.querySelectorAll(".toast")].map((t) => t.getBoundingClientRect());
      if (box.getAttribute("aria-live") !== "polite") bad.push("the toasts aren't in a polite live region");
      const bars = [...document.querySelectorAll("nav.tabs, #setnav")].filter((n) => getComputedStyle(n).position === "sticky").map((n) => n.getBoundingClientRect());
      const btn = document.querySelector("#setform select[name=tz]"), br = btn && btn.getBoundingClientRect();
      for (const r of ts) {
        if (r.left < 0 || r.right > innerWidth || r.bottom > innerHeight || r.top < 0) bad.push(`a toast sticks out of the window (${Math.round(r.left)}..${Math.round(r.right)})`);
        if (bars.some((q) => hit(r, q))) bad.push("a toast covers a sticky bar");
        if (br && hit(r, br)) bad.push("a toast covers the box that was just changed");
      }
      if (document.documentElement.scrollWidth > innerWidth + 1) bad.push(`page scrolls sideways: ${document.documentElement.scrollWidth} px`);
      return bad;
    });
    const shot = async (name) => { if (process.env.TOAST_SHOTS) await page.screenshot({ path: `${process.env.TOAST_SHOTS}/toast-${name}-${width}-${scheme}.png` }); };
    // 1. it works: a green toast that names it, announced politely, gone after 6 s or so
    const other = before === "America/Chicago" ? "America/Denver" : "America/Chicago";
    await page.locator("#setform select[name=tz]").evaluate((x) => x.scrollIntoView({ block: "center" }));
    await page.selectOption("#setform select[name=tz]", other);
    const ok = page.locator("#toasts .toast.ok").last();
    await ok.waitFor({ timeout: 10000 }).catch(() => fail("no success toast after a change"));
    if ((await ok.count()) && !(await ok.textContent()).includes("Time zone saved")) fail(`the success toast says "${await ok.textContent()}"`);
    if ((await ok.count()) && (await ok.getAttribute("role")) !== "status") fail("the success toast isn't role=status");
    await page.waitForLoadState("networkidle");
    for (const p of await look()) fail("success: " + p);
    await shot("success");
    // long enough to read: still there after 4.5 s, and waits while the pointer is on it or it has the keyboard
    // focus (timed once, at the first size: real seconds)
    await page.waitForTimeout(4500);
    if (!(await ok.isVisible())) fail("the success toast went away within 4.5 s");
    if (width === 360 && scheme === "light") {
      await ok.hover();
      await page.waitForTimeout(3000);               // 7.5 s after it came, past its 6 s
      if (!(await ok.isVisible())) fail("the success toast went away while the pointer was on it");
      await page.mouse.move(1, 1);
      await ok.locator(".toastx").focus();
      await page.waitForTimeout(6500);
      if (!(await ok.isVisible())) fail("the success toast went away while it had the keyboard focus");
      await page.locator("#setform select[name=tz]").focus();
    }
    await page.waitForFunction(() => !document.querySelector("#toasts .toast.ok"), null, { timeout: 9000 }).catch(() => fail("the success toast doesn't go away by itself"));
    // how long one stays, by its length: 6 s at least, about 1 s per 15 characters, 12 s at most
    const ms = await page.evaluate(() => [10, 150, 400].map((n) => window.chfToast.okMs("x".repeat(n))));
    if (ms.join() !== "6000,10000,12000") fail(`success toasts stay ${ms.join(", ")} ms for 10, 150 and 400 characters, not 6000, 10000, 12000`);
    // 2. the server turns it down: its own reason, in red, as an alert
    await page.locator("#setform select[name=tz]").evaluate((s) => { const o = document.createElement("option"); o.value = o.textContent = "Not/A_Real_Zone"; s.appendChild(o); s.value = o.value; });
    await again();
    const bad = page.locator("#toasts .toast.err").last();
    await bad.waitFor({ timeout: 10000 }).catch(() => fail("no error toast when the server turns a save down"));
    const said = (await bad.count()) ? await bad.textContent() : "";
    if (!/zone/i.test(said)) fail(`the error toast doesn't give the server's reason ("${said}")`);
    if ((await bad.count()) && (await bad.getAttribute("role")) !== "alert") fail("the error toast isn't role=alert");
    if (await page.locator("#setform select[name=tz]").isDisabled()) fail("the box stays off after a failed save");
    // 3. a made-up server failure with no message of its own, and a made-up lost connection
    await page.route("**/web/api/admin/settings", (r) => (r.request().method() === "PUT" ? r.fulfill({ status: 500, body: "oops" }) : r.continue()));
    await again();
    await page.locator("#toasts .toast.err:has-text('Couldn’t save: the server had a problem (error 500)')").waitFor({ timeout: 10000 }).catch(() => fail("no \"Couldn’t save\" toast for a 500"));
    await page.unroute("**/web/api/admin/settings");
    await page.route("**/web/api/admin/settings", (r) => (r.request().method() === "PUT" ? r.abort() : r.continue()));
    await again();
    await page.locator("#toasts .toast.err:has-text('Couldn’t reach the server')").waitFor({ timeout: 10000 }).catch(() => fail("no \"Couldn’t reach the server\" toast when the connection is lost"));
    await page.unroute("**/web/api/admin/settings");
    // they stack, each with a close button, and stay put for a while
    const n = await page.locator("#toasts .toast.err").count();
    if (n < 3) fail(`${n} error toasts stacked, not 3`);
    await page.waitForTimeout(3500);
    if ((await page.locator("#toasts .toast.err").count()) < n) fail("an error toast went away within 3.5 s");
    for (const p of await look()) fail("errors: " + p);
    await shot("error");
    await page.locator("#toasts .toast.err .toastx").first().click();
    if ((await page.locator("#toasts .toast.err").count()) !== n - 1) fail("× doesn't close a toast");
    // and the zone back as it was (the made-up one was refused, so this is a change)
    await page.locator("#toasts .toast .toastx").evaluateAll((xs) => xs.forEach((x) => x.click()));
    await page.reload();
    await page.locator("#setform select[name=tz]").waitFor();
    await page.selectOption("#setform select[name=tz]", before);
    await page.locator("#toasts .toast.ok").waitFor({ timeout: 10000 }).catch(() => fail("couldn't put the time zone back"));
    await ctx.close();
  }
}

// The scenic header banner (.hero), admin and shared view, light and dark, phone to wide desktop: the title is shown,
// nothing in the banner touches the Theme button, its words sit on plain sky above the hills with enough contrast,
// and the page doesn't scroll sideways.
const HERO_WIDTHS = [360, 768, 1024, 1280, 1600];
function heroInPage() {
  const bad = [], hero = document.querySelector("#app:not([hidden]) .hero");
  if (!hero) return ["no header banner"];
  const r = (el) => el.getBoundingClientRect(), hb = r(hero), th = r(document.getElementById("theme"));
  const hit = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
  if (document.documentElement.scrollWidth > innerWidth + 1) bad.push("the page scrolls sideways (" + document.documentElement.scrollWidth + " px)");
  const h1 = hero.querySelector("h1");
  if (!h1 || h1.textContent.trim() !== "CheapHunter Forecast" || !h1.offsetParent || r(h1).width < 50) bad.push("no visible CheapHunter Forecast title");
  if (!hit(th, hb) || th.right > hb.right || th.top < hb.top) bad.push("the Theme button isn't on the banner");
  if (hero.querySelector("#selbox, #selpick")) bad.push("the camera picker is on the banner, not in the tab bar");
  // the small meta line: only the photos' dates and the forecast's age, never camera names, and all of it inside the banner
  const meta = document.getElementById("subtitle"), cams = [...document.querySelectorAll("#selpick option")].filter((o) => o.value.startsWith("c:"))
    .map((o) => o.textContent.split(" · ")[0].trim()).filter(Boolean);
  if (!meta || !/^photos |forecast built/.test(meta.textContent)) bad.push("the meta line doesn't show the photos' dates or the forecast's age");
  else {
    for (const c of cams) if (meta.textContent.includes(c)) bad.push(`the meta line names the camera ${c}`);
    if (meta.scrollWidth > meta.clientWidth + 1) bad.push(`the meta line overflows (${meta.scrollWidth} px in ${meta.clientWidth})`);
    for (const s of meta.children) { const q = r(s); if (q.right > hb.right - 1 || q.right > r(meta).right + 1) bad.push(`the meta line's "${s.textContent.slice(0, 30)}" runs past the banner`); }
  }
  const art = r(hero.querySelector(".hero-art"));
  if (!hero.querySelector(".hero-art[aria-hidden=true] use")) bad.push("the art isn't a hidden decoration");
  const items = [...hero.querySelectorAll("h1, .hero-view, .sub span, .gbadge, #gout")].filter((e) => e.offsetParent && r(e).width);
  for (const e of items) {
    // block-level lines are as wide as the banner: measure their words (a Range), not the box
    const tb = () => { const g = document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect(); };
    const b = e.matches("h1, .hero-view") ? tb() : r(e), name = e.id || e.className || e.tagName;
    if (hit(b, th)) bad.push(name + " is under the Theme button");
    if (b.left < hb.left || b.right > hb.right + 1 || b.top < hb.top) bad.push(name + " sticks out of the banner");
    if (b.bottom > art.top + art.height * .45) bad.push(name + " runs down onto the hills");
  }
  // contrast of the words against every stop of the sky
  const cs = getComputedStyle(hero), lum = (c) => { const m = c.match(/\d+(\.\d+)?/g).slice(0, 3).map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; });
    return .2126 * m[0] + .7152 * m[1] + .0722 * m[2]; };
  const rgb = (v) => { const d = document.createElement("i"); d.style.color = v; document.body.appendChild(d); const c = getComputedStyle(d).color; d.remove(); return c; };
  for (const sky of ["--sky1", "--sky2", "--sky3"]) for (const e of [h1, hero.querySelector(".sub")]) {
    if (!e) continue;
    const a = lum(getComputedStyle(e).color), b = lum(rgb(cs.getPropertyValue(sky).trim()));
    const ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    if (ratio < 4.5) bad.push(`${e.tagName.toLowerCase()} on ${sky}: contrast ${ratio.toFixed(1)} < 4.5`);
  }
  return bad;
}
async function heroChecks(browser, problems) {
  for (const width of HERO_WIDTHS) for (const theme of ["light", "dark"]) for (const who of ["admin", "shared view"]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + CAL_VIEW);
    await page.evaluate((t) => localStorage.setItem("chf-theme", t), theme);
    await page.reload();
    await page.fill("#token", who === "admin" ? token : process.env.GUEST_KEY);
    await page.click("#loginform button[type=submit]");
    if (who === "admin") await page.locator("#selbox:not([hidden]) #selpick").waitFor({ timeout: 15000 });
    else await page.locator("#app:not([hidden]) .gbadge").waitFor({ timeout: 15000 });
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(150);
    for (const p of await page.evaluate(heroInPage)) problems.push(`${width} px, ${theme}, ${who} header: ${p}`);
    if (process.env.LAYOUT_SHOTS) await page.locator(".hero:visible").screenshot({ path: `${process.env.LAYOUT_SHOTS}/${width}-hero-${theme}-${who.replace(" ", "_")}.png` });
    await ctx.close();
  }
}
// The camera picker (app.js renderSelPicker) sits in the sticky tab bar, admin and shared view, at a phone's, a
// tablet's and a desktop width: inside nav.tabs, still on screen and on top after scrolling down, clear of every tab,
// and no sideways scroll. The bar has no cold/hot key of its own (each chart has its own). Not on Settings or Teach. The custom chooser opened from far down
// the page comes into view and still works, the choice is kept over a reload, and the headline follows it.
function navPickerInPage() {
  const bad = [], nav = document.querySelector("nav.tabs"), box = document.getElementById("selbox"), sel = document.getElementById("selpick");
  if (!nav || !box || !sel) return ["no camera picker"];
  if (!nav.contains(box)) return ["the camera picker isn't in the tab bar"];
  if (document.querySelector(".navkey")) bad.push("the old cold/hot key is back in the tab bar");
  if (getComputedStyle(nav).position !== "sticky") bad.push("the tab bar isn't sticky");
  const n = nav.getBoundingClientRect(), b = sel.getBoundingClientRect();
  if (!b.width || b.width < 120) bad.push(`the picker is ${Math.round(b.width)} px wide`);
  if (b.top < n.top - 1 || b.bottom > n.bottom + 1 || b.left < n.left - 1 || b.right > n.right + 1) bad.push("the picker sticks out of the tab bar");
  if (b.top < 0 || b.bottom > innerHeight) bad.push(`the picker is off screen (top ${Math.round(b.top)})`);
  const top = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
  if (!top || !box.contains(top)) bad.push(`the picker is covered by ${top ? top.tagName.toLowerCase() + "." + top.className : "nothing"}`);
  const hit = (a, c) => a.left < c.right - 1 && c.left < a.right - 1 && a.top < c.bottom - 1 && c.top < a.bottom - 1;
  const bb = box.getBoundingClientRect();
  for (const el of nav.querySelectorAll("a")) {
    const r = el.getBoundingClientRect();
    if (r.width && hit(r, bb)) bad.push(`the picker overlaps ${el.textContent.trim().slice(0, 20) || el.className}`);
  }
  if (document.documentElement.scrollWidth > innerWidth + 1) bad.push(`the page scrolls sideways (${document.documentElement.scrollWidth} px)`);
  // F6: labeled "Cameras:" (bigger than the tab links), at every width; the only camera picker on the page
  const word = box.querySelector(".selword");
  if (!word || word.textContent.trim() !== "Cameras:" || !word.getClientRects().length) bad.push("no visible \"Cameras:\" label");
  else if (parseFloat(getComputedStyle(word).fontSize) <= parseFloat(getComputedStyle(nav.querySelector("a")).fontSize)) bad.push("\"Cameras:\" isn't bigger than the tabs");
  if ([...document.querySelectorAll("#view-report select")].some((s) => /^(All cameras|All properties)$/.test((s.options[0] || {}).text || ""))) bad.push("a second camera picker in the page");
  return bad;
}
async function navPickerChecks(browser, problems) {
  for (const width of [360, 768, 1280]) for (const theme of ["light", "dark"]) for (const who of ["admin", "shared view"]) {
    const fail = (m) => problems.push(`${width} px, ${theme}, ${who}, camera picker: ${m}`);
    const ctx = await browser.newContext({ viewport: { width, height: 800 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + CAL_VIEW);
    await page.evaluate((t) => localStorage.setItem("chf-theme", t), theme);
    await page.reload();
    await page.fill("#token", who === "admin" ? token : process.env.GUEST_KEY);
    await page.click("#loginform button[type=submit]");
    await page.locator("#selbox:not([hidden]) #selpick").waitFor({ timeout: 15000 });
    await page.waitForLoadState("networkidle");
    for (const p of await page.evaluate(navPickerInPage)) fail("at the top: " + p);
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight / 2));
    await page.waitForTimeout(150);
    if ((await page.evaluate(() => scrollY)) < 300) fail("the page didn't scroll");
    for (const p of await page.evaluate(navPickerInPage)) fail("scrolled down: " + p);
    if (width !== 768 || theme !== "light") { await ctx.close(); continue; }
    // the keyboard reaches it, and a camera picked is shown, kept over a reload, and named in the headline
    await page.focus("#selpick");
    if (!(await page.evaluate(() => document.activeElement && document.activeElement.id === "selpick"))) fail("the picker can't take focus");
    const opts = await page.locator("#selpick option").evaluateAll((os) => os.map((o) => [o.value, o.textContent.trim()]));
    const cam = opts.find(([v]) => v.startsWith("c:"));
    await page.selectOption("#selpick", cam[0]);
    await page.waitForFunction((v) => { const s = document.getElementById("selpick"); return s && s.value === v; }, cam[0], { timeout: 10000 }).catch(() => fail("picking a camera didn't stick"));
    await page.waitForLoadState("networkidle");
    await page.waitForFunction((n) => document.getElementById("title").textContent.includes(n), cam[1].split(" · ")[0], { timeout: 10000 })
      .catch(async () => fail(`the headline reads "${await page.locator("#title").textContent()}", not ${cam[1]}`));
    // F6: the week grid follows the picker: one camera picked, a plain heading naming it, no property tabs
    if (opts.some(([v]) => v.startsWith("p:")) && await page.locator("#weekgrid table.wk").count()) {
      const wt = await page.evaluate(() => { const t = document.getElementById("weektabs"); return { tabs: t.querySelectorAll("button").length, head: (t.querySelector(".wkhead") || {}).textContent || "" }; });
      if (wt.tabs) fail(`one camera picked, the week grid still has ${wt.tabs} property tabs`);
      if (!wt.head.includes(cam[1].split(" · ")[0].trim())) fail(`one camera picked, the week grid's heading reads "${wt.head}"`);
    }
    await page.reload();
    await page.locator("#selbox:not([hidden]) #selpick").waitFor({ timeout: 15000 });
    if ((await page.inputValue("#selpick")) !== cam[0]) fail("the choice wasn't kept over a reload");
    // the custom chooser, opened from far down the page: brought into view, and Show applies it
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight / 2));
    await page.waitForTimeout(150);
    await page.selectOption("#selpick", "custom");
    await page.locator("#selcustom:not([hidden]) #selapply").waitFor();
    await page.waitForTimeout(200);
    const seen = await page.locator("#selcustom").evaluate((c) => { const r = c.getBoundingClientRect(), n = document.querySelector("nav.tabs").getBoundingClientRect();
      return r.top >= n.bottom - 2 && r.top < innerHeight; });
    if (!seen) fail("the custom chooser opened off screen or under the tab bar");
    const boxes = page.locator("#selcustom [data-c]");
    for (let i = 0; i < await boxes.count(); i++) await boxes.nth(i).setChecked(i < 2);
    await page.click("#selapply");
    await page.waitForFunction(() => { const s = document.getElementById("selpick"); return s && s.value !== "all" && s.value !== "custom" || /Custom: /.test(s.selectedOptions[0].textContent); },
      null, { timeout: 10000 }).catch(() => fail("the custom choice didn't show"));
    await page.waitForLoadState("networkidle");
    const t = (await page.locator("#title").textContent()).trim();
    if (/All (cameras|properties)$/.test(t) || !t) fail(`the headline after a custom choice reads "${t}"`);
    await page.selectOption("#selpick", "all");
    await page.waitForLoadState("networkidle");
    // Settings and Teach aren't per camera: no picker there
    if (who === "admin") for (const h of ["#settings", "#teach"]) {
      await page.goto(base + "/" + h);
      await page.waitForTimeout(300);
      if (await page.locator("#selpick").isVisible()) fail(`the picker shows on ${h}`);
    }
    await ctx.close();
  }
}
// Upload photos (upload.js): the card in Settings → Photos and the Photos tab's dialog, at a phone's and a wide
// width. First as the demo server really answers (its photo source is a folder it can only read: the plain reason,
// no picker), then made up in the page as storage it can write to: photos picked, the write warning, photos being
// sent (slowly) and the summary. Nothing is sent to the server: every upload route is answered in the page.
// UPLOAD_SHOTS=dir also saves pictures of each state there.
async function uploadChecks(browser, problems, check) {
  for (const width of [360, 1280]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage(), fail = (m) => problems.push(`${width} px, upload: ${m}`);
    const shot = async (name, loc) => { if (process.env.UPLOAD_SHOTS) await loc.screenshot({ path: `${process.env.UPLOAD_SHOTS}/${width}-${name}.png` }); };
    const upCard = page.locator("#upcard").locator("xpath=..");
    await page.goto(base + CAL_VIEW);
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.goto(base + "/#settings/photos");
    await page.locator("#upcard .upfix, #upcard .updrop").first().waitFor();
    if (!(await page.locator("#upcard .upfix").count())) fail("the demo's read-only photo folder didn't say plainly that uploads need the server's own place");
    if (!(await page.locator("#upcard #uplib").count())) fail("no Keep uploads on this server button for a read-only photo folder");
    if (await page.locator("#upcard #upnotnow").count()) fail("a Not now in the Settings card, with nothing to close");
    if (await page.locator("#upcard input[type=file]").count()) fail("a file picker for a storage that can't be written");
    await check(page, "upload: read-only storage", "#setgrid .scard");
    await upCard.scrollIntoViewIfNeeded();
    await shot("settings-read-only", upCard);
    // the Photos tab's dialog, read-only: Not now and Esc close it; Keep uploads on this server answered in the page
    // (the demo keeps reading its folder): first it fails (the reason and Try again), then it works (the picker)
    for (const dark of [false, true]) {
      await page.emulateMedia({ colorScheme: dark ? "dark" : "light" });
      await page.goto(base + "/#photos");
      await page.locator("#upopen").waitFor();
      await page.click("#upopen");
      await page.locator("dialog.updlg .upfix").waitFor();
      await check(page, `upload: read-only dialog${dark ? " (dark)" : ""}`, "dialog.updlg");
      await shot(`photos-tab-read-only${dark ? "-dark" : ""}`, page.locator("dialog.updlg"));
      await page.click("dialog.updlg #upnotnow");
      await page.locator("dialog.updlg").waitFor({ state: "detached", timeout: 3000 }).catch(() => fail("Not now didn’t close the dialog"));
    }
    await page.emulateMedia({ colorScheme: "light" });
    await page.click("#upopen");
    await page.locator("dialog.updlg .upfix").waitFor();
    await page.keyboard.press("Escape");
    await page.locator("dialog.updlg").waitFor({ state: "detached", timeout: 3000 }).catch(() => fail("Esc didn’t close the read-only dialog"));
    await page.route("**/web/api/admin/storage/use-library", (r) => r.fulfill({ status: 500, contentType: "application/json",
      body: JSON.stringify({ detail: "The server couldn't make its own photo folder (permission denied), so nothing was changed. Check that the server's storage (its USB drive, or its own disk) has free space and can be written, then try again." }) }));
    await page.click("#upopen");
    await page.locator("dialog.updlg #uplib").click();
    await page.locator("dialog.updlg .upprob[role=alert]").waitFor();
    if ((await page.locator("dialog.updlg #uplib").textContent()) !== "Try again") fail("no Try again after Keep uploads on this server failed");
    if (!(await page.locator("dialog.updlg #upnotnow").count())) fail("no Not now after Keep uploads on this server failed");
    await check(page, "upload: keep uploads here failed", "dialog.updlg");
    await shot("photos-tab-read-only-failed", page.locator("dialog.updlg"));
    await page.unroute("**/web/api/admin/storage/use-library");
    let kept = false;
    await page.route("**/web/api/admin/storage/use-library", (r) => { kept = true; r.fulfill({ contentType: "application/json", body: "{}" }); });
    await page.route("**/api/v1/admin/uploads", async (r) => {
      const res = await r.fetch(), j = await res.json();
      if (kept) j.target = { ok: true, kind: "library", key: "library", where: "the photo library on this server's own disk", problem: null, becomes_source: false, connection: null, source_connection: null, fix: null };
      r.fulfill({ response: res, json: j });
    });
    const chooser = page.waitForEvent("filechooser", { timeout: 5000 }).catch(() => null);
    await page.locator("dialog.updlg #uplib").click();
    await page.locator("dialog.updlg .updrop").waitFor();
    if (!(await chooser)) fail("Keep uploads on this server didn’t open the file picker");
    await page.click('dialog.updlg button[value="close"]');
    await page.unroute("**/web/api/admin/storage/use-library");
    await page.unroute("**/api/v1/admin/uploads");
    await page.goto(base + "/#settings/photos");
    await page.locator("#upcard .upfix").waitFor();
    // made up: connected storage the server can write to, two connections to save with, long names everywhere
    let sent = 0;
    await page.route("**/api/v1/admin/uploads", async (r) => {
      if (r.request().method() === "POST") return r.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ id: "upl_madeup", source: "upload", state: "copying",
        camera: "North feeder", files_total: 3, files_done: 0, files_skipped: 0, files_failed: 0, bytes_total: 3000, bytes_done: 0 }) });
      const res = await r.fetch(), j = await res.json();
      j.target = { ok: true, kind: "remote", key: "rclone:nas:Trailcams", where: "Your own server (SFTP) · nas.example.lan · folder " + LONG.slice(0, 60), problem: null,
        becomes_source: false, connection: "nas", source_connection: "nas" };
      j.connections = [{ name: "nas", label: "Your own server (SFTP)", detail: "nas.example.lan" }, { name: "nas2", label: "Your own server (SMB)", detail: LONG.slice(0, 50) }];
      j.cameras = [{ camera: "North feeder", name: "North feeder", default: true }, { camera: "creek", name: LONG.slice(0, 70) }];
      j.accepted = false; j.reminder = j.reminder || "";
      r.fulfill({ response: res, json: j });
    });
    await page.route("**/api/v1/admin/uploads/upl_madeup/files*", async (r) => {
      const n = sent++;
      await new Promise((res) => setTimeout(res, 1500));
      r.fulfill({ contentType: "application/json", body: JSON.stringify({ name: "x", result: ["added", "already", "not_photo"][n % 3], saved_as: "x.jpg", message: "" }) });
    });
    await page.route("**/api/v1/admin/uploads/upl_madeup/finish", (r) => r.fulfill({ contentType: "application/json", body: JSON.stringify({ id: "upl_madeup", state: "done", files_done: 1 }) }));
    await page.reload();
    await page.locator("#upcard .updrop").waitFor();
    if (!(await page.locator("#upcard #upconn").count())) fail("no Save with choice with two connections");
    await check(page, "upload: ready", "#setgrid .scard");
    const jpg = (name) => ({ name, mimeType: "image/jpeg", buffer: Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0, 0, 0, 0]) });
    await page.setInputFiles("#upfiles", [jpg("IMG_0001.JPG"), jpg("IMG_" + LONG.slice(0, 80) + ".JPG"), jpg("IMG_0003.JPG"),
      { name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("made up") }]);
    await page.locator("#upgo").waitFor();
    if (!/3 photos/.test(await page.locator("#uppick").textContent())) fail("the picked photos weren't counted");
    if (!/isn’t a photo/.test(await page.locator("#uppick").textContent())) fail("the text file wasn't left out as not a photo");
    await check(page, "upload: picked", "#setgrid .scard");
    await upCard.scrollIntoViewIfNeeded();
    await shot("settings-picked", upCard);
    await page.click("#upgo");
    const dlg = page.locator("dialog.photowarn[open]");
    await dlg.waitFor();
    for (const must of ["write", "backup", "NO WARRANTY", "responsible"]) if (!(await dlg.textContent()).includes(must)) fail(`the write warning doesn't say "${must}"`);
    if (!(await dlg.locator('button[value="on"]').isDisabled())) fail("Upload works before the warning is checked");
    await check(page, "upload: the write warning", "dialog.photowarn");
    await shot("warning", dlg);
    await dlg.locator("[name=accept]").check();
    await dlg.locator('button[value="on"]').click();
    await page.locator("#uprun .upfiles li").first().waitFor();
    await check(page, "upload: sending", "#setgrid .scard");
    await shot("settings-sending", upCard);
    await page.locator("#uprun .upsum").waitFor({ timeout: 15000 });
    const sum = await page.locator("#uprun .upsum").textContent();
    if (!/1 added, 1 already there, 2 not photos/.test(sum)) fail(`the summary reads "${sum.trim().slice(0, 80)}"`);
    await check(page, "upload: done", "#setgrid .scard");
    await shot("settings-done", upCard);
    // the Photos tab: the same uploader in a dialog
    await page.goto(base + "/#photos");
    await page.locator("#upopen").waitFor();
    await page.locator("#upopen").scrollIntoViewIfNeeded();
    await shot("photos-tab-button", page.locator("#photos .sechead"));
    await page.click("#upopen");
    await page.locator("dialog.updlg .updrop").waitFor();
    await check(page, "upload: Photos tab dialog", "dialog.updlg");
    await shot("photos-tab-dialog", page.locator("dialog.updlg"));
    await page.click('dialog.updlg button[value="close"]');
    await page.locator("dialog.updlg").waitFor({ state: "detached", timeout: 3000 }).catch(() => fail("the dialog didn’t close"));
    await ctx.close();
  }
}


// A save in Settings keeps the owner's place (keep.js and the in-place redraws in app.js), at 360 and 1280 px,
// light and dark: the card stays where it was on screen at every frame while the save and the redraw run, open
// folds stay open, focus is on the button that was pressed, and what was typed but not saved in another card stays.
// The same for a property added and deleted, and a share key made, revoked and deleted.
async function keepPlaceChecks(browser, problems) {
  for (const [width, scheme] of [[360, "light"], [360, "dark"], [1280, "light"], [1280, "dark"]]) {
    const fail = (m) => problems.push(`${width} px ${scheme}, keep place: ${m}`);
    const ctx = await browser.newContext({ viewport: { width, height: 800 }, colorScheme: scheme, locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    page.on("dialog", (d) => d.accept());
    await page.goto(base + CAL_VIEW);
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.goto(base + "/#settings");
    await page.locator("#config form").waitFor();
    await page.locator("#config-det form").waitFor({ state: "attached" });
    await page.locator("#share #sknew").waitFor();
    await page.locator("#props #addprop").waitFor();
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(500);
    // the folds the owner opened: the Advanced section and its Expert settings
    const unfold = () => page.evaluate(() => { document.getElementById("set-advanced").open = true; document.querySelector("#config-det details.expert").open = true; document.getElementById("pairaddr").open = true; });
    await unfold();
    // Runs in the page: the card of what's pressed, kept at the middle of the window, then watched every frame.
    // The watch starts once what's pressed stands still: the same box in two animation frames running, as
    // Playwright's click wants it. Otherwise a click that finds it still moving (a pixel, as the page settles after
    // the scroll) retries with Playwright's own scrolls, to the bottom of the window first, and that was counted as
    // the card moving (the flaky "Cameras Save: the card moved 384 px": a leftover toast at the bottom then covered
    // the button, and the next retry scrolled it back to the middle).
    const watch = (sel) => page.evaluate(async (sel) => {
      const el = document.querySelector(sel), card = el.closest(".scard");
      el.scrollIntoView({ block: "center" });
      const frame = () => new Promise((r) => requestAnimationFrame(r)), box = () => { const r = el.getBoundingClientRect(); return [r.top, r.left, r.width, r.height].join(); };
      let still = 0;
      for (let last = box(), k = 0; still < 2 && k < 120; k++) { await frame(); const b = box(); still = b === last ? still + 1 : 0; last = b; }
      if (still < 2) throw new Error(`keep place: ${sel} never stood still after scrolling to it`);
      const title = card.querySelector("h3").textContent, at = () => { const c = [...document.querySelectorAll("#setgrid .scard")].find((x) => x.querySelector("h3") && x.querySelector("h3").textContent === title); return c ? c.getBoundingClientRect().top : NaN; };
      const t0 = performance.now(), w = window.__keep = { top: at(), worst: 0, on: true, log: [] };
      addEventListener("scroll", () => w.on && w.log.push(["scroll", Math.round(performance.now() - t0), Math.round(scrollY)]), { passive: true });
      new MutationObserver((ms) => w.on && w.log.push(["mut", Math.round(performance.now() - t0), ms.map((m) => (m.target.id || m.target.className || m.target.tagName) + "+" + m.addedNodes.length + "-" + m.removedNodes.length).slice(0, 5).join(","), Math.round(at()), Math.round(scrollY)])).observe(document.body, { childList: true, subtree: true });
      const tick = () => { if (!w.on) return; const d = Math.abs(at() - w.top); w.log.push(["f", Math.round(performance.now() - t0), Math.round(at()), Math.round(scrollY), document.activeElement && (document.activeElement.id || document.activeElement.tagName)]); if (!(d <= w.worst)) w.worst = d; requestAnimationFrame(tick); };
      requestAnimationFrame(tick);
    }, sel);
    // moves: false where the page brings what it focuses on screen (a row that shrank above the window)
    const done = async (what, moves) => {
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(700);
      const w = await page.evaluate(() => { window.__keep.on = false; return window.__keep; });
      if (!moves && !(w.worst <= 3)) console.error("KEEPLOG", what, JSON.stringify(w.log.filter((x, i, l) => x[0] !== "f" || i === 0 || l[i - 1][2] !== x[2] || l[i - 1][3] !== x[3]).slice(0, 120)));
      if (!moves && !(w.worst <= 3)) fail(`${what}: the card moved ${Number.isNaN(w.worst) ? "away" : Math.round(w.worst) + " px"} on screen`);
    };
    const changed = (r) => r.request().method() !== "GET" && r.url().startsWith(base);
    // a save: change one field, press Save, check, then put it back the same way. Location & time saves each
    // change by itself (no Save button): the change is the save, and the focus stays in the box that was changed
    const save = async (what, form, field, value) => {
      const auto = form === "#setform";
      const btn = auto ? `${form} [name=${field}]` : `${form} button[type=submit]`;
      const old = await page.locator(`${form} [name=${field}]`).first().inputValue();
      for (const v of [value, old]) {
        // typed in another card and not saved: still there afterward
        const other = form === "form.camform" ? "#setform-det [name=visit_gap_minutes]" : "form.camform [name=note]";
        await page.locator(other).first().fill("7" + width);
        const f = page.locator(`${form} [name=${field}]`).first();
        if (auto) {
          await watch(btn);
          await f.focus();
          await Promise.all([page.waitForResponse(changed, { timeout: 10000 }), f.selectOption(v)]).catch(() => fail(`${what} (${v}): nothing was sent`));
        } else {
          if ((await f.evaluate((x) => x.tagName)) === "SELECT") await f.selectOption(v); else await f.fill(v);
          await watch(btn);
          await Promise.all([page.waitForResponse(changed, { timeout: 10000 }), page.locator(btn).first().click()]).catch(async () => fail(`${what} Save (${v}): nothing was sent: ${await page.locator(form + " .msg").first().textContent()}`));
        }
        await done(what + " Save");
        if (!(await page.evaluate((b) => document.activeElement === document.querySelector(b), btn))) fail(`${what} Save: focus isn't on ${auto ? "the box that was changed" : "the Save button"} (${await page.evaluate(() => document.activeElement && document.activeElement.outerHTML.slice(0, 60))})`);
        if (!(await page.evaluate(() => document.getElementById("set-advanced").open && document.querySelector("#config-det details.expert").open))) { fail(`${what} Save: a fold the owner opened closed`); await unfold(); }
        if ((await page.locator(other).first().inputValue()) !== "7" + width) fail(`${what} Save: an unsaved value in another card was wiped`);
        await page.locator(other).first().evaluate((x) => { x.value = x.defaultValue; });
      }
    };
    await save("Location & time", "#setform", "camera_clock", "always_std");
    await save("Connect your phone", "#setform-addr", "public_url", `https://forecast-${width}-${scheme}.example.com`);
    await save("Advanced", "#setform-det", "poll_minutes", "17");
    await save("Cameras", "form.camform", "name", "Keep place check");
    // a property added (it opens, with the focus on its Close), then deleted
    await page.click("#addprop");
    await page.fill("#newprop [name=name]", "Keep place lease");
    await page.fill("#newprop [name=lat]", "33.30");      // every property needs its location (the demo spot)
    await page.fill("#newprop [name=lon]", "-108.45");
    await watch("#newprop button[type=submit]");
    await Promise.all([page.waitForResponse(changed), page.click("#newprop button[type=submit]")]);
    await page.locator('#props form.propform input[name=name][value="Keep place lease"]').waitFor().catch(() => fail("the new property isn't listed"));
    await done("Properties Add", true);     // the new property opens where it sorts: the page brings its Close on screen
    if (!(await page.evaluate(() => { const a = document.activeElement; return !!a && a.matches(".proprow.open [data-propedit]") && a.closest(".proprow").querySelector("input[name=name]").value === "Keep place lease"; })))
      fail("Properties Add: the new property isn't open with the focus on its Close");
    else if (!(await page.evaluate(() => { const r = document.activeElement.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }))) fail("Properties Add: the new property's Close isn't on screen");
    const del = page.locator('#props form.propform:has(input[name=name][value="Keep place lease"]) [data-delprop]');
    await watch('#props form.propform:has(input[name=name][value="Keep place lease"]) [data-delprop]');
    await Promise.all([page.waitForResponse(changed), del.click()]);
    await page.locator('#props input[name=name][value="Keep place lease"]').waitFor({ state: "detached" }).catch(() => fail("the property wasn't deleted"));
    await done("Properties Delete", true);  // the open property folds away: the page brings + Add a property on screen
    if (!(await page.evaluate(() => document.activeElement === document.getElementById("addprop")))) fail("Properties Delete: focus isn't on + Add a property");
    else if (!(await page.evaluate(() => { const r = document.activeElement.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }))) fail("Properties Delete: + Add a property isn't on screen");
    // a share key made, revoked and deleted
    await page.click("#sknew");
    await page.fill("#skname", "Keep place check");
    await watch("#newshare button[type=submit]");
    await Promise.all([page.waitForResponse(changed), page.click("#newshare button[type=submit]")]);
    await page.locator("#share .skmade").waitFor();
    await done("Share Create key");
    if (!(await page.evaluate(() => { const r = document.querySelector("#share .skmade").getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight && document.activeElement.classList.contains("skmade"); })))
      fail("Share Create key: the new key's heading isn't on screen with the focus on it");
    const row = page.locator("#share .skrow:has(.skmade)"), kid = await row.getAttribute("data-id");
    await watch(`#share .skrow[data-id="${kid}"] [data-revoke]`);
    await Promise.all([page.waitForResponse(changed), row.locator("[data-revoke]").click()]);
    await page.locator(`#share .skrow.revoked[data-id="${kid}"]`).waitFor();
    await done("Share Revoke", true);
    // the revoked row shrinks: its heading has the focus, on screen, not under the sticky bars
    const onScreen = (sel) => page.evaluate((sel) => { const el = document.querySelector(sel), r = el.getBoundingClientRect();
      const bars = [...document.querySelectorAll("nav.tabs, #setnav")].filter((b) => getComputedStyle(b).position === "sticky" && b.getBoundingClientRect().width > innerWidth / 2).reduce((y, b) => Math.max(y, b.getBoundingClientRect().bottom), 0);
      return document.activeElement === el && r.top >= bars - 1 && r.bottom <= innerHeight + 1 ? "" : `focus ${document.activeElement.tagName}#${document.activeElement.id}, ${Math.round(r.top)}..${Math.round(r.bottom)}, bars end ${Math.round(bars)}`; }, sel);
    let off = await onScreen(`#skh${kid}`);
    if (off) fail(`Share Revoke: the revoked key's heading isn't on screen with the focus on it (${off})`);
    await watch(`#share .skrow[data-id="${kid}"] [data-delete]`);
    await Promise.all([page.waitForResponse(changed), page.click(`#share .skrow[data-id="${kid}"] [data-delete]`)]);
    await page.locator(`#share .skrow[data-id="${kid}"]`).waitFor({ state: "detached" });
    await done("Share Delete", true);
    off = await onScreen("#sknew");
    if (off) fail(`Share Delete: + New key isn't on screen with the focus on it (${off})`);
    await ctx.close();
  }
}
// The minute's check finding new photos draws every Settings card again in place (a quiet refresh, by morph): the
// folds the owner opened stay open (Advanced, Expert settings, a camera and its "Photo times wrong?"). The page's
// clock runs as usual and jumps a minute ahead; the status answers as if new photos came in. One section at a time
// (as the owner has it), so the folds are drawn folded and only the owner opened them.
async function quietFoldChecks(browser, problems) {
  for (const [width, scheme] of [[360, "light"], [1280, "dark"]]) {
    const fail = (m) => problems.push(`${width} px ${scheme}, keep place: ${m}`);
    const ctx = await browser.newContext({ viewport: { width, height: 800 }, colorScheme: scheme, locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    await ctx.addInitScript(() => { try { localStorage.removeItem("chf-allsec"); } catch (e) { /* about:blank */ } });   // one section at a time: the folds start folded
    await ctx.clock.install();
    const page = await ctx.newPage();
    await page.goto(base + CAL_VIEW);
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.goto(base + "/#settings");
    await page.locator("#config-det form").waitFor({ state: "attached" });
    await page.locator("details.camrow details.camtime").first().waitFor({ state: "attached" });
    await page.waitForLoadState("networkidle");
    await page.evaluate(() => { document.getElementById("set-advanced").open = true; document.querySelector("#config-det details.expert").open = true;
      const t = document.querySelector("details.camtime"); t.closest("details.camrow").open = true; t.open = true; window.__camtime = t; });
    let n = 0;
    await page.route("**/api/v1/status", async (r) => { const res = await r.fetch(), j = await res.json(); j.data_as_of = "new photos " + ++n; r.fulfill({ response: res, json: j }); });
    const seasons = () => page.waitForResponse((r) => /\/web\/api\/(season|data)/.test(r.url()), { timeout: 10000 });
    const got = seasons().catch(() => null);
    await ctx.clock.fastForward(61000);
    if (!(await got)) fail("quiet refresh: the minute's check didn't load the season again (the check needs a new trigger)");
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(500);
    const shut = await page.evaluate(() => [["Advanced", document.getElementById("set-advanced")], ["Expert settings", document.querySelector("#config-det details.expert")],
      ["Photo times wrong?", window.__camtime.isConnected && window.__camtime],
      ["the camera", window.__camtime.closest("details.camrow")]].filter(([, d]) => !d || !d.open).map(([w]) => w));
    if (shut.length) fail(`the minute's check: a fold the owner opened closed (${shut.join(", ")})`);
    await ctx.close();
  }
}
// Spacing on the main pages (gapsInPage), at a phone's and a desktop width, light and dark: the sign-in page, the
// report with a day open (This week, Season log, Patterns, Bucks, Photos; How it works from the footer), Teach, Settings with every
// section open, and the shared view (the key with activity and photos, so it has a day view too). The Settings forms and the setup wizard are checked in their states by check().
async function gapChecks(browser, problems) {
  const gaps = async (page, what, sel) => {
    await page.waitForTimeout(150);
    for (const p of await page.evaluate(gapsInPage, [sel, MIN_GAP, MIN_TEXT_GAP])) problems.push(`${what}, spacing: ${p}`);
  };
  for (const width of [360, 1280]) for (const theme of ["light", "dark"]) for (const who of ["admin", "shared view"]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage(), w = `${width} px, ${theme}, ${who}`;
    await page.goto(base + CAL_VIEW);
    await page.evaluate((t) => localStorage.setItem("chf-theme", t), theme);
    await page.reload();
    await page.locator("#token").waitFor();
    if (who === "admin") await gaps(page, `${width} px, ${theme}, sign-in`, "#login");
    await page.fill("#token", who === "admin" ? token : process.env.GUEST_PHOTO_KEY);
    await page.click("#loginform button[type=submit]");
    await page.locator("#selbox:not([hidden]) #selpick").waitFor({ timeout: 15000 });
    await page.waitForLoadState("networkidle");
    const calN = +(await page.locator("#cal td.cd .cn").last().textContent());
  await page.locator("#cal td.cd .cn").last().click();      // a day with visits: its hours, legend, chips and photos
    await page.locator("#daycard .hstrip").waitFor();
    await gaps(page, w + ", report", "header.hero, nav.tabs, #banners, #view-report");
    if (who === "admin") {
      await page.goto(base + "/#teach");
      await page.locator("#teach .card").first().waitFor();
      await page.waitForLoadState("networkidle");
      await gaps(page, w + ", Teach", "#view-teach");
      await page.goto(base + "/#settings");
      await page.locator("#config form").waitFor();
      await page.waitForLoadState("networkidle");
      await page.evaluate(() => document.querySelectorAll("#setgrid details.setsec").forEach((d) => { d.open = true; }));
      await gaps(page, w + ", Settings", "#view-settings");
    }
    await ctx.close();
  }
}

// Folders & cameras (folders.js) with made-up storages answered in the page (folders_demo.cjs): a library on this
// server, a NAS share that is the default and an S3 bucket that isn't answering. Every folder names its storage
// ("NAS › creek"), the picks are listed in "Save will do this:" with the storage, the default is marked, the
// note about a moved default shows, and Upload's "Save to" names the storages. Light and dark, four widths.
async function foldersChecks(browser, problems, check) {
  for (const width of WIDTHS) for (const theme of ["light", "dark"]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: theme, locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage(), fail = (m) => problems.push(`${width} px, ${theme}, folders & cameras: ${m}`);
    await routeFolders(page, { note: true });
    await page.route("**/api/v1/admin/uploads*", async (r) => {
      if (r.request().method() !== "GET") return r.continue();
      // the page may be closed while this answer is on its way (the next width starts): nothing to answer then
      let res, j; try { res = await r.fetch(); j = await res.json(); } catch (e) { return; }
      j.choices = { storages: [{ id: 1, short: "This server", where: "On this server", name: "Photo library", default: false, ok: true, problem: null },
        { id: 2, short: "NAS", where: "On your NAS (SMB)", name: "nas.example.lan · folder " + LONG.slice(0, 50), default: true, ok: true, problem: null }],
        camera_storage: {}, default: 2 };
      r.fulfill({ response: res, json: j }).catch(() => {});
    });
    await page.goto(base + CAL_VIEW);
    await page.evaluate((t) => localStorage.setItem("chf-theme", t), theme);
    await page.reload();
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.goto(base + "/#settings/photos");
    await page.locator("#fccard .fcstore").first().waitFor({ timeout: 15000 });
    const card = page.locator("#fccard");
    const heads = await card.locator(".fcstore").evaluateAll((bs) => bs.map((b) => b.textContent));
    for (const [i, must] of [[0, "On this server"], [1, "On your NAS (SMB)"], [1, "Default"], [2, "On Wasabi (S3)"], [2, "Not answering"]])
      if (!heads[i] || !heads[i].includes(must)) fail(`storage box ${i + 1} doesn't say "${must}"`);
    for (const place of ["This server › ridge", "NAS › Ridge cam", "Wasabi › cam07"])
      if (!(await card.textContent()).includes(place)) fail(`no folder row names "${place}"`);
    if (!/default storage is now/i.test(await card.textContent())) fail("the note about the default moving doesn't show");
    await makePicks(page);
    await page.waitForTimeout(150);
    const eff = await card.textContent();
    if (!/NAS › WaterHole2\s*→\s*Water hole/.test(eff)) fail("Save will do this doesn't name NAS › WaterHole2 → Water hole");
    if (!/NAS › Food plot\s*→\s*new camera “Back forty”/.test(eff)) fail("Save will do this doesn't name the new camera");
    // picks only count after Save: the button says how many wait, and Save always answers with a toast
    const save = card.locator("#fcsave");
    if ((await save.textContent()) !== "Save 2 changes" || await save.isDisabled()) fail(`Save doesn't offer the 2 waiting changes: "${await save.textContent()}"`);
    if (!/Not saved yet/.test(eff)) fail("doesn't say the picks aren't saved yet");
    if (!/no camera yet/.test(eff) || !(await card.locator('select[aria-label="Camera for NAS › top folder"]').isEnabled())) fail("the loose photos at the top don't ask for a camera");
    await check(page, `folders & cameras, ${theme}`, "#setgrid .scard");
    const over = await card.evaluate((c) => [...c.querySelectorAll("*")].filter((e) => e.getBoundingClientRect().right > c.getBoundingClientRect().right + 1).length);
    if (over) fail(`${over} things stick out of the card`);
    await save.click();
    await page.locator(".toast.ok").waitFor({ timeout: 5000 }).catch(() => fail("Save shows no toast"));
    await page.waitForLoadState("networkidle").catch(() => {});      // the cards reload after Save
    if (theme === "light") {
      await page.locator("#upcard #upstore").waitFor({ timeout: 10000 }).catch(() => fail("no Save to picker with two storages"));
      const opts = await page.locator("#upcard #upstore option").allTextContents();
      if (!opts.some((o) => o.includes("NAS") && /default/i.test(o))) fail(`Save to doesn't mark the default: ${opts.join(" | ")}`);
    }
    await ctx.close();
  }
}

// Many properties (F33): 12 more, with long names, made through the API and deleted again. Properties is a short
// list (one line each, Edit), Find a property past five (with a count, a no-match line and Show all), one open at a
// time with an obvious Close, Delete only in the open form, a changed form asks before it closes, and nothing sticks
// out at 360 and 1280 px. The share form's Which places? picker lists them all, and its camera list scrolls.
async function manyPropsChecks(browser, problems, check) {
  const H = { "X-API-Token": token, "Content-Type": "application/json" };
  const made = [];
  for (let i = 1; i <= 12; i++) {
    const r = await fetch(base + "/api/v1/properties", { method: "POST", headers: H,
      body: JSON.stringify({ name: `Layout lease ${i}, the long field behind the equipment shed past the gate`, lat: 33.30, lon: -108.45 }) });
    if (r.ok) made.push((await r.json()).property_id); else problems.push(`many properties: making one got ${r.status}`);
  }
  try {
    for (const width of [360, 1280]) {
      const fail = (m) => problems.push(`${width} px, many properties: ${m}`);
      if (made.length !== 12) { fail(`only ${made.length} of 12 properties were made`); break; }
      const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
      await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
      const page = await ctx.newPage();
      const asked = [];
      let answer = true;
      page.on("dialog", (d) => { asked.push(d.message()); return answer ? d.accept() : d.dismiss(); });
      await page.goto(base + CAL_VIEW);
      await page.fill("#token", token);
      await page.click("#loginform button[type=submit]");
      await page.locator("#app:not([hidden])").waitFor();
      await page.goto(base + "/#settings/cameras");
      await page.locator("#props .proprow").first().waitFor();
      await page.waitForLoadState("networkidle");
      const props = page.locator("#props"), rows = props.locator(".proprow"), n = await rows.count();
      if (n < 15) fail(`${n} property rows, expected at least 15`);
      if (await props.locator("form.propform").count()) fail("a property form is open before Edit");
      if (await props.locator("[data-delprop]").count()) fail("Delete shows outside an open form");
      const tall = await props.evaluate((el) => el.getBoundingClientRect().height);
      if (tall > n * 140 + 400) fail(`the list is ${Math.round(tall)} px tall for ${n} properties`);
      if (!(await page.locator("#propfind").isVisible())) fail("no Find a property box");
      await check(page, "many properties: the list", "#setgrid .scard");
      // Find: "lease 1" matches 1, 10, 11 and 12; nothing matches "zzz" (a line with Show all)
      await page.fill("#propfind", "lease 1");
      const shown = await props.locator(".proprow:not([hidden])").count();
      if (shown !== 4) fail(`Find "lease 1" shows ${shown} rows, expected 4`);
      if (!/^4 of \d+$/.test((await page.locator("#propfound").textContent()).trim())) fail("Find doesn't say how many match");
      await page.fill("#propfind", "zzz");
      if (!(await page.locator("#propnone").isVisible())) fail("no line when nothing matches");
      await page.click("#propclear");
      if ((await props.locator(".proprow:not([hidden])").count()) !== n || (await page.locator("#propfind").inputValue())) fail("Show all doesn't bring every row back");
      // one open at a time; the open row is marked and its button says Close
      const ed = (i) => rows.nth(i).locator("[data-propedit]");
      await ed(3).click();
      if ((await props.locator("form.propform").count()) !== 1 || (await ed(3).textContent()) !== "Close" || (await ed(3).getAttribute("aria-expanded")) !== "true") fail("Edit doesn't open just that property with a Close");
      if (!(await page.evaluate(() => document.activeElement && document.activeElement.name === "name"))) fail("Edit doesn't put the cursor in the name");
      await check(page, "many properties: one open", "#setgrid .scard");
      // a change, then another Edit: asks; staying keeps it
      await rows.nth(3).locator("[name=note]").fill("Not saved check");
      answer = false; asked.length = 0;
      await ed(5).click();
      if (!asked.some((m) => /Close without saving\?/.test(m))) fail("opening another property with changes doesn't ask first");
      if ((await rows.nth(3).locator("[name=note]").inputValue()) !== "Not saved check") fail("staying lost the change");
      answer = true;
      await ed(5).click();
      if ((await props.locator("form.propform").count()) !== 1 || !(await rows.nth(5).locator("form.propform").count())) fail("the other property didn't open after OK");
      // Close at the bottom of the form: closed, focus on that row's Edit
      await rows.nth(5).locator("[data-propclose]").click();
      if (await props.locator("form.propform").count()) fail("Close left the form open");
      if (!(await page.evaluate(() => document.activeElement && document.activeElement.matches("[data-propedit]") && document.activeElement.textContent === "Edit"))) fail("Close doesn't put the focus back on Edit");
      // + Add a property, then Cancel
      await page.click("#addprop");
      if (!(await page.locator("#newprop").isVisible())) fail("+ Add a property doesn't open the form");
      await check(page, "many properties: add", "#setgrid .scard");
      await page.click("#newpropcancel");
      if (await page.locator("#newprop").count()) fail("Cancel left the add form open");
      // the share form: every property in Which places?, and the pick list scrolls inside the card
      await page.goto(base + "/#settings/sharing");
      await page.locator("#share #sknew").waitFor();
      await page.click("#sknew");
      const opts = await page.locator("#newshare [name=places] option").count();
      if (opts < n + 2) fail(`Which places? has ${opts} choices for ${n} properties`);
      await page.selectOption("#newshare [name=places]", "pick");
      await check(page, "many properties: share, pick cameras", "#setgrid .scard");
      await page.click("#sknewcancel");
      await ctx.close();
    }
  } finally {
    for (const id of made) await fetch(base + "/api/v1/properties/" + id, { method: "DELETE", headers: H });
  }
}

// Settings forms with their own Save (unsaved.js): Cameras, Properties, Feeder, Location and time zone. Each says
// "Not saved yet" and rings its Save while it has changes; another form's save leaves them; the success toast shows;
// another tab or closing the page asks first, and staying keeps them. Delete (a property with cameras) and New token
// (API_TOKEN set in .env, as on the demo server) say why they can't be used before they're pressed. 360 and 1280 px,
// light and dark. Everything saved is put back.
async function unsavedChecks(browser, problems, check) {
  const FORMS = [["Cameras", "form.camform", "note", "Unsaved check"], ["Properties", "form.propform", "note", "Unsaved check"],
    ["Feeder", "#feederform", "seconds", "17"]];
  for (const [width, scheme] of [[360, "light"], [360, "dark"], [1280, "light"], [1280, "dark"]]) {
    const fail = (m) => problems.push(`${width} px ${scheme}, not saved yet: ${m}`);
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: scheme, locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    const asked = [];
    let answer = true;
    page.on("dialog", (d) => { asked.push([d.type(), d.message()]); return answer ? d.accept() : d.dismiss(); });
    await page.goto(base + CAL_VIEW);
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.goto(base + "/#settings/cameras");
    // Properties is a list: the first property's form, open (Clear Creek in the demo: it has cameras, so its Delete is grayed out)
    await page.locator("#props .proprow [data-propedit]").first().click();
    for (const s of ["form.camform", "form.propform", "#feederform", "#setform", "#pair #rotatewhy"]) await page.locator(s).first().waitFor({ state: "attached" });
    await page.waitForLoadState("networkidle");
    const state = (form) => page.locator(form).first().evaluate((f) => {
      const line = f.querySelector(".unsaved"), save = f.querySelector("[type=submit]");
      return { line: !!line && !line.hidden && line.checkVisibility() && line.textContent, ring: save.classList.contains("pending") && getComputedStyle(save).boxShadow !== "none" };
    });
    for (const [name, form] of FORMS) {
      const s = await state(form);
      if (s.line || s.ring) fail(`${name}: says not saved before anything changed`);
    }
    // a change in each form: the line and the ring; putting the value back clears them
    for (const [name, form, field, value] of FORMS) {
      const f = page.locator(`${form} [name=${field}]`).first();
      await f.fill(value);
      const s = await state(form);
      if (!s.line || !/Not saved yet\. Nothing changes until you press Save\./.test(s.line)) fail(`${name}: no "Not saved yet" line after a change`);
      if (!s.ring) fail(`${name}: Save isn't ringed after a change`);
    }
    // the feeder's times: + Add a time puts a chip (5:45 AM ✕), and its ✕ takes it off again
    await page.fill("#fdnew", "05:45");
    await page.click("#fdadd");
    if (!/5:45 AM/.test(await page.locator("#fdchips").textContent())) fail("Feeder: + Add a time shows no 5:45 AM chip");
    await page.locator('#fdchips [data-rm="05:45"]').click();
    if (/5:45 AM/.test(await page.locator("#fdchips").textContent())) fail("Feeder: the chip's ✕ didn't take the time off");
    await check(page, `not saved yet, ${scheme}`, "#setgrid .scard");
    const camBack = await page.locator("form.camform [name=note]").first().evaluate((x) => x.defaultValue);
    // Location & time saves each change by itself: no Save button, never a "Not saved yet" line
    if (await page.locator("#setform [type=submit], #setform .unsaved").count()) fail("Location and time zone: has a Save button or a Not saved yet line");
    // another form's save (the time zone card, a real change) leaves the others' changes and their lines
    const clock = page.locator("#setform [name=camera_clock]"), oldClock = await clock.inputValue();
    for (const c of [oldClock === "local" ? "always_std" : "local", oldClock]) {
      await clock.selectOption(c);
      await page.locator("#toasts .toast.ok").last().waitFor({ timeout: 8000 }).catch(() => fail("Location and time zone: no toast after a change"));
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(600);
      for (const [name, form, field, value] of FORMS.slice(0, 3)) {
        if ((await page.locator(`${form} [name=${field}]`).first().inputValue()) !== value) fail(`${name}: the change was lost when another card saved`);
        if (!(await state(form)).line) fail(`${name}: the "Not saved yet" line went when another card saved`);
      }
    }
    // another tab: asks; staying keeps Settings and the changes
    answer = false; asked.length = 0;
    await page.click('nav.tabs a[href="#week"]');
    await page.waitForTimeout(300);
    if (!asked.some(([t, m]) => t === "confirm" && /Leave without saving\?/.test(m) && /Cameras/.test(m))) fail(`another tab doesn't ask first: ${JSON.stringify(asked)}`);
    if (!(await page.evaluate(() => location.hash.startsWith("#settings") && !document.getElementById("view-settings").hidden))) fail("staying didn't keep Settings open");
    if ((await page.locator("form.camform [name=note]").first().inputValue()) !== "Unsaved check") fail("staying lost the changes");
    // Save shows its toast and the form is clean again; then put back
    answer = true;
    for (const note of ["Unsaved check", camBack]) {
      // a toast with the same words that's still up is shown again, not doubled: start each save with none up
      await page.locator("#toasts .toast .toastx").evaluateAll((xs) => xs.forEach((x) => x.click()));
      await page.locator("form.camform [name=note]").first().fill(note);
      const toasts = await page.locator("#toasts .toast.ok:has-text('Camera saved')").count();
      await Promise.all([page.waitForResponse((r) => r.url().includes("/web/api/season"), { timeout: 10000 }),
        page.locator("form.camform button[type=submit]").first().click()]).catch(() => fail("Cameras Save: Settings wasn't drawn again"));
      await page.waitForFunction((n) => document.querySelectorAll("#toasts .toast.ok").length > 0
        && [...document.querySelectorAll("#toasts .toast.ok")].filter((x) => /Camera saved/.test(x.textContent)).length > n, toasts, { timeout: 8000 })
        .catch(() => fail("Cameras Save: no Camera saved toast"));
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(400);
      if ((await state("form.camform")).line) fail("Cameras: still says not saved after Save");
    }
    // up front: why Delete and New token can't be used here
    const blocked = page.locator("form.propform [data-delprop][disabled]");
    if (!(await blocked.count())) fail("no property with cameras shows its Delete grayed out");
    else if (!/Can’t delete it yet: move this property's cameras/.test(await blocked.first().locator("xpath=..").textContent())) fail("a grayed-out Delete doesn't say why");
    if ((await page.locator("#pair #rotate").count()) || !/Want a new key\? It’s set where the server was installed/.test(await page.locator("#pair").textContent())
      || !(await page.locator('#pair #rotatewhy a[href="howto#make-a-new-admin-token"]').count())) fail("API_TOKEN set: New access key still shows, or no line saying where to change the key");
    // leaving the page with changes: the browser asks (beforeunload)
    asked.length = 0;
    await page.close({ runBeforeUnload: true });
    await new Promise((r) => setTimeout(r, 500));
    if (!asked.some(([t]) => t === "beforeunload")) fail("closing the page with changes not saved doesn't ask");
    await ctx.close();
  }
}

// Settings one section at a time (what people see; the rest of this check shows them all with chf-allsec): only the
// picked section shows, every section's name is on screen at once (on a phone too: no strip that hides the last
// ones), a section link shows that section, and #settings/<section> opens straight on it.
async function oneSectionChecks(browser, problems) {
  for (const width of [360, 1280]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
    await ctx.addInitScript(() => { try { localStorage.removeItem("chf-allsec"); } catch (e) { /* about:blank */ } });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + CAL_VIEW);
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.goto(base + "/#settings");
    await page.locator("#setnav").waitFor();
    await page.waitForLoadState("networkidle");
    const state = () => page.evaluate(() => ({
      shown: [...document.querySelectorAll("#setgrid .setmain>.setsec")].filter((x) => x.offsetParent).map((x) => x.dataset.sec),
      cur: (document.querySelector("#setnav a[aria-current]") || {}).dataset?.sec,
      off: [...document.querySelectorAll("#setnav a")].filter((a) => { const r = a.getBoundingClientRect(); return r.right > innerWidth + 1 || r.left < -1 || !r.width; }).map((a) => a.textContent),
    }));
    let st = await state();
    if (st.shown.join() !== "status") problems.push(`${width} px, one section: #settings shows ${st.shown.join(", ") || "nothing"}, not Status alone`);
    if (st.off.length) problems.push(`${width} px, one section: section links out of view: ${st.off.join(", ")}`);
    await page.click('#setnav a[data-sec="sharing"]');
    await page.waitForTimeout(400);
    st = await state();
    if (st.shown.join() !== "sharing" || st.cur !== "sharing") problems.push(`${width} px, one section: the Sharing link shows ${st.shown.join(", ")} (marked ${st.cur})`);
    await page.goto(base + "/#settings/advanced");
    await page.reload();
    await page.locator("#setnav").waitFor();
    await page.waitForLoadState("networkidle");
    st = await state();
    if (st.shown.join() !== "advanced") problems.push(`${width} px, one section: #settings/advanced opened ${st.shown.join(", ")}`);
    if (!(await page.locator("#mdcard").isVisible())) problems.push(`${width} px, one section: #settings/advanced doesn't show Detection models`);
    for (const p of await page.evaluate(inPage, "#setgrid .scard")) problems.push(`${width} px, one section (Advanced): ${p}`);
    await ctx.close();
  }
}

// "I was at a camera" (A11/F16) under the Season log's heading: which camera (nothing picked while the page shows
// every camera; the picked camera when it shows one), what you did, when (Just now picked and the box filled in;
// This morning / Yesterday fill it), Save without a camera says why and sends nothing, Cancel folds it away; with 30
// cameras with long names the list stays inside the card. A real save shows in Settings → Visits to the spot with the
// camera and what was done, and is deleted again. 360 and 1280 px, light and dark.
async function visitFormChecks(browser, problems, check) {
  for (const [width, scheme] of [[360, "light"], [360, "dark"], [1280, "light"], [1280, "dark"]]) {
    const fail = (m) => problems.push(`${width} px ${scheme}, I was at a camera: ${m}`);
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: scheme, locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + CAL_VIEW);
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden]) #cal").waitFor({ timeout: 15000 });
    await page.waitForLoadState("networkidle");
    if ((await page.locator("#logvisit").innerText()).trim() !== "I was at a camera") fail(`the button says "${await page.locator("#logvisit").innerText()}"`);
    let posts = 0;
    page.on("request", (q) => { if (q.method() === "POST" && q.url().includes("/api/v1/refills")) posts++; });
    await page.click("#logvisit");
    const f = page.locator("#logvisitform");
    await f.waitFor();
    await check(page, `${scheme}, I was at a camera`, "#logvisitbox");
    const sel = await page.evaluate(() => typeof selValue === "function" ? selValue() : "all");
    const where = await f.locator('[name="where"]').inputValue();
    if (sel === "all" && where) fail(`a camera (${where}) is picked for you while the page shows every camera`);
    if ((await f.locator('[name="where"] option:not([disabled])').count()) < 5) fail("not every camera is in the list");
    if (!(await f.locator('input[name="when"][value="now"]').isChecked())) fail("Just now isn't picked");
    const ts0 = await f.locator('[name="ts"]').inputValue();
    if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(ts0)) fail(`the time box isn't filled in (${ts0})`);
    await f.locator('label.vchip:has(input[value="yesterday"])').click();
    const ts1 = await f.locator('[name="ts"]').inputValue();
    // Yesterday is 24 hours before the click, so a minute that turns over between opening and clicking is fine
    const back = Date.parse(ts0 + "Z") - Date.parse(ts1 + "Z");
    if (!(back <= 864e5 && back >= 864e5 - 2 * 60e3)) fail(`Yesterday didn't set the same time yesterday (${ts0} → ${ts1})`);
    await f.locator('label.vchip:has(input[value="now"])').click();
    await f.locator('button[type="submit"]').click();
    await page.waitForTimeout(250);
    if (sel === "all") {
      if (posts) fail("Save without a camera sent the visit");
      if (!/Pick the camera/.test(await f.locator(".msg").innerText())) fail("Save without a camera doesn't say why");
    }
    await f.locator("[data-cancel]").click();
    if (await page.locator("#logvisitbox").isVisible()) fail("Cancel doesn't fold the form away");
    if (scheme === "light") {                        // 30 more cameras with long names (in this browser only)
      const c2 = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: scheme, locale: "en-US", timezoneId: "America/Denver" });
      await c2.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
      await c2.route("**/web/api/season*", async (r) => {
        const res = await r.fetch(), body = await res.json();
        for (let i = 1; i <= 30; i++) body.cameras.push({ camera: "longcam" + i, name: "Camera by the old logging road past the second creek crossing " + i, property_id: body.cameras[0].property_id });
        await r.fulfill({ response: res, json: body });
      });
      const p2 = await c2.newPage();
      await p2.goto(base + CAL_VIEW);
      await p2.fill("#token", token);
      await p2.click("#loginform button[type=submit]");
      await p2.locator("#app:not([hidden]) #cal").waitFor({ timeout: 15000 });
      await p2.waitForLoadState("networkidle");
      await p2.click("#logvisit");
      await p2.locator("#logvisitform").waitFor();
      if ((await p2.locator('#logvisitform [name="where"] option').count()) < 35) fail("the 30 extra cameras aren't in the list");
      await check(p2, `${scheme}, I was at a camera, 35 cameras`, "#logvisitbox");
      await c2.close();
    }
    if (width === 1280 && scheme === "light") {     // one real save: the camera and what was done are kept
      await page.click("#logvisit");
      await f.waitFor();
      await f.locator('[name="where"]').selectOption({ index: 1 });
      const cam = (await f.locator('[name="where"]').inputValue()).slice(2);
      await f.locator('label.vchip:has(input[value="card"])').click();
      await f.locator('[name="note"]').fill("layout check");
      const answer = page.waitForResponse((r) => r.url().includes("/api/v1/refills") && r.request().method() === "POST");
      await f.locator('button[type="submit"]').click();
      const got = await (await answer).json();
      if (got.camera !== cam || got.kind !== "card") fail(`the save didn't keep the camera and what was done: ${JSON.stringify(got)}`);
      await page.waitForTimeout(500);
      if (await page.locator("#logvisitbox").isVisible()) fail("the form stays open after Save");
      const del = await page.evaluate(async ([tok, id]) => (await fetch("api/v1/refills/" + id, { method: "DELETE", headers: { "X-API-Token": tok } })).status, [token, got.refill_id]);
      if (del !== 204) fail(`couldn't delete the check's visit (${del})`);
    }
    await ctx.close();
  }
}

// The week grid (F1, F2, F32): numbers in the good squares, a bubble beside a clicked square that stays on screen and
// off the buttons, closes with ✕ and Esc; a phone shows the daylight hours without scrolling and offers all 24 (then
// it starts at the first daylight hour, with an edge fade and a note); the keyboard reaches every square; plain words
// in the best sits (F4). A touch screen (the 360 px runs): a day's whole row is the target, at least 44 px tall, and
// opens that day's hours as big blocks (at least 44 by 44 px, three to a row) with ‹ › and ✕ Close, the phone's
// Back closing it first; a block shows its words under its row (weekDayChecks). Owner and shared view, 360 and
// 1280 px, light and dark.
// What the cameras saw (a newer server's counts, deertimes.js), as the demo server sends it: the share beside its words
// and never under them, rows and days that open and close, the chart's rows readable and its dots on their track, a
// chart line opening its day in the season log, and nothing of the chart for a key without the season log
async function factsChecks(browser, problems) {
  const who = [["owner", token], ...(process.env.GUEST_KEY ? [["shared view", process.env.GUEST_KEY]] : [])];
  for (const [width, scheme] of [[320, "light"], [360, "dark"], [1280, "light"]]) for (const [label, key] of who) {
    const fail = (m) => problems.push(`${width} px ${scheme}, ${label}, deer times: ${m}`);
    const ctx = await browser.newContext({ viewport: { width, height: 800 }, colorScheme: scheme, locale: "en-US", timezoneId: "America/Denver", hasTouch: width < 641, facts: true });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + "/");
    await page.fill("#token", key);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden]) #best > *").first().waitFor({ timeout: 15000 });
    await page.waitForLoadState("networkidle");
    if (!(await page.locator("#best .mv").count())) { fail("no counts by time of day"); await ctx.close(); continue; }
    for (const p of await page.evaluate(() => {
      const out = [], R = (e) => e.getBoundingClientRect();
      if (document.scrollingElement.scrollWidth > innerWidth) out.push("the page scrolls sideways");
      for (const c of document.querySelectorAll("#best .mv")) {
        const n = c.querySelector(".mvnum"), b = c.querySelector(".mvbody"), m = /^(\d+)%(\d+) of (\d+) /.exec(n.textContent);
        if (!m || Math.round(100 * m[2] / m[3]) !== +m[1]) out.push(`the % isn't its count's share (${n.textContent})`);
        if (R(n).left < R(b).right - 0.5 || R(n).right > R(c).right) out.push("the % isn't beside the words");
        if (R(c).height < 44) out.push("a row is under 44 px tall");
      }
      if (/chance|odds/i.test(document.querySelector("#best").textContent)) out.push('a count is called "chance" or "odds"');
      const rows = [...document.querySelectorAll("#best .dtrow")];
      if (rows.length > 14) out.push(`${rows.length} days in the chart`);
      for (const r of rows) { const t = R(r.querySelector(".dttrack")); if (R(r).height < 28 || !r.getAttribute("aria-label")) out.push("a chart row is too small or has no words");
        for (const d of r.querySelectorAll(".dtdot")) { const x = R(d), mid = (x.left + x.right) / 2; if (mid < t.left - 1 || mid > t.right + 1 || x.top < R(r).top - 1 || x.bottom > R(r).bottom + 1) { out.push("a dot sits outside its row"); break; } } }
      return [...new Set(out)]; })) fail(p);
    const row = page.locator("#best .mv").first();
    await row.click();
    if ((await row.getAttribute("aria-expanded")) !== "true" || !(await page.locator("#best .mvbehind").isVisible())) fail("a row doesn't open");
    await row.click();
    if (await page.locator("#best .mvbehind").count()) fail("a row doesn't close");
    const day = page.locator("#weeklist [data-wd]").first();
    if (await day.count()) {
      await day.click();
      if (!(await page.locator("#weekday .dffacts").isVisible()) || await page.locator("#weeklist").isVisible()) fail("a day doesn't open in the list's place");
      if (/%|chance|usual/i.test(await page.locator("#weekday").innerText())) fail("an opened day predicts something");
      await page.locator("#wdclose").click();
      await page.waitForTimeout(200);
      if (!(await page.locator("#weeklist").isVisible())) fail("✕ Close doesn't bring the days back");
      if (!(await page.evaluate(() => !!document.activeElement.dataset.wd))) fail("✕ Close doesn't give the day the keyboard back");
    }
    const log = await page.locator("#log").isVisible(), line = page.locator("#best .dtrow").last();
    if (!log && await page.locator("#best .dtrow, #best .dtlast, #best .dtempty").count()) fail("a key without the season log sees when animals came");
    if (log && await line.count()) { await line.click(); await page.waitForTimeout(400); if (!(await page.locator("#daycard").isVisible())) fail("a chart line doesn't open its day"); }
    await ctx.close();
  }
}
async function weekGridChecks(browser, problems) {
  const who = [["owner", token], ...(process.env.GUEST_KEY ? [["shared view", process.env.GUEST_KEY]] : [])];
  for (const [width, scheme] of [[360, "light"], [360, "dark"], [1280, "light"], [1280, "dark"]]) for (const [label, key] of who) {
    const fail = (m) => problems.push(`${width} px ${scheme}, ${label}, week grid: ${m}`);
    const phone = width < 641;
    const ctx = await browser.newContext({ viewport: { width, height: 800 }, colorScheme: scheme, locale: "en-US", timezoneId: "America/Denver", hasTouch: phone });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.goto(base + CAL_VIEW);
    await page.fill("#token", key);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden]) #weekgrid table.wk").waitFor({ timeout: 15000 });
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(400);
    const best = await page.locator("#best").innerText();
    if (/×\s?\d|inHg/.test(best)) fail(`the best sits still say "×" or inHg: ${best.slice(0, 120)}`);
    const nums = await page.evaluate(() => [...document.querySelectorAll("#weekgrid td .pc")].map((x) => [x.textContent, x.parentElement.className]));
    if (!nums.length) fail("no numbers in the good squares");
    for (const [n, cls] of nums) if (!(+n >= 1 && +n <= 99) || !/\bhq[45]\b/.test(cls) || /\b(off|past)\b/.test(cls)) { fail(`a number "${n}" on a square that isn't a good one (${cls})`); break; }
    const scroll = () => page.evaluate(() => { const sc = document.querySelector("#weekgrid").parentElement; return { sl: sc.scrollLeft, sw: sc.scrollWidth, cw: sc.clientWidth, fr: sc.classList.contains("fr") }; });
    if (phone) {
      let sc = await scroll();
      if (sc.sw > sc.cw + 2) fail(`the daylight hours don't fit (${sc.sw} px in ${sc.cw} px)`);
      if (!(await page.locator("#weekhint").innerText()).includes("Showing daylight hours")) fail("no \"Showing daylight hours\" note");
      await page.locator("#weekmore").click();
      await page.waitForTimeout(300);
      sc = await scroll();
      if (!(sc.sw > sc.cw && sc.sl > 0 && sc.fr)) fail(`all 24 hours: doesn't start at daylight or has no edge fade (${JSON.stringify(sc)})`);
      if (!(await page.locator("#weekhint .swx").isVisible())) fail("all 24 hours: no \"Scroll sideways\" note");
      const lab = await page.evaluate(() => { const th = document.querySelector("#weekgrid tbody th.rh"), sc = th.closest(".scroll"); return th.getBoundingClientRect().left - sc.getBoundingClientRect().left; });
      if (Math.abs(lab) > 2) fail("all 24 hours: the day names scroll away");
      await page.locator("#weekfew").click();
      await page.waitForTimeout(200);
    } else if (await page.locator("#weekhint").isVisible() && (await scroll()).sw <= (await scroll()).cw + 2) fail("a scroll note with nothing to scroll");
    if (phone) { await weekDayChecks(page, fail); await ctx.close(); continue; }
    // the bubble beside squares at the corners of the grid
    const rects = (sel) => page.evaluate((sel) => [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length).map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }), sel);
    const hit = (a, b) => a[0] < b[2] - 1 && b[0] < a[2] - 1 && a[1] < b[3] - 1 && b[1] < a[3] - 1;
    for (const [row, pick] of [[1, "first"], [1, "last"], [7, "first"], [7, "last"], [4, "middle"]]) {
      const cells = page.locator(`#weekgrid tbody tr:nth-child(${row}) td[data-i]:visible`);
      const n = await cells.count();
      const td = cells.nth(pick === "first" ? 0 : pick === "last" ? n - 1 : Math.floor(n / 2));
      await td.click();
      await page.waitForTimeout(150);
      const where = `row ${row} ${pick}`;
      if (!(await page.locator("#weekbub").isVisible())) { fail(`${where}: no bubble`); continue; }
      const txt = await page.locator("#weekbub").innerText();
      if (/×\s?\d|inHg/.test(txt) || txt.length < 15) fail(`${where}: the bubble's words: ${txt}`);
      const [b] = await rects("#weekbub"), c = (await td.boundingBox()), card = (await rects("#week .wkcard"))[0];
      const cell = [c.x, c.y, c.x + c.width, c.y + c.height];
      if (b[0] < 0 || b[2] > width) fail(`${where}: the bubble goes off the screen (${b[0]}–${b[2]})`);
      if (b[0] < card[0] || b[2] > card[2]) fail(`${where}: the bubble sticks out of the card`);
      if (hit(b, cell)) fail(`${where}: the bubble covers its own square`);
      for (const r of await rects("#weektabs button, #weekhint button, #night")) if (hit(b, r)) { fail(`${where}: the bubble covers a button`); break; }
      await page.locator("#weekbub .x").click();
      if (await page.locator("#weekbub").isVisible()) fail(`${where}: ✕ doesn't close the bubble`);
    }
    // the keyboard: one Tab stop, arrows move, Enter opens, Esc closes and gives the square back
    const f0 = page.locator('#weekgrid td[tabindex="0"]');
    if ((await f0.count()) !== 1) fail(`${await f0.count()} squares in the Tab order, want 1`);
    await f0.focus();
    const lab0 = await page.evaluate(() => document.activeElement.getAttribute("aria-label") || "");
    if (lab0.length < 15 || /×\s?\d|inHg/.test(lab0)) fail(`a square's label: "${lab0}"`);
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowRight");
    const lab1 = await page.evaluate(() => document.activeElement.getAttribute("aria-label") || "");
    if (lab1 === lab0) fail("the arrow keys don't move between the squares");
    await page.keyboard.press("Enter");
    if (!(await page.locator("#weekbub").isVisible())) fail("Enter doesn't open the bubble");
    await page.keyboard.press("Escape");
    if (await page.locator("#weekbub").isVisible()) fail("Esc doesn't close the bubble");
    if ((await page.evaluate(() => document.activeElement.getAttribute("aria-label"))) !== lab1) fail("Esc doesn't give the keyboard back to the square");
    // F7: each best-sit card is a button with a visible "See this … ›" (a later day by name: "See tomorrow morning ›",
    // "See Saturday evening ›", plain.js sitLink); clicking it (or Enter on it) shows that
    // property's grid, outlines its two hours, opens the first one's bubble on screen and gives it the keyboard
    const sits = page.locator("#best button.sit");
    if (!(await sits.count())) fail("the best sits aren't buttons");
    for (let k = 0; k < await sits.count(); k++) {
      const s = sits.nth(k), see = s.locator(".see");
      if (!(await see.isVisible()) || !/^See (this (morning|afternoon|evening)|these hours|(tomorrow|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|that day)( (morning|afternoon|evening))?) ›$/.test((await see.innerText()).trim())) { fail(`best sit ${k + 1}: no "See this … ›" (or "See <day> … ›")`); continue; }
      const where = ((await s.locator(".where").count()) ? (await s.locator(".where").innerText()).trim() : "").toLowerCase();
      await page.evaluate(() => window.scrollTo(0, 0));
      if (k === 1) { await s.focus(); await page.keyboard.press("Enter"); } else await s.click();
      await page.waitForTimeout(900);
      const got = await page.evaluate(() => {
        const go = [...document.querySelectorAll("#weekgrid td.go")], a = document.activeElement, bub = document.getElementById("weekbub");
        const tab = document.querySelector('#weektabs [aria-pressed="true"]'), nav = document.querySelector("nav.tabs").getBoundingClientRect();
        const r = go[0] && go[0].getBoundingClientRect(), b = bub.getBoundingClientRect();
        return { n: go.length, focus: !!(a && a === go[0]), bub: !bub.hidden, tab: tab ? tab.textContent.trim().toLowerCase() : "",
          seen: !!r && r.top >= nav.bottom - 1 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth,
          bubSeen: b.top >= nav.bottom - 1 && b.bottom <= innerHeight };
      });
      const w = `best sit ${k + 1}${k === 1 ? " (Enter)" : ""}`;
      if (got.n !== 2) fail(`${w}: ${got.n} hours outlined, want 2`);
      if (!got.bub) fail(`${w}: no bubble`); else if (!got.bubSeen) fail(`${w}: the bubble is off screen or under the tab bar`);
      if (!got.focus) fail(`${w}: the first hour doesn't get the keyboard`);
      if (!got.seen) fail(`${w}: its hours aren't on screen`);
      if (where && got.tab && got.tab !== where) fail(`${w}: the grid shows ${got.tab}, not ${where}`);
      await page.locator("#weekbub .x").click();
    }
    await ctx.close();
  }
}

// A touch screen's week grid: the day rows are the targets; a day opens as big hour blocks in the grid's place
async function weekDayChecks(page, fail) {
  const touch = await page.evaluate(() => matchMedia("(hover: none)").matches);
  if (!touch) { fail("the phone run isn't a touch screen"); return; }
  const rows = page.locator("#weekgrid table.wk.touch tbody tr[data-d]");
  if ((await rows.count()) !== 7) { fail(`${await rows.count()} tappable day rows, want 7`); return; }
  const h = await rows.evaluateAll((rs) => rs.map((r) => r.getBoundingClientRect().height));
  if (h.some((x) => x < 44)) fail(`a day row is ${Math.min(...h)} px tall, want at least 44`);
  // a square tapped opens its day (no bubble on a square of its own)
  await page.locator("#weekgrid tbody tr:nth-child(2) td[data-i]:visible").nth(2).tap();
  await page.waitForTimeout(250);
  if (await page.locator("#weekbub").isVisible()) fail("a tapped square opens the old bubble");
  const box = page.locator("#weekday");
  if (!(await box.isVisible())) { fail("a tapped day doesn't open its hours"); return; }
  if (await page.locator("#weekgrid").isVisible()) fail("the grid still shows under the opened day");
  const title = async () => (await box.locator(".dtitle").innerText()).trim();
  const t1 = await title();
  const bl = await box.locator("[data-hb]").evaluateAll((bs) => bs.map((b) => { const r = b.getBoundingClientRect(); return [r.width, r.height, r.top]; }));
  if (!bl.length) fail("the opened day has no hour blocks");
  if (bl.some(([w, hh]) => w < 44 || hh < 44)) fail(`an hour block is smaller than 44 by 44 px (${JSON.stringify(bl.slice(0, 3))})`);
  const perRow = Math.max(...Object.values(bl.reduce((m, [, , t]) => ((m[Math.round(t)] = (m[Math.round(t)] || 0) + 1), m), {})));
  if (perRow > 3) fail(`${perRow} hour blocks in a row, want 3 at most`);
  for (const b of await box.locator("button").evaluateAll((bs) => bs.filter((b) => b.getClientRects().length).map((b) => [b.textContent.trim(), b.getBoundingClientRect().height])))
    if (b[1] < 44) { fail(`"${b[0]}" is ${b[1]} px tall, want at least 44`); break; }
  const words = await box.locator("[data-hb]").first().innerText();
  if (!/(AM|PM)/.test(words) || !/(\d+%|not enough data)/.test(words)) fail(`an hour block reads "${words.replace(/\n/g, " ")}"`);
  // a block shows its words under its row; again closes them
  await box.locator("[data-hb]").nth(1).tap();
  await page.waitForTimeout(150);
  const says = box.locator(".dsays");
  if (!(await says.isVisible())) fail("a tapped hour block shows no words");
  else if ((await says.innerText()).length < 15) fail(`the hour's words: ${await says.innerText()}`);
  await box.locator("[data-hb]").nth(1).tap();
  if (await says.count()) fail("the same block again doesn't close its words");
  // the hours outside shooting light are one tap away
  const more = box.locator(".dnight");
  if (await more.count()) {
    const n = await box.locator("[data-hb]").count();
    await more.first().tap();
    if ((await box.locator("[data-hb]").count()) <= n) fail("Show the other hours shows none");
  }
  // › and ‹ go day to day
  await box.locator("#wdnext").tap();
  if ((await title()) === t1) fail("› doesn't go to the next day");
  await box.locator("#wdprev").tap();
  if ((await title()) !== t1) fail("‹ doesn't come back");
  // ✕ Close: back to the 7 days with the day's row on screen
  await box.locator("#wdclose").tap();
  await page.waitForTimeout(250);
  if (await box.isVisible()) fail("✕ Close doesn't close the day");
  if (!(await page.locator("#weekgrid").isVisible())) fail("✕ Close doesn't bring the grid back");
  // the phone's Back closes an opened day first, and stays on the page
  await rows.nth(3).tap();
  await page.waitForTimeout(200);
  const url = page.url();
  await page.goBack();
  await page.waitForTimeout(300);
  if (await box.isVisible()) fail("Back doesn't close the opened day");
  if (page.url() !== url) fail(`Back left the page (${page.url()})`);
  // a best sit's card: its day opens, its two hours outlined, the first one's words on screen
  const sits = page.locator("#best button.sit");
  for (let k = 0; k < Math.min(2, await sits.count()); k++) {
    await page.evaluate(() => window.scrollTo(0, 0));
    await sits.nth(k).tap();
    await page.waitForTimeout(900);
    const got = await page.evaluate(() => {
      const go = [...document.querySelectorAll("#weekday .hb.go")], s = document.querySelector("#weekday .dsays"), nav = document.querySelector("nav.tabs").getBoundingClientRect();
      const r = s && s.getBoundingClientRect();
      return { open: !document.getElementById("weekday").hidden, n: go.length, says: !!s, seen: !!r && r.top >= nav.bottom - 1 && r.bottom <= innerHeight, focus: document.activeElement === go[0] };
    });
    const w = `best sit ${k + 1}`;
    if (!got.open) { fail(`${w}: its day doesn't open`); continue; }
    if (got.n !== 2) fail(`${w}: ${got.n} hours outlined, want 2`);
    if (!got.says) fail(`${w}: no words for its first hour`); else if (!got.seen) fail(`${w}: its words are off screen or under the tab bar`);
    if (!got.focus) fail(`${w}: the first hour doesn't get the keyboard`);
    await page.locator("#wdclose").tap();
  }
}

// The medium bugs of the forecast UX audit: a tapped tab's heading clear of the sticky bar (F12), Patterns and Bucks
// vs does readable on a phone (F10, F11), Patterns in plain words (F9), copies said in the Cameras table (F21), and a clear notice with Try again
// when the server can't be reached (F31)
async function login(browser, width, init) {
  const ctx = await browser.newContext({ viewport: { width, height: 800 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
  await ctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  if (init) await init(ctx);
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(base + CAL_VIEW);
  await page.fill("#token", token);
  await page.click("#loginform button[type=submit]");
  await page.locator("#app:not([hidden])").waitFor();
  await page.waitForLoadState("networkidle");
  return { ctx, page, errors };
}
async function mediumBugChecks(browser, problems) {
  for (const width of [360, 1280]) {
    const { ctx, page } = await login(browser, width, (c) => c.route("**/api/v1/status", async (r) => {
      const res = await r.fetch(), j = await res.json();     // one camera whose every file is a copy (F21)
      if (j.cameras && j.cameras.length) { j.cameras[0].copies = j.cameras[0].photos; j.cameras[0].photos = 0; }
      await r.fulfill({ response: res, json: j });
    }));
    // F12: each tab's section starts below the sticky tab bar, however many rows it wraps to
    for (const id of ["log", "patterns", "photos", "cameras"]) {
      const a = page.locator(`nav.tabs a[href="#${id}"]`);
      if (!(await a.count()) || !(await a.isVisible())) continue;
      await a.click();
      await page.waitForTimeout(300);
      const r = await page.evaluate((x) => ({ bar: document.querySelector("nav.tabs").getBoundingClientRect().bottom,
        top: document.getElementById(x).getBoundingClientRect().top }), id);
      if (r.top < r.bar - 1) problems.push(`${width} px, the ${id} tab: its heading starts at ${Math.round(r.top)} px, under the tab bar (${Math.round(r.bar)} px)`);
    }
    // F10, F11: nothing cut off on a phone; the wide tables there on a computer
    const pat = await page.evaluate(() => {
      const vis = (sel) => [...document.querySelectorAll(sel)].some((x) => x.getClientRects().length > 0);   // SVG has no offsetParent
      const wide = [...document.querySelectorAll("#patterns *, #photos *")].filter((x) => x.getClientRects().length && !x.closest(".scroll") && x.getBoundingClientRect().right > innerWidth + 1);
      return { tables: vis("#patterns table.summary") && vis("#patterns table.pct"), cards: vis("#patterns .pcard") && vis("#patterns .todlist li"),
        wide: wide.map((x) => x.tagName + "." + x.className),
        cut: [...document.querySelectorAll("#patterns .scroll")].filter((x) => x.offsetParent && x.scrollWidth > x.clientWidth + 1).length };
    });
    if (width === 360) {
      if (pat.tables || !pat.cards) problems.push("360 px, Patterns: the wide tables still show instead of one card per animal");
      if (pat.cut) problems.push(`360 px, Patterns: ${pat.cut} table(s) cut off on the right`);
    } else if (!pat.tables || pat.cards) problems.push(`${width} px, Patterns: the tables should show, not the phone cards`);
    if (pat.wide.length) problems.push(`${width} px, Patterns/Photos: sticks out on the right: ${pat.wide.slice(0, 4).join(", ")}`);
    // F9: Patterns in plain words, on the tables and the phone cards alike: no "camera days", "visit-hours", "×1.3" or ▲▼
    const jargon = await page.evaluate(() => { const t = document.getElementById("patterns").innerText;
      return [/camera days?/i, /visit-hours/i, /×\s*\d/, /[▲▼]/, /Best 2 h/, /Most at once/i].filter((re) => re.test(t)).map(String); });
    if (jargon.length) problems.push(`${width} px, Patterns: jargon still shows: ${jargon.join(", ")}`);
    if (!(await page.locator("#patterns .fcard .chip").first().textContent().catch(() => "")).match(/: (\d+ times better than usual|better than usual|about usual|a bit worse than usual|about half as good as usual|much worse than usual) \((\+|−)\d+0%\)$/))
      problems.push(`${width} px, Patterns: a What moves the odds chip doesn't end in the forecast's own words (oddsWords) and its size, like (+40%)`);
    // F21: a camera at 0 says its files are copies of photos already counted
    const cell = ((await page.locator("#cameras tbody tr").first().locator("td:has(.copies)").textContent().catch(() => "")) || "").trim();
    if (!/^0 · all [\d,]+ files? (is a copy|are copies) of photos already counted( Show copies| Delete copies)?$/.test(cell)) problems.push(`${width} px, Cameras: a camera at 0 doesn't say why (${cell || "nothing"})`);
    await ctx.close();
  }
  // F31: the server stops answering: a banner with Try now, Settings cards say so with Try again (no "Loading…" for
  // good, no uncaught errors); once it answers again, Try now clears the banner and the cards load
  for (const width of [360, 1280]) {
    const { ctx, page, errors } = await login(browser, width);
    const down = (r) => r.abort("connectionrefused");
    await page.route(/\/(api\/v1|web\/api)\//, down);
    await page.evaluate(() => { location.hash = "#settings"; });
    await page.locator("#netban").waitFor({ timeout: 10000 }).catch(() => {});
    const ban = ((await page.locator("#netban").textContent().catch(() => "")) || "").trim();
    if (!/^Can’t reach your server right now\. What you see was loaded at .+\. Trying again every 30 seconds\.Try now$/.test(ban)) problems.push(`${width} px, server down: no clear banner (${ban || "none"})`);
    await page.locator("#server .loadfail").waitFor({ timeout: 10000 }).catch(() => {});
    const card = ((await page.locator("#server").textContent()) || "").trim();
    if (card !== "Couldn’t load this: the server isn’t answering. Try again") problems.push(`${width} px, server down: the Server card says "${card}"`);
    for (const p of await page.evaluate(inPage, "#netban")) problems.push(`${width} px, server down banner: ${p}`);
    if (process.env.LAYOUT_SHOTS) await page.screenshot({ path: `${process.env.LAYOUT_SHOTS}/${width}-server_down.png` });
    await page.unroute(/\/(api\/v1|web\/api)\//, down);
    await page.click("#nettry");
    await page.locator("#netban").waitFor({ state: "detached", timeout: 10000 }).catch(() => {});
    if (await page.locator("#netban").count()) problems.push(`${width} px, server back: the banner stays after Try now`);
    await page.locator("#server dl.kv").waitFor({ timeout: 10000 }).catch(() => problems.push(`${width} px, server back: the Server card didn't load again`));
    if (errors.length) problems.push(`${width} px, server down: uncaught errors: ${errors.slice(0, 3).join(" | ")}`);
    await ctx.close();
  }
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  // the best-sit cards and the week grid are what an older server's answer shows (no `odds`): every page but
  // factsChecks' (facts: true) gets the forecast without them, so both screens stay checked
  const fresh = browser.newContext.bind(browser);
  browser.newContext = async ({ facts, ...o } = {}) => {
    const ctx = await fresh(o);
    if (!facts) await ctx.addInitScript(() => {
      const ask = window.fetch.bind(window);
      window.fetch = async (...x) => {
        const r = await ask(...x);
        if (!/api\/v1\/([a-z-]+\/)*forecast(\?|$)/.test(r.url) || !r.ok) return r;
        const j = await r.json();
        for (const g of [j.animals, j.skipped, ...(j.properties || []).map((b) => b.animals)]) for (const v of Object.values(g || {})) if (v) delete v.odds;
        return new Response(JSON.stringify(j), { status: r.status, headers: { "content-type": "application/json" } });
      };
    });
    return ctx;
  };
  const problems = [];
  let setupState = null;
  const check = async (page, what, sel) => {
    await page.waitForTimeout(150);
    for (const p of await page.evaluate(inPage, sel)) problems.push(`${page.viewportSize().width} px, ${what}: ${p}`);
    for (const p of await page.evaluate(filePickersInPage, sel)) problems.push(`${page.viewportSize().width} px, ${what}, file pickers: ${p}`);
    for (const p of await page.evaluate(gapsInPage, [sel, MIN_GAP, MIN_TEXT_GAP]))
      problems.push(`${page.viewportSize().width} px, ${what}, spacing: ${p}`);
    if (process.env.LAYOUT_SHOTS) {                // for looking at: the box that was checked, or the Photo source card
      const el = sel.startsWith("#setgrid") ? page.locator("#srccard").locator("xpath=..") : page.locator(sel).first();
      await el.screenshot({ path: `${process.env.LAYOUT_SHOTS}/${page.viewportSize().width}-${what.replace(/[^a-z0-9]+/gi, "_")}.png` });
    }
  };
  for (const width of WIDTHS) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver" });
    await ctx.route("**/*", (r) => (r.request().url().startsWith(base) || r.request().url().startsWith(setupBase) ? r.continue() : r.abort()));
    const page = await ctx.newPage();
    await page.route("**/web/api/admin/sources/sftp/hostkey", (r) => r.fulfill({ contentType: "application/json",
      body: JSON.stringify({ host: "nas.example.lan", port: 22, key_type: "ssh-ed25519", fingerprint: FAKE_FINGERPRINT }) }));
    await page.goto(base + CAL_VIEW);
    await page.fill("#token", token);
    await page.click("#loginform button[type=submit]");
    await page.locator("#app:not([hidden])").waitFor();
    await page.goto(base + "/#settings");
    await page.locator("#srccard dl").waitFor();
    await page.locator("#config form").waitFor();
    await page.locator("#species .spcheck").waitFor();
    await page.waitForLoadState("networkidle");
    const cards = "#setgrid .scard";
    await check(page, "Settings", cards);
    await settingsChecks(page, problems);
    await page.locator("#srccard dl").waitFor();
    await page.locator("#config form").waitFor();
    await page.waitForLoadState("networkidle");
    // Connect your phone: every fold open (the message, the address and key, the server's address, What is this?)
    await page.evaluate(() => document.querySelectorAll("#set-phone details.pairmore").forEach((d) => { d.open = true; }));
    await page.click("#showtok");                    // the admin token shown: long, so it wraps
    await check(page, "Settings, token shown", cards);
    await page.click("#showtok");
    const chooser = async (more = true) => {     // the picker, with "More choices for tech folks" opened
      await page.waitForLoadState("networkidle");
      if (!(await page.locator("#chooser").count())) await page.click("#srcadd");
      await page.locator("#chooser").waitFor();
      if (more) await page.evaluate(() => { const d = document.getElementById("chmore"); if (d) d.open = true; });
    };
    await chooser(false);
    await check(page, "storage picker", cards);
    await chooser();
    await check(page, "storage picker, more choices", cards);
    await page.click("[data-here-step]");
    await page.locator("#chhere").waitFor();
    await check(page, "storage picker, on this computer", cards);
    await page.click("#hrback");

    for (const k of await page.locator("[data-oauth]").evaluateAll((bs) => bs.map((b) => b.dataset.oauth))) {
      await chooser();
      await page.click(`[data-oauth="${k}"]`);
      await page.locator("#oastart").waitFor();
      await page.evaluate(() => document.querySelectorAll("#srcwizard details").forEach((d) => { d.open = true; }));
      await check(page, `sign-in ${k}`, cards);
      await page.evaluate(() => { document.getElementById("oastart").hidden = true; document.getElementById("oastep2").hidden = false; });
      await page.fill('#oafinish [name="url"]', "http://localhost:53682/?state=" + LONG);
      await check(page, `sign-in ${k}, step 2`, cards);
    }
    await chooser();
    for (const k of await page.locator("[data-prov]").evaluateAll((bs) => bs.map((b) => b.dataset.prov))) {
      await chooser();
      await page.click(`[data-prov="${k}"]`);
      await page.locator("#kform").waitFor();
      await check(page, k, cards);
      for (const inp of await page.locator('#kform input[type=text], #kform textarea').all()) await inp.fill("https://" + LONG);
      await check(page, `${k}, long values`, cards);
      if (k === "sftp" || k === "webdav") {       // a fresh form for the next steps
        await chooser();
        await page.click(`[data-prov="${k}"]`);
        await page.locator("#kform").waitFor();
      }
      if (k === "sftp") {
        await page.fill('#kform [name="host"]', "nas.example.lan");
        await page.fill('#kform [name="port"]', "22");
        await page.click("#ksubmit");
        await page.locator("#hkok").waitFor();
        await check(page, "sftp fingerprint", cards);
      }
      if (k === "webdav") {
        await page.fill('#kform [name="url"]', "http://192.0.2.20/photos/");
        await page.locator('#kform [name="url"]').press("Tab");
        await page.locator("#plainbox:not([hidden])").waitFor();
        await check(page, "http plain warning", cards);
      }
    }
    for (const [url, what] of [["https://cloud.example.com/s/" + LONG.slice(0, 40), "#ladd"],
      ["https://www.dropbox.com/scl/fo/" + LONG, "#lneeds"], ["https://drive.google.com/drive/folders/" + LONG, "#lneeds"],
      ["https://example.com/" + LONG, "#lneeds"]]) {
      await chooser();
      await page.click("[data-link]");
      await page.fill('#lcheck [name="url"]', url);
      await page.click("#lcheck button[type=submit]");
      await page.locator(what).waitFor();
      await check(page, `share link ${what}`, cards);
    }
    await chooser();
    // the folder picker, with made-up answers and long folder names (picker_demo.cjs): every state of it
    await routePicker(page, LONG);
    await page.reload();
    await chooser();
    await page.click("[data-here-step]");
    await page.click('[data-pick="local"]');
    await page.locator("#picker .folderrow").waitFor();
    await check(page, "folder picker", cards);
    await page.click("#pktest");
    await page.locator("#pkwrap").waitFor();
    await check(page, "folder picker: did you mean", cards);
    await page.click("#pkinside");
    await page.locator("#pkchange").waitFor();
    await page.locator("#pkup").waitFor();
    await check(page, "folder picker: preview and keep results", cards);
    await unroutePicker(page);
    await routePicker(page, LONG, true);             // the same move, with cameras on two properties
    await page.reload();
    await chooser();
    await page.click("[data-here-step]");
    await page.click('[data-pick="local"]');
    await page.locator("#picker .folderrow").waitFor();
    await page.click("#pktest");
    await page.locator("#pkwrap").waitFor();
    await page.click("#pkinside");
    await page.locator("#pkmixed").waitFor();
    if (!(await page.locator('input[name=pkremap][value="1"]').isDisabled())) problems.push("keep results not grayed out");
    await check(page, "folder picker: can't keep results", cards);
    await unroutePicker(page);
    await page.reload();
    await page.waitForLoadState("networkidle");
    // a connection this server no longer supports, and a sign-in to reconnect read-only (made up in the page)
    await page.route("**/web/api/admin/sources", async (r) => {
      const res = await r.fetch(), j = await res.json(), msg = (svc) => svc + " is no longer supported because this server only connects where you can give limited, cancelable access, or to your own hardware. Your photos already on this server stay. Switch to one of: " + LONG;
      j.source_problem = { service: "Dropbox", action: "remove", provider: "", message: msg("Dropbox") };
      j.remotes = [{ name: "dropbox" + LONG.slice(0, 20), type: "dropbox", connected: true, label: "Dropbox", detail: "", secret_set: true, current: true, folder: LONG.slice(0, 50),
        problem: j.source_problem },
        { name: "gd", type: "drive", connected: true, client_id: "", client_secret_set: false, label: "Google Drive",
          problem: { service: "Google Drive", action: "reconnect", provider: "drive", message: "Google Drive needs reconnecting (read-only): " + LONG } }];
      r.fulfill({ response: res, json: j });
    });
    await page.reload();
    await page.locator("#srcproblem").waitFor();
    await check(page, "no longer supported", cards);
    await page.unroute("**/web/api/admin/sources");
    await page.reload();
    await page.locator("#bkcard").waitFor();
    // Backup and restore: without a password (its warning), and the big confirm with a long file name. The
    // confirm's "Replace everything" is never pressed, and the made-up file never leaves the page.
    await page.locator("#bkcard").scrollIntoViewIfNeeded();
    await page.uncheck("#bkprotect");
    await check(page, "backup, no password", cards);
    await page.check("#bkprotect");
    await page.setInputFiles("#rsfile", { name: "forecast-backup-20261221-120000-" + LONG.slice(0, 60) + ".tar.gz.enc",
      mimeType: "application/octet-stream", buffer: Buffer.from("made-up, never sent") });
    await page.click("#rsgo");
    await page.locator("#rsconfirm:not([hidden])").waitFor();
    await check(page, "restore confirm", cards);
    await page.click("#rsno");
    // Bring in results: the preview, answered in the page with long made-up names (the file never leaves it)
    await page.route("**/web/api/admin/merge/check", (r) => r.fulfill({ contentType: "application/json", body: JSON.stringify({
      state: "idle", id: "0".repeat(32), done: 0, total: 0, summary: null, error: null, preview: {
        photos_in_file: 18840, match: 18000, already: 120, different: 3, unseen: 717, not_processed: 0, add_unseen: false,
        schema: 2, path_change: { kind: "add", folder: LONG.slice(0, 50) },
        cameras_to_add: [{ id: "ridge", name: LONG.slice(0, 70) }], properties_to_add: [LONG.slice(0, 70)],
        camera_locations_to_fill: [LONG.slice(0, 70)], with_unseen: { cameras_to_add: [], properties_to_add: [] } } }) }));
    await page.route("**/web/api/admin/merge", (r) => r.fulfill({ contentType: "application/json", body: "{}" }));
    await page.setInputFiles("#mgfile", { name: "forecast-backup-" + LONG.slice(0, 60) + ".tar.gz.enc",
      mimeType: "application/octet-stream", buffer: Buffer.from("made-up, never sent") });
    await page.click("#mggo");
    await page.locator("#mgpreview:not([hidden])").waitFor();
    await check(page, "merge preview", cards);
    await page.click("#mgno");
    await ctx.close();

    // the setup wizard of the unclaimed server, every step: claimed with its code at the first width, then the
    // same session goes through it again at the others
    const sctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light", locale: "en-US", timezoneId: "America/Denver",
      ...(setupState ? { storageState: setupState } : {}) });
    await sctx.route("**/*", (r) => (r.request().url().startsWith(setupBase) ? r.continue() : r.abort()));
    await sctx.route("**/web/api/setup/info", async (r) => {      // an example home address, not this computer's
      const res = await r.fetch(), j = await res.json(); j.home_addresses = ["192.168.50.50"]; await r.fulfill({ response: res, json: j }); });
    const sp = await sctx.newPage();
    if (!setupState) {
      await sp.goto(`${setupBase}/setup?code=${code}`);
      await sp.locator("#scode").waitFor();
      await check(sp, "setup: code", "#setup");
      await sp.click("#sclaim");
    } else await sp.goto(setupBase + "/setup");
    await sp.locator("#slat").waitFor();
    setupState = await sctx.storageState();
    await sp.fill("#slat", "33.30");
    await sp.fill("#slon", "-108.45");
    await check(sp, "setup: location", "#setup");
    await sp.click("#srestore");                      // "Restore a backup instead", then back: nothing is sent
    await sp.locator("#rsfilebtn").waitFor();
    await check(sp, "setup: restore", "#setup");
    await sp.click("#sback2");
    await sp.locator("#slat").waitFor();
    await sp.fill("#slat", "33.30");
    await sp.fill("#slon", "-108.45");
    for (const [step, label] of [["#stz", "time zone"], ["#swhere", "address"], ["#setup .cams, #setup #sagain", "photos"],
      ["#setup .spcheck", "animals"], ["#setup h2:text-is('Animal detection')", "models"], ["#stok", "done"]]) {
      await sp.click("#snext");
      await sp.locator(step).first().waitFor();
      await sp.waitForLoadState("networkidle");
      await check(sp, "setup: " + label, "#setup");
      if (label === "address") {                      // the other choice: the address box and its warning
        await sp.click('[data-where="anywhere"]');
        await sp.fill("#surl", "http://" + "a-very-long-host-name-for-the-layout-check.".repeat(3) + "example.com");
        await sp.waitForTimeout(700);
        await check(sp, "setup: address, anywhere", "#setup");
        await sp.click('[data-where="home"]');
      }
      if (label === "done" && !(await sp.locator("#snext").isDisabled())) problems.push("setup: Open my forecast works before the key is saved");
    }
    await sctx.close();
  }
  // Settings' structure on a wide screen too (the forms above are checked up to 1280 px)
  const wctx = await browser.newContext({ viewport: { width: 1600, height: 900 }, colorScheme: "dark", locale: "en-US", timezoneId: "America/Denver" });
  await wctx.route("**/*", (r) => (r.request().url().startsWith(base) ? r.continue() : r.abort()));
  const wp = await wctx.newPage();
  await wp.goto(base + CAL_VIEW);
  await wp.fill("#token", token);
  await wp.click("#loginform button[type=submit]");
  await wp.locator("#app:not([hidden])").waitFor();
  await settingsChecks(wp, problems);
  for (const p of await wp.evaluate(inPage, "#setgrid .scard")) problems.push(`1600 px, Settings: ${p}`);
  await wctx.close();
  await shareChecks(browser, problems, check);
  await sharePhotoChecks(browser, problems, check);
  await photoChecks(browser, problems);
  await dayCardChecks(browser, problems);
  await rangeChecks(browser, problems);
  await pasteAndPickerChecks(browser, problems);
  await guestChecks(browser, problems, check);
  await weekGridChecks(browser, problems);
  await factsChecks(browser, problems);
  await visitFormChecks(browser, problems, check);
  await toastChecks(browser, problems);
  await heroChecks(browser, problems);
  await gapChecks(browser, problems);
  await navPickerChecks(browser, problems);
  await uploadChecks(browser, problems, check);
  await keepPlaceChecks(browser, problems);
  await quietFoldChecks(browser, problems);
  await foldersChecks(browser, problems, check);
  await unsavedChecks(browser, problems, check);
  await manyPropsChecks(browser, problems, check);
  await oneSectionChecks(browser, problems);
  await mediumBugChecks(browser, problems);
  await browser.close();
  if (problems.length) { console.error("Layout problems:\n  " + problems.join("\n  ")); process.exit(1); }
  console.log(`Layout OK at ${WIDTHS.join(", ")} px (Settings sections also at 1600 px; one section at a time at 360 and 1280 px); share keys at 360 px, photo loading, the day's animal chips, the day card when deer came together (at ${WIDTHS.join(", ")} px, light and dark), lat/lon paste, the animal picker and chart axes OK; Trail-camera photos OK; many properties OK (the list, Find, one open, Close, Add; the share picker) at 360 and 1280 px; "I was at a camera" OK (camera, what, when, Cancel, 35 cameras; 360 and 1280 px, light and dark); the week grid OK (numbers, bubble, daylight hours on a phone, keyboard; owner and shared view, 360 and 1280 px, light and dark); the shared view OK (tabs by scope, no owner parts, share routes only, 360 and 1280 px, light and dark), with photos too; toasts OK at 360 and 1280 px, light and dark; the header banner OK at ${HERO_WIDTHS.join(", ")} px, light and dark (its meta line without camera names, inside the banner); blocks keep apart (${MIN_GAP} px, ${MIN_TEXT_GAP} px between lines of words) on every page at 360 and 1280 px, light and dark, and in every Settings and setup state; the camera picker in the sticky tab bar OK at 360, 768 and 1280 px, scrolled too, admin and shared view; Upload photos OK; a save keeps the owner's place at 360 and 1280 px, light and dark; Folders & cameras OK (storages named on every folder, the default marked, a moved default noted, Save to) at ${WIDTHS.join(", ")} px, light and dark; Not saved yet OK on Cameras, Properties, Feeder and Location (another card's save, another tab, closing the page, Delete and New token say why) at 360 and 1280 px, light and dark; tapped tabs clear of the bar, Patterns in plain words, Patterns and Bucks vs does on a phone, copies in the Cameras table and the can't-reach-the-server notice OK at 360 and 1280 px`);
}

if (require.main === module) main().catch((e) => { console.error(e); process.exit(1); });
module.exports = { gapsInPage, MIN_GAP, MIN_TEXT_GAP, inPage, unsavedChecks, keepPlaceChecks, quietFoldChecks, photoChecks, dayCardChecks };
