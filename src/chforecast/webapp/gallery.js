// The Gallery: every photo by date, like the photo app on a phone (server side: gallery_web.py). The owner's page only.
// Laid out whole from the day counts (api/v1/gallery/days), so the page has its full height at once and nothing ever
// moves; only the tiles near the screen exist, and their photos' ids and small pictures come as they get near.
// The open photo is gallery-view.js, fixing its animal gallery-fix.js; saving and sharing are gallery-save.js. Plain JS, no dependencies.
"use strict";
(function (root) {
const MO = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WD = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const HEAD = 46, GAP = 4, FOOT = 14, SHAPE = 3 / 2, LIMIT = 50, PAGE = 200;
const NONE = "";                                          // the day of the photos without a date
const plural = (n, w) => n.toLocaleString("en-US") + " " + w + (n === 1 ? "" : "s");

// ---- layout and dates: no page in these (tests run them with node)
// every day's place: columns and tile size for a width, and each day's top, height and first photo's number
function layout(days, width, phone) {
  const least = phone ? 108 : 200, cols = Math.max(phone ? 3 : 2, Math.floor((width + GAP) / (least + GAP)));
  const w = (width - GAP * (cols - 1)) / cols, h = Math.round(w / SHAPE);
  let top = 0, start = 0;
  for (const d of days) {
    d.top = top; d.start = start;
    d.h = HEAD + Math.ceil(d.count / cols) * (h + GAP) + FOOT;
    top += d.h; start += d.count;
  }
  return {cols, w, h, height: top, total: start};
}
// the last day whose `key` (top or start) is at or before v
function dayAt(days, v, key) {
  let lo = 0, hi = days.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (days[m][key] <= v) lo = m; else hi = m - 1; }
  return lo;
}
const place = (L, k) => ({x: (k % L.cols) * (L.w + GAP), y: HEAD + Math.floor(k / L.cols) * (L.h + GAP)});
// the photos of a day (by number in it) between two heights inside it
function rowsIn(L, d, from, to) {
  const a = Math.max(0, Math.floor((from - HEAD) / (L.h + GAP))), b = Math.floor((to - HEAD) / (L.h + GAP));
  return b < 0 ? [0, 0] : [Math.min(d.count, a * L.cols), Math.min(d.count, (b + 1) * L.cols)];
}
const parts = d => { const [y, m, dd] = d.split("-").map(Number); return {y, m, dd, wd: new Date(Date.UTC(y, m - 1, dd)).getUTCDay()}; };
const nextDay = d => { const p = parts(d); return new Date(Date.UTC(p.y, p.m - 1, p.dd + 1)).toISOString().slice(0, 10); };
// "Today", "Yesterday", "Monday, November 2", with the year when it isn't this one
function dayName(d, today) {
  if (d === NONE) return "No date";
  if (d === today) return "Today";
  if (nextDay(d) === today) return "Yesterday";
  const p = parts(d);
  return WD[p.wd] + ", " + MO[p.m - 1] + " " + p.dd + (d.slice(0, 4) === String(today).slice(0, 4) ? "" : ", " + p.y);
}
const shortDay = d => d === NONE ? "No date" : MO[parts(d).m - 1].slice(0, 3) + " " + parts(d).dd + ", " + parts(d).y;
// a day the calendar hasn't reached (one day of slack for time zones), or before trail cameras: that camera's clock is wrong
const oddClock = (d, today) => d !== NONE && (d > nextDay(today) || d < "2005-01-01");
function clockTime(ts) { const [h, m] = ts.slice(11, 16).split(":").map(Number); return ((h % 12) || 12) + ":" + String(m).padStart(2, "0") + (h < 12 ? " AM" : " PM"); }
// the weeks of a month ("2026-11") as rows of 7: null or {d, dd, n: photos that day}
function month(ym, counts) {
  const [y, m] = ym.split("-").map(Number), first = new Date(Date.UTC(y, m - 1, 1)).getUTCDay(), last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const cells = Array(first).fill(null);
  for (let dd = 1; dd <= last; dd++) { const d = ym + "-" + String(dd).padStart(2, "0"); cells.push({d, dd, n: counts.get(d) || 0}); }
  while (cells.length % 7) cells.push(null);
  const out = []; for (let i = 0; i < cells.length; i += 7) out.push(cells.slice(i, i + 7));
  return out;
}
// A page of photos put where it belongs: into days from days[at] on, whose first missing photo it starts with (known: how
// many that day had). Returns whether a day turned out longer or shorter than its count (photos came or went meanwhile).
function absorb(days, at, photos, next) {
  let i = at, changed = false;
  const full = d => { if (d.items.length !== d.count) { d.count = d.items.length; changed = true; } d.cursor = null; };
  for (const p of photos) {
    const key = p.ts ? p.ts.slice(0, 10) : NONE;
    if (days[i].d !== key) {
      full(days[i]);
      while (++i < days.length && days[i].d !== key) { if (days[i].items.length !== days[i].count) { days[i].count = days[i].items.length; changed = true; } }
      if (i >= days.length) return "days";                // a day that wasn't there: the list of days is old
      if (days[i].items.length) return changed;           // from here on it's known already
    }
    days[i].items.push(p);
    if (days[i].items.length > days[i].count) { days[i].count = days[i].items.length; changed = true; }
  }
  if (next) days[i].cursor = next; else { full(days[i]); while (++i < days.length) if (!days[i].items.length && days[i].count) { days[i].count = 0; changed = true; } }
  return changed;
}
// photos added to a selection of at most LIMIT: those that still fit, and how many didn't
function fits(have, more) { const add = more.filter(id => !have.has(id)), room = Math.max(0, LIMIT - have.size); return {add: add.slice(0, room), left: Math.max(0, add.length - room)}; }

const pure = {emptyWords, layout, dayAt, place, rowsIn, dayName, shortDay, oddClock, clockTime, month, absorb, fits, nextDay, HEAD, GAP, LIMIT, NONE};
if (!root.document) { root.chfGallery = pure; return; }

// ---- the page
const $ = id => document.getElementById(id);
const G = "api/v1/gallery";
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; if (tag === "button") e.type = "button"; return e; };
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const ICON = {
  check: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M7 12.5l3.4 3.4L17 9"/></svg>'};
let ctx = null, box = null, bar = null, canvas = null;
let animals = null, animal = "", animalName = "";         // the choices of animal (null: this server has none), the picked one's key ("": all) and name
let days = [], L = null, FILTER = "", shown = false, scrollWas = 0, state = "new", err = "";
const dayEls = new Map(), tiles = new Map();              // on the page now: day number -> section, photo number -> tile
let picked = null, anchor = -1, note = "";                // selecting: Map id -> {id, ts, camera}; the last one touched (for Shift)
const top = () => canvas.getBoundingClientRect().top;
const sticky = () => { const t = document.querySelector("nav.tabs"); return (getComputedStyle(t).position === "sticky" ? t.offsetHeight : 0) + bar.offsetHeight; };
const filter = () => JSON.stringify([ctx.cameras(), animal]);
const query = (extra, all) => { const q = new URLSearchParams(extra); if (animal && !all) q.set("animal", animal); (ctx.cameras() || []).forEach(c => q.append("camera", c)); const s = q.toString(); return s ? "?" + s : ""; };
const today = () => ctx.today();

function build() {
  box = $("gallerybox");
  // gnotice: the place at the top for a notice to someone looking with a share key (empty and hidden for the owner)
  box.innerHTML = '<div id="gnotice" hidden></div><div class="gbar" id="gbar"></div><p class="gempty" id="gempty" hidden></p><div class="gcanvas" id="gcanvas" role="group" aria-label="Photos by date"></div>'
    + '<p class="glaw">' + root.chfGallerySave.LAW + "</p>";
  box.classList.toggle("looking", !root.chfGallerySave.net.save);
  const said = root.chfGallerySave.net.notice; if (said) { $("gnotice").textContent = said; $("gnotice").hidden = false; }
  bar = $("gbar"); canvas = $("gcanvas");
  canvas.addEventListener("click", click);
  canvas.addEventListener("keydown", keys);
  canvas.addEventListener("pointerdown", press);
  canvas.addEventListener("contextmenu", e => { if (touching) e.preventDefault(); });     // a long press picks
  canvas.addEventListener("dragstart", e => e.preventDefault());
  addEventListener("scroll", moved, {passive: true});
  new ResizeObserver(() => { if (shown && L && Math.abs(widthNow() - L.width) > 0.5) relayout(); }).observe(box);
  addEventListener("resize", () => { if (shown) { widen(); later(); } });
  drawBar();
}

// ---- the list
let daysSeq = 0, moving = false, fixed = false;           // moving: another camera or animal, its days on their way; fixed: an animal was corrected
// the days again; the photos on the screen stay where they are. keep: photos already known for unchanged days are kept
async function load(keep) {
  const seq = ++daysSeq;
  let r;
  loadAnimals();
  try { r = await ctx.api(G + "/days" + query({})); }
  catch (e) {
    if (seq !== daysSeq || e.message === "signed out") return;
    moving = false;
    if (animal && e.status === 422) { r = {days: [], undated: 0, animal}; }            // an animal no photo has any more
    else {
    if (!days.length || !keep) { days = []; state = "bad"; err = e.status === 404 ? "This server doesn’t have the Gallery yet: update it." : e.message; relayout(); }
    return; }
  }
  if (seq !== daysSeq) return;
  moving = false;
  if (unfiltered(r)) return;
  const old = new Map(keep && !fixed ? days.map(d => [d.d, d]) : []);
  const list = r.days.map(([d, count]) => ({d, count})); if (r.undated) list.push({d: NONE, count: r.undated});
  const same = keep && !fixed && state === "ok" && list.length === days.length && list.every((x, i) => x.d === days[i].d && x.count === days[i].count);
  state = "ok"; err = ""; fixed = false;
  if (same) { drawBar(); later(); return; }
  days = list.map(x => { const o = old.get(x.d); return o && o.count === x.count ? o : {d: x.d, count: x.count, items: [], cursor: null}; });
  relayout();
  if (cal) drawCal();
}
let asking = false;
// a server that doesn't know the animals answers with every photo: never shown as the picked animal's
function unfiltered(r) { if (!animal || r.animal === animal) return false; animals = null; animal = ""; load(false); return true; }
let animalSeq = 0;
async function loadAnimals() {
  const seq = ++animalSeq;
  try { const r = await ctx.api(G + "/animals" + query({}, true)); if (seq === animalSeq) animals = r.animals; }
  catch (e) { if (seq !== animalSeq || e.message === "signed out") return; if (e.status === 404) animals = null; }
  drawAnimals();
}
// the picker beside the page's camera picker, looking the same: every photo, then each animal with its photos
function drawAnimals() {
  const b = $("ganimal"), xs = animals || [], has = xs.find(a => a.key === animal);
  if (has) animalName = has.name;
  b.hidden = !animal && xs.length < 2;                    // one choice (or none) picks nothing
  const opt = (k, text) => '<option value="' + esc(k) + '"' + (k === animal ? " selected" : "") + ">" + esc(text) + "</option>";
  const h = '<label class="selpick"><span class="selword">Animals:</span><select id="ganimals" aria-label="Animals (only their photos show)">' + opt("", "All photos")
    + xs.map(a => opt(a.key, a.name + " (" + a.photos.toLocaleString("en-US") + ")")).join("") + (animal && !has ? opt(animal, animalName + " (0)") : "") + "</select></label>";
  if (h === b.was) return;
  const had = document.activeElement && document.activeElement.id === "ganimals"; b.was = h; b.innerHTML = h;
  $("ganimals").onchange = e => setAnimal(e.target.value); if (had) $("ganimals").focus({preventScroll: true});
}
function setAnimal(k) { const a = (animals || []).find(x => x.key === k); animal = a ? k : ""; animalName = a ? a.name : ""; $("ganimal").was = ""; drawAnimals(); refresh(); }
// "No buck photos from this camera yet."
function emptyWords(name, key, cams) {
  const from = cams ? " from " + (cams === 1 ? "this camera" : "these cameras") : "";
  return key === "none" ? "Every photo" + from + " has an animal in it." : "No " + (key === "people" ? "photos of people or vehicles" : (key === "deer_all" ? "deer" : name.toLowerCase()) + " photos") + from + " yet.";
}
// the photos of the days near the screen, one page at a time, always for where the screen is now
async function fill() {
  if (asking || moving || !shown || !L || !days.length) return;
  const from = -top() + sticky(), H = innerHeight;
  let at = -1;
  // what's on the screen first, then two screens on, then one back
  for (const [a, b] of [[from, from + H], [from + H, from + 3 * H], [from - H, from]]) {
    for (let i = dayAt(days, Math.max(0, a), "top"); i < days.length && days[i].top < b; i++) {
      const [, k] = rowsIn(L, days[i], a - days[i].top, b - days[i].top);
      if (days[i].items.length < k) { at = i; break; }
    }
    if (at >= 0) break;
  }
  if (at < 0) return;
  const d = days[at], mine = days;
  asking = true;
  try {
    if (!d.cursor) d.items = [];
    const r = await ctx.api(G + query(d.cursor ? {limit: PAGE, cursor: d.cursor} : {limit: PAGE, until: d.d === NONE ? "0001-01-01" : d.d}));
    if (mine !== days) return;                            // another camera, or the days came again meanwhile
    if (unfiltered(r)) return;
    failed = 0;
    const how = absorb(days, at, r.photos, r.next);
    if (how === "days") { if (root.chfGalleryView.isOpen()) stale = true; else load(true); } else if (how) relayout(); else draw();
  } catch (e) {
    if (e.message === "signed out") return;
    if (++failed < 4) setTimeout(later, 1500 * failed);   // the page's own "can't reach the server" banner says the rest
  } finally { asking = false; }
  later();
}
let failed = 0;
// photo number i with its details, asking for it when it isn't here yet (the open photo's neighbors); null: none
async function photoAt(i) {
  if (i < 0 || !L || i >= L.total) return null;
  for (let n = 0; n < 60; n++) {
    const di = dayAt(days, i, "start"), d = days[di];
    if (!d || i >= L.total) return null;
    if (d.items[i - d.start]) return d.items[i - d.start];
    if (asking || moving) { await new Promise(r => setTimeout(r, 30)); continue; }
    asking = true;
    const mine = days;
    try {
      if (!d.cursor) d.items = [];
      const r = await ctx.api(G + query(d.cursor ? {limit: PAGE, cursor: d.cursor} : {limit: PAGE, until: d.d === NONE ? "0001-01-01" : d.d}));
      if (unfiltered(r)) return null;
      if (mine === days && absorb(days, di, r.photos, r.next)) relayout();
    } catch (e) { return null; } finally { asking = false; }
  }
  return null;
}
const known = i => { if (i < 0 || !L || i >= L.total) return null; const d = days[dayAt(days, i, "start")]; return d.items[i - d.start] || null; };
function indexOf(id) { for (const d of days) { const k = d.items.findIndex(p => p.id === id); if (k >= 0) return d.start + k; } return -1; }

// ---- drawing
const widthNow = () => canvas.getBoundingClientRect().width;
// wide windows: the grid uses the whole window, past the width the other pages keep to
function widen() {
  const host = box.parentElement.getBoundingClientRect(), all = document.documentElement.clientWidth, pad = Math.min(host.left, 24);
  const out = Math.max(0, host.left - pad);
  box.style.margin = "0 " + -out + "px";
  const t = document.querySelector("nav.tabs");
  box.style.setProperty("--gtop", (getComputedStyle(t).position === "sticky" ? t.offsetHeight : 0) + "px");
}
function relayout() {
  // the photo at the top of the screen stays there
  const y0 = L ? -top() + sticky() : 0;
  let keep = null;
  if (L && L.days && L.days.length && y0 > HEAD) { const d = L.days[dayAt(L.days, y0, "top")]; keep = {d: d.d, k: rowsIn(L, d, y0 - d.top, y0 - d.top)[0], off: 0}; keep.off = y0 - d.top - place(L, keep.k).y; }
  days = days.filter(d => d.count > 0);
  const w = widthNow();
  L = Object.assign(layout(days, w, innerWidth < 700), {width: w, days: days.map(d => ({d: d.d, top: d.top, count: d.count}))});
  canvas.style.height = L.height + "px";
  canvas.style.setProperty("--gw", L.w + "px"); canvas.style.setProperty("--gh", L.h + "px");
  dayEls.forEach(e => e.remove()); dayEls.clear(); tiles.clear();
  if (keep) {
    let i = days.findIndex(d => d.d === keep.d); const there = i >= 0;
    if (i < 0) i = Math.max(0, days.findIndex(d => d.d === NONE || d.d < keep.d));
    if (days[i]) { const want = days[i].top + (there ? place(L, Math.min(keep.k, days[i].count - 1)).y + keep.off : 0), by = want - (-top() + sticky());
      if (Math.abs(by) > 1) scrollBy(0, by); }
  }
  const e = $("gempty"), some = !!(ctx.cameras());
  e.hidden = state === "new" || !!days.length;
  if (!e.hidden) {
    e.innerHTML = state === "bad" ? '<span>' + esc(err) + '</span> <button class="btn" type="button" id="gretry">Try again</button>'
      : animal ? "<span>" + esc(emptyWords(animalName, animal, some ? ctx.cameras().length : 0)) + '</span> <button class="btn primary" type="button" id="gevery">Show all photos</button>'
      : some ? "<span>No photos from " + (ctx.cameras().length === 1 ? "this camera" : "these cameras") + ' yet.</span> <button class="btn" type="button" id="gall">Show all cameras</button>'
      : "<span>No photos yet. They show here once the server has read them.</span> " + '<button class="btn primary" type="button" data-upload>Upload photos</button> <a class="btn" href="#settings/photos">Other ways to add photos</a>';
    if ($("gretry")) $("gretry").onclick = () => load(false);
    if ($("gevery")) $("gevery").onclick = () => setAnimal("");
    if ($("gall")) $("gall").onclick = ctx.allCameras;
  }
  drawBar(); draw(); later();
  root.chfGalleryView.renumber();
}
let raf = 0;
const later = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; draw(); fill(); }); };
let lastY = 0, lastT = 0, speed = 0, slow = 0;
function moved() {
  if (!shown) return;
  const now = performance.now(), dt = now - lastT;
  if (dt > 200) speed = 0; else if (dt > 0) speed = Math.abs(scrollY - lastY) / dt * .4 + speed * .6;
  lastY = scrollY; lastT = now;
  clearTimeout(slow); slow = setTimeout(() => { speed = 0; pump(); }, 110);
  later();
}
function draw() {
  if (!shown || !L) return;
  const H = innerHeight, y = -top(), from = y - H * 1.25, to = y + H * 2.25;
  const wantDays = new Set(), wantTiles = new Set();
  for (let i = days.length ? dayAt(days, Math.max(0, from), "top") : 0; i < days.length && days[i].top < to; i++) {
    const d = days[i]; wantDays.add(i);
    let s = dayEls.get(i);
    if (!s) { s = daySection(d, i); dayEls.set(i, s); canvas.appendChild(s); }
    const [a, b] = rowsIn(L, d, from - d.top, to - d.top);
    for (let k = a; k < b; k++) {
      const n = d.start + k; wantTiles.add(n);
      let t = tiles.get(n);
      if (!t) { t = tile(k); t.n = n; tiles.set(n, t); s.appendChild(t); }
      if (t.pid === undefined && d.items[k]) name(t, d.items[k]);
    }
  }
  tiles.forEach((t, n) => { if (!wantTiles.has(n)) { drop(t); t.remove(); tiles.delete(n); } });
  dayEls.forEach((s, i) => { if (!wantDays.has(i)) { s.remove(); dayEls.delete(i); } });
  pump();
}
function daySection(d, i) {
  const s = el("section", "gday");
  s.style.cssText = "top:" + d.top + "px;height:" + d.h + "px";
  s.setAttribute("aria-label", dayName(d.d, today()) + ", " + plural(d.count, "photo"));
  const h = el("h3", "ghead", '<button type="button" class="gtick" aria-pressed="false">' + ICON.check + "</button><span><b>" + esc(dayName(d.d, today())) + "</b> <small>" + plural(d.count, "photo")
    + (oddClock(d.d, today()) ? " · camera clock looks wrong" : "") + "</small></span>");
  h.firstChild.dataset.day = i;
  s.appendChild(h); tickDay(h.firstChild, d);
  return s;
}
function tile(k) {
  const t = el("button", "gt"), p = place(L, k);
  t.style.transform = "translate(" + p.x + "px," + p.y + "px)";
  t.innerHTML = '<span class="gchk">' + ICON.check + "</span>";
  t.disabled = true;
  return t;
}
const label = p => [ctx.camName(p.camera) || "Photo", p.ts ? shortDay(p.ts.slice(0, 10)) + ", " + clockTime(p.ts) : "no date"].join(", ");
function name(t, p) {
  t.pid = p.id; t.disabled = false; t.setAttribute("aria-label", label(p)); t.title = label(p);
  if (picked) t.setAttribute("aria-pressed", picked.has(p.id));
  const pic = pics.get(p.id);
  if (pic && pic.done) { pics.delete(p.id); pics.set(p.id, pic); if (pic.bad) bad(t); else put(t, pic, false); }      // seen a moment ago: there at once
}

