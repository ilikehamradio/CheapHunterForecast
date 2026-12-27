// What the cameras saw, as plain counts (a server that sends `odds`; without it the best-sit cards show): how often
// deer came by time of day, every visit of the last 14 days, and the coming week's weather and light. The same rules
// as the CheapHunter app's deerTimes.ts: whatever arrives, only a count, a time or a day that makes sense is shown, and
// a percentage is always the plain share of the count under it, never a forecast.
(function (root) {
"use strict";
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const H = 3600e3, DAY = 24 * H, DAYN = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], MO = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const whole = (v, lo, hi) => typeof v === "number" && Number.isInteger(v) && v >= lo && v <= hi ? v : null;
const num = (v, lo, hi) => typeof v === "number" && v >= lo && v <= hi ? v : null;
// a server's local date or time as wall-clock UTC millis (as everywhere in app.js); null for Feb 30 or hour 25
function at(s) {
  const m = typeof s === "string" ? /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::\d{2})?)?/.exec(s) : null; if (!m) return null;
  const h = +(m[4] || 0), n = +(m[5] || 0), t = Date.UTC(+m[1], +m[2] - 1, +m[3], h, n), d = new Date(t);
  return d.getUTCMonth() === +m[2] - 1 && d.getUTCDate() === +m[3] && h < 24 && n < 60 ? t : null;
}
const time = v => typeof v === "string" && v.length >= 16 ? at(v) : null, isoDay = t => new Date(t).toISOString().slice(0, 10);
const longDay = t => { const d = new Date(t); return DAYN[d.getUTCDay()] + ", " + MO[d.getUTCMonth()] + " " + d.getUTCDate(); };
const clock = t => { const d = new Date(t), h = d.getUTCHours(); return ((h % 12) || 12) + ":" + String(d.getUTCMinutes()).padStart(2, "0") + (h < 12 ? " AM" : " PM"); };
// "6:30–8:30 AM"; "11 AM–1 PM" across noon
const span = (a, b) => { const [x, y] = [a, b].map(t => clock(t).replace(":00", "").split(" ")); return x[0] + (x[1] === y[1] ? "" : " " + x[1]) + "–" + y.join(" "); };
// a sentence from the server on one line, never a screen of text; "" for anything without words
function sentence(v, max) {
  const t = typeof v === "string" ? v.replace(/\s+/g, " ").trim() : ""; max = max || 300;
  return !/[\p{L}\p{N}]/u.test(t) ? "" : t.length > max ? t.slice(0, max - 1).trimEnd() + "…" : t;
}
// the animal in a sentence: "deer", "buck", "turkey", "animal"
const noun = name => { const n = String(name || "").trim().toLowerCase(); return !n || /^any( animal)?$/.test(n) ? "animal" : /deer/.test(n) ? "deer" : n; };
const has = m => !!m && typeof m.odds === "object" && m.odds !== null && !Array.isArray(m.odds);
const PARTS = [["morning", "Morning", "mornings"], ["evening", "Evening", "evenings"]];
// the parts of the day with a count that makes sense, the most often first
function parts(odds) {
  const out = [];
  for (const [id, name, unit] of PARTS) {
    const p = odds && odds[id]; if (!p || typeof p !== "object") continue;
    const days = whole(p.days, 1, 999), hits = whole(p.hits, 0, days || 0), a = time(p.start), b = time(p.end);
    if (days === null || hits === null || a === null || b === null || b <= a || b - a > 6 * H) continue;
    const low = whole(p.low, 0, 100), high = whole(p.high, 0, 100), trend = p.trend === "up" || p.trend === "down" ? p.trend : "";
    out.push({id, name, time: span(a, b), share: Math.round(100 * hits / days), count: hits + " of " + days + " " + unit, trend,
      behind: [sentence(p.basis), trend ? sentence(p.trend_basis) : "", low !== null && high !== null && low < high ? "It could be anywhere from " + low + "% to " + high + "% over the long run." : ""].filter(Boolean),
      pid: whole(p.property_id, 0, Number.MAX_SAFE_INTEGER), property: sentence(p.property, 120)});
  }
  return out.sort((x, y) => y.share - x.share);
}
// the hours between the two, in a small line of its own: far longer than 2 hours, so their % would say too much
function midday(odds, name) {
  const p = odds && odds.midday, days = whole(p && p.days, 1, 999), hits = whole(p && p.hits, 0, days || 0);
  return days === null || hits === null ? "" : "Midday: " + noun(name) + " on " + hits + " of " + days + (days === 1 ? " day" : " days");
}
// hours of the day without a camera, from the hours one ran ([[from, to], ...]); null when the server doesn't say
function gaps(running) {
  if (!Array.isArray(running)) return null;
  const on = running.filter(x => Array.isArray(x) && num(x[0], 0, 24) !== null && num(x[1], 0, 24) !== null && x[1] > x[0]).sort((x, y) => x[0] - y[0]);
  if (running.length && !on.length) return null;   // all junk: not "no camera"
  const out = []; let t = 0;
  for (const [a, b] of on) { if (a > t) out.push([t, a]); t = Math.max(t, b); }
  if (t < 24) out.push([t, 24]);
  return out;
}
// the last 14 days for the chart, newest first; null when the server doesn't send them (an older one, or a share key
// that may not see when animals came). Visits this close (hours) go on another line of the row, so each one shows
const CLOSE = 0.95, hourOf = t => (t % DAY) / H;
function chart(raw, name) {
  if (!Array.isArray(raw)) return null;
  const by = new Map();
  for (const r of raw) {
    const day = r && typeof r === "object" ? at(r.date) : null; if (day === null) continue;
    const date = isoDay(day); if (by.has(date)) continue;
    const on = v => { const t = time(v); return t !== null && isoDay(t) === date ? t : null; };
    const a = on(r.light_start), b = on(r.light_end), light = a !== null && b !== null && b > a ? [hourOf(a), hourOf(b)] : null;
    const visits = (Array.isArray(r.visits) ? r.visits : []).map(v => ({t: on(v && v.ts), d: v && v.daylight})).filter(v => v.t !== null)
      .map(v => { const h = hourOf(v.t); return {t: v.t, h, day: typeof v.d === "boolean" ? v.d : !!light && h >= light[0] && h <= light[1]}; }).sort((x, y) => x.h - y.h);
    const last = [-9, -9, -9];   // the row's three lines: the middle one first
    const dots = visits.map(v => { let k = last.findIndex(h => v.h - h >= CLOSE); if (k < 0) k = last.indexOf(Math.min(...last)); last[k] = v.h;
      return {left: 100 * v.h / 24, lane: [0, -1, 1][k], day: v.day}; });
    const off = gaps(r.running), none = !dots.length && !!off && off.length === 1 && off[0][0] === 0 && off[0][1] === 24, lit = visits.filter(v => v.day);
    by.set(date, {date, none, dots, light, off: none ? [] : off || [], label: DAYN[new Date(day).getUTCDay()] + " " + new Date(day).getUTCDate(),
      said: longDay(day) + ": " + (none ? "no camera running" : dots.length ? dots.length + " " + noun(name) + (dots.length === 1 ? " visit, " : " visits, ")
        + (lit.length ? lit.length + " in daylight (" + lit.map(v => clock(v.t)).join(", ") + ")" : "none in daylight") : "no " + noun(name) + " seen")});
  }
  const out = [...by.values()].sort((x, y) => x.date < y.date ? 1 : -1).slice(0, 14);
  // the newest day's last hours may only be still to come, or not sent yet: not "no camera"
  if (out[0]) out[0].off = out[0].off.filter(x => x[1] < 24);
  out.forEach(d => { if (d.off.length) d.said += ", a camera ran only part of the day"; });
  return out.length ? out : null;
}
const empty = (days, name) => days.some(d => d.dots.length) ? "" : days.every(d => d.none) ? "No camera ran in the last 14 days." : "No " + noun(name) + " on the cameras in the last 14 days.";
function summary(days, name) {
  const all = days.flatMap(d => d.dots), off = days.filter(d => d.none).length;
  return all.length + " " + noun(name) + (all.length === 1 ? " visit" : " visits") + " in the last 14 days, " + all.filter(x => x.day).length + " of them in daylight."
    + (off ? " No camera ran on " + off + (off === 1 ? " day." : " days.") : "");
}
const lastDaylight = v => { const t = time(v && v.ts); return t === null ? "" : longDay(t) + ", " + clock(t); };
const POINTS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
function wind(d) {
  const mph = num(d.wind_mph != null ? d.wind_mph : d.wind, 0, 250); if (mph === null) return ""; if (Math.round(mph) === 0) return "calm";
  const deg = num(d.wind_dir, 0, 360), dir = deg !== null ? POINTS[Math.round(deg / 45) % 8] : typeof d.wind_dir === "string" && /^[NSEW]{1,3}$/i.test(d.wind_dir.trim()) ? d.wind_dir.trim().toUpperCase() : "";
  return "wind " + (dir ? dir + " " : "") + Math.round(mph) + " mph";
}
function temp(d) {
  const f = v => num(v, -100, 150), one = f(d.temp), a = f(d.temp_low) ?? one, b = f(d.temp_high) ?? one, lo = a ?? b, hi = b ?? a; if (lo === null) return "";
  const x = Math.round(Math.min(lo, hi)), y = Math.round(Math.max(lo, hi)); return x === y ? x + "°F" : x + (x < 0 ? " to " : "–") + y + "°F";
}
// the coming days in order: weather, wind and shooting light only. Real days from today on, one a date, 7 at most
function week(raw, now) {
  const by = new Map();
  for (const d of Array.isArray(raw) ? raw : []) {
    const day = d && typeof d === "object" ? at(d.date) : null; if (day === null) continue;
    const date = isoDay(day); if (date < isoDay(now) || by.has(date)) continue;
    const a = time(d.light_start), b = time(d.light_end);
    const lit = a !== null && b !== null && b > a && isoDay(a) === date && isoDay(b) === date;
    by.set(date, {date, t: at(date), day: longDay(day), light: lit ? clock(a) + " – " + clock(b) : "", span: lit ? [hourOf(a), hourOf(b)] : null,
      weather: [temp(d), sentence(d.sky, 24).toLowerCase(), wind(d)].filter(Boolean).join(" · "), flag: sentence(d.flag, 80), ...("rank" in d ? {rank: whole(d.rank, 1, 99)} : {})});
  }
  return [...by.values()].sort((x, y) => x.t - y.t).slice(0, 7);
}
// whether there's an order to switch to: a server that ranks the days (an older one doesn't)
const canRank = rows => rows.length > 1 && rows.some(r => r.rank !== undefined);
// best first: by the server's rank, then date, days without one last, numbered from 1 among the days shown; null: no day
// stands out (no ranks, or all the same)
function bestFirst(rows) {
  const ranks = rows.map(r => r.rank).filter(x => x != null); if (new Set(ranks).size < 2) return null;
  return rows.map(r => ({...r, rank: r.rank == null ? null : 1 + ranks.filter(x => x < r.rank).length})).sort((a, b) => (a.rank ?? 999) - (b.rank ?? 999) || a.t - b.t);
}
// the clock hours with shooting light in them; 6 AM to 6 PM when the light isn't known
const litHours = span => [...Array(24).keys()].filter(h => h + 1 > (span || [6])[0] && h < (span || [0, 18])[1]), hourName = h => ((h % 12) || 12) + (h < 12 ? " AM" : " PM");
// deer by hour over the last 3 weeks, for a day's daylight hours; null when the server doesn't send them.
// top: at least three quarters of the busiest hour's share (small counts can't tell those apart)
function hours(raw, span) {
  if (!Array.isArray(raw)) return null;
  const by = new Map();
  for (const x of raw) { const h = whole(x && x.hour, 0, 23), days = whole(x && x.days, 1, 999), hits = whole(x && x.hits, 0, days || 0); if (h !== null && days !== null && hits !== null && !by.has(h)) by.set(h, [hits, days]); }
  const list = litHours(span); if (!list.some(h => by.has(h))) return null;
  const share = h => by.has(h) ? by.get(h)[0] / by.get(h)[1] : 0, most = Math.max(...list.map(share));
  return list.map(h => { const c = by.get(h); return {hour: h, label: hourName(h), count: c ? c[0] + " of " + c[1] + (c[1] === 1 ? " day" : " days") : "no camera", bar: most ? 100 * share(h) / most : 0, top: most > 0 && share(h) >= 0.75 * most}; });
}
// a day's weather hour by hour through its shooting light, and its moon, from the forecast's own hours
function weather(raw, date, span) {
  const by = new Map(), words = root.chfPlain.weatherWords;
  for (const x of Array.isArray(raw) ? raw : []) { const t = time(x && x.ts); if (t !== null && isoDay(t) === date && !by.has(new Date(t).getUTCHours())) by.set(new Date(t).getUTCHours(), x); }
  return litHours(span).flatMap(h => { const x = by.get(h); if (!x) return [];
    const w = words({temp_f: num(x.temp_f, -100, 150), precip_in: num(x.precip_in, 0, 50), cloud_pct: num(x.cloud_pct, 0, 100), wind_mph: null}) || [], r = {label: hourName(h), temp: w[0] || "", sky: w[1] || "", wind: wind(x).replace(/^wind /, "")};
    return r.temp || r.wind ? [r] : []; });
}
const moon = (raw, date) => { for (const x of Array.isArray(raw) ? raw : []) if (x && typeof x.ts === "string" && x.ts.startsWith(date)) { const m = sentence(x.moon, 40); if (m) return m.toLowerCase(); } return ""; };
const reason = m => sentence(m && m.odds_reason, 600) || "Not enough days with a camera running to count yet.";
const through = v => { const t = at(v); return t === null ? "" : "Counted from photos through " + MO[new Date(t).getUTCMonth()] + " " + new Date(t).getUTCDate() + "."; };
// ------------------------------------------------------------------ drawn (everything from the server is escaped)
const title = name => "When " + (/deer|buck|doe|fawn/i.test(name || "") ? "deer" : "animals") + " are moving" + (name ? " · " + name : "");
const timesTitle = name => { const n = noun(name); return n.charAt(0).toUpperCase() + n.slice(1) + " times, last 14 days"; };
const ARROW = {down: "M5 1v9M1.5 6.5 5 10l3.5-3.5", up: "M5 11V2M1.5 5.5 5 2l3.5 3.5"};
// one row a part of the day (data-part); open: the one whose words show under it
function movingHtml(m, rows, open, multi, name) {
  const note = sentence(m.odds_note), mid = midday(m.odds, name);
  return (note ? '<p class="mvnote">' + esc(note) + "</p>" : "") + (rows.length ? rows.map(r => '<div class="mvpart" data-id="' + r.id + '"><button type="button" class="mv" data-part="' + r.id + '" aria-expanded="' + (open === r.id) + '">'
    + '<span class="mvbody"><span class="mvwhen"><b>' + r.name + '</b><span class="mvsub"> ·</span></span> <span class="mvwhen mvsub">' + r.time + "</span>" + (multi && r.property ? '<span class="mvsmall">' + esc(r.property) + "</span>" : "")
    + (r.trend ? '<span class="mvsmall"><svg width="10" height="12" viewBox="0 0 10 12" aria-hidden="true"><path d="' + ARROW[r.trend] + '"/></svg> ' + r.trend + " from before</span>" : "") + "</span>"
    + '<span class="mvnum"><b>' + r.share + "%</b><span>" + r.count + '</span></span><span class="mvgo' + (open === r.id ? " up" : "") + '" aria-hidden="true">›</span></button>'
    + (open === r.id ? '<div class="mvbehind" role="status">' + (r.behind.length ? r.behind : [r.count + " had a visit in these hours."]).map(t => "<p>" + esc(t) + "</p>").join("") + "</div>" : "") + "</div>").join("")
    : '<p class="mvreason">' + esc(reason(m)) + "</p>") + (mid ? '<p class="mvmid">' + esc(mid) + "</p>" : "");
}
// the chart: a line a day (data-dt: its date), midnight to midnight; solid dot = daylight, small ring = night
function chartHtml(days, name, last) {
  const none = empty(days, name), pos = x => (+x.toFixed(3)) + "%";
  return (none ? '<p class="dtempty">' + esc(none) + "</p>" : '<div class="dtplot"><p class="vh">' + esc(summary(days, name)) + '</p><div class="dtaxis" aria-hidden="true">'
    + [[0, "12a"], [25, "6a"], [50, "noon"], [75, "6p"], [100, "12a"]].map(([x, t]) => '<span class="x' + x + '" style="left:' + x + '%">' + t + "</span>").join("") + "</div>"
    + days.map(d => '<button type="button" class="dtrow" data-id="dt' + d.date + '" data-dt="' + d.date + '" aria-label="' + esc(d.said) + '. See this day"><span class="dtday">' + d.label + '</span><span class="dttrack">'
      + (d.none ? '<span class="dtnone"><span>no camera running</span></span>' : (d.light ? '<span class="dtlight" style="left:' + pos(100 * d.light[0] / 24) + ";width:" + pos(100 * (d.light[1] - d.light[0]) / 24) + '"></span>' : "")
        + d.off.map(x => '<i class="dtoff" style="left:' + pos(100 * x[0] / 24) + ";width:" + pos(100 * (x[1] - x[0]) / 24) + '"></i>').join("")
        + [0, 25, 50, 75, 100].map(x => '<i class="dtline" style="left:' + x + '%"></i>').join("")
        + d.dots.map(x => '<i class="dtdot' + (x.day ? " lit" : "") + '" style="left:' + pos(x.left) + ";top:calc(50% + " + x.lane * 9 + 'px)"></i>').join("")) + "</span></button>").join("")
    + '<div class="dtkey" aria-hidden="true"><span><i class="dtdot lit"></i>in daylight</span><span><i class="dtdot"></i>at night</span><span><i class="dtsw"></i>shooting light</span>' + (days.some(d => d.off.length) ? '<span><i class="dtsw dtoff"></i>no camera</span>' : "") + "</div></div>")
    + (last ? '<p class="dtlast">Last ' + esc(noun(name)) + " in daylight: <b>" + esc(last) + "</b></p>" : "");
}
// the coming days: a row is one button (data-wd: its date) that opens that day. order: "best" or by day (the switch,
// data-order, only with a server that ranks them)
function weekHtml(days, order) {
  const can = canRank(days), best = can && order === "best", ranked = best ? bestFirst(days) : null, rows = ranked || days;
  return (can ? '<div class="dayorder" role="group" aria-label="Order of the days">' + [["day", "By day"], ["best", "Best first"]].map(([k, t]) => '<button type="button" data-order="' + k + '" aria-pressed="' + ((k === "best") === best) + '">' + t + "</button>").join("") + "</div>" : "")
    + (best ? '<p class="waguess" role="status">' + (ranked ? "A rough guess from the weather, moon and time of year." : "No day stands out") + "</p>" : "")
    + (rows.some(r => r.light) ? '<p class="wahead" aria-hidden="true">Shooting light</p>' : "") + rows.map(r => '<button type="button" data-wd="' + r.date + '" class="wa">' + (ranked && r.rank ? '<span class="warank"><span class="vh">Number </span>' + r.rank + "</span>" : "") + '<span class="wabody"><span class="watop"><b>' + r.day + "</b> " + (r.light ? '<span class="walight"><span class="vh">Shooting light </span>' + r.light + "</span>" : "") + "</span>"
      + (r.weather ? '<span class="mvsmall">' + esc(r.weather) + "</span>" : "") + (r.flag ? '<span class="mvsmall waflag">' + esc(r.flag) + "</span>" : "") + '</span><span class="wago" aria-hidden="true">›</span></button>').join("");
}
// one of them opened: its light, weather, moon (and feeder), deer by hour as counts, the weather hour by hour. x: {prev,
// next: the days beside it, moon, weather, hours, feeder}
function dayHtml(d, x, name) {
  const n = noun(name), fact = (k, t) => t ? "<div><dt>" + k + "</dt><dd>" + esc(t) + "</dd></div>" : "", top = (x.hours || []).some(h => h.top);
  return '<div class="dtop"><h3 class="dtitle">' + d.day + '</h3><button type="button" class="btn dclose" id="wdclose" aria-label="Close, back to the 7 days">✕ Close</button></div>'
    + '<div class="dnav"><button type="button" class="btn" id="wdprev"' + (x.prev ? ' aria-label="Day before: ' + x.prev.day + '">‹ ' + x.prev.day : " disabled>‹ Prev") + '</button><button type="button" class="btn" id="wdnext"' + (x.next ? ' aria-label="Day after: ' + x.next.day + '">' + x.next.day + " ›" : " disabled>Next ›") + "</button></div>"
    + '<dl class="dffacts">' + fact("Shooting light", d.light) + fact("Weather", d.weather) + fact("Moon", x.moon) + fact("Feeder", x.feeder) + "</dl>"
    + (x.hours ? '<h4 class="dfsub">' + esc(n.charAt(0).toUpperCase() + n.slice(1)) + " by hour, last 3 weeks</h4>" + (!top ? "<p>No " + esc(n) + " in these hours.</p>" : '<ul class="dfhours">' + x.hours.map(h => "<li" + (h.top ? ' class="top"' : "") + '><span class="dfh">' + h.label
      + '</span><span class="dfbar" aria-hidden="true"><i style="width:' + (+h.bar.toFixed(2)) + '%"></i></span><span class="dfn">' + h.count + "</span></li>").join("") + "</ul>") : "")
    + (x.weather.length ? '<h4 class="dfsub">Weather by hour</h4><table class="dfwx"><thead class="vh"><tr><th>Hour</th><th>Temperature</th><th>Sky</th><th>Wind</th></tr></thead><tbody>' + x.weather.map(w => '<tr><th scope="row">' + w.label + "</th><td>" + esc(w.temp) + "</td><td>" + esc(w.sky) + "</td><td>" + esc(w.wind) + "</td></tr>").join("") + "</tbody></table>" : "");
}
root.chfTimes = {has, parts, midday, chart, empty, summary, lastDaylight, week, reason, through, title, timesTitle, movingHtml, chartHtml, weekHtml, canRank, bestFirst, hours, weather, moon, dayHtml, noun};
})(typeof window !== "undefined" ? window : globalThis);
