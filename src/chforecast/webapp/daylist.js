// The coming days under Best sits, one line each (a server that sends `days`; without it the cards show): each day's
// best 2 hours, the weather, and on the right the chance with its margin. "By day" or "Best first". The same rules as
// the CheapHunter app's dayList.ts: whatever arrives, only a real day with a real % becomes a number on the page.
(function (root) {
"use strict";
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const H = 3600e3, MON = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], MO = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const whole = (v, lo, hi) => typeof v === "number" && Number.isInteger(v) && v >= lo && v <= hi ? v : null;
// a server's local time as wall-clock UTC millis (as everywhere in app.js); null for Feb 30, hour 25 or no time at all
function at(s) {
  const m = typeof s === "string" ? /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::\d{2})?)?/.exec(s) : null; if (!m) return null;
  const h = +(m[4] || 0), n = +(m[5] || 0), t = Date.UTC(+m[1], +m[2] - 1, +m[3], h, n), d = new Date(t);
  return d.getUTCMonth() === +m[2] - 1 && d.getUTCDate() === +m[3] && h < 24 && n < 60 ? t : null;
}
const isoDay = t => new Date(t).toISOString().slice(0, 10);
const dayName = t => { const d = new Date(t); return MON[d.getUTCDay()] + ", " + MO[d.getUTCMonth()] + " " + d.getUTCDate(); };
// "6:30–8:30 AM"; "11 AM–1 PM" across noon
function times(a, b) {
  const p = t => { const d = new Date(t), h = d.getUTCHours(), n = d.getUTCMinutes(); return [((h % 12) || 12) + (n ? ":" + String(n).padStart(2, "0") : ""), h < 12 ? " AM" : " PM"]; };
  const x = p(a), y = p(b); return x[0] + (x[1] === y[1] ? "" : x[1]) + "–" + y.join("");
}
// a sentence from the server on one line, never a screen of text; "" for anything without words
function sentence(v, max) {
  const t = typeof v === "string" ? v.replace(/\s+/g, " ").trim() : ""; max = max || 300;
  return !/[\p{L}\p{N}]/u.test(t) ? "" : t.length > max ? t.slice(0, max - 1).trimEnd() + "…" : t;
}
function weather(d) {
  const num = (v, lo, hi) => typeof v === "number" && v >= lo && v <= hi ? v : null, t = num(d.temp, -100, 150), w = num(d.wind, 0, 250);
  return [t === null ? "" : Math.round(t) + "°F", sentence(d.sky, 24).toLowerCase(), w === null ? "" : w < 4 ? "calm" : w < 12 ? "light wind" : w < 20 ? "breezy" : "windy"].filter(Boolean).join(" · ");
}
// what the % and its margin mean, for the opened day: "35%, give or take 15%. That means somewhere from 20% to 50%."
const spelled = (p, m) => m === null ? "" : p + "%, give or take " + m + "%. That means somewhere from " + Math.max(1, p - m) + "% to " + Math.min(99, p + m) + "%.";
// the best window in the other half of the day, for the opened day: "Evening, 3:30–5:30 PM: 5%, give or take 8%"; ""
// when it isn't a real window of the same day with a real % and margin, or is already over
function otherLine(o, start, now) {
  if (!o || typeof o !== "object") return "";
  const a = at(o.start), b = at(o.end), p = whole(o.pct, 1, 99), m = whole(o.margin, 1, 98);
  if (a === null || b === null || p === null || m === null || a === start || b <= a || b - a > 4 * H || isoDay(a) !== isoDay(start) || b <= now) return "";
  return (a > start ? "Evening, " : "Morning, ") + times(a, b) + ": " + p + "%, give or take " + m + "%";
}
// the days to show, in date order: real ones only, one a date, 7 at most, none whose 2 hours are over.
// null: this server doesn't send `days` (an older one), so the cards show
function lines(raw, now) {
  if (!Array.isArray(raw)) return null;
  const by = new Map(), sent = new Map();
  for (const d of raw) {
    if (!d || typeof d !== "object") continue;
    const start = at(d.start); if (start === null) continue;
    const date = isoDay(start);
    // the day it says it is and the day its hours are on: when they differ, neither can be trusted
    if (typeof d.date === "string" && d.date !== date) continue;
    let end = at(d.end); if (end === null || end <= start || end - start > 4 * H) end = start + 2 * H;
    if (end <= now || by.has(date)) continue;
    const pct = whole(d.pct, 1, 99), mar = whole(d.margin, 1, 98);
    sent.set(date, pct === null ? null : whole(d.rank, 1, 99));
    by.set(date, {date, start, end, day: dayName(start), time: times(start, end), weather: weather(d), pct, margin: pct === null || mar === null ? "" : "give or take " + mar + "%",
      rank: null, opened: pct === null ? "" : [spelled(pct, mar), sentence(d.basis)].filter(Boolean).join(" "), other: pct === null ? "" : otherLine(d.other, start, now), pid: whole(d.property_id, 0, Number.MAX_SAFE_INTEGER), property: sentence(d.property, 120)});
  }
  const out = [...by.values()].sort((a, b) => a.start - b.start).slice(0, 7);
  // the server's own ranks; worked out here from the % when one is missing, or the best day is already over
  const w = out.filter(x => x.pct !== null), r = w.map(x => sent.get(x.date)), good = r.every(x => x !== null) && r.includes(1);
  w.forEach((x, i) => { x.rank = good ? r[i] : 1 + w.filter(y => y.pct > x.pct).length; });
  return out;
}
const inOrder = (rows, order) => order === "best" ? [...rows].sort((a, b) => (a.rank || 999) - (b.rank || 999) || a.start - b.start) : rows;
// why there's no %, said once in place of the rows; "" when there's a % to show
const reason = (m, rows) => sentence(m && m.days_reason, 600) || (rows.length && rows.every(r => r.pct === null) ? "No % for the coming days yet. The server didn’t say why." : "");
const through = v => { const t = at(v); if (t === null) return ""; const d = new Date(t); return "Counting photos through " + MO[d.getUTCMonth()] + " " + d.getUTCDate() + "."; };
function means(name) {
  const n = String(name || "").trim().toLowerCase();
  return "The chance " + (!n || /^any( animal)?$/.test(n) ? "an animal" : /deer/.test(n) ? "a deer" : (/^[aeiou]/.test(n) ? "an " : "a ") + n) + " comes by a camera in those 2 hours.";
}
// the list under its heading. A row is one button (data-day: its date) that opens that day. flat: the dates without
// hours to open (the 7th in the evening, no weather yet); told: the one of them whose words are open under its row
function html(m, rows, order, name, multi, flat, told) {
  flat = flat || new Set();
  const why = reason(m, rows); if (why) return '<p class="note daysreason">' + esc(why) + "</p>";
  if (!rows.length) return '<p class="note">No shooting-light hours left this week.</p>';
  const note = sentence(m.days_note), thru = through(m.days_through);
  return (rows.length > 1 ? '<div class="dayorder" role="group" aria-label="Order of the days">' + [["day", "By day"], ["best", "Best first"]].map(([k, t]) =>
      '<button type="button" data-order="' + k + '" aria-pressed="' + (order === k) + '">' + t + "</button>").join("") + "</div>" : "")
    + (note ? '<p class="daysnote">' + esc(note) + "</p>" : "")
    + '<ul class="days">' + inOrder(rows, order).map(r => '<li data-id="' + r.date + '"><button type="button" class="dl" data-day="' + r.date + '"' + (flat.has(r.date) ? ' aria-expanded="' + (told === r.date) + '"' : "") + ">"
      + (order === "best" && r.rank !== null ? '<span class="dlrank"><span class="vh">Number </span>' + r.rank + "</span>" : "")
      + '<span class="dlbody"><span class="dlwhen"><span class="dlpart"><b>' + r.day + '</b><span class="dltime"> ·</span></span> <span class="dlpart dltime">' + r.time + "</span></span>"
      + (r.weather ? '<span class="dlsub">' + esc(r.weather) + "</span>" : "") + (multi && r.property ? '<span class="dlsub">' + esc(r.property) + "</span>" : "") + "</span>"
      + '<span class="dlchance">' + (r.pct !== null ? "<b>" + r.pct + '%</b><span class="vh"> chance</span>' + (r.margin ? '<span class="dlmargin">' + r.margin + "</span>" : "") : '<span class="dlmargin">no %</span>')
      + '</span><span class="dlgo' + (flat.has(r.date) ? told === r.date ? " up" : " down" : "") + '" aria-hidden="true">›</span></button>'
      + (told === r.date && flat.has(r.date) ? '<p class="dltold" role="status">' + esc((r.opened ? r.opened + " " : "") + "Its hour by hour isn’t in yet.") + (r.other ? '<span class="dlother">' + esc(r.other) + "</span>" : "") + "</p>" : "") + "</li>").join("") + "</ul>"
    + '<p class="note daysfoot"><span>' + esc(means(name)) + "</span>" + (thru ? "<span>" + esc(thru) + "</span>" : "") + "</p>";
}
root.chfDays = {lines, inOrder, reason, through, means, html, sentence};
})(typeof window !== "undefined" ? window : globalThis);