// ---- the small pictures: a few at a time, nearest the screen first; one flung past is dropped
const pics = new Map(), PICS = 320, AT_ONCE = 5;          // id -> <img> (kept: scrolling back shows it at once)
let going = 0;
function pump() {
  if (!shown) return;
  if (speed > 6) return;                                  // a hard fling (6 px a ms): wait until it slows down
  if (going >= AT_ONCE) return;
  const y = -top(), mid = y + innerHeight / 2, wait = [];
  tiles.forEach((t, n) => { if (t.pid !== undefined && !t.pic) { const d = days[dayAt(days, n, "start")]; wait.push([Math.abs(d.top + place(L, n - d.start).y + L.h / 2 - mid), t]); } });
  if (!wait.length) return;
  wait.sort((a, b) => a[0] - b[0]);
  for (const [, t] of wait) { if (going >= AT_ONCE) break; fetchPic(t); }
}
const thumbUrl = id => G + "/" + id + "/thumb";
function fetchPic(t) {
  const id = t.pid, img = new Image();
  img.alt = ""; img.decoding = "async"; img.draggable = false; t.pic = img; img.done = false; going++;
  let ended = false;
  const end = () => { if (ended) return false; ended = true; going--; return true; };
  img.stop = () => { if (end()) { img.onload = img.onerror = null; img.src = ""; } };
  img.onload = () => { const go = () => { if (!end()) return; img.done = true; keep(id, img); if (t.pid === id && t.isConnected) put(t, img, true); pump(); };
    if (img.decode) img.decode().then(go, go); else go(); };
  img.onerror = () => { if (!end()) return;
    img.tries = (t.tries = (t.tries || 0) + 1);
    if (t.tries < 3) { setTimeout(() => { if (t.pic === img) { t.pic = null; pump(); } }, 1200 * t.tries); }      // busy, or the storage woke up
    else { bad(t); }
    pump(); };
  root.chfGallerySave.net.src(img, thumbUrl(id));
}
function keep(id, img) { pics.set(id, img); while (pics.size > PICS) pics.delete(pics.keys().next().value); }
function put(t, img, fade) {
  t.pic = img; img.className = fade && !still0() ? "gfade" : "";
  t.insertBefore(img, t.firstChild);
}
function bad(t) { t.pic = t.pic || true; t.classList.add("bad"); if (!t.querySelector(".gbad")) t.insertBefore(el("span", "gbad", "Not available"), t.firstChild); }
function drop(t) { if (t.pic && t.pic.stop && !t.pic.done) { t.pic.stop(); t.pic = null; } }
const still0 = () => matchMedia("(prefers-reduced-motion:reduce)").matches;

