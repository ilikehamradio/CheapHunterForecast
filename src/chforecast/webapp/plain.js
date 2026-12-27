// Plain words for the server's address messages (pairing.py). The server's own wording is for the CLI and the log;
// the web app shows these instead. The http warning is never dropped: every plain-http message stays a warning, and
// the one for an address off the home network stays the strong one.
(function (root) {
"use strict";
const GUIDE = "https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/setup-guide.md#step-3-of-7-your-servers-address";
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const link = text => '<a href="' + GUIDE + '" target="_blank" rel="noopener noreferrer">' + text + "</a>";
// {text, html, bad}: text is plain (for alerts), html has the guide link, bad says it's the strong warning
function urlMessage(raw) {
  const s = String(raw == null ? "" : raw);
  const lo = s.match(/^PUBLIC_URL is this server's own name \((.*?)\):.*?reach it on(?:, like (.*?))?\.$/);
  if (lo) { const like = lo[2] ? " Try " + lo[2] + "." : "";
    const t = "Your phone can’t reach this address: " + lo[1] + " only works on the computer running the server. Use the address other devices on your home network reach it on." + like;
    return {bad: true, text: t, html: esc(t)}; }
  if (/^PUBLIC_URL is plain http:\/\/ on your home network/.test(s))
    return {bad: false, text: "Your server’s address starts with http://, so the connection isn’t encrypted. Fine at home; for use away from home, set up https (see the setup guide).",
      html: "Your server’s address starts with http://, so the connection isn’t encrypted. Fine at home; for use away from home, set up https (" + link("see the setup guide") + ")."};
  if (/^PUBLIC_URL is plain http:\/\//.test(s))
    return {bad: true, text: "Your server’s address starts with http:// and isn’t on your home network, so the connection isn’t encrypted: anyone along the way could read your access key and take control of this server. Set up https before you use it (see the setup guide).",
      html: "Your server’s address starts with http:// and isn’t on your home network, so the connection isn’t encrypted: anyone along the way could read your access key and take control of this server. Set up https before you use it (" + link("see the setup guide") + ")."};
  if (/^PUBLIC_URL is not set/.test(s))
    return {bad: true, text: "Your server’s address isn’t set yet. Use its https:// address (see the setup guide).",
      html: "Your server’s address isn’t set yet. Use its https:// address (" + link("see the setup guide") + ")."};
  if (/^PUBLIC_URL must be/.test(s))
    return {bad: true, text: "That isn’t a web address. It should start with https:// (or http://), like https://forecast.example.com.",
      html: "That isn’t a web address. It should start with https:// (or http://), like https://forecast.example.com."};
  const t = s.replace(/^PUBLIC_URL\b/, "The public address").replace(/\bPUBLIC_URL\b/g, "the public address");
  return {bad: /internet/.test(s), text: t, html: esc(t)};
}
// Copy text (a token, a message) to the clipboard without showing it. navigator.clipboard only exists on https (and
// localhost), so plain http falls back to a hidden textarea and execCommand("copy"). Resolves true when copied;
// false means the caller should show the text selected so it can be copied by hand. The text is never logged.
async function copyText(text) {
  const g = typeof window !== "undefined" ? window : globalThis;
  if (g.navigator && g.navigator.clipboard && g.isSecureContext !== false) {
    try { await g.navigator.clipboard.writeText(text); return true; } catch (e) { /* try the fallback */ }
  }
  if (typeof document === "undefined" || !document.execCommand) return false;
  const ta = document.createElement("textarea");
  ta.value = text; ta.setAttribute("readonly", ""); ta.setAttribute("aria-hidden", "true"); ta.tabIndex = -1;
  ta.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;pointer-events:none";
  document.body.appendChild(ta);
  let ok = false;
  try { ta.select(); ta.setSelectionRange(0, text.length); ok = document.execCommand("copy"); } catch (e) { ok = false; }
  ta.remove();
  return !!ok;
}
// select an element's text, for copying by hand
function selectText(el) {
  if (el.select) { el.focus(); el.select(); return; }
  const r = document.createRange(); r.selectNodeContents(el); const s = getSelection(); s.removeAllRanges(); s.addRange(r);
}
// A Copy button: copies getText() and says "Copied" for a moment. If copying isn't possible, reveal() shows the text
// (and returns the element holding it), which is selected, with plain words in msg saying to copy it by hand.
// msg is a polite live region, so a screen reader hears "Copied" too.
function copyButton(btn, getText, reveal, msg) {
  const label = btn.textContent;
  if (msg) { msg.setAttribute("role", "status"); msg.setAttribute("aria-live", "polite"); }
  btn.onclick = async () => {
    const ok = await copyText(getText());
    if (ok) {
      btn.textContent = "Copied ✓"; if (msg) { msg.className = "msg okmsg vh"; msg.textContent = "Copied to the clipboard."; }
      clearTimeout(btn._chfT); btn._chfT = setTimeout(() => { btn.textContent = label; if (msg && msg.classList.contains("vh")) msg.textContent = ""; }, 2000);
      return;
    }
    const el = reveal(); if (el) selectText(el);
    if (msg) { msg.className = "msg"; msg.textContent = "This browser wouldn’t copy it. It’s shown and selected: press Ctrl+C (or long-press → Copy)."; }
  };
}
// The page footer, the same for the admin report (app.js) and the shared view (guest.js): the Open-Meteo
// attribution (CC BY 4.0), the "your responsibility" line and the optional tip jar. lead is HTML, already escaped.
function footer(lead, method) {
  return lead + (method ? ' · <a href="' + method + '" data-test="foot-method">How it works</a>' : "") + " · <a href=\"https://open-meteo.com/\" rel=\"noopener\">Weather data by Open-Meteo.com</a>"
    + " (<a href=\"https://creativecommons.org/licenses/by/4.0/\" rel=\"noopener\">CC BY 4.0</a>)"
    + " · provided as is, without warranty: follow your state’s hunting, trail-camera and privacy laws (README: “Your responsibility”)"
    // optional tip jar: a plain link only (no Ko-fi widget, script, iframe or tracking parameters), opened in a new tab
    + "<br>Like CheapHunter? It’s free and always will be. If it helped you, <a href=\"https://ko-fi.com/cheaphunter\" target=\"_blank\" rel=\"noopener noreferrer\">tip whatever it was worth to you</a>."
    + " It keeps the updates coming. ☕ Tips are optional, aren’t tax-deductible, and don’t buy support or features. The software stays as is under the GPL.";
}
// The scenic header banner (index.html draws the art once, as #chf-art): the art for a banner, and its small line
// of facts in pieces that wrap whole (app.js, guest.js, setup.js). parts are plain text; empty ones are left out.
const heroArt = '<svg class="hero-art" aria-hidden="true" focusable="false"><use href="#chf-art"/></svg>';
function heroLine(parts) { return parts.filter(Boolean).map(t => "<span>" + esc(t) + "</span>").join(""); }
// what was just put in focus, brought on screen only if it isn't (under the sticky bars counts as off screen)
function showIfHidden(el) {
  const r = el.getBoundingClientRect(), bars = [...document.querySelectorAll("nav.tabs, #setnav")].reduce((y, b) => { const q = b.getBoundingClientRect();
    return getComputedStyle(b).position === "sticky" && q.width > innerWidth / 2 && q.top < innerHeight / 3 && q.bottom > 0 ? Math.max(y, q.bottom) : y; }, 0);
  if (r.top >= bars && r.bottom <= innerHeight) return;
  if (root.chfKeep) root.chfKeep.stop();
  window.scrollBy(0, r.top < bars ? r.top - bars - 8 : Math.min(r.top - bars - 8, r.bottom - innerHeight + 8));
}
// The Season log's day panel ("Photos by day"): the panel's title, and the small heading over that day's photos.
// day is already worded by the page's own day formatter (app.js fmtDay: "Wed Dec 23", the server's wall-clock day,
// no ordinals). group is the animal picker's name ("All deer"), noun the same in a sentence ("deer"). all: the All
// pill (every animal's visits that day); n: the visits shown; auto: why the page picked this day itself, nothing
// clicked yet ("today", or "latest": the latest day with photos in the month shown, named by month); today: the day
// is today; photos: false for a share key without the photos scope; others: other animals' visits that day.
// The data only knows which photos came in, never whether a camera was switched on: an empty day says no photos
// were found, never that no camera ran. {title, head, note}: plain text, the caller escapes.
function dayCaption(o) {
  const what = o.photos ? "photos" : "visits", visits = n => n + " visit" + (n === 1 ? "" : "s");
  const join = (...a) => a.filter(Boolean).join(" ");
  const title = (o.photos ? "Photos from " : "Visits on ") + o.day + (o.today ? " (today)" : "");
  const noPhotos = o.photos ? "" : "Photos aren’t shared with this key.";
  const pick = "Pick any day on the calendar to see its " + what + ".";
  const why = o.auto === "today" ? "Today is picked to start. " + pick
    : o.auto === "latest" ? "Picked to start: the latest day " + (o.month ? "in " + o.month + " " : "") + "with " + (o.all ? "" : o.noun + " ") + what + ". " + pick : "";
  // with All, the heading starts with the deer visits (o.cal: counted as on the calendar, a buck and a doe that came
  // together once), then the rest, adding up to All: "2 deer visits · 1 other animal visit"
  const allHead = () => o.cal == null ? visits(o.n) + ", all animals"
    : (o.cal ? o.cal + " " + o.noun + " visit" + (o.cal === 1 ? "" : "s") : "No " + o.noun + " visits")
      + (o.others ? " · " + o.others + " other animal visit" + (o.others === 1 ? "" : "s") : "");
  if (o.n) return {title, head: o.all ? allHead() : o.group + " · " + visits(o.n), note: join(why, noPhotos)};
  const nothing = "The cameras may have been running but caught no animals, or that day’s photos haven’t been added yet.";
  if (!o.all) return {title, head: "No " + o.noun + " on this day", note: join(o.others ? "Other animals were spotted that day." : nothing, noPhotos)};
  return {title, head: "No " + (o.photos ? "animal photos" : "visits") + " found for " + o.day,
    note: join(nothing, noPhotos)};
}
// One day's visits as the calendar counts them, oldest first: [visit, group, kinds of deer]. Each "All deer" visit is
// one card; the kinds of deer seen in it are the kinds' own visits that start inside it at one of its cameras (a buck
// and a doe that came together: ["buck", "doe"]). A visit with one kind uses that kind's own visit (its photo, its
// "Probably buck"). Other animals' visits as they are. Without an "All deer" list, every kind's visits on their own.
// log, groups: the season data's (S.log, S.groups); DEER_KINDS: the kinds of deer; d: "YYYY-MM-DD".
// an animal's name inside a sentence ("7 doe visits", "No doe on this day"); deer of unknown sex never read as all deer
const animalWord = name => /^deer \(sex unknown\)$/i.test(String(name).trim()) ? "unknown-sex deer" : animalNoun(name);
// which chips fit in so many rows of width px (their places, in order), leaving room for a "More" chip when some
// don't; the picked one is always among them. No layout (every width 0): all of them. The app's chipsThatFit is the same.
function chipsThatFit(widths, width, gap, rows, more, picked) {
  const rowsOf = ws => { let r = 1, x = 0; for (const w of ws) { if (x && x + gap + w > width + 0.5) { r++; x = w; } else x += (x ? gap : 0) + w; } return r; };
  const all = widths.map((_, i) => i);
  if (rowsOf(widths) <= rows) return all;
  for (let n = widths.length - 1; n > 0; n--) {
    const idx = picked >= n ? all.slice(0, n).concat(picked) : all.slice(0, n);
    if (rowsOf(idx.map(i => widths[i]).concat(more)) <= rows) return idx;
  }
  return picked > 0 ? [0, picked] : [0];
}
function dayUnits(log, groups, DEER_KINDS, d) {
  const on = g => onDay(log, g, d), out = [];
  const kinds = DEER_KINDS.filter(g => own(log, g)), deer = own(log, "deer_all") ? on("deer_all") : null;
  if (deer) deer.forEach(v => {
    const cams = new Set(v[3].split(",")), inside = k => k[0] >= v[0] && k[0] <= v[1] && k[3].split(",").some(c => cams.has(c));
    // a kind's visit starts inside it: on its day, or a later one when it runs past midnight
    const near = g => v[1].slice(0, 10) === d ? on(g) : own(log, g);
    const ks = kinds.filter(g => near(g).some(inside));
    out.push(ks.length === 1 ? [near(ks[0]).find(inside), ks[0], ks] : [v, "deer_all", ks]);
  });
  groups.filter(g => g !== "deer_all" && !(deer && DEER_KINDS.includes(g))).forEach(g => on(g).forEach(v => out.push([v, g, DEER_KINDS.includes(g) ? [g] : null])));
  return out.sort((a, b) => a[0][0] < b[0][0] ? -1 : 1);
}
// A species label can be any text, "constructor", "toString" and "__proto__" included (a server takes its labels from
// its species list as they are), and every plain object answers to those names with something that isn't the page's
// own. So nothing keyed by a label is ever read off a plain object:
//   own(o, k):  o's own value for k, or undefined: for an object as it came from the server (JSON);
//   bare(o):    a copy of o with nothing inherited, so o[k] is safe from then on: the page makes one of each
//               label-keyed object it gets (app.js: keyed) and starts its own tallies from bare();
//   and a Map where the page builds an index itself (dayIndex below).
const own = (o, k) => o != null && Object.prototype.hasOwnProperty.call(o, k) ? o[k] : undefined;
const bare = o => { const out = Object.create(null); if (o) for (const k of Object.keys(o)) Object.defineProperty(out, k, {value: o[k], writable: true, enumerable: true, configurable: true}); return out; };
// Each group's visits by day, built once per season log (the page gets a new log with each load): a whole season's
// range or calendar looks a day up instead of reading every visit again for each day. A list changed in place
// (another list, or another length) is indexed again.
const DAYIX = new WeakMap();
function dayIndex(log) {
  const had = DAYIX.get(log), keys = Object.keys(log);
  if (had && had.lists.length === keys.length && had.lists.every(([g, vs, n]) => own(log, g) === vs && vs.length === n)) return had.days;
  const days = new Map();
  for (const g of keys) for (const v of own(log, g) || []) { const d = v[0].slice(0, 10); let r = days.get(d); if (!r) days.set(d, r = new Map()); if (!r.has(g)) r.set(g, []); r.get(g).push(v); }
  DAYIX.set(log, {lists: keys.map(g => [g, own(log, g), (own(log, g) || []).length]), days});
  return days;
}
// ------------------------------------------------------------------ every photo of one visit (the photo viewer; the app's
// visitPhotos.ts has the same rules). A card stands for a visit: v, its season log row, and g, its group. Its photos are
// those counted in it: a sighting of one of the group's animals, in its time, at one of its cameras.
const groupLabels = (g, DEER_KINDS) => g === "deer_all" ? DEER_KINDS : [g.startsWith("label:") ? g.slice(6) : g];
// the second after a time as the server writes them ("2026-11-14T00:24:00", no zone): its lists end before their "to"
const nextSecond = ts => new Date(Date.parse(ts + "Z") + 1000).toISOString().slice(0, 19);
const visitQuery = v => "from=" + encodeURIComponent(v[0]) + "&to=" + encodeURIComponent(nextSecond(v[1])) + "&cameras=" + encodeURIComponent(v[3]) + "&limit=10000";
const GUESSES = ["model", "zero-shot"];
// the server's sightings (GET /api/v1/sightings) as photos, oldest first: [{id, t, cam, labels: [{label, count, conf,
// checked}]}]. labels: only these animals (null: any). A row without a photo this viewer may open, or without a time,
// is left out
function visitPhotos(rows, labels) {
  const by = new Map();
  for (const r of Array.isArray(rows) ? rows : []) {
    if (!r || !Number.isInteger(r.photo_id) || r.photo_id <= 0 || typeof r.ts !== "string" || isNaN(Date.parse(r.ts)) || typeof r.label !== "string" || !r.label) continue;
    if (labels && !labels.includes(r.label)) continue;
    let p = by.get(r.photo_id); if (!p) by.set(r.photo_id, p = {id: r.photo_id, t: r.ts, cam: String(r.camera || ""), labels: []});
    if (p.labels.some(x => x.label === r.label)) continue;
    p.labels.push({label: r.label, count: Number.isInteger(r.count) && r.count > 0 ? r.count : 1, conf: Number.isFinite(r.confidence) ? r.confidence : 0, checked: typeof r.id_source === "string" && !GUESSES.includes(r.id_source)});
  }
  return [...by.values()].sort(byTime);
}
const byTime = (a, b) => a.t < b.t ? -1 : a.t > b.t ? 1 : a.id - b.id;
// the list, asked for again after the photo on screen (own) was fixed: the server has it as another animal now, or as
// none, so it's put back with what was picked, at its own time (own.t when no row has it)
function withFixed(photos, rows, own) {
  const p = visitPhotos(rows, null).find(x => x.id === own.id);
  if (p) Object.assign(own, {t: p.t, cam: p.cam});
  return photos.filter(x => x.id !== own.id).concat(own).sort(byTime);
}
// one photo's animals after a fix: kind (one of them; null: all of them) is label now; count: how many, if said. "Not an
// animal", a person or a vehicle: that animal goes
function fixedLabels(had, kind, label, count) {
  const gone = had.filter(x => !kind || x.label === kind), left = had.filter(x => kind && x.label !== kind);
  if (["none", "person", "vehicle"].includes(label)) return left;
  const n = count || gone.reduce((s, x) => s + x.count, 0) || 1, same = left.find(x => x.label === label);
  return left.filter(x => x !== same).concat({label, count: n + (same ? same.count : 0), conf: 1, checked: true});
}
// the kinds of deer in a visit's photos, in their usual order: ["buck", "doe"]
const kindsIn = (photos, DEER_KINDS) => DEER_KINDS.filter(k => photos.some(p => p.labels.some(x => x.label === k)));
// the part of a long strip of small pictures that's in view, with a few beside it: [first, one past the last]
const inView = (left, width, step, n, extra) => [Math.max(0, Math.floor(left / step) - extra), Math.min(n, Math.ceil((left + width) / step) + extra)];
// a group's visits starting on day d, oldest first
const onDay = (log, g, d) => { const r = dayIndex(log).get(d); return (r && r.get(g)) || []; };
// The Season log's ranges next to its calendar (the app's the same). It always opens on "14" (Last 14 days); the
// others are a click away, and a link can name one (?range=30, ?range=season, ?range=custom&from=…&to=…).
const RANGES = [["7", "Last 7 days"], ["14", "Last 14 days"], ["30", "Last 30 days"], ["season", "Whole season"], ["custom", "Custom"]];
const isDay = v => typeof v === "string" && /^\d{4}-\d\d-\d\d$/.test(v) && !isNaN(Date.parse(v));
// the last n days up to today, newest first
function lastDays(today, n) {
  const [y, m, d] = today.split("-").map(Number), out = [];
  for (let i = 0; i < n; i++) out.push(new Date(Date.UTC(y, m - 1, d - i)).toISOString().slice(0, 10));
  return out;
}
// the days from `from` to `to`, both included, newest first
function daysBetween(from, to) {
  const a = Date.parse(from), b = Date.parse(to);
  if (isNaN(a) || isNaN(b) || b < a) return [];
  return lastDays(to, Math.round((b - a) / 864e5) + 1);
}
// a range's first and last day {from, to}: N days to today; the whole season from its start (or the log's first day, if
// later) to today (or its last day, if later); Custom from the log's first day on, earlier seasons too, and in order
// (swapped if the start is after the end). season: the season's first day (S.season_start)
function rangeSpan(r, today, first, last, custom, season) {
  const end = last && last > today ? last : today, start = first && first < end ? first : end;
  if (r === "season") return {from: season && season > start && season <= end ? season : start, to: end};
  if (r === "custom") {
    const c = custom || {}; let f = isDay(c.from) ? c.from : lastDays(today, 14)[13], t = isDay(c.to) ? c.to : today;
    if (f > t) [f, t] = [t, f];
    return {from: f < start ? start : f > end ? end : f, to: t > end ? end : t < start ? start : t};
  }
  const n = +r || 14; return {from: lastDays(today, n)[n - 1], to: today};
}
// "Nov 3 – Nov 16"; the years too when the span isn't all in this year; one day once
function fmtSpan(from, to, today) {
  const yrs = from.slice(0, 4) !== to.slice(0, 4) || to.slice(0, 4) !== today.slice(0, 4);
  const one = d => { const t = new Date(d + "T00:00:00Z"); return MONTHS[t.getUTCMonth()].slice(0, 3) + " " + t.getUTCDate() + (yrs ? ", " + t.getUTCFullYear() : ""); };
  return from === to ? one(to) : one(from) + " – " + one(to);
}
// the range in a sentence: "the last 7 days", "the whole season", "these days"
const rangeWords = r => r === "season" ? "the whole season" : r === "custom" ? "these days" : "the last " + r + " days";
// what an address asks for (URLSearchParams): the calendar (?view=calendar) or a range; anything else: Last 14 days
function parseView(q) {
  if (q.get("view") === "calendar") return {view: "calendar", range: "14", custom: {}};
  const r = RANGES.some(x => x[0] === q.get("range")) ? q.get("range") : "14";
  const custom = r === "custom" ? {from: isDay(q.get("from")) ? q.get("from") : undefined, to: isDay(q.get("to")) ? q.get("to") : undefined} : {};
  return {view: "range", range: r, custom};
}
// the address's query for a view
const viewQuery = (view, r, span) => view === "calendar" ? {view: "calendar"} : r === "custom" && span ? {range: r, from: span.from, to: span.to} : {range: r};
const RANGE = {RANGES, lastDays, daysBetween, rangeSpan, fmtSpan, rangeWords, parseView, viewQuery};
// The Season log's month calendar. A month is an index, year * 12 + month (0 = January), so the year boundary is
// plain arithmetic; days are "YYYY-MM-DD" strings (the server's wall-clock days).
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const monthOf = d => +d.slice(0, 4) * 12 + (+d.slice(5, 7) - 1);
const monthName = m => MONTHS[m % 12] + " " + Math.floor(m / 12);
const dayIso = (m, dd) => Math.floor(m / 12) + "-" + String(m % 12 + 1).padStart(2, "0") + "-" + String(dd).padStart(2, "0");
// the months the selectors offer: from the first photo's month to this month (or a later photo's, a camera clock set
// ahead); later months can't be picked. withData: the set of months with photos.
function calRange(first, last, todayIso) {
  const min = monthOf(first), max = Math.max(monthOf(todayIso), monthOf(last || first));
  return {min: Math.min(min, max), max};
}
// one month as Monday-first weeks: 7 days each, null outside the month
function monthWeeks(m) {
  const y = Math.floor(m / 12), mo = m % 12, n = new Date(Date.UTC(y, mo + 1, 0)).getUTCDate();
  const lead = (new Date(Date.UTC(y, mo, 1)).getUTCDay() + 6) % 7, cells = [];
  for (let i = 0; i < lead; i++) cells.push(null);
  for (let dd = 1; dd <= n; dd++) cells.push(dayIso(m, dd));
  while (cells.length % 7) cells.push(null);
  const weeks = []; for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}
// the day the panel opens on in month m: today, if it's in m and has photos; else the latest day in m with photos;
// else the latest day in m (up to today) the cameras covered; else none. photoDays: the days with any animal's
// visit; covered: the days with camera hours. {day, auto: "today" | "latest" | ""}
function startDay(m, todayIso, photoDays, covered) {
  const inM = d => monthOf(d) === m && d <= todayIso;
  if (inM(todayIso) && photoDays.has(todayIso)) return {day: todayIso, auto: "today"};
  const ps = [...photoDays].filter(inM).sort();
  if (ps.length) return {day: ps[ps.length - 1], auto: "latest"};
  const cs = [...covered].filter(inM).sort();
  return cs.length ? {day: cs[cs.length - 1], auto: ""} : {day: null, auto: ""};
}
const CAL = {MONTHS, monthOf, monthName, dayIso, calRange, monthWeeks, startDay};
// Time zones: the US ones first, by the names people use, then every zone. zoneOptions gives the <option>s (and
// <optgroup>s) for a <select>; a zone in both lists is marked selected in the first only.
const US_ZONES = [["America/New_York", "Eastern (New York)"], ["America/Chicago", "Central (Chicago)"],
  ["America/Denver", "Mountain (Denver)"], ["America/Phoenix", "Arizona (no daylight saving)"],
  ["America/Los_Angeles", "Pacific (Los Angeles)"], ["America/Anchorage", "Alaska"], ["Pacific/Honolulu", "Hawaii"]];
function zoneOptions(zones, selected, esc) {
  const us = US_ZONES.filter(([z]) => zones.includes(z));
  const inUs = us.some(([z]) => z === selected);
  const opt = (z, t, sel) => '<option value="' + esc(z) + '"' + (sel ? " selected" : "") + ">" + esc(t) + "</option>";
  return (us.length ? '<optgroup label="United States">' + us.map(([z, t]) => opt(z, t, z === selected)).join("") + "</optgroup>" : "")
    + '<optgroup label="All time zones">' + zones.map(z => opt(z, z.replace(/_/g, " "), !inUs && z === selected)).join("") + "</optgroup>";
}
// The admin pairing as text, for setting up on the same phone that has the app (a phone can't scan its own screen):
// steps, then the same data the QR code holds, which the app reads from a pasted message. null without a QR code.
function pairingText(p) {
  if (!p || !p.kind || !p.token || !p.url) return null;
  const d = {v: p.v, kind: p.kind, url: p.url, token: p.token, role: p.role || "admin"};
  if (p.fp) d.fp = p.fp;
  return "To connect my phone to my CheapHunter Forecast server: open CheapHunter, tap Forecast "
    + "(if it's connected to a server already, tap Server at the top right or in the ☰ menu there), then Someone sent me a key, "
    + "and paste this whole message. It holds the admin access key: never send it to anyone else.\n\n" + JSON.stringify(d);
}
// The forecast in plain words: the best-sit cards and the week grid's bubble both use these, so they say the same thing
// (the CheapHunter app matches them). r: the odds compared with a usual stretch of shooting light (2.6 = 2.6 times as
// likely). No "×2.6": a whole number of times from 1.75 up, plain words below that.
function oddsWords(r) {
  if (!(r > 0)) return "much worse than usual";
  if (r >= 1.75) return Math.round(r) + " times better than usual";
  if (r >= 1.15) return "better than usual";
  if (r > 0.87) return "about usual";
  if (r >= 0.6) return "a bit worse than usual";
  if (r >= 0.35) return "about half as good as usual";
  return "much worse than usual";
}
// the week grid's color band (1 dark blue .. 5 red, app.js's qOfRatio) as a lead-in: "Best time: 3 times better than usual"
function oddsLead(q, r) {
  const w = oddsWords(r);
  if (q >= 5) return "Best time: " + w;
  if (q === 4) return "Good time: " + w;
  if (q <= 2) return "Slow: " + w;
  return w.charAt(0).toUpperCase() + w.slice(1);
}
// one hour's weather (the forecast's hour: temp_f, cloud_pct, precip_in, wind_mph) as short pieces:
// ["27°F", "cloudy", "light wind"]. No air pressure: the forecast model doesn't use it.
function weatherWords(fh) {
  if (!fh || fh.temp_f == null) return [];
  const out = [Math.round(fh.temp_f) + "°F"];
  if (fh.precip_in != null && fh.precip_in >= 0.01) out.push(fh.temp_f <= 32 ? "snow" : "rain");
  else if (fh.cloud_pct != null) out.push(fh.cloud_pct >= 70 ? "cloudy" : fh.cloud_pct >= 30 ? "partly cloudy" : "clear");
  if (fh.wind_mph != null) out.push(fh.wind_mph < 4 ? "calm" : fh.wind_mph < 12 ? "light wind" : fh.wind_mph < 20 ? "breezy" : "windy");
  return out;
}
// "7–8 AM", "11 AM–12 PM": the clock hour h (0-23) to the next one; or len hours on ("5–7 PM" for 17, 2). len counts
// only when it's the one other argument, so list.map(hourSpan) still gives one-hour spans (map passes 3 arguments)
function hourSpan(h, len) {
  const n = (h + (arguments.length === 2 && len > 0 ? len : 1)) % 24, ap = x => (x < 12 ? "AM" : "PM"), c = x => (x % 12) || 12;
  return ap(h) === ap(n) ? c(h) + "–" + c(n) + " " + ap(n) : c(h) + " " + ap(h) + "–" + c(n) + " " + ap(n);
}
// the admin access key, kept by the owner: a small text file made in the browser, or a printed page. Nothing is
// sent anywhere and nothing is logged; the printed view is removed again once printing is done.
const KEY_TIP = "Keep this somewhere safe, like a password manager, and don't share it: anyone with it can sign in to your server as the owner.";
function keyText(tok, where) {
  return "CheapHunter Forecast: admin access key\n\nKey: " + tok + "\nServer: " + where + "\n\n" + KEY_TIP + "\n";
}
function saveKeyFile(tok, where) {
  const url = URL.createObjectURL(new Blob([keyText(tok, where)], {type: "text/plain"}));
  const a = document.createElement("a"); a.href = url; a.download = "cheaphunter-forecast-admin-key.txt";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function printKey(tok, where) {
  const old = document.getElementById("keyprint"); if (old) old.remove();
  const d = document.createElement("div"); d.id = "keyprint";
  d.innerHTML = "<h1>CheapHunter Forecast</h1><h2>Admin access key</h2><p class=\"k\">" + esc(tok) + "</p><p>Server: " + esc(where) + "</p><p>" + esc(KEY_TIP) + "</p>";
  document.body.appendChild(d); document.body.classList.add("printkey");
  const done = () => { document.body.classList.remove("printkey"); d.remove(); window.removeEventListener("afterprint", done); };
  window.addEventListener("afterprint", done);
  window.print();
}
// the link on a best-sit card, by the hour the sit starts (h, 0-23) and its day (days from today: 0 today, 1 tomorrow;
// later days by their short name, dayName): "See this morning ›" for a 7am sit today, "See tomorrow morning ›",
// "See Saturday evening ›". Night sits (with night hours shown) get "See these hours ›", "See tomorrow ›", "See Saturday ›".
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];   // Monday first, as app.js dow()
function sitLink(h, days, dayName) {
  const part = h >= 4 && h < 11 ? "morning" : h >= 11 && h < 15 ? "afternoon" : h >= 15 && h < 20 ? "evening" : "";
  const day = !days ? "" : days === 1 ? "tomorrow" : String(dayName || "that day");
  return "See " + (!day ? (part ? "this " + part : "these hours") : day + (part ? " " + part : "")) + " \u203a";
}
// how often an animal comes, in one unit everywhere: visits a day, as the season log counts visits. x: visits a day;
// noun: what's counted ("visit", "deer visit"). 3 -> "3 visits a day", 2.6 -> "about 3 visits a day", 0.5 -> "about 1
// visit every 2 days", 0.01 -> "less than 1 visit a month". The CheapHunter app says the same (plainWords.ts perDay).
function perDay(x, noun) {
  const w = noun || "visit", many = w + "s", v = Number(x) || 0;
  if (v <= 0) return "no " + many + " yet";
  if (v >= 0.95) { const n = Math.round(v), about = Math.abs(v - n) >= 0.05 ? "about " : "";
    return about + n.toLocaleString("en-US") + " " + (n === 1 ? w : many) + " a day"; }
  const k = Math.round(1 / v);
  return k > 31 ? "less than 1 " + w + " a month" : k < 2 ? "about 1 " + w + " a day" : "about 1 " + w + " every " + k + " days";
}
// the same, short, for a table cell or a bar: "2.4", "0.3", "<0.1" (the heading says "visits a day")
const perDayShort = x => { const v = Number(x) || 0; return v <= 0 ? "" : v >= 10 ? String(Math.round(v)) : v < 0.05 ? "<0.1" : (Math.round(v * 10) / 10).toFixed(1); };
// an animal's name in a sentence: "Probably deer", "2 deer at once". The picker's "All deer" (a card with a buck and
// a doe in one visit) and "Any deer" are just "deer"; "Bird (other)" is "bird".
const animalNoun = name => String(name || "").replace(/\s*\(.*\)$/, "").replace(/^(Any|All) /i, "").toLowerCase();
const animalNouns = w => /(deer|elk|moose|sheep)$/.test(w) ? w : /(s|x|z|ch|sh)$/.test(w) ? w + "es" : /[^aeiou]y$/.test(w) ? w.slice(0, -1) + "ies" : w + "s";
root.chfPlain = {animalNoun, animalWord, chipsThatFit, animalNouns, pairingText, US_ZONES, zoneOptions, urlMessage, dayCaption, dayUnits, onDay, groupLabels, visitQuery, visitPhotos, withFixed, fixedLabels, kindsIn, inView, RANGE, CAL, showIfHidden, GUIDE, copyText, selectText, copyButton, footer, heroArt, heroLine,
  oddsWords, oddsLead, weatherWords, hourSpan, saveKeyFile, printKey, keyText, sitLink, DAYS, perDay, perDayShort, own, bare};
})(typeof window !== "undefined" ? window : globalThis);
