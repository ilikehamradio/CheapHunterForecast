// CheapHunter Forecast web app. Plain JS, no build step, no external requests.
// The report views are a port of the DeerCam report (its report.py), fed live from the server.
(function () {
"use strict";
const H = 3600e3, DAY = 24 * H, MON = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
  MO = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const pad = n => String(n).padStart(2, "0"), $ = id => document.getElementById(id);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const store = {get(k) { try { return localStorage.getItem("chf-" + k); } catch (e) { return null; } },
  set(k, v) { try { localStorage.setItem("chf-" + k, v); } catch (e) { /* private mode */ } }};
// Times are the server's local wall-clock values, held as UTC millis so the browser's own zone never interferes.
function pt(s) { const [d, t] = s.split("T"); const [y, m, dd] = d.split("-").map(Number);
  const [hh, mm] = (t || "0:0").split(":").map(Number); return Date.UTC(y, m - 1, dd, hh || 0, mm || 0); }
const iso = t => new Date(t).toISOString().slice(0, 10);
const hkey = t => new Date(t).toISOString().slice(0, 13);
const dow = t => (new Date(t).getUTCDay() + 6) % 7;
const fmtDay = t => { const d = new Date(t); return MON[dow(t)] + " " + MO[d.getUTCMonth()] + " " + d.getUTCDate(); };
const ampm = h => ((h % 12) || 12) + (h < 12 ? "am" : "pm");
const hlab = h => ((h % 12) || 12) + (h < 12 ? "a" : "p");
// a heat grid's axis titles: the row axis in the corner, the column axis over its columns (n of them)
const axisRow = (rowT, colT, n, rest) => '<tr class="axr"><th class="axt">' + rowT + ' ↓</th><th class="axt" colspan="' + n + '">' + colT + " →</th>" + (rest ? '<th colspan="' + rest + '"></th>' : "") + "</tr>";
// "7:10 AM", as in the CheapHunter app
const clock = t => { const d = new Date(t); const h = d.getUTCHours(), m = d.getUTCMinutes(); return ((h % 12) || 12) + ":" + pad(m) + (h < 12 ? " AM" : " PM"); };
const longTime = s => { const t = pt(s); return fmtDay(t) + " · " + clock(t); };

// ------------------------------------------------------------------ server
// every request goes through chfToast.send (toast.js): a change toasts its outcome, opts.ok names the success.
// The shared view reads through guest.js instead (the key in a header, share routes only) and never toasts.
function api(path, opts) {
  opts = opts || {};
  if (GUEST) return guestGet(path, opts);
  return window.chfToast.send(path, {...opts, onResponse: r => {
    if (r.status === 401) { showLogin(); const e = new Error("signed out"); e.toasted = true; throw e; }
    if (r.status === 503 && !TOAST.isBusy(r) && !path.startsWith("web/api/setup")) { location.href = "setup"; const e = new Error("setup not finished"); e.toasted = true; throw e; }
  }});
}
async function guestGet(path, opts) {
  if (opts.method && opts.method !== "GET") throw new Error("the shared view is read-only");
  try { return await GUEST.get(path); } catch (e) { if (e instanceof GUEST.Gone) GUEST.signOut(e.message); throw e; }
}
const TOAST = window.chfToast, sub = e => TOAST.submitter(e);
// an error the request didn't toast already (a reload after a save, say): toast it now
const oops = err => { if (err && !err.toasted && err.message !== "signed out") TOAST.err(err.message); };
const thumb = pid => "web/api/photos/" + pid + "/thumb?v=4";   // v=4: no hidden details from the file (photocache.VERSION)
const full = pid => "web/api/photos/" + pid;

let S = null, F = null, ST = null, CFG = null, LOADED_AT = null, photoCheck = null;
// GUEST: the shared view (guest.js's context: the key's whoami as GUEST.me, its fetches), or null for the owner.
// The page is the same; guest mode leaves out of the DOM what the key can't see or the owner alone may do.
let GUEST = null;
// (Patterns come with the season log on a Standard key; on a Privileged one they're a choice of their own.)
const can = s => !GUEST || (GUEST.me.scopes || []).includes(s) || (s === "patterns" && GUEST.me.tier !== "privileged" && can("activity"));
let animal = "deer_all", night = store.get("night") === "1", selDay = null;   // every page load starts at All deer; the pick lasts for the visit only
// the Season log's day panel: dayPicked once a day is clicked on the calendar or an animal is picked (until then the
// page picks the newest day with a visit; dayAuto says which: "today" or "latest"). logAnimal is the season log's own
// pick under "Animals spotted" ("all", or one animal), apart from the animal picker at the top: the calendar's numbers,
// its sentence and colors, the day below and the ranges follow it, and it stays through other days, months and ranges.
let dayPicked = false, dayAuto = "", logAnimal = "all", logAnimalName = "", chipsOpen = false;
const galleryShown = chfPlain.bare();          // by animal group (a label: never a plain object, see plain.js)

// "now" in the server's time zone, as wall-clock UTC millis
function nowT() {
  const tz = (S && S.tz) || undefined;
  const p = {}; new Intl.DateTimeFormat("en-US", {timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit",
    day: "2-digit", hour: "2-digit", minute: "2-digit"}).formatToParts(new Date()).forEach(x => p[x.type] = x.value);
  return Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour % 24, +p.minute);
}
const today = () => { const n = nowT(); return n - n % DAY; };

// ------------------------------------------------------------------ helpers from the season data
// D: one property's days (default: the focus property's, S.days); fd: one property's feeder (default S.feeder).
const day = (d, D) => ((D || S.days)[d] || [0, null, null, null, null, null, null, null, ""]);
function sunOf(t, D) { const d = day(iso(t), D); if (!d[6]) return null; return [pt(iso(t) + "T" + d[6]), pt(iso(t) + "T" + d[7])]; }
function shoot(t, D) { // the clock hour t..t+1 is inside sunrise-30 min .. sunset+30 min (by its middle)
  const s = sunOf(t, D); const mid = t + 30 * 60e3; const h = new Date(t).getUTCHours();
  if (!s) return h >= 6 && h < 18; return mid >= s[0] - 30 * 60e3 && mid <= s[1] + 30 * 60e3; }
let PEOPLE = [];
const AF = fd => { fd = fd === undefined ? S.feeder : fd; return (fd && fd.enabled && fd.times && fd.times.length) ? fd : null; };
const AUTO = fd => AF(fd) && AF(fd).since ? pt(AF(fd).since + "T00:00") : null;
const DROPS = fd => AF(fd) ? AF(fd).times.map(x => { const [h, m] = x.split(":").map(Number); return h * 60 + (m || 0); }).sort((a, b) => a - b) : [];
const dropHour = (t, fd) => AF(fd) && (AUTO(fd) === null || t >= AUTO(fd) - DAY) && DROPS(fd).some(m => Math.floor(m / 60) === new Date(t).getUTCHours());
const dropTxt = fd => DROPS(fd).map(m => ampm(Math.floor(m / 60)).replace(/(am|pm)$/, (m % 60 ? ":" + pad(m % 60) : "") + "$1")).join(" · ");
function rate(r) { return r >= 1.5 ? ["much better than usual", "r5"] : r >= 1.15 ? ["better than usual", "r4"] : r > 0.87 ? ["about usual", "r3"] :
  r > 0.67 ? ["worse than usual", "r2"] : ["much worse than usual", "r1"]; }
const qOfRatio = r => r < 0.6 ? 1 : r < 0.87 ? 2 : r < 1.15 ? 3 : r < 2 ? 4 : 5;
const camName = c => { const x = S.cameras.find(k => k.camera === c); return x ? x.name : c; };
// cameras and properties by the names people see, numbers in order: 9, 18, 27 (not 18, 27, 9)
const natCmp = (a, b) => String(a).localeCompare(String(b), undefined, {numeric: true, sensitivity: "base"});
const byName = list => (list || []).slice().sort((a, b) => natCmp(a.name, b.name) || natCmp(a.camera || a.property_id, b.camera || b.property_id));
const propName = id => { const x = (S.properties || []).find(p => p.property_id === +id); return x ? x.name : "Property " + id; };
const manyProps = () => (S.properties || []).length > 1;
const checked = src => src !== "model" && src !== "zero-shot";
const groupsAll = () => { const g = S.groups.slice(); if (F && F.animals) Object.keys(F.animals).forEach(k => { if (!g.includes(k)) g.push(k); }); return g; };
const DEER_KINDS = ["buck", "doe", "fawn", "deer"];
const nameOf = g => (S.names[g] || (F && F.animals[g] && F.animals[g].name) || g);

// ------------------------------------------------------------------ camera selection
// SEL: null = every camera, or {properties: [ids], cameras: [ids]}: the union of every camera on those properties
// (including ones added later) and those cameras. The server resolves it; this only picks and remembers it.
let SEL = null;   // read when the page starts (readSel): the owner's and the shared view's are kept apart
const selQuery = () => !SEL ? "" : [SEL.cameras.length ? "cameras=" + SEL.cameras.map(encodeURIComponent).join(",") : "",
  SEL.properties.length ? "properties=" + SEL.properties.join(",") : ""].filter(Boolean).join("&");
const SEL_SLOT = () => GUEST ? "guest-sel" : "sel";
function readSel() { try { const v = JSON.parse(store.get(SEL_SLOT())); return v && (v.properties || v.cameras) ? {properties: v.properties || [], cameras: v.cameras || []} : null; } catch (e) { return null; } }
function setSel(v) { SEL = v; store.set(SEL_SLOT(), v ? JSON.stringify(v) : ""); }
const propsWithCams = () => (S.properties || []).filter(p => S.cameras.some(c => c.property_id === p.property_id));
const camsOf = pid => S.cameras.filter(c => c.property_id === pid);
function selValue() {
  if (!SEL) return "all";
  if (SEL.properties.length === 1 && !SEL.cameras.length) return "p:" + SEL.properties[0];
  if (SEL.cameras.length === 1 && !SEL.properties.length) return "c:" + SEL.cameras[0];
  return "custom";
}
function selLabel() { // what the page shows, for the title when there are several properties
  const v = selValue(), sel = S.selection || {};
  if (v === "all") { const lim = GUEST && GUEST.me.properties;   // a share key limited to one property names it
    return lim && lim.length === 1 ? propName(lim[0]) : propsWithCams().length > 1 ? "All properties" : "All cameras"; }
  if (v.startsWith("p:")) return propName(v.slice(2));
  if (v.startsWith("c:")) { const c = S.cameras.find(x => x.camera === v.slice(2)); return c ? c.name + (propsWithCams().length > 1 ? " · " + propName(c.property_id) : "") : null; }
  const n = (sel.cameras || []).length, np = (sel.properties || []).length;
  return n + " camera" + (n === 1 ? "" : "s") + (np > 1 ? " at " + np + " properties" : "");
}
// the page's one "Cameras:" picker (in the tab bar): everything, each property, each camera, a custom set. The whole
// page follows it: the best sits, the week grid (its heading names the place), the Season log, Patterns, Photos.
function selOptions() {
  const PW = propsWithCams(), multi = PW.length > 1, cur = selValue();
  const opt = (v, l, full) => '<option value="' + esc(v) + '"' + (v === cur ? " selected" : "") + (full ? ' title="' + esc(full) + '"' : "") + ">" + l + "</option>";
  let o = opt("all", multi ? "All properties" : "All cameras");
  PW.forEach(p => { if (multi) o += opt("p:" + p.property_id, esc(p.name) + " (all cameras)", p.name);
    camsOf(p.property_id).forEach(c => { o += opt("c:" + c.camera, (multi ? "\u2003" : "") + esc(c.name), c.name); }); });
  return o + opt("custom", cur === "custom" ? "Custom: " + esc(selLabel()) : "Custom…");
}
function selChange(v) {
  if (v === "custom") { openCustom(); return; }
  $("selcustom").hidden = true;
  setSel(v === "all" ? null : v[0] === "p" ? {properties: [+v.slice(2)], cameras: []} : {properties: [], cameras: [v.slice(2)]});
  window.chfGallery.refresh();   // at once: the rest of the page follows when it's here
  reload().catch(err => alert(err.message));
}
function renderSelPicker() {
  const box = $("selbox"), PW = propsWithCams(), multi = PW.length > 1;
  box.hidden = S.cameras.length < 2;   // one property: "All cameras" plus each camera, no property level
  if (box.hidden) { $("selcustom").hidden = true;
    if (SEL) { setSel(null); reload().catch(() => {}); }   // e.g. down to one camera
    return; }
  if (!multi && SEL && SEL.properties.length) { setSel(null); reload().catch(() => {}); return; }   // no property level here
  morph(box, '<label class="selpick"><span class="selword">Cameras:</span><select id="selpick" aria-label="Cameras (the whole page follows this)">' + selOptions() + "</select></label>");
  $("selpick").onchange = e => selChange(e.target.value);
}
function openCustom() { // a checkbox tree: checking a property checks its cameras
  const box = $("selcustom"), PW = propsWithCams(), multi = PW.length > 1, sel = new Set((S.selection || {}).cameras || []);
  box.innerHTML = "<h4>Choose cameras</h4>" + PW.map(p => '<div class="seltree">' + (multi ? '<label class="ck" title="' + esc(p.name) + '"><input type="checkbox" data-p="' + p.property_id + '"> <b class="nm">' + esc(p.name) + "</b></label>" : "")
      + '<div class="' + (multi ? "ind" : "") + '">' + camsOf(p.property_id).map(c => '<label class="ck" title="' + esc(c.name) + '"><input type="checkbox" data-c="' + esc(c.camera) + '" data-cp="' + p.property_id + '"' + (sel.has(c.camera) ? " checked" : "") + '> <span class="nm">' + esc(c.name) + "</span></label>").join(" ") + "</div></div>").join("")
    + '<div class="row"><button class="btn primary" type="button" id="selapply">Show</button><button class="btn" type="button" id="selcancel">Cancel</button><span class="msg"></span></div>';
  box.hidden = false;
  const cams = p => [...box.querySelectorAll('[data-cp="' + p + '"]')];
  const sync = () => box.querySelectorAll("[data-p]").forEach(x => { const cs = cams(x.dataset.p), n = cs.filter(c => c.checked).length;
    x.checked = n === cs.length; x.indeterminate = n > 0 && n < cs.length; });
  box.querySelectorAll("[data-p]").forEach(x => x.onchange = () => { cams(x.dataset.p).forEach(c => c.checked = x.checked); sync(); });
  box.querySelectorAll("[data-c]").forEach(x => x.onchange = sync); sync();
  const first = box.querySelector("input"); if (first) first.focus({preventScroll: true});
  window.chfPlain.showIfHidden(box);   // the picker stays at the top while scrolling; the chooser is under it
  $("selcancel").onclick = () => { box.hidden = true; renderSelPicker(); };
  $("selapply").onclick = () => {
    const props = [], cs = [];
    PW.forEach(p => { const all = cams(p.property_id), on = all.filter(c => c.checked);
      if (multi && on.length === all.length) props.push(p.property_id); else on.forEach(c => cs.push(c.dataset.c)); });
    if (!props.length && !cs.length) { const m = box.querySelector(".msg"); m.className = "msg err"; m.textContent = "Check at least one camera."; return; }
    const everything = (multi ? props.length === PW.length : cs.length === S.cameras.length);
    setSel(everything ? null : {properties: props, cameras: cs}); box.hidden = true; window.chfGallery.refresh();
    reload().catch(err => alert(err.message)); };
}

// ------------------------------------------------------------------ animal picker
function picker() {
  const all = groupsAll(), main = all.filter(g => ["buck", "doe", "deer_all"].includes(g)), more = all.filter(g => !main.includes(g));
  return '<div class="seg" role="group" aria-label="Animal">' + main.map(g => '<button type="button" data-a="' + esc(g) + '" aria-pressed="' + (g === animal) + '">' + esc(nameOf(g)) + "</button>").join("")
    + (more.length ? '<select id="more" aria-label="Other animals"><option value="">More…</option>' + more.map(g => '<option value="' + esc(g) + '"' + (g === animal ? " selected" : "") + ">" + esc(nameOf(g)) + "</option>").join("") + "</select>" : "") + "</div>";
}
function bindPicker(root) {
  root.querySelectorAll("[data-a]").forEach(b => b.onclick = () => setAnimal(b.dataset.a));
  const m = root.querySelector("#more"); if (m) m.onchange = () => { if (m.value) setAnimal(m.value); };
}
function setAnimal(a) { animal = a; renderReport(); }

// ------------------------------------------------------------------ today
function renderToday() {
  const n = nowT(), td = today(), s = sunOf(td), d = day(iso(td));
  const last = S.newest ? pt(S.newest + "T12:00") : null, stale = last === null ? null : Math.floor((td - last) / DAY);
  const at = (S.selection && S.selection.properties.length > 1) ? " · " + esc(propName(S.focus_property)) : "";
  let h = '<div class="sbar"><div class="pick">' + picker() + "</div>"
    + '<div class="stat"><div class="k">Today' + at + '</div><div class="v">' + fmtDay(td) + '</div><div class="s">' + (s ? "Sunrise " + clock(s[0]) + " · sunset " + clock(s[1]) : GUEST ? "no sun times here" : '<a href="#settings/location">Set your location for sun times</a>') + "</div></div>"
    + (s ? '<div class="stat"><div class="k">Shooting light (approx.)</div><div class="v">' + clock(s[0] - 30 * 60e3) + " – " + clock(s[1] + 30 * 60e3) + '</div><div class="s">verify with your state</div></div>' : "")
    + '<div class="stat"><div class="k">Moon</div><div class="v">' + esc(d[8] || "") + '</div><div class="s">tonight</div></div>';
  if (DROPS().length) {
    const mins = Math.floor((n - td) / 60e3); let nx = DROPS().find(m => m > mins); if (nx === undefined) nx = DROPS()[0] + 1440;
    const dm = nx - mins;
    h += '<div class="stat"><div class="k">Feeder' + at + '</div><div class="v">' + dropTxt() + '</div><div class="s">' + (AF().seconds ? "spins " + AF().seconds + " s · " : "") + "next drop in " + (dm >= 60 ? Math.floor(dm / 60) + " h " : "") + (dm % 60) + " min</div></div>";
  }
  if (can("activity")) h += '<div class="stat"><div class="k">Newest photo</div><div class="v">' + (last === null ? "none yet" : fmtDay(last)) + '</div><div class="s">'
    + (stale === null ? "" : stale > 3 ? stale + " days old" + (GUEST ? "" : ": pull the cards to update") : "up to date") + "</div></div>";
  h += "</div>";
  morph($("today"), h); bindPicker($("today"));
}

// ------------------------------------------------------------------ this week
const hourMap = hs => { const W = {}; (hs || []).forEach(h => W[h.ts.slice(0, 13)] = h); return W; };
// one hour's weather in plain words ("27°F · cloudy · light wind"; plain.js weatherWords, shared with the grid's bubble)
function wxText(t, W, sep) {
  W = W || (F && F._hours); return window.chfPlain.weatherWords(W && W[hkey(t)]).join(sep || " · ");
}
// One property's week: c = {pid, name, P: the animal's hourly odds, W: weather by hour, D: days (sun), fd: feeder}.
function weekCtxs(m) {
  const blocks = (F && F.properties) || [];
  const one = blocks[0] && S.week && S.week[blocks[0].property_id];   // the forecast's own property, not the season's focus
  if (blocks.length < 2) return [{pid: null, name: blocks[0] ? blocks[0].name || "" : "", P: m.hours || [], W: F._hours, D: one || S.days, fd: S.feeder}];
  return blocks.map(b => ({pid: b.property_id, name: b.name, P: (b.animals[animal] || {}).hours || [], W: hourMap(b.hours),
    D: (S.week && S.week[b.property_id]) || S.days, fd: S.feeders && S.feeders[b.property_id] !== undefined ? S.feeders[b.property_id] : null}));
}
// an hour's chance. Without a percentage (p null: the forecast's self-check hasn't found its percentages reliable
// yet) it's worked back from the hour's "times better than usual" (ratio = (p / usual) ^ ratio_power), so the colors
// and best sits still work; no number is shown for it (pctOk)
const hourP = (x, m) => x.p != null ? x.p : x.ratio != null && m.usual ? m.usual * Math.pow(x.ratio, 1 / (m.ratio_power || 1)) : undefined;
const pctOk = m => m.show_pct !== false;
// a best sit's percentage as shown, or "" for none: the server's own pct for its window (null while its check hasn't
// found the percentages reliable); an older server's windows-less sits: the chance worked out here, capped at 99
const pctWhole = n => typeof n === "number" && Number.isInteger(n) && n >= 1 && n <= 99 ? String(n) : "";
const sitPct = (m, p, w) => {
  if (!pctOk(m)) return "";
  // only a whole 1..99 from the server is a percentage (never "150%", "-3%", "53.7%", "0%" or text); junk means none
  if (w && w.pct !== undefined) return pctWhole(w.pct);
  // an older server without pct (and windows-less sits): from p (0..1), capped at 1..99, the same as the app
  const q = w ? w.p : p;
  return typeof q === "number" && q >= 0 && q <= 1 ? String(Math.min(99, Math.max(1, Math.round(100 * q)))) : "";
};
// the server's first check against the photos is still running (a % may come in a minute), not "too little data"
const pctPending = m => !!(F && F.self_check && F.self_check.pending) || /^Checking/.test((m && m.pct_note) || "");
// a sit's two hours, short: "7–9am" ("11am–1pm" across noon), so the day and time fit one line on a phone
const sitHours = h => { const a = ampm(h), b = ampm((h + 2) % 24); return a.slice(-2) === b.slice(-2) ? a.slice(0, -2) + "–" + b : a + "–" + b; };
const NO_PCT = "No % yet. The comparison with usual still holds.";
// why a card has no %, in a few words: the server's pct_reason (older servers: from the note)
const noPctLabel = (m, w) => {
  // no location: the real cause, before "Checking…" (the check can't pass without one). The card's own reason when
  // the server sends one (w.pct_reason): with several properties, only a card at a property that has no location
  // says "Location needed"
  const r = w && w.pct_reason ? w.pct_reason : m && m.pct_reason === "no_location" ? "no_location" : (F && F.self_check && F.self_check.pending) ? "checking" : (m && m.pct_reason) || (pctPending(m) ? "checking" : /reliable/.test((m && m.pct_note) || "") ? "not_reliable" : "more_weeks");
  // part: the forecast passed its check, and a % is shown for all the cameras together only (the note says so)
  return r === "no_location" ? "Location needed" : r === "checking" ? "Checking…" : r === "part" ? "All cameras only" : r === "not_reliable" ? "Not reliable yet" : "More weeks needed";
};
// a sit's past record when it makes sense (whole numbers, 0 <= hits <= days, at least one day), else "": "4 of 12".
// It counts past DAYS the cameras ran through those hours this season, not the user's own sits
const sitRecord = w => w && Number.isInteger(w.record_hits) && Number.isInteger(w.record_sits) && w.record_sits > 0 && w.record_sits <= 9999 && w.record_hits >= 0 && w.record_hits <= w.record_sits ? w.record_hits + " of " + w.record_sits : "";
// the server's honest range, only when it sends both ends (whole percents, 1..99, low under high; "0–100" says nothing): [lo, hi] or null
const rangeOf = w => { if (!w || !Number.isFinite(w.pct_low) || !Number.isFinite(w.pct_high)) return null;
  const lo = Math.round(w.pct_low), hi = Math.round(w.pct_high); return lo >= 1 && hi <= 99 && lo < hi ? [lo, hi] : null; };
const sitRange = w => { const r = rangeOf(w); return r ? "about " + r[0] + "–" + r[1] + "%" : ""; };
// what a sit's record counts (newer servers): "recent" the last 4 weeks, "season" the whole season, else null
const recPeriod = w => w && (w.record_period === "recent" || w.record_period === "season") ? w.record_period : null;
// the whole-season count, small under a last-4-weeks record ("36 of 85 this season"), when it makes sense; else ""
// (not when it's the same days as the big number: a season no longer than 4 weeks would say it twice)
const seasonLine = w => recPeriod(w) === "recent" && !(w.season_hits === w.record_hits && w.season_sits === w.record_sits) && Number.isInteger(w.season_hits) && Number.isInteger(w.season_sits) && w.season_sits > 0 && w.season_sits <= 9999 && w.season_hits >= 0 && w.season_hits <= w.season_sits ? w.season_hits + " of " + w.season_sits : "";
const THRU_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// "Dec 19" from the server's YYYY-MM-DD, or "" for anything that isn't a real date
const thruLabel = d => { const x = typeof d === "string" && /^(\d{4})-(\d{2})-(\d{2})$/.exec(d); if (!x) return "";
  const t = new Date(+x[1], +x[2] - 1, +x[3]); return t.getMonth() === +x[2] - 1 && t.getDate() === +x[3] ? THRU_MON[t.getMonth()] + " " + t.getDate() : ""; };
// the one plain note under the cards when any leads with the last 4 weeks (the app's recentNote, word for word). Tests
// on real photos found every simple count misses the next week by about 2 days of 7: never worded as a chance
const recentNote = ws => { const r = ws.filter(w => recPeriod(w) === "recent" && sitRecord(w)); if (!r.length) return "";
  const d = [...new Set(r.map(w => w.record_through).filter(thruLabel))].sort();
  const thru = !d.length ? "" : d.length === 1 ? ", through " + thruLabel(d[0]) : ", through " + thruLabel(d[0]) + "–" + thruLabel(d[d.length - 1]);
  return "Day counts are what your cameras saw in the last 4 weeks" + thru + ", not next week’s odds."; };
// a sit's past record in full, or why it has none, for the note under the cards: text only
const recNote = w => { for (const t of [w && w.record_basis, w && w.record_reason]) if (typeof t === "string" && t.trim()) return t.trim(); return ""; };
// what the record counts, under it: "days deer came", "days a buck came", "days an animal came"
const recWho = g => { const n = String(nameOf(g) || "").toLowerCase();
  return g === "any" ? "days an animal came" : /deer/.test(g + " " + n) ? "days deer came" : "days " + (/^[aeiou]/.test(n) ? "an " : "a ") + n + " came"; };
// a card's right column. THE RULE (the same in the app's BestSitCard, and in docs/api.md): the card follows the
// server's `headline`. "reason" shows the reason. "record" tries the record, then the %, then the range; "pct" (and an
// older server's none or an unknown kind) tries the %, then the record, then the range. A kind whose numbers are
// unusable falls through to the next; nothing usable left shows the reason. A reason and a number never share the column.
// pct: a big % with "seen 4 of 12 past days" small under it; record: a big "4 of 12" with what it counts and the range
// small under it; range: a big "15–43%" with "rough chance"; reason: the short reason. Everything shown is escaped.
const chanceKind = (m, p, w) => {
  const ok = {pct: !!sitPct(m, p, w), record: !!sitRecord(w), range: !!rangeOf(w)}, hd = w && w.headline;
  return hd === "reason" ? "reason" : (hd === "record" ? ["record", "pct", "range"] : ["pct", "record", "range"]).find(k => ok[k]) || "reason";
};
// a wider column for a three-digit record and for a range headline, so neither spills into the gap
const chanceWide = (m, p, w) => { const k = chanceKind(m, p, w); return k === "range" || (k !== "reason" && !!sitRecord(w) && (w.record_sits >= 100 || (!!seasonLine(w) && w.season_sits >= 100))); };
const chanceCol = (m, p, w, g) => {
  const pc = sitPct(m, p, w), rec = sitRecord(w), rg = rangeOf(w), kind = chanceKind(m, p, w);
  if (kind === "pct") return "<b>" + esc(pc) + '%</b><span class="vh"> chance of a visit</span>' + (rec ? '<span class="small wrap"><span class="nw">seen ' + esc(rec) + '</span> <span class="nw">past days</span></span>' : "");
  // newer servers: the last 4 weeks big with the season small under it (the range gives way to it: three short lines at
  // most), or the season big with "this season" in the caption, never called 4 weeks
  if (kind === "record") { const sl = seasonLine(w);
    return '<b class="rec' + (w.record_sits >= 100 ? " wide" : "") + '">' + esc(rec) + '</b><span class="cap">' + esc(recWho(g)) + (recPeriod(w) === "season" ? " this season" : "") + "</span>"
      + (sl ? '<span class="small wrap season"><span class="nw">' + esc(sl) + '</span> <span class="nw">this season</span></span>' : rg ? '<span class="small">' + esc(sitRange(w)) + "</span>" : ""); }
  if (kind === "range") return '<b class="rec">' + rg[0] + "–" + rg[1] + '%</b><span class="cap">rough chance</span>';
  return '<b class="nodata">' + esc(noPctLabel(m, w)) + '</b><span class="vh"> for a percentage.</span>';
};
// no location for sun times and weather, in plain words with the way to fix it (the owner: a button to the card;
// a shared view: who can fix it)
const LOC_FIX = "Set your cameras’ location in Settings → Location & time for sunrise, sunset and weather.";
const locFixHtml = () => GUEST ? "The owner hasn’t set the cameras’ location yet, so there are no sunrise, sunset or weather times."
  : esc(LOC_FIX) + ' <a class="btn bannerbtn" href="#settings/location">Set the location</a>';
// the reason there's no % under the cards and the grid
// (several properties and only some without a location: the server's note names them, and the owner gets the button)
// The owner already has it at the top of the page (the banner names the properties and has the button): said once,
// so here it's only why there's no % (and, from the server's note, where one can be seen meanwhile)
const locBanner = () => !GUEST && !!S && !S.location_set;
const pctNoteHtml = m => m && m.pct_reason === "no_location"
  ? (locBanner() ? esc("No % until " + (/^No location for /.test(m.pct_note || "") ? "that location is" : "the location is") + " set"
      + ((/; (pick .+? so far)/.exec(m.pct_note || "") || [])[1] ? "; " + /; (pick .+? so far)/.exec(m.pct_note)[1] : "") + ".")
    : !GUEST && m.pct_note && /^No location for /.test(m.pct_note) ? esc(m.pct_note) + ' <a class="btn bannerbtn" href="#settings/location">Set the location</a>' : locFixHtml())
  : esc((m && m.pct_note) || NO_PCT);
// a camera's card hasn't been pulled: the day the forecast is checked through and whose newer photos wait, in the
// server's words (fit_note; none when every camera's photos are in)
// For the owner, what to do when that card will never come (fit_hint; a shared view doesn't get it), with the way
// to the visit log
const fitNoteHtml = () => F && F.fit_note ? '<p class="note fitnote">' + esc(F.fit_note)
  + (!GUEST && F.fit_hint ? " " + esc(F.fit_hint) + ' <a class="btn bannerbtn" href="#settings/cameras">Log it</a>' : "") + "</p>" : "";
// a camera whose newest photos aren't in: its name and the day of its newest one, beside the counts (behind_note; the
// owner's only)
const behindHtml = () => !GUEST && F && typeof F.behind_note === "string" && F.behind_note ? '<p class="note behindnote">' + esc(F.behind_note) + "</p>" : "";
// "times better than usual" of a chance p against usual, shrunk as the server's self-check found (ratio_power)
const timesUsual = (p, u, m) => Math.pow(p / u, (m && m.ratio_power) || 1);
function weekHours(c, m) {
  const P = {}, td = today(), n = nowT(), hrs = []; c.P.forEach(x => P[x.ts.slice(0, 13)] = hourP(x, m));
  for (let d = 0; d < 7; d++) for (let h = 0; h < 24; h++) {
    const t = td + d * DAY + h * H, p = P[hkey(t)];
    hrs.push({t, p: p === undefined ? null : p, ok: shoot(t, c.D) && shoot(t + H, c.D), past: t + H <= n});
  }
  return hrs;
}
// the 2 hours are linked (k, the server's sit_k: a visit in one hour makes one in the next less likely when below 1)
function bestSits(hrs, k) { // the best non-overlapping 2-hour sits at one property: [[p, index of first hour], ...]
  const cand = [];
  k = k || 1;
  for (let i = 0; i + 1 < hrs.length; i++) { const a = hrs[i], b = hrs[i + 1];
    if (a.past || a.p === null || b.p === null || (!night && !(a.ok && b.ok))) continue; cand.push([1 - (1 - a.p) * (1 - Math.min(1, k * b.p)), i]); }
  cand.sort((x, y) => y[0] - x[0]); const used = new Set(), top = [];
  for (const [p, i] of cand) { if (used.has(i) || used.has(i + 1) || used.has(i - 1)) continue; used.add(i); used.add(i + 1); top.push([p, i]); if (top.length >= 3) break; }
  return top;
}
// The server's best sits for the animal (top-level windows, best first, each naming its property), as
// [rank value, index of the first hour, the property's week, the window]: the ones whose first hour hasn't ended, top
// 3. null for an older server whose windows have no ratio (then they're worked out here, bestSits).
function serverSits(m, weeks) {
  const ws = m.windows || [];
  if (!ws.length || ws.some(w => typeof w.ratio !== "number")) return null;
  const out = [];
  for (const w of ws) {
    const x = weeks.find(y => y.c.pid === null || y.c.pid === w.property_id); if (!x) continue;
    const i = x.hrs.findIndex(h => hkey(h.t) === w.start.slice(0, 13));
    if (i < 0 || i + 1 >= x.hrs.length || x.hrs[i].past) continue;
    out.push([w.p != null ? w.p : w.ratio, i, x, w]);
    if (out.length >= 3) break;
  }
  return out;
}
let weekProp = null;   // the property the week grid shows when the selection spans several
let weekFacts = null;  // what an opened day shows when the page has counts (renderFactDay); null: the grid's hours
let partOpen = null;   // the part of the day whose words are open
const FACTS_LEAD = "What the cameras saw lately, counted from their photos, and the week’s weather. A guide, not a promise, and not legal advice:";
const WEEK_LEAD = $("weeklead") ? $("weeklead").innerHTML : "";
// what the cameras saw, as plain counts (a newer server; deertimes.js), in place of the best sits and the week grid:
// the parts of the day, the last 14 days' visits, then the coming days' weather and light. m: the animal's block (one
// of F.skipped has the counts without hourly numbers). A day opens its hours in the list's place (renderWeekDay)
function renderFacts(m) {
  const T = window.chfTimes, name = nameOf(animal), ctxs = weekCtxs(m), multi = ctxs.length > 1, rows = T.parts(m.odds);
  if (multi && !ctxs.some(c => c.pid === weekProp)) { const p = rows.find(r => ctxs.some(c => c.pid === r.pid)); weekProp = p ? p.pid : ctxs[0].pid; }
  const c = multi ? ctxs.find(x => x.pid === weekProp) : ctxs[0];
  const own = multi ? F.properties.find(p => p.property_id === c.pid) : null, days = own && own.animals && own.animals[animal] && Array.isArray(own.animals[animal].days) ? own.animals[animal].days : m.days;
  // only a key that may see when animals came gets the chart (the server leaves it out too)
  const draw = can("activity") ? T.chart(m.recent, name) : null, list = T.week(days, nowT());
  const paint = () => {
    morph($("best"), "<h3>" + esc(T.title(name)) + '</h3><div class="card nopad facts1">' + T.movingHtml(m, rows, partOpen, multi, name) + "</div>" + behindHtml()
      + (draw ? "<h3>" + esc(T.timesTitle(name)) + '</h3><div class="card nopad facts1">' + T.chartHtml(draw, name, T.lastDaylight(m.last_daylight)) + "</div>" : ""));
    $("best").querySelectorAll("[data-part]").forEach(b => b.onclick = () => { partOpen = partOpen === b.dataset.part ? null : b.dataset.part; paint(); });
    $("best").querySelectorAll("[data-dt]").forEach(b => b.onclick = () => { if (location.hash !== "#log") history.replaceState(null, "", "#log"); seeDay(b.dataset.dt, "day"); $("log").scrollIntoView({block: "start"}); });
  };
  paint();
  // the opened day (renderFactDay): counts for the property shown (several: its own), and its weather by hour
  const block = (F.properties || []).find(p => !c || c.pid === null || p.property_id === c.pid), mine = own && own.animals && own.animals[animal];
  weekCtx = null; weekFacts = {list, name, hours: block && block.hours && block.hours.length ? block.hours : F.hours, byHour: mine && Array.isArray(mine.by_hour) ? mine.by_hour : m.by_hour, fd: c ? c.fd : null};
  const td = today(), dayNo = t => Math.round((t - td) / DAY);
  const card = $("weeklist").closest(".card.wkcard"); card.hidden = !list.length; card.classList.add("facts");
  weekTabs(ctxs, multi, c || {name: ""});
  $("weekh").hidden = $("weeklist").hidden = false;
  const paintDays = () => {
    morph($("weeklist"), T.weekHtml(list, store.get("dayorder")));
    $("weeklist").querySelectorAll("[data-order]").forEach(b => b.onclick = () => { store.set("dayorder", b.dataset.order); paintDays(); });
    $("weeklist").querySelectorAll("[data-wd]").forEach(b => b.onclick = () => openWeekDay(dayNo(Date.parse(b.dataset.wd))));
  };
  paintDays();
  morph($("weekgrid"), ""); morph($("weeklegend"), "");
  const thru = T.through(m.odds_through); $("weekthru").hidden = !thru; $("weekthru").textContent = thru;
  $("weeklead").textContent = FACTS_LEAD;
  $("night").closest("label").hidden = true;
  renderWeekDay();
}
// one of the coming days opened in the list's place: facts only (deertimes.js dayHtml)
function renderFactDay() {
  const box = $("weekday"), T = window.chfTimes, W = weekFacts, no = r => Math.round((r.t - today()) / DAY), i = W.list.findIndex(r => no(r) === weekDay), d = W.list[i];
  if (weekDay !== null && !d) weekDay = null;
  box.hidden = !d; box.closest(".card.wkcard").classList.toggle("dayopen", !!d);
  if (!d) { morph(box, ""); return; }
  const prev = W.list[i - 1], next = W.list[i + 1];
  morph(box, T.dayHtml(d, {prev, next, moon: T.moon(W.hours, d.date), weather: T.weather(W.hours, d.date, d.span), hours: T.hours(W.byHour, d.span), feeder: W.fd && DROPS(W.fd).length ? "drops " + dropTxt(W.fd) : ""}, W.name));
  $("wdclose").onclick = () => closeWeekDay(false);
  $("wdprev").onclick = () => { if (prev) openWeekDay(no(prev)); };
  $("wdnext").onclick = () => { if (next) openWeekDay(no(next)); };
  box.onkeydown = e => { if (e.key === "Escape") { e.preventDefault(); closeWeekDay(false); } };
}
// the grid's tabs (several properties) or its heading (one of them)
function weekTabs(ctxs, multi, c) {
  const sv = selValue(), camPick = sv.startsWith("c:") ? S.cameras.find(x => x.camera === sv.slice(2)) : null;
  morph($("weektabs"), multi ? '<div class="seg wtabs" role="group" aria-label="Property">' + ctxs.map(k => '<button type="button" data-wp="' + k.pid + '" aria-pressed="' + (k.pid === weekProp) + '">' + esc(k.name) + "</button>").join("") + "</div>"
    : propsWithCams().length > 1 && c.name ? '<h3 class="wkhead">' + esc(c.name) + (camPick ? " · " + esc(camPick.name) : "") + '<span class="wkhow"> · to see another place, change Cameras at the top</span></h3>' : "");
  $("weektabs").querySelectorAll("[data-wp]").forEach(b => b.onclick = () => { weekProp = +b.dataset.wp; renderWeek(); });
}
function renderWeek() {
  if (!$("best")) return;   // a shared view without the forecast
  weekOpen = null; $("weekbub").hidden = true; morph($("weekhint"), "");   // a new drawing starts with no bubble
  const go = weekGo; weekGo = null;
  const m = F && F.animals ? F.animals[animal] : null;
  const facts = m || (F && F.skipped && F.skipped[animal]);
  if (window.chfTimes.has(facts)) { renderFacts(facts); return; }
  weekFacts = null; $("weekh").hidden = $("weeklist").hidden = $("weekthru").hidden = true; $("weeklist").closest(".wkcard").classList.remove("facts"); $("weeklead").innerHTML = WEEK_LEAD; $("night").closest("label").hidden = false;
  const ctxs = m ? weekCtxs(m) : [], multi = ctxs.length > 1;
  if (!m || !ctxs.some(c => c.P.length)) {
    if (!m) { $("weeklead").textContent = FACTS_LEAD; $("night").closest("label").hidden = true; }   // no odds or hours shown, so no words about them
    morph($("best"), '<p class="note">' + (!m ? (F && F.skipped && F.skipped[animal] ? esc(F.skipped[animal].note) + " " + esc(FORECAST_NEEDS)
        : !S.first ? (photosWait() && !picked() ? "No forecast yet: your photos haven’t been checked for animals yet. " : "No forecast yet: it needs photos first. ") + esc(FORECAST_NEEDS)
        : (animal === "any" ? "No forecast yet." : "No forecast for " + esc(nameOf(animal).toLowerCase()) + " yet.") + " The season log below still shows every visit. " + esc(FORECAST_NEEDS))
      : F && F.location_missing ? "No odds for the coming week yet: no location is set. " + locFixHtml()
      // the owner turned it off (the server says so: weather_off), not a fetch that failed: named, with the fix
      : F && F.weather_off ? (GUEST ? "The owner turned the weather forecast off, so there are no odds for the coming week."
        : 'The weather forecast is turned off, so there are no odds for the coming week. <a class="btn bannerbtn" href="#settings/location">Turn it on</a>')
      : "No weather forecast yet, so no odds for the coming week" + (GUEST ? "." : " (keep “Use the weather forecast” checked in Settings → Location &amp; time).")) + "</p>");
    weekCtx = null; renderWeekDay();
    morph($("weektabs"), ""); morph($("weekgrid"), ""); morph($("weeklegend"), ""); $("weekgrid").closest(".card").hidden = true; return;
  }
  $("weekgrid").closest(".card").hidden = false;   // hidden above while there's nothing to show (no empty box)
  // a usual 2-hour sit's chance: the server's (usual_sit, what was seen), else from a usual hour
  const u = m.usual, u2 = m.usual_sit || 1 - (1 - u) * (1 - u), weeks = ctxs.map(c => ({c, hrs: weekHours(c, m)}));
  // best sits across every property in the selection, each naming its property
  // the server's own windows (each with its p, pct and ratio), so the web app and the CheapHunter app show the same
  // sits and numbers; an older server without them: worked out here from the hours
  const top = serverSits(m, weeks) || weeks.flatMap(x => bestSits(x.hrs, m.sit_k).map(([p, i]) => [p, i, x])).sort((a, b) => b[0] - a[0]).slice(0, 3);
  morph($("best"), "<h3>Best sits for " + esc(nameOf(animal).toLowerCase()) + '</h3><div class="sits">' + (top.map(([p, i, x, w], k) => {
    const hx = x.hrs[i], fd = x.c.fd, h = new Date(hx.t).getUTCHours(), r = w ? w.ratio : timesUsual(p, u2, m), cls = rate(r)[1];
    // each card is a button (F7): it shows that sit in the grid below (goSit). A <button> holds only inline content,
    // so the card's parts are <span>s (app.css shows them as blocks)
    return '<button type="button" class="sit ' + cls + '" data-sit="' + k + '"><span class="rank">' + (k + 1) + '</span><span class="sbody">' + (multi ? '<span class="where">' + esc(x.c.name) + "</span>" : "") + '<span class="when">' + fmtDay(hx.t) + " · <span>" + sitHours(h) + "</span></span>"
      + '<span class="rt">' + esc(cap(window.chfPlain.oddsWords(r))) + ((dropHour(hx.t, fd) || dropHour(hx.t + H, fd)) ? ' <span class="dnote">▼ feeder drops ' + ampm(dropHour(hx.t, fd) ? h : (h + 1) % 24) + "</span>" : "")
      + '</span><span class="wx">' + esc(wxText(hx.t, x.c.W) || "typical weather") + '</span><span class="see vh">' + esc(window.chfPlain.sitLink(h, Math.floor((hx.t - today()) / DAY), window.chfPlain.DAYS[dow(hx.t)])) + "</span></span>"
      // the right column, vertically centered, so the card stays short (chanceCol): the %, the past record or the reason
      + '<span class="chance' + (chanceWide(m, p, w) ? " wide" : "") + '">' + chanceCol(m, p, w, animal)
      + '</span><span class="go" aria-hidden="true">›</span></button>';
  }).join("") || '<p class="note">No shooting-light hours left this week.</p>') + "</div>"
    // once under the cards (like the app's note): what the % is and what "better than usual" compares it with, or the
    // server's reason there's no % yet (pct_note); then how often it was right, from the server's daily check
    // against your own photos (accuracy_note)
    + (top.length ? '<p class="note sitnote">' + (top.some(([p, , , w]) => sitPct(m, p, w))
        ? "The % is the chance of at least one visit in the 2 hours: a rough guide, not a promise."
        : pctNoteHtml(m))
      + (m.accuracy_note ? " " + esc(m.accuracy_note) : "")
      // each card's past record in full (record_basis: "Seen on 4 of the 12 past days your cameras ran 6–8 AM this
      // season"), or why it has none (record_reason), one line per card, by its number
      // newer servers (record_period): one plain note, said once, for the cards with a record; the numbered lines only for
      // the cards without one (why)
      + (recentNote(top.map(t => t[3])) ? '<span class="recnote recent">' + esc(recentNote(top.map(t => t[3]))) + "</span>" : "")
      + top.map(([, , , w], k) => { const t = w && "record_period" in w ? (recPeriod(w) ? "" : recNote(w)) : recNote(w);
        return t ? '<span class="recnote">' + (k + 1) + ". " + esc(t) + "</span>" : ""; }).join("")
      + "</p>" + fitNoteHtml() : ""));
  $("best").querySelectorAll("[data-sit]").forEach(b => b.onclick = () => { const [, i, x] = top[+b.dataset.sit]; goSit(x.c.pid, i); });
  // the grid: one property at a time. The page's one "Cameras:" picker rules it (F6): on "All" (a selection that spans
  // several properties) the grid has a tab for each; on one property or camera it has a plain heading naming it.
  if (multi && !ctxs.some(c => c.pid === weekProp)) weekProp = (top.length ? top[0][2].c : ctxs[0]).pid;
  const cur = multi ? weeks.find(x => x.c.pid === weekProp) : weeks[0], c = cur.c, hrs = cur.hrs, fd = c.fd, td = today();
  weekTabs(ctxs, multi, c);
  if (!c.P.length) { weekCtx = null; renderWeekDay(); morph($("weekgrid"), '<p class="note">No odds for ' + esc(c.name) + " this week: no weather forecast there, or no " + esc(nameOf(animal).toLowerCase()) + " hours.</p>"); morph($("weeklegend"), ""); return; }
  const best = new Set(top.filter(x => x[2] === cur).flatMap(([, i]) => [i, i + 1]));
  // a phone shows the daylight hours only (an hour either side of shooting light), so a day fits without scrolling;
  // "Show all 24 hours" (or "show night hours") brings the night columns back (.nh, hidden by app.css on a phone)
  let lo = 24, hi = -1; hrs.forEach(x => { if (x.ok) { const h = new Date(x.t).getUTCHours(); lo = Math.min(lo, h); hi = Math.max(hi, h); } });
  if (hi < 0) { lo = 6; hi = 17; } lo = Math.max(0, lo - 1); hi = Math.min(23, hi + 1);
  const nh = h => (h < lo || h > hi ? " nh" : ""), allH = night || weekAll, touch = TOUCH();
  // a touch screen: a day's whole row is the target (24 squares are too small for a finger), with a › at its end;
  // it opens that day's hours as big blocks (renderWeekDay). A mouse keeps the squares' own clicks and keys
  let g = '<table class="wk' + (allH ? " all" : "") + (touch ? " touch" : "") + '" role="grid" aria-label="Hour by hour, next 7 days' + (multi ? ", " + esc(c.name) : "") + '"><thead>' + axisRow("Day", "Hour of day", 24, 2) + '<tr><th></th>'
    + [...Array(24).keys()].map(h => '<th class="hl' + nh(h) + (dropHour(td + h * H, fd) ? ' drop" title="Feeder drops at ' + ampm(h) : "") + '">' + (h % 3 === 0 ? '<span class="lg">' + ampm(h) + '</span><span class="sm">' + hlab(h) + "</span>" : "") + (dropHour(td + h * H, fd) ? '<i class="dmark">▼</i>' : "") + "</th>").join("")
    + '<th class="dsum">Day</th><th class="dsum">Weather</th>' + (touch ? '<th class="chev"></th>' : "") + "</tr></thead><tbody>";
  // where Tab lands in the grid: the first best sit, else the next hour in daylight
  const first = best.size ? Math.min(...best) : Math.max(0, hrs.findIndex(x => !x.past && x.ok)), words = {}, qs = {};
  for (let d = 0; d < 7; d++) {
    const row = hrs.slice(d * 24, d * 24 + 24), okH = row.filter(x => (night || x.ok) && x.p !== null);
    const e = okH.reduce((s, x) => s + x.p, 0), ue = u * Math.max(1, okH.length), [dw, dc] = rate(timesUsual(e, ue, m)), w = day(iso(row[0].t), c.D);
    const dl = d === 0 ? "Today" : fmtDay(row[0].t);
    g += touch ? '<tr data-d="' + d + '"><th class="rh" scope="row"><button type="button" class="wkday" aria-label="' + esc(dayTitle(d, row[0].t)) + ': see its hours">' + dl + "</button></th>"
      : '<tr><th class="rh" scope="row">' + dl + "</th>";
    row.forEach((x, j) => { const idx = d * 24 + j, h = new Date(x.t).getUTCHours(), live = x.ok || night;
      const q = x.p === null ? 0 : qOfRatio(timesUsual(x.p, u, m)), say = hourWords(x, d, h, q, u, best.has(idx), c, fd, m); words[idx] = say; qs[idx] = q;
      // the good hours (orange and red, in shooting light) show their chance: capped at 99%, it's a guess, not a promise.
      // None while the self-check hasn't found the percentages reliable (pctOk)
      const num = q >= 4 && live && !x.past && pctOk(m) ? Math.max(1, Math.min(99, Math.round(100 * x.p))) : null;
      g += '<td role="gridcell" class="hq' + q + nh(h) + (x.p !== null && !live ? " off" : "") + (x.past ? " past" : "") + (best.has(idx) ? " pk" : "") + '" data-i="' + idx + '" tabindex="' + (idx === first ? 0 : -1) + '" aria-label="' + esc(say.join(" ")) + '">'
        + (num ? '<span class="pc" aria-hidden="true">' + num + "</span>" : "") + "</td>"; });
    g += '<td class="dsum">' + (okH.length ? '<span class="tag ' + dc + '">' + dw.replace(" than usual", "") + "</span>" : "") + '</td><td class="dsum wxs">' + (w[1] != null ? w[2] + "–" + w[1] + "°F" + (w[3] >= 6 ? " · wind " + w[3] : "") + (w[4] >= 0.05 ? " · rain " + w[4] + "″" : "") : "") + "</td>"
      + (touch ? '<td class="chev" aria-hidden="true">›</td>' : "") + "</tr>";
  }
  morph($("weekgrid"), g + "</tbody></table>");
  // under the grid: on a phone, which hours show and the way to the rest; anywhere, a note when it scrolls sideways
  const hh = h => ((h % 12) || 12) + " " + (h < 12 ? "AM" : "PM");
  morph($("weekhint"), '<span class="ph">' + (night ? "" : weekAll ? '<button type="button" class="linkbtn" id="weekfew">Daylight hours only</button>'
    : "Showing daylight hours (" + hh(lo) + "–" + hh((hi + 1) % 24) + '). <button type="button" class="linkbtn" id="weekmore">Show all 24 hours</button>')
    + '</span><span class="swx">Scroll sideways for more hours →</span>');
  if ($("weekmore")) $("weekmore").onclick = () => { weekAll = true; weekScroll = true; renderWeek(); };
  if ($("weekfew")) $("weekfew").onclick = () => { weekAll = false; renderWeek(); };
  weekBind(words, lo);
  // the opened day (a touch screen) is drawn again with the new hours, in place; a best-sit card clicked opens its day
  weekCtx = {hrs, words, qs, best, c, m, pid: c.pid};
  if (go !== null && touch) weekDayGo(go);
  else if (go !== null && weekShow) weekShow(go);   // a best-sit card was clicked: its hours, outlined, with the bubble open
  else renderWeekDay();
  morph($("weeklegend"), (DROPS(fd).length ? '<div class="lrow"><i class="dmark">▼</i> feeder drop (' + dropTxt(fd) + ")</div>" : "")
    + '<div class="lrow"><span><i class="sw hq5"></i><b>Red</b> = best time to sit. <i class="sw hq1"></i><b>Blue</b> = slow. ' + (pctOk(m) ? "Numbers = chance of a visit that hour. " : "") + "Boxed = best sits. Faded = outside shooting light. "
    + (TOUCH() ? "Tap a day to see its hours." : "Click a square for details.") + "</span></div>"
    // the reason there's no % yet, here only when there are no best-sit cards to say it under (their note does)
    + (pctOk(m) || top.length ? "" : '<p class="note pctnote">' + pctNoteHtml(m) + "</p>"));
}
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
let weekAll = false, weekScroll = false;   // a phone: all 24 hours (for the visit only); scroll to the first daylight hour once drawn
// one hour of the grid in plain words: [when, rating, weather and notes], for its bubble and its screen-reader label
function hourWords(x, d, h, q, u, isBest, c, fd, m) {
  const P = window.chfPlain, when = (d === 0 ? "Today" : fmtDay(x.t)) + ", " + P.hourSpan(h) + ".";
  if (x.past) return [when, "Already past."];
  if (x.p === null) return [when, "No forecast for this hour."];
  const live = x.ok || night, wx = wxText(x.t, c.W, ", ");
  const r = timesUsual(x.p, u, m);
  return [when, (live ? P.oddsLead(q, r) : cap(P.oddsWords(r))) + (m && !pctOk(m) ? "." : ", about " + Math.max(1, Math.min(99, Math.round(100 * x.p))) + "%."),
    (wx ? cap(wx) + "." : "") + (live ? "" : " Outside shooting light.") + (isBest ? " One of this week’s best sits." : "")
    + (dropHour(x.t, fd) ? " The feeder drops this hour." : "")].map(s => s.trim()).filter(Boolean);
}
// the week grid's bubble and keys: a tap, a click or Enter opens one square's words in a small bubble beside it (one
// at a time, ✕ or Esc closes it, nothing else does); arrow keys move between the squares (one Tab stop for the grid)
let weekOpen = null, weekGo = null, weekShow = null;
// a best-sit card clicked (F7): show that property's grid (its tab, on "All"), then that sit's hours (weekShow)
function goSit(pid, i) {
  if (pid !== null) weekProp = pid;
  weekGo = i; renderWeek();
}
function weekBind(words, lo) {
  const grid = $("weekgrid"), sc = grid.parentElement, bub = $("weekbub"), card = grid.closest(".card");
  const cells = [...grid.querySelectorAll("td[data-i]")], at = i => cells[i];
  const shown = td => td && td.getClientRects().length > 0;
  const place = () => {
    const td = weekOpen === null ? null : at(weekOpen); if (!td || bub.hidden) return;
    const cr = card.getBoundingClientRect(), r = td.getBoundingClientRect(), tb = grid.querySelector("tbody").getBoundingClientRect();
    const bw = Math.min(300, cr.width - 16); bub.style.width = bw + "px";
    const bh = bub.offsetHeight, row = Math.floor(+td.dataset.i / 24);
    // the top three rows: under the square; lower rows: above it (so it never sits on the buttons under the grid)
    const below = row <= 2 && r.bottom + 6 + bh <= tb.bottom + 40;
    const top = below ? r.bottom - cr.top + 6 : r.top - cr.top - bh - 6;
    const mid = (r.left + r.right) / 2 - cr.left, left = Math.max(8, Math.min(cr.width - bw - 8, mid - bw / 2));
    bub.style.top = top + "px"; bub.style.left = left + "px";
    bub.style.setProperty("--ax", Math.max(14, Math.min(bw - 14, mid - left)) + "px"); bub.classList.toggle("up", !below);
  };
  const open = i => {
    const say = words[i]; if (!say) return; weekOpen = i;
    cells.forEach(x => x.classList.toggle("open", +x.dataset.i === i));
    bub.querySelector(".bt").textContent = say[0].replace(/\.$/, "");
    bub.querySelector(".bb").innerHTML = say.slice(1).map(s => "<p>" + esc(s) + "</p>").join("");
    bub.hidden = false; place();
  };
  const close = refocus => {
    const td = weekOpen === null ? null : at(weekOpen); weekOpen = null; bub.hidden = true;
    cells.forEach(x => x.classList.remove("open")); if (refocus && td) td.focus({preventScroll: true});
  };
  const focusCell = (td, show) => { cells.forEach(x => x.tabIndex = -1); td.tabIndex = 0; td.focus(); if (show) open(+td.dataset.i); };
  // a best sit picked (goSit): outline its two hours, give the first one the keyboard and its bubble, and bring it on
  // screen (after fit() below has set the grid's own sideways scroll)
  weekShow = i => {
    const td = at(i); if (!td) return;
    cells.forEach(x => x.classList.toggle("go", +x.dataset.i === i || +x.dataset.i === i + 1));
    cells.forEach(x => x.tabIndex = -1); td.tabIndex = 0; td.focus({preventScroll: true});
    requestAnimationFrame(() => {
      const calm = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
      td.scrollIntoView({block: "center", inline: "nearest", behavior: calm ? "auto" : "smooth"});
      open(i);
    });
  };
  close(false);   // a new drawing starts with no bubble
  bub.querySelector(".x").onclick = () => close(true);
  bub.onkeydown = e => { if (e.key === "Escape") { e.preventDefault(); close(true); } };
  // a touch screen: the whole row opens its day (the squares aren't targets of their own)
  grid.querySelectorAll("tr[data-d]").forEach(tr => tr.onclick = () => openWeekDay(+tr.dataset.d));
  cells.forEach(td => {
    td.onclick = TOUCH() ? null : () => { const i = +td.dataset.i; if (weekOpen === i) { close(false); return; } cells.forEach(x => x.tabIndex = -1); td.tabIndex = 0; open(i); };
    td.onkeydown = e => {
      const i = +td.dataset.i;
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (weekOpen === i) close(false); else open(i); return; }
      if (e.key === "Escape" && weekOpen !== null) { e.preventDefault(); close(true); return; }
      const d = Math.floor(i / 24), h = i % 24;
      let cand = [];
      if (e.key === "ArrowLeft") for (let k = h - 1; k >= 0; k--) cand.push(d * 24 + k);
      else if (e.key === "ArrowRight") for (let k = h + 1; k < 24; k++) cand.push(d * 24 + k);
      else if (e.key === "ArrowUp" && d > 0) cand = [i - 24];
      else if (e.key === "ArrowDown" && d < 6) cand = [i + 24];
      else if (e.key === "Home") for (let k = 0; k < 24; k++) cand.push(d * 24 + k);
      else if (e.key === "End") for (let k = 23; k >= 0; k--) cand.push(d * 24 + k);
      else return;
      e.preventDefault(); const nx = cand.map(at).find(shown); if (nx) focusCell(nx, weekOpen !== null);
    };
  });
  // the edge fades say there's more to either side; the grid starts at the first daylight hour, unless the person
  // scrolled it already (a scroll the page makes itself doesn't count)
  const fit = () => {
    const more = sc.scrollWidth > sc.clientWidth + 2;
    if (more && (!sc.dataset.moved || weekScroll)) { const c0 = grid.querySelector("tbody tr td:nth-of-type(" + (lo + 1) + ")"), th = grid.querySelector("tbody tr th");
      if (c0 && th && shown(c0)) { sc._auto = Math.max(0, c0.offsetLeft - th.offsetWidth - 4); sc.scrollLeft = sc._auto; weekScroll = false; } }
    sc.classList.toggle("fl", more && sc.scrollLeft > 2); sc.classList.toggle("fr", more && sc.scrollLeft < sc.scrollWidth - sc.clientWidth - 2);
    $("weekhint").classList.toggle("more", more); place();
  };
  sc.classList.add("wkscroll");
  sc.onscroll = () => { if (sc._auto === undefined || Math.abs(sc.scrollLeft - sc._auto) > 2) { sc.dataset.moved = "1"; sc._auto = undefined; }
    sc.classList.toggle("fl", sc.scrollLeft > 2); sc.classList.toggle("fr", sc.scrollLeft < sc.scrollWidth - sc.clientWidth - 2); place(); };
  if (window.ResizeObserver) { if (!sc._ro) { sc._ro = new ResizeObserver(() => sc._fit && sc._fit()); sc._ro.observe(sc); } }
  else if (!sc._rs) { sc._rs = true; window.addEventListener("resize", () => sc._fit && sc._fit()); }
  sc._fit = fit; requestAnimationFrame(fit);
}

// ------------------------------------------------------------------ this week: one day's hours (touch screens)
// A day's row tapped opens its hours as finger-sized blocks (at least 48 px, three to a row) in the grid's place:
// the hour, its word (quiet, usual, busy, best: the grid's colors) and its chance, or "not enough data". The
// shooting-light hours come first, the rest one tap away under them. A block tapped shows the hour's words (the same
// as the grid's bubble) right under its row. ‹ and › go day to day, ✕ Close (or the phone's Back, or Esc) goes back
// to the 7 days. Nothing covers the page: it's drawn in place (morph), so a redraw keeps the scroll and the focus.
let weekDay = null, weekDayPick = null, weekNight = false, weekCtx = null, weekPushed = false;
const dayTitle = (d, t) => (d === 0 ? "Today · " : "") + fmtDay(t);
const QWORD = ["", "quiet", "quiet", "usual", "busy", "best"];
// an hour block's chance: never 0% or 100% (a guess, not a promise). While the server's self-check hasn't found its
// percentages reliable (pctOk), how it compares with usual instead ("3 times usual"); no hour from the server: says so
const blockPct = (x, m) => {
  if (x.p === null) return "not enough data";
  if (pctOk(m)) return Math.max(1, Math.min(99, Math.round(100 * x.p))) + "%";
  const r = timesUsual(x.p, m.usual, m);
  return r >= 1.75 ? Math.round(r) + " times usual" : r >= 1.15 ? "above usual" : r > 0.87 ? "about usual" : r >= 0.35 ? "below usual" : "well below usual";
};
function openWeekDay(d) {
  if (weekDay === null && !weekPushed) { history.pushState({chfWeekDay: true}, ""); weekPushed = true; }   // Back closes it first
  if (weekDay !== d) weekDayPick = null;
  weekDay = d; renderWeekDay();
  const p = $("weekday"); if (p && !p.hidden) window.chfPlain.showIfHidden(p.querySelector(".dtop"));
}
function closeWeekDay(fromBack) {
  if (weekDay === null) return;
  const d = weekDay; weekDay = null; weekDayPick = null; weekNight = false; renderWeekDay();
  if (weekPushed && !fromBack) { weekPushed = false; history.back(); } else if (fromBack) weekPushed = false;
  // back on the 7 days with that day's row on screen and given the focus (the page doesn't jump)
  const b = document.querySelector('#weekgrid tr[data-d="' + d + '"] .wkday') || document.querySelector('#weeklist [data-wd="' + iso(today() + d * DAY) + '"]');
  if (b) { b.focus({preventScroll: true}); window.chfPlain.showIfHidden(b.closest("tr") || b); }
}
window.addEventListener("popstate", () => { if (weekDay !== null) closeWeekDay(true); else weekPushed = false; });
// a best-sit card clicked on a touch screen: its day, its two hours outlined, the first one's words open, on screen
function weekDayGo(i) {
  weekNight = weekNight || !(weekCtx.hrs[i].ok || night);
  weekDayPick = i; weekCtx.go = [i, i + 1];
  openWeekDay(Math.floor(i / 24)); weekDayPick = i; renderWeekDay();
  const b = document.querySelector('#weekday [data-hb="' + i + '"]'); if (!b) return;
  b.focus({preventScroll: true});
  requestAnimationFrame(() => { const s = document.querySelector("#weekday .dsays");
    const calm = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
    (s || b).scrollIntoView({block: "center", behavior: calm ? "auto" : "smooth"}); });
}
function renderWeekDay() {
  const box = $("weekday"); if (!box) return;
  if (weekFacts) { renderFactDay(); return; }
  const card = box.closest(".card"), on = weekDay !== null && !!weekCtx;
  box.hidden = !on; card.classList.toggle("dayopen", on);
  if (!on) { morph(box, ""); return; }
  const {hrs, words, qs, best} = weekCtx, go = new Set(weekCtx.go || []), d = weekDay, row = hrs.slice(d * 24, d * 24 + 24);
  const blk = (x, j) => { const i = d * 24 + j, h = new Date(x.t).getUTCHours(), q = qs[i] || 0, pc = blockPct(x, weekCtx.m);
    return '<button type="button" class="hb hq' + q + (x.past ? " past" : "") + (go.has(i) ? " go" : "") + (weekDayPick === i ? " open" : "") + (best.has(i) ? " pk" : "") + '" data-hb="' + i
      + '" aria-pressed="' + (weekDayPick === i) + '" aria-label="' + esc((words[i] || []).join(" ")) + '"><span class="hbh">' + ((h % 12) || 12) + (h < 12 ? " AM" : " PM") + "</span>"
      + (QWORD[q] ? '<span class="hbw">' + QWORD[q] + "</span>" : "") + '<span class="hbp' + (x.p === null ? " nd" : "") + '">' + pc + "</span></button>"; };
  const says = i => { const w = words[i] || []; return '<div class="dsays" role="status"><button type="button" class="x" aria-label="Close the hour" title="Close">✕</button><div class="bt">'
    + esc((w[0] || "").replace(/\.$/, "")) + "</div>" + w.slice(1).map(t => "<p>" + esc(t) + "</p>").join("") + "</div>"; };
  const rows = list => { let h = ""; for (let k = 0; k < list.length; k += 3) { const r = list.slice(k, k + 3);
    h += '<div class="drow">' + r.map(([x, j]) => blk(x, j)).join("") + "</div>" + (r.some(([, j]) => d * 24 + j === weekDayPick) ? says(weekDayPick) : ""); } return h; };
  const all = row.map((x, j) => [x, j]), lit = all.filter(([x]) => x.ok || night), dark = all.filter(([x]) => !(x.ok || night));
  const prev = d > 0 ? (d - 1 === 0 ? "Today" : fmtDay(hrs[(d - 1) * 24].t)) : null, next = d < 6 ? fmtDay(hrs[(d + 1) * 24].t) : null;
  morph(box, '<div class="dtop"><h3 class="dtitle">' + esc(dayTitle(d, row[0].t)) + (weekCtx.c.name && weekCtx.pid !== null ? '<span class="dwhere"> · ' + esc(weekCtx.c.name) + "</span>" : "")
    + '</h3><button type="button" class="btn dclose" id="wdclose" aria-label="Close, back to the 7 days">✕ Close</button></div>'
    + '<div class="dnav"><button type="button" class="btn" id="wdprev"' + (prev ? ' aria-label="Day before: ' + esc(prev) + '">‹ ' + esc(prev) : ' disabled>‹ Prev') + "</button>"
    + '<button type="button" class="btn" id="wdnext"' + (next ? ' aria-label="Day after: ' + esc(next) + '">' + esc(next) + " ›" : " disabled>Next ›") + "</button></div>"
    + (lit.length && dark.length ? '<h4 class="dsub">Shooting light</h4>' : "") + rows(lit)
    + (dark.length && lit.length && !weekNight ? '<button type="button" class="btn dnight" aria-expanded="false">Show ' + dark.length + " hours outside shooting light ▾</button>" : "")
    + (dark.length && (weekNight || !lit.length) ? (lit.length ? '<h4 class="dsub">Outside shooting light</h4>' : "") + rows(dark)
      + (lit.length ? '<button type="button" class="btn dnight" aria-expanded="true">Hide the hours outside shooting light ▴</button>' : "") : ""));
  $("wdclose").onclick = () => closeWeekDay(false);
  $("wdprev").onclick = () => { weekDayPick = null; weekDay = d - 1; renderWeekDay(); };
  $("wdnext").onclick = () => { weekDayPick = null; weekDay = d + 1; renderWeekDay(); };
  box.querySelectorAll(".dnight").forEach(b => b.onclick = () => { weekNight = !weekNight; renderWeekDay(); });
  box.querySelectorAll("[data-hb]").forEach(b => b.onclick = () => { const i = +b.dataset.hb; weekDayPick = weekDayPick === i ? null : i; if (weekDayPick === null) weekCtx.go = []; renderWeekDay(); });
  const x = box.querySelector(".dsays .x");
  if (x) x.onclick = () => { const i = weekDayPick; weekDayPick = null; weekCtx.go = []; renderWeekDay(); const b = box.querySelector('[data-hb="' + i + '"]'); if (b) b.focus({preventScroll: true}); };
  box.onkeydown = e => { if (e.key === "Escape") { e.preventDefault(); if (weekDayPick !== null) { weekDayPick = null; renderWeekDay(); } else closeWeekDay(false); } };
}
// a touch screen with no mouse: "tap" instead of "hover" in the page's words
const TOUCH = () => !!(window.matchMedia && matchMedia("(hover: none)").matches);
// ------------------------------------------------------------------ season log: "Photos by day", one month at a time
// calMonth: the month shown (chfPlain.CAL's index, year * 12 + month); null until the page shows its first month,
// this one. Like the animal pick, it lasts for the visit only (the page keeps no report state in its address).
let calMonth = null, calFocus = null;
// the calendar's one mark besides the color and the count: a small "people" tag on a day someone was at the camera
// (the cameras saw a person, or a trip you logged: a card pull, a refill, a check). No camera mark: the count already
// says there are photos.
const PTAG = '<span class="ptag">people</span>';
// visits per day as the calendar counts them, and how many of them have a photo this viewer may see (a share key without
// the photos scope gets none: the server sends no photo ids). g "all": every animal (a buck and a doe that came
// together are one visit: dayUnits), else that animal's own visits
function logCounts(g) { const n = chfPlain.bare(), ph = chfPlain.bare(), add = (d, v) => { n[d] = (n[d] || 0) + 1; if (v[4] != null) ph[d] = (ph[d] || 0) + 1; };
  if (g !== "all") { (Object.hasOwn(S.log, g) ? S.log[g] || [] : []).forEach(v => add(v[0].slice(0, 10), v)); return {n, ph}; }
  const ds = new Set(); for (const k of S.groups) for (const v of S.log[k] || []) ds.add(v[0].slice(0, 10));
  ds.forEach(d => dayUnits(d).forEach(([v]) => add(d, v)));
  return {n, ph}; }
// the picked animal inside a sentence ("doe"), and "Animals spotted" for a period: All, then each animal with its visits
// (per: {group: visits}), most first; the picked one is there even with 0. At most two rows, the rest behind "More"
const logWord = () => logAnimal === "all" ? "animal" : chfPlain.animalWord(logAnimalName);
const ALLBTN = '<div class="row allrow"><button type="button" class="btn" data-lg="all">All animals</button></div>';
function animalChips(per, all, period) {
  const xs = Object.entries(per).sort((a, b) => b[1] - a[1]); if (logAnimal !== "all" && !per[logAnimal]) xs.push([logAnimal, 0]);
  const chip = (g, l) => '<button type="button" class="chip" data-lg="' + esc(g) + '" aria-pressed="' + (logAnimal === g) + '">' + esc(l) + "</button>";
  return '<div class="animals" role="group" aria-label="Animals spotted in ' + esc(period) + '"><span class="lbl">Animals spotted:</span><div class="chips daychips">'
    + chip("all", "All " + all) + xs.map(([g, n]) => chip(g, (g === logAnimal ? logAnimalName : nameOf(g)) + " " + n)).join("")
    + '<button type="button" class="chip" data-lgmore aria-expanded="' + chipsOpen + '">' + (chipsOpen ? "Less" : "More") + "</button></div></div>";
}
function fitChips(root) {
  root.querySelectorAll(".animals .chips").forEach(box => {
    const cs = [...box.querySelectorAll("[data-lg]")], more = box.querySelector("[data-lgmore]"); if (!box.clientWidth) return;
    cs.concat(more).forEach(c => c.hidden = false);
    const w = c => c.getBoundingClientRect().width, gap = parseFloat(getComputedStyle(box).columnGap) || 0;
    const fit = chfPlain.chipsThatFit(cs.map(w), box.clientWidth, gap, 2, w(more), cs.findIndex(c => c.dataset.lg === logAnimal)), rest = cs.length - fit.length;
    if (!chipsOpen) cs.forEach((c, i) => c.hidden = !fit.includes(i));
    more.hidden = !rest; more.setAttribute("aria-label", chipsOpen ? "Show fewer animals" : "Show " + rest + " more animals");
  });
}
addEventListener("resize", () => fitChips($("log")));
function pickLogAnimal(g) {
  if (g === logAnimal) return;
  logAnimal = g; logAnimalName = g === "all" ? "" : nameOf(g); rangeShown = RPAGE;
  if (selDay) { dayPicked = true; dayAuto = ""; }     // the day shown stays, now that an animal was picked for it
  renderLog();
  // drawn again: the keyboard stays on the animal picked
  if (document.activeElement === document.body) { const c = $("log").querySelector((logView === "range" ? "#rangecard" : "#cal") + ' .animals [aria-pressed="true"]'); if (c) c.focus({preventScroll: true}); }
}
function bindChips(root) {
  root.querySelectorAll("[data-lg]").forEach(b => b.onclick = () => pickLogAnimal(b.dataset.lg));
  root.querySelectorAll("[data-lgmore]").forEach(b => b.onclick = () => { chipsOpen = !chipsOpen; renderLog(); });
  fitChips(root);
}
function renderLog() {
  if (!$("cal")) return;    // a shared view without activity
  // a picked property or camera with nothing yet says so, with the way back (not "no photos processed" on a busy server)
  if (!S.first && picked()) { logShow(false); morph($("cal"), '<p class="note">' + esc(nothingFrom()) + ' <button type="button" class="btn" data-selall>' + esc(allWord()) + "</button></p>");
    showAllButtons($("cal")); $("daycard").innerHTML = ""; $("daycard").hidden = true; return; }
  if (!S.first) { logShow(false); morph($("cal"), '<p class="note">No photos processed yet.' + (GUEST ? "" : (ST && !ST.detector_installed ? " They’re checked once the animal-spotting models are downloaded." : " Add photos and they show up here, a square for each day.")) + "</p>" + (GUEST ? "" : nextButtons())); $("daycard").innerHTML = ""; $("daycard").hidden = true; return; }
  // a range of days as one list (Last 14 days to start), or the calendar below
  logShow(true);
  if (logView === "range") { renderRange(); return; }
  $("daycard").hidden = false;
  const C = window.chfPlain.CAL, A = logCounts("all"), L = logAnimal === "all" ? A : logCounts(logAnimal), tIso = iso(today()), R = C.calRange(S.first, S.last, tIso);
  const covered = new Set(Object.keys(S.days).filter(d => S.days[d][0] > 0)), withData = new Set();
  covered.forEach(d => withData.add(C.monthOf(d))); Object.keys(A.n).forEach(d => withData.add(C.monthOf(d)));
  if (calMonth == null || calMonth < R.min || calMonth > R.max) calMonth = Math.min(R.max, Math.max(R.min, C.monthOf(tIso)));
  const m = calMonth, thisM = C.monthOf(tIso), mName = C.monthName(m), weeks = C.monthWeeks(m), photos = can("photos");
  const pdays = {}; for (const e of PEOPLE) { const d = iso(e); (pdays[d] = pdays[d] || []).push(e); }
  const mx = Math.max(1, ...Object.values(L.n));   // the picked animal's, over the whole season: a color means the same in every month
  // the day the panel shows: the one clicked while its month is shown; else the month's start day (today, or the
  // latest day with photos), which the panel names as picked to start
  if (!dayPicked || !selDay || C.monthOf(selDay) !== m) {
    let s = C.startDay(m, tIso, new Set(Object.keys(L.n)), covered);
    // none of the picked animal this month: the day All would open on, which says there's none of it
    if (!s.auto && logAnimal !== "all") s = {day: C.startDay(m, tIso, new Set(Object.keys(A.n)), covered).day, auto: ""};
    selDay = s.day; dayAuto = s.auto; dayPicked = false; }
  // the month's summary: the picked animal's visits, the days a camera was on (a visit means one was),
  // busiest day and week (weeks with 4+ days of 12+ camera hours)
  let visits = 0, seen = 0, covDays = 0, best = null, all = 0; const wk = [], per = chfPlain.bare();
  for (const w of weeks) { let c = 0, cd = 0;
    for (const d of w) { if (!d) continue; const n = L.n[d] || 0; visits += n; if (n) seen++; all += A.n[d] || 0;
      for (const g of S.groups) { if (g === "deer_all") continue; const k = chfPlain.onDay(S.log, g, d).length; if (k) per[g] = (per[g] || 0) + k; }
      if (day(d)[0] > 0 || A.n[d]) covDays++; if (day(d)[0] >= 12) { cd++; c += n; } if (n && (!best || n > best[1])) best = [d, n]; }
    wk.push([w, c, cd]); }
  const bw = wk.filter(x => x[2] >= 4).sort((a, b) => b[1] / b[2] - a[1] / a[2])[0];
  const noun = esc(logWord()), of = (covDays === 1 ? "the one day" : "the " + covDays + " days") + " a camera was on in <b>" + mName + "</b>";
  const sum = !covDays ? "No photos found in <b>" + mName + "</b>." : !visits ? "No " + noun + " visits on " + (covDays === 1 ? "" : "any of ") + of
    : "<b>" + visits + "</b> " + noun + " visit" + (visits === 1 ? "" : "s") + " on " + (covDays === 1 ? "" : "<b>" + seen + "</b> of ") + of
      + (best ? " · busiest day: <b>" + fmtDay(pt(best[0] + "T00:00")) + "</b> (" + best[1] + ")" : "")
      + (bw && bw[1] ? " · busiest week: <b>" + fmtDay(pt(bw[0].find(Boolean) + "T00:00")) + "</b> (" + (bw[1] / bw[2]).toFixed(1) + " a day)" : "");
  // the month and year pickers, ‹ ›, and the way back to this month (the cameras: the page's one "Cameras:" picker at the top)
  const opt = (v, l, dis, sel) => '<option value="' + v + '"' + (sel ? " selected" : "") + (dis ? " disabled" : "") + ">" + l + "</option>";
  const y = Math.floor(m / 12), years = []; for (let k = Math.floor(R.min / 12); k <= Math.floor(R.max / 12); k++) years.push(k);
  const yHas = k => [...withData].some(x => Math.floor(x / 12) === k), what = photos ? "photos" : "visits";
  $("logtitle").textContent = "Season log: " + what + " by day";
  let h = '<div class="calnav" role="group" aria-label="Month to show"><div class="calrow">'
    + '<button type="button" class="btn calstep" data-step="-1" aria-label="Previous month" title="Previous month"' + (m <= R.min ? " disabled" : "") + ">‹</button>"
    + '<select id="calmonth" aria-label="Month">' + C.MONTHS.map((nm, i) => { const k = y * 12 + i, out = k < R.min || k > R.max; return opt(k, nm + (out || withData.has(k) ? "" : " (none)"), out, k === m); }).join("") + "</select>"
    + '<select id="calyear" aria-label="Year">' + years.map(k => opt(k, k + (yHas(k) ? "" : " (none)"), false, k === y)).join("") + "</select>"
    + '<button type="button" class="btn calstep" data-step="1" aria-label="Next month" title="Next month"' + (m >= R.max ? " disabled" : "") + ">›</button></div>"
    + (m === thisM ? '<span class="calnow">This month</span>' : '<button type="button" class="btn" id="calthis">Back to this month</button>') + "</div>"
    // right under the month: everything below it is about the animal picked here
    + (all || logAnimal !== "all" ? animalChips(per, all, mName) : "")
    + '<h3 class="calhead">' + (TOUCH() ? "Tap" : "Click") + " a day to see its " + what + '</h3><p class="logsum" id="logsum">' + sum + "</p>";
  h += '<table class="cal" role="grid" aria-label="' + esc(mName) + ", " + (photos ? "photos" : "visits") + ' by day"><thead><tr>'
    + MON.map(x => '<th scope="col">' + x + "</th>").join("") + "</tr></thead><tbody>";
  const focusDay = selDay && C.monthOf(selDay) === m ? selDay : weeks.flat().find(d => d && d <= tIso);
  for (const [w] of wk) { h += "<tr>";
    for (const d of w) {
      if (!d) { h += '<td class="out"></td>'; continue; }
      const t = pt(d + "T00:00"), cov = day(d)[0], n = L.n[d] || 0, ph = L.ph[d] || 0, isT = d === tIso, future = d > tIso;
      const q = n ? Math.max(1, Math.min(5, Math.ceil(5 * n / mx))) : 0, off = cov === 0 && !A.n[d], cls = future ? "fut" : off ? "nocov" : "hq" + q;
      const said = fmtDay(t) + (isT ? " (today)" : "") + ", " + (future ? "still to come" : n + " " + logWord() + " visit" + (n === 1 ? "" : "s")
        + (ph ? " · " + ph + " photo" + (ph === 1 ? "" : "s") : "") + (off ? " · no photos for 3 days or more around it" : cov && cov < 24 ? " (camera likely on " + cov + " h)" : "")
        + (pdays[d] ? " · someone was at the camera" : ""));
      h += '<td role="gridcell" class="cd ' + cls + (d === selDay ? " sel" : "") + (isT ? " now" : "") + '" data-d="' + d + '" tabindex="' + (d === focusDay ? 0 : -1) + '"'
        + (future ? ' aria-disabled="true"' : ' aria-selected="' + (d === selDay) + '"') + ' aria-label="' + esc(said) + '" title="' + esc(said) + '">'
        + '<span class="dn">' + +d.slice(8) + "</span>" + (n ? '<span class="cn">' + n + "</span>" : future || off ? "" : '<span class="cn zero">0</span>') + (pdays[d] ? PTAG : "") + "</td>"; }
    h += "</tr>"; }
  h += "</tbody></table>";
  const lo = q => Math.floor(mx * (q - 1) / 5) + 1, keys = [];
  for (let q = 1; q <= 5; q++) { const a = lo(q), b = q < 5 ? lo(q + 1) - 1 : mx; if (b >= a) keys.push('<i class="hq' + q + '">' + (a === b ? a : a + "–" + b) + "</i>"); }
  // the key: the color scale, then one line for the "people" tag and the gray days (today's circle and the picked
  // day's outline need no key: the card beside the calendar names the day it shows)
  h += '<div class="legend2"><span>Visits that day (red = busiest):</span>' + keys.join("") + "</div>"
    + '<p class="note calkey">' + (GUEST ? "" : "<span>" + PTAG + " = someone was at the camera</span>")
    + '<span><i class="nocovkey"></i> Gray = no photos those days</span><span><span class="zerokey">0</span> = camera on, no ' + (logAnimal === "all" ? "animals" : noun) + "</span></p>";
  morph($("cal"), h); bindChips($("cal"));
  const go = k => { calMonth = Math.min(R.max, Math.max(R.min, k)); dayPicked = false; renderLog(); };
  $("cal").querySelectorAll("[data-step]").forEach(b => b.onclick = () => { calFocus = b.dataset.step; go(m + +b.dataset.step); });
  $("calmonth").onchange = e => { calFocus = "calmonth"; go(+e.target.value); };
  $("calyear").onchange = e => { calFocus = "calyear"; go(+e.target.value * 12 + m % 12); };
  if ($("calthis")) $("calthis").onclick = () => { calFocus = "1"; go(thisM); };
  const cells = [...$("cal").querySelectorAll("td.cd")], at = d => cells.find(x => x.dataset.d === d);
  cells.forEach(td => { const pick = () => { if (td.classList.contains("fut")) return; calFocus = "day"; selDay = td.dataset.d; dayPicked = true; dayAuto = ""; renderLog(); };
    td.onclick = pick;
    td.onkeydown = e => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); return; }
      if (e.key === "PageUp" || e.key === "PageDown") { e.preventDefault(); const k = m + (e.key === "PageUp" ? -1 : 1); if (k >= R.min && k <= R.max) { calFocus = "day"; go(k); } return; }
      const step = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7}[e.key]; if (!step) return;
      e.preventDefault(); const nx = at(iso(pt(td.dataset.d + "T00:00") + step * DAY));
      if (nx && !nx.classList.contains("fut")) { cells.forEach(x => x.tabIndex = -1); nx.tabIndex = 0; nx.focus(); } }; });
  // keep the keyboard where it was after the calendar is drawn again
  const f = calFocus; calFocus = null;
  if (f === "day") { const el = $("cal").querySelector('td.cd[tabindex="0"]'); if (el) el.focus({preventScroll: true}); }
  else if (f === "calmonth" || f === "calyear") $(f).focus({preventScroll: true});
  else if (f) { const b = $("cal").querySelector('[data-step="' + f + '"]:not(:disabled)') || $("calmonth"); b.focus({preventScroll: true}); }
  if (!selDay) { renderNoMonth(m, withData, R, go); return; }
  renderDay(selDay, pdays, dayAuto, C.MONTHS[m % 12]);
}
// ------------------------------------------------------------------ season log: a range of days as one list
// The Season log always opens on Last 14 days (the app's the same): the animals spotted in the range, counted in
// visits as the calendar counts, then those visits newest first, a day at a time, each day with a way to it on the
// calendar. Last 7 and 30 days, the whole season, Custom (From and To) and the calendar are a click each. Nothing is
// remembered; the view goes in the address (?range=30, ?view=calendar), so a link or a reload opens it.
const RANGE = window.chfPlain.RANGE, RPAGE = 24;
let logView = "range", logRange = "14", logCustom = {}, rangeShown = RPAGE, rangeObs = null;
(() => { const v = RANGE.parseView(new URLSearchParams(location.search)); logView = v.view; logRange = v.range; logCustom = v.custom; })();
const rangeSpanNow = () => RANGE.rangeSpan(logRange, iso(today()), S.first, S.last, logCustom, S.season_start);
// the switch (drawn once, then only its pressed state changes: the button clicked keeps the keyboard), Custom's dates,
// and which of the two views shows
function logShow(on) {
  const v = $("logview"), c = $("logcustom"), range = on && logView === "range";
  v.hidden = !on; c.hidden = !(range && logRange === "custom");
  $("logwrap").hidden = range; $("rangecard").hidden = !range;
  if (!on) return;
  if (!v.children.length) {
    const chip = (id, label) => '<button type="button" class="chip" data-view="' + id + '">' + label + "</button>";
    v.innerHTML = RANGE.RANGES.map(([id, l]) => chip(id, l)).join("") + chip("calendar", "Calendar");
    v.querySelectorAll("[data-view]").forEach(b => b.onclick = () => pickLogView(b.dataset.view));
    const set = which => e => { const x = e.target.value; if (!x) return; logCustom = Object.assign(rangeSpanNow(), {[which]: x}); rangeShown = RPAGE; showLogInAddress(); renderLog(); };
    $("logfrom").onchange = set("from"); $("logto").onchange = set("to");
  }
  v.querySelectorAll("[data-view]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.view === "calendar" ? logView === "calendar" : range && logRange === b.dataset.view)));
  if (!c.hidden) { const sp = rangeSpanNow(), se = RANGE.rangeSpan("season", iso(today()), S.first, S.last);
    const f = $("logfrom"), t = $("logto"); f.value = sp.from; f.min = se.from; f.max = sp.to; t.value = sp.to; t.min = sp.from; t.max = se.to; }
}
function pickLogView(id) {
  if (id === "calendar") { if (logView === "calendar") return; logView = "calendar"; }
  else { if (logView === "range" && logRange === id) return;
    if (id === "custom") logCustom = rangeSpanNow();     // Custom starts on the days shown
    logView = "range"; logRange = id; rangeShown = RPAGE; }
  showLogInAddress(); renderLog();
}
// the view in the address, replaced in place (no new history entry); the camera choice and the section stay
function showLogInAddress() {
  try {
    const q = new URLSearchParams(location.search); ["view", "range", "from", "to"].forEach(k => q.delete(k));
    Object.entries(RANGE.viewQuery(logView, logRange, logView === "range" ? rangeSpanNow() : null)).forEach(([k, v]) => q.set(k, v));
    const qs = q.toString(); history.replaceState(history.state, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
  } catch (e) { /* an address the browser won't take: the view still shows */ }
}
// a day on the calendar (its month, that day picked): from a range's "See this day", or the photo viewer's
// (keep: from the season log itself, so the animal picked there stays; from elsewhere it's every animal)
function seeDay(d, focus, keep) {
  if (!keep) { logAnimal = "all"; logAnimalName = ""; }
  logView = "calendar"; calMonth = window.chfPlain.CAL.monthOf(d); selDay = d; dayPicked = true; dayAuto = ""; calFocus = focus || null;
  showLogInAddress(); renderLog();
}
function renderRange() {
  const tIso = iso(today()), sp = rangeSpanNow(), days = RANGE.daysBetween(sp.from, sp.to), photos = can("photos");
  const units = [], per = chfPlain.bare(); let deer = 0;
  for (const d of days) {
    const u = dayUnits(d); if (!u.length) continue;
    units.push([d, u]); deer += u.filter(x => x[2]).length;
    for (const g of S.groups) { if (g === "deer_all") continue; const n = chfPlain.onDay(S.log, g, d).length; if (n) per[g] = (per[g] || 0) + n; }
  }
  const all = units.reduce((n, [, u]) => n + u.length, 0);
  const g1 = logAnimal, list = g1 === "all" ? units.flatMap(([, u]) => u.slice().reverse())
    : days.flatMap(d => chfPlain.onDay(S.log, g1, d).slice().reverse().map(v => [v, g1, DEER_KINDS.includes(g1) ? [g1] : null]));
  const shown = list.slice(0, rangeShown), words = RANGE.rangeWords(logRange);
  const visits = (k, w) => k + " " + (w || "") + "visit" + (k === 1 ? "" : "s");
  const hasDeer = S.groups.some(g => g === "deer_all" || DEER_KINDS.includes(g));
  const head = g1 !== "all" ? (list.length ? logAnimalName + " · " + visits(list.length) : "No " + logWord() + " in " + words)
    : !hasDeer ? visits(all) + ", all animals" : (deer ? visits(deer, "deer ") : "No deer visits") + (all - deer ? " · " + visits(all - deer, "other animal ") : "");
  let h = '<div class="dayhead"><h3 id="rangetitle">' + esc(RANGE.fmtSpan(sp.from, sp.to, tIso)) + (selLabel() ? " · " + esc(selLabel()) : "") + "</h3></div>";
  if (!list.length && g1 === "all") {
    h += '<h4 class="rangeempty">No animal visits in ' + esc(words) + '</h4><p class="note">The cameras may have been running but caught no animals, or the latest photos haven’t been added yet.</p><div class="row">'
      + (logRange !== "season" ? '<button type="button" class="btn" data-view="season">Whole season</button>' : "") + '<button type="button" class="btn" data-view="calendar">Open the calendar</button></div>';
  } else {
    h += animalChips(per, all, words) + '<div class="daycap"><h4>' + headParts(head) + "</h4>" + (list.length ? '<p class="note">Newest first. ' + (photos ? (TOUCH() ? "Tap" : "Click") + " a photo to see it large." : "Photos aren’t shared with this key.") + "</p>" : ALLBTN) + "</div>";
    const lst = [], byD = [];
    for (const x of shown) { const d = x[0][0].slice(0, 10); if (!byD.length || byD[byD.length - 1][0] !== d) byD.push([d, []]); byD[byD.length - 1][1].push(x); }
    h += byD.map(([d, xs]) => { const t = pt(d + "T00:00"), nm = fmtDay(t) + (d === tIso ? " (today)" : "");
      return '<section class="rday"><div class="rdayhead"><h4>' + esc(nm) + '</h4><button type="button" class="linkbtn" data-see="' + d + '" aria-label="See this day, ' + esc(nm) + ', on the calendar">See this day</button></div>'
        + '<div class="gallery">' + xs.map(([v, g, ks]) => { const st = pt(v[0]), en = pt(v[1]), cams = v[3].split(",").map(camName).join(" + ");
          const cap = (g1 === "all" ? "<b>" + esc(ks && ks.length > 1 ? ks.map(nameOf).join(" + ") : g === "deer_all" ? "Deer" : nameOf(g)) + "</b> · " : "") + clock(st) + (en - st >= 60e3 ? "–" + clock(en) : "") + atOnceHtml(v[2], g) + "<br><small>" + esc(cams) + "</small>";
          return shotHtml(v, cap, lst, g, ks); }).join("") + "</div></section>"; }).join("");
    if (list.length > shown.length) h += '<div class="more" id="rangemore"><button type="button" class="btn">Show ' + Math.min(RPAGE, list.length - shown.length) + " more (" + (list.length - shown.length) + " left)</button></div>";
    setKeeping($("rangecard"), h); bindRange(lst); return;
  }
  setKeeping($("rangecard"), h); bindRange([]);
}
// the range card's buttons; the next page of cards as its end comes near (no click), "Show more" for keyboards
function bindRange(lst) {
  const el = $("rangecard");
  bindChips(el);
  el.querySelectorAll("[data-see]").forEach(b => b.onclick = () => { seeDay(b.dataset.see, null, true); $("daycard").scrollIntoView({block: "start", behavior: "smooth"}); });
  el.querySelectorAll("[data-view]").forEach(b => b.onclick = () => pickLogView(b.dataset.view));
  bindShots(el, lst);
  const more = $("rangemore"), next = () => { rangeShown += RPAGE; renderRange(); };
  if (rangeObs) rangeObs.disconnect();
  if (!more) return;
  more.querySelector("button").onclick = next;
  // never while its end is at the top of the window (-30%, the tab bar and more): a tab further down (Patterns, Photos)
  // jumps past the log, and cards added above it would push that heading away again
  if (window.IntersectionObserver) { rangeObs = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting) && !$("rangecard").hidden) next(); }, {rootMargin: "-30% 0px 800px"}); rangeObs.observe(more); }
}
// a month without a single photo: say so, and offer the nearest months with photos (never a dead end)
function renderNoMonth(m, withData, R, go) {
  const C = window.chfPlain.CAL, ks = [...withData].filter(k => k >= R.min && k <= R.max).sort((a, b) => a - b);
  const prev = ks.filter(k => k < m).pop(), next = ks.find(k => k > m);
  $("daycard").innerHTML = '<div class="dayhead"><h3>No photos found in ' + esc(C.monthName(m)) + '</h3><p class="note">'
    + (m === C.monthOf(iso(today())) ? "No photos have come in this month yet, or they haven’t been added to the server yet."
      : "No photos came in this month, or they haven’t been added to the server yet.") + "</p></div>"
    + '<div class="row">' + (prev != null ? '<button type="button" class="btn" data-go="' + prev + '">‹ ' + esc(C.monthName(prev)) + "</button>" : "")
    + (next != null ? '<button type="button" class="btn" data-go="' + next + '">' + esc(C.monthName(next)) + " ›</button>" : "") + "</div>";
  $("daycard").querySelectorAll("[data-go]").forEach(b => b.onclick = () => { calFocus = "1"; go(+b.dataset.go); });
}
// plain names for the photo badges and captions: "Very likely raccoon", "7 raccoons at once"
// "Probably deer" and "2 deer at once", never "all deer" (plain.js)
const nounOf = g => chfPlain.animalNoun(nameOf(g));
const nouns = w => chfPlain.animalNouns(w);
const atOnce = (n, g) => n > 1 ? " · " + n + " " + nouns(nounOf(g)) + " at once" : "";
const atOnceHtml = (n, g) => '<i class="atonce">' + esc(atOnce(n, g)) + "</i>";    // its own piece: a fix changes it in place
const sureText = (p, w) => (p >= 0.9 ? "Very likely " : p >= 0.6 ? "Probably " : "Maybe ") + w;
// a card: the photo (or the visit as text), and for the owner "Wrong animal?" under it (fixanimal.js). A card with no
// photo has nothing to judge the animal from, so it gets no "Wrong animal?" (the same rule as the Android app's cards)
// FIXV: what each card is about, by its key: its time, its cameras AND its animal. A doe and turkeys in the same photo
// are two cards with the same time and camera, and each one's "Wrong animal?" is about its own animal only.
const FIXV = {}, fixKey = (v, g, ks) => [v[0], v[1], v[3], ks && ks.length > 1 ? ks.join("+") : g].join("|");
// a caption's HTML as the plain text it shows (the viewer sets it as text, so nothing may be escaped in it)
const textOf = h => h.replace(/<[^>]+>/g, " ").replace(/&(amp|lt|gt|quot|#39);/g, (m, k) => ({amp: "&", lt: "<", gt: ">", quot: '"', "#39": "'"}[k]));
function shotHtml(v, cap, list, g, ks) {
  const badge = checked(v[6]) ? '<em class="badge ok">Checked by you</em>'
    : '<em class="badge guess" title="The computer’s guess: ' + Math.round(100 * v[5]) + '% sure">' + esc(sureText(v[5], nounOf(g))) + "</em>";
  const key = fixKey(v, g, ks); FIXV[key] = {v, g, ks};
  const fix = GUEST || v[4] == null ? "" : '<button type="button" class="btn fixbtn" aria-expanded="false" data-fix="' + esc(key) + '">Wrong animal?</button>';
  const box = inner => GUEST ? inner : '<div class="shotbox" data-fixkey="' + esc(key) + '">' + inner + fix + "</div>";
  if (v[4] == null) return box('<div class="shot nophoto">' + badge + "<span>" + cap + "</span></div>");
  list.push({pid: v[4], cap: textOf(cap), t: v[0], g, k: key});
  // how many photos the visit has, on the picture: opening the card goes through all of them
  const many = v[8] > 1 ? '<em class="nphotos">' + esc(v[8].toLocaleString()) + " photos</em>" : "";
  return box('<a class="shot" href="' + full(v[4]) + '" data-pid="' + v[4] + '" data-t="' + esc(v[0]) + '" data-k="' + esc(key) + '" data-i="' + (list.length - 1) + '">' + frameHtml(thumb(v[4])).replace(/<\/div>$/, many + "</div>") + badge + "<span>" + cap + "</span></a>");
}
// "Wrong animal?" on a card: the picker under it, for this animal's boxes in the whole visit or only the photo shown
// (fixanimal.js asks the server what that covers). A tap on an animal closes it, and the card (each copy of it: the day
// card and a gallery) shows the new animal at once with a small spinner until the server says it's saved; if that
// fails it goes back, and the card says what wasn't saved, with Try again. Nothing else is drawn again: the page's data
// is fetched quietly after (refreshQuiet), and the counts follow on the next redraw, which keeps every card that
// didn't change.
function bindFix(root) {
  root.querySelectorAll(".fixbtn[data-fix]").forEach(b => b.onclick = () => {
    const x = FIXV[b.dataset.fix]; if (!x) return; const [v, g, ks] = [x.v, x.g, x.ks], st = pt(v[0]);
    const was = (checked(v[6]) ? "Checked by you: " + nounOf(g) : sureText(v[5], nounOf(g))) + " · " + clock(st);
    // a card just fixed: exactly what that fix changed, not everything that counts as that animal beside it
    const visit = x.cid ? {correction_id: x.cid} : {card: {group: g, start: v[0], end: v[1], cameras: v[3].split(",")}};
    const o = {target: visit, photo: x.cid || v[4] == null ? null : {photo_id: v[4], from: g},
      from: g === "deer_all" ? null : g, was, most: v[2], what: "This visit", key: b.dataset.fix,
      kinds: !x.cid && ks && ks.length > 1 ? ks.map(k => ({label: k, name: nameOf(k)})) : null};
    o.onPick = (label, name, count) => {
      const kind = o.kind, before = FIXV[b.dataset.fix], most = count || (o.look ? o.look.most : v[2]);
      FIXV[b.dataset.fix] = {v: Object.assign(v.slice(), {6: "user", 2: most}),
        g: kind ? g : label, ks: kind && ks ? ks.map(k => k === kind ? label : k) : null};
      const sel = '.shotbox[data-fixkey="' + CSS.escape(b.dataset.fix) + '"]';
      if (o.only && v[8] > 1) {        // one photo of a longer visit: the rest of it stays what it was
        FIXV[b.dataset.fix] = before;
        const one = pickedOnVisit([b.closest(".shotbox")], deerNames(ks && ks.length ? ks : [g], g, label, name));
        o.onSaved = r => { one.done(); afterPhotoFix().then(() => sameOffer(r, visitCards(x)[0])); };   // under its card as drawn again
        return one.back;
      }
      const card = pickedOnCards(sel, kind ? null : name, kind ? null : [most, label, name]);
      o.onSaved = r => { if (!kind && r && r.correction_id) FIXV[b.dataset.fix].cid = r.correction_id; card.done(); refreshQuiet(); sameOffer(r, b.closest(".shotbox")); };
      return () => { FIXV[b.dataset.fix] = before; card.back(); };
    };
    window.chfFix.forCard(b.closest(".shotbox"), o);
  });
}
// after "Not an animal": more photos of the same stump or salt block, to look at and clear (same.js). here: only while
// the viewer is still on that photo
const sameOffer = (r, host, here) => window.chfSame.offer(r, host, here ? {inside: true, here, onCleared: refreshQuiet} : {openPhoto: openBox, onCleared: refreshQuiet});
// the cards matching sel show the new animal (name; null: leave the name, one kind of a mixed visit changed), how many
// at once ([most, label, name]) and a spinner: {done() (saved: the spinner goes), back() (not saved: as it was)}
function pickedOnCards(sel, name, many) {
  const undo = [], boxes = [...document.querySelectorAll(sel)];
  boxes.forEach(box => {
    const badge = box.querySelector(".badge"), bold = box.querySelector(".shot span b"), shot = box.querySelector(".shot"), at = box.querySelector(".atonce"), btn = box.querySelector(".fixbtn");
    const was = {badge: badge && badge.outerHTML, bold: bold && bold.textContent, at: at && at.textContent};
    // a list of one animal's visits has no name on its cards: the badge says the new one
    if (badge) { badge.className = "badge ok"; badge.removeAttribute("title"); badge.textContent = name && !bold ? "Now: " + name : "Checked by you"; }
    if (bold && name) bold.textContent = name;
    if (at && many) at.textContent = many[0] > 1 && !["none", "person", "vehicle"].includes(many[1]) ? " · " + many[0] + " " + nouns(chfPlain.animalNoun(many[2])) + " at once" : "";
    box.classList.add("saving"); box.setAttribute("aria-busy", "true"); if (btn) btn.disabled = true;
    if (shot) { const sp = document.createElement("i"); sp.className = "spinner fixspin"; sp.setAttribute("aria-hidden", "true"); shot.appendChild(sp); }
    undo.push(() => {
      if (badge && was.badge && badge.isConnected) badge.outerHTML = was.badge;
      if (bold && was.bold != null) bold.textContent = was.bold;
      if (at && was.at != null) at.textContent = was.at;
    });
  });
  const done = () => boxes.forEach(box => { box.classList.remove("saving"); box.removeAttribute("aria-busy"); box.querySelectorAll(".fixspin").forEach(s => s.remove());
    const btn = box.querySelector(".fixbtn"); if (btn) btn.disabled = false; });
  return {done, back: () => { done(); undo.forEach(f => f()); }};
}
// One photo of a visit was fixed: its cards say what the visit is now ("Buck + Doe"; names null: as it was) with a
// spinner; the badge and the counts come with the server's own (afterPhotoFix). The same {done, back} as above.
function pickedOnVisit(boxes, names) {
  const undo = [];
  boxes = boxes.filter(Boolean);
  boxes.forEach(box => {
    const bold = box.querySelector(".shot span b"), shot = box.querySelector(".shot"), btn = box.querySelector(".fixbtn"), was = bold && bold.textContent;
    if (bold && names) { bold.textContent = names; undo.push(() => { bold.textContent = was; }); }
    box.classList.add("saving"); box.setAttribute("aria-busy", "true"); if (btn) btn.disabled = true;
    if (shot) { const sp = document.createElement("i"); sp.className = "spinner fixspin"; sp.setAttribute("aria-hidden", "true"); shot.appendChild(sp); }
  });
  const done = () => boxes.forEach(box => { box.classList.remove("saving"); box.removeAttribute("aria-busy"); box.querySelectorAll(".fixspin").forEach(s => s.remove());
    const btn = box.querySelector(".fixbtn"); if (btn) btn.disabled = false; });
  return {done, back: () => { done(); undo.forEach(f => f()); }};
}
// what a deer card is called with these kinds in it, label added when it's a deer too: "Buck + Doe"; null: not a deer card
const deerNames = (kinds, g, label, name) => g !== "deer_all" && !DEER_KINDS.includes(g) ? null
  : DEER_KINDS.filter(k => kinds.includes(k) || k === label).map(k => S.names[k] || (k === label ? name : nameOf(k))).join(" + ") || null;   // the season's first buck has no name in S yet
// after a fix of one photo in a visit: the server's log, then the cards and counts from it (only the cards that changed
// are drawn again, setKeeping). Not while a picker or an offer is open under a card or another fix is on its way (it waits
// for them), and never from a log older than the last fix. A card drawn again keeps the keyboard, and what it says about
// a fix that wasn't saved.
let drawDue = false, drawWait = 0;
const afterPhotoFix = () => { drawDue = true; return refreshQuiet(); };
function drawIfDue() {
  clearTimeout(drawWait);
  if (!drawDue || quietBusy || quietOld) return;                     // the newest refresh draws it
  if (document.querySelector(".gallery .fixpanel, .gallery .samepanel, .shotbox.saving")) { drawWait = setTimeout(drawIfDue, 500); return; }
  drawDue = false;
  const again = el => { const box = el && el.closest(".shotbox[data-fixkey]"), f = box && FIXV[box.dataset.fixkey], part = box && box.parentElement.closest("[id]");
    return () => { if (!f) return null; const cards = visitCards(f); return cards.find(b => part && part.contains(b)) || cards[0]; }; };
  const act = document.activeElement, onCard = again(act), fails = [...document.querySelectorAll(".shotbox .fixfail")].map(d => [d, again(d)]);
  renderLog(); renderGalleries();
  fails.forEach(([d, card]) => { const c = d.isConnected ? null : card(); if (c) c.appendChild(d); });
  if (document.activeElement === act) return;
  const c = onCard(), to = act.isConnected ? act : c && c.querySelector(act.matches(".fixbtn") ? ".fixbtn" : "a.shot");
  if (to && c) to.focus({preventScroll: true});
}
// the page's data again, without drawing anything: a later redraw (another day, animal or month, new photos) shows
// the fixed counts. The newest call wins.
let quietSeq = 0, quietBusy = 0, quietOld = false;     // calls on their way; S is older than the last fix
async function refreshQuiet() {
  const seq = ++quietSeq, q = selQuery(); quietBusy++; quietOld = true;
  try {
    const [s, st] = await Promise.all([api("web/api/season" + (q ? "?" + q : "")), api("api/v1/status")]);
    if (seq !== quietSeq || GUEST) return;
    S = keyed(s); S.cameras = byName(S.cameras); S.properties = byName(S.properties); ST = st; quietOld = false;
  } catch (e) { /* the next load gets it */ } finally { quietBusy--; drawIfDue(); }
}
// A redraw of a gallery keeps the cards that didn't change (the same node, its photo already there: no "Loading…"
// flash, no second request), found by their HTML with the frame's loading state left out
const cardSig = h => h.replace(/<div class="frame[^"]*"[^>]*>/g, "<f>").replace(/ decoding="[^"]*"/g, "");
function setKeeping(el, html) {
  const sig = cardSig(html);
  if (el._html === sig) return;      // drawn again the same (a save elsewhere, the minute's check): nothing changes
  el._html = sig;
  const old = new Map();
  el.querySelectorAll(".shotbox[data-fixkey]").forEach(b => { if (b._sig) old.set(b._sig, b); });
  el.innerHTML = html;
  el.querySelectorAll(".shotbox[data-fixkey]").forEach(b => {
    const sig = cardSig(b.outerHTML), o = old.get(sig);
    if (o) { b.replaceWith(o); old.delete(sig); } else b._sig = sig;
  });
}
// A section drawn again changes only what differs (morph): a node that comes out the same stays the very same node
// (no flash, its scroll and the focus kept), a changed one gets the new attributes and text, and only what's new
// is added. Handlers are set with .onclick = after every draw, so a kept node gets the new one. A form field that
// changed is replaced whole (a select's or input's own state isn't in its attributes), and a photo frame showing
// the same photo is left as it is (its loading state is set by frameDone, not in the HTML).
const MORPH_TPL = document.createElement("template");
function morph(el, html) {
  const act = document.activeElement;
  MORPH_TPL.innerHTML = html; patchKids(el, MORPH_TPL.content); MORPH_TPL.innerHTML = "";
  if (act && act !== document.activeElement && el.contains(act)) act.focus({preventScroll: true});   // a moved row: focus kept
}
const sameFrame = (a, b) => a.nodeType === 1 && b.nodeType === 1 && a.classList.contains("frame") && b.classList.contains("frame")
  && (a.querySelector("img") || {}).outerHTML === (b.querySelector("img") || {}).outerHTML;
// a fold the owner opened (or a dialog that's showing) stays open: the new HTML can open one, never close it
// (a form that closes after Save closes itself, before the redraw)
const KEEP_OPEN = /^(DETAILS|DIALOG)$/;
// a list item is matched by its key (id, data-cam, data-id) wherever it moved to (a renamed camera sorts elsewhere),
// so a row keeps its own node, focus and open state; anything else by its place
const keyOf = n => n.nodeType === 1 ? n.id || n.getAttribute("data-cam") || n.getAttribute("data-id") || "" : "";
function patchKids(a, b) {
  const keyed = new Map(), used = new Set();
  a.childNodes.forEach(n => { const k = keyOf(n) && n.nodeName + "#" + keyOf(n); if (k && !keyed.has(k)) keyed.set(k, n); });
  let cur = a.firstChild;
  const skip = () => { while (cur && used.has(cur)) cur = cur.nextSibling; };
  [...b.childNodes].forEach(n => {
    skip();
    const k = keyOf(n), mine = k ? keyed.get(n.nodeName + "#" + k) : null;
    if (mine) keyed.delete(n.nodeName + "#" + k);     // a key used twice: the second is matched by its place
    let o = mine || (cur && (!keyOf(cur) || keyOf(cur) === k) ? cur : null);
    if (!o) { a.insertBefore(n, cur); used.add(n); return; }
    if (o !== cur) a.insertBefore(o, cur);
    if (o.isEqualNode(n) || sameFrame(o, n)) { /* the same: kept */ }
    else if (o.nodeType === 3 && n.nodeType === 3) o.nodeValue = n.nodeValue;
    else if (o.nodeType === 1 && o.nodeName === n.nodeName && !/^(INPUT|SELECT|TEXTAREA|OPTION)$/.test(o.nodeName)) {
      [...o.attributes].forEach(x => { if (!n.hasAttribute(x.name) && !(x.name === "open" && KEEP_OPEN.test(o.nodeName))) o.removeAttribute(x.name); });
      [...n.attributes].forEach(x => { if (o.getAttribute(x.name) !== x.value) o.setAttribute(x.name, x.value); });
      patchKids(o, n);
    } else { a.replaceChild(n, o); o = n; }
    used.add(o); cur = o.nextSibling;
  });
  [...a.childNodes].forEach(n => { if (!used.has(n)) n.remove(); });
}
// A thumbnail comes through this server from the photo source, which can take seconds the first time (an old NAS):
// a box the card's size says "Loading…" until it's there. One listener for every thumbnail (load and error don't
// bubble, so it listens on the way down). The server answers a photo it can't fetch with its own "Photo not
// available" picture; the error look here is only for a request that failed outright (the server unreachable).
// The shared view can't put the photo's address in the <img> (the key goes in a header, never a cookie or URL):
// its thumbnails come as blobs (guest.js), a few at a time, as they come near the screen (guestFrames).
// A photo this page has shown already (SEEN) comes back without the "Loading…" box: it's in the browser's cache.
const SEEN = new Set();
// the shared view's thumbnails already fetched (src -> object URL, revoked with the rest when the cameras change):
// a redraw (another range, day or animal) shows them at once instead of fetching them again
const GSEEN = new Map();
const frameHtml = src => (GUEST && GSEEN.has(src) ? '<div class="frame"><img src="' + GSEEN.get(src) + '"'
  : !GUEST && SEEN.has(src) ? '<div class="frame"><img loading="lazy" src="' + src + '"'
  : '<div class="frame busy" aria-busy="true"><img ' + (GUEST ? 'data-gsrc="' + src + '"' : 'loading="lazy" decoding="async" src="' + src + '"')) + ' alt="">'
  + '<div class="ph"><i class="spinner" aria-hidden="true"></i>Loading…</div></div>';
const GQ = [], G_AT_ONCE = 4;
let gBusy = 0, gObs = null;
function guestFrames(root) {
  if (!GUEST) return;
  const ims = [...root.querySelectorAll("img[data-gsrc]:not([data-gq])")];
  if (!ims.length) return;
  if (!gObs && window.IntersectionObserver) gObs = new IntersectionObserver(es => { es.forEach(e => { if (e.isIntersecting) { gObs.unobserve(e.target); GQ.push(e.target); } }); gPump(); }, {rootMargin: "400px"});
  ims.forEach(im => { im.dataset.gq = "1"; if (gObs) gObs.observe(im); else GQ.push(im); });
  gPump();
}
function gPump() {
  while (gBusy < G_AT_ONCE && GQ.length) {
    const im = GQ.shift(); if (!im.isConnected) continue;
    gBusy++;
    const src = im.dataset.gsrc;
    GUEST.blob(src).then(u => { GSEEN.set(src, u); if (im.isConnected) im.src = u; })
      .catch(e => { if (e instanceof GUEST.Gone) { GUEST.signOut(e.message); return; }
        const f = im.parentElement; if (f && f.classList.contains("frame")) { f.classList.remove("busy"); f.removeAttribute("aria-busy"); f.classList.add("bad"); f.querySelector(".ph").textContent = "Photo not available"; } })
      .finally(() => { gBusy--; gPump(); });
  }
}
function frameDone(e) {
  const im = e.target, f = im && im.tagName === "IMG" && im.parentElement;
  if (!f || !f.classList.contains("frame")) return;
  f.classList.remove("busy"); f.removeAttribute("aria-busy");
  if (e.type === "error") { f.classList.add("bad"); f.querySelector(".ph").textContent = "Photo not available"; }
  else if (!GUEST) SEEN.add(im.getAttribute("src"));
}
document.addEventListener("load", frameDone, true); document.addEventListener("error", frameDone, true);
function bindShots(root, list) { root.querySelectorAll("a.shot[data-i]").forEach(a => a.onclick = e => { e.preventDefault(); openBox(list, +a.dataset.i); }); guestFrames(root); bindFix(root); }
// a day's visits counted as the calendar counts them (plain.js dayUnits)
const dayUnits = d => chfPlain.dayUnits(S.log, S.groups, DEER_KINDS, d);
// the day heading's parts ("3 deer visits · 1 other animal visit"), each kept whole on
// a narrow screen when it fits (.hp: inline-block), so a line never ends in the middle of "1 other animal visit"
const headParts = s => s.split(" · ").map((p, i, a) => '<span class="hp">' + esc(p) + (i < a.length - 1 ? " ·" : "") + "</span>").join(" ");
function renderDay(d, pdays, start, month) {
  const t = pt(d + "T00:00"), w = day(d), cov = w[0], s = sunOf(t);
  // the visits shown are the animal's picked under "Animals spotted" over the calendar. All: every visit that day,
  // counted the way the calendar counts. Deer come from "All deer": a buck and a doe that came together are one deer
  // visit and one card ("Buck + Doe"). [visit, its group, the kinds of deer in it]
  const all = logAnimal === "all", units = dayUnits(d), total = units.length;
  const shown = all ? units : chfPlain.onDay(S.log, logAnimal, d).slice().sort((a, b) => a[0] < b[0] ? -1 : 1).map(v => [v, null, null]);
  const per = [...Array(24)].map(() => 0); shown.forEach(([v]) => per[+v[0].slice(11, 13)]++); const mx = Math.max(1, ...per);
  const auto = AUTO(), fedDay = AF() && (auto === null || t >= auto);
  // the panel's title and the heading over the photos (plain.js): "Photos from Thu Dec 24 (today)"; "camera likely on"
  // is the server's guess from photo times (photos at least every 3 days), never a record of the camera being switched on
  // under All the heading adds up: the deer visits first (each once, as on the calendar), then the rest
  const deer = units.filter(([, , ks]) => ks).length, hasDeer = S.groups.some(g => g === "deer_all" || DEER_KINDS.includes(g));
  const cap = chfPlain.dayCaption({day: fmtDay(t), group: logAnimalName, noun: all ? "deer" : logWord(), all,
    n: shown.length, cal: hasDeer ? deer : null, auto: start, month, today: d === iso(today()), photos: can("photos"), others: all ? total - deer : total});
  let h = '<div class="dayhead"><h3>' + esc(cap.title) + '</h3><div class="note">' + (cov ? (cov < 24 ? "Camera likely on " + cov + " of 24 hours" : "Camera likely on all day") : "No photos for 3 days or more around this day")
    + (w[1] != null ? " · " + w[2] + "–" + w[1] + "°F" + (w[3] != null ? " · wind to " + w[3] + " mph" : "") + (w[4] ? " · rain " + w[4] + "″" : "") + (w[5] != null ? " · " + (w[5] < 30 ? "clear" : w[5] < 70 ? "partly cloudy" : "overcast") : "") : "")
    + " · " + esc(w[8]) + (s ? " · sunrise " + clock(s[0]) + ", sunset " + clock(s[1]) : "") + "</div>"
    + (pdays[d] ? '<div class="note">' + PTAG + " People at the camera: " + pdays[d].map(clock).join(", ") + "</div>" : "") + "</div>";
  h += '<table class="hstrip"><tr class="axr"><th class="axt" colspan="24">Visits in each hour of the day ↓ · Hour of day →</th></tr><tr>' + per.map((n, i) => '<td class="hq' + (n ? Math.max(1, Math.ceil(5 * n / mx)) : 0) + '" title="' + ampm(i) + ": " + n + " visit" + (n === 1 ? "" : "s") + (shoot(t + i * H) && shoot(t + i * H + H) ? "" : " (outside shooting light)") + '">' + (n || "") + "</td>").join("") + "</tr>"
    + '<tr class="lt">' + per.map((n, i) => "<td" + (shoot(t + i * H) && shoot(t + i * H + H) ? ' class="on"' : "") + "></td>").join("") + "</tr>"
    + '<tr class="hl">' + per.map((n, i) => "<td>" + (i % 3 === 0 ? ampm(i) : "") + (fedDay && dropHour(t + i * H) ? '<i class="dmark" title="Feeder drop">▼</i>' : "") + "</td>").join("") + "</tr></table>"
    + '<div class="legend2"><span>Visits that hour: fewer<span class="ramp">' + [1, 2, 3, 4, 5].map(q => '<i class="hq' + q + '"></i>').join("") + '</span>more ·</span><span class="ltkey"></span><span>shooting light</span>' + (fedDay ? '<span><i class="dmark">▼</i> feeder drop</span>' : "") + "</div>";
  h += '<div class="daycap' + (shown.length ? "" : " nonethere") + '"><h4>' + headParts(cap.head) + "</h4>" + (cap.note ? '<p class="note">' + esc(cap.note) + "</p>" : "") + (all || shown.length ? "" : ALLBTN) + "</div>";
  const list = [];
  if (shown.length) h += '<div class="gallery">' + shown.map(([v, g, ks]) => { const st = pt(v[0]), en = pt(v[1]);
    const cams = v[3].split(",").map(camName).join(" + ");
    const cap = (g ? "<b>" + esc(ks && ks.length > 1 ? ks.map(nameOf).join(" + ") : g === "deer_all" ? "Deer" : nameOf(g)) + "</b> · " : "") + clock(st) + (en - st >= 60e3 ? "–" + clock(en) : "") + atOnceHtml(v[2], g || logAnimal) + "<br><small>" + esc(cams) + "</small>";
    return shotHtml(v, cap, list, g || logAnimal, ks); }).join("") + "</div>";
  setKeeping($("daycard"), h); $("daycard").querySelectorAll("[data-lg]").forEach(b => b.onclick = () => pickLogAnimal(b.dataset.lg)); bindShots($("daycard"), list);
}

// ------------------------------------------------------------------ patterns
// "What moves the odds": a factor's level as the start of a sentence ("When it's below 30°F"); the size of the change
// is plain.js's oddsWords, the same words as the best-sit cards (no multipliers)
const SINCE_WORDS = {"under 12 h": "Within 12 hours of people being there", "12–48 h": "When people were there 12–48 hours before",
  "2–5 days": "When nobody’s been there for 2–5 days", "5+ days": "When nobody’s been there for 5+ days"};
function oddsWhen(f, v) {
  const s = String(v);
  if (f === "temp") return "When it’s " + (/^\d+s$/.test(s) ? "in the " + s : s.replace(/^Below/, "below").replace(/^(\d+°F)\+$/, "$1 or warmer"));
  if (f === "moon") return "On a " + s.toLowerCase() + " moon";
  if (f === "since") return SINCE_WORDS[s] || "Since people were there: " + s;
  return s;
}
// and the size in brackets, to the nearest 10% with a real minus sign: "better than usual (+40%)"; none on "about usual"
function oddsPct(x) { const p = Math.round((x - 1) * 10) * 10; return p > 0 ? " (+" + p + "%)" : p < 0 ? " (−" + -p + "%)" : ""; }
const oddsChip = (f, v, x) => { const w = window.chfPlain.oddsWords(x);
  return esc(oddsWhen(f, v)) + ": " + esc(w) + (w === "about usual" ? "" : oddsPct(x)); };
const visitsCount = n => Number(n).toLocaleString() + " visit" + (n === 1 ? "" : "s");
// a table of visits a day (rows x cols): short numbers in the cells, the plain words in each cell's tooltip
function perDayTable(rows, cols, M, legend, axes) {
  const P = window.chfPlain, vmax = Math.max(0, ...M.flat()) || 1;
  let h = '<div class="scroll"><table class="pct"><thead>' + axisRow(axes[0], axes[1], cols.length) + '<tr><th><span class="vh">' + esc(axes[0]) + '</span></th>' + cols.map(c => "<th>" + esc(c) + "</th>").join("") + "</tr></thead><tbody>";
  rows.forEach((name, i) => { const row = M[i], peak = Math.max(...row);
    h += '<tr><th class="rh">' + esc(name) + "</th>" + row.map((v, j) => '<td title="' + esc(cols[j] + " · " + name + ": " + P.perDay(Math.max(v, 0)) + " " + axes[2]) + '"' + (v <= 0 ? "></td>" : ' class="hq' + Math.max(1, Math.min(5, Math.ceil(5 * v / vmax))) + (v === peak ? " pk" : "") + '">' + P.perDayShort(v) + "</td>")).join("") + "</tr>"; });
  const steps = [1, 2, 3, 4, 5].map(q => '<span class="hq' + q + '">' + (P.perDayShort(vmax * (q - 1) / 5) || "0") + "–" + P.perDayShort(vmax * q / 5) + "</span>").join("");
  return h + '</tbody></table></div><div class="plegend">Blue = few, red = most (' + legend + "): " + steps + "</div>";
}
function oddsHtml() {
  if (!F || !F.animals) return "";
  const order = ["doe", "buck", "deer_all", "fawn"].filter(g => F.animals[g]).concat(Object.keys(F.animals).filter(g => !["doe", "buck", "deer_all", "fawn", "any"].includes(g)));
  if (!order.length) return "";
  const cards = order.map(g => { const a = F.animals[g], ups = [], downs = [];
    Object.entries(a.effects || {}).forEach(([f, lv]) => { if (f === "block" || f === "light") return;
      lv.forEach(e => { if (e.x >= 1.25) ups.push([e.x, f, e.value]); else if (e.x <= 0.8) downs.push([e.x, f, e.value]); }); });
    ups.sort((x, y) => y[0] - x[0]); downs.sort((x, y) => x[0] - y[0]);
    const chips = ups.slice(0, 5).map(([m, f, v]) => '<span class="chip up">' + oddsChip(f, v, m) + "</span>").join("")
      + downs.slice(0, 4).map(([m, f, v]) => '<span class="chip down">' + oddsChip(f, v, m) + "</span>").join("");
    let trend = "";
    if (a.season_per_day > 0) { const r = a.recent_per_day / a.season_per_day, word = r > 1.25 ? "busier than" : r < 0.8 ? "quieter than" : "about the same as";
      trend = '<p class="note">Last 2 weeks: ' + esc(window.chfPlain.perDay(a.recent_per_day)) + ", " + word + " the whole season (" + esc(window.chfPlain.perDay(a.season_per_day)) + ").</p>"; }
    return '<div class="fcard"><h4>' + esc(a.name) + ' <span class="count">' + visitsCount(a.visits != null ? a.visits : a.n_visits) + '</span></h4><div class="chips">' + (chips || '<span class="note">Nothing stands out yet.</span>') + "</div>" + trend + "</div>"; });
  return '<section><h3>What moves the odds</h3><p class="note">What the forecast model learned from your cameras: the conditions that made a visit more or less likely than usual. Estimates, not a promise. “Nobody’s been there” counts from the last person the cameras saw, or a visit you logged.</p><div class="fgrid">' + cards.join("") + "</div></section>";
}
// on a phone (app.css, under 600 px) the two wide tables give way to one short card per animal: nothing cut off
function summaryCards() {
  return '<div class="phonecards">' + S.summary.map(r => { const likes = [r.best_temp && r.best_temp.replace(/^Below/, "below"), r.best_moon && r.best_moon.toLowerCase() + " moon"].filter(Boolean);
    return '<div class="pcard"><div><b>' + esc(r.name) + "</b> · " + r.visits.toLocaleString() + " visit" + (r.visits === 1 ? "" : "s") + "</div>"
      + "<div>Best time: <b>" + window.chfPlain.hourSpan(r.best_2h[0], 2) + "</b>" + (r.best_light ? " · " + esc(r.best_light.toLowerCase()) : "") + "</div>"
      + (likes.length ? "<div>Likes: " + likes.map(esc).join(", ") + "</div>" : "")
      + "<div>" + esc(cap(window.chfPlain.perDay(r.per_day))) + " · most in one photo: " + r.most + "</div>"
      + '<div class="note">Last seen ' + esc(longTime(r.last)) + "</div></div>"; }).join("") + "</div>";
}
// an animal's three best hours, as words: "most often 7–8 AM (about 1 visit every 3 days), 6–7 PM (…) and …"
function bestHours(g) {
  const top = (S.tod[g] || []).map((v, h) => [v, h]).filter(x => x[0] > 0).sort((a, b) => b[0] - a[0] || a[1] - b[1]).slice(0, 3);
  const words = top.map(([v, h]) => window.chfPlain.hourSpan(h) + " (" + window.chfPlain.perDay(v) + ")");
  return words.length ? "most often " + (words.length > 1 ? words.slice(0, -1).join(", ") + " and " + words[words.length - 1] : words[0]) : "";
}
function todCards() {   // each animal's three best hours, as a sentence
  return '<ul class="phonecards todlist">' + S.groups.map(g => "<li><b>" + esc(nameOf(g)) + ":</b> " + (bestHours(g) || "no hour stands out yet") + "</li>").join("") + "</ul>";
}
function renderPatterns() {
  if (!$("patterns")) return;   // a shared view without activity
  const T = S.tiles, tile = (v, k) => '<div class="tile"><div class="v">' + Number(v || 0).toLocaleString() + '</div><div class="k">' + k + "</div></div>";
  let h = '<h2>Patterns</h2><p class="note">The whole season at a glance: when each animal shows up and what conditions bring it in.</p>'
    + (!S.first ? '<p class="note">' + esc(nothingFrom()) + " Patterns show up here once photos come in.</p>" : '<div class="tiles">'
    + (T.photos == null ? "" : tile(T.photos, "photos")) + tile(T.visits, "animal visits (one per stop-by)") + tile(T.camera_days, "days the cameras were on")
    + (T.deer_all ? tile(T.deer_all, "deer visits") : "") + (T.buck ? tile(T.buck, "buck visits") : "") + (T.doe ? tile(T.doe, "doe visits") : "") + "</div>")
    + (S.future_note ? '<p class="note futurenote">' + esc(S.future_note) + "</p>" : "");
  if (S.summary.length) {
    h += '<section><h3>When to expect what</h3><p class="note">“Best” is the time, light, temperature and moon with the most visits for the hours the cameras actually ran in it, so a condition doesn’t win just by being common. Conditions the cameras saw for less than a day are left out. Patterns from your own photos, not a promise.' + (S.temp_note ? " " + esc(S.temp_note) : "") + "</p>"
      + '<div class="scroll patwide"><table class="summary"><thead><tr><th>Animal</th><th>Visits</th><th>How often</th><th>Most in one photo</th><th>Best time</th><th>Light</th><th>Temperature</th><th>Moon</th><th>Last seen</th></tr></thead><tbody>'
      + S.summary.map(r => "<tr><td>" + esc(r.name) + "</td><td>" + r.visits + "</td><td>" + esc(window.chfPlain.perDay(r.per_day)) + "</td><td>" + r.most + "</td><td>" + window.chfPlain.hourSpan(r.best_2h[0], 2) + "</td><td>" + esc(r.best_light || "–") + "</td><td>" + esc(r.best_temp || "–") + "</td><td>" + esc(r.best_moon || "–") + "</td><td>" + esc(longTime(r.last)) + "</td></tr>").join("")
      + "</tbody></table></div>" + summaryCards() + "</section>";
    h += '<section id="tod"><h3>Time of day</h3><p class="note">When each animal shows up most, by hour. Bold = its best hour. Point at a square to read it in words.</p>'
      + '<div class="patwide">' + perDayTable(S.groups.map(nameOf), [...Array(24).keys()].map(hlab), S.groups.map(g => S.tod[g]), "visits a day", ["Animal", "Hour of day", "in that hour"]) + "</div>" + todCards() + "</section>";
  }
  h += oddsHtml();
  morph($("patterns"), h);
}

// ------------------------------------------------------------------ photos
function gallery(g, title, minProb, step) {
  const all = (S.log[g] || []).slice().reverse().filter(v => v[4] != null), ok = all.filter(v => checked(v[6]) || v[5] >= minProb);
  if (!ok.length) return "";
  const shown = galleryShown[g] || step, list = [];
  const items = ok.slice(0, shown).map(v => { const st = pt(v[0]);
    return shotHtml(v, fmtDay(st) + " · " + clock(st) + (v[7] != null ? " · " + esc(v[7]) + "°F" : "") + atOnceHtml(v[2], g), list, g); }).join("");
  const skipped = all.length - ok.length;
  return '<div data-gal="' + esc(g) + '"><h3 class="gal">' + esc(title) + '</h3><div class="gallery">' + items + "</div>"
    + (ok.length > shown ? '<p class="note">Newest ' + shown + " of " + ok.length + ' shown. <button type="button" class="btn more" data-more="' + esc(g) + '" data-step="' + step + '">Show more</button></p>' : "")
    + (skipped ? '<p class="note">' + skipped + " visit" + (skipped > 1 ? "s" : "") + " left out: the computer wasn’t sure " + (skipped > 1 ? "they were " + esc(nouns(nounOf(g))) : "it was a " + esc(nounOf(g))) + "." + (GUEST ? "" : '<span class="teachlink"' + (TEACH_SHOWN ? "" : " hidden") + '> Check them in <a href="#teach">Teach</a>.</span>') + "</p>" : "") + "</div>";
}
const galleryLists = chfPlain.bare();
function bindGalleries(root) {
  root.querySelectorAll("[data-gal]").forEach(el => {
    const list = [], g = el.dataset.gal; el.querySelectorAll("a.shot").forEach(a => { list.push({pid: +a.dataset.pid, cap: a.querySelector("span").textContent, t: a.dataset.t, g, k: a.dataset.k}); });
    el.querySelectorAll("a.shot").forEach((a, i) => a.onclick = e => { e.preventDefault(); openBox(list, i); }); });
  guestFrames(root); bindFix(root);
  root.querySelectorAll("[data-more]").forEach(b => b.onclick = () => { const g = b.dataset.more; galleryShown[g] = (galleryShown[g] || +b.dataset.step) + 4 * +b.dataset.step; renderGalleries(); });
}
// one Photos tab (U3): bucks first (the most wanted), then the less common visitors, rarest first. Every visit of every
// animal is also in the season log's day card. When bucks show up is said in one line, linked to Patterns › Time of day
function renderGalleries() {
  if (!$("photos")) return; // a shared view without photos
  const common = ["deer_all", "buck", "doe", "deer", "other"], rare = S.groups.filter(g => !common.includes(g)).sort((a, b) => S.log[a].length - S.log[b].length);
  const bucks = S.log.buck ? gallery("buck", "Buck visits", 0.75, 28) : "", when = S.log.buck ? bestHours("buck") : "";
  let p = '<div class="sechead"><h2>Photos</h2>' + (GUEST ? "" : '<div class="ctl"><button class="btn primary" type="button" id="upopen">Upload photos</button></div>') + "</div>"
    + '<p class="note">Bucks first, then the less common visitors, rarest first. Every visit of every animal is in the season log above. ' + (TOUCH() ? "Tap" : "Click") + " a photo to enlarge it.</p>";
  if (bucks) p += (when ? '<p class="note bucknote" data-test="buck-when">When bucks show up: ' + esc(when) + '. <a href="#tod">Compare with does in Patterns › Time of day</a></p>' : "") + bucks;
  p += rare.map(g => gallery(g, nameOf(g) + " visits", 0.75, 14)).join("")
    || (bucks ? "" : S.first ? '<p class="note">No bucks or less common visitors yet: every visit is in the season log above.</p>'
      : picked() ? '<p class="note">' + esc(nothingFrom()) + ' <button type="button" class="btn" data-selall>' + esc(allWord()) + "</button></p>"
      : '<p class="note">No photos yet.' + (GUEST ? "" : " Press Upload photos above, or connect where your photos are in Settings → Photos.") + "</p>");
  setKeeping($("photos"), p); bindGalleries($("photos"));
  showAllButtons($("photos"));
  if ($("upopen")) $("upopen").onclick = () => window.chfUpload.openDialog({onDone: afterUpload});   // the owner's only
}
// photos left out because they're the same file as a photo counted already (an SD card imported twice, a cloud copy
// of the same folder): said next to the count, so a camera at 0 doesn't look broken
const copiesNote = c => !c.copies ? "" : ' <span class="copies">· ' + (c.photos ? "plus " + c.copies.toLocaleString() + " file" + (c.copies === 1 ? " that is a copy" : "s that are copies")
  : "all " + c.copies.toLocaleString() + " file" + (c.copies === 1 ? " is a copy" : "s are copies")) + " of photos already counted</span>"
  + ' <button type="button" class="btn copiesbtn" data-copies="' + esc(c.camera) + '">' + (c.copies_deletable ? "Delete copies" : "Show copies") + "</button>";
// a property or cameras picked (not everything): what the page says when they have sent nothing yet, and the way back
const picked = () => !!(S.selection && !S.selection.all);
// its "Show all properties" button goes back to the whole page (the one camera picker at the top is still the only one)
const showAllButtons = el => el.querySelectorAll("[data-selall]").forEach(b => b.onclick = () => selChange("all"));
const allWord = () => "Show " + (propsWithCams().length > 1 ? "all properties" : "all cameras");
function nothingFrom() {
  const n = ((S.selection || {}).cameras || []).length, what = selLabel() || "these cameras";
  return picked() ? "No photos from " + what + " yet. " + (selValue().startsWith("c:") ? "It has" : n === 1 ? "Its camera has" : (selValue().startsWith("p:") ? "Its " : "The ") + n + " cameras have") + " sent nothing so far." : "No photos yet.";
}
let CAMS_ALL = false;   // the Cameras table: only the picked cameras, unless "Show all N cameras" was pressed
function renderCameras() {
  if (!$("cameras")) return;   // the owner's only: folders, clocks, notes
  if (GUEST) {         // a Privileged key with Camera places: where each one is, nothing to change
    morph($("cameras"), '<h2>Cameras</h2><div class="scroll"><table class="summary"><thead><tr><th>Camera</th>' + (manyProps() ? "<th>Property</th>" : "") + "<th>Where it is</th><th>Faces</th></tr></thead><tbody>"
      + S.cameras.map(c => "<tr><td>" + esc(c.name) + "</td>" + (manyProps() ? "<td>" + esc(propName(c.property_id)) + "</td>" : "") + "<td>" + (c.lat == null ? "Not set" : esc((+c.lat).toFixed(5) + ", " + (+c.lon).toFixed(5))) + "</td><td>" + (c.facing == null ? "Not set" : esc(["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.round(c.facing / 45) % 8])) + "</td></tr>").join("")
      + "</tbody></table></div>");
    return;
  }
  const every = (ST && ST.cameras) || S.cameras, inSel = new Set((S.selection || {}).cameras || []);
  const cams = byName((picked() && !CAMS_ALL ? every.filter(c => inSel.has(c.camera)) : every).map(c => ({...c, name: (S.cameras.find(x => x.camera === c.camera) || c).name})));
  morph($("cameras"), '<h2>Cameras</h2><p class="note">One folder per camera in the photo source. Rename them, ' + (manyProps() ? "move them to another property, " : "") + 'add notes or fix their clocks in <a href="#settings/cameras">Settings</a>.</p>'
    + '<div class="scroll"><table class="summary"><thead><tr><th>Camera</th>' + (manyProps() ? "<th>Property</th>" : "") + '<th>Folder</th><th>Photos</th><th>Newest photo</th><th>Clock</th><th>Note</th></tr></thead><tbody>'
    + cams.map(c => { const k = S.cameras.find(x => x.camera === c.camera) || c; return "<tr><td>" + esc(k.name) + defTag(k) + "</td>" + (manyProps() ? "<td>" + esc(propName(k.property_id)) + "</td>" : "") + "<td><code>" + esc(c.camera) + "</code></td><td>" + (c.photos != null ? c.photos.toLocaleString() : "") + copiesNote(c) + "</td><td>" + (c.last_photo ? esc(longTime(c.last_photo)) : "") + "</td><td>" + esc(clockName(k.clock)) + (k.offset_hours ? " " + (k.offset_hours > 0 ? "+" : "") + esc(k.offset_hours) + " h" : "") + "</td><td>" + esc(k.note || "") + "</td></tr>"; }).join("")
    + "</tbody></table></div>"
    + (picked() && every.length > cams.length ? '<p class="note">Showing the ' + cams.length + " camera" + (cams.length === 1 ? "" : "s") + " picked above. "
      + '<button type="button" class="btn" id="camsall">Show all ' + every.length + " cameras</button></p>"
      : picked() && CAMS_ALL ? '<p class="note"><button type="button" class="btn" id="camsall">Show only the cameras picked above</button></p>' : ""));
  $("cameras").querySelectorAll("[data-copies]").forEach(b => b.onclick = () => window.chfCopies.open(b.dataset.copies, camName(b.dataset.copies), {btn: b, onDone: () => look().then(renderCameras)}));
  if ($("camsall")) $("camsall").onclick = () => { CAMS_ALL = !CAMS_ALL; renderCameras(); };
}
// "17:00" -> "5:00 PM"
const hhmmText = t => { const [h, m] = t.split(":").map(Number); return ((h % 12) || 12) + ":" + pad(m) + (h < 12 ? " AM" : " PM"); };
const clockName = c => ({local: "follows daylight saving", always_dst: "stays on daylight time", always_std: "stays on standard time"}[c] || c);
function renderMethod() {
  const gap = CFG ? CFG.visit_gap_minutes : S.visit_gap_minutes || 10;
  morph($("method"), '<h2>How it works</h2><ul class="method">'
    + "<li>“When deer are moving” is a plain count: on how many of the last 3 weeks’ days a visit started in the first 2 hours of shooting light, in the last 2, or in between. Only days a camera ran through those hours count, from the cameras picked at the top, so a camera that was off never looks like a day without deer. With few such days it looks further back and says so.</li>"
    + "<li>“Best first” puts the coming days in a rough order by a model that weighs light, air temperature and the time of year against your own photos" + (F && F.fit_hours ? " (" + (F.fit_hours - (F.fit_hours_left_out || 0)).toLocaleString() + " hours of them)" : "") + ". " + (F && F.fit_note ? esc(F.fit_note) + " " : "") + "It’s a guess: no percentage comes with it.</li>"
    + "<li>The season log shows only what the cameras recorded.</li>"
    + "<li>Each photo’s time comes from EXIF or the file name, corrected for each camera’s clock setting" + (GUEST ? "" : " (Settings → Cameras &amp; properties)") + ".</li>"
    + "<li>Animals are found with MegaDetector, and each animal box is labeled by the species classifier; “checked” photos were confirmed by eye.</li>"
    + "<li>A visit is a run of photos of the same animal no more than " + gap + " minutes apart. “Most in one photo” is the most of that animal in one frame, a minimum head count.</li>"
    + "<li>Light: " + (S.location_set ? (manyProps() ? "sunrise/sunset ±1 h at each property’s location (the default location for properties without one)." : "sunrise/sunset ±1 h for the configured location.") : "day/night from the camera’s IR mode; set your location" + (GUEST ? "" : " (Settings → Location &amp; time)") + " to split out dawn and dusk.") + " Moon phase is computed from the date.</li>"
    + '<li>Weather is hourly model data from <a href="https://open-meteo.com/" rel="noopener">Open-Meteo</a> (CC BY 4.0), fetched by this server for a point rounded to ~10 km.</li>'
    + '<li>Each property’s rut date is a typical date for its state or province, from a table built into this server (dates published by state wildlife agencies; <a href="howto#fine-tune-the-rut-date">sources and how to fine-tune it</a>). Nothing is looked up online. It’s an estimate: check your state’s regulations.</li>'
    + "<li>Rates divide visits by the camera time spent in each condition. With a few months of data, differences of a few tenths are noise.</li>"
    + "<li>Forecast only: this server never sends live alerts. Check your state’s rules on trail cameras, baiting and shooting hours.</li>"
    + (GUEST ? "<li>This is a read-only view someone shared with you. Forecasts and shooting times are estimates, not legal advice: follow your state’s laws on hunting, trail cameras and sharing game sightings.</li></ul>"
      : "<li>Your responsibility: forecasts and shooting times are estimates, not legal advice, and sharing activity with other people is your choice. See “Your responsibility” in the README.</li></ul>"));
}

// ------------------------------------------------------------------ lightbox
// The full-size photo also comes from the photo source: "Loading photo…" over the area until it's there, and after
// about 8 s a hint that the source is slow. Each photo is asked for once (a second click on the same thumbnail, or
// stepping back to one still on its way, waits for the same request); stepping on while one loads is fine, and only
// the newest one asked for is shown. The next one is fetched ahead once this one is in.
let BOX = null, boxSeq = 0, boxSlow = 0, boxFrom = null;
const FULL = new Map();                              // url -> {im, p}: requests made, newest last
function loadFull(url) {
  let x = FULL.get(url);
  if (!x) {
    const im = new Image(); im.decoding = "async"; im.alt = "";
    x = {im, p: new Promise(res => { im.addEventListener("load", () => res(true)); im.addEventListener("error", () => { FULL.delete(url); res(false); }); })};
    if (GUEST) GUEST.blob(url).then(u => { im.src = u; }, e => { if (e instanceof GUEST.Gone) GUEST.signOut(e.message); im.dispatchEvent(new Event("error")); });
    else im.src = url;
    FULL.set(url, x);
    if (FULL.size > 30) FULL.delete(FULL.keys().next().value);
  }
  return x;
}
const lbImg = () => $("lightbox").querySelector(".stage img");
function boxBusy(on, seq) {
  const lb = $("lightbox"), w = lb.querySelector(".lbwait"), st = $("lbstatus");
  clearTimeout(boxSlow); lb.classList.toggle("busy", on); w.hidden = !on; w.querySelector(".slow").hidden = true;
  if (on) { lb.setAttribute("aria-busy", "true"); st.textContent = "Loading photo…";
    boxSlow = setTimeout(() => { if (seq === boxSeq) { w.querySelector(".slow").hidden = false; st.textContent = "Still fetching from your photo source…"; } }, 8000); }
  else { lb.removeAttribute("aria-busy"); st.textContent = ""; }
}
window.chfOpenBox = (list, i) => openBox(list, i);   // the photo viewer, for the models card's "See what changed"
function openBox(list, i) {
  if (BOX && BOX.list[BOX.i].pid === list[i].pid) return;          // a second click on the same photo: it's coming
  boxFrom = document.activeElement; BOX = {list, i, at: Date.now(), vis: null, seen: new Map()}; $("lightbox").hidden = false; enterVisit(); showBox(); $("lightbox").querySelector(".x").focus();
}
// Every photo of a visit. A card (an entry with a key, k) stands for a visit of FIXV[k].v[8] photos: it opens on its best
// photo, and ‹ › , the arrow keys and the strip of small pictures go through that visit's photos only, oldest first
// ("Photo 2 of 5"). Another visit is its own pair of buttons at the top ("Visit 3 of 24", or the up and down keys), so
// it's always clear which of the two a step is. Entries without a key (more photos of the same stump, what a new model
// changed) are single photos: ‹ › go through the list. BOX.vis: {f: the card, photos (null until they're in), j: the one
// shown, partial: they couldn't be loaded, only the card's own photo is there}. The list is asked for only when the
// visit is opened; the server leaves out what this viewer may not open. BOX.seen: the visits opened so far, so one gone
// back to is as it was left, with the photos fixed in it (they aren't of the card's animal any more). A visit marked as no
// animal has no photos to list: only the card's own.
const visitN = x => { const f = x && x.k && FIXV[x.k]; return f && Number.isInteger(f.v[8]) ? (["none", "person", "vehicle"].includes(f.g) ? 1 : f.v[8]) : 0; };
const boxPhoto = () => BOX && BOX.vis && BOX.vis.photos ? BOX.vis.photos[BOX.vis.j] : null;
const boxPid = () => { const P = boxPhoto(); return P ? P.id : BOX.list[BOX.i].pid; };
function enterVisit() {
  const x = BOX.list[BOX.i], had = BOX.seen.get(x); BOX.vis = null;
  if (had && !(had.partial && !had.photos[0].fixed)) { BOX.vis = had; had.j = had.photos ? Math.max(0, had.photos.findIndex(p => p.id === x.pid)) : 0; return; }
  if (visitN(x) > 1) { BOX.vis = {x, f: FIXV[x.k], photos: null, j: 0, partial: false}; BOX.seen.set(x, BOX.vis); loadVisit(BOX.vis); }
}
async function loadVisit(V) {
  const {v, g, ks} = V.f;
  let photos = null;
  try {
    const rows = await api("api/v1/sightings?" + chfPlain.visitQuery(v)), own = V.photos && V.photos[0];
    photos = chfPlain.visitPhotos(rows, chfPlain.groupLabels(g, DEER_KINDS));
    if (own && own.fixed && Array.isArray(rows)) {                 // fixed while the list was missing
      // "Not an animal": in no list any more, so its time is asked for
      if (!own.t && !rows.some(r => r && r.photo_id === own.id)) await api("web/api/photos/" + own.id + "/info").then(p => { if (p && !isNaN(Date.parse(p.ts))) Object.assign(own, {t: p.ts, cam: p.camera || ""}); }, () => {});
      photos = chfPlain.withFixed(photos, rows, own);
    }
  } catch (e) { /* said below */ }
  V.loading = false;
  if (!BOX || BOX.seen.get(V.x) !== V) return;                     // closed meanwhile
  const pid = V.photos ? V.photos[V.j].id : V.x.pid, j = photos ? photos.findIndex(p => p.id === pid) : -1;
  V.partial = j < 0;
  if (j >= 0) { V.photos = photos; V.j = j; }
  else if (!V.photos) V.photos = [{id: V.x.pid, t: "", cam: "", labels: (g === "deer_all" && ks && ks.length ? ks : [g]).map(label => ({label, count: 1, conf: v[5], checked: checked(v[6])}))}];
  if (BOX.vis !== V) return;                                       // on to another visit: it's there when it's gone back to
  boxCap(); boxNav(); drawStrip();
}
// what the server took a photo for: "Probably doe", "Buck + Doe", "Checked by you: buck"
const labName = x => x.name || nameOf(x.label);
function photoWords(P) {
  if (!P.labels.length) return P.now ? "Checked by you: " + P.now.toLowerCase() : "Not counted any more";
  if (P.labels.length > 1) return P.labels.map(labName).join(" + ");
  const x = P.labels[0], w = chfPlain.animalNoun(labName(x));
  return (x.checked ? "Checked by you: " + w : sureText(x.conf, w)) + (x.count > 1 ? " · " + x.count + " " + nouns(w) + " at once" : "");
}
// the visit's cards on the page (the day's, the range's, a gallery's), whatever they were drawn as last
const visitCards = f => { const deer = g => g === "deer_all" || DEER_KINDS.includes(g);
  return [...document.querySelectorAll(".shotbox[data-fixkey]")].filter(b => { const o = FIXV[b.dataset.fixkey];
    return o && (o.g === f.g || (deer(o.g) && deer(f.g))) && o.v[0] <= f.v[1] && o.v[1] >= f.v[0] && o.v[3].split(",").some(c => f.v[3].split(",").includes(c)); }); };
// The strip of small pictures: only the ones in view (and a few beside them) are in the page, whatever the visit's size,
// and a picture is asked for once the strip has stopped there
const THUMB_STEP = 62;
function drawStrip() {
  const el = $("lbstrip"), V = BOX && BOX.vis, more = !!(V && V.photos && !V.partial), msg = $("lbmore");
  msg.hidden = !(V && !more); msg.innerHTML = !V || more ? "" : V.partial && !V.loading ? 'The visit’s other photos couldn’t be loaded. <button type="button" class="btn">Try again</button>'
    : '<i class="spinner" aria-hidden="true"></i> Loading the visit’s ' + V.f.v[8].toLocaleString() + " photos…";
  if (V && V.partial && !V.loading) msg.querySelector("button").onclick = () => { V.loading = true; drawStrip(); loadVisit(V); };
  $("lightbox").classList.toggle("many", !!V);
  el.hidden = !more;
  if (!more) { el.innerHTML = ""; el._V = null; return; }
  if (el._V !== V.photos) { el._V = V.photos; el.innerHTML = '<div style="width:' + V.photos.length * THUMB_STEP + 'px"></div>'; }
  el.scrollLeft = V.j * THUMB_STEP - (el.clientWidth - THUMB_STEP) / 2;
  fillStrip();
}
function fillStrip() {
  const el = $("lbstrip"), V = BOX && BOX.vis; if (el.hidden || !V) return;
  const row = el.firstChild, [a, b] = chfPlain.inView(el.scrollLeft, el.clientWidth || 600, THUMB_STEP, V.photos.length, 3), have = new Map();
  [...row.children].forEach(x => { const j = +x.dataset.j; if (j < a || j >= b) x.remove(); else have.set(j, x); });
  for (let j = a; j < b; j++) {
    const P = V.photos[j], src = thumb(P.id); let x = have.get(j);
    if (!x) { x = document.createElement("button"); x.type = "button"; x.dataset.j = j; x.style.left = j * THUMB_STEP + "px";
      x.innerHTML = '<div class="frame busy"><img alt=""><div class="ph"></div></div>'; x.onclick = () => { if (BOX && BOX.vis === V) { V.j = j; showBox(); } }; row.appendChild(x);
      const im = x.querySelector("img"), go = () => { if (!im.isConnected) return; if (GUEST && !GSEEN.has(src)) { im.dataset.gsrc = src; im.dataset.gq = "1"; GQ.unshift(im); gPump(); } else im.src = GUEST ? GSEEN.get(src) : src; };
      if (SEEN.has(src) || GSEEN.has(src)) go(); else setTimeout(go, 120); }
    x.setAttribute("aria-label", "Photo " + (j + 1) + " of " + V.photos.length + (P.t ? ", " + clock(pt(P.t)) : "")); x.tabIndex = j === V.j ? 0 : -1;
    if (j === V.j) x.setAttribute("aria-current", "true"); else x.removeAttribute("aria-current");
    x.classList.toggle("fixed", !!P.fixed);
  }
}
$("lbstrip").onscroll = () => requestAnimationFrame(fillStrip);
// which arrows there are, and the visit's own buttons at the top
function boxNav() {
  const V = BOX.vis, x = BOX.list[BOX.i], one = visitN(x) > 0, lb = $("lightbox"), j = V ? V.j : one ? 0 : BOX.i, n = V ? (V.photos || [0]).length : one ? 1 : BOX.list.length, bar = $("lbvisit");
  lb.querySelector(".prev").hidden = j === 0; lb.querySelector(".next").hidden = j >= n - 1;
  bar.hidden = !one || BOX.list.length < 2;
  bar.querySelector("span").textContent = "Visit " + (BOX.i + 1).toLocaleString() + " of " + BOX.list.length.toLocaleString();
  bar.querySelector(".pv").disabled = BOX.i === 0; bar.querySelector(".nv").disabled = BOX.i === BOX.list.length - 1;
  if ($("lbwrong")) $("lbwrong").disabled = !!V && !V.photos;       // its other photos are on their way: a moment
  if ($("lbonly")) $("lbonly").hidden = !V;
}
function stepVisit(d) { if (!BOX || !visitN(BOX.list[BOX.i])) return; const i = BOX.i + d; if (i >= 0 && i < BOX.list.length) { BOX.i = i; enterVisit(); showBox(); } }
$("lbvisit").querySelector(".pv").onclick = () => stepVisit(-1); $("lbvisit").querySelector(".nv").onclick = () => stepVisit(1);
// "Wrong animal?" on one photo of a visit: only that photo's animal changes, never the rest of the visit. Its cards say
// what the visit is now, at once, the counts follow, and the viewer stays on the photo.
function fixVisitPhoto() {
  const V = BOX.vis, P = boxPhoto(); if (!P || P.saving) return;
  const kinds = P.labels.map(l => l.label), here = () => BOX && BOX.vis === V && boxPhoto() === P;
  $("lightbox").classList.add("fixing");
  let saved = () => {};
  const o = {target: P.cid ? {correction_id: P.cid} : {photo_id: P.id, from: kinds.length === 1 ? kinds[0] : kinds.length ? V.f.g : undefined},
    from: kinds.length === 1 ? kinds[0] : null, was: photoWords(P), what: "This photo", most: Math.max(1, ...P.labels.map(l => l.count)), key: null,
    kinds: !P.cid && kinds.length > 1 ? P.labels.map(l => ({label: l.label, name: labName(l)})) : null,
    onClose: () => boxMsg(""), here, home: () => visitCards(V.f)[0] || null,
    onPick: (label, name, count) => {
      const old = {labels: P.labels, now: P.now, cid: P.cid, fixed: P.fixed}, kind = o.kind || null;
      P.labels = chfPlain.fixedLabels(P.labels, kind, label, count); P.labels.forEach(l => { if (l.label === label) l.name = name; });
      Object.assign(P, {now: name, cid: null, saving: true, fixed: true});
      const left = V.partial ? (V.f.ks || [V.f.g]) : chfPlain.kindsIn(V.photos, DEER_KINDS);
      const card = pickedOnVisit(visitCards(V.f), deerNames(left, V.f.g, label, name));
      if (here()) { boxCap(); fillStrip(); boxNote("Saving: this photo counts as " + name.toLowerCase() + "…", true); }
      saved = r => { P.saving = false; if (!kind && r && r.correction_id) P.cid = r.correction_id;
        card.done(); if (here()) { boxNote("This photo counts as " + name.toLowerCase() + " now. Your fix changed only this photo."); sameOffer(r, $("lbmsg"), here); } afterPhotoFix(); };
      return () => { P.saving = false; Object.assign(P, old); card.back(); if (here()) { boxCap(); fillStrip(); boxMsg(""); } };
    }, onSaved: r => saved(r)};
  window.chfFix.inside($("lbmsg"), o);
}
// Under the caption: "Wrong animal?" (the Teach labeler, this photo's animals first), "Show this day" (the season
// log on the photo's day) and Download, for the owner only: a shared view's viewer has none of them (they aren't in
// its page). Shared photos stay view-only and revocable (docs/legal-review-shared-photos.md: no save button).
// a short line under the photo (no buttons): what a fix there did
function boxNote(text, busy) { const m = $("lbmsg"); m.innerHTML = '<p class="fixnote" role="status">' + (busy ? '<i class="spinner" aria-hidden="true"></i>' : "") + esc(text) + "</p>"; m.hidden = false; }
function boxMsg(html) { const m = $("lbmsg"); if (!html && window.chfFix && m.querySelector(".fixpanel")) window.chfFix.close();
  m.innerHTML = html || ""; m.hidden = !html; $("lightbox").classList.remove("fixing"); }
function boxActs() {
  const P = boxPhoto(), x = P ? {pid: P.id, t: P.t || BOX.list[BOX.i].t} : BOX.list[BOX.i], d = $("lbdown"), name = "photo-" + x.pid + (x.t ? "-" + x.t.slice(0, 16).replace(/[^0-9]/g, "") : "") + ".jpg";
  boxMsg("");
  if (d && !GUEST) { d.download = name; d.href = full(x.pid); }
  if ($("lbday")) $("lbday").hidden = !x.t;
}
if ($("lbday")) $("lbday").onclick = () => {
  if (!BOX) return; const {t, g} = BOX.list[BOX.i]; if (!t) return;
  const d = t.slice(0, 10); closeBox(false);
  if (location.hash !== "#log") history.replaceState(null, "", "#log");
  seeDay(d, "day", g === logAnimal); $("log").scrollIntoView({block: "start"});
};
// "Wrong animal?" in the viewer: the picker under the photo (fixanimal.js), for this photo's animals (the ones it was
// shown as, when it came from a card). A tap closes it; the viewer stays on the photo and says what it counts as now,
// the cards with this photo behind it change at once (pickedOnCards), and nothing is drawn again
if ($("lbwrong")) $("lbwrong").onclick = () => {
  if (!BOX) return; const x = BOX.list[BOX.i];
  const f = x.k && FIXV[x.k];                                     // its card, maybe fixed since the page was drawn
  if (f && f.cid && f.cid !== x.cid) { x.g = f.g; x.cid = f.cid; }
  if (window.chfFix.isOpen() && !$("lbmsg").hidden) { window.chfFix.close(); boxMsg(""); return; }
  if (BOX.vis) { fixVisitPhoto(); return; }                       // a visit of several photos: this one only
  if (x.saving) return;                                           // the fix before is on its way
  $("lightbox").classList.add("fixing");
  let saved = () => {};
  window.chfFix.inside($("lbmsg"), {target: x.cid ? {correction_id: x.cid} : {photo_id: x.pid, from: x.g || undefined},
    from: x.g && x.g !== "deer_all" ? x.g : null, was: x.was || x.cap.replace(AT_ONCE, ""), what: "This photo", key: null, onClose: () => boxMsg(""),
    here: () => BOX && BOX.list[BOX.i] === x, home: () => x.k ? document.querySelector('.shotbox[data-fixkey="' + CSS.escape(x.k) + '"]') : null,
    onPick: (label, name, count) => {
      const old = {g: x.g, cid: x.cid, was: x.was, cap: x.cap}, sel = x.k ? '.shotbox[data-fixkey="' + CSS.escape(x.k) + '"]' : '.shotbox:has(a.shot[data-pid="' + x.pid + '"])';
      const card = pickedOnCards(sel, name, [count || 1, label, name]), here = () => BOX && BOX.list[BOX.i] === x;
      x.g = label; x.cid = null; x.saving = true; x.was = "Checked by you: " + name.toLowerCase();
      x.cap = x.cap.trim().replace(AT_ONCE, ""); if (old.g && x.cap.startsWith((old.g === "deer_all" ? "Deer" : nameOf(old.g)) + " ")) x.cap = name + x.cap.slice((old.g === "deer_all" ? "Deer" : nameOf(old.g)).length);
      if (here()) boxCap(); boxNote("Saving: it counts as " + name.toLowerCase() + "…", true);
      saved = r => { x.saving = false; if (r && r.correction_id) { x.cid = r.correction_id; const f = x.k && FIXV[x.k]; if (f) FIXV[x.k] = {v: Object.assign(f.v.slice(), {6: "user", 2: count || 1}), g: label, ks: null, cid: r.correction_id}; }
        card.done(); if (here()) { boxNote("It counts as " + name.toLowerCase() + " now."); sameOffer(r, $("lbmsg"), here); } refreshQuiet(); };
      return () => { x.saving = false; Object.assign(x, old); card.back(); if (here()) { boxCap(); boxMsg(""); } };
    }, onSaved: r => saved(r)});
};
const AT_ONCE = / · \d+ [^·]*? at once/;     // the most in one photo of the visit: not about this photo
function boxCap() {
  const x = BOX.list[BOX.i], V = BOX.vis, P = boxPhoto(), el = $("lightbox").querySelector(".cap");
  if (P && !V.partial) el.innerHTML = "<b>Photo " + (V.j + 1).toLocaleString() + " of " + V.photos.length.toLocaleString() + "</b>" + (P.t ? " · " + esc(clock(pt(P.t))) : "") + " · " + esc(photoWords(P)) + "<small>" + (P.t ? esc(fmtDay(pt(P.t))) + " · " : "") + esc(camName(P.cam || V.f.v[3].split(",")[0])) + "</small>";
  else if (P && P.fixed) el.textContent = photoWords(P);
  else el.textContent = x.cap + (visitN(x) ? "" : "  (" + (BOX.i + 1) + " of " + BOX.list.length + ")");
}
// a link in the viewer's message (Settings → Advanced) goes there: the viewer closes first
$("lbmsg").onclick = e => { if (e.target.closest("a[href]")) closeBox(false); };
function showBox() {
  const lb = $("lightbox"), url = full(boxPid()), seq = ++boxSeq;
  lb.classList.remove("bad"); boxActs(); boxCap(); boxNav(); drawStrip();
  if (lbImg().dataset.url === url) { boxBusy(false); return; }
  const f = loadFull(url);
  boxBusy(true, seq);
  f.p.then(ok => {
    if (seq !== boxSeq || !BOX) return;                              // a newer photo was asked for: leave this one
    boxBusy(false);
    if (!ok) { lb.classList.add("bad"); const none = document.createElement("img"); none.alt = ""; lbImg().replaceWith(none); return; }
    f.im.dataset.url = url; if (lbImg() !== f.im) lbImg().replaceWith(f.im);   // the very image that loaded: no second request
    const V = BOX.vis, ahead = V ? V.photos && V.photos[V.j + 1] : BOX.list[BOX.i + (visitN(BOX.list[BOX.i]) ? NaN : 1)], later = window.requestIdleCallback || (fn => setTimeout(fn, 300));
    if (ahead) later(() => { if (seq === boxSeq && BOX) loadFull(full(ahead.id || ahead.pid)); });
  });
}
// closing puts the keyboard back on the thumbnail it came from (found again by photo if the gallery was redrawn);
// "Show this day" and "Wrong animal?" go somewhere else, and take the focus there instead
function closeBox(back) {
  const x = BOX && BOX.list[BOX.i], pid = x && x.pid, f = x && x.k && FIXV[x.k];
  boxSeq++; boxBusy(false); boxMsg(""); const lb = $("lightbox"); lb.hidden = true; lb.classList.remove("bad"); BOX = null;
  let to = boxFrom; boxFrom = null;
  if (back === false) return;
  if (to && !to.isConnected) to = document.querySelector('a.shot[data-pid="' + pid + '"]') || (f && visitCards(f).map(b => b.querySelector("a.shot"))[0]);
  if (to && to.focus) to.focus();
}
function stepBox(d) {
  if (!BOX) return; const V = BOX.vis;
  if (V) { const j = V.j + d; if (V.photos && j >= 0 && j < V.photos.length) { V.j = j; showBox(); } return; }
  if (visitN(BOX.list[BOX.i])) return;                              // a visit of one photo: the next visit has its own button
  const j = BOX.i + d; if (j >= 0 && j < BOX.list.length) { BOX.i = j; showBox(); }
}
$("lightbox").querySelector(".x").onclick = () => closeBox(); $("lightbox").querySelector(".prev").onclick = () => stepBox(-1);
$("lightbox").querySelector(".next").onclick = () => stepBox(1);
// a click on the dark background closes it, but not the second click of a double-click that opened it
$("lightbox").onclick = e => { if (BOX && (e.target.id === "lightbox" || e.target.classList.contains("stage")) && Date.now() - BOX.at > 500) closeBox(); };
// the viewer is modal: Tab and Shift+Tab go round its own buttons (last to first), never onto the page behind it
const boxStops = () => [...$("lightbox").querySelectorAll("button, a[href]")].filter(el => !el.hidden && !el.disabled && el.tabIndex >= 0 && el.offsetParent !== null);
document.addEventListener("keydown", e => { if (!BOX) return;
  if (e.key === "Escape") { if ($("lightbox").classList.contains("fixing") && window.chfFix.isOpen()) { window.chfFix.close(); boxMsg(""); $("lbwrong").focus(); } else closeBox(); }
  else if (e.key === "Tab") { const f = boxStops(); if (!f.length) return; const i = f.indexOf(document.activeElement);
    if (i < 0 || (e.shiftKey && i === 0) || (!e.shiftKey && i === f.length - 1)) { e.preventDefault(); f[e.shiftKey ? f.length - 1 : 0].focus(); } }
  else if (e.target.closest && e.target.closest("select, .fixpanel")) return;   // the picker's own keys stay its own
  else if (e.key === "ArrowLeft") stepBox(-1); else if (e.key === "ArrowRight") stepBox(1);
  else if (e.key === "ArrowUp" || e.key === "ArrowDown") { e.preventDefault(); stepVisit(e.key === "ArrowUp" ? -1 : 1); } });
// a swipe on the photo is ‹ or ›, on a touch screen (one finger, not zoomed in)
let swipe = null;
const lbStage = $("lightbox").querySelector(".stage"), zoomed = () => window.visualViewport && visualViewport.scale > 1.05;
lbStage.addEventListener("touchstart", e => { swipe = e.touches.length === 1 && !zoomed() ? {x: e.touches[0].clientX, y: e.touches[0].clientY} : null; }, {passive: true});
lbStage.addEventListener("touchend", e => { const s = swipe, t = e.changedTouches[0]; swipe = null; if (!s || !t || e.touches.length || zoomed()) return;
  const dx = t.clientX - s.x, dy = t.clientY - s.y; if (Math.abs(dx) > 60 && Math.abs(dx) > 1.5 * Math.abs(dy)) stepBox(dx < 0 ? 1 : -1); }, {passive: true});
// and if focus gets out anyway (a click on the page's edge, a screen reader's jump), it comes back to Close
document.addEventListener("focusin", e => { if (BOX && !$("lightbox").contains(e.target)) $("lightbox").querySelector(".x").focus(); });

// ------------------------------------------------------------------ settings
// Settings' form tables put each field's name in the row's first cell: give the field that name too (screen readers
// read it), unless it has a label of its own. Cards fill in after loading, so a watcher labels what each one adds.
function labelFields(root) {
  root.querySelectorAll("table.form tr").forEach(tr => { const c = tr.children; if (c.length < 2) return;
    const t = ((c[0].firstChild && c[0].firstChild.textContent) || c[0].textContent).trim(); if (!t) return;
    c[1].querySelectorAll("input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=range]),select,textarea").forEach(el => {
      if (el.hasAttribute("aria-label") || el.closest("label") || (el.id && root.querySelector('label[for="' + el.id + '"]'))) return;
      el.setAttribute("aria-label", t); }); });
}
let LABEL_OBS = null;
function watchLabels(root) {
  labelFields(root);
  if (LABEL_OBS || !window.MutationObserver) return;
  LABEL_OBS = new MutationObserver(() => labelFields($("setgrid"))); LABEL_OBS.observe(root, {childList: true, subtree: true});
}
function card(title, body) { return '<div class="card scard"><h3>' + esc(title) + "</h3>" + body + "</div>"; }
// Settings: sections of cards, with a section list beside it (wrapped buttons above it on phones).
// #settings/<section> links straight to one. Advanced starts folded, unless the models still need downloading.
const SET_SECTIONS = [["phone", "Connect your phone"], ["status", "Status"], ["photos", "Photos"], ["cameras", "Cameras & properties"], ["location", "Location & time"],
  ["animals", "Animals"], ["sharing", "Sharing & access"], ["backup", "Backup & restore"], ["advanced", "Advanced"], ["help", "Help"]];
const secTitle = id => SET_SECTIONS.find(s => s[0] === id)[1];
// body: the section's cards; [left, right] when there are several: two columns on a wide screen, one after the other on others
function setSection(id, blurb, body, folded) {
  if (Array.isArray(body)) body = body.map(b => '<div class="setpart">' + b + "</div>").join("");
  const head = '<h2 class="sechd">' + esc(secTitle(id)) + '</h2><p class="note">' + esc(blurb) + "</p>";
  return folded !== undefined ? '<details class="setsec" id="set-' + id + '" data-sec="' + id + '"' + (folded ? "" : " open") + '><summary>' + head + '</summary><div class="setcol">' + body + "</div></details>"
    : '<section class="setsec" id="set-' + id + '" data-sec="' + id + '">' + head + '<div class="setcol">' + body + "</div></section>";
}
// Help: the How to page (this server, works without internet) and the user guide (the help website, or the same guide
// on GitHub if that can't be reached). Settings is the owner's only, so a share key never sees these links here.
const GUIDE_SITE = "https://ilikehamradio.github.io/CheapHunterForecast/user-guide.html";
const GUIDE_GITHUB = "https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/user-guide.md";
const HELP_CARD = () => '<ul class="helplist">'
  + (CFG && CFG.new_pages ? '<li><a href="next/" data-test="settings-new-pages-link"><b>Open the new pages</b></a><span class="note">The same server in the look of the CheapHunter app. You stay signed in.</span></li>' : "")
  + '<li><a href="#method" data-test="settings-method-link"><b>How it works</b></a><span class="note">How the forecast numbers are made, at the bottom of the report.</span></li>'
  + '<li><a href="howto" data-test="settings-howto-link"><b>How to</b></a><span class="note">Search the how-tos: steps and a picture of the screen for each. On this server, so it works without internet.</span></li>'
  + '<li><a href="' + GUIDE_SITE + '" target="_blank" rel="noopener noreferrer" data-test="settings-guide-link"><b>User guide</b></a><span class="note">Every how-to on one page, on the help website. '
  + '<a href="' + GUIDE_GITHUB + '" target="_blank" rel="noopener noreferrer" data-test="settings-guide-github-link">The same guide on GitHub</a>, if the website won’t open.</span></li></ul>';
const settingsNav = () => '<nav class="setnav" id="setnav" aria-label="Settings sections">'
  + SET_SECTIONS.map(([id, t]) => '<a href="#settings/' + id + '" data-sec="' + id + '">' + esc(t) + "</a>").join("") + "</nav>";
// Settings shows one section at a time (the section list picks it; #settings/<section> links straight to one).
// "allsec" (localStorage chf-allsec=1, for the screenshot and layout tools) shows them all on one page instead.
let CUR_SEC = "status";
const allSections = () => $("setgrid") && $("setgrid").classList.contains("allsec");
function showSection(id) {
  if (!$("set-" + id)) id = "status";
  CUR_SEC = id;
  document.querySelectorAll("#setgrid .setmain>.setsec").forEach(x => x.classList.toggle("cur", x.dataset.sec === id));
  const sec = $("set-" + id); if (sec && sec.tagName === "DETAILS") sec.open = true;
  markSection(id);
}
// open whatever folds it (its section first), then bring it into view
function revealSetting(el, smooth) {
  if (!el) return;
  window.chfKeep.stop();
  const sec = el.closest && el.closest(".setsec"); if (sec && !sec.classList.contains("cur")) showSection(sec.dataset.sec);
  for (let d = el.closest("details"); d; d = d.parentElement && d.parentElement.closest("details")) d.open = true;
  el.scrollIntoView({behavior: smooth ? "smooth" : "auto", block: "start"});
}
function goSettingsSection(smooth) {
  const id = location.hash.split("/")[1];
  if (id === "here" && $("sethere")) { showSection("photos"); revealSetting($("sethere"), smooth); return; }   // setup's SD card / SFTP choice
  if (allSections()) { if (id && $("set-" + id)) { revealSetting($("set-" + id), smooth); markSection(id); if (!smooth) holdSection(id); } return; }
  showSection(id || CUR_SEC);
  // the section starts at the top of Settings: bring that into view (the section list stays above it)
  const top = $("settings"); if (top && (id || smooth)) top.scrollIntoView({behavior: smooth ? "smooth" : "auto", block: "start"});
}
// a link straight to a section: keep it in place while the cards above it are still loading (they grow), until
// the person scrolls or does anything else, or for a few seconds
let SEC_HOLD = null;
function holdSection(id) {
  if (SEC_HOLD) SEC_HOLD();
  const main = document.querySelector("#setgrid .setmain"), evs = ["wheel", "touchstart", "keydown", "mousedown"];
  if (!main || !window.ResizeObserver) return;
  const ro = new ResizeObserver(() => { const el = $("set-" + id); if (el && el.isConnected) el.scrollIntoView({block: "start"}); });
  const stop = () => { ro.disconnect(); evs.forEach(e => removeEventListener(e, stop, true)); clearTimeout(t); SEC_HOLD = null; };
  const t = setTimeout(stop, 4000);
  evs.forEach(e => addEventListener(e, stop, true)); ro.observe(main); SEC_HOLD = stop;
}
function markSection(id) {
  document.querySelectorAll("#setnav a").forEach(a => { if (a.dataset.sec === id) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current"); });
  const on = document.querySelector('#setnav a[aria-current]'), nav = $("setnav");
  if (on && nav && nav.scrollWidth > nav.clientWidth) nav.scrollLeft = on.offsetLeft - (nav.clientWidth - on.offsetWidth) / 2;   // the chip bar keeps it in view
}
let SEC_OBS = null, TABS_OBS = null;
// the sticky tab bar's height (--tabsh), so a tapped tab's heading and Settings' section list stop just under it:
// on a phone the bar wraps to two or three rows. Measured again whenever it changes (it wraps as the page settles).
function watchTabs() {
  const tabs = document.querySelector("nav.tabs"); if (!tabs) return;
  const setH = () => { if (tabs.offsetHeight) document.documentElement.style.setProperty("--tabsh", tabs.offsetHeight + "px"); };
  setH(); if (window.ResizeObserver && !TABS_OBS) { TABS_OBS = new ResizeObserver(setH); TABS_OBS.observe(tabs); }
}
function bindSettingsNav() {
  watchTabs();
  document.querySelectorAll("#setnav a").forEach(a => a.onclick = e => { e.preventDefault();
    history.replaceState(null, "", "#settings/" + a.dataset.sec); goSettingsSection(true); });
  if (SEC_OBS) SEC_OBS.disconnect();
  if (!allSections() || !window.IntersectionObserver) return;   // one section at a time: showSection marks it
  SEC_OBS = new IntersectionObserver(es => { const v = es.filter(x => x.isIntersecting); if (v.length) markSection(v[0].target.dataset.sec); }, {rootMargin: "-20% 0px -70% 0px"});
  document.querySelectorAll(".setsec").forEach(s => SEC_OBS.observe(s));
}
// storage.js has the server's own storage: unfold the copy-onto-this-server cards when one is in use, and add the
// Import card (live SD-card and SFTP copies) only when there's a way in for them
// (h: this drawing's fold; Settings drawn again meanwhile means a newer storage answer fills the new one)
function storeLoaded(d, h) {
  const used = d.drive.present || d.drive.uses_library || d.sftp.enabled || d.sd.enabled;
  if (!h || !h.isConnected || $("impcard")) return null;
  if (used) h.open = true;
  if (!(d.sftp.enabled || d.sd.enabled)) return null;
  h.insertAdjacentHTML("beforebegin", card("Import", '<div id="impcard" aria-live="polite"><p class="spin">Loading…</p></div>'));
  return $("impcard");
}
const propOpts = sel => S.properties.map(p => '<option value="' + p.property_id + '"' + (p.property_id === sel ? " selected" : "") + ">" + esc(p.name) + "</option>").join("");
const num = v => v === "" ? null : Number(v);
// the Cameras, Feeder and Visits cards come from the season (S): drawn again in place after every reload
// the property the Feeder card shows, once the owner picked another one than the season's (kept across redraws)
let FEEDER_PID = null;
// each camera is one folded row (name · property · facing) that opens to its form; the open ones stay open when
// the card is drawn again. One camera, or the screenshot tools' all-on-one-page mode: open from the start.
const CAM_OPEN = new Set();
// the Cameras card keeps the order it was first drawn in while Settings stays open: a renamed camera stays where it
// was instead of jumping to its new place by name (it sorts again when Settings is opened next, or the page loaded).
// New cameras go at the end, by name.
let CAM_ORDER = null;
function camsInPlace() {
  const at = new Map((CAM_ORDER || []).map((id, i) => [id, i]));
  const out = S.cameras.filter(c => at.has(c.camera)).sort((a, b) => at.get(a.camera) - at.get(b.camera)).concat(S.cameras.filter(c => !at.has(c.camera)));
  CAM_ORDER = out.map(c => c.camera);
  return out;
}
const defTag = c => c.default ? ' <span class="tag">Default</span>' : "";   // the camera for new uploads
const camSummary = (c, many) => [c.name || c.camera, many ? propName(c.property_id) : "", c.facing == null || c.facing === "" ? "" : window.chfFacing.word(c.facing)].filter(Boolean).join(" · ");
// Which cameras watch the same spot (views.py): worked out from each camera's location, facing, field of view and
// how far it sees, or set by hand with "Same spot as" (which always wins). Their sightings count as one visit.
const VIEWS = () => S.views || {groups: [], cameras: {}, default_range_m: 30};
const viewGroupOf = cam => { const v = VIEWS(), i = (v.cameras[cam] || {}).group; return i == null ? null : v.groups[i]; };
// what's picked now: auto, own or same (a group set by hand), and the other cameras of its group, however it was made
const viewValue = c => ({hand: "same", own: "own"})[(VIEWS().cameras[c.camera] || {}).view] || "auto";
const viewMates = c => ((viewGroupOf(c.camera) || {}).cameras || []).filter(x => x !== c.camera);
// the cameras that come along with the checked ones: they're in a group of their own with one of them now
function viewJoins(c, checked) {
  const mine = viewMates(c), out = new Set();
  checked.forEach(x => { if (!mine.includes(x)) ((viewGroupOf(x) || {}).cameras || []).forEach(y => { if (y !== c.camera && !checked.includes(y)) out.add(y); }); });
  return [...out];
}
// what the map says about it, in words, under the select
function viewNote(c) {
  const st = VIEWS().cameras[c.camera] || {}, g = viewGroupOf(c.camera), others = g ? g.cameras.filter(x => x !== c.camera).map(camName) : [];
  if (st.view === "own") return "Set by hand: counted on its own.";
  if (st.view === "hand") return "Set by hand: the same spot as " + others.join(", ") + ".";
  if (!st.placed) return "Give it a location and a facing, and the server works out which cameras see the same ground.";
  return others.length ? "From the map: its view overlaps " + others.join(", ") + "." : "From the map: no other camera’s view overlaps it.";
}
function viewSelect(c, many) {
  const val = viewValue(c), mates = viewMates(c);
  const opt = (v, l) => '<label class="ck"><input type="radio" name="view" value="' + v + '"' + (v === val ? " checked" : "") + "> <span>" + l + "</span></label>";
  return '<div class="samespot" role="radiogroup" aria-label="Same spot as">' + opt("auto", "Work it out from the map") + opt("own", "No other camera (count it on its own)") + opt("same", "These cameras:")
    + '<div class="spotcams" role="group" aria-label="These cameras"' + (val === "same" ? "" : " hidden") + ">"
    + S.cameras.filter(x => x.camera !== c.camera).map(x => '<label class="ck"><input type="checkbox" name="with" value="' + esc(x.camera) + '"' + (mates.includes(x.camera) ? " checked" : "") + "> <span>"
      + esc(x.name || x.camera) + (many && x.property_id !== c.property_id ? ' <small class="note">' + esc(propName(x.property_id)) + "</small>" : "") + "</span></label>").join("") + "</div></div>"
    + '<small class="note spotjoin" aria-live="polite"></small><small class="note">' + esc(viewNote(c)) + "</small>";
}
const viewChecked = f => [...f.querySelectorAll('[name="with"]:checked')].map(x => x.value);
// These cameras: their list shows only with that choice, and a line says who else joins
function drawSpot(f) {
  const c = S.cameras.find(x => x.camera === f.dataset.cam), box = f.querySelector(".spotcams");
  if (!c || !box) return;
  const same = f.elements.view.value === "same", joins = same ? viewJoins(c, viewChecked(f)) : [];
  box.hidden = !same;
  f.querySelector(".spotjoin").textContent = joins.length ? "Joins too: " + joins.map(camName).join(", ") + " (in a group with a camera you checked)." : "";
}
// the groups at the top of the card, in plain words
function viewGroupsHtml() {
  const gs = VIEWS().groups;
  if (!gs.length) return "";
  return '<div class="viewgroups" role="note"><b>Cameras that watch the same spot</b> <small class="note">(their sightings count as one visit)</small><ul>'
    + gs.map(g => { const ps = new Set(g.cameras.map(c => (S.cameras.find(x => x.camera === c) || {}).property_id)), across = ps.size > 1;   // across properties: say where each one is
      const ns = g.cameras.map((c, i) => g.names[i] + (across ? " (" + propName((S.cameras.find(x => x.camera === c) || {}).property_id) + ")" : ""));
      return "<li>" + esc(ns.length === 2 ? ns.join(" and ") : ns.slice(0, -1).join(", ") + " and " + ns[ns.length - 1]) + ' <small class="note">' + (g.how === "hand" ? "set by hand" : "from the map") + "</small></li>"; }).join("") + "</ul></div>";
}
function camCards() {
  const dflt = S.cameras.find(c => c.default);
  const fd = S.feeder || {}, many = manyProps(), allOpen = S.cameras.length === 1 || store.get("allsec") === "1";
  const cams = '<p class="note">Open a camera to change its name, note, location or facing. Names and notes change instantly.'
      + (many ? " Moving a camera to another property regroups its visits there and uses that property’s location for sun times and weather." : "") + "</p>"
      + viewGroupsHtml()
    + camsInPlace().map(c => '<details class="camrow" data-cam="' + esc(c.camera) + '"' + (allOpen || CAM_OPEN.has(c.camera) ? " open" : "") + "><summary><b>" + esc(camSummary(c, many)) + "</b>" + defTag(c)
      + (c.name && c.name !== c.camera ? ' <span class="note">(' + esc(c.camera) + ")</span>" : "") + "</summary>"
      + '<form class="camform" data-unsaved data-cam="' + esc(c.camera) + '">'
      + '<table class="form"><tr><td>Name</td><td><input type="text" name="name" maxlength="80" required value="' + esc(c.name) + '"></td></tr>'
      + (many ? '<tr><td>Property</td><td><select name="property_id">' + propOpts(c.property_id) + "</select></td></tr>" : "")
      + '<tr><td>Note</td><td><input type="text" name="note" maxlength="500" value="' + esc(c.note || "") + '"></td></tr>'
      + '<tr><td>Default camera</td><td><label class="ck camdef"><input type="checkbox" name="default"' + (c.default ? " checked" : "") + "> Use this camera for new uploads</label>"
      + (dflt && dflt !== c ? '<br><small class="note">Now: ' + esc(dflt.name || dflt.camera) + "</small>" : "") + "</td></tr>"
      + '<tr><td>Location</td><td><input class="num" type="number" name="lat" data-ll="lat" step="any" min="-90" max="90" placeholder="lat" aria-label="Latitude" value="' + (c.lat == null ? "" : esc(c.lat)) + '"> <input class="num" type="number" name="lon" data-ll="lon" step="any" min="-180" max="180" placeholder="lon" aria-label="Longitude" value="' + (c.lon == null ? "" : esc(c.lon)) + '"> <small class="note">optional; filled from photo GPS</small><br>' + window.chfLatLon.hint() + "</td></tr>"
      + '<tr><td>Facing</td><td>' + window.chfFacing.html(c.facing, c.fov) + "</td></tr>"
      + '<tr><td>Sees up to</td><td><input class="num" type="number" name="range_m" min="3" max="150" step="1" inputmode="numeric" placeholder="' + VIEWS().default_range_m + '" aria-label="How far it sees, in meters" value="' + (c.range_m == null ? "" : esc(c.range_m)) + '"> meters <small class="note">how far it notices animals (trigger and flash); blank: ' + VIEWS().default_range_m + " m</small></td></tr>"
      + (S.cameras.length > 1 ? '<tr><td>Same spot as</td><td>' + viewSelect(c, many) + "</td></tr>" : "") + "</table>"
      + '<details class="camtime"' + (store.get("allsec") === "1" ? " open" : "") + '><summary>Photo times wrong?</summary><p class="note">Set the camera’s clock and offset. Changing them updates its photo times in seconds; photos aren’t processed again.</p><table class="form">'
      + '<tr><td>Clock</td><td><select name="clock">' + ["local", "always_dst", "always_std"].map(k => '<option value="' + k + '"' + (k === c.clock ? " selected" : "") + ">" + clockName(k) + "</option>").join("") + "</select></td></tr>"
      + '<tr><td>Offset</td><td><input class="num" type="number" name="offset_hours" step="0.25" min="-24" max="24" value="' + esc(c.offset_hours || 0) + '"> hours</td></tr></table></details>'
      + '<div class="row"><button class="btn primary" type="submit">Save</button><span class="msg"></span></div></form></details>').join("") || '<p class="note">No cameras yet: they appear when photos are found.</p>';
  const feeder = '<form id="feederform" data-unsaved><p class="note">An automatic feeder’s drop times are shown on the forecast. Record keeping only: check your state’s baiting rules.</p><table class="form">'
    + (many ? '<tr><td><label for="fdprop">Property</label></td><td><select id="fdprop" name="property" data-nodirty>' + propOpts(FEEDER_PID || fd.property_id || 1) + "</select></td></tr>" : "")
    + '<tr><td><label for="fdon">Feeder</label></td><td><label class="ck"><input type="checkbox" id="fdon" name="enabled"' + (fd.enabled ? " checked" : "") + "> Automatic feeder in use</label></td></tr>"
    + '<tr><td><label for="fdsince">Since</label></td><td><input type="date" id="fdsince" name="since" value="' + esc(fd.since || "") + '"></td></tr>'
    // the feeding times as chips (6:30 AM ✕) with + Add a time (the browser's own time picker); the hidden box holds
    // them as the server keeps them ("06:30, 17:00"), so Not saved yet and Save work as with any other box
    + '<tr><td><label for="fdnew">When it feeds</label></td><td><input type="text" id="fdtimes" name="times" hidden value="' + esc((fd.times || []).join(", ")) + '">'
    + '<div class="chips fdchips" id="fdchips" role="group" aria-label="Feeding times"></div>'
    + '<div class="row"><input type="time" id="fdnew" data-nodirty aria-label="New feeding time"><button class="btn" type="button" id="fdadd">+ Add a time</button></div></td></tr>'
    + '<tr><td><label for="fdsec">How long it spins (seconds)</label></td><td><input class="num" type="number" id="fdsec" name="seconds" min="0" max="600" value="' + (fd.seconds == null ? "" : fd.seconds) + '"></td></tr></table>'
    + '<div class="row"><button class="btn primary" type="submit">Save</button><span class="msg"></span></div></form>';
  const refills = '<p class="note">Each time you were at a camera (a card pull, a refill, a check). Deer often stay away for a while after people visit, so these count toward “since people were there” in the forecast, with the people the cameras saw.</p>'
    + visitForm("refillform", "Save");
  return {cams, feeder, refills};
}
// "I was at a camera" (A11/F16): a trip to the cameras (a card pull, a refill, a check). The Season log's button and
// Settings → Visits to the spot both use this form and send it to api/v1/refills: which camera (or a whole property),
// what you did, when (Just now is picked, with This morning and Yesterday; the box is filled in and stays for other
// times) and a note. The CheapHunter app's "I was at a camera" asks the same.
// "removed": the camera is no longer out, so the forecast stops waiting for its photos (it needs the camera picked)
const VISIT_KINDS = [["card", "Pulled the card"], ["refill", "Filled the feeder"], ["check", "Checked the camera"], ["removed", "Took the camera down"], ["other", "Something else"]];
const visitKind = k => (VISIT_KINDS.find(x => x[0] === k) || [k, ""])[1];
const isoMin = t => new Date(t).toISOString().slice(0, 16);
// the quick times, in the server's time zone: This morning (8 AM today) only once it's past 8 AM
function visitWhen() {
  const n = nowT(), d = n - n % DAY, out = [["now", "Just now", n]];
  if (n - d >= 8.5 * 3600e3) out.push(["morning", "This morning", d + 8 * 3600e3]);
  out.push(["yesterday", "Yesterday", n - DAY]);
  return out;
}
// the camera to start on: the one the page's Cameras: picker shows, or its property, or the only camera
function visitStart() {
  const v = selValue();
  if (v.startsWith("c:") && S.cameras.some(c => c.camera === v.slice(2))) return v;
  if (v.startsWith("p:")) return v;
  return S.cameras.length === 1 ? "c:" + S.cameras[0].camera : "";
}
function visitForm(id, go, cancel) {
  const PW = propsWithCams(), multi = PW.length > 1 || manyProps(), start = visitStart(), n = id;
  const opt = (v, l) => '<option value="' + esc(v) + '"' + (v === start ? " selected" : "") + ">" + esc(l) + "</option>";
  const props = multi ? (S.properties || []) : (S.properties || []).slice(0, 1);
  let cams = start ? "" : '<option value="" selected disabled>Pick a camera…</option>';
  props.forEach(p => { const cs = camsOf(p.property_id);
    const o = cs.map(c => opt("c:" + c.camera, c.name)).join("") + opt("p:" + p.property_id, cs.length ? "Several cameras" + (multi ? " at " + p.name : "") : "Somewhere at " + p.name);
    cams += multi ? '<optgroup label="' + esc(p.name) + '">' + o + "</optgroup>" : o; });
  const radios = (name, list, pick) => list.map(([v, l]) => '<label class="vchip"><input type="radio" name="' + name + '" value="' + v + '"' + (v === pick ? " checked" : "") + "><span>" + l + "</span></label>").join("");
  const w = visitWhen();
  return '<form id="' + id + '" class="visitform" novalidate>'
    + '<div class="vrow"><label class="vlab" for="' + n + '-cam">Which camera?</label><select id="' + n + '-cam" name="where" required>' + cams + "</select></div>"
    + '<fieldset class="vrow"><legend class="vlab">What did you do?</legend><div class="vchips">' + radios("kind", VISIT_KINDS, "") + "</div></fieldset>"
    + '<fieldset class="vrow"><legend class="vlab">When?</legend><div class="vchips">' + radios("when", w.map(x => [x[0], x[1]]), "now")
    + '<input type="datetime-local" name="ts" required aria-label="Date and time" value="' + isoMin(w[0][2]) + '" max="' + isoMin(w[0][2] + 3600e3) + '"></div></fieldset>'
    + '<div class="vrow"><label class="vlab" for="' + n + '-note">Note</label><input id="' + n + '-note" type="text" name="note" maxlength="200" placeholder="optional, e.g. new batteries"></div>'
    + '<div class="row"><button class="btn primary" type="submit">' + go + "</button>" + (cancel ? '<button class="btn" type="button" data-cancel>Cancel</button>' : "") + '<span class="msg" role="status"></span></div></form>';
}
function bindVisitForm(f, after, cancel) {
  const ts = f.elements.ts;
  f.querySelectorAll('input[name="when"]').forEach(r => r.onchange = () => { const x = visitWhen().find(y => y[0] === r.value); if (x) ts.value = isoMin(x[2]); });
  ts.oninput = () => f.querySelectorAll('input[name="when"]').forEach(r => { r.checked = false; });
  const c = f.querySelector("[data-cancel]");
  if (c && cancel) c.onclick = cancel;
  f.onsubmit = async e => { e.preventDefault(); const msg = f.querySelector(".msg"), where = f.elements.where.value;
    if (!where) { msg.textContent = "Pick the camera you were at."; f.elements.where.focus(); return; }
    if (!ts.value) { msg.textContent = "Pick when you were there."; ts.focus(); return; }
    const picked = f.querySelector('input[name="when"]:checked');
    if (picked && picked.value === "now") ts.value = isoMin(nowT());    // the form may have been open a while
    if (ts.value > isoMin(nowT() + 3600e3)) { msg.textContent = "That’s in the future: pick when you were there."; ts.focus(); return; }
    const kind = f.querySelector('input[name="kind"]:checked');
    if (kind && kind.value === "removed" && !where.startsWith("c:")) { msg.textContent = "Pick the camera you took down."; f.elements.where.focus(); return; }
    const body = {ts: ts.value.length === 16 ? ts.value + ":00" : ts.value, note: f.elements.note.value.trim(), kind: kind ? kind.value : ""};
    if (where.startsWith("c:")) body.camera = where.slice(2); else body.property_id = +where.slice(2);
    msg.textContent = "";
    try { await api("api/v1/refills", {method: "POST", body, btn: sub(e), ok: "Saved: you were at " + (body.camera ? camName(body.camera) : propName(body.property_id)) + " " + longTime(body.ts)});
      f.elements.note.value = ""; f.querySelectorAll('input[name="kind"]').forEach(r => { r.checked = false; });
      const now = f.querySelector('input[name="when"][value="now"]'); if (now) now.checked = true; ts.value = isoMin(nowT());
      await after(); } catch (err) { oops(err); } };
}
// the Season log's "I was at a camera" (the owner's only): opens the form under the heading; the calendar shows the
// new people tag at once. Cancel (or the button again) folds it away
function bindLogVisit() {
  const b = $("logvisit"), box = $("logvisitbox");
  if (!b || !box) return;
  const close = () => { box.hidden = true; b.setAttribute("aria-expanded", "false"); b.focus(); };
  b.onclick = () => {
    if (!box.hidden) { close(); return; }
    box.innerHTML = '<p class="note">Checked a card or filled a feeder? Tell the forecast: deer often stay away for a while after people visit. '
      + 'Every trip you logged is in <a href="#settings/cameras">Settings → Cameras &amp; properties → Visits to the spot</a>.</p>' + visitForm("logvisitform", "Save", true);
    box.hidden = false; b.setAttribute("aria-expanded", "true");
    bindVisitForm($("logvisitform"), async () => { box.hidden = true; b.setAttribute("aria-expanded", "false"); b.focus({preventScroll: true}); afterSave({forecast: true}); }, close);
    $("logvisitform").elements.where.focus();
  };
}
function drawCamCards() {
  const h = camCards();
  // only what changed (morph): an unchanged row or field stays as it is, with anything typed in it
  morph($("camsbox"), h.cams); morph($("feederbox"), h.feeder); morph($("refillbox"), h.refills);
  bindCamCards();
}
function renderSettings() {
  CAM_ORDER = null;    // opened again: the cameras sort by name
  const {cams, feeder, refills} = camCards();
  const wait = '<p class="spin">Loading…</p>';
  // the copy-onto-this-server cards (storage.js) sit folded under Photos until one of them is in use (storeLoaded)
  const here = '<details class="sethere" id="sethere"><summary>Keep photos on this server: USB drive, SFTP inbox, SD cards</summary>'
    + '<p class="note">For copying photos onto this server itself, instead of reading them from storage elsewhere.</p><div class="setcol">'
    + card("Storage", '<div id="stcard" class="stcard">' + wait + "</div>") + card("SFTP inbox", '<div id="sfcard" class="stcard">' + wait + "</div>")
    + card("SD-card import", '<div id="sdcard" class="stcard">' + wait + "</div>") + "</div></details>";
  $("setgrid").classList.toggle("allsec", store.get("allsec") === "1");
  $("setgrid").innerHTML = settingsNav() + '<div class="setmain">'
    + setSection("phone", "See the forecast and your photos in the CheapHunter app on your phone.", card("Connect your phone (CheapHunter app)", pairCard(wait)))
    + setSection("status", "What the server is doing right now, and new versions.", [card("Server", '<div id="server">' + wait + "</div>"), card("Updates", '<div id="updcard" class="updcard">' + wait + "</div>")])
    + setSection("photos", "Where the server finds your trail-camera photos, how it reads them, and adding photos from this computer.",
      [card("Photo source", '<div id="srclive" class="srclive"></div><div id="srccard">' + wait + "</div>")
      + card("Upload photos", '<div id="upcard" class="upcard">' + wait + "</div>"),
      card("Folders & cameras", '<div id="fccard" class="fccard">' + wait + "</div>") + here])
    + setSection("cameras", "Camera names and clocks, the places they’re at, the feeder and your trips to the spot.",
      [card("Properties", '<div id="props">' + wait + "</div>") + card("Cameras", '<div id="camsbox" class="keepbox">' + cams + "</div>")
      + card("Things that aren’t animals", '<div id="samecard" class="samecard">' + wait + "</div>"),
      card("Feeder", '<div id="feederbox" class="keepbox">' + feeder + "</div>") + card("Visits to the spot", '<div id="refillbox" class="keepbox">' + refills + '</div><div id="refills"></div>')])
    + setSection("location", "The default location and time zone, for sun times and weather.", card("Location and time zone", '<div id="config">' + wait + "</div>"))
    + setSection("animals", "Which animals live where your cameras are.", card("Animals in your area", '<div id="species">' + wait + "</div>"))
    + setSection("sharing", "Read-only access for a hunting buddy.", card("Share read-only access", '<div id="share">' + wait + "</div>"))
    + setSection("backup", "Save everything to one file, or move it to another server.", card("Backup and restore", '<div id="bkcard" class="bkcard"></div>'))
    + setSection("advanced", "How photos are checked and counted, the detection models, and syncing with your storage. The defaults suit most people.",
      [card("Detection and counting", '<div id="config-det">' + wait + "</div>"), card("Detection models", '<div id="mdcard"></div>')
      + card("Sync photos with storage", '<div id="synclive" class="srclive"></div><div id="synccard">' + wait + "</div>")], !(ST && !ST.detector_installed))
    + setSection("help", "Step-by-step how-tos and the full user guide.", card("Help pages", HELP_CARD()))
    + "</div>";
  bindSettingsNav(); bindCamCards(); SHARE_SIG = shareSig();
  guard(loadProps, "props"); guard(loadRefills, "refills"); guard(loadPair, "pair"); guard(() => loadShare(), "share"); guard(loadServer, "server", "updcard");
  loadSources(); loadAdminSettings(); loadSpecies();
  watchLive();
  FOLDERS = window.chfFolders.render($("fccard"), {onAdd: () => { revealSetting($("srccard").closest(".card"), true); chooser(); },
    onChange: () => { loadSources(); loadServer(); }});
  window.chfSame.settings($("samecard"), {openPhoto: openBox});
  window.chfBackup.render($("bkcard"));
  drawUpcard();
  const hereEl = $("sethere");
  window.chfStorage.render({drive: $("stcard"), sftp: $("sfcard"), sd: $("sdcard")}, {onImported: () => { loadServer(); }, importsFor: d => storeLoaded(d, hereEl)});
  window.chfModels.render($("mdcard"), {settings: true, onChange: d => { if (ST && d.detector_installed !== ST.detector_installed) { ST.detector_installed = d.detector_installed; renderBanners(); loadServer(); } }});
  window.chfKeep.watch(); watchLabels($("setgrid"));
}
// after a save (or the minute's check found new photos): only what comes from the season is drawn again, each card
// in place, so the owner stays where they were (keep.js keeps the card on screen, the focus and what was typed)
let SHARE_SIG = "";
const shareSig = () => JSON.stringify([S.cameras.map(c => [c.camera, c.name, c.property_id, !!c.default]), S.properties.map(p => [p.property_id, p.name])]);
// parts: only these cards ("cams": Cameras, Feeder and Visits, from the season; "props", "refills", "server");
// default all of them
function refreshSettings(parts) {
  const has = k => !parts || parts.includes(k);
  window.chfKeep.keep();
  if (has("cams")) drawCamCards();
  const quiet = p => { if (p && p.catch) p.catch(() => {}); };   // a card that can't load says so itself next time
  if (has("props")) quiet(loadProps()); if (has("refills")) quiet(loadRefills()); if (has("server")) quiet(loadServer());
  const sig = shareSig();
  if (sig !== SHARE_SIG) {   // cameras or properties renamed, added or removed: the cards that list them
    SHARE_SIG = sig;
    if (SK) drawShare();
    if (!UPCARD || UPCARD.idle()) drawUpcard();   // an upload being put together or sent is left as it is
  }
}
let UPCARD = null;
function drawUpcard() { UPCARD = window.chfUpload.render($("upcard"), {onDone: () => { loadServer(); if (FOLDERS && FOLDERS.refresh) FOLDERS.refresh(); }}); }
function bindCamCards() {
  document.querySelectorAll("details.camrow").forEach(d => d.ontoggle = () => { if (d.open) CAM_OPEN.add(d.dataset.cam); else CAM_OPEN.delete(d.dataset.cam); });
  document.querySelectorAll("form.camform").forEach(f => { f.addEventListener("input", e => { if (e.target.name === "view" || e.target.name === "with") drawSpot(f); }); });
  document.querySelectorAll("form.camform").forEach(f => f.onsubmit = async e => { e.preventDefault(); const c = S.cameras.find(x => x.camera === f.dataset.cam), msg = f.querySelector(".msg");
    const body = {name: f.elements.name.value.trim(), note: f.elements.note.value.trim(), clock: f.elements.clock.value, offset_hours: parseFloat(f.elements.offset_hours.value) || 0};
    const lat = num(f.elements.lat.value), lon = num(f.elements.lon.value);
    if ((lat === null) !== (lon === null)) { msg.className = "msg err"; msg.textContent = "Give both latitude and longitude, or neither"; return; }
    if (lat !== c.lat || lon !== c.lon) { body.lat = lat; body.lon = lon; }
    const fv = window.chfFacing.read(f);
    if (fv.facing === undefined) { msg.className = "msg err"; msg.textContent = "Facing is a whole number of degrees from 0 to 359 (0 = north), or leave it not set"; return; }
    if (fv.fov === undefined) { msg.className = "msg err"; msg.textContent = "Field of view is a whole number of degrees from 1 to 360, or leave it not set"; return; }
    for (const k of ["facing", "fov"]) if (fv[k] !== (c[k] == null ? null : c[k])) body[k] = fv[k];   // only a change is sent
    const rv = f.elements.range_m.value.trim(), range = rv === "" ? null : Number(rv);
    if (range !== null && !(Number.isInteger(range) && range >= 3 && range <= 150)) { msg.className = "msg err"; msg.textContent = "How far it sees is a whole number of meters from 3 to 150, or leave it blank"; return; }
    if (range !== (c.range_m == null ? null : c.range_m)) body.range_m = range;
    if (f.elements.default.checked !== !!c.default) body.default = f.elements.default.checked;
    let view = null;                                   // only a change is sent: {view, with: every camera of the group}
    if (f.elements.view) {
      const v = f.elements.view.value, on = viewChecked(f), mates = viewMates(c);
      if (v === "same" && !on.length) { msg.className = "msg err"; msg.textContent = "Check at least one camera under Same spot as, or pick another choice"; return; }
      if (v !== viewValue(c) || (v === "same" && on.slice().sort().join("\n") !== mates.slice().sort().join("\n"))) view = v === "same" ? {view: v, with: on} : {view: v};
    }
    if (f.elements.property_id && +f.elements.property_id.value !== c.property_id) body.property_id = +f.elements.property_id.value;
    msg.textContent = "";
    // the task is done: the row folds at once with the new name and a small spinner until the server has it. If
    // it says no, the row opens again as typed, and the toast says why. The rest of the page follows quietly.
    const d = f.closest("details.camrow"), head = d && d.querySelector(":scope > summary"), b = head && head.querySelector("b"), was = b ? b.textContent : "";
    const fc = "property_id" in body || body.clock !== c.clock || body.offset_hours !== (c.offset_hours || 0);   // regroups or retimes: a new forecast
    if (b) b.textContent = camSummary(Object.assign({}, c, body), manyProps());
    if (d && !(S.cameras.length === 1 || store.get("allsec") === "1")) { d.open = false; CAM_OPEN.delete(c.camera); head.focus({preventScroll: true}); }
    const done = rowSpin(head);
    try { await api("api/v1/cameras/" + encodeURIComponent(c.camera), {method: "PATCH", body, ok: view ? null : "Camera saved"});
      if (view) S.views = await api("api/v1/cameras/" + encodeURIComponent(c.camera) + "/view", {method: "PUT", ok: "Camera saved", body: view}); }
    catch (err) { done(); if (b) b.textContent = was; if (d) { d.open = true; CAM_OPEN.add(c.camera); } oops(err); return; }
    const regroup = view || ["lat", "lon", "facing", "fov", "range_m"].some(k => k in body);   // the same-spot groups may change
    if (body.default) S.cameras.forEach(x => { x.default = x === c; });
    done(); Object.assign(c, body); afterSave({parts: ["cams", "props"], forecast: fc || regroup}); });
  const ff = $("feederform"), feederPid = () => ff.elements.property ? +ff.elements.property.value : 1, U = window.chfUnsaved;
  // another property's feeder: its values become the ones the form is drawn with. keep: leave the fields the owner
  // changed as they are (the card was drawn again while they were editing that property's feeder)
  const loadFeeder = async keep => { const msg = ff.querySelector(".msg"), el = ff.elements;
    try { const x = await api("api/v1/feeder?property=" + feederPid());
      const put = (f, v) => { if (keep && U.fieldDirty(f)) { if (f.type === "checkbox") f.defaultChecked = v; else f.defaultValue = v; return; }
        if (f.type === "checkbox") f.checked = f.defaultChecked = v; else f.value = f.defaultValue = v; };
      put(el.enabled, x.enabled); put(el.since, x.since || ""); put(el.times, x.times.join(", ")); put(el.seconds, x.seconds == null ? "" : String(x.seconds));
      drawFeedTimes(); U.mark(ff); msg.textContent = ""; }
    catch (err) { msg.className = "msg err"; msg.textContent = err.message; } };
  const feedTimes = () => ff.elements.times.value.split(/[ ,;]+/).filter(Boolean);
  const setFeedTimes = ts => { ff.elements.times.value = [...new Set(ts)].sort().join(", "); drawFeedTimes(); ff.elements.times.dispatchEvent(new Event("input", {bubbles: true})); };
  function drawFeedTimes() {
    const ts = feedTimes();
    $("fdchips").innerHTML = ts.length ? ts.map(t => '<span class="chip fdt">' + esc(hhmmText(t)) + ' <button type="button" class="fdrm" data-rm="' + esc(t) + '" aria-label="Remove ' + esc(hhmmText(t)) + '">✕</button></span>').join("")
      : '<span class="note">No times yet.</span>';
    $("fdchips").querySelectorAll("[data-rm]").forEach(b => b.onclick = () => setFeedTimes(feedTimes().filter(t => t !== b.dataset.rm)));
  }
  drawFeedTimes();
  $("fdadd").onclick = () => { const v = $("fdnew").value; if (!v) { $("fdnew").focus(); if ($("fdnew").showPicker) try { $("fdnew").showPicker(); } catch (e) { /* not allowed here */ } return; }
    setFeedTimes([...feedTimes(), v.slice(0, 5)]); $("fdnew").value = ""; };
  if (ff.elements.property) {
    const sel = ff.elements.property;
    let was = sel.value;
    sel.onchange = () => {
      if (U.formDirty(ff) && !confirm("Your feeder changes for " + propName(+was) + " aren’t saved yet. Show the feeder of " + propName(+sel.value) + " and drop them?")) { sel.value = was; return; }
      was = sel.value; FEEDER_PID = +sel.value;
      [...sel.options].forEach(o => { o.defaultSelected = o.selected; });
      loadFeeder(false);
    };
    if (FEEDER_PID && FEEDER_PID !== ((S.feeder || {}).property_id || 1)) loadFeeder(true);
  }
  ff.onsubmit = async e => { e.preventDefault(); const f = e.target, msg = f.querySelector(".msg");
    const times = [...new Set([...f.elements.times.value.split(/[ ,;]+/), $("fdnew").value.slice(0, 5)].filter(Boolean))].sort();   // a time picked but not added yet counts too
    if (times.some(x => !/^([01]?\d|2[0-3]):[0-5]\d$/.test(x))) { msg.className = "msg err"; msg.textContent = "Pick each time with + Add a time."; return; }
    msg.textContent = "";
    try { await api("api/v1/feeder" + (f.elements.property ? "?property=" + feederPid() : ""), {method: "PUT", body: {enabled: f.elements.enabled.checked, since: f.elements.since.value || null, times: times.map(x => x.padStart(5, "0")), seconds: f.elements.seconds.value === "" ? null : +f.elements.seconds.value}, btn: sub(e), ok: "Feeder saved"});
      if (f.elements.property) FEEDER_PID = feederPid();   // the card is drawn again on this property's feeder
      afterSave({parts: ["cams"], forecast: true}); } catch (err) { oops(err); } };
  bindVisitForm($("refillform"), () => { afterSave({forecast: true}); return loadRefills(); });
}
// The Properties card is a short list, one line per property (name, "3 cameras · default location") with an Edit
// button that opens just that property's form; one open at a time, with Close. A "Find a property" box once there
// are more than PROP_FIND_MIN, and Add a property at the end. Delete is only inside the open form.
const PROP_FIND_MIN = 5;
let PROPS = [], PROP_OPEN = null, PROP_FIND = "";   // the last list; the open row (a property_id or "new"); the search
let PROP_FOCUS = null;   // where the focus goes once the list is drawn again after an add or a delete (their button is gone)
const camCount = n => n + (n === 1 ? " camera" : " cameras");
const propSum = p => camCount(p.cameras.length) + (p.default ? " · new cameras start here" : "");
// Each property's rut date (the server's rut block: a typical date for its state or province, from the table built
// into the server, or the owner's own). Picked with Month and Day selects (no typed format, no impossible days: the
// Location & time card's MONTHS, monthDays and mdDays) and saved with the property's one Save button.
const RUT_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const rutText = md => { const m = /^(\d\d)-(\d\d)$/.exec(md || ""); return m ? RUT_MON[+m[1] - 1] + " " + +m[2] : ""; };
// what the line says for a date picked in the form (md), before it's saved: the typical one, or the owner's own
const rutLabel = (r, md) => !md ? r.label : md === r.preset && r.region_name ? "typical for " + r.region_name + ", " + (r.confidence === "rough" ? "rough " : "") + "estimate" : "your own date";
const rutCap = t => t.charAt(0).toUpperCase() + t.slice(1);
const NO_RUT = {peak: null, peak_text: null, preset: null, preset_text: null, source: "", label: "no date yet", advice: null, region_name: null};
const propRut = p => p.rut || NO_RUT;   // (a server from before the rut table sends none)
// the list's line under the name; the date itself sits in the right-hand column
const rutSum = r => "Rut peak: " + (r.peak || r.label === "no date yet" ? "" : "none, ") + r.label;
function rutRow(p) {
  const r = propRut(p), mm = /^(\d\d)-(\d\d)$/.exec(r.peak || ""), m = mm ? +mm[1] : 0, d = mm ? +mm[2] : 0;
  const reset = r.preset ? "Reset to typical (" + esc(r.preset_text) + ")" : "Clear the date";
  return '<tr class="rutrow"><td>Rut peak</td><td><div class="rutline"><span class="rutwhat">' + esc(rutCap(rutLabel(r, r.peak))) + '</span><b class="rutdate">' + esc(r.peak_text || "None yet") + "</b></div>"
    + '<div class="mdrow rutpick"><select name="rut_m" aria-label="Month of the rut peak">' + (m ? "" : '<option value="">Month</option>')
    + MONTHS.map((n, i) => '<option value="' + (i + 1) + '"' + (i + 1 === m ? " selected" : "") + ">" + n + "</option>").join("") + "</select>"
    + '<select name="rut_d" aria-label="Day of the rut peak"' + (m ? "" : " disabled") + ">" + mdDays(m, d) + "</select>"
    + '<button class="btn" type="button" data-rutreset' + (r.source === "manual" ? "" : " hidden") + ">" + reset + "</button></div>"
    + (r.advice ? '<p class="note rutadvice">' + esc(r.advice) + "</p>" : "")
    + (!r.peak && r.fallback ? '<p class="note">Until you enter one, the forecast uses the server-wide Peak of the rut (' + esc(rutText(r.fallback)) + ", in Location &amp; time).</p>" : "")
    + '<p class="note">' + (r.from && r.source !== "manual" ? (r.peak ? "Source: " : "Where to look: ") + (r.from_url ? '<a href="' + esc(r.from_url) + '" target="_blank" rel="noopener noreferrer">' + esc(r.from) + "</a>" : esc(r.from)) + ". " : "")
    + "Check your state’s regulations.</p></td></tr>";
}
// the form's rut date as picked: "MM-DD", "" (nothing picked) or null (a month without a day yet)
function rutPicked(f) { const m = f.elements.rut_m.value, d = f.elements.rut_d.value;
  return !m ? "" : d ? String(m).padStart(2, "0") + "-" + String(d).padStart(2, "0") : null; }
function bindRut(f, p) {
  const r = propRut(p), ms = f.elements.rut_m, ds = f.elements.rut_d, rb = f.querySelector("[data-rutreset]");
  const show = () => { const md = rutPicked(f);
    f.querySelector(".rutdate").textContent = md ? rutText(md) : "None yet";
    f.querySelector(".rutwhat").textContent = rutCap(md ? rutLabel(r, md) : md === null ? "pick the day" : r.preset || !r.peak ? r.label : "enter yours");
    rb.hidden = r.preset ? md === r.preset : !md; };
  const setTo = md => { const mm = /^(\d\d)-(\d\d)$/.exec(md || ""), m = mm ? +mm[1] : 0;
    if (!m && !ms.querySelector('option[value=""]')) ms.insertAdjacentHTML("afterbegin", '<option value="">Month</option>');
    ms.value = m || ""; ds.innerHTML = mdDays(m, m ? +mm[2] : 0); ds.disabled = !m; };
  ms.onchange = () => { const m = +ms.value, keep = +ds.value; delete f.dataset.rutreset;
    ds.innerHTML = mdDays(m, keep ? Math.min(keep, monthDays(m)) : 0); ds.disabled = !m; show(); };
  ds.onchange = () => { delete f.dataset.rutreset; show(); };
  // back to the typical date (or to none where there isn't one): saved with the form's Save, like everything on it
  rb.onclick = () => { setTo(r.preset); f.dataset.rutreset = "1"; show(); ms.dispatchEvent(new Event("input", {bubbles: true})); f.querySelector("[type=submit]").focus(); };
}
// 📍 Use my location in a property's form (a secure page only): fills both boxes, rounded to about 1 km
const GEO_OK = () => window.isSecureContext && !!navigator.geolocation;
function bindGeo(f, msg) {
  const b = f.querySelector("[data-geo]"); if (!b) return;
  b.onclick = () => { const done = () => { b.disabled = false; b.textContent = "📍 Use my location"; };
    b.disabled = true; b.textContent = "Finding you…";
    navigator.geolocation.getCurrentPosition(pos => { done(); f.elements.lat.value = Math.round(pos.coords.latitude * 100) / 100; f.elements.lon.value = Math.round(pos.coords.longitude * 100) / 100;
      for (const x of [f.elements.lat, f.elements.lon]) x.dispatchEvent(new Event("input", {bubbles: true})); },
      e => { done(); msg.className = "msg err"; msg.textContent = e.code === 1 ? "Location access was turned down. Type the numbers, or press and hold your spot in a maps app to copy them and paste them here." : "Couldn’t get your location. Type the numbers, or press and hold your spot in a maps app to copy them."; },
      {enableHighAccuracy: false, timeout: 15000, maximumAge: 600000}); };
}
// why every property needs its location, in the words used everywhere it's asked for
// a property without its own location: the one it uses meanwhile (location_from; places.py), and only with none "needed"
const locFrom = p => p.lat != null ? "" : p.location_from === "default" ? "uses the server’s location" : p.location_from === "cameras" ? "uses its cameras’ location" : null;
const LOC_WHY = "Needed for sunrise, sunset, weather and the rut date. A rough spot is fine.";
async function loadProps() {
  PROPS = await api("api/v1/properties");
  if (PROP_OPEN !== null && PROP_OPEN !== "new" && !PROPS.some(p => p.property_id === PROP_OPEN)) PROP_OPEN = null;
  const focus = PROP_FOCUS; PROP_FOCUS = null;
  drawProps(focus);
}
function drawProps(focus) {
  const ps = PROPS, box = $("props");
  const loc = p => '<input class="num" type="number" name="lat" data-ll="lat" step="any" min="-90" max="90" placeholder="Latitude" aria-label="Latitude" value="' + (p && p.lat != null ? esc(p.lat) : "") + '"> '
    + '<input class="num" type="number" name="lon" data-ll="lon" step="any" min="-180" max="180" placeholder="Longitude" aria-label="Longitude" value="' + (p && p.lon != null ? esc(p.lon) : "") + '">';
  const geoBtn = GEO_OK() ? '<button class="btn" type="button" data-geo>📍 Use my location</button>' : "";
  const form = p => '<form class="propform" data-unsaved data-id="' + p.property_id + '"><table class="form"><tr><td>Name</td><td><input type="text" name="name" maxlength="80" required value="' + esc(p.name) + '"></td></tr>'
    + '<tr><td>Note</td><td><input type="text" name="note" maxlength="500" value="' + esc(p.note || "") + '"></td></tr>'
    + '<tr><td>Location</td><td><div class="row llrow2">' + loc(p) + geoBtn + "</div>" + (locFrom(p) ? '<p class="note locuse">This property ' + esc(locFrom(p)) + (p.location_from === "default" ? " (Settings → Location &amp; time)" : "") + ". Add its own if it’s somewhere else; its typical rut date comes from its own.</p>" : p.lat == null ? '<p class="err locneed">Location needed: add where this property is. You can save other changes without it.</p>' : "")
    + '<p class="note">' + LOC_WHY + "</p>" + window.chfLatLon.hint() + "</td></tr>" + rutRow(p)
    + '<tr><td>Cameras</td><td class="note">' + (p.cameras.length ? byName(p.cameras).map(c => esc(c.name)).join(", ") : "none: move cameras here in the Cameras card") + "</td></tr></table>"
    + '<div class="row"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-propclose>Close</button>' + (p.default ? '<span class="note">The first property can’t be deleted.</span>'
      : p.delete_blocked ? '<button class="btn danger" type="button" data-delprop disabled aria-describedby="delwhy' + p.property_id + '">Delete</button><span class="note" id="delwhy' + p.property_id + '">Can’t delete it yet: ' + esc(p.delete_blocked) + ".</span>"
      : '<button class="btn danger" type="button" data-delprop>Delete</button>') + '<span class="msg"></span></div></form>';
  const row = p => { const open = PROP_OPEN === p.property_id, id = p.property_id;
    return '<div class="skrow proprow' + (open ? " open" : "") + '" data-id="' + id + '" data-find="' + esc((p.name + " " + (p.note || "")).toLowerCase()) + '"><div class="prophead"><span class="propwho" id="prh' + id + '"><span class="skname">' + esc(p.name) + '</span><span class="sksum">' + esc(propSum(p)) + (locFrom(p) ? " · " + esc(locFrom(p)) : p.lat == null ? ' · <span class="err">location needed</span>' : "") + '</span><span class="sksum">' + esc(rutSum(propRut(p))) + "</span></span>"
      + (propRut(p).peak_text ? '<b class="proprut">' + esc(propRut(p).peak_text) + "</b>" : "")
      + '<button class="btn" type="button" data-propedit aria-expanded="' + open + '" aria-controls="prb' + id + '" aria-describedby="prh' + id + '">' + (open ? "Close" : "Edit") + "</button></div>"
      + (open ? '<div class="skbody" id="prb' + id + '" role="region" aria-labelledby="prh' + id + '">' + form(p) + "</div>" : "") + "</div>"; };
  box.innerHTML = '<p class="note">Group cameras by where they are. Each property has its own location (needed: sunrise, sunset, weather and its typical rut date come from it), feeder and visit log; visits never span properties. New cameras start on the first property. A property is only your own label, note and location: don’t enter landowners’ names, addresses or other details about people.</p>'
    + (ps.length > PROP_FIND_MIN ? '<div class="row"><input type="search" id="propfind" class="propfind" placeholder="Find a property" aria-label="Find a property" aria-controls="proplist" value="' + esc(PROP_FIND) + '">'
      + '<span class="note" id="propfound" role="status"></span></div>' : "")
    + '<div class="sklist proplist" id="proplist">' + byName(ps).map(row).join("")
    + '<p class="note" id="propnone" hidden>No property matches. <button class="linkbtn" type="button" id="propclear">Show all</button></p>'
    + (PROP_OPEN === "new" ? '<div class="skrow open new"><div class="skbody" role="region" aria-labelledby="newproph"><form id="newprop"><h4 id="newproph">Add a property</h4><div class="row"><input type="text" name="name" maxlength="80" required placeholder="Name, e.g. River farm" aria-label="Name"></div>'
      + '<p class="newloc"><b>Its location</b> <span class="note">' + LOC_WHY + '</span></p><div class="row llrow2">' + loc(null) + geoBtn + "</div>" + window.chfLatLon.hint()
      + '<div class="row"><button class="btn primary" type="submit">Add</button><button class="btn" type="button" id="newpropcancel">Cancel</button><span class="msg" role="alert"></span></div></form></div></div>' : "")
    + "</div>" + (PROP_OPEN === "new" ? "" : '<div class="row"><button class="btn" type="button" id="addprop">+ Add a property</button></div>');
  // an open form with changes not saved asks before it's closed (or another one opened)
  const leaveOk = () => { const f = box.querySelector("form.propform, #newprop");
    return !f || !window.chfUnsaved.formDirty(f) && !(f.id === "newprop" && f.elements.name.value.trim()) || confirm("Close without saving? Your changes to this property aren’t saved yet."); };
  const open = (to, then) => { if (to === PROP_OPEN || leaveOk()) { PROP_OPEN = to; drawProps(then); } };
  box.querySelectorAll("[data-propedit]").forEach(b => b.onclick = () => { const id = +b.closest(".proprow").dataset.id;
    open(PROP_OPEN === id ? null : id, PROP_OPEN === id ? '.proprow[data-id="' + id + '"] [data-propedit]' : '.proprow[data-id="' + id + '"] input[name=name]'); });
  box.querySelectorAll("[data-propclose]").forEach(b => b.onclick = () => { const id = PROP_OPEN; open(null, '.proprow[data-id="' + id + '"] [data-propedit]'); });
  if ($("addprop")) $("addprop").onclick = () => open("new", "#newprop input[name=name]");
  if ($("newpropcancel")) $("newpropcancel").onclick = () => open(null, "#addprop");
  // Find a property hides the rows that don't match, in place (an open form keeps what was typed, and stays shown)
  const find = $("propfind");
  const filter = () => { const q = find ? PROP_FIND.trim().toLowerCase() : "", rows = [...box.querySelectorAll(".proprow")];
    rows.forEach(r => { r.hidden = !!q && !r.classList.contains("open") && !r.dataset.find.includes(q); });
    const n = rows.filter(r => !r.hidden).length;
    $("propnone").hidden = n > 0;
    if ($("propfound")) $("propfound").textContent = q ? n + " of " + rows.length : rows.length + " properties"; };
  if (find) find.oninput = () => { PROP_FIND = find.value; filter(); };
  $("propclear").onclick = () => { PROP_FIND = ""; if (find) find.value = ""; filter(); if (find) find.focus(); };
  filter();
  // optional: a property from before locations were required can still save its other fields (the red line stays)
  const latlon = (f, msg, optional) => { let lat = num(f.elements.lat.value), lon = num(f.elements.lon.value);
    // both numbers typed into one box ("33.30, -108.45"): split them, as a paste does
    const one = (lat === null) !== (lon === null) && window.chfLatLon.parse(f.elements.lat.value.trim() || f.elements.lon.value.trim());
    if (one && one.typed) { f.elements.lat.value = lat = one.typed.lat; f.elements.lon.value = lon = one.typed.lon; }
    if (one && one.lat != null) { f.elements.lat.value = lat = one.lat; f.elements.lon.value = lon = one.lon; }
    if (optional && lat === null && lon === null) return {};
    const bad = lat === null && lon === null ? "Add the location: sunrise, sunset, the weather and the rut date come from it. Type the numbers, or paste “lat, lon” from a maps app."
      : lat === null || lon === null ? "Fill in both boxes: latitude and longitude."
      : !isFinite(lat) || !isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180 ? "Latitude goes from -90 to 90 and longitude from -180 to 180. Check the numbers."
      : lat === 0 && lon === 0 ? "0, 0 is in the ocean, not a hunting spot. Type your spot’s numbers." : "";
    if (bad) { msg.className = "msg err"; msg.textContent = bad; (lat === null ? f.elements.lat : f.elements.lon).focus(); return null; }
    // swapped numbers or a lost minus sign (a spot outside the US and Canada that would be inside when fixed): ask first
    if (!window.chfLatLon.confirmSpot(f.elements.lat, f.elements.lon)) { msg.className = "msg err"; msg.textContent = "Check the location above first."; return null; }
    return {lat, lon}; };
  box.querySelectorAll("form.propform").forEach(f => {
    const P = PROPS.find(x => x.property_id === +f.dataset.id) || {};
    bindRut(f, P); bindGeo(f, f.querySelector(".msg"));
    f.onsubmit = async e => { e.preventDefault(); const msg = f.querySelector(".msg"), ll = latlon(f, msg, P.lat == null); if (!ll) return; msg.textContent = "";
      const md = rutPicked(f), r0 = propRut(P);
      if (md === null) { msg.className = "msg err"; msg.textContent = "Pick the day of the rut peak too."; f.elements.rut_d.focus(); return; }
      // the rut date goes only when it was changed here: Reset to typical, or a date of the owner's own
      const rut = f.dataset.rutreset ? {rut_reset: true} : md && md !== r0.peak ? {rut_peak: md} : {};
      // the task is done: the form closes at once, its row showing the new name with a small spinner until the
      // server has it. If it says no, the form opens again as typed, and the toast says why.
      const id = +f.dataset.id, body = {name: f.elements.name.value.trim(), note: f.elements.note.value.trim(), ...ll, ...rut};
      const p = PROPS.find(x => x.property_id === id), was = p && Object.assign({}, p), typed = {name: f.elements.name.value, note: f.elements.note.value, lat: f.elements.lat.value, lon: f.elements.lon.value};
      if (p) { Object.assign(p, {name: body.name, note: body.note, ...ll});   // shown at once; the server's answer follows
        if (md) p.rut = {...r0, peak: md, peak_text: rutText(md), label: rutLabel(r0, md), source: md === r0.preset ? "preset" : "manual"}; }
      PROP_OPEN = null; drawProps('.proprow[data-id="' + id + '"] [data-propedit]');
      const done = rowSpin(box.querySelector('.proprow[data-id="' + id + '"] .skname'));
      try { await api("api/v1/properties/" + id, {method: "PATCH", body, ok: "Property saved"}); }
      catch (err) { done(); if (p) Object.assign(p, was); PROP_OPEN = id; drawProps('.proprow[data-id="' + id + '"] input[name=name]');
        const g = box.querySelector("form.propform"); if (g) Object.entries(typed).forEach(([k, v]) => { g.elements[k].value = v; });
        oops(err); return; }
      done(); afterSave({parts: ["cams", "props"], forecast: true}); };
    const del = f.querySelector("[data-delprop]");
    if (del && !del.disabled) del.onclick = async () => { if (!confirm("Delete “" + f.elements.name.value + "” with its feeder settings and visit log?")) return;
      // the row goes at once; if the server says no, it comes back with the toast saying why
      const row = f.closest(".proprow"); row.hidden = true; if ($("addprop")) $("addprop").focus({preventScroll: true});
      try { await api("api/v1/properties/" + f.dataset.id, {method: "DELETE", ok: "Property deleted"}); }
      catch (err) { row.hidden = false; oops(err); return; }
      PROP_OPEN = null; PROP_FOCUS = "#addprop"; afterSave({parts: ["cams", "props", "refills"], forecast: true}); }; });
  if ($("newprop")) bindGeo($("newprop"), $("newprop").querySelector(".msg"));
  if ($("newprop")) $("newprop").onsubmit = async e => { e.preventDefault(); const f = e.target, msg = f.querySelector(".msg"), ll = latlon(f, msg); if (!ll) return; msg.textContent = "";
    // the new property opens, so its note and cameras are one step away, with the focus on its Close
    try { const p = await api("api/v1/properties", {method: "POST", body: {name: f.elements.name.value.trim(), ...ll}, btn: sub(e), ok: "Property added"});
      PROP_OPEN = p && p.property_id != null ? p.property_id : null; PROP_FIND = "";
      PROP_FOCUS = PROP_OPEN !== null ? '.proprow[data-id="' + PROP_OPEN + '"] [data-propedit]' : "#addprop"; afterSave({parts: ["cams", "props"]}); }
    catch (err) { oops(err); } };
  if (focus) { const el = box.querySelector(focus); if (el) { el.focus({preventScroll: true}); window.chfPlain.showIfHidden(el); } }
}
async function loadRefills() {
  const r = await api("api/v1/refills"), many = manyProps();
  // when, where (the camera, or the property for older entries and "Several cameras"), what you did and the note
  const where = x => x.camera ? camName(x.camera) + (many ? " · " + propName(x.property_id) : "") : (many ? propName(x.property_id) : "");
  const what = x => [visitKind(x.kind), x.note].filter(Boolean).join(" · ");
  $("refills").innerHTML = r.length ? '<table class="form visitlog">' + r.slice(0, 50).map(x => "<tr><td>" + esc(longTime(x.ts)) + "</td><td>" + esc(where(x)) + "</td><td>" + esc(what(x)) + '</td><td><button class="btn danger" type="button" data-del="' + x.refill_id + '">Delete</button></td></tr>').join("") + "</table>" : '<p class="note">None logged yet.</p>';
  $("refills").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => {
    // a simple, repeatable edit: no confirm. The row goes at once; if the server says no, it comes back with why
    const tr = b.closest("tr"); tr.hidden = true;
    try { await api("api/v1/refills/" + b.dataset.del, {method: "DELETE", ok: "Visit deleted"}); }
    catch (err) { tr.hidden = false; oops(err); return; }
    loadRefills().catch(() => {}); afterSave({forecast: true}); });
}
// Settings → Connect your phone: the QR code big and first with one line of steps; the other ways (a message to send
// to your own phone, typing the address and key), the server's address and the background are folded under it.
// The words match the CheapHunter app's own "How do you want to connect?" (Scan the code, Someone sent me a key,
// Type the address).
const pairCard = wait => '<div id="pair">' + wait + "</div>"
  + '<details class="pairmore" id="pairaddr"><summary>Change the server’s address</summary><div id="config-addr" class="pairaddr">' + wait + "</div></details>"
  + '<details class="pairmore pairwhat"><summary>What is this?</summary><p class="note">The CheapHunter app on your phone can show this server’s '
  + "forecast, season log and photos, and change its settings. Connecting gives the phone this server’s address and your admin "
  + "access key, so connect only your own phone. For a hunting buddy, make a read-only key under "
  + '<a href="#settings/sharing">Sharing &amp; access</a> instead. Your photos and data stay on this server: the phone talks only to it. '
  + '<a href="howto#pair-your-phone">Step by step, with pictures</a>.</p></details>';
async function loadPair() {
  const p = await api("web/api/pairing");
  // in the CheapHunter app's Server settings the server never sends the token (it'd be on the phone's screen)
  // and on a device added with a pairing code: that device has its own key, never the admin one
  stopDevCode();
  if (p.in_app || p.device) { $("pair").innerHTML = (p.warning ? '<p class="banner' + (urlMsg(p.warning).bad ? " bad" : "") + '">' + urlMsg(p.warning).html + "</p>" : "")
    + '<dl class="kv"><dt>Address</dt><dd>' + esc(p.url || "not set") + "</dd></dl>"
    + '<p class="note">' + (p.in_app ? "You’re in the CheapHunter app, so this phone is connected already." : "This device is signed in with its own key.")
    + " Your admin access key isn’t shown here. To connect a tablet or another phone, tap <b>Add another device</b>.</p>" + addDevHtml(); wireAddDev(); return; }
  // the address warning shows once, under Public address in "Change the server's address" (the same url_warning)
  const bad = !p.svg || (p.warning && urlMsg(p.warning).bad), wasOpen = ["pairsend", "pairtype", "pairdev"].filter(id => $(id) && $(id).open);
  $("pair").innerHTML = (p.warning && !$("config-addr") ? '<p class="banner' + (urlMsg(p.warning).bad ? " bad" : "") + '">' + urlMsg(p.warning).html + "</p>" : "")
    + (p.svg ? '<div class="qr pairqr">' + p.svg + '</div><p class="pairstep">Open CheapHunter on your phone, tap <b>Forecast</b>, then <b>Scan the code</b>.</p>'
      + '<p class="note">Only for your own phone: the code lets it change this server’s settings. For a buddy, make a read-only key under <a href="#settings/sharing">Sharing &amp; access</a>.</p>'
      + '<details class="pairmore" id="pairsend"><summary>Can’t scan? Copy a message to send to your phone</summary>'
      + '<p class="note">For when you’re reading this on the phone itself, or its camera won’t scan. Send it only to yourself (a note or your own email): it holds your admin access key.</p>'
      + '<div class="row"><button class="btn" type="button" id="copypair">Copy the message</button><span class="msg" id="copypairmsg"></span></div><textarea id="pairtext" class="sharemsg" rows="3" readonly hidden aria-label="Message for your phone"></textarea>'
      + '<p class="note">On the phone: open CheapHunter, tap <b>Forecast</b>, then <b>Someone sent me a key</b>, and paste the whole message.</p></details>'
      : '<p class="banner">No code yet. ' + (p.error ? urlMsg(p.error).html + " " : "") + 'Type the address your phone will use under <b>Change the server’s address</b> below and press Save: the code appears here.</p>')
    + '<details class="pairmore" id="pairtype"><summary>Type the address instead</summary>'
    + '<p class="note">On the phone: open CheapHunter, tap <b>Forecast</b>, then <b>Type the address</b>, and enter these two.</p>'
    + '<dl class="kv"><dt>Address</dt><dd>' + esc(p.url || "not set yet") + '</dd><dt>Access key</dt><dd><code class="tok" id="tok">••••••••••••</code></dd></dl>'
    + '<div class="row tokbtns"><button class="btn" type="button" id="showtok">Show</button><button class="btn" type="button" id="copytok">Copy</button>'
    // the key set where the server was installed (API_TOKEN): no button that can't work, one line saying where instead
    + (p.rotate_blocked ? "" : '<button class="btn danger" type="button" id="rotate">New access key</button>') + '<span class="msg" id="copytokmsg"></span></div>'
    + '<p class="note">This is your admin access key: it can change everything on this server. Never send it to anyone else.</p>'
    + (p.rotate_blocked ? '<p class="note" id="rotatewhy">Want a new key? It’s set where the server was installed. <a href="howto#make-a-new-admin-token">How to change it</a></p>'
      : '<p class="note">New access key signs out every phone and browser using the admin access key; connect them again afterward. Share keys and added devices keep working.</p>')
    // folded here: the big code above already connects a phone; this one gives a tablet its own key (one QR in view)
    + "</details>" + '<details class="pairmore" id="pairdev"><summary>Add a tablet or another phone (its own key)</summary>' + addDevHtml() + "</details>";
  wireAddDev();
  wasOpen.forEach(id => { if ($(id)) $(id).open = true; });   // drawn again (a new access key): what was open stays open
  if (bad && $("pairaddr")) $("pairaddr").open = true;   // no code yet, or an address the phone can't reach: the fix is in there
  const showTok = on => { $("tok").textContent = on ? p.token : "••••••••••••"; $("showtok").textContent = on ? "Hide" : "Show"; return $("tok"); };
  $("showtok").onclick = () => showTok($("tok").textContent !== p.token);
  window.chfPlain.copyButton($("copytok"), () => p.token, () => showTok(true), $("copytokmsg"));
  const pt = window.chfPlain.pairingText(p);
  if (pt && $("copypair")) { $("pairtext").value = pt; window.chfPlain.copyButton($("copypair"), () => pt, () => { $("pairtext").hidden = false; return $("pairtext"); }, $("copypairmsg")); }
  if (!p.rotate_blocked) $("rotate").onclick = async () => { if (!confirm("Make a new access key? Your phone and other browsers will need it again.")) return;
    try { await api("web/api/pairing/rotate", {method: "POST", body: {}, btn: $("rotate"), ok: "New access key made: connect your phone again"}); await loadPair(); } catch (err) { oops(err); } };
}
// Add another device (devices.py): a one-time pairing code (QR and typed) for a tablet or a second phone. The new
// device gets its own key, never the admin one. While a code waits: a countdown, and the list is checked every few
// seconds so the code closes itself once it's used. A new tap makes a fresh code; nothing to confirm.
let DEVTICK = null, DEVPOLL = null;
function stopDevCode() { clearInterval(DEVTICK); clearInterval(DEVPOLL); DEVTICK = DEVPOLL = null; }
const addDevHtml = () => '<div class="adddev"><div class="row"><button class="btn primary" type="button" id="adddevbtn">Add another device</button>'
  + '<span class="note">A tablet or a second phone. It gets its own key, never your admin access key.</span></div>'
  + '<div id="devcode" aria-live="polite"></div><div id="devlist"></div></div>';
const mmss = s => Math.floor(s / 60) + ":" + pad(Math.floor(s % 60));
function devRow(d) {
  return '<li data-dev="' + d.device_id + '"><span class="devname"><b>' + esc(d.label) + "</b>" + (d.this ? " (this one)" : "")
    + "<small>Added " + esc(dateOnly(d.created_at)) + (d.last_used_at && dateOnly(d.last_used_at) !== dateOnly(d.created_at) ? " · last used " + esc(dateOnly(d.last_used_at)) : "") + "</small></span>"
    + (d.this ? "" : '<button class="btn" type="button" data-devdel="' + d.device_id + '">Remove</button>') + "</li>";
}
function drawDevs(list) {
  const box = $("devlist"); if (!box) return;
  box.innerHTML = list.length ? '<p class="devhead">Added devices</p><ul class="devlist">' + list.map(devRow).join("") + "</ul>" : "";
  box.querySelectorAll("[data-devdel]").forEach(b => b.onclick = async () => {
    const li = b.closest("li"); li.hidden = true;     // gone at once; back if the server says no
    try { await api("web/api/devices/" + b.dataset.devdel, {method: "DELETE", ok: "Device removed: it’s signed out"}); }
    catch (err) { li.hidden = false; oops(err); return; }
    li.remove(); if (!box.querySelector("li")) box.innerHTML = ""; });
}
async function loadDevs() { const r = await api("web/api/devices"); drawDevs(r.devices); return r; }
function wireAddDev() {
  loadDevs().catch(() => {});
  $("adddevbtn").onclick = async () => {
    let c;
    try { c = await api("web/api/pairing/code", {method: "POST", body: {}, btn: $("adddevbtn"), ok: null}); } catch (err) { oops(err); return; }
    stopDevCode();
    const before = new Set([...document.querySelectorAll("#devlist [data-dev]")].map(li => li.dataset.dev)), url = esc(c.url || location.origin);
    $("adddevbtn").textContent = "New code";
    $("devcode").innerHTML = '<div class="devcode">' + (c.svg ? '<div class="qr devqr">' + c.svg + "</div>" : "")
      + '<div class="devtext"><p class="devnum"><code id="devnum">' + esc(c.code) + '</code></p><p class="note">Works once, for <b id="devleft">' + mmss(c.expires_in) + "</b>.</p>"
      + '<ul class="devsteps"><li><b>CheapHunter app:</b> tap <b>Forecast</b>, then <b>Scan the code</b>' + (c.svg ? "" : " (or <b>Type the address</b>: " + url + " and this code)") + ".</li>"
      + "<li><b>A browser:</b> open " + url + ", pick <b>This is my server</b> and type the code.</li></ul></div></div>";
    const end = Date.now() + c.expires_in * 1000;
    const done = (html) => { stopDevCode(); if ($("devcode")) $("devcode").innerHTML = html; if ($("adddevbtn")) $("adddevbtn").textContent = "Add another device"; };
    DEVTICK = setInterval(() => {
      if (!$("devleft")) return stopDevCode();
      const left = (end - Date.now()) / 1000;
      if (left <= 0) return done('<p class="note">That code ran out. Tap <b>Add another device</b> for a new one.</p>');
      $("devleft").textContent = mmss(left); }, 1000);
    DEVPOLL = setInterval(async () => {
      if (!$("devcode")) return stopDevCode();
      let r; try { r = await loadDevs(); } catch { return; }
      if (r.code_left > 0) return;
      const added = r.devices.find(d => !before.has(String(d.device_id)));
      if (added) { done(""); TOAST.ok("Connected: " + added.label); }
      else if (Date.now() < end) done('<p class="note">That code was replaced or stopped working. Tap <b>Add another device</b> for a new one.</p>');
    }, 3000);
  };
}
// share keys: read-only keys for other people. The server enforces what they can reach; this only edits them.
let ACT_NOTICE = "";   // from the server: shown, never enforced, whenever a key gets the activity scope
let PHOTO_WARN = null; // from the server (access.PHOTOS_DISCLAIMER): accepted once for the server, on the form, before any key gets photos
// What a buddy can see, in plain words (the CheapHunter app's share form uses the same): a title and one line under
// it. A scope the server adds later falls back to its own description ("Title: line").
const SCOPE_WORDS = {
  forecast: ["Best times to hunt", "When animals are moving, and the coming days"],
  activity: ["Which days animals came", "The season log, without photos"],
  photos: ["Trail-camera photos", "Only if you trust them: some states limit sharing these. Also turns on the row above."],
};
const scopeWords = (s, d) => SCOPE_WORDS[s] || [String(d || s).split(":")[0], String(d || "").split(":").slice(1).join(":").trim()];
// Which places a key covers, as the form's one picker: "all", "p<id>" (one whole property) or "pick" (cameras and
// properties checked one by one)
function placesOf(k) {
  if (!k || (k.cameras == null && k.properties == null)) return "all";
  const ps = k.properties || [], cs = k.cameras || [];
  return manyProps() && ps.length === 1 && !cs.length ? "p" + ps[0] : "pick";
}
// Who they are, in the owner's own words: only on this page, never sent to anyone. A tap on a suggestion fills it in
function relationField(k) {
  const id = "rel" + (k ? k.key_id : "new");
  return '<div class="relrow"><label class="lbl" for="' + id + '">Who are they? (optional)</label><input type="text" id="' + id + '" name="relation" maxlength="80" autocomplete="off" value="' + esc((k && k.relation) || "") + '">'
    + '<div class="chips relchips">' + (SK.relations || []).map(r => '<button type="button" class="chip" data-rel="' + esc(r) + '">' + esc(r) + "</button>").join("") + "</div>"
    + '<p class="note">Only you see this. It doesn’t change what they can see.</p></div>';
}
// Two kinds of key. Privileged (for a property's owner): a checklist of everything there is to look at; Standard: the
// three rows below. The words come from the server (access.TIERS, access.ITEMS), which enforces every one of them.
const privTier = () => (SK.tiers || []).find(t => t.id === "privileged");
function tierFields(k) {
  const now = (k && k.tier) || "standard", priv = now === "privileged";
  return '<fieldset class="scopes tiers"><legend>What kind of key?</legend>' + (SK.tiers || []).map(t => '<label class="bigck"><input type="radio" name="tier" value="' + esc(t.id) + '"' + (t.id === now ? " checked" : "") + "><span><b>" + esc(t.name) + "</b><small>" + esc(t.text) + "</small></span></label>").join("") + "</fieldset>"
    + '<fieldset class="scopes privscopes"' + (priv ? "" : " hidden") + '><legend>What can they look at?</legend><p class="note">Everything is on except photos with people or vehicles. Uncheck what you’d rather keep to yourself.</p><div class="privgrid">'
    + privTier().items.map(i => '<label class="bigck"><input type="checkbox" name="pscope" value="' + esc(i.id) + '"' + ((priv ? k.scopes.includes(i.id) : i.default) ? " checked" : "") + "><span><b>" + esc(i.name) + "</b><small>" + esc(i.text) + "</small></span></label>").join("") + "</div></fieldset>"
    + '<p class="note peoplenote" hidden>' + esc(SK.people_notice || "") + "</p>"
    + (SK.privileged_accepted ? "" : noteBox(SK.privileged_note, "privack", "privackerr", "Check the box above to make this key, or uncheck the season log, photos and the Gallery."))
    + '<p class="note privlaw" hidden>' + esc(ACT_NOTICE) + " Check your state’s regulations.</p>";
}
const isPriv = f => !!f.elements.tier && f.elements.tier.value === "privileged";
const NOTED = ["activity", "photos", "gallery", "save", "people"];   // access.NOTED: these wait for the owner's acceptance
const privOn = f => [...f.querySelectorAll("[name=pscope]:checked")].map(x => x.value);
function shareFields(k, scopes) {
  const places = placesOf(k), pick = places === "pick", many = manyProps(), has = s => !!k && k.scopes.includes(s);
  const hasP = p => pick && (k.properties || []).includes(p), hasC = c => pick && (k.cameras || []).includes(c.camera);
  // three big rows. Trail-camera photos: off unless checked; until the server has the owner's one acceptance, checking
  // it shows the short note with its own box (photoAckBox), and the server refuses photos without it. It brings
  // Which days animals came with it (they're the photos of its visits)
  return tierFields(k) + '<div class="stdscopes"' + (k && k.tier === "privileged" ? " hidden" : "") + '><fieldset class="scopes"><legend>What can they see?</legend>' + Object.entries(scopes).map(([s, d]) => { const [t, sub] = scopeWords(s, d);
      return '<label class="bigck' + (s === "photos" ? " photo" : "") + '"><input type="checkbox" name="scope" value="' + esc(s) + '"'
        + (k ? (has(s) ? " checked" : "") : (s === "forecast" ? " checked" : "")) + "><span><b>" + esc(t) + "</b>" + (sub ? "<small>" + esc(sub) + "</small>" : "") + "</span></label>"; }).join("") + "</fieldset>"
    + '<p class="note actnote"' + (has("activity") ? "" : " hidden") + ">" + esc(ACT_NOTICE) + "</p>"
    + (scopes.photos ? photoAckBox() + '<p class="note photonote"' + (has("photos") ? "" : " hidden") + "><b>Photos on.</b> " + (SK && SK.photos_accepted ? "You accepted the note about sharing photos on " + esc(longTime(SK.photos_accepted.at)) + ". " : "")
      + "They see the photos of the visits they can see, without their hidden details (GPS, camera data), and never photos with a person or vehicle in them. You’re responsible for following your state’s laws. Uncheck to stop.</p>" : "") + "</div>"
    + '<div class="placeblock">' + (S.cameras.length > 1 || many ? '<div class="row"><label class="lbl"><span class="placelbl">Which places?</span> <select name="places">'
      + (many ? '<option value="" hidden disabled>Pick their property…</option>' : "") + '<option value="all"' + (places === "all" ? " selected" : "") + ">All my places</option>"
      + (many ? byName(S.properties).map(p => '<option value="p' + p.property_id + '"' + (places === "p" + p.property_id ? " selected" : "") + ">" + esc(p.name) + "</option>").join("") : "")
      + '<option value="pick"' + (pick ? " selected" : "") + ">Pick cameras…</option></select></label></div>"
      + '<div class="pickbox"' + (pick ? "" : " hidden") + ">"
      + (many ? '<p class="note">A whole property also covers cameras you add there later.</p><div class="picklist">' + byName(S.properties).map(p => '<label class="ck"><input type="checkbox" name="prop" value="' + p.property_id + '"' + (hasP(p.property_id) ? " checked" : "") + "> <span><b>" + esc(p.name) + "</b> (all of it)</span></label>").join("") + "</div>" : "")
      + '<div class="picklist">' + byName(S.cameras).map(c => '<label class="ck"><input type="checkbox" name="cam" value="' + esc(c.camera) + '" data-cp="' + c.property_id + '"' + (hasC(c) || hasP(c.property_id) ? " checked" : "") + (hasP(c.property_id) ? " disabled" : "") + "> <span>" + esc(c.name) + "</span>" + (many ? ' <small class="note">' + esc(propName(c.property_id)) + "</small>" : "") + "</label>").join("") + "</div>"
      + '<p class="err pickerr" hidden>Check at least one camera or place, or pick All my places.</p></div><p class="err whicherr" hidden>Pick which property is theirs. They see only that one.</p>' : "") + "</div>";
}
// The short photos note (access.PHOTOS_DISCLAIMER), accepted once for this server: shown on the form under the
// rows while Trail-camera photos is checked, until the server has it. Its details are folded under More about this.
// It covers the season log's state-law note too, so checking photos asks once, not twice.
const photoAckBox = () => SK && SK.photos_accepted ? "" : noteBox(PHOTO_WARN, "photoack", "ackerr", "Check the box above to turn on photos, or uncheck Trail-camera photos.");
function noteBox(w, name, errCls, err) {
  if (!w) return "";
  return '<div class="banner bad disclaimer photoack ' + name + 'box" role="group" aria-label="' + esc(w.title) + '" hidden><h5>' + esc(w.title) + "</h5><p>" + esc(w.text || "") + "</p>"
    + '<details><summary>More about this</summary><ul>' + (w.points || []).map(p => "<li>" + esc(p) + "</li>").join("") + "</ul>" + (w.once ? '<p class="note">' + esc(w.once) + "</p>" : "") + "</details>"
    + '<label class="accept"><input type="checkbox" name="' + name + '"> ' + esc(w.accept) + "</label>"
    + '<p class="err ' + errCls + '" hidden>' + err + "</p></div>";
}
// Photos checked, the note shown and its box not checked: say so by the box instead of saving
function photoAckMissing(f) {
  if (isPriv(f)) {
    const box = f.elements.privack, bad = !!box && !box.checked && privOn(f).some(s => NOTED.includes(s));
    if (box) f.querySelector(".privackerr").hidden = !bad;
    if (bad) box.focus();
    return bad;
  }
  const ph = f.querySelector('[name=scope][value="photos"]'), box = f.querySelector(".photoackbox"), e = f.querySelector(".ackerr");
  const bad = !!(ph && ph.checked && box && !box.hidden && !f.elements.photoack.checked);
  if (e) e.hidden = !bad;
  if (bad) f.elements.photoack.focus();
  return bad;
}
function shareBody(f) {
  const priv = isPriv(f), body = {tier: priv ? "privileged" : "standard", relation: f.elements.relation.value.trim(),
    scopes: priv ? privOn(f) : [...f.querySelectorAll("[name=scope]:checked")].map(x => x.value)};
  if (priv && f.elements.privack && f.elements.privack.checked) body.privileged_ack = {accept: true, version: SK.privileged_note.version};
  if (!priv && body.scopes.includes("photos") && f.elements.photoack && f.elements.photoack.checked && PHOTO_WARN) body.photos_ack = {accept: true, version: PHOTO_WARN.version};
  const pl = f.elements.places;
  if (pl && pl.value) {
    if (pl.value === "all") { body.properties = null; body.cameras = null; }
    else if (pl.value !== "pick") { body.properties = [+pl.value.slice(1)]; body.cameras = []; }
    else {
      const props = [...f.querySelectorAll("[name=prop]:checked")].map(x => +x.value);
      body.properties = props;
      // cameras on a checked property are covered by it (and are disabled): send only the others
      body.cameras = [...f.querySelectorAll("[name=cam]:checked")].filter(x => !props.includes(+x.dataset.cp)).map(x => x.value);
    }
  }
  return body;
}
// "Pick cameras…" with nothing checked would share nothing: say so by the list instead of saving it
function pickEmpty(f) {
  const w = f.querySelector(".whicherr"), none = !!f.elements.places && !f.elements.places.value;
  if (w) w.hidden = !none;
  if (none) return true;
  const b = shareBody(f), bad = !!f.elements.places && f.elements.places.value === "pick" && !b.properties.length && !b.cameras.length, e = f.querySelector(".pickerr");
  if (e) e.hidden = !bad;
  return bad;
}
// The state-law notice for the activity scope, with an explicit "Turn on": resolves true only for that button.
function confirmActivity() {
  return new Promise(resolve => {
    const d = document.createElement("dialog"); d.className = "confirm"; d.setAttribute("aria-labelledby", "actdlgh");
    d.innerHTML = '<h3 id="actdlgh">Share recent activity?</h3><p>' + esc(ACT_NOTICE || "Some states restrict sharing recent game sightings or trail-camera data during hunting season. You’re responsible for following your state’s laws.")
      + '</p><p class="note">This lets them see recent visits and sightings, as text. Photos are a separate choice.</p><div class="row"><button class="btn" type="button" value="cancel">Cancel</button><button class="btn primary" type="button" value="on">Turn on</button></div>';
    let ok = false;
    d.querySelectorAll("button").forEach(b => b.onclick = () => { ok = b.value === "on"; d.close(); });
    d.addEventListener("close", () => { d.remove(); resolve(ok); });   // Esc closes it too: that's a cancel
    document.body.appendChild(d); d.showModal(); d.querySelector('button[value="cancel"]').focus();
  });
}
// The kind of key and the Privileged checklist: a box needs another one (photos the season log, saving the Gallery) turns
// it on, and goes off with it. With several properties a Privileged key starts with none picked, right under the kind.
function bindTier(f) {
  const rel = f.elements.relation;
  f.querySelectorAll("[data-rel]").forEach(b => b.onclick = () => { rel.value = b.dataset.rel; rel.dispatchEvent(new Event("input", {bubbles: true})); });
  const items = privTier().items, at = id => f.querySelector('[name=pscope][value="' + id + '"]'), on = id => at(id).checked;
  const law = f.querySelector(".privlaw"), box = f.querySelector(".privackbox"), people = f.querySelector(".peoplenote"), pl = f.elements.places;
  const block = f.querySelector(".placeblock"), std = f.querySelector(".stdscopes"), tiers = f.querySelector(".tiers");
  const draw = () => {
    const priv = isPriv(f), noted = priv && privOn(f).some(s => NOTED.includes(s));
    f.querySelector(".privscopes").hidden = !priv; std.hidden = priv;
    (priv ? tiers : std).after(block);
    if (f.querySelector(".placelbl")) f.querySelector(".placelbl").textContent = priv && manyProps() ? "Which property is theirs?" : "Which places?";
    people.hidden = !(priv && on("people")); if (box) box.hidden = !noted; law.hidden = !noted || !!box;
    if (box && !noted) box.querySelector(".privackerr").hidden = true;
  };
  f.querySelectorAll("[name=tier]").forEach(r => r.addEventListener("change", () => {
    if (pl && manyProps()) { if (isPriv(f) && pl.value === "all") pl.value = ""; else if (!isPriv(f) && !pl.value) pl.value = "all"; pickEmpty(f); f.querySelector(".whicherr").hidden = true; }
    draw(); }));
  f.querySelectorAll("[name=pscope]").forEach(x => x.addEventListener("change", () => {
    const need = id => (items.find(i => i.id === id).needs || []);
    const fix = () => { let again = false; items.forEach(i => { const n = need(i.id); if (n.length && on(i.id) && !n.some(on)) { at(i.id).checked = false; again = true; } }); if (again) fix(); };
    if (x.checked) { let n = need(x.value); while (n.length && !n.some(on)) { at(n[n.length - 1]).checked = true; n = need(n[n.length - 1]); } } else fix();
    draw(); }));
  if (box) f.elements.privack.addEventListener("change", () => { if (f.elements.privack.checked) box.querySelector(".privackerr").hidden = true; });
  if (pl) pl.addEventListener("change", () => { f.querySelector(".whicherr").hidden = true; });
  draw();
}
function bindAllCams(f) {
  bindTier(f);
  const act = f.querySelector('[name=scope][value="activity"]'), note = f.querySelector(".actnote");
  const ph = f.querySelector('[name=scope][value="photos"]'), phNote = f.querySelector(".photonote"), ack = f.querySelector(".photoackbox");
  // photos ride on activity: unchecking Which days animals came unchecks photos too. While the photos note is
  // shown, it stands in for the season log's notice (it says the same and more), so that one is hidden.
  const photosFollow = () => { if (!ph) return; if (act && !act.checked) ph.checked = false;
    if (ack) { ack.hidden = !ph.checked; if (!ph.checked) { f.elements.photoack.checked = false; ack.querySelector(".ackerr").hidden = true; } }
    if (phNote) phNote.hidden = !ph.checked || !!(ack && !ack.hidden);   // "Photos on." once the note is behind them
    if (note && act) note.hidden = !act.checked || !!(ack && !ack.hidden); };
  // as in the app: checking Activity shows the state-law notice, and it's on only after "Turn on". Unchecking needs no confirm.
  if (act && note) act.addEventListener("change", async () => {
    if (!act.checked) { note.hidden = true; photosFollow(); return; }
    act.checked = false;
    const ok = await confirmActivity();
    act.checked = ok; note.hidden = !ok; photosFollow(); act.focus(); if (ok) f.dispatchEvent(new Event("input", {bubbles: true})); });
  // checking Trail-camera photos checks Which days animals came too, with no second notice: before the server's one
  // acceptance the short photos note shows under the rows with its own box (saving asks for it); after it, photos
  // are a plain checkbox. Unchecking needs no confirm.
  if (ph) ph.addEventListener("change", () => {
    if (ph.checked && act && !act.checked) act.checked = true;
    photosFollow();
    if (ph.checked && ack) ack.scrollIntoView({block: "nearest"}); });
  if (ack) f.elements.photoack.addEventListener("change", () => { if (f.elements.photoack.checked) ack.querySelector(".ackerr").hidden = true; });
  if (!f.elements.places) return;
  const box = f.querySelector(".pickbox");
  const sync = () => { const pick = f.elements.places.value === "pick", props = [...f.querySelectorAll("[name=prop]:checked")].map(x => +x.value);
    box.hidden = !pick;
    f.querySelectorAll("[name=cam]").forEach(x => { const covered = props.includes(+x.dataset.cp);
      if (covered) x.checked = true; else if (x.disabled) x.checked = false;
      x.disabled = covered; });
    if (!pick || f.querySelector(".pickerr:not([hidden])")) pickEmpty(f); };
  f.elements.places.addEventListener("change", sync); f.querySelectorAll("[name=prop],[name=cam]").forEach(x => x.addEventListener("change", sync));
}
// The same message the CheapHunter app's Share button sends: plain steps, then the pairing data the app reads from it.
function shareMessage(p) {
  return "Here's a read-only key for my CheapHunter Forecast server. In the CheapHunter app, tap Forecast "
    + "(if it's connected to a server already, tap Server at the top right or in the ☰ menu there), then Someone sent me a key, "
    + "and paste this whole message. Or open " + (p.url || "the server's address") + " in a web browser and sign in with the key (the part starting with chs_). "
    + "Keep it to yourself: anyone who has it can read what I shared.\n\n" + JSON.stringify(p);
}
// The share key list: one row per key (name · what it can see · last used), one row open at a time. A key that
// was just made or remade (SK_FRESH) is shown once in its open row; it lives only in this page's memory.
let SK = null, SK_OPEN = null, SK_FRESH = null;   // the last list; the open row (a key_id or "new"); the key just made
function scopeNames(k) {
  if (k.tier === "privileged") {
    const it = privTier().items, on = it.filter(i => k.scopes.includes(i.id));
    return on.length === it.length ? "Everything, with photos of people or vehicles" : on.length === it.length - 1 && !k.scopes.includes("people") ? "Everything except photos with people or vehicles"
      : on.map(i => esc(i.name)).join(", ") || "Nothing";
  }
  return Object.keys(SK.scopes).filter(s => k.scopes.includes(s)).map(s => esc(scopeWords(s, SK.scopes[s])[0])).join(", ") || "Nothing"; }
function camWords(k) {
  if (k.properties == null && k.cameras == null) return "All my places";
  const props = (k.properties || []).map(p => propName(p)), n = (k.cameras || []).length;
  return props.concat(n ? [n + (n === 1 ? " camera" : " cameras")] : []).join(" + ");
}
function skUsed(k) { return k.revoked_at ? "revoked " + longTime(k.revoked_at) : k.last_used_at ? "last used " + longTime(k.last_used_at) : "never used"; }
function skFresh(k) {
  const f = SK_FRESH;
  return '<div class="skfresh"><h4 class="skmade" tabindex="-1">' + esc(f.heading) + "</h4>"
    + '<p class="skwarn"><b>Copy it now: for safety the server keeps only a scrambled copy, so it can’t show it again.</b></p>'
    + (f.pairing_warning ? '<p class="err">' + urlMsg(f.pairing_warning).html + "</p>" : "")
    + '<code class="tok bigtok" id="freshkey">' + esc(f.token) + "</code>"
    + '<div class="row"><button class="btn primary" type="button" id="copykey">Copy key</button><span class="msg" id="copykeymsg" role="status"></span></div>'
    + (f.qr_svg ? '<div class="qr">' + f.qr_svg + '</div><p class="note">In the CheapHunter app: tap <b>Forecast</b>, then <b>Scan the code</b>.</p>'
      : '<p class="note">No QR code yet. ' + (f.pairing_error ? urlMsg(f.pairing_error).html + " " : "") + "The key still works typed into the app by hand.</p>")
    + '<dl class="kv"><dt>URL</dt><dd>' + esc((f.pairing && f.pairing.url) || "not set (Settings → Connect your phone → Change the server’s address)") + "</dd></dl>"
    + (f.pairing ? '<p class="note">Not standing together? Copy the message, paste it into a text or email to ' + esc(k.label) + " (you pick how), and in the app they tap <b>Forecast</b>, then <b>Someone sent me a key</b>, and paste the whole message.</p>"
      + '<div class="row"><button class="btn" type="button" id="copyshare">Copy message to send</button><span class="msg" role="status"></span></div>'
      + '<textarea id="sharemsg" class="sharemsg" rows="5" readonly hidden aria-label="Message to send"></textarea>' : "")
    + '<div class="row"><button class="btn" type="button" id="freshdone">Done: hide the key</button></div></div>';
}
function skRow(k) {
  const open = SK_OPEN === k.key_id, id = k.key_id;
  let body = "";
  if (open) {
    body = (SK_FRESH && SK_FRESH.key_id === id ? skFresh(k) : "")
      + (k.revoked_at
        ? '<p class="note">Revoked: this key no longer works. Restore it to let the same key work again, or delete it.</p>'
          + '<div class="row"><button class="btn" type="button" data-restore>Restore</button><button class="btn danger" type="button" data-delete>Delete</button><span class="msg" role="status"></span></div>'
        : '<form class="sharekey" data-id="' + id + '"><div class="row"><label class="lbl">Buddy’s name <input type="text" name="label" maxlength="80" required value="' + esc(k.label) + '"></label>'
          + '<span class="note">key …' + esc(k.hint) + " · made " + esc(longTime(k.created_at)) + "</span></div>" + relationField(k)
          + shareFields(k, SK.scopes) + '<div class="row"><button class="btn primary" type="submit" disabled>Save</button><span class="msg" role="status"></span></div>'
          + '<div class="row skmore"><button class="btn" type="button" data-rotate>Make a new key for ' + esc(k.label) + '</button><button class="btn danger" type="button" data-revoke>Revoke</button></div>'
          + '<p class="note">Lost the key? Make a new one: same name and access, and the old key stops working at once.</p></form>');
  }
  return '<div class="skrow' + (k.revoked_at ? " revoked" : "") + (open ? " open" : "") + '" data-id="' + id + '">'
    + '<button type="button" class="skhead" id="skh' + id + '" aria-expanded="' + open + '" aria-controls="skb' + id + '">'
    + '<span class="skname">' + esc(k.label) + '</span><span class="sktier' + (k.tier === "privileged" ? " priv" : "") + '">' + (k.tier === "privileged" ? "Privileged" : "Standard") + "</span>" + (k.revoked_at ? '<span class="skbadge">Revoked</span>' : "")
    + (k.relation ? '<span class="skrel">' + esc(k.relation) + "</span>" : "")
    + '<span class="sksum">' + scopeNames(k) + " · " + esc(camWords(k)) + " · " + esc(skUsed(k)) + "</span></button>"
    + '<div class="skbody" id="skb' + id + '" role="region" aria-labelledby="skh' + id + '"' + (open ? "" : " hidden") + ">" + body + "</div></div>";
}
function skNewRow() {
  return '<div class="skrow open new"><div class="skbody" role="region" aria-labelledby="sknewh"><form id="newshare" novalidate><h4 id="sknewh">Share with a buddy</h4>'
    + '<div class="row"><label class="lbl">Buddy’s name <input type="text" name="label" id="skname" maxlength="80" required placeholder="e.g. Hunting buddy" aria-describedby="sknameerr"></label></div>'
    + '<p class="err" id="sknameerr" hidden></p>' + relationField(null) + shareFields(null, SK.scopes)
    + '<div class="row"><button class="btn primary" type="submit">Make a key to send</button><button class="btn" type="button" id="sknewcancel">Cancel</button><span class="msg" role="status"></span></div></form></div></div>';
}
// keep: an action on this card redraws it; without it (Settings opened) any key on screen is dropped
async function loadShare(keep) {
  if (!keep) { SK_OPEN = null; SK_FRESH = null; }
  SK = await api("api/v1/share-keys"); ACT_NOTICE = SK.activity_notice || ""; PHOTO_WARN = SK.photos_disclaimer || null;
  drawShare();
}
function drawShare(focus) {
  const box = $("share");
  if (SK_OPEN !== null && SK_OPEN !== "new" && !SK.keys.some(k => k.key_id === SK_OPEN)) SK_OPEN = null;
  box.innerHTML = '<p class="note">Give a hunting buddy a key that can only <b>look</b> at what you pick, in the app or on this server’s web page: never your settings or pairing, and no photos unless you turn them on. A <b>Privileged</b> key is for a property’s owner: it can look at more, but only what you check. Photos with people or vehicles start unchecked. Change what they see at any time; revoke the key to cut them off.'
      + (S.cameras.length > 1 || manyProps() ? " Which places? limits the forecast and the season log too." + (manyProps() ? " Picking a whole property also covers cameras you add there later." : "") : "") + "</p>"
    + '<div class="row"><button class="btn primary" type="button" id="sknew" aria-expanded="' + (SK_OPEN === "new") + '"' + (SK_OPEN === "new" ? " disabled" : "") + ">+ Share with a buddy</button></div>"
    + '<div class="sklist">' + (SK_OPEN === "new" ? skNewRow() : "") + (SK.keys.map(skRow).join("") || (SK_OPEN === "new" ? "" : '<p class="note">You aren’t sharing with anyone yet.</p>')) + "</div>";
  $("sknew").onclick = () => { SK_OPEN = "new"; drawShare("#skname"); };
  box.querySelectorAll(".skhead").forEach(b => b.onclick = () => {
    const id = +b.closest(".skrow").dataset.id; SK_OPEN = SK_OPEN === id ? null : id; drawShare("#skh" + id); });
  const nf = $("newshare");
  if (nf) bindNewShare(nf);
  const row = SK_OPEN !== null && SK_OPEN !== "new" ? box.querySelector('.skrow[data-id="' + SK_OPEN + '"]') : null;
  if (row) bindShareRow(row, SK.keys.find(k => k.key_id === SK_OPEN));
  if (SK_FRESH && $("copykey")) {
    window.chfPlain.copyButton($("copykey"), () => SK_FRESH.token, () => $("freshkey"), $("copykeymsg"));
    if (SK_FRESH.pairing) { const text = shareMessage(SK_FRESH.pairing), ta = $("sharemsg"); ta.value = text;
      window.chfPlain.copyButton($("copyshare"), () => text, () => { ta.hidden = false; return ta; }, $("copyshare").nextElementSibling); }
    // Done hides the key at once once it was copied; before that it reminds, once, that the key can't be shown again
    [$("copykey"), $("copyshare")].forEach(b => b && b.addEventListener("click", () => { if (SK_FRESH) SK_FRESH.copied = true; }));
    $("freshdone").onclick = () => { if (!SK_FRESH.copied && !confirm("You haven’t copied the key. It can’t be shown again: hide it anyway? (Fine if they scanned the QR code.)")) return;
      SK_FRESH = null; drawShare("#skh" + SK_OPEN); };
  }
  // in place (keep.js keeps the card on screen), unless what it points to is off screen: a new key is shown, say
  if (focus) { const el = box.querySelector(focus); if (el) { el.focus({preventScroll: true}); window.chfPlain.showIfHidden(el); } }
}
const skState = f => JSON.stringify([f.elements.label.value.trim(), shareBody(f)]);
function bindNewShare(nf) {
  bindAllCams(nf);
  const err = $("sknameerr"), name = nf.elements.label, msg = nf.querySelector(".msg");
  const bad = t => { err.textContent = t; err.hidden = !t; name.setAttribute("aria-invalid", t ? "true" : "false"); };
  name.oninput = () => { if (name.value.trim()) bad(""); };
  $("sknewcancel").onclick = () => { SK_OPEN = null; drawShare("#sknew"); };
  nf.onsubmit = async e => { e.preventDefault();
    const label = name.value.trim(), body = shareBody(nf);
    if (!label) { bad("Type your buddy’s name, e.g. Neighbor."); name.focus(); return; }
    if (!body.scopes.length) { msg.className = "msg err"; msg.textContent = "Check what they can see: at least Best times to hunt or Which days animals came."; return; }
    if (photoAckMissing(nf)) return;
    if (pickEmpty(nf)) { nf.elements.places.focus(); return; }
    msg.textContent = "";
    try { const k = await api("api/v1/share-keys", {method: "POST", body: {label, ...body}, btn: sub(e), ok: "Share key made"});
      SK_FRESH = {...k, heading: "Key made for " + k.label}; SK_OPEN = k.key_id; await loadShare(true); drawShare(".skmade"); }
    catch (er) { oops(er); } };
}
function bindShareRow(row, k) {
  const url = "api/v1/share-keys/" + k.key_id, msg = row.querySelector(".msg");
  const DONE = {"": "Share key deleted", "/restore": "Share key restored", "/revoke": "Share key revoked", "/rotate": "New key made: send it to them"};
  const act = async (q, path, then, btn) => { if (!confirm(q)) return;
    try { const r = await api(url + path, {method: path ? "POST" : "DELETE", body: path ? {} : undefined, btn, ok: DONE[path]}); await then(r); } catch (er) { oops(er); } };
  const del = row.querySelector("[data-delete]"), res = row.querySelector("[data-restore]");
  if (del) del.onclick = () => act("Delete the key for “" + k.label + "” for good? It’s already revoked; this removes it from the list.", "",
    async () => { SK_OPEN = null; if (SK_FRESH && SK_FRESH.key_id === k.key_id) SK_FRESH = null; await loadShare(true); drawShare("#sknew"); }, del);
  if (res) res.onclick = () => act("Restore the key for “" + k.label + "”? The key they already have works again right away.", "/restore",
    async () => { await loadShare(true); drawShare("#skh" + k.key_id); }, res);
  const f = row.querySelector("form.sharekey");
  if (!f) return;
  bindAllCams(f);
  const save = f.querySelector("button[type=submit]"), start = skState(f);
  const changed = () => { save.disabled = skState(f) === start; if (!save.disabled && msg.textContent) msg.textContent = ""; };
  f.addEventListener("input", changed); f.addEventListener("change", changed);
  f.onsubmit = async e => { e.preventDefault();
    if (!f.elements.label.value.trim()) { msg.className = "msg err"; msg.textContent = "Type your buddy’s name."; f.elements.label.focus(); return; }
    if (!shareBody(f).scopes.length) { msg.className = "msg err"; msg.textContent = "Check what they can see: at least Best times to hunt or Which days animals came."; return; }
    if (photoAckMissing(f)) return;
    if (pickEmpty(f)) { f.elements.places.focus(); return; }
    msg.textContent = "";
    try { await api(url, {method: "PATCH", body: {label: f.elements.label.value.trim(), ...shareBody(f)}, btn: save, ok: "Share key saved"});
      await loadShare(true); drawShare(); }
    catch (er) { oops(er); } };
  f.querySelector("[data-revoke]").onclick = () => act("Revoke the key for “" + k.label + "”? It stops working right away. You can restore or delete it afterward.", "/revoke",
    async () => { if (SK_FRESH && SK_FRESH.key_id === k.key_id) SK_FRESH = null; await loadShare(true); drawShare("#skh" + k.key_id); }, f.querySelector("[data-revoke]"));
  f.querySelector("[data-rotate]").onclick = () => act("Make a new key for “" + k.label + "”? The key they have now stops working at once; then send them the new one. Same name and access.", "/rotate",
    async r => { SK_FRESH = {...r, heading: "New key made for " + r.label + ": the old one no longer works"}; await loadShare(true); drawShare(".skmade"); }, f.querySelector("[data-rotate]"));
}
async function loadServer() {
  ST = await api("api/v1/status"); CFG = await api("web/api/config");
  const q = ST.queue;
  $("server").innerHTML = '<dl class="kv"><dt>Version</dt><dd>' + esc(ST.version) + "</dd><dt>Photo source</dt><dd>" + esc(ST.source_text || ST.source) + (ST.source_problem ? '<br><span class="err">' + esc(ST.source_problem.message) + "</span>" : "") + (ST.share_link ? '<br><span class="err">Public share link' + (ST.share_link.ok ? ": anyone who has the link can see these photos." : ": paused until its warning is accepted again (Photo source card).") + "</span>" : "") + "</dd>"
    + "<dt>Last check</dt><dd>" + esc(ST.last_poll ? longTime(ST.last_poll) : "not yet") + " (every " + ST.poll_minutes + " min)</dd>"
    + (ST.last_poll_error && !ST.source_problem ? '<dt>Source error</dt><dd class="err">' + esc(ST.last_poll_error) + "</dd>" : "")
    + "<dt>Photos</dt><dd>" + q.done.toLocaleString() + " done · " + q.pending.toLocaleString() + " waiting · " + q.errors + " failed · " + q.duplicates + " duplicates</dd>"
    + "<dt>Animal spotting</dt><dd>" + (ST.detector_installed ? "ready" : '<span class="err">not installed yet: photos wait until it is (Settings → Advanced → Detection models)</span>') + "</dd>"
    + "<dt>Species</dt><dd>" + esc(ST.classifier === "Unclassified" ? "not installed yet: animals are counted, not told apart (Settings → Advanced → Detection models)" : ({starter: "built-in species list", custom: "your own species model"}[(ST.species_head || "").split("+")[0]] || "ready") + ((ST.species_head || "").endsWith("+trained") ? ", plus what you taught it (Teach)" : "")) + "</dd>"
    + "<dt>Forecast built</dt><dd>" + esc(ST.forecast_built_at ? longTime(ST.forecast_built_at) : "not yet") + "</dd></dl>"
    + '<div class="row"><button class="btn" type="button" id="logout">Sign out of this browser</button></div>';
  $("logout").onclick = () => signOutOwner($("logout"));
  window.chfUpdates.card($("updcard"), ST, {longTime, onChange: async () => { await loadServer(); renderBanners(); }});
  renderLive();
}
// the Photo source card's live status (activity.js): refreshed every few seconds while the card is on screen
let LIVE_T = null, LIVE_VIS = false, LIVE_OBS = null, LIVE_BUSY = false;
// the live blocks: the Photo source card's and the Sync photos with storage card's (Advanced), the same status
const liveEls = () => ["srclive", "synclive"].map(id => $(id)).filter(Boolean);
function renderLive() {
  const els = liveEls();
  if (!els.length || !ST || !ST.activity) return;
  for (const el of els) {
    el.innerHTML = window.chfActivity.html(ST.activity, ST.source_text || ST.source);
    el.querySelectorAll("[data-jump]").forEach(b => b.onclick = () => { const c = $(b.dataset.jump); if (c) revealSetting(c.closest(".card"), true); });
    el.querySelectorAll("[data-jobcancel]").forEach(b => b.onclick = async () => { b.disabled = true;
      try { await api(b.dataset.jobcancel, {method: "POST", body: {}, ok: "Stopping it"}); } catch (err) { b.disabled = false; } tickLive(); });
  }
  const lc = ST.activity.linkcheck, k = lc ? lc.state + "|" + lc.finished_at + "|" + (lc.error || "") : "";
  if (k !== CHK_SEEN) { CHK_SEEN = k; loadCheck(); }   // started or finished: the summary below the button follows
}
// "Sync photos with storage" (photocheck.py, photosync.py): first a check of the storage (names and sizes only),
// then a preview with a camera for each folder, then Sync. Progress shows in the live block above (activity.js)
let CHK_SEEN = null;
function checkSection(stores) {
  return '<p class="note">Makes the server’s photos match your storage. First the server checks your storage: '
    + "it lists names and sizes only, downloads no photo and changes nothing. Then it shows what a sync would change and which camera each folder belongs to, "
    + "and nothing changes until you press <b>Sync now</b>. Your storage itself is never changed. Thumbnails are made again as pages need them.</p>"
    + '<div class="row"><label><input type="checkbox" id="chkpre" checked> Also make thumbnails for the newest photos now (a few dozen, slowly)</label></div>'
    + (stores ? '<div class="row"><label for="chkstore">Storage</label><select id="chkstore">' + stores.map(x => '<option value="' + x.id + '"' + (x.default ? " selected" : "") + ">"
      + esc(x.short + " · " + storageWords(x)) + "</option>").join("") + "</select></div>" : "")
    + '<div class="row"><button class="btn" type="button" id="chkstart">Sync photos with storage</button></div><div id="chkout" aria-live="polite"></div>';
}
const pathList = (title, paths, count) => !count ? "" : "<details><summary>" + esc(title) + " (" + count.toLocaleString() + ")</summary><ul class=\"paths\">"
  + paths.map(p => "<li>" + esc(p) + "</li>").join("") + "</ul>" + (count > paths.length ? '<p class="note">The first ' + paths.length.toLocaleString() + " are listed.</p>" : "") + "</details>";
const {NEWCAM, folderCamName, syncEffects, effectsHtml} = window.chfSync;
function syncPicks() {
  const out = {};
  document.querySelectorAll("#chkout select[data-folder]").forEach(s => { out[s.dataset.folder] = s.value; });
  return out;
}
function previewHtml(c) {
  const props = new Set(c.cameras.map(x => x.property)).size > 1;
  const camOpts = (f) => {
    const known = c.cameras.some(x => x.camera === f.camera), here = c.cameras.some(x => x.camera === f.folder);
    return (here ? "" : '<option value="' + NEWCAM + '"' + (known ? "" : " selected") + ">New camera “" + esc(folderCamName(f.folder)) + "”</option>")
      + byName(c.cameras).map(x => '<option value="' + esc(x.camera) + '"' + (x.camera === f.camera ? " selected" : "") + ">" + esc(x.name) + (props && x.property ? " (" + esc(x.property) + ")" : "") + "</option>").join("");
  };
  const rows = c.folders.map(f => "<tr><td><b>" + esc(f.name) + "</b><br><span class=\"note\">" + f.files.toLocaleString() + " photos: " + f.found.toLocaleString() + " already here, "
    + f.new.toLocaleString() + " new" + (f.changed ? ", " + f.changed.toLocaleString() + " changed size" : "") + '</span></td><td><select data-folder="' + esc(f.folder) + '" aria-label="Camera for ' + esc(f.name) + '">' + camOpts(f) + "</select></td></tr>").join("");
  const all = c.missing > 0 && c.found === 0 && c.changed === 0;
  return (c.folders.length ? "<h4>Which camera is each folder?</h4><p class=\"note\">Each folder at the top of your storage is one camera. Pick a camera that’s here already to keep its settings and results, or keep the new one.</p><table class=\"form syncmap\">" + rows + "</table>"
      + (c.folders_more ? '<p class="note">' + c.folders_more.toLocaleString() + " more folders aren’t listed; they keep the camera named like the folder.</p>" : "") : '<p class="note">Your storage has no photos.</p>')
    + '<div id="chkfx"></div>'
    + (all ? '<div class="row"><label><input type="checkbox" id="chkall"> Your storage has none of the ' + c.missing.toLocaleString() + " photos the server knows. Yes, remove them all from the server (check first that the photo source is the right folder)</label></div>" : "")
    + '<div class="row"><button class="btn primary" type="button" id="chksync"' + (all ? " disabled" : "") + ">Sync now</button></div>";
}
async function loadCheck() {
  const out = $("chkout"), btn = $("chkstart");
  if (!out) return;
  let c;
  try { c = await api("web/api/admin/photos/check"); } catch (err) { out.innerHTML = '<p class="err">' + esc(err.message) + "</p>"; return; }
  if (btn) btn.disabled = c.running;
  const sum = window.chfActivity.checkSummary(c);
  out.innerHTML = (!sum ? "" : '<p class="' + (c.state === "failed" ? "err" : "") + '"><b>' + esc(sum) + "</b></p>")
    + (c.state === "done" && c.error ? '<p class="err">Couldn’t sync: ' + esc(c.error) + "</p>" : "")
    + (c.state === "done" ? pathList("Here but no longer in storage", c.missing_paths, c.missing) + pathList("Photos that changed size", c.changed_paths, c.changed) : "")
    + (c.state === "done" && c.can_sync ? previewHtml(c) : "")
    + (c.state === "done" && !c.can_sync ? '<p class="note">This check is too old to sync from, or the photo source changed since. Press Sync photos with storage again.</p>' : "");
  bindPreview(c);
}
function bindPreview(c) {
  const fx = $("chkfx"), go = $("chksync");
  if (!go) return;
  const redraw = () => { fx.innerHTML = effectsHtml(syncEffects(c, syncPicks())); };
  document.querySelectorAll("#chkout select[data-folder]").forEach(s => s.onchange = redraw);
  const all = $("chkall");
  if (all) all.onchange = () => { go.disabled = !all.checked; };
  redraw();
  go.onclick = async () => {
    const e = syncEffects(c, syncPicks());
    if ((e.removed || e.gone.length) && !confirm("Remove " + e.removed.toLocaleString() + " photos that are no longer in your storage from the server, with their sightings"
      + (e.gone.length ? ", and the cameras " + e.gone.join(", ") : "") + "? Your storage isn’t changed.")) return;
    try { await api("web/api/admin/photos/sync", {method: "POST", body: {cameras: syncPicks(), remove_all: !!(all && all.checked)}, btn: go, ok: "Sync started: it shows above as it goes"}); go.disabled = true; }
    catch (err) { return; }
    CHK_SEEN = null; tickLive(); };
}
function bindCheck() {
  const btn = $("chkstart");
  if (!btn) return;
  btn.onclick = async () => {
    const store = $("chkstore");
    try { await api("web/api/admin/photos/check", {method: "POST", body: {prebuild: $("chkpre").checked, storage: store ? +store.value : null}, btn, ok: "Checking your storage: it shows above as it goes"}); btn.disabled = true; }
    catch (err) { return; }
    CHK_SEEN = null; tickLive(); };
  loadCheck();
}
function watchLive() {
  const els = liveEls(), seen = new Set();
  if (LIVE_OBS) LIVE_OBS.disconnect();
  if (!els.length) return;
  if (window.IntersectionObserver) {
    LIVE_OBS = new IntersectionObserver(es => { es.forEach(e => e.isIntersecting ? seen.add(e.target) : seen.delete(e.target)); LIVE_VIS = seen.size > 0; if (LIVE_VIS) tickLive(); });
    els.forEach(el => LIVE_OBS.observe(el)); }
  else LIVE_VIS = true;
}
async function tickLive() {
  clearTimeout(LIVE_T);
  if (!liveEls().some(el => el.isConnected) || !LIVE_VIS || document.hidden || LIVE_BUSY) return;   // the observer or a tab switch starts it again
  LIVE_BUSY = true;
  try { ST = await api("api/v1/status"); renderLive(); renderBanners(); } catch (e) { /* offline for a moment */ }
  LIVE_BUSY = false;
  LIVE_T = setTimeout(tickLive, 5000);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) tickLive(); });

// ------------------------------------------------------------------ admin: server settings (editable)
const SET_FIELDS = [
  ["lat", "Where your cameras are", "ll", "For sunrise, sunset and weather. Used by properties without their own location."],
  ["lon", "Longitude", "number", ""],     // drawn in the lat row (one "where your cameras are" row)
  ["tz", "Time zone", "tz", "Where the cameras are. Changing it fetches the weather again and updates photo times in seconds; photos aren’t processed again."],
  ["public_url", "Public address", "text", "The address your phone uses to reach this server; it goes into the QR code. Use https:// (plain http:// works, with a warning)."],
  ["poll_minutes", "Check for new photos every (min)", "number", ""],
  ["visit_gap_minutes", "Visit gap (min)", "number", "Photos closer than this form one visit. Changing it regroups every visit."],
  ["min_animal_conf", "Minimum animal confidence", "number", "Detections below this are ignored. Changing it recounts every photo from the stored detections; lowering it below the old value also reprocesses photos with boxes that were never classified."],
  ["repeat_filter", "Ignore repeat detections", "bool", "Don’t count static objects the camera keeps mistaking for animals (a bucket, a stump). Their boxes are kept, just not counted."],
  ["new_pages", "Open the new pages first", "bool", "The server’s address opens the new pages, which look like the CheapHunter app. These older pages stay at /old, and Settings in the new pages has a row back to them."],
  ["camera_clock", "Clock for new cameras", "clock", ""],
  ["weather_enabled", "Use the weather forecast", "bool", "Makes the forecast much better. Needs internet; sends only a rough location (about 10 km) to Open-Meteo: the one above, or with none saved the middle of your camera spots."],
  // optional season dates (month-day): the forecast uses them only if its own check finds they help (selfcheck.py)
  ["season_opener", "Deer season opens (optional)", "md", "Pick the month, then the day. Leave it Not set if you’re not sure. Check your state’s regulations."],
  ["rut_peak", "Peak of the rut (optional)", "md", "Only a fallback: each property has its own rut date, filled in from its location (Cameras & properties → Properties). This one is used only for a property with none. The forecast uses these dates only if its check against your photos finds they help."],
  // Expert (shown folded): how hard photos are read from a connected photo source (a NAS, cloud storage)
  // both numbers: 0 = automatic (U5); turning background thumbnails off is its own switch
  ["photo_reads", "Photos read at once", "number", "From a connected photo source, over one shared connection; everything that reads photos shares this limit. The rest wait their turn: pages first, then new photos, then background thumbnails. 0 = automatic (2 for SFTP, 4 for the others). Lower it for a slow NAS.", true],
  ["thumb_warmup", "Background thumbnails", "bool", "Makes the thumbnails of every sighting ahead, so pages open fast. Turn it off to leave the photo source alone between checks.", true],
  ["thumb_warmup_mb_s", "Background thumbnails speed (MB/s)", "number", "How fast they may read from the photo source. 0 = automatic (1 MB/s). Lower it for a slow NAS.", true],
];
// which Settings section each of them is in: Location & time, Sharing & access, Advanced
const SET_GROUP = {lat: "loc", lon: "loc", tz: "loc", camera_clock: "loc", weather_enabled: "loc", season_opener: "loc", rut_peak: "loc", public_url: "addr",
  poll_minutes: "det", visit_gap_minutes: "det", min_animal_conf: "det", repeat_filter: "det", new_pages: "det", photo_reads: "det", thumb_warmup: "det", thumb_warmup_mb_s: "det"};
function recountText(rc) {
  if (!rc) return "";
  if (rc.pending) return "Recount queued: it runs after any photos being processed. Reload to see the result.";
  const l = rc.last;
  if (!l) return "Not run yet.";
  return "Last run " + longTime(l.at) + ": " + l.photos.toLocaleString() + " photos checked, " + l.changed.toLocaleString() + " changed"
    + (l.requeued ? ", " + l.requeued + " sent back for processing" : "") + (l.repeat_marked ? ", " + l.repeat_marked + " repeat boxes ignored" : "")
    + (l.copies ? ", " + l.copies.toLocaleString() + (l.copies === 1 ? " copy" : " copies") + " counted once" : "") + (l.full ? "" : " (new photos only)") + ".";
}
// the success toast of a settings form: "Time zone saved", "Location saved", or "Settings saved" for several
function savedText(keys) {
  const k = keys.filter(x => x !== "lon" || !keys.includes("lat"));
  if (k.length !== 1) return "Settings saved";
  if (k[0] === "lat" || k[0] === "lon") return "Default location saved";
  if (k[0] === "weather_enabled") return "Weather setting saved";
  const f = SET_FIELDS.find(x => x[0] === k[0]);
  return (f ? f[1].replace(/ \(.*\)$/, "") : "Setting") + " saved";
}
// server messages name the setting by its .env name (PUBLIC_URL), which the web app calls the public address
// the server's address messages, in plain words with a link to the setup guide (plain.js)
const urlMsg = s => window.chfPlain.urlMessage(s);
let ZONES = [];
// a season date as two big selects, Month then Day (no typed format), and a one-tap Clear. Saved as "MM-DD" or "".
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const monthDays = m => [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1] || 31;   // Feb 29: the date recurs every year
function mdDays(m, d) { return '<option value="">Day</option>' + (m ? Array.from({length: monthDays(m)}, (_, i) => '<option value="' + (i + 1) + '"' + (i + 1 === d ? " selected" : "") + ">" + (i + 1) + "</option>").join("") : ""); }
function mdPicker(k, val) {
  const mm = /^(\d{1,2})-(\d{1,2})$/.exec(val || ""), m = mm ? +mm[1] : 0, d = mm ? +mm[2] : 0;
  return '<div class="mdrow"><select name="' + k + '_m" id="set-' + k + '" aria-label="Month"><option value="">Not set</option>'
    + MONTHS.map((n, i) => '<option value="' + (i + 1) + '"' + (i + 1 === m ? " selected" : "") + ">" + n + "</option>").join("") + "</select>"
    + '<select name="' + k + '_d" aria-label="Day"' + (m ? "" : " disabled") + ">" + mdDays(m, d) + "</select>"
    + '<button class="btn mdclear" type="button" data-md="' + k + '"' + (m ? "" : " hidden") + ">Clear</button></div>";
}
// what properties without their own location use, under the boxes: the cameras' spots, or nothing (say how to fix)
function locUsed(u) {
  const el = $("locused"); if (!el) return;
  const src = u && u.source;
  el.className = src ? "note" : "err";
  el.textContent = src === "cameras" ? "Using your cameras’ location (about " + u.lat + ", " + u.lon + "), from their spots on the map or their photos’ GPS tags. Rounded to about 10 km, it’s what goes to the weather service. Type numbers here to use another spot."
    : src ? "" : "No location yet: the forecast has no sunrise, sunset, weather or week forecast until you set it. Type the numbers, or press and hold your spot in a maps app to copy them and paste them here.";
  el.hidden = src === "default";
}
// Location & time: every change saves by itself, one at a time (a double tap or a quick second change waits for the
// first; nothing is sent twice), with one toast. The card isn't drawn again after a save, so typing goes on.
function bindLocForm(f, v) {
  const cur = {...v}; let chain = Promise.resolve();
  const hint = () => f.querySelector(".llhint");
  const llMsg = (text, bad) => { const h = hint(); if (h) { h.className = (bad ? "err" : "note") + " llhint"; h.textContent = text; } };
  const save = body => (chain = chain.then(async () => {
      // compared when its turn comes: a second identical change (a double tap, paste then blur) sends nothing
      if (!Object.keys(body).some(k => JSON.stringify(body[k]) !== JSON.stringify(cur[k]))) return;
      try { const r = await api("web/api/admin/settings", {method: "PUT", body, ok: savedText(Object.keys(body))});
        Object.assign(cur, r.values); locUsed(r.location_used); CFG = await api("web/api/config"); afterSave({forecast: true}); }
      catch (err) { oops(err); }
    }));
  const md = k => { const m = f.elements[k + "_m"].value, d = f.elements[k + "_d"].value;
    return m ? (d ? String(m).padStart(2, "0") + "-" + String(d).padStart(2, "0") : null) : ""; };
  // typing: still on the way to the other box (one filled, the other not yet): no error until the pair is left
  const ll = typing => {
    const a = f.elements.lat.value.trim(), o = f.elements.lon.value.trim();
    if (!a && !o) { llMsg(window.chfLatLon.HINT || "", false); return save({lat: null, lon: null}); }
    if (!a || !o) { if (typing) llMsg(window.chfLatLon.HINT || "", false); else llMsg("Fill in both boxes, or paste “lat, lon” from a maps app into one.", true); return; }
    const lat = Number(a), lon = Number(o);
    if (!isFinite(lat) || !isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) { llMsg("Latitude goes from -90 to 90 and longitude from -180 to 180. Check the numbers.", true); return; }
    if (lat === 0 && lon === 0) { llMsg("0, 0 is in the ocean, not where your cameras are. Type your spot’s numbers.", true); return; }
    llMsg(window.chfLatLon.HINT || "", false);
    return save({lat, lon});
  };
  f.onsubmit = e => { e.preventDefault(); ll(); };   // Enter in a box saves it, once
  // both boxes filled at once (a pasted "lat, lon", Use my location: not typing) save straight away
  // one handler of each kind, set (not added): the card is drawn again when another Settings card is saved and
  // keeps its form, so added listeners piled up and each later change was sent once per draw
  f.oninput = e => { if (!e.isTrusted && e.target.name === "lon") ll(); };
  // leaving the pair with one box still empty (nothing typed in it, so no change event): now it's said
  f.onfocusout = e => {
    const k = e.target.name || "", to = e.relatedTarget && e.relatedTarget.name;
    if ((k === "lat" || k === "lon") && to !== "lat" && to !== "lon" && !f.elements.lat.value.trim() !== !f.elements.lon.value.trim()) ll();
  };
  f.onchange = e => {
    const el = e.target, k = el.name || "";
    if (k === "lat" || k === "lon") {
      // one box typed and the focus moved to the other (Tab, a tap): not "Fill in both boxes" yet. Where the
      // focus went is known only after this event
      const other = f.elements[k === "lat" ? "lon" : "lat"];
      if (el.value.trim() && !other.value.trim()) setTimeout(() => ll(document.activeElement === other), 0);
      else ll();
    }
    else if (/_m$/.test(k)) { const base = k.slice(0, -2), d = f.elements[base + "_d"], keep = +d.value, m = +el.value;
      d.innerHTML = mdDays(m, Math.min(keep, monthDays(m))); d.disabled = !m; f.querySelector('[data-md="' + base + '"]').hidden = !m;
      const x = md(base); if (x !== null) save({[base]: x}); else d.focus(); }
    else if (/_d$/.test(k)) { const base = k.slice(0, -2), x = md(base); if (x !== null) save({[base]: x}); }
    else if (el.type === "checkbox") save({[k]: el.checked});
    else if (k) save({[k]: el.value});
  };
  f.querySelectorAll(".mdclear").forEach(b => b.onclick = () => { const k = b.dataset.md;
    f.elements[k + "_m"].value = ""; f.elements[k + "_d"].innerHTML = mdDays(0); f.elements[k + "_d"].disabled = true; b.hidden = true; save({[k]: ""}); });
}
async function loadAdminSettings() {
  let r;
  try { r = await api("web/api/admin/settings"); if (!ZONES.length) ZONES = await api("web/api/admin/timezones"); } catch (err) { ["config", "config-addr", "config-det"].forEach(id => TOAST.loadFailed($(id), err, loadAdminSettings)); return; }
  const v = r.values, warn = r.warnings || {};
  // the words on the left name the box on the right (a <label for>: a tap on them works too); the location row has
  // two boxes, each with its own name
  const lbl = f => (f[2] === "ll" ? '<span class="setlbl">' : '<label class="setlbl" for="set-' + f[0] + '">') + esc(f[1])
    + (f[3] ? '<br><small class="note">' + esc(f[3]) + "</small>" : "") + (f[2] === "ll" ? "</span>" : "</label>");
  const llBox = k => '<input type="number" name="' + k + '" data-ll="' + k + '" step="any" class="num" aria-label="' + (k === "lat" ? "Latitude" : "Longitude")
    + '" placeholder="' + (k === "lat" ? "Latitude" : "Longitude") + '" value="' + esc(v[k] == null ? "" : v[k]) + '">';
  const geo = window.isSecureContext && navigator.geolocation;   // the browser's own location, as in setup: nothing new is contacted
  const setRow = f => "<tr><td>" + lbl(f) + "</td><td>" + input(f) + (warn[f[0]] ? '<br><small class="' + (urlMsg(warn[f[0]]).bad ? "err" : "note") + '">' + urlMsg(warn[f[0]]).html + "</small>" : "")
    + "</td></tr>";
  const input = ([k, , type]) => type === "bool" ? '<input type="checkbox" class="bigck" id="set-' + k + '" name="' + k + '"' + (v[k] ? " checked" : "") + ">"
    : type === "ll" ? '<div class="llrow">' + llBox("lat") + llBox("lon") + "</div>" + (geo ? '<button class="btn" type="button" id="setgeo">📍 Use my location</button>' : "") + window.chfLatLon.hint()
      + '<p class="note" id="locused" aria-live="polite"></p>'
    : type === "tz" ? '<select id="set-' + k + '" name="' + k + '">' + window.chfPlain.zoneOptions(ZONES.includes(v[k]) ? ZONES : [v[k], ...ZONES], v[k], esc) + "</select>"
    : type === "clock" ? '<select id="set-' + k + '" name="' + k + '">' + ["local", "always_dst", "always_std"].map(c => '<option value="' + c + '"' + (c === v[k] ? " selected" : "") + ">" + clockName(c) + "</option>").join("") + "</select>"
    : type === "md" ? mdPicker(k, v[k])
    : '<input type="' + type + '" id="set-' + k + '" name="' + k + '"' + (type === "number" ? ' step="any" class="num"' : "") + ' value="' + esc(v[k] == null ? "" : v[k]) + '">';
  // three forms, each in its own section: Location & time, Sharing & access (the address), Advanced (detection)
  // the time zone first: it's what people come here for
  const rows = (g, expert) => SET_FIELDS.filter(f => f[0] !== "lon" && (f[0] !== "new_pages" || CFG && CFG.new_pages) && (SET_GROUP[f[0]] || "det") === g && !f[4] === !expert).sort((a, b) => (b[0] === "tz") - (a[0] === "tz")).map(setRow).join("");
  const save = '<div class="row"><button class="btn primary" type="submit">Save</button><span class="msg"></span></div></form>';
  // Location & time saves each change by itself (one toast each): no Save button, nothing left "not saved"
  morph($("config"), '<form id="setform" data-group="loc"><p class="note">Each change saves by itself and applies right away.</p><table class="form">' + rows("loc") + "</table></form>");
  locUsed(r.location_used);
  morph($("config-addr"), '<form id="setform-addr" data-unsaved data-group="addr"><table class="form">' + rows("addr") + "</table>" + save);
  morph($("config-det"), '<form id="setform-det" data-unsaved data-group="det"><table class="form">' + rows("det") + "</table>"
    + '<details class="expert"><summary>Expert settings</summary><table class="form">' + rows("det", true) + "</table></details>" + save
    + '<h4>Recount</h4><p class="note">Works out sightings and visits again from the boxes already stored, at the settings above. No models needed; the server keeps running. It happens by itself when you change the confidence or the repeat filter.</p>'
    + '<div class="row"><button class="btn" type="button" id="recount"' + (r.recount && r.recount.pending ? " disabled" : "") + ">Recount now</button>"
    + '<span class="note" id="recountmsg">' + esc(recountText(r.recount)) + "</span></div>");
  bindLocForm($("setform"), v);
  ["setform-addr", "setform-det"].forEach(id => { const f = $(id);
  f.onsubmit = async e => { e.preventDefault(); const msg = f.querySelector(".msg"), body = {};
    for (const [k, , type] of SET_FIELDS) {
      if ((SET_GROUP[k] || "det") !== f.dataset.group) continue;
      const el = f.elements[k]; if (!el) continue; let x = type === "bool" ? el.checked : el.value.trim();
      if (type === "number" || type === "ll") x = x === "" ? null : Number(x);
      if (k === "public_url" && x === "") x = "";
      if (type === "md" && x === (v[k] || "")) continue;
      if (JSON.stringify(x) !== JSON.stringify(v[k])) body[k] = x;
    }
    if (("lat" in body) || ("lon" in body)) { body.lat = f.elements.lat.value === "" ? null : Number(f.elements.lat.value); body.lon = f.elements.lon.value === "" ? null : Number(f.elements.lon.value); }
    if (!Object.keys(body).length) { msg.className = "msg"; msg.textContent = "Nothing changed"; return; }
    if ("visit_gap_minutes" in body && !confirm("Changing the visit gap regroups every visit. Continue?")) return;
    msg.textContent = "";
    // this card shows what the server has now; the page follows quietly (a new location or time zone: a new forecast)
    try { await api("web/api/admin/settings", {method: "PUT", body, btn: sub(e), ok: savedText(Object.keys(body))}); CFG = await api("web/api/config"); await loadAdminSettings();
      if ("public_url" in body) await loadPair(); afterSave({forecast: true}); }
    catch (err) { oops(err); } }; });
  if ($("setgeo")) $("setgeo").onclick = () => { const b = $("setgeo"), f = $("setform"), h = f.querySelector(".llhint"), done = () => { b.disabled = false; b.textContent = "📍 Use my location"; };
    b.disabled = true; b.textContent = "Finding you…";
    navigator.geolocation.getCurrentPosition(p => { done(); f.elements.lat.value = Math.round(p.coords.latitude * 100) / 100; f.elements.lon.value = Math.round(p.coords.longitude * 100) / 100;
      for (const x of [f.elements.lat, f.elements.lon]) x.dispatchEvent(new Event("input", {bubbles: true})); },
      e => { done(); if (h) { h.className = "err llhint"; h.textContent = e.code === 1 ? "Location access was turned down. Type the numbers, or press and hold your spot in a maps app to copy them and paste them here." : "Couldn’t get your location. Type the numbers, or press and hold your spot in a maps app to copy them."; } },
      {enableHighAccuracy: false, timeout: 15000, maximumAge: 600000}); };
  $("recount").onclick = async () => { try { const x = await api("web/api/admin/recount", {method: "POST", body: {}, btn: $("recount"), ok: "Recount queued"});
    $("recount").disabled = true; $("recountmsg").textContent = recountText(x.recount); } catch (err) { /* toasted */ } };
}

// ------------------------------------------------------------------ admin: animals in the area (species.js)
let spTimer = null;
function relabelText(d) {
  if (d.reclassify_pending) return "Relabeling your photos from the stored crops…";
  const l = d.last_reclassify; return l ? "Last relabel: " + l.changed.toLocaleString() + " boxes changed, " + l.photos_recounted.toLocaleString() + " photos recounted." : "";
}
// while photos are relabeled the card follows; with picks not saved yet it waits, and keeps them
function speciesAgain() {
  const f = $("spform"); if (!$("species")) return;
  if (f && window.chfUnsaved.formDirty(f)) { spTimer = setTimeout(speciesAgain, 3000); return; }
  loadSpecies();
}
async function loadSpecies() {
  const box = $("species"); if (!box) return;
  let d; try { d = await api("web/api/admin/species"); } catch (err) { TOAST.loadFailed(box, err, loadSpecies); return; }
  if (!box.isConnected) return;     // Settings was drawn again meanwhile (reload): that draw's own loadSpecies fills the new card
  box.innerHTML = '<p class="note">Uncheck animals that don’t live where your cameras are: the species guesser never picks them, so a raccoon at night isn’t counted as a bear. Saving relabels your stored photos and recounts their visits; the server keeps running. Not sure? Leave it checked.</p>'
    + (d.classified ? "" : '<p class="note">The embedder isn’t installed yet, so animals aren’t told apart: this applies once it is.</p>')
    + '<form id="spform" data-unsaved>' + window.chfSpecies.html(d)
    + '<div class="row"><button class="btn primary" type="submit" id="spsave">Save</button>'
    + '<span class="msg" id="spmsg"></span></div></form><p class="note" id="sprelabel">' + esc(relabelText(d)) + "</p>";
  clearTimeout(spTimer); if (d.reclassify_pending) spTimer = setTimeout(speciesAgain, 3000);
  $("spform").onsubmit = async e => { e.preventDefault(); const msg = $("spmsg"), off = window.chfSpecies.off(box);
    if (JSON.stringify(off) === JSON.stringify(window.chfSpecies.offNow(d))) { msg.className = "msg"; msg.textContent = "Nothing changed"; return; }
    msg.textContent = "";
    try { await api("web/api/admin/settings", {method: "PUT", body: {species_off: off}, btn: $("spsave"), ok: "Animals saved: relabeling your photos"}); await loadSpecies(); }
    catch (err) { oops(err); } };
}

// ------------------------------------------------------------------ admin: photo source
// Service first: "Choose your storage" asks where the photos are: Google Drive, OneDrive (read-only sign-ins) and
// this computer as big tiles, every other way in (your own server or NAS, Nextcloud or ownCloud, bucket storage
// with a read-only key, a Nextcloud or ownCloud share link) folded under "More choices for tech folks"; the server sets the connection up, and nothing here names the storage engine or its internal connection
// names. Only services where the user can give limited, cancelable access are offered; a connection of any other
// kind (made before, or by hand) shows why it's no longer used (r.problem) and a button to remove or reconnect it.
let SRC = null, PICK = null;
const linkify = s => esc(s).replace(/https:\/\/[^\s<>"')]+[^\s<>"').,]/g, u => '<a href="' + u + '" target="_blank" rel="noopener noreferrer">' + u + "</a>");
const hint = h => !h ? "" : h.length > 90 ? '<details class="hint"><summary>What’s this?</summary><span class="note">' + linkify(h) + "</span></details>" : '<br><span class="note">' + linkify(h) + "</span>";
const dateOnly = s => { if (!s) return ""; const d = new Date(s); return isNaN(d) ? s : d.toLocaleDateString(undefined, {year: "numeric", month: "short", day: "numeric"}); };
function linkBanner(L) {
  if (!L) return "";
  return '<div class="banner bad" id="linkreminder"><b>Public share link.</b> ' + esc(L.reminder)
    + (L.ok ? ' <span class="note">You accepted the warning on ' + esc(dateOnly(L.accepted_at)) + ".</span>"
      : ' <b>Paused:</b> the warning changed (or was never accepted), so no photos are read until you accept it again. <button class="btn" type="button" data-reaccept="' + esc(L.name) + '">Read and accept</button>')
    + "</div>";
}
const WHY_ONLY = "https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/sources.md#why-only-these";
const problemBanner = p => !p ? "" : '<div class="banner bad" id="srcproblem"><b>' + (p.action === "reconnect" ? "Needs reconnecting (read-only)." : "No longer supported.") + "</b> " + esc(p.message)
  + ' <a href="' + WHY_ONLY + '" target="_blank" rel="noopener noreferrer">Why?</a></div>';
let FOLDERS = null;     // the Folders & cameras card (folders.js)
// after an upload: the report and the Folders & cameras list show the new photos and folder
const afterUpload = () => { afterSave({parts: ["server"]}); if (FOLDERS && FOLDERS.refresh && $("fccard") && $("fccard").isConnected) FOLDERS.refresh(); };
const storageWords = st => st.where + (st.detail ? " · " + st.detail : "");
async function loadSources() {
  try { SRC = await api("web/api/admin/sources"); } catch (err) { TOAST.loadFailed($("srccard"), err, loadSources); return; }
  const many = (SRC.storages || []).filter(x => x.enabled).length > 1, def = (SRC.storages || []).find(x => x.default);
  let h = (many ? '<dl class="kv"><dt>Now reading</dt><dd>' + (SRC.storages.filter(x => x.enabled).length) + " storages at once: see <b>Folders &amp; cameras</b> below</dd>"
      + "<dt>Default storage</dt><dd>" + esc(def ? storageWords(def) : SRC.current_text) + ' <span class="note">(SD-card imports, the SFTP inbox and uploads go here)</span></dd></dl>'
    : '<dl class="kv"><dt>Now reading</dt><dd>' + esc(SRC.current_text) + "</dd></dl>") + problemBanner(SRC.source_problem) + linkBanner(SRC.share_link)
    + '<p class="note">The server only lists and reads photos, unless you use <b>Upload photos</b> (below), SD-card import or the SFTP inbox: then it adds new photos to your storage, after you accept a warning. It never changes or deletes anything in your storage.</p>'
    + '<p class="note upremind" id="srcremind" hidden></p>';
  if (SRC.error) h += '<p class="err">' + esc(SRC.error) + "</p>";
  const rem = SRC.remotes;
  if (rem.length) h += "<h4>Your connections</h4><table class=\"form conns\">" + rem.map(r => "<tr><td><b>" + esc(r.label || r.type) + "</b>" + remoteText(r) + clientText(r)
    + (r.current ? ' <span class="chip">in use' + (r.folder ? ": " + esc(r.folder) : "") + "</span>" : "")
    + (r.connected ? "" : ' <span class="err">sign-in not finished</span>')
    + (r.problem ? '<br><span class="err">' + (r.current && SRC.source_problem ? "Not used: see the notice above." : esc(r.problem.message)) + "</span>" : "")
    + (r.share_link ? '<br><span class="note">' + (r.accepted_ok ? "Public link: you accepted the warning on " + esc(dateOnly(r.accepted_at)) + "." : '<span class="err">Public link: its warning needs accepting again.</span> <button class="btn" type="button" data-reaccept="' + esc(r.name) + '">Read and accept</button>') + "</span>" : "")
    + '</td><td class="acts' + (r.problem ? ' stack">' : '">') + (r.problem ? (r.problem.action === "reconnect" ? '<button class="btn primary" type="button" data-reconnect="' + esc(r.name) + '" data-provider="' + esc(r.problem.provider) + '" data-label="' + esc(r.label || r.type) + '">Reconnect read-only</button> ' : "")
      + '<button class="btn danger" type="button" data-delremote="' + esc(r.name) + '" data-label="' + esc(r.label || r.type) + '">Remove its saved sign-in</button>'
      : '<button class="btn" type="button" data-pick="' + esc(r.name) + '">Choose folder</button> '
        + (r.edit ? '<button class="btn" type="button" data-change="' + esc(r.name) + '">Change</button> ' : "") + '<button class="btn danger" type="button" data-delremote="' + esc(r.name) + '" data-label="' + esc(r.label || r.type) + '">Remove</button>') + "</td></tr>").join("") + "</table>";
  h += '<div class="row"><button class="btn primary" type="button" id="srcadd">' + (rem.length ? "Connect other storage" : "Choose your storage") + "</button></div>"
    + '<div id="srcwizard"></div>';
  $("srccard").innerHTML = h;
  // Sync photos with storage: its own card in Advanced (most people never need it)
  if ($("synccard")) $("synccard").innerHTML = checkSection(many ? SRC.storages.filter(x => x.enabled) : null);
  // the short reminder next to the picker whenever the photo source is one the server could write to (uploads.py)
  api("api/v1/admin/uploads").then(u => { const r = $("srcremind"); if (r && u.target.ok) { r.textContent = u.reminder; r.hidden = false; } }).catch(() => {});
  const root = $("srccard");
  root.querySelectorAll("[data-pick]").forEach(b => b.onclick = () => pickFolder(b.dataset.pick, ""));
  root.querySelectorAll("[data-reaccept]").forEach(b => b.onclick = () => reacceptWizard(b.dataset.reaccept));
  root.querySelectorAll("[data-change]").forEach(b => b.onclick = () => changeWizard(b.dataset.change, b));
  const drop = async (name, btn, ok) => { await api("web/api/admin/sources/remotes/" + encodeURIComponent(name), {method: "DELETE", btn, ok}); loadServer(); };
  root.querySelectorAll("[data-delremote]").forEach(b => b.onclick = async () => { if (!confirm("Remove the connection to " + b.dataset.label + " from this server? Its password or sign-in is deleted too. Photos already on this server stay.")) return;
    try { await drop(b.dataset.delremote, b, "Connection removed"); await loadSources(); } catch (err) { oops(err); } });
  root.querySelectorAll("[data-reconnect]").forEach(b => b.onclick = async () => { if (!confirm("Remove the old " + b.dataset.label + " sign-in and connect again, read-only? Photos already on this server stay.")) return;
    try { await drop(b.dataset.reconnect, b, "Old sign-in removed: sign in again below"); await loadSources(); oauthWizard(b.dataset.provider); } catch (err) { oops(err); } });
  $("srcadd").onclick = chooser;
  bindCheck();
  if (SRC.pending && SRC.pending.kind === "oauth") oauthWizard(SRC.pending.provider, true);
  else if (!rem.length && !SRC.share_link && !sourceWorks(SRC)) chooser();
}
// a photo source that's read without trouble and has photos: the chooser stays closed ("Choose your storage" opens it)
const sourceWorks = src => !src.source_problem && (src.storages || []).some(x => x.enabled && x.state !== "down" && x.photos > 0);
// the storage picker: the three places most hunters keep photos as big tiles, everything else folded under
// "More choices for tech folks" (it stays open once opened, so Back from a form lands where you were)
let MORE_OPEN = false;
const SIGNIN_BLURB = {drive: "Sign in with Google. Read-only.", onedrive: "Sign in with Microsoft. Read-only."};
function chooser() {
  const w = $("srcwizard"), all = SRC.choices || [], groups = SRC.groups || [];
  const tile = c => '<button type="button" class="tile" ' + (c.kind === "oauth" ? "data-oauth" : c.kind === "here" ? "data-here" : "data-prov") + '="' + esc(c.key) + '"><b>' + esc(c.label) + "</b>" + (c.blurb ? "<span>" + esc(c.blurb) + "</span>" : "") + "</button>";
  const oauth = all.filter(c => c.kind === "oauth"), big = c => '<button type="button" class="tile big" data-oauth="' + esc(c.key) + '"><b>' + esc(c.label) + "</b><span>" + esc(SIGNIN_BLURB[c.key] || c.blurb || "") + "</span></button>";
  // the sign-ins and "this computer" (a plugged-in drive, the SD-card import) are the big tiles; the rest is "more"
  const more = all.filter(c => c.kind !== "oauth" && !(c.kind === "here" && (c.key === "drive" || c.key === "sdcard")));
  w.innerHTML = '<div class="card" id="chooser"><h4>Where are your trail-camera photos?</h4>'
    + '<div class="tiles bigtiles">' + oauth.map(big).join("")
    + '<button type="button" class="tile big" data-here-step="1"><b>On this computer</b><span>A USB drive or a folder here.</span></button></div>'
    + '<details class="chmore" id="chmore"' + (MORE_OPEN ? " open" : "") + "><summary>More choices for tech folks (NAS, Nextcloud, SFTP, S3…)</summary>"
    + '<div class="tiles"><button type="button" class="tile" data-link="1"><b>Paste a share link</b><span>A Nextcloud or ownCloud link to a shared folder.</span></button></div>'
    + groups.map(g => { const items = more.filter(c => c.group === g); if (!items.length) return "";
      return '<div class="grp"><h5>' + esc(g) + '</h5><div class="tiles">' + items.map(tile).join("") + "</div></div>"; }).join("")
    + '<p class="note">Not in the list? This server only connects where you can give limited, cancelable access (a read-only login, key or sign-in you can cancel), or to your own hardware. <a href="' + WHY_ONLY + '" target="_blank" rel="noopener noreferrer">Why only these?</a></p></details>'
    + '<p class="note">The server sets up the connection and only reads, unless you upload photos to it (you’re asked first).</p>'
    + '<div class="row"><button class="btn" type="button" id="chclose">Close</button></div></div>';
  $("chmore").ontoggle = e => { MORE_OPEN = e.target.open; };
  bindTiles(w);
  w.querySelector("[data-here-step]").onclick = hereStep;
  w.querySelector("[data-link]").onclick = linkWizard;
  $("chclose").onclick = () => { w.innerHTML = ""; };
}
// "On this computer": a drive plugged into this server, the photo folder already on it, or the SD-card import
function hereStep() {
  const w = $("srcwizard"), all = SRC.choices || [];
  const pick = k => all.find(c => c.kind === "here" && c.key === k);
  const items = [pick("drive") && {attr: 'data-here="drive"', b: "A USB drive or hard disk", s: "Plugged into this computer. It keeps the photos."},
    SRC.local_base && {attr: 'data-pick="local"', b: "A folder on this computer", s: "Photos already copied here (" + SRC.local_base + ")."},
    pick("sdcard") && {attr: 'data-here="sdcard"', b: "SD cards from the cameras", s: "Put a card into this computer and it copies the photos."}].filter(Boolean);
  w.innerHTML = '<div class="card" id="chhere"><h4>On this computer</h4><p class="note">Which one?</p>'
    + '<div class="tiles bigtiles">' + items.map(x => '<button type="button" class="tile big" ' + x.attr + "><b>" + esc(x.b) + "</b><span>" + esc(x.s) + "</span></button>").join("") + "</div>"
    + '<div class="row">' + backBtn("hrback") + '<button class="btn" type="button" id="hrclose">Close</button></div></div>';
  wireBack("hrback");
  bindTiles(w);
  $("hrclose").onclick = () => { w.innerHTML = ""; };
}
function bindTiles(w) {
  w.querySelectorAll("[data-oauth]").forEach(b => b.onclick = () => oauthWizard(b.dataset.oauth));
  w.querySelectorAll("[data-prov]").forEach(b => b.onclick = () => providerWizard(b.dataset.prov));
  w.querySelectorAll("[data-pick]").forEach(b => b.onclick = () => pickFolder(b.dataset.pick, ""));
  // on this server: open its own Settings card (Storage, SFTP inbox, SD-card import)
  w.querySelectorAll("[data-here]").forEach(b => b.onclick = () => { w.innerHTML = "";
    revealSetting($({drive: "stcard", sftp: "sfcard", sdcard: "sdcard"}[b.dataset.here]), true); });
}
const backBtn = id => '<button class="btn" type="button" id="' + id + '">Back</button>';
function wireBack(id) { const b = $(id); if (b) b.onclick = chooser; }
function ownClientHelp(provider) {
  if (provider === "drive") return '<details class="advgoogle"><summary>Advanced: your own Google sign-in app</summary><p class="note">The standard shared Google sign-in app is being retired during 2026. For a connection that keeps working, make your own (free): in Google Cloud, turn on the Google Drive API and make an OAuth client of type <b>Desktop app</b> (steps in the photo sources guide, or this <a href="https://rclone.org/drive/#making-your-own-client-id" target="_blank" rel="noopener noreferrer">step-by-step guide</a>), then paste its client ID and secret here. Leave both empty to use the shared app while it still works.</p>';
  return '<details><summary>Optional: your own app’s ID</summary>';
}
function remoteText(r) {
  if (!("detail" in r)) return "";
  return (r.detail ? ' <span class="note">· ' + esc(r.detail.length > 60 ? r.detail.slice(0, 58) + "…" : r.detail) + "</span>" : "")
    + (r.secret_set ? ' <span class="note">· password saved ••••••••</span>' : "");
}
function clientText(r) {
  if (!("client_id" in r)) return "";
  if (!r.client_id) return ' <span class="note">· standard shared app' + (r.type === "drive" ? ' (stops working during 2026: connect again with your own)' : "") + "</span>";
  return ' <span class="note">· own app <code>' + esc(r.client_id.length > 24 ? r.client_id.slice(0, 16) + "…" : r.client_id) + "</code>"
    + (r.client_secret_set ? ", secret ••••••••" : "") + "</span>";
}
// the browser sign-in panel for the read-only Google Drive and OneDrive sign-ins
const SIGNIN_STEPS = '<ol class="note"><li>Open the sign-in page, sign in and choose Allow.</li><li>Your browser then goes to a <code>localhost:53682</code> address that won’t load. That’s expected.</li><li>Copy that whole address from the address bar and paste it here.</li></ol>';
function oauthWizard(provider, resume, replace) {
  const w = $("srcwizard"), label = SRC.oauth[provider], short = label.replace(/ \(.*/, "");
  w.innerHTML = '<div class="card"><h4>' + (replace ? "Sign in again: " : "") + esc(label) + "</h4>"
    + (replace ? '<p class="note">For a new account, a password change or your own app: sign in again. The connection keeps its place as your photo source; the old sign-in is replaced once the new one works.</p>' : "")
    + (resume ? '<p class="note">A sign-in is waiting. Paste the address below, or cancel and start again.</p>' :
      '<form id="oastart"><p class="note">You sign in on ' + esc(short) + "’s own page: your password never reaches this server. The server asks only for read-only access: it can’t change or delete anything.</p>"
      + '<p class="note" id="oarevoke">' + esc((SRC.revoke || {})[provider] || "") + "</p>"
      + ownClientHelp(provider)
      + '<div class="row"><label>Client ID <input type="text" name="client_id" autocomplete="off" spellcheck="false" ' + (provider === "drive" ? 'placeholder="….apps.googleusercontent.com" style="width:min(340px,100%)"' : 'placeholder="optional"') + '></label>'
      + '<label>Client secret <input type="password" name="client_secret" autocomplete="new-password" placeholder="' + (provider === "drive" ? "" : "optional") + '"></label></div></details>'
      + '<div class="row"><button class="btn primary" type="submit">Sign in with ' + esc(short) + "</button></div></form>")
    + '<div id="oastep2"' + (resume ? "" : " hidden") + ">" + SIGNIN_STEPS
    + '<p id="oalink"></p><form id="oafinish" class="row"><input type="text" name="url" placeholder="http://localhost:53682/?state=…&code=…" style="flex:1 1 240px;min-width:0" required><button class="btn primary" type="submit">Finish</button></form></div>'
    + '<div class="row">' + (resume || replace ? "" : backBtn("oaback")) + '<button class="btn" type="button" id="oacancel">Cancel</button><span class="msg"></span></div></div>';
  wireBack("oaback");
  const msg = w.querySelector(".msg");
  const st = $("oastart");
  if (st) st.onsubmit = async e => { e.preventDefault(); msg.className = "msg"; msg.textContent = "Starting…";
    try { const r = await api("web/api/admin/sources/oauth/start", {method: "POST", body: {provider, client_id: st.client_id.value, client_secret: st.client_secret.value, replace: replace || ""}, btn: sub(e), ok: null});
      st.client_secret.value = ""; st.hidden = true; $("oastep2").hidden = false; msg.textContent = "";
      $("oalink").innerHTML = '<a class="btn primary" href="' + esc(r.auth_url) + '" target="_blank" rel="noopener noreferrer">Open the ' + esc(short) + " sign-in page</a>"; }
    catch (err) { msg.textContent = ""; } };
  $("oafinish").onsubmit = async e => { e.preventDefault(); msg.className = "msg"; msg.textContent = "Finishing…";
    try { const r = await api("web/api/admin/sources/oauth/finish", {method: "POST", body: {url: e.target.url.value}, btn: sub(e), ok: x => x.changed ? "Signed in again: the connection uses the new sign-in" : "Signed in: now choose your photo folder"});
      await loadSources(); if (r.changed) loadServer(); else pickFolder(r.name, ""); }
    catch (err) { msg.textContent = ""; oops(err); } };
  $("oacancel").onclick = async () => { try { await api("web/api/admin/sources/oauth/cancel", {method: "POST", body: {}, btn: $("oacancel"), ok: "Sign-in canceled"}); await loadSources(); } catch (err) { oops(err); } };
}
// the one-line least-privilege tip under a form, with a "How?" link to the guide
const LIMITED_GUIDE = "https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/sources.md#use-a-limited-login-recommended";
const readOnlyNote = k => '<p class="note">The server only lists and reads photos.</p>' + (k.tip ? '<p class="note tip">' + esc(k.tip)
  + ' <a href="' + LIMITED_GUIDE + '" target="_blank" rel="noopener noreferrer">How?</a></p>' : "");
function fieldRow(f) {
  const id = ' name="' + esc(f.name) + '"', ph = f.placeholder ? ' placeholder="' + esc(f.placeholder) + '"' : "";
  let input;
  if (f.kind === "select") input = "<select" + id + ">" + f.choices.map(([v, l]) => '<option value="' + esc(v) + '"' + (v === f.default ? " selected" : "") + ">" + esc(l) + "</option>").join("") + "</select>";
  else if (f.kind === "check") input = '<label><input type="checkbox"' + id + "> " + esc(f.label) + "</label>";
  else if (f.kind === "textarea") input = "<textarea" + id + ph + ' rows="4" spellcheck="false" autocomplete="off"></textarea>'
    + '<div class="row"><button class="btn" type="button" data-for="load-' + esc(f.name) + '">Load from a file…</button>'
    + '<input type="file" id="load-' + esc(f.name) + '" data-loadinto="' + esc(f.name) + '" hidden tabindex="-1"></div>';
  else input = '<input type="' + (f.secret ? "password" : f.kind === "number" ? "number" : "text") + '"' + id + ph + (f.default ? ' value="' + esc(f.default) + '"' : "")
    + (f.secret ? ' autocomplete="new-password"' : ' autocomplete="off" spellcheck="false"') + (f.kind === "number" ? ' class="num" min="1" max="65535"' : "") + ">";
  return "<tr><td>" + (f.kind === "check" ? "" : esc(f.label) + (f.required ? " *" : "")) + "</td><td>" + input + hint(f.help) + "</td></tr>";
}
// edit: a saved connection to change (GET web/api/admin/sources/remotes/{name}): its values, and which secrets are saved
function providerWizard(provider, edit) {
  const k = SRC.providers[provider], w = $("srcwizard"), go = edit ? "Test and save" : "Test connection";
  w.innerHTML = '<div class="card"><h4>' + (edit ? "Change: " : "") + esc(k.label) + '</h4><p class="note">' + (edit ? "Change what’s different, such as a new password. Secrets stay saved unless you type a new one. The server tests the connection before it keeps anything; if the test fails, the saved settings stay. The connection keeps its place as your photo source." : esc(k.note) + ' Step-by-step help: the photo sources guide, “' + esc(k.label.replace(/ \(.*/, "")) + '”.') + "</p>"
    + '<form id="kform" autocomplete="off"><table class="form">'
    + k.fields.map(fieldRow).join("") + "</table>"
    + (k.plain ? '<div id="plainbox" hidden><p class="banner bad" id="plaintext"></p><label><input type="checkbox" name="plain_ok"> Send it unencrypted</label></div>' : "")
    + (k.hostkey ? '<div id="hkbox" hidden></div>' : "")
    + readOnlyNote(k)
    + '<div class="row"><button class="btn primary" type="submit" id="ksubmit">' + go + "</button>" + (edit ? "" : backBtn("kback")) + '<button class="btn" type="button" id="kcancel">Cancel</button><span class="msg"></span></div></form></div>';
  wireBack("kback");
  const f = $("kform"), msg = f.querySelector(".msg");
  if (edit) k.fields.forEach(x => {                 // the saved values; secrets only say they're saved
    const el = f.elements[x.name];
    if (!x.secret) { if (x.kind === "check") el.checked = !!edit.values[x.name]; else el.value = edit.values[x.name] == null ? "" : edit.values[x.name]; return; }
    if (!edit.saved.includes(x.name)) return;
    el.placeholder = "saved: leave blank to keep it";
    el.closest("td").insertAdjacentHTML("beforeend", '<div><label class="note"><input type="checkbox" name="clear-' + esc(x.name) + '"> Remove the saved one</label></div>');
  });
  // SFTP: a changed server or port is another server: its key is confirmed again, as the first time
  const sameServer = () => edit && f.elements.host.value.trim() === String(edit.values.host || "") && (f.elements.port.value || "22") === String(edit.values.port || "22");
  let fp = null;                                    // SFTP: the fingerprint the user confirmed
  $("kcancel").onclick = () => { w.innerHTML = ""; };
  f.querySelectorAll("button[data-for]").forEach(b => b.onclick = () => f.querySelector("#" + b.dataset.for).click());
  f.querySelectorAll("[data-loadinto]").forEach(inp => inp.onchange = () => { const file = inp.files[0]; if (!file) return;
    if (file.size > 16384) { msg.className = "msg err"; msg.textContent = "That file is too big for a key"; return; }
    const rd = new FileReader(); rd.onload = () => { f.elements[inp.dataset.loadinto].value = rd.result; inp.value = ""; }; rd.readAsText(file); });
  // plain http://: show the warning, scaled to the address, and ask for the checkbox
  const plainHost = () => {
    const v = ((f.elements.url || f.elements.endpoint || {}).value || "").trim();
    if (!/^http:\/\//i.test(v)) return null;
    try { return new URL(v).hostname; } catch (e) { return ""; }
  };
  const checkPlain = async () => { if (!k.plain) return; const h = plainHost(), box = $("plainbox");
    if (h === null) { box.hidden = true; f.elements.plain_ok.checked = false; return; }
    const r = await api("web/api/admin/sources/plain-warning?kind=" + k.plain + "&host=" + encodeURIComponent(h));
    $("plaintext").textContent = r.warning; box.hidden = false; };
  if (k.plain) ["url", "endpoint"].forEach(n => { if (f.elements[n]) f.elements[n].addEventListener("change", checkPlain); });
  if (k.hostkey) ["host", "port"].forEach(n => f.elements[n].addEventListener("input", () => { fp = null; $("hkbox").hidden = true; $("ksubmit").textContent = go; }));
  if (edit) checkPlain();
  const values = () => { const out = {}; k.fields.forEach(x => { const el = f.elements[x.name]; out[x.name] = x.kind === "check" ? el.checked : el.value; });
    if (k.plain) out.plain_ok = f.elements.plain_ok.checked; return out; };
  f.onsubmit = async e => { e.preventDefault(); msg.className = "msg"; msg.textContent = "";
    if (k.hostkey && !fp && !sameServer()) {        // first step for SFTP: show the server's key and ask
      msg.textContent = "Asking the server for its key…";
      try { const r = await api("web/api/admin/sources/sftp/hostkey", {method: "POST", body: {host: f.elements.host.value, port: f.elements.port.value || "22"}, btn: $("ksubmit"), ok: null});
        const box = $("hkbox"); box.hidden = false; msg.textContent = "";
        box.innerHTML = '<div class="banner"><p>The server at <b>' + esc(r.host) + ":" + r.port + "</b> identifies itself with this " + esc(r.key_type) + ' key:</p><p><code>' + esc(r.fingerprint) + "</code></p>"
          + '<p class="note">Check it’s really your server: compare this with the fingerprint your server or NAS shows in its SSH settings. If it matches, this server will trust that key from now on and refuse a different one, so nobody else can pretend to be your server. If it doesn’t match, stop here.</p>'
          + '<details><summary>Other ways to find it</summary><p class="note">On the server itself: <code>ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub</code>. Your own computer also showed it the first time you used ssh to that server.</p></details>'
          + '<label><input type="checkbox" id="hkok"> It matches: trust this server</label></div>';
        $("hkok").onchange = () => { fp = $("hkok").checked ? r.fingerprint : null; $("ksubmit").textContent = fp ? "Trust and " + go.toLowerCase() : go; };
        $("ksubmit").textContent = go; fp = null; msg.textContent = "Check the “It matches” box to go on.";
      } catch (err) { msg.textContent = ""; }
      return;
    }
    const fields = values(); if (fp) fields.host_key_fingerprint = fp;
    msg.textContent = "Connecting…";
    if (edit) {
      const clear = k.fields.filter(x => x.secret && f.elements["clear-" + x.name] && f.elements["clear-" + x.name].checked).map(x => x.name);
      try { await api("web/api/admin/sources/remotes/" + encodeURIComponent(edit.name), {method: "PUT", body: {provider, fields, clear}, btn: $("ksubmit"), ok: "Saved: the connection works with the new settings", timeout: 300e3});
        k.fields.forEach(x => { if (x.secret) f.elements[x.name].value = ""; }); w.innerHTML = ""; await loadSources(); loadServer(); }
      catch (err) { msg.textContent = ""; k.fields.forEach(x => { if (x.secret) f.elements[x.name].value = ""; }); await checkPlain(); }
      return;
    }
    try { const r = await api("web/api/admin/sources/remotes", {method: "POST", body: {provider, fields}, btn: $("ksubmit"), ok: "Connection works: now choose your photo folder", timeout: 300e3});
      k.fields.forEach(x => { if (x.secret) f.elements[x.name].value = ""; });
      await loadSources(); pickFolder(r.name, r.start); }
    catch (err) { msg.textContent = ""; oops(err); await checkPlain(); } };
}
// "Paste a share link": Nextcloud and ownCloud only. Detect the kind of link, warn, require the checkbox, connect
// read-only without signing in; any other link says plainly why it isn't supported and what to use instead
function disclaimerBox(d) {
  return '<div class="banner bad disclaimer"><h5>' + esc(d.title) + "</h5><ul>" + d.points.map(p => "<li>" + esc(p) + "</li>").join("") + "</ul>"
    + '<label class="accept"><input type="checkbox" name="accept" required> ' + esc(d.accept) + "</label></div>";
}
function linkWizard() {
  const w = $("srcwizard");
  w.innerHTML = '<div class="card" id="linkcard"><h4>Paste a share link</h4><p class="note">Got a Nextcloud or ownCloud link to a shared folder of your trail-camera photos? Paste it here and the server checks what kind of link it is. Nothing is read until you confirm below.</p>'
    + '<form id="lcheck" class="row" autocomplete="off"><input type="url" name="url" placeholder="https://cloud.example.com/s/AbCdEf123" style="flex:1 1 260px;min-width:0" required spellcheck="false"><button class="btn primary" type="submit">Check link</button></form>'
    + '<div id="lresult"></div><div class="row">' + backBtn("lback") + '<span class="msg"></span></div></div>';
  wireBack("lback");
  const msg = w.querySelector(".msg");
  $("lcheck").onsubmit = async e => { e.preventDefault(); msg.className = "msg"; msg.textContent = "Checking…";
    const url = e.target.url.value, out = $("lresult");
    let c; try { c = await api("web/api/admin/sources/sharelink/check", {method: "POST", body: {url}, btn: sub(e), ok: null}); msg.textContent = ""; }
    catch (err) { msg.textContent = ""; return; }
    if (!c.ok) {
      const o = c.offer, target = o ? (o.kind === "oauth" ? 'data-oauth="' : 'data-prov="') + esc(o.key) + '"' : "";
      const go = !o ? "" : o.kind === "oauth" ? "Sign in to " + esc(c.service) + " instead (read-only)" : o.key === "smb" ? "Connect to the NAS instead" : "Connect the bucket with a read-only key";
      out.innerHTML = '<div class="banner" id="lneeds"><p><b>' + esc(o && o.kind === "oauth" ? c.service + ": sign in instead" : c.service ? c.service + ": not supported" : "This link isn’t supported") + "</b></p><p>" + esc(c.message) + "</p>"
        + '<div class="row">' + (o ? '<button class="btn primary" type="button" ' + target + ">" + go + "</button>" : "")
        + '<button class="btn" type="button" id="lchoose">See what’s supported</button></div></div>';
      out.querySelectorAll("[data-oauth]").forEach(b => b.onclick = () => oauthWizard(b.dataset.oauth));
      out.querySelectorAll("[data-prov]").forEach(b => b.onclick = () => providerWizard(b.dataset.prov));
      $("lchoose").onclick = chooser; return;
    }
    const d = SRC.disclaimer;
    out.innerHTML = '<form id="ladd" autocomplete="off"><p><b>' + esc(c.label) + "</b> on <b>" + esc(c.host) + "</b>. The server can read it without signing in.</p>"
      + (c.password ? '<table class="form"><tr><td>Link password (if the link has one)</td><td><input type="password" name="password" autocomplete="new-password" placeholder="leave empty if there’s none"><br><span class="note">Kept on this server only, never shown again.</span></td></tr></table>' : "")
      + (c.plain ? '<div class="banner bad" id="lplain"></div><label><input type="checkbox" name="plain_ok"> Send it unencrypted</label>' : "")
      + disclaimerBox(d)
      + '<div class="row"><button class="btn primary" type="submit" id="lgo" disabled>Connect</button><span class="msg"></span></div></form>';
    const f = $("ladd"), m2 = f.querySelector(".msg");
    if (c.plain) api("web/api/admin/sources/plain-warning?kind=http&host=" + encodeURIComponent(c.host)).then(r => { $("lplain").textContent = r.warning; });
    f.elements.accept.onchange = () => { $("lgo").disabled = !f.elements.accept.checked; };
    f.onsubmit = async ev => { ev.preventDefault(); if (!f.elements.accept.checked) return; m2.className = "msg"; m2.textContent = "Connecting…";
      try { const r = await api("web/api/admin/sources/sharelink", {method: "POST", body: {url, password: f.elements.password ? f.elements.password.value : "",
          accept: true, disclaimer_version: d.version, plain_ok: !!(f.elements.plain_ok && f.elements.plain_ok.checked)}, btn: $("lgo"), ok: "Connected: now choose your photo folder", timeout: 300e3});
        if (f.elements.password) f.elements.password.value = ""; $("lcheck").elements.url.value = ""; await loadSources(); pickFolder(r.name, r.start); }
      catch (err) { m2.textContent = ""; oops(err); } };
  };
}
// Change on a connection: the same form it was made with (passwords and keys), the share link's own screen, or a
// new sign-in that replaces the old one; the connection keeps its name, so the photo source and photos stay
async function changeWizard(name, btn) {
  const r = (SRC.remotes || []).find(x => x.name === name);
  if (!r) return;
  if (r.edit === "oauth") return oauthWizard(r.provider, false, name);
  if (r.edit === "link") return linkChangeWizard(name, r.has_password);
  try { const form = await api("web/api/admin/sources/remotes/" + encodeURIComponent(name), {btn, ok: null}); providerWizard(form.provider, form); }
  catch (err) { oops(err); }
}
function linkChangeWizard(name, has) {
  const w = $("srcwizard"), d = SRC.disclaimer;
  w.innerHTML = '<div class="card"><h4>Change the share link</h4><p class="note">Paste a new link if the share was made again, or type its password if that changed. The server tests it before keeping it; if the test fails, the saved link stays. The connection keeps its place as your photo source.</p>'
    + '<form id="lchg" autocomplete="off"><table class="form"><tr><td>New link</td><td><input type="url" name="url" spellcheck="false" placeholder="saved: leave blank to keep it"></td></tr>'
    + '<tr><td>Link password (if the link has one)</td><td><input type="password" name="password" autocomplete="new-password" placeholder="' + (has ? "saved: leave blank to keep" : "none saved") + '"></td></tr></table>'
    + '<div id="lchgnew" hidden><label><input type="checkbox" name="plain_ok"> Send it unencrypted (only if the new link starts with http://)</label>' + disclaimerBox(d) + "</div>"
    + '<div class="row"><button class="btn primary" type="submit" id="lchgo">Test and save</button><button class="btn" type="button" id="lchgc">Cancel</button><span class="msg"></span></div></form></div>';
  const f = $("lchg"), m = f.querySelector(".msg"), newLink = () => !!f.elements.url.value.trim();
  f.elements.accept.required = false;               // asked only for a new link (gate), not for a password alone
  const gate = () => { $("lchgnew").hidden = !newLink(); $("lchgo").disabled = newLink() && !f.elements.accept.checked; };
  f.elements.url.oninput = gate; f.elements.accept.onchange = gate;
  $("lchgc").onclick = () => { w.innerHTML = ""; };
  f.onsubmit = async e => { e.preventDefault(); m.className = "msg"; m.textContent = "Checking…";
    try { const r = await api("web/api/admin/sources/sharelink/change", {method: "POST", btn: $("lchgo"), timeout: 300e3,
        body: {name, url: f.elements.url.value, password: f.elements.password.value, plain_ok: f.elements.plain_ok.checked, accept: f.elements.accept.checked, disclaimer_version: d.version},
        ok: x => x.link_changed ? "New link saved: check the photo folder below" : x.changed ? "Link password saved" : "Nothing changed: the saved link and password were kept"});
      f.elements.password.value = ""; f.elements.url.value = ""; m.textContent = "";
      if (r.link_changed) { await loadSources(); loadServer(); pickFolder(name, r.start || ""); } else w.innerHTML = ""; }
    catch (err) { f.elements.password.value = ""; m.textContent = ""; } };
  gate();
}
function reacceptWizard(name) {
  const w = $("srcwizard"), d = SRC.disclaimer;
  w.innerHTML = '<div class="card"><h4>Public share link</h4><form id="racc">' + disclaimerBox(d)
    + '<div class="row"><button class="btn primary" type="submit" id="rgo" disabled>Accept</button><button class="btn" type="button" id="rcl">Cancel</button><span class="msg"></span></div></form></div>';
  const f = $("racc");
  f.elements.accept.onchange = () => { $("rgo").disabled = !f.elements.accept.checked; };
  $("rcl").onclick = () => { w.innerHTML = ""; };
  f.onsubmit = async e => { e.preventDefault(); try { await api("web/api/admin/sources/sharelink/accept", {method: "POST", body: {name, accept: true, disclaimer_version: d.version}, btn: $("rgo"), ok: "Warning accepted: the share link is back on"}); w.innerHTML = ""; await loadSources(); loadServer(); }
    catch (err) { oops(err); } };
}
const remoteLabel = name => { const r = (SRC.remotes || []).find(x => x.name === name); return r ? (r.label || r.type) + (r.detail ? " · " + r.detail : "") : "your storage"; };
// The folder picker: open folders to move down (each row says Open ›), Up or the path to move back, and one button
// that names the folder it will use. Using it first shows how the photos would be read as cameras, a "did you mean
// the folder inside?" warning for a wrapper folder, and what happens to photos already processed when the folder
// changes (re-mapped in place when it's one level up or down: reroot.py)
const ORGANIZE_HINT = "One folder per camera, named after it (like “Creek stand”, “North ridge”), with its photos or date folders inside. Choose the folder that holds the camera folders.";
const camText = (c, cut) => "<b>" + esc(c.name) + "</b> (" + (c.date_folders ? c.date_folders + " date folder" + (c.date_folders > 1 ? "s" : "") + ", " : "")
  + c.photos.toLocaleString() + (cut ? "+" : "") + " photo" + (c.photos === 1 ? "" : "s") + ")";
const short = n => n.length > 40 ? n.slice(0, 38) + "…" : n;      // a folder's name on a button
const camsLine = (list, cut) => list.map(c => camText(c, cut)).join(" · ");
// What switching does to the photos already processed, matched by path and size as the server queues photos
// (admin_web.change_of). From a partial listing (cut) the counts are "at least": unseen photos may be further on.
const nPhotos = (n, word) => n.toLocaleString() + " " + (word ? word + " " : "") + (n === 1 ? "photo" : "photos");
function changeText(c, remap) {
  const look = c.cut ? " (from a quick look at part of the folder)" : "", least = c.cut ? "At least " : "";
  const fresh = !c.new ? "" : remap ? " " + least + nPhotos(c.new) + " in it will be processed as new, unless you keep their results below."
    : " " + least + nPhotos(c.new, "new") + " will be processed.";
  if (!c.missing) return "<b>All " + nPhotos(c.processed, "processed") + (c.processed === 1 ? " is" : " are") + " found in this folder; nothing will be processed again" + look + ".</b>" + fresh;
  if (c.cut) return "<b>At least " + c.found.toLocaleString() + " of the " + nPhotos(c.processed, "processed") + " are found in this folder" + look + ".</b> The other " + c.missing.toLocaleString()
    + " weren’t in the part looked at: any that aren’t in this folder keep their results, but their photos won’t show." + fresh;
  return "<b>" + nPhotos(c.missing, "processed") + (c.missing === 1 ? " isn’t" : " aren’t") + " in this folder</b> (their results stay, but their photos won’t show)." + fresh;
}
async function pickFolder(remote, path, preview) {
  const w = $("srcwizard"); PICK = {remote, path};
  w.innerHTML = '<div class="card"><p class="spin">Listing…</p></div>';
  let b;
  try { b = await api("web/api/admin/sources/browse?remote=" + encodeURIComponent(remote) + "&path=" + encodeURIComponent(path)); }
  catch (err) { w.innerHTML = '<div class="card"><p class="err">' + esc(err.message) + '</p><button class="btn" type="button" id="pkclose">Close</button></div>'; $("pkclose").onclick = () => { w.innerHTML = ""; }; return; }
  const base = remote === "local" ? SRC.local_base : remoteLabel(remote), parts = b.path ? b.path.split("/") : [];
  const spec = remote === "local" ? "local:" + SRC.local_base + (b.path ? "/" + b.path : "") : "rclone:" + remote + ":" + b.path;
  const here = parts.length ? parts[parts.length - 1] : base, sub = d => (b.path ? b.path + "/" : "") + d;
  w.innerHTML = '<div class="card" id="picker"><h4>Choose your photo folder</h4><p class="note">Press Open › to look inside a folder. When you’re in the folder that holds one folder per camera, press Use.</p>'
    + '<div class="row crumbs">' + (parts.length ? '<button class="btn" type="button" id="pkup" data-go="' + esc(parts.slice(0, -1).join("/")) + '">‹ Up</button>' : "")
    + '<span>You’re in: <a href="#" data-go="">' + esc(base) + "</a>"
    + parts.map((p, i) => ' › <a href="#" data-go="' + esc(parts.slice(0, i + 1).join("/")) + '">' + esc(p) + "</a>").join("") + "</span></div>"
    + '<p class="note">' + b.jpgs.toLocaleString() + " photo" + (b.jpgs === 1 ? "" : "s") + " right in this folder · " + b.dirs.length + " folder" + (b.dirs.length === 1 ? "" : "s") + " inside" + (b.dirs.length ? ": open one to look inside it" : "") + "</p>"
    + (b.dirs.length ? '<div class="folders">' + b.dirs.map(d => '<button type="button" class="folderrow" data-go="' + esc(sub(d)) + '" aria-label="Open ' + esc(d) + '"><span>📁 ' + esc(d) + '</span><span class="open">Open ›</span></button>').join("") + "</div>" : "")
    + '<div class="row"><button class="btn primary" type="button" id="pktest">Use ‘' + esc(short(here)) + '’ (this folder)</button><button class="btn" type="button" id="pkclose">Close</button></div><div id="pkresult"></div></div>';
  w.querySelectorAll("[data-go]").forEach(a => a.onclick = e => { e.preventDefault(); pickFolder(remote, a.dataset.go); });
  $("pkclose").onclick = () => { w.innerHTML = ""; };
  $("pktest").onclick = async () => { const out = $("pkresult");
    out.innerHTML = '<p class="spin">Looking at the photos in ‘' + esc(here) + '’ (can take a minute on a big cloud folder)…</p>';
    let t; try { t = await api("web/api/admin/sources/test", {method: "POST", body: {source: spec}, btn: $("pktest"), ok: null, timeout: 300e3}); } catch (err) { out.innerHTML = ""; return; }
    if (!t.ok) { out.innerHTML = ""; TOAST.err(t.error || "Couldn’t read that folder", $("pktest")); return; }
    const cams = t.camera_list || [], c = t.change, rm = c && c.remap && c.remap.photos && !c.remap.clash && !c.remap.reason ? c.remap : null;
    let h = '<div class="pkpreview"><p id="pkcams">' + (cams.length ? (cams.length === 1 ? "Camera found: " : cams.length + " cameras found: ") + camsLine(cams, t.cut) : "No photos found in this folder or the folders inside it.") + "</p>"
      + '<p class="note">' + esc(ORGANIZE_HINT) + (cams.some(x => x.id === "main") ? " Loose photos and date folders at the top wait until you pick their camera in Folders & cameras." : "") + "</p>"
      + (t.cut ? '<p class="note">That’s from a quick look: there are more photos than it counted.</p>' : "");
    if (t.wrapper) h += '<div class="banner" id="pkwrap"><p><b>Did you mean the ‘' + esc(t.wrapper.folder) + '’ folder?</b> Everything here is inside it, so it would all be one camera called “' + esc(cams[0] ? cams[0].name : t.wrapper.folder)
      + "”. Photos inside it would be read as " + t.wrapper.cameras.length + " cameras: " + camsLine(t.wrapper.cameras, t.cut) + '.</p><div class="row"><button class="btn primary" type="button" id="pkinside">Use ‘' + esc(short(t.wrapper.folder)) + "’ instead</button></div></div>";
    if (spec === SRC.current) h += '<p class="note">This is the photo source already.</p>';
    else if (c && c.processed) {
      h += '<div class="banner' + (c.missing ? " bad" : "") + '" id="pkchange"><p>' + changeText(c, !!rm) + "</p>";
      if (rm) h += '<label><input type="radio" name="pkremap" value="1" checked> Keep their results: move ' + rm.photos.toLocaleString() + (rm.cut ? "+" : "") + " photos to their place in ‘" + esc(here) + "’ (nothing is processed again)</label><br>"
        + '<label><input type="radio" name="pkremap" value="0"> Process them again from this folder</label>';
      else if (c.remap && c.remap.clash) h += '<p class="note">They can’t be moved over: ' + c.remap.clash.toLocaleString() + " would land where other photos are.</p>";
      else if (c.remap && c.remap.reason) h += '<label class="off"><input type="radio" name="pkremap" value="1" disabled> Keep their results</label><br>'
        + '<label><input type="radio" name="pkremap" value="0" checked> Process them again from this folder</label><p class="note" id="pkmixed">' + esc(c.remap.reason) + "</p>";
      h += "</div>";
    }
    const isStorage = (SRC.storages || []).some(x => x.spec === spec);
    h += spec === SRC.current || isStorage ? "" : '<div class="row"><button class="btn' + (t.wrapper ? "" : " primary") + '" type="button" id="pkadd">Also read ‘' + esc(short(here)) + '’ (add it as a storage)</button>'
      + '<button class="btn" type="button" id="pkuse">Use ‘' + esc(short(here)) + '’ instead of the default storage</button></div>'
      + '<p class="note">“Also read” keeps reading your other storages too. “Instead” moves the default storage to this folder.</p>';
    out.innerHTML = h + "</div>";
    if (t.wrapper) $("pkinside").onclick = () => pickFolder(remote, sub(t.wrapper.folder), true);
    if ($("pkadd")) $("pkadd").onclick = async () => {
      try { await api("web/api/admin/storages", {method: "POST", body: {source: spec}, btn: $("pkadd"), timeout: 120e3,
          ok: "Added: ‘" + here + "’ is read too. Pick the camera of each of its folders in Folders & cameras."});
        await loadSources(); loadServer(); $("srcwizard").innerHTML = ""; if (FOLDERS) FOLDERS.reload(true);
        revealSetting($("fccard").closest(".card"), true); }
      catch (err) { oops(err); } };
    if (!$("pkuse")) return;
    $("pkuse").onclick = async () => { const remap = !!rm && out.querySelector('input[name=pkremap]:checked').value === "1";
      const m = document.createElement("p"); m.className = "spin"; m.textContent = remap ? "Moving the photos over…" : "Saving…"; out.appendChild(m);
      try { await api("web/api/admin/sources/use", {method: "POST", body: {source: spec, remap}, btn: $("pkuse"), timeout: 300e3,
          ok: r => "Photo source is now ‘" + here + "’." + (r.remap ? " " + r.remap.moved.toLocaleString() + " photos moved over, nothing processed again." : "")});
        await loadSources(); loadServer(); $("srcwizard").innerHTML = ""; if (FOLDERS) FOLDERS.reload(); }
      catch (err) { m.remove(); oops(err); } }; };
  if (preview) $("pktest").click();
}

// ------------------------------------------------------------------ top level
// how long until a forecast: said wherever there isn't one yet
const FORECAST_NEEDS = "Each animal needs about a dozen visits before it gets a forecast: usually 2 to 4 weeks of photos from a camera at a busy spot.";
// the next steps on a new server: add photos (upload here, or the other ways in Settings → Photos)
const nextButtons = () => '<div class="row startbtns"><button class="btn primary" type="button" data-upload>Upload photos</button><a class="btn" href="#settings/photos">Other ways to add photos</a></div>';
// a new server (no photo processed yet): one card with the steps to a first forecast, checked off as they're done
function startCard() {
  if (GUEST || !S || S.first || !ST || picked()) return "";   // a picked camera with no photos isn't a new server
  const photos = photosWait(), models = ST.detector_installed;
  const step = (done, title, body) => '<li class="' + (done ? "done" : "") + '"><b>' + (done ? "✓ " : "") + esc(title) + "</b> " + body + "</li>";
  return '<div class="card startcard" data-test="start-card"><h2>Getting started</h2><ol>'
    + step(photos, "Add your trail-camera photos.", photos ? '<span class="note">' + (ST.queue.done + ST.queue.pending).toLocaleString() + " so far.</span>" : nextButtons())
    + step(models, "Download the animal-spotting models.", models ? "" : '<span class="note">A one-time download of about 390 MB.</span><div class="row startbtns"><a class="btn primary" href="#settings/advanced">Download models</a></div>')
    + step(false, "Wait for the forecast.", '<span class="note">' + esc(FORECAST_NEEDS) + " The season log fills in as photos are checked.</span>")
    + "</ol></div>";
}
// photos are here, checked or in line (the owner's page only: a shared view doesn't know the line)
let weekWaits = false;
const photosWait = () => !GUEST && !!(ST && ST.queue) && (ST.queue.done + ST.queue.pending) > 0;
// scrolled past them, a notice that comes or goes moves nothing on the screen (Teach's answers stay under the finger)
let BANNERS_BY = 0;                                  // how far the page was scrolled for that (quietDraw keeps it)
function renderBanners() {
  const el = $("banners"), main = $("main"), top = main.getBoundingClientRect().top;
  const past = scrollY > 0 && el.getBoundingClientRect().bottom < document.querySelector("nav.tabs").offsetHeight + 40;
  drawBanners();
  const by = past ? Math.round(main.getBoundingClientRect().top - top) : 0;
  if (by) { scrollBy(0, by); BANNERS_BY += by; }
}
function drawBanners() {
  if (GUEST) { $("banners").innerHTML = GUEST.banners(); return; }   // the shared view: its notices, never the server's state
  const b = [];
  const jobs = ST && ST.activity ? window.chfActivity.jobLines(ST.activity) : [];   // every job running now, stacked
  // while the Getting started card shows, its step 2 is the one Download models (no second one in a banner)
  if (S && !S.first && photosWait() !== weekWaits) { weekWaits = photosWait(); renderWeek(); }   // the first photos came in: This week says so too
  const start = startCard();
  if (ST && !ST.detector_installed && !start) b.push(["", "The animal-spotting models aren’t installed yet: new photos wait in line" + (ST.queue.pending ? " (" + ST.queue.pending.toLocaleString() + " waiting)" : "") + ". It’s a one-time download.", null, null, ["Download models", "#settings/advanced"]]);
  if (jobs.length && ST.detector_installed && ST.queue.pending && !jobs.some(j => j.kind === "spotting")) { const w = window.chfActivity.banner(ST.activity); if (w) jobs.unshift({text: w.text, pct: null}); }
  if (jobs.length) b.push(["jobs", null, null, jobs]);
  else if (ST && ST.detector_installed && ST.queue.pending) { const w = ST.activity && window.chfActivity.banner(ST.activity);   // same numbers as the Photo source card
    b.push(["", w ? w.text : ST.queue.pending.toLocaleString() + " photos waiting to be processed. The page updates as they finish.", w && w.pct != null ? w.pct : null]); }
  const pu = ST && ST.photos_unavailable;   // one banner when no photo can be shown (the server decides why), not one per image
  if (ST && ST.share_link && (ST.share_link.ok || !pu)) b.push(["bad", ST.share_link.ok ? ST.share_link.reminder : "Photo source paused: it’s a public share link whose warning needs accepting again.", null, null, ST.share_link.ok ? null : ["Open Photo source", "#settings/photos"]]);
  if (ST && ST.imports_waiting && ST.imports_waiting.problem) b.push(["bad", ST.imports_waiting.problem]);
  const risk = ST && ST.photos_at_risk;   // photos kept inside the container itself: lost on the next update (storage.py)
  if (risk && store.get("photos-at-risk-ok") !== "1") b.push(["bad", null, null, null, null, '<span id="riskban"><b>' + esc(risk.message) + "</b> " + esc(risk.fix) + ': <a href="howto#' + esc(risk.howto) + '">' + esc(risk.howto_title) + '</a></span> <button class="btn" type="button" id="riskok">I understand</button>']);
  if (ST && ST.fixes_to_check) b.push(["", null, null, null, null, '<span id="fixban">' + esc(ST.fixes_to_check.note) + '</span> <button class="btn" type="button" id="fixlook">Look at ' + (ST.fixes_to_check.photos === 1 ? "it" : "them") + '</button> <button class="btn" type="button" id="fixok">Done</button>']);
  if (ST && ST.odd_times) b.push(["", null, null, null, null, '<span id="oddban">' + esc(ST.odd_times.note) + '</span> <button class="btn" type="button" id="oddok">OK</button>']);
  if (ST && ST.default_note) b.push(["", ST.default_note.message, null, null, ["Open Folders & cameras", "#settings/photos"]]);
  if (pu) b.push(["bad", pu.message.replace(/ Set it in Settings → Photos → Photo source\.?$/, "") + (pu.detail ? " Why: " + pu.detail : ""), null, null, ["Open Photo source", "#settings/photos"]]);
  else if (ST && ST.source_problem) b.push(["bad", ST.source_problem.message, null, null, ["Open Photo source", "#settings/photos"]]);
  else if (ST && ST.last_poll_error && !(ST.share_link && !ST.share_link.ok)) b.push(["bad", "Can’t read the photo source: " + ST.last_poll_error, null, null, ["Open Photo source", "#settings/photos"]]);
  // the selected properties with no location of their own, no default and no camera spot: named first, at the top
  if (S && !S.location_set) { const nl = S.properties_without_location || [], all = !nl.length || nl.length === propsWithCams().length;
    // named as the server's note names them ("A and B"); with some properties located there IS a forecast for
    // those, so "no forecast" is said for the others only
    const named = nl.length < 2 ? nl.join("") : nl.slice(0, -1).join(", ") + " and " + nl[nl.length - 1];
    b.unshift(["bad", (all ? "No location set: " : "No location for " + named + ": ") + LOC_FIX.replace(/^Set/, "set")
      + " Until then there’s no forecast for the coming week" + (all ? "." : " there."), null, null, ["Set the location", "#settings/location"]]); }
  const thin = (pct, label) => pct == null ? "" : '<div class="pbar thin" role="progressbar" aria-label="' + esc(label) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '"><i style="width:' + Math.max(pct, 1) + '%"></i></div>';
  const act = a => a ? ' <a class="btn bannerbtn" href="' + a[1] + '">' + esc(a[0]) + "</a>" : "";   // the place that fixes it, one click away
  morph($("banners"), start + b.map(([c, t, pct, lines, a, html]) => '<div class="banner ' + c + '">'
    + (html || (lines ? lines.map(l => '<div class="jobline">' + esc(l.text) + thin(l.pct, l.text) + "</div>").join("") : esc(t) + act(a) + thin(pct, "Photos done this run"))) + "</div>").join(""));
  $("banners").insertAdjacentHTML("beforeend", window.chfUpdates.banner(ST));   // a newer version (opt-in, the owner only: never the shared view, above)
  window.chfUpdates.bindBanner($("banners"), ST, renderBanners);
  if ($("fixlook")) $("fixlook").onclick = () => openBox(ST.fixes_to_check.list.map(x => ({pid: x.photo_id, cap: x.path})), 0);
  if ($("fixok")) $("fixok").onclick = async () => { try { const r = await api("api/v1/status/fixes-to-check/seen", {method: "POST", body: {photo_ids: ST.fixes_to_check.list.map(x => x.photo_id)}, btn: $("fixok"), ok: null}); if (ST) ST.fixes_to_check = r.fixes_to_check; renderBanners(); } catch (e) { /* toasted */ } };
  if ($("oddok")) $("oddok").onclick = async () => { try { await api("api/v1/status/odd-times/seen", {method: "POST", body: {}, btn: $("oddok"), ok: null}); if (ST) ST.odd_times = null; renderBanners(); } catch (e) { /* toasted */ } };
  if ($("riskok")) $("riskok").onclick = () => { store.set("photos-at-risk-ok", "1"); renderBanners(); };   // this browser only: Settings → Storage still says it
}
function renderReport() {
  if (!groupsAll().includes(animal)) animal = groupsAll().includes("buck") ? "buck" : (groupsAll()[0] || "any");
  PEOPLE = S.people.map(pt).sort((a, b) => a - b);
  renderTitle(); renderSelPicker(); renderToday(); renderWeek(); renderLog(); renderPatterns(); renderGalleries(); renderCameras(); renderMethod(); renderBanners();
  renderFoot();
}
function renderTitle() {
  const main = S.cameras.find(c => c.camera === "main") || S.cameras[0], sl = (propsWithCams().length > 1 || SEL || S.cameras.length > 1) ? selLabel() : null;   // several cameras: name what the picker shows, never just the first camera
  $("title").textContent = (GUEST && GUEST.me.label ? GUEST.me.label + " · " : "") + (sl || (main ? main.name : "Trail-cam forecast")); document.title = "CheapHunter Forecast";
  morph($("subtitle"), window.chfPlain.heroLine([   // the banner's small line: only the photos' dates and the forecast's age, in pieces that wrap whole (no camera names: the headline and the picker say which)
    S.newest ? "photos " + fmtDay(pt(S.first + "T00:00")) + " – " + fmtDay(pt(S.newest + "T00:00")) + ", " + S.newest.slice(0, 4) : "",
    F && F.built_at ? "forecast built " + longTime(F.built_at) : ""]));
}
// what's shown above and below every view (the headline, the camera picker, the banners, the footer): a quiet
// load while Settings or Teach is shown draws only these; the report waits until it's shown again (route)
function renderHead() { renderTitle(); renderSelPicker(); renderBanners(); renderFoot(); }
// a quiet redraw of what's on screen: where the page was scrolled to and what had the focus stay as they were
function quietDraw(draw) {
  const y = scrollY, a = document.activeElement, id = a && a !== document.body ? a.id : "";
  BANNERS_BY = 0;
  draw();
  if (Math.abs(scrollY - y - BANNERS_BY) > 1) scrollTo(scrollX, y + BANNERS_BY);
  if (id && document.activeElement !== a && $(id)) $(id).focus({preventScroll: true});
}
function renderFoot() {
  morph($("foot"), window.chfPlain.footer(GUEST ? "CheapHunter Forecast · a read-only shared view" : "CheapHunter Forecast " + esc(S.version) + " · runs on your own server", "#method"));   // plain.js: attribution and tip jar
}
// The season's and the forecast's objects that are keyed by an animal group, which is a species label and can be any
// text ("constructor", "__proto__"): each becomes one with nothing inherited (chfPlain.bare), so S.names[g], S.log[g],
// S.tod[g], F.animals[g], F.skipped[g] and each property's animals give the server's value or undefined, never
// something every object has.
function keyed(s) { for (const k of ["names", "log", "tod"]) s[k] = chfPlain.bare(s[k]); return s; }
function prepForecast(f) { for (const o of [f, ...(f.properties || [])]) for (const k of ["animals", "skipped"]) if (o[k]) o[k] = chfPlain.bare(o[k]);
  f._hours = {}; (f.hours || []).forEach(h => f._hours[h.ts.slice(0, 13)] = h); return f; }
// the Teach tab stays hidden until there's something in it: an animal found (with its fingerprint), a label or a
// trained correction. #teach typed or bookmarked shows it anyway. Once shown it stays for the session.
let TEACH_SHOWN = false;
const teachWorth = t => !!t && (t.embedded > 0 || t.labelled > 0 || !!t.trained);
async function checkTeach() {
  const a = document.querySelector('nav.tabs a[data-view="teach"]');
  if (!a || TEACH_SHOWN || GUEST) return;
  if (location.hash === "#teach") TEACH_SHOWN = true;
  else { try { TEACH_SHOWN = teachWorth(await api("web/api/teach")); } catch (e) { return; } }
  a.hidden = !TEACH_SHOWN; teachLinks();
}
// "Check them in Teach" only while the Teach tab is shown (it's hidden while there's nothing in it, e.g. right after a
// model switch, when the photos are still being prepared)
const teachLinks = () => document.querySelectorAll(".teachlink").forEach(x => { x.hidden = !TEACH_SHOWN; });
// The page's data again. o (all optional, for the quiet loads: after a save and the minute's check):
//   forecast: false keeps the forecast the page has: nothing changed it, or the server is still building the new
//     one on its worker (then the next status check, sooner after a save (soonForecast), sees it built and gets it);
//   quiet: the report is drawn again only if it's on screen (else when it's next shown, REPORT_STALE), keeping the
//     scroll and the focus; Settings draws only the cards in o.parts again (refreshSettings), in place.
let F_AT = null;          // the status's forecast_built_at when the page's forecast was fetched
let REPORT_STALE = false; // the report's data changed while Settings or Teach was shown: drawn when it's shown
let S_AT = {};             // the status's data_as_of and photos done when the page's season was fetched
let RELOADS = 0;
// After a save (S1): the edited row or card has changed already, so the rest follows quietly: the season and the
// status (not the forecast: the server builds the new one on its worker), the report drawn again only where it
// changed (morph) and only if it's on screen, and only the Settings cards in parts. forecast: the change touches
// the forecast (soonForecast fetches it once it's built).
function afterSave(o) {
  o = o || {};
  return reload({quiet: true, forecast: false, parts: o.parts || []}).then(() => { if (o.forecast) soonForecast(); }).catch(oops);
}
// the minute's status check: anything new (photos, a forecast built) is fetched and drawn quietly
let LOOKING = false;
async function look() {
  if (LOOKING || GUEST) return; LOOKING = true;
  try { const st = await api("api/v1/status");
    // only what's new is fetched: the season (new photos, a recount) and the forecast (built again) each on their own
    const season = st.data_as_of !== S_AT.data || st.queue.done !== S_AT.done, forecast = st.forecast_built_at !== F_AT;
    // an open Wrong animal? picker isn't swept away: the page catches up on the next look, after it closes
    ST = st; if ((season || forecast) && !(window.chfFix && window.chfFix.isOpen())) await reload({quiet: true, season, forecast, parts: season ? undefined : []}); else renderBanners(); }
  catch (e) { /* offline for a moment */ }
  finally { LOOKING = false; }
}
// a save that changes the forecast: the server builds the new one within seconds, so look every 3 seconds (for up
// to 2 minutes) instead of waiting for the minute's check, until it's there
let SOON = null;
function soonForecast() {
  clearTimeout(SOON); const since = F_AT, until = Date.now() + 120e3;
  const again = async () => { await look(); if (F_AT === since && Date.now() < until && !$("app").hidden) SOON = setTimeout(again, 3e3); };
  SOON = setTimeout(again, 1500);
}
// a small spinner on what was just changed (a row's heading), until the server has answered: returns its remover
function rowSpin(el) {
  if (!el) return () => {};
  const sp = document.createElement("i"); sp.className = "spinner rowspin"; sp.setAttribute("aria-hidden", "true");
  el.appendChild(sp); el.setAttribute("aria-busy", "true");
  return () => { sp.remove(); el.removeAttribute("aria-busy"); };
}
async function reload(o) {
  o = o || {};
  const q = selQuery(), wantF = o.forecast !== false || !F, wantS = o.season !== false || !S, seq = ++RELOADS;
  let s, f, st;
  if (GUEST) return guestReload(q);
  try { [s, f, st] = await Promise.all([wantS ? api("web/api/season" + (q ? "?" + q : "")) : null, wantF ? api("api/v1/forecast?days=8" + (q ? "&" + q : "")) : null, api("api/v1/status")]); }
  catch (err) { // a remembered selection whose camera or property is gone: back to everything
    if (SEL && /^no (camera|property)/.test(err.message)) { setSel(null); return reload(); } throw err; }
  if (o.quiet && seq !== RELOADS) return;   // a newer load is on its way: that one draws
  if (s) { S = keyed(s); S.cameras = byName(S.cameras); S.properties = byName(S.properties); S_AT = {data: st.data_as_of, done: st.queue.done}; }
  if (f) { F = prepForecast(f); F_AT = st.forecast_built_at; }
  ST = st; LOADED_AT = new Date();
  if (!CFG) CFG = await api("web/api/config");
  if (!o.quiet && view() !== "gallery") { renderReport(); REPORT_STALE = false; }
  else if (view() === "report") quietDraw(renderReport);
  else { REPORT_STALE = true; renderHead(); if (o.quiet && s) window.chfGallery.refresh(); }
  if (view() === "settings") { if ($("setnav")) refreshSettings(o.quiet ? o.parts : undefined); else renderSettings(); }
  if (o.quiet) { if (s && o.parts === undefined) checkTeach(); return; }   // new photos may have brought animals to teach
  checkTeach();
  // the thumbnails load after the status: look once more so a source that just failed shows its banner now
  clearTimeout(photoCheck); if (!ST.photos_unavailable) photoCheck = setTimeout(async () => {
    try { ST = await api("api/v1/status"); renderBanners(); } catch (e) { /* offline for a moment */ } }, 5e3);
}
// ------------------------------------------------------------------ can't reach the server
// toast.js says when a request gets no answer at all, and when one gets through again. Meanwhile a banner under the
// tabs says so (what's on screen is from the last load), tries again every 30 seconds and has Try now; once the
// server answers, it goes and the page loads again, with any Settings card that couldn't load.
const RETRY_MS = 30e3;
let NET_T = null;
const hhmm = d => d.toLocaleTimeString(undefined, {hour: "numeric", minute: "2-digit"});
function netBanner() {
  let b = $("netban");
  if (!b) { $("banners").insertAdjacentHTML("beforebegin", '<div class="banner bad netban" id="netban" role="alert"><span class="nettext"></span>'
    + '<button class="btn primary" type="button" id="nettry">Try now</button></div>'); b = $("netban"); $("nettry").onclick = () => netTry($("nettry")); }
  b.querySelector(".nettext").innerHTML = "<b>Can’t reach your server right now.</b> " + (LOADED_AT ? "What you see was loaded at " + esc(hhmm(LOADED_AT)) + ". " : "")
    + "Trying again every 30 seconds.";
}
async function netTry(btn) {
  try { await api("api/v1/health", {btn, timeout: 10e3}); } catch (e) { /* still down: the banner stays */ }
}
function netChange(up) {
  if (GUEST || $("app").hidden) return;
  clearTimeout(NET_T); NET_T = null;
  if (!up) { netBanner(); const again = () => { NET_T = setTimeout(async () => { await netTry(null); if (NET_T) again(); }, RETRY_MS); }; again(); return; }
  if ($("netban")) $("netban").remove();
  if (!S) { start(); return; }     // the first load never got through: start over
  reload().then(() => document.querySelectorAll("#setgrid .loadfail [data-retry]").forEach(b => b.click())).catch(() => {});
}
TOAST.onNet(netChange);
// a Settings card's loader: if it fails, the card says why with Try again instead of "Loading…" for good
function guard(load, ...ids) {
  const p = load();
  if (p && p.catch) p.catch(err => { if (err && err.message === "signed out") return;
    ids.forEach(id => TOAST.loadFailed($(id), err, () => { ids.forEach(x => { const el = $(x); if (el && !el.querySelector(".spin")) el.innerHTML = '<p class="spin">Loading…</p>'; }); guard(load, ...ids); })); });
  return p;
}
// Teach opens at its own top, and once more when it's drawn: a notice above it may have come in meanwhile (not when the
// owner has scrolled already)
function openTeach() {
  const el = $("teach"), ways = ["wheel", "touchmove", "keydown", "pointerdown"], ac = new AbortController();
  let moved = false; watchTabs();                                   // (the tab bar has no camera picker here)
  ways.forEach(k => window.addEventListener(k, () => { moved = true; }, {signal: ac.signal, passive: true}));
  window.chfTeach.show(el).then(() => { ac.abort(); if (!moved && view() === "teach") el.scrollIntoView(); });
  el.scrollIntoView();
}
const view = () => GUEST ? (location.hash === "#gallery" && $("view-gallery") ? "gallery" : "report") : /^#settings(\/|$)/.test(location.hash) ? "settings" : location.hash === "#teach" ? "teach" : location.hash === "#gallery" ? "gallery" : "report";
let VIEW = null;
// what the Gallery (gallery.js) asks of this page: its requests, the picked cameras (as ids; null: every one), names, today
const GALLERY = {api, camName: c => c == null ? "" : camName(c), today: () => iso(today()), signedOut: () => GUEST ? GUEST.signOut(GUEST.GONE) : showLogin(),
  cameras: () => !SEL ? null : [...new Set([...SEL.cameras, ...SEL.properties.flatMap(p => camsOf(p).map(c => c.camera))])].sort(),
  // "Wrong animal?" on its open photo (gallery-fix.js): the Season log's words, and its data again after a fix
  fix: () => GUEST ? null : {words: photoWords, checked, fixedLabels: chfPlain.fixedLabels, saved: () => { REPORT_STALE = true; refreshQuiet(); }},
  allCameras: () => { setSel(null); window.chfGallery.refresh(); reload().catch(oops); }};
let LAST_HASH = location.hash;
function route() {
  if (location.hash === "#bucks") history.replaceState(null, "", "#photos");   // the Bucks tab is part of Photos now (U3)
  const v = view(), was = VIEW;
  // leaving Settings with changes not saved (unsaved.js): ask first; staying puts the address back
  if (was === "settings" && v !== "settings") {
    const left = window.chfUnsaved.pending($("setgrid"));
    if (left.length && !confirm(window.chfUnsaved.question(left))) { history.replaceState(null, "", LAST_HASH); return; }
  }
  LAST_HASH = location.hash; VIEW = v; $("view-report").hidden = v !== "report"; watchTabs();
  $("app").dataset.view = v;   // the camera picker only shows on the report and the Gallery (app.css): Settings and Teach aren't per camera
  if (!GUEST) { $("view-settings").hidden = v !== "settings"; $("view-teach").hidden = v !== "teach"; }
  if ($("view-gallery")) { $("view-gallery").hidden = v !== "gallery"; if (v !== "gallery") window.chfGallery.hide(); }
  document.querySelectorAll("nav.tabs a").forEach(a => a.classList.toggle("on", a.dataset.view !== "report" && a.dataset.view === v));
  if (v === "settings" && S) { if (was !== "settings" || !$("setnav")) renderSettings(); goSettingsSection(was === "settings"); }
  // like the other tabs, it opens at its own top (under the tabs): the photo and its answers fit on the first screen
  if (v === "teach" && window.chfTeach) openTeach();
  if (v === "gallery" && was !== "gallery" && S) window.chfGallery.show(GALLERY);
  if (v === "report" && REPORT_STALE && S) { REPORT_STALE = false; renderReport(); }   // changed while Settings was shown
  if (v === "report" && location.hash === "#upload" && $("upopen")) {   // from setup's "Upload them…": the upload dialog
    history.replaceState(null, "", "#photos"); $("photos").scrollIntoView(); $("upopen").click(); return; }
  if (v === "report" && location.hash.length > 1) { const el = document.getElementById(location.hash.slice(1)); if (el) el.scrollIntoView(); }
}
window.addEventListener("hashchange", route);
// every "Upload photos" next-step button (the Getting started card, the empty season log) opens the upload dialog
document.addEventListener("click", e => { const b = e.target.closest && e.target.closest("[data-upload]"); if (b && !GUEST && window.chfUpload) window.chfUpload.openDialog({onDone: afterUpload}); });
// reloading or closing the page with changes not saved in Settings asks first (the shared view has no Settings)
window.chfUnsaved.watch(() => $("setgrid"), () => view() === "settings");
async function signOutOwner(btn) {
  try { await api("web/api/logout", {method: "POST", body: {}, btn, ok: "Signed out of this browser"}); clearInterval(timer); showLogin(); } catch (err) { oops(err); }
}
function showLogin() { window.chfGallery.hide(); VIEW = null; $("app").hidden = true; $("login").hidden = false; const m = (window.chfBackup && window.chfBackup.signInNote()) || (window.chfGuest && window.chfGuest.message()); if (m) $("loginerr").textContent = m; $("token").focus(); }
// the sign-in's two choices only change the help under the box; the key itself decides what opens
document.querySelectorAll('#loginform [name="who"]').forEach(r => r.onchange = () => {
  const friend = document.querySelector('#loginform [name="who"]:checked').value === "friend";
  $("loginowner").hidden = friend; $("loginfriend").hidden = !friend; $("token").focus(); });
$("loginform").onsubmit = async e => { e.preventDefault(); $("loginerr").textContent = "";
  const G = window.chfGuest;   // a share key opens the read-only shared view (guest.js), never the admin pages
  if (G && G.isShareKey($("token").value)) { const m = await G.signIn($("token").value); if (!m) $("token").value = ""; $("loginerr").textContent = m; return; }
  try { await api("web/api/login", {method: "POST", body: {token: $("token").value}, btn: sub(e), ok: null, toast: false}); $("token").value = ""; if (G) G.forget(); if (window.chfBackup) window.chfBackup.signInNote(true); start(); }
  catch (err) { $("loginerr").textContent = err.message === "signed out" ? "Wrong access key." : err.message; } };
$("theme").onclick = () => { const d = document.documentElement, cur = d.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),
  n = cur === "dark" ? "light" : "dark"; d.dataset.theme = n; store.set("theme", n); };
$("night").checked = night; $("night").onchange = e => { night = e.target.checked; store.set("night", night ? "1" : "0"); renderWeek(); };
let timer = null;
async function start() {
  try { await reload(); } catch (err) { if (err.message !== "signed out") { $("login").hidden = true; $("app").hidden = false;
    if (err.status === 0) netChange(false);   // no answer: the can't-reach banner, trying again until it answers
    else $("banners").innerHTML = '<div class="banner bad">Couldn’t load: ' + esc(err.message) + "</div>"; } return; }
  $("login").hidden = true; $("app").hidden = false; bindLogVisit(); route();
  if (CFG && CFG.in_app && $("hdrphone")) $("hdrphone").remove();   // in the CheapHunter app itself: that phone is connected
  // the same server in the CheapHunter app's look (/next/), when this build has it
  if (CFG && CFG.new_pages && !$("newpages")) document.querySelector("#app .helplinks a").insertAdjacentHTML("beforebegin", '<a href="next/" id="newpages" data-test="new-pages-link">Open the new pages</a> · ');
  // F43: the owner's Sign out, in the header too (Settings → Status keeps its own)
  if (!$("hout")) { document.querySelector("header.hero").insertAdjacentHTML("beforeend", '<div class="hout"><button class="btn" type="button" id="hout">Sign out</button></div>');
    $("hout").onclick = () => signOutOwner($("hout")); }   // one click, no confirm (the user's rule: no confirm on a simple step)
  clearInterval(timer);
  timer = setInterval(look, 60e3);   // pick up new photos and forecasts without a reload
}
// ------------------------------------------------------------------ the shared view (guest mode)
// A share key sees this same page, read-only. Left out of the DOM (not just hidden): Settings, Teach, the Cameras
// table (unless the key has Camera places: then where they are, and no more), the owner's banners and every section the key's scopes don't include. It loads once when opened (and when
// the cameras are changed): no timer, no status checks, no live updates.
const GUEST_SECTIONS = {week: "forecast", log: "activity", patterns: "patterns", photos: "photos", cameras: "places"};
async function guestReload(q) {
  GUEST.dropPhotos(); FULL.clear(); GQ.length = 0; GSEEN.clear();
  let s, f;
  try { [s, f] = await Promise.all([api("web/api/season" + (q ? "?" + q : "")), can("forecast") ? api("api/v1/forecast?days=8" + (q ? "&" + q : "")) : Promise.resolve(null)]); }
  catch (err) { if (SEL && (err.status === 403 || err.status === 404)) { setSel(null); return guestReload(""); } throw err; }   // a camera the key no longer has
  S = keyed(s); S.cameras = byName(S.cameras); S.properties = byName(S.properties); F = f ? prepForecast(f) : null;
  if (view() === "gallery") { REPORT_STALE = true; renderHead(); } else renderReport();
}
// the Gallery of a Privileged key: gallery-save.js asks for its pictures with the key in a header
const guestGallery = () => window.chfGallerySave.asGuest({ask: GUEST.ask, gone: () => GUEST.signOut(GUEST.GONE), save: can("save"), notice: GUEST.photosNotice, law: GUEST.SAVE_LINE});
async function startGuest(g) {
  GUEST = g; clearInterval(timer); clearTimeout(photoCheck); SEL = readSel();
  const drop = el => { if (el) el.remove(); };
  ["view-settings", "view-teach"].forEach(id => drop($(id)));
  document.querySelectorAll('nav.tabs a[data-view="teach"], nav.tabs a[data-view="settings"], .ownonly').forEach(drop);
  if (can("gallery")) guestGallery(); else { drop($("view-gallery")); drop(document.querySelector('nav.tabs a[data-view="gallery"]')); }
  Object.entries(GUEST_SECTIONS).forEach(([id, need]) => { if (!can(need)) { drop($(id)); drop(document.querySelector('nav.tabs a[href="#' + id + '"]')); } });
  $("app").classList.add("guest");
  document.querySelector("header.hero .hero-text").insertAdjacentHTML("afterbegin", '<p class="gbadge">Shared view · read-only</p>');
  document.querySelector("header.hero").insertAdjacentHTML("beforeend", '<div class="gout"><button class="btn" type="button" id="gout">Sign out</button></div>');
  $("gout").onclick = () => GUEST.signOut("");
  try { await reload(); }
  catch (err) { if (err instanceof GUEST.Gone) return; $("login").hidden = true; $("app").hidden = false; $("banners").innerHTML = GUEST.banners() + '<div class="banner bad">Couldn’t load: ' + esc(err.message) + "</div>"; return; }
  $("login").hidden = true; $("app").hidden = false; route();
}
// a new server shows the setup wizard (setup.js) instead, until someone has set it up
(window.chfSetup ? window.chfSetup.check() : Promise.resolve(false)).then(taken => {
  if (taken) return;
  if (window.chfGuest && window.chfGuest.resume(startGuest, err => { $("login").hidden = false; $("loginerr").textContent = "Couldn’t reach the server: " + err.message; })) return;
  // not signed in here (the setup status said so): the sign-in screen at once, without three requests the server
  // would refuse first. Unknown (an older server, a failed check): try, as before.
  const st = window.chfSetup && window.chfSetup.status;
  SEL = readSel();
  if (st && st.claimed && st.owner === false) { showLogin(); return; }
  start(); });
})();