// ---- the bar: how many, a date to go to, Select; while selecting: how many are picked, Save, Share, Cancel
let job = null;                                           // saving or sharing now: {text, part, stop} or its result {text, acts}
function drawBar() {
  if (!bar) return;
  const n = L ? L.total : 0, had = document.activeElement && bar.contains(document.activeElement) ? document.activeElement.id : "";
  let h;
  if (job) h = '<span class="gsay" role="status">' + esc(job.text) + "</span>" + (job.stop ? '<button class="btn" type="button" id="gstop">Stop</button>' : "")
    + (job.acts || []).map((a, i) => '<button class="btn' + (a.main ? " primary" : "") + '" type="button" id="gact' + i + '">' + esc(a.name) + "</button>").join("")
    + (job.part != null ? '<i class="gprog" aria-hidden="true"><b style="transform:scaleX(' + job.part + ')"></b></i>' : "");
  else if (picked) h = '<span class="gsay" role="status"><b>' + picked.size + " selected</b>" + (note ? " <small>" + esc(note) + "</small>" : "") + "</span>"
    + '<button class="btn primary" type="button" id="gsave"' + (picked.size ? "" : " disabled") + '>Save</button><button class="btn" type="button" id="gshare"' + (picked.size ? "" : " disabled") + '>Share</button><button class="btn" type="button" id="gcancel">Cancel</button>';
  else h = '<span class="gsay">' + (state === "new" ? "Loading…" : state === "ok" && n ? plural(n, "photo") + (animal ? " · <b>" + esc(animalName) + "</b>" : "") : "") + "</span>"
    + (n && animal ? '<button class="btn" type="button" id="gevery2">Show all photos</button>' : "")
    + (n ? '<button class="btn gnew" type="button" id="gnew">Newest</button><button class="btn" type="button" id="gdate" aria-expanded="' + !!cal + '">Go to date</button>' + (root.chfGallerySave.net.save ? '<button class="btn" type="button" id="gsel">Select</button>' : "") : "");
  if (h !== bar.was) { bar.was = h; bar.innerHTML = h;
    if (had && $(had)) $(had).focus({preventScroll: true});
    const on = (id, f) => { if ($(id)) $(id).onclick = f; };
    on("gevery2", () => setAnimal(""));
    on("gnew", () => { closeCal(); scrollTo(0, 0); }); on("gdate", () => cal ? closeCal() : openCal()); on("gsel", () => { closeCal(); select(); });
    on("gcancel", () => unselect()); on("gsave", () => root.chfGallerySave.save([...picked.values()], jobHost)); on("gshare", () => root.chfGallerySave.share([...picked.values()], jobHost));
    on("gstop", () => job && job.stop());
    if (job && job.acts) job.acts.forEach((a, i) => on("gact" + i, a.run)); }
  bar.classList.toggle("long", !!(job ? job.acts : picked && note)); bar.classList.toggle("only", !job && !picked && !!animal && !!n);      // a phone: the words get a line of their own
  bar.hidden = !n && state !== "new" && !job && !picked;
  box.style.setProperty("--gbarh", bar.offsetHeight + "px");
}
// what gallery-save.js shows its progress and result in, for several photos: the bar, so nothing on the page is covered
const jobHost = {
  show(j) { job = j; if (j && j.part != null && bar.querySelector(".gprog") && $("gstop")) { bar.querySelector(".gsay").textContent = j.text; bar.querySelector(".gprog b").style.transform = "scaleX(" + j.part + ")"; bar.was = ""; return; } bar.was = ""; drawBar(); },
  close() { job = null; bar.was = ""; drawBar(); }, done() { job = null; bar.was = ""; if (picked) unselect(); else drawBar(); }, signedOut: () => ctx.signedOut()};

// ---- go to a date: the days with photos, a month at a time (picked, never typed)
let cal = null;
function openCal() {
  const y = -top() + sticky() + 1, d = days[dayAt(days, y, "top")].d;
  cal = {ym: (d === NONE ? (days[0].d || today()) : d).slice(0, 7), el: el("div", "gcal card")};
  cal.el.setAttribute("role", "group"); cal.el.setAttribute("aria-label", "Go to a date");
  cal.box = el("div", "gcalbox"); cal.box.appendChild(cal.el); bar.after(cal.box); drawBar(); drawCal();
  const f = cal.el.querySelector("select"); if (f) f.focus({preventScroll: true});
  const low = cal.el.getBoundingClientRect().bottom + 8 - innerHeight; if (low > 0) scrollBy(0, low);
  cal.el.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); closeCal(); if ($("gdate")) $("gdate").focus(); } });
}
function closeCal() { if (!cal) return; cal.box.remove(); cal = null; bar.was = ""; drawBar(); }
function drawCal() {
  const counts = new Map(days.filter(d => d.d !== NONE).map(d => [d.d, d.count])), yms = [...new Set([...counts.keys()].map(d => d.slice(0, 7)))];
  if (!yms.length) { cal.el.innerHTML = '<p class="note">None of these photos has a date.</p>'; return; }
  if (!yms.includes(cal.ym)) cal.ym = yms.find(m => m < cal.ym) || yms[yms.length - 1];
  const at = yms.indexOf(cal.ym), most = Math.max(...[...counts].filter(([d]) => d.startsWith(cal.ym)).map(x => x[1])), un = days[days.length - 1].d === NONE;
  const mname = m => MO[+m.slice(5) - 1] + " " + m.slice(0, 4);
  cal.el.innerHTML = '<div class="gcalh"><button class="btn" type="button" data-m="' + (yms[at + 1] || "") + '" aria-label="Earlier month with photos"' + (yms[at + 1] ? "" : " disabled") + '>‹</button><select aria-label="Month">'
    + yms.map(m => '<option value="' + m + '"' + (m === cal.ym ? " selected" : "") + ">" + mname(m) + "</option>").join("") + '</select><button class="btn" type="button" data-m="' + (yms[at - 1] || "") + '" aria-label="Later month with photos"' + (yms[at - 1] ? "" : " disabled")
    + '>›</button><button class="btn gcalx" type="button" aria-label="Close" title="Close">✕</button></div><table class="gcalt"><thead><tr>' + WD.map(w => '<th scope="col" abbr="' + w + '">' + w.slice(0, 2) + "</th>").join("") + "</tr></thead><tbody>"
    + month(cal.ym, counts).map(w => "<tr>" + w.map(c => !c ? "<td></td>" : c.n ? '<td><button type="button" data-d="' + c.d + '" class="m' + Math.min(3, 1 + Math.floor(c.n / most * 3)) + '" aria-label="' + MO[+c.d.slice(5, 7) - 1] + " " + c.dd + ", " + plural(c.n, "photo") + '"><b>' + c.dd + "</b><small>" + c.n + "</small></button></td>" : "<td><span>" + c.dd + "</span></td>").join("") + "</tr>").join("")
    + "</tbody></table>" + (un ? '<button class="btn" type="button" data-d="">Photos with no date</button>' : "");
  cal.el.querySelector("select").onchange = e => { cal.ym = e.target.value; drawCal(); cal.el.querySelector("select").focus({preventScroll: true}); };
  cal.el.querySelectorAll("[data-m]").forEach(b => b.onclick = () => { const which = b.nextElementSibling && b.nextElementSibling.tagName === "SELECT" ? 0 : 1; cal.ym = b.dataset.m; drawCal(); const n = cal.el.querySelectorAll("[data-m]")[which]; if (!n.disabled) n.focus({preventScroll: true}); });
  cal.el.querySelectorAll("[data-d]").forEach(b => b.onclick = () => { const d = b.dataset.d; closeCal(); goDay(d); });
  cal.el.querySelector(".gcalx").onclick = () => { closeCal(); if ($("gdate")) $("gdate").focus({preventScroll: true}); };
}
function goDay(d) { const x = days.find(q => q.d === d); if (!x) return; scrollBy(0, x.top + 1 - (-top() + sticky())); later();
  requestAnimationFrame(() => requestAnimationFrame(() => { const i = days.indexOf(x), s = dayEls.get(i); if (s) { const b = s.querySelector(".gt:not([disabled])"); if (b) b.focus({preventScroll: true}); } })); }

// ---- selecting
function select(first) {
  if (picked || !root.chfGallerySave.net.save) return;
  picked = new Map(); note = "";
  if (job) { if (job.stop) job.stop(); job = null; }
  history.pushState({chfGallery: "select"}, "");          // Back leaves selecting first
  box.classList.add("picking");
  if (first != null) pick([first], true); else refreshPicks();
}
function unselect(fromBack) {
  if (!picked) return;
  picked = null; note = ""; anchor = -1; box.classList.remove("picking"); refreshPicks();
  if (!fromBack && history.state && history.state.chfGallery === "select") { skipPop++; history.back(); }
}
let skipPop = 0;
function refreshPicks() {
  tiles.forEach(t => { if (picked && t.pid !== undefined) t.setAttribute("aria-pressed", picked.has(t.pid)); else t.removeAttribute("aria-pressed"); });
  dayEls.forEach((s, i) => tickDay(s.querySelector(".gtick"), days[i]));
  bar.was = ""; drawBar();
}
function tickDay(b, d) {
  const all = !!picked && d.items.length === d.count && d.items.every(p => picked.has(p.id));
  b.setAttribute("aria-pressed", all); b.setAttribute("aria-label", (all ? "Unselect all of " : "Select all of ") + dayName(d.d, today()));
}
const LEFT = n => "Up to " + LIMIT + " at once: " + plural(n, "more photo") + (n === 1 ? " isn’t" : " aren’t") + " selected.";
function pick(ns, on) {
  const ps = ns.map(known).filter(Boolean);
  note = "";
  if (on) { const by = new Map(ps.map(p => [p.id, p])), f = fits(picked, [...by.keys()]); f.add.forEach(id => picked.set(id, by.get(id))); if (f.left) note = LEFT(f.left); }
  else ps.forEach(p => picked.delete(p.id));
  refreshPicks();
}
async function pickDay(i) {
  const d = days[i];
  if (!picked) select();
  if (d.items.length === d.count && d.items.every(p => picked.has(p.id))) { pick(range(d.start, d.start + d.count - 1), false); return; }
  const mine = picked, left = LIMIT - picked.size;
  // a day not here yet: enough of it to fill the selection
  const last = Math.min(d.count, left + [...picked.values()].filter(p => (p.ts ? p.ts.slice(0, 10) : NONE) === d.d).length) - 1;
  if (last >= 0 && !d.items[last]) await photoAt(d.start + last);
  if (picked !== mine) return;
  pick(range(d.start, d.start + d.items.length - 1), true);
  const out = d.count - d.items.filter(p => picked.has(p.id)).length;
  if (out > 0) { note = LEFT(out); bar.was = ""; drawBar(); }
}
const range = (a, b) => { const o = []; for (let i = Math.min(a, b); i <= Math.max(a, b); i++) o.push(i); return o; };

let touching = false, swallow = false;
function click(e) {
  const only = !root.chfGallerySave.net.save, day = !only && e.target.closest(".gtick");
  if (day) { pickDay(+day.dataset.day); return; }
  const t = e.target.closest(".gt");
  if (!t || t.pid === undefined) return;
  if (swallow) { swallow = false; return; }
  const chk = !!e.target.closest(".gchk") && matchMedia("(hover:hover)").matches;
  if (only || !picked && !chk && !e.ctrlKey && !e.metaKey && !e.shiftKey) { closeCal(); root.chfGalleryView.open(t.n, host); return; }
  if (!picked) { select(t.n); anchor = t.n; return; }
  if (e.shiftKey && anchor >= 0) { pickRange(anchor, t.n); return; }
  pick([t.n], !picked.has(t.pid)); anchor = t.n;
}
// Shift: every photo between the two, as far as the limit goes; the ones that aren't here yet are asked for
async function pickRange(a, b) {
  const mine = picked, all = range(a, b), near = (a < b ? all : all.reverse()).slice(0, LIMIT + 1);
  for (const i of near) if (!known(i)) await photoAt(i);
  if (picked !== mine) return;
  pick(near, true);
  const out = all.length - near.filter(i => known(i) && picked.has(known(i).id)).length;
  if (out > 0) { note = LEFT(out); bar.was = ""; drawBar(); }
}
// a long press (touch) starts selecting
function press(e) {
  const t = e.target.closest(".gt");
  touching = e.pointerType === "touch"; swallow = false;
  if (!t || t.pid === undefined || !touching || picked) return;
  const x0 = e.clientX, y0 = e.clientY;
  const timer = setTimeout(() => { swallow = true; if (navigator.vibrate) navigator.vibrate(12); if (!picked) { select(t.n); anchor = t.n; } }, 420);
  const move = ev => { if (Math.hypot(ev.clientX - x0, ev.clientY - y0) > 9) clearTimeout(timer); };
  const end = () => { clearTimeout(timer); removeEventListener("pointermove", move); removeEventListener("pointerup", end); removeEventListener("pointercancel", end);
    setTimeout(() => { swallow = false; }, 60); };      // the click of this same press comes first
  addEventListener("pointermove", move); addEventListener("pointerup", end); addEventListener("pointercancel", end);
}
function keys(e) {
  const t = e.target.closest(".gt"); if (!t) return;
  const by = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -L.cols, ArrowDown: L.cols}[e.key];
  if (!by) return;
  e.preventDefault(); focusOn(Math.min(L.total - 1, Math.max(0, t.n + by)));
}
function focusOn(n) { see(n); draw(); const t = tiles.get(n); if (t) { t.disabled = false; t.focus({preventScroll: true}); } }
// photo n on the screen: scrolled to only when it isn't
function see(n) {
  const d = days[dayAt(days, n, "start")], y = d.top + place(L, n - d.start).y, a = -top() + sticky() + HEAD, b = -top() + innerHeight;
  if (y < a) scrollBy(0, y - a - 8); else if (y + L.h > b) scrollBy(0, y + L.h - b + 8);
}

// what the open photo (gallery-view.js) asks of the grid
const host = {
  total: () => L.total, known, photoAt, label, day: p => p.ts ? shortDay(p.ts.slice(0, 10)) + " · " + clockTime(p.ts) : "No date", camera: p => ctx.camName(p.camera),
  thumb: id => pics.get(id) && !pics.get(id).bad ? pics.get(id) : null, thumbUrl, url: (id, what) => G + "/" + id + "/" + what,
  signedOut: () => ctx.signedOut(), indexOf,
  // the owner's tools for "Wrong animal?" (gallery-fix.js); a photo that isn't the picked animal any more goes when it's closed
  fix: () => { const f = ctx.fix(); return f && Object.assign({}, f, {api: ctx.api, saved: () => { loadAnimals(); if (animal) stale = fixed = true; f.saved(); }}); },
  // back in the grid, where it was; only a photo swiped to that is off the screen is scrolled to
  closed(n) { see(n); draw(); const t = tiles.get(n); if (t) t.focus({preventScroll: true}); if (stale) { stale = false; load(true).then(() => { if (fell()) focusOn(Math.min(n, L.total - 1)); }); } later(); }};
// the list came again and the photo the keyboard was on is gone or drawn anew
const fell = () => shown && L && L.total > 0 && document.activeElement === document.body && !root.chfGalleryView.isOpen();
let stale = false;                                        // photos came in while one was open: the days are asked for when it closes

addEventListener("popstate", () => {
  if (skipPop) { skipPop--; return; }
  if (root.chfGalleryView && root.chfGalleryView.isOpen()) { if (root.chfGalleryFix.isOpen()) root.chfGalleryFix.close(true); else root.chfGalleryView.close(true); return; }
  if (picked) unselect(true);
});
document.addEventListener("keydown", e => { if (!shown || e.key !== "Escape" || (root.chfGalleryView && root.chfGalleryView.isOpen())) return; if (cal) closeCal(); else if (picked) unselect(); });

// ctx: {api, cameras() -> ids or null for all, camName(id), today() -> YYYY-MM-DD, allCameras(), signedOut(),
//   fix() -> null for a share key, else {words, checked, fixedLabels, saved()}: the Season log's own}
function show(c) {
  ctx = c;
  if (!box) build();
  shown = true; history.scrollRestoration = "manual"; widen();
  const f = filter(), same = f === FILTER && state === "ok"; FILTER = f;
  if (!same) { days = []; L = null; state = "new"; relayout(); }
  else if (Math.abs(widthNow() - L.width) > .5) relayout();
  scrollTo(0, lastY = same ? scrollWas : 0); lastT = 0; draw();
  load(true);
}
function hide() {
  if (!shown) return;
  scrollWas = lastY; shown = false;                       // (scrollY is 0 already: this page is hidden)
  history.scrollRestoration = "auto";
  closeCal();
  if (root.chfGalleryView) root.chfGalleryView.gone();
  if (picked) unselect(true);
  tiles.forEach(drop);
}
// new photos came in, or another camera or animal was picked: the days again (another camera: at the same date)
function refresh() {
  if (!shown) return;
  const f = filter();
  if (f === FILTER) { if (root.chfGalleryView.isOpen()) stale = true; else load(true); return; }
  FILTER = f; root.chfGalleryView.gone(); if (picked) unselect(); closeCal();
  moving = true; load(false);
}
root.chfGallery = Object.assign(pure, {show, hide, refresh, skipBack: () => { skipPop++; }});
})(typeof window === "undefined" ? globalThis : window);
