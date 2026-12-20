// CheapHunter Forecast web app. Plain JS, no build step, no external requests.
// The report views are a port of the DeerCam report (reference/deercam/report.py), fed live from the server.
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
const clock = t => { const d = new Date(t); const h = d.getUTCHours(), m = d.getUTCMinutes(); return ((h % 12) || 12) + ":" + pad(m) + (h < 12 ? " am" : " pm"); };
const longTime = s => { const t = pt(s); return fmtDay(t) + " · " + clock(t); };

// ------------------------------------------------------------------ server
async function api(path, opts) {
  opts = opts || {};
  const r = await fetch(path, {method: opts.method || "GET", credentials: "same-origin",
    headers: opts.body !== undefined ? {"Content-Type": "application/json"} : {},
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined});
  if (r.status === 401) { showLogin(); throw new Error("signed out"); }
  if (!r.ok) { let m = r.status + " " + r.statusText; try { const j = await r.json(); m = j.detail ? (typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail)) : m; } catch (e) { /* not json */ } throw new Error(m); }
  return r.status === 204 ? null : r.json();
}
const thumb = pid => "web/api/photos/" + pid + "/thumb";
const full = pid => "web/api/photos/" + pid;

let S = null, F = null, ST = null, CFG = null;
let animal = store.get("animal"), night = store.get("night") === "1", selDay = null;
const galleryShown = {};

// "now" in the server's time zone, as wall-clock UTC millis
function nowT() {
  const tz = (S && S.tz) || undefined;
  const p = {}; new Intl.DateTimeFormat("en-US", {timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit",
    day: "2-digit", hour: "2-digit", minute: "2-digit"}).formatToParts(new Date()).forEach(x => p[x.type] = x.value);
  return Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour % 24, +p.minute);
}
const today = () => { const n = nowT(); return n - n % DAY; };

// ------------------------------------------------------------------ helpers from the season data
const day = d => (S.days[d] || [0, null, null, null, null, null, null, null, ""]);
function sunOf(t) { const d = day(iso(t)); if (!d[6]) return null; return [pt(iso(t) + "T" + d[6]), pt(iso(t) + "T" + d[7])]; }
function shoot(t) { // the clock hour t..t+1 is inside sunrise-30 min .. sunset+30 min (by its middle)
  const s = sunOf(t); const mid = t + 30 * 60e3; const h = new Date(t).getUTCHours();
  if (!s) return h >= 6 && h < 18; return mid >= s[0] - 30 * 60e3 && mid <= s[1] + 30 * 60e3; }
let PEOPLE = [];
const AF = () => (S.feeder && S.feeder.enabled && S.feeder.times && S.feeder.times.length) ? S.feeder : null;
const AUTO = () => AF() && AF().since ? pt(AF().since + "T00:00") : null;
const DROPS = () => AF() ? AF().times.map(x => { const [h, m] = x.split(":").map(Number); return h * 60 + (m || 0); }).sort((a, b) => a - b) : [];
const dropHour = t => AF() && (AUTO() === null || t >= AUTO() - DAY) && DROPS().some(m => Math.floor(m / 60) === new Date(t).getUTCHours());
const dropTxt = () => DROPS().map(m => ampm(Math.floor(m / 60)).replace(/(am|pm)$/, (m % 60 ? ":" + pad(m % 60) : "") + "$1")).join(" · ");
function rate(r) { return r >= 1.5 ? ["much better than usual", "r5"] : r >= 1.15 ? ["better than usual", "r4"] : r > 0.87 ? ["about usual", "r3"] :
  r > 0.67 ? ["worse than usual", "r2"] : ["much worse than usual", "r1"]; }
const qOfRatio = r => r < 0.6 ? 1 : r < 0.87 ? 2 : r < 1.15 ? 3 : r < 2 ? 4 : 5;
const camName = c => { const x = S.cameras.find(k => k.camera === c); return x ? x.name : c; };
const checked = src => src !== "model" && src !== "zero-shot";
const groupsAll = () => { const g = S.groups.slice(); if (F && F.animals) Object.keys(F.animals).forEach(k => { if (!g.includes(k)) g.push(k); }); return g; };
const nameOf = g => (S.names[g] || (F && F.animals[g] && F.animals[g].name) || g);

// ------------------------------------------------------------------ animal picker
function picker() {
  const all = groupsAll(), main = all.filter(g => ["buck", "doe", "deer_all"].includes(g)), more = all.filter(g => !main.includes(g));
  return '<div class="seg" role="group" aria-label="Animal">' + main.map(g => '<button type="button" data-a="' + g + '" aria-pressed="' + (g === animal) + '">' + esc(nameOf(g)) + "</button>").join("")
    + (more.length ? '<select id="more" aria-label="Other animals"><option value="">More…</option>' + more.map(g => '<option value="' + g + '"' + (g === animal ? " selected" : "") + ">" + esc(nameOf(g)) + "</option>").join("") + "</select>" : "") + "</div>";
}
function bindPicker(root) {
  root.querySelectorAll("[data-a]").forEach(b => b.onclick = () => setAnimal(b.dataset.a));
  const m = root.querySelector("#more"); if (m) m.onchange = () => { if (m.value) setAnimal(m.value); };
}
function setAnimal(a) { animal = a; store.set("animal", a); renderReport(); }

// ------------------------------------------------------------------ today
function renderToday() {
  const n = nowT(), td = today(), s = sunOf(td), d = day(iso(td));
  const last = S.last ? pt(S.last + "T12:00") : null, stale = last === null ? null : Math.floor((td - last) / DAY);
  let h = '<div class="sbar"><div class="pick">' + picker() + "</div>"
    + '<div class="stat"><div class="k">Today</div><div class="v">' + fmtDay(td) + '</div><div class="s">' + (s ? "Sunrise " + clock(s[0]) + " · sunset " + clock(s[1]) : "set LAT/LON for sun times") + "</div></div>"
    + (s ? '<div class="stat"><div class="k">Shooting light (approx.)</div><div class="v">' + clock(s[0] - 30 * 60e3) + " – " + clock(s[1] + 30 * 60e3) + '</div><div class="s">verify with your state</div></div>' : "")
    + '<div class="stat"><div class="k">Moon</div><div class="v">' + esc(d[8] || "") + '</div><div class="s">tonight</div></div>';
  if (DROPS().length) {
    const mins = Math.floor((n - td) / 60e3); let nx = DROPS().find(m => m > mins); if (nx === undefined) nx = DROPS()[0] + 1440;
    const dm = nx - mins;
    h += '<div class="stat"><div class="k">Feeder</div><div class="v">' + dropTxt() + '</div><div class="s">' + (AF().seconds ? AF().seconds + " s bursts · " : "") + "next drop in " + (dm >= 60 ? Math.floor(dm / 60) + " h " : "") + (dm % 60) + " min</div></div>";
  }
  h += '<div class="stat"><div class="k">Newest photo</div><div class="v">' + (last === null ? "none yet" : fmtDay(last)) + '</div><div class="s">'
    + (stale === null ? "" : stale > 3 ? stale + " days old: pull the cards to update" : "up to date") + "</div></div></div>";
  $("today").innerHTML = h; bindPicker($("today"));
}

// ------------------------------------------------------------------ this week
function wxText(t) {
  const fh = F && F._hours && F._hours[hkey(t)]; if (!fh || fh.temp_f == null) return "";
  const prev = F._hours[hkey(t - 3 * H)]; let pr = "";
  if (fh.pressure_inhg != null) { pr = ", " + fh.pressure_inhg.toFixed(2) + " inHg";
    if (prev && prev.pressure_inhg != null) { const dd = fh.pressure_inhg - prev.pressure_inhg; pr += dd <= -0.03 ? " falling" : dd >= 0.03 ? " rising" : " steady"; } }
  return Math.round(fh.temp_f) + "°F" + pr + (fh.wind_mph != null ? ", wind " + Math.round(fh.wind_mph) + " mph" : "")
    + (fh.precip_in != null ? (fh.precip_in >= 0.01 ? ", rain" : fh.cloud_pct != null && fh.cloud_pct >= 70 ? ", overcast" : fh.cloud_pct != null && fh.cloud_pct < 30 ? ", clear" : ", dry") : "");
}
function renderWeek() {
  const m = F && F.animals ? F.animals[animal] : null, td = today(), n = nowT();
  if (!m || !m.hours || !m.hours.length) {
    $("best").innerHTML = '<p class="note">' + (!m ? "Not enough " + esc(nameOf(animal).toLowerCase()) + " visits to forecast yet (it takes about a dozen). The season log below still shows every one."
      : "No weather forecast yet, so no odds for the coming week (set LAT/LON and keep WEATHER_ENABLED on).") + "</p>";
    $("weekgrid").innerHTML = ""; $("weeklegend").innerHTML = ""; return;
  }
  const P = {}; m.hours.forEach(x => P[x.ts.slice(0, 13)] = x.p);
  const u = m.usual, u2 = 1 - (1 - u) * (1 - u), hrs = [];
  for (let d = 0; d < 7; d++) for (let h = 0; h < 24; h++) {
    const t = td + d * DAY + h * H, p = P[hkey(t)];
    hrs.push({t, p: p === undefined ? null : p, ok: shoot(t) && shoot(t + H), past: t + H <= n});
  }
  const cand = [];
  for (let i = 0; i + 1 < hrs.length; i++) { const a = hrs[i], b = hrs[i + 1];
    if (a.past || a.p === null || b.p === null || (!night && !(a.ok && b.ok))) continue; cand.push([1 - (1 - a.p) * (1 - b.p), i]); }
  cand.sort((x, y) => y[0] - x[0]); const used = new Set(), top = [];
  for (const [p, i] of cand) { if (used.has(i) || used.has(i + 1) || used.has(i - 1)) continue; used.add(i); used.add(i + 1); top.push([p, i]); if (top.length >= 3) break; }
  $("best").innerHTML = "<h3>Best sits for " + esc(nameOf(animal).toLowerCase()) + '</h3><div class="sits">' + (top.map(([p, i], k) => {
    const x = hrs[i], h = new Date(x.t).getUTCHours(), r = p / u2, [w, cls] = rate(r);
    return '<div class="sit ' + cls + '"><div class="rank">' + (k + 1) + '</div><div><div class="when">' + fmtDay(x.t) + " · " + ampm(h) + "–" + ampm((h + 2) % 24) + "</div>"
      + '<div class="rt">' + w + " <b>×" + r.toFixed(1) + "</b>" + ((dropHour(x.t) || dropHour(x.t + H)) ? ' <span class="dnote">▼ feeder drops ' + ampm(dropHour(x.t) ? h : (h + 1) % 24) + "</span>" : "")
      + '</div><div class="wx">about ' + Math.round(100 * p) + "% chance of a visit · " + esc(wxText(x.t) || "typical weather") + "</div></div></div>";
  }).join("") || '<p class="note">No shooting-light hours left this week.</p>') + "</div>";
  const best = new Set(top.flatMap(([, i]) => [i, i + 1]));
  let g = '<table class="wk"><thead><tr><th></th>' + [...Array(24).keys()].map(h => "<th" + (dropHour(td + h * H) ? ' class="drop" title="Feeder drops at ' + ampm(h) + '"' : "") + ">" + (h % 3 === 0 ? ampm(h) : "") + (dropHour(td + h * H) ? '<i class="dmark">▼</i>' : "") + "</th>").join("")
    + '<th class="dsum">Day</th><th class="dsum">Weather</th></tr></thead><tbody>';
  for (let d = 0; d < 7; d++) {
    const row = hrs.slice(d * 24, d * 24 + 24), okH = row.filter(x => (night || x.ok) && x.p !== null);
    const e = okH.reduce((s, x) => s + x.p, 0), ue = u * Math.max(1, okH.length), [dw, dc] = rate(e / ue), w = day(iso(row[0].t));
    g += '<tr><th class="rh">' + (d === 0 ? "Today" : fmtDay(row[0].t)) + "</th>";
    row.forEach((x, j) => { const idx = d * 24 + j, h = new Date(x.t).getUTCHours();
      if (x.p === null) { g += '<td class="hq0' + (x.past ? " past" : "") + '" title="' + esc(fmtDay(x.t) + " " + ampm(h) + (x.past ? ": past" : ": no forecast")) + '"></td>'; return; }
      const r = x.p / u, q = qOfRatio(r);
      g += '<td class="hq' + q + (x.ok || night ? "" : " off") + (x.past ? " past" : "") + (best.has(idx) ? " pk" : "") + '" title="' + esc(fmtDay(x.t) + " " + ampm(h) + ": " + rate(r)[0] + " (×" + r.toFixed(1) + "), about " + Math.round(100 * x.p) + "% · " + (x.ok ? "" : "outside shooting light · ") + (wxText(x.t) || "typical weather")) + '"></td>'; });
    g += '<td class="dsum">' + (okH.length ? '<span class="tag ' + dc + '">' + dw.replace(" than usual", "") + "</span>" : "") + '</td><td class="dsum wxs">' + (w[1] != null ? w[2] + "–" + w[1] + "°F" + (w[3] >= 6 ? " · wind " + w[3] : "") + (w[4] >= 0.05 ? " · rain " + w[4] + "″" : "") : "") + "</td></tr>";
  }
  $("weekgrid").innerHTML = g + "</tbody></table>";
  $("weeklegend").innerHTML = (DROPS().length ? '<span><i class="dmark">▼</i> feeder drop (' + dropTxt() + ")</span>" : "") + "<span>Compared with a usual hour of shooting light: <b>cold</b></span>"
    + [[1, "much worse"], [2, "worse"], [3, "usual"], [4, "better"], [5, "×2 or more"]].map(([q, l]) => '<i class="hq' + q + '">' + l + "</i>").join("") + "<span><b>hot</b></span>"
    + "<span>Outlined = best sits. Faded = outside shooting light. Hover a square for details.</span>";
}

// ------------------------------------------------------------------ season log
function logIndex() { const byDay = {}; for (const v of (S.log[animal] || [])) { const d = v[0].slice(0, 10); (byDay[d] = byDay[d] || []).push(v); } return byDay; }
function renderLog() {
  const V = S.log[animal] || [];
  if (!S.first) { $("logsum").innerHTML = ""; $("cal").innerHTML = '<p class="note">No photos processed yet.</p>'; $("daycard").innerHTML = ""; return; }
  const byDay = logIndex();
  const t0 = pt(S.first + "T00:00"), t1 = Math.max(pt(S.last + "T00:00"), ...Object.keys(byDay).map(d => pt(d + "T00:00")));
  const start = t0 - dow(t0) * DAY, end = t1 + (6 - dow(t1)) * DAY;
  const pdays = {}; for (const e of PEOPLE) { const d = iso(e); (pdays[d] = pdays[d] || []).push(e); }
  const mx = Math.max(1, ...Object.values(byDay).map(x => x.length));
  let covDays = 0, seen = 0; const weeks = [];
  for (let w = start; w <= end; w += 7 * DAY) { let c = 0, cd = 0;
    for (let k = 0; k < 7; k++) { const d = iso(w + k * DAY); if (day(d)[0] >= 12) { cd++; c += (byDay[d] || []).length; } } weeks.push([w, c, cd]); }
  Object.keys(S.days).forEach(d => { if (S.days[d][0] > 0) { covDays++; if (byDay[d]) seen++; } });
  const bw = weeks.filter(x => x[2] >= 4).sort((a, b) => b[1] / b[2] - a[1] / a[2])[0];
  $("logsum").innerHTML = "<b>" + V.length + "</b> " + esc(nameOf(animal).toLowerCase()) + " visits, on <b>" + seen + "</b> of " + covDays + " camera days"
    + (bw && bw[1] ? " · busiest week: <b>" + fmtDay(bw[0]) + "</b> (" + (bw[1] / bw[2]).toFixed(1) + " a day)" : "");
  let h = '<table class="cal"><thead><tr><th></th>' + MON.map(x => "<th>" + x + "</th>").join("") + '<th class="wavg">a day</th></tr></thead><tbody>';
  let lastM = -1;
  for (const [w, c, cd] of weeks) { const m = new Date(w + 3 * DAY).getUTCMonth(); h += '<tr><th class="mh">' + (m !== lastM ? MO[m] : "") + "</th>"; lastM = m;
    for (let k = 0; k < 7; k++) { const t = w + k * DAY, d = iso(t), cov = day(d)[0], n = (byDay[d] || []).length;
      const q = n ? Math.max(1, Math.min(5, Math.ceil(5 * n / mx))) : 0, future = t > today(), cls = future ? "fut" : cov === 0 ? "nocov" : "hq" + q;
      h += '<td class="cd ' + cls + (d === selDay ? " sel" : "") + '" data-d="' + d + '" tabindex="0" title="' + esc(fmtDay(t) + ": " + (cov ? n + " visit" + (n === 1 ? "" : "s") + (cov < 24 ? " (" + cov + " h of camera)" : "") : "no camera running")) + '">'
        + '<span class="dn">' + new Date(t).getUTCDate() + "</span>" + (n ? '<span class="cn">' + n + "</span>" : "") + (pdays[d] ? '<span class="pmark" title="People at the feeder">●</span>' : "") + "</td>"; }
    h += '<td class="wavg">' + (cd ? (c / cd).toFixed(1) : "") + "</td></tr>"; }
  h += "</tbody></table>";
  const lo = q => Math.floor(mx * (q - 1) / 5) + 1, keys = [];
  for (let q = 1; q <= 5; q++) { const a = lo(q), b = q < 5 ? lo(q + 1) - 1 : mx; if (b >= a) keys.push('<i class="hq' + q + '">' + (a === b ? a : a + "–" + b) + "</i>"); }
  h += '<div class="legend2"><span>Visits that day:</span>' + keys.join("") + "<span>· blue = few, red = most</span></div>";
  $("cal").innerHTML = h;
  $("cal").querySelectorAll("td.cd").forEach(td => { const go = () => { if (td.classList.contains("fut")) return; selDay = td.dataset.d; renderLog(); };
    td.onclick = go; td.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } }; });
  if (!selDay || !S.days[selDay]) { const ds = Object.keys(byDay).sort(); selDay = ds.length ? ds[ds.length - 1] : S.last;
    $("cal").querySelectorAll("td.cd").forEach(td => td.classList.toggle("sel", td.dataset.d === selDay)); }
  renderDay(selDay, byDay, pdays);
}
function shotHtml(v, cap, list) {
  const badge = checked(v[6]) ? '<em class="badge ok">checked</em>' : '<em class="badge guess">model guess ' + Math.round(100 * v[5]) + "%</em>";
  list.push({pid: v[4], cap: cap.replace(/<[^>]+>/g, " ")});
  return '<a class="shot" href="' + full(v[4]) + '" data-i="' + (list.length - 1) + '"><img loading="lazy" src="' + thumb(v[4]) + '" alt="">' + badge + "<span>" + cap + "</span></a>";
}
function bindShots(root, list) { root.querySelectorAll("a.shot[data-i]").forEach(a => a.onclick = e => { e.preventDefault(); openBox(list, +a.dataset.i); }); }
function renderDay(d, byDay, pdays) {
  const t = pt(d + "T00:00"), vs = (byDay[d] || []).slice().sort((a, b) => a[0] < b[0] ? -1 : 1), w = day(d), cov = w[0], s = sunOf(t);
  const per = [...Array(24)].map(() => 0); vs.forEach(v => per[+v[0].slice(11, 13)]++); const mx = Math.max(1, ...per);
  const others = S.groups.filter(g => g !== animal && g !== "deer_all" && !(animal === "deer_all" && ["buck", "doe", "fawn", "deer"].includes(g)))
    .map(g => [g, (S.log[g] || []).filter(v => v[0].startsWith(d)).length]).filter(x => x[1]).sort((a, b) => b[1] - a[1]);
  const auto = AUTO(), fedDay = AF() && (auto === null || t >= auto);
  let h = '<div class="dayhead"><h3>' + fmtDay(t) + '</h3><div class="note">' + (cov ? (cov < 24 ? "Camera ran " + cov + " of 24 hours" : "Camera ran all day") : "No camera running")
    + (w[1] != null ? " · " + w[2] + "–" + w[1] + "°F" + (w[3] != null ? " · wind to " + w[3] + " mph" : "") + (w[4] ? " · rain " + w[4] + "″" : "") + (w[5] != null ? " · " + (w[5] < 30 ? "clear" : w[5] < 70 ? "partly cloudy" : "overcast") : "") : "")
    + " · " + esc(w[8]) + (s ? " · sunrise " + clock(s[0]) + ", sunset " + clock(s[1]) : "") + "</div>"
    + (pdays[d] ? '<div class="note"><span class="pmark">●</span> People at the feeder: ' + pdays[d].map(clock).join(", ") + "</div>" : "") + "</div>";
  h += '<table class="hstrip"><tr>' + per.map((n, i) => '<td class="hq' + (n ? Math.max(1, Math.ceil(5 * n / mx)) : 0) + '" title="' + ampm(i) + ": " + n + " visit" + (n === 1 ? "" : "s") + (shoot(t + i * H) && shoot(t + i * H + H) ? "" : " (outside shooting light)") + '">' + (n || "") + "</td>").join("") + "</tr>"
    + '<tr class="lt">' + per.map((n, i) => "<td" + (shoot(t + i * H) && shoot(t + i * H + H) ? ' class="on"' : "") + "></td>").join("") + "</tr>"
    + '<tr class="hl">' + per.map((n, i) => "<td>" + (i % 3 === 0 ? ampm(i) : "") + (fedDay && dropHour(t + i * H) ? '<i class="dmark" title="Feeder drop">▼</i>' : "") + "</td>").join("") + "</tr></table>"
    + '<div class="legend2"><span>Visits that hour: fewer<span class="ramp">' + [1, 2, 3, 4, 5].map(q => '<i class="hq' + q + '"></i>').join("") + '</span>more ·</span><span class="ltkey"></span><span>shooting light</span>' + (fedDay ? '<span><i class="dmark">▼</i> feeder drop</span>' : "") + "</div>";
  if (others.length) h += '<div class="chips">' + others.map(([g, n]) => '<button type="button" class="chip" data-a="' + g + '">' + esc(nameOf(g)) + " " + n + "</button>").join("") + "</div>";
  const list = [];
  h += vs.length ? '<div class="gallery">' + vs.map(v => { const st = pt(v[0]), en = pt(v[1]);
    const cams = v[3].split(",").map(camName).join(" + ");
    const cap = clock(st) + (en - st >= 60e3 ? "–" + clock(en) : "") + (v[2] > 1 ? " · ×" + v[2] : "") + "<br><small>" + esc(cams) + "</small>";
    return shotHtml(v, cap, list); }).join("") + "</div>" : '<p class="note">No ' + esc(nameOf(animal).toLowerCase()) + " visits this day.</p>";
  $("daycard").innerHTML = h; $("daycard").querySelectorAll("[data-a]").forEach(b => b.onclick = () => setAnimal(b.dataset.a)); bindShots($("daycard"), list);
}

// ------------------------------------------------------------------ patterns
const NICE = {block: "Time", light: "Light", temp: "Air temp", moon: "Moon", since: "Since people were there"};
function pctTable(rows, cols, M, unit, legend) {
  const vmax = Math.max(0, ...M.flat()) || 1;
  let h = '<div class="scroll"><table class="pct"><thead><tr><th></th>' + cols.map(c => "<th>" + esc(c) + "</th>").join("") + "</tr></thead><tbody>";
  rows.forEach((name, i) => { const row = M[i], peak = Math.max(...row);
    h += '<tr><th class="rh">' + esc(name) + "</th>" + row.map(v => v <= 0 ? "<td></td>" : '<td class="hq' + Math.max(1, Math.min(5, Math.ceil(5 * v / vmax))) + (v === peak ? " pk" : "") + '">' + Math.round(v) + unit + "</td>").join("") + "</tr>"; });
  const steps = [1, 2, 3, 4, 5].map(q => '<span class="hq' + q + '">' + Math.round(vmax * (q - 1) / 5) + "–" + Math.round(vmax * q / 5) + unit + "</span>").join("");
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
    const chips = ups.slice(0, 5).map(([m, f, v]) => '<span class="chip up">▲ ' + esc(NICE[f] || f) + ": " + esc(v) + " ×" + m.toFixed(1) + "</span>").join("")
      + downs.slice(0, 4).map(([m, f, v]) => '<span class="chip down">▼ ' + esc(NICE[f] || f) + ": " + esc(v) + " ×" + m.toFixed(1) + "</span>").join("");
    let trend = "";
    if (a.season_per_day > 0) { const r = a.recent_per_day / a.season_per_day, word = r > 1.25 ? "busier than" : r < 0.8 ? "quieter than" : "about the same as";
      trend = '<p class="note">Last 2 weeks: ' + a.recent_per_day.toFixed(1) + " visit-hours a day, " + word + " the season average (" + a.season_per_day.toFixed(1) + ").</p>"; }
    return '<div class="fcard"><h4>' + esc(a.name) + ' <span class="count">' + a.n_visits + ' visit-hours</span></h4><div class="chips">' + (chips || '<span class="note">nothing stands out yet</span>') + "</div>" + trend + "</div>"; });
  return '<section><h3>What moves the odds</h3><p class="note">From the forecast model, compared with the average for each factor: ×2 = twice as likely, ×0.5 = half as likely. “Since people were there” counts from the last person the cameras saw, or a logged refill.</p><div class="fgrid">' + cards.join("") + "</div></section>";
}
function renderPatterns() {
  const T = S.tiles, tile = (v, k) => '<div class="tile"><div class="v">' + Number(v || 0).toLocaleString() + '</div><div class="k">' + k + "</div></div>";
  let h = '<h2>Patterns</h2><p class="note">The whole season at a glance: when each animal shows up and what conditions bring it in.</p><div class="tiles">'
    + tile(T.photos, "photos") + tile(T.visits, "animal visits") + tile(T.camera_days, "camera days")
    + (T.deer_all ? tile(T.deer_all, "deer visits") : "") + (T.buck ? tile(T.buck, "buck visits") : "") + (T.doe ? tile(T.doe, "doe visits") : "") + "</div>";
  if (S.summary.length) {
    h += '<section><h3>When to expect what</h3><p class="note">“Best” = highest visit rate per hour (or per day) the camera actually spent in that condition, so it isn’t fooled by how common the condition is. Buckets with less than a day of camera time are ignored.</p>'
      + '<div class="scroll"><table class="summary"><thead><tr><th>Animal</th><th>Visits</th><th>Days seen</th><th>Most at once</th><th>Best 2 h</th><th>Best light</th><th>Best temp</th><th>Best moon</th><th>Last seen</th></tr></thead><tbody>'
      + S.summary.map(r => "<tr><td>" + esc(r.name) + "</td><td>" + r.visits + "</td><td>" + r.days_seen + " (" + r.days_pct + "%)</td><td>" + r.most + "</td><td>" + hlab(r.best_2h[0]) + "–" + hlab(r.best_2h[1]) + "</td><td>" + esc(r.best_light || "–") + "</td><td>" + esc(r.best_temp || "–") + "</td><td>" + esc(r.best_moon || "–") + "</td><td>" + esc(longTime(r.last)) + "</td></tr>").join("")
      + "</tbody></table></div></section>";
    h += '<section><h3>Time of day</h3><p class="note">Percent of camera days with a visit starting in that hour. Example: 25% at 7a = on 1 of every 4 days, that animal showed up between 7 and 8 am. Bold = that animal’s best hour.</p>'
      + pctTable(S.groups.map(nameOf), [...Array(24).keys()].map(hlab), S.groups.map(g => S.tod[g]), "%", "share of days") + "</section>";
  }
  h += oddsHtml();
  $("patterns").innerHTML = h;
}

// ------------------------------------------------------------------ bucks and photos
function grouped(cats, series, tips) {
  const n = cats.length, m = series.length, Wd = Math.max(360, n * 40 + 60), Ht = 200, left = 44, top = 12, bottom = 34, ph = Ht - top - bottom;
  const vmax = Math.max(0, ...series.flatMap(s => s[2])) || 1, raw = vmax / 4, step = Math.pow(10, Math.floor(Math.log10(raw))),
    nice = 4 * Math.max(1, [1, 2, 5, 10].map(k => k * step).find(k => k >= raw)), gw = (Wd - left - 8) / n, bw = (gw - 4) / m;
  let o = '<svg viewBox="0 0 ' + Wd + " " + Ht + '" class="chart" role="img">';
  for (let k = 0; k < 5; k++) { const y = top + ph - ph * k / 4;
    o += '<line x1="' + left + '" x2="' + (Wd - 4) + '" y1="' + y + '" y2="' + y + '" class="grid"/><text x="' + (left - 6) + '" y="' + (y + 4) + '" class="tick" text-anchor="end">' + Math.round(nice * k / 4) + "</text>"; }
  cats.forEach((c, i) => { const gx = left + i * gw + 2;
    series.forEach(([, v, vs], j) => { if (vs[i]) { const bh = Math.max(1.5, ph * vs[i] / nice); o += '<rect x="' + (gx + j * bw).toFixed(1) + '" y="' + (top + ph - bh).toFixed(1) + '" width="' + (bw - 2).toFixed(1) + '" height="' + bh.toFixed(1) + '" rx="2" style="fill:var(' + v + ')"/>'; } });
    o += '<rect x="' + (left + i * gw).toFixed(1) + '" y="' + top + '" width="' + gw.toFixed(1) + '" height="' + ph + '" class="hit"><title>' + esc(tips[i]) + "</title></rect>";
    if (i % 2 === 0) o += '<text x="' + (left + i * gw + gw / 2).toFixed(1) + '" y="' + (Ht - bottom + 16) + '" class="tick" text-anchor="middle">' + esc(c) + "</text>"; });
  return '<div class="legend">' + series.map(([nm, v]) => '<span class="key"><i style="background:var(' + v + ')"></i>' + esc(nm) + "</span>").join("") + "</div>" + o + "</svg>";
}
function gallery(g, title, minProb, step) {
  const all = (S.log[g] || []).slice().reverse(), ok = all.filter(v => checked(v[6]) || v[5] >= minProb);
  if (!ok.length) return "";
  const shown = galleryShown[g] || step, list = [];
  const items = ok.slice(0, shown).map(v => { const st = pt(v[0]);
    return shotHtml(v, fmtDay(st) + " · " + clock(st) + (v[7] != null ? " · " + v[7] + "°F" : "") + (v[2] > 1 ? " · ×" + v[2] : ""), list); }).join("");
  const skipped = all.length - ok.length;
  return '<div data-gal="' + g + '"><h4 class="gal">' + esc(title) + '</h4><div class="gallery">' + items + "</div>"
    + (ok.length > shown ? '<p class="note">Newest ' + shown + " of " + ok.length + ' shown. <button type="button" class="btn more" data-more="' + g + '" data-step="' + step + '">Show more</button></p>' : "")
    + (skipped ? '<p class="note">' + skipped + " visit" + (skipped > 1 ? "s" : "") + " left out: no photo checked by eye or with model confidence of at least " + Math.round(minProb * 100) + "%.</p>" : "") + "</div>";
}
const galleryLists = {};
function bindGalleries(root) {
  root.querySelectorAll("[data-gal]").forEach(el => {
    const list = []; el.querySelectorAll("a.shot").forEach(a => { list.push({pid: +a.getAttribute("href").split("/").pop(), cap: a.querySelector("span").textContent}); });
    el.querySelectorAll("a.shot").forEach((a, i) => a.onclick = e => { e.preventDefault(); openBox(list, i); }); });
  root.querySelectorAll("[data-more]").forEach(b => b.onclick = () => { const g = b.dataset.more; galleryShown[g] = (galleryShown[g] || +b.dataset.step) + 4 * +b.dataset.step; renderGalleries(); });
}
function renderGalleries() {
  let h = "";
  if (S.log.buck) {
    h += "<h2>Bucks</h2>";
    if (S.bucks_does) h += '<h3>Bucks vs does</h3><p class="note">Days with a visit starting in each hour.</p><div class="card">' + grouped([...Array(24).keys()].map(hlab),
      [["Buck", "--series-1", S.bucks_does.buck], ["Doe", "--series-2", S.bucks_does.doe]], [...Array(24).keys()].map(i => ampm(i) + ": buck " + S.bucks_does.buck[i] + " days, doe " + S.bucks_does.doe[i] + " days")) + "</div>";
    h += gallery("buck", "Buck visits", 0.75, 28);
  }
  $("bucks").innerHTML = h; $("navbucks").hidden = !S.log.buck; bindGalleries($("bucks"));
  const common = ["deer_all", "buck", "doe", "deer", "other"], rare = S.groups.filter(g => !common.includes(g)).sort((a, b) => S.log[a].length - S.log[b].length);
  let p = '<h2>Photos</h2><p class="note">The less common visitors, rarest first. Every visit of every animal is in the season log above. Click a photo to enlarge it.</p>';
  p += rare.map(g => gallery(g, nameOf(g) + " visits", 0.75, 14)).join("") || '<p class="note">No photos yet.</p>';
  $("photos").innerHTML = p; bindGalleries($("photos"));
}
function renderCameras() {
  const cams = (ST && ST.cameras) || S.cameras;
  $("cameras").innerHTML = '<h2>Cameras</h2><p class="note">One folder per camera in the photo source. Rename them, add notes or fix their clocks in <a href="#settings">Settings</a>.</p>'
    + '<div class="scroll"><table class="summary"><thead><tr><th>Camera</th><th>Folder</th><th>Photos</th><th>Newest photo</th><th>Clock</th><th>Note</th></tr></thead><tbody>'
    + cams.map(c => { const k = S.cameras.find(x => x.camera === c.camera) || c; return "<tr><td>" + esc(k.name) + "</td><td><code>" + esc(c.camera) + "</code></td><td>" + (c.photos != null ? c.photos.toLocaleString() : "") + "</td><td>" + (c.last_photo ? esc(longTime(c.last_photo)) : "") + "</td><td>" + esc(clockName(k.clock)) + (k.offset_hours ? " " + (k.offset_hours > 0 ? "+" : "") + k.offset_hours + " h" : "") + "</td><td>" + esc(k.note || "") + "</td></tr>"; }).join("")
    + "</tbody></table></div>";
}
const clockName = c => ({local: "follows daylight saving", always_dst: "stays on daylight time", always_std: "stays on standard time"}[c] || c);
function renderMethod() {
  const gap = CFG ? CFG.visit_gap_minutes : 10;
  $("method").innerHTML = '<h2>How it works</h2><ul class="method">'
    + "<li>“This week” runs a model fitted on every hour the busiest camera ran" + (F && F.fit_hours ? " (" + F.fit_hours.toLocaleString() + " hours over " + F.fit_days + " days)" : "") + ". It weighs time of day, light, moon, air temperature and how long since people were at the spot (people the camera saw, plus refills you log). The page leads with “better/worse than usual” because the raw percentages are rough.</li>"
    + "<li>The season log shows only what the cameras recorded.</li>"
    + "<li>Each photo’s time comes from EXIF or the file name, corrected for each camera’s clock setting (Settings → Cameras).</li>"
    + "<li>Animals are found with MegaDetector, and each animal box is labeled by the species classifier; “checked” photos were confirmed by eye.</li>"
    + "<li>A visit is a run of photos of the same animal no more than " + gap + " minutes apart. “Most at once” is the most of that animal in one frame, a minimum head count.</li>"
    + "<li>Light: " + (S.location_set ? "sunrise/sunset ±1 h for the configured location." : "day/night from the camera’s IR mode; set LAT and LON to split out dawn and dusk.") + " Moon phase is computed from the date.</li>"
    + '<li>Weather is hourly model data from <a href="https://open-meteo.com/" rel="noopener">Open-Meteo</a> (CC BY 4.0), fetched by this server for a point rounded to ~10 km.</li>'
    + "<li>Rates divide visits by the camera time spent in each condition. With a few months of data, differences of a few tenths are noise.</li>"
    + "<li>Forecast only: this server never sends live alerts. Check your state’s rules on trail cameras, baiting and shooting hours.</li></ul>";
}

// ------------------------------------------------------------------ lightbox
let BOX = null;
function openBox(list, i) { BOX = {list, i}; showBox(); $("lightbox").hidden = false; }
function showBox() { const x = BOX.list[BOX.i], lb = $("lightbox"); lb.querySelector("img").src = full(x.pid);
  lb.querySelector(".cap").textContent = x.cap + "  (" + (BOX.i + 1) + " of " + BOX.list.length + ")";
  lb.querySelector(".prev").hidden = BOX.i === 0; lb.querySelector(".next").hidden = BOX.i === BOX.list.length - 1; }
function closeBox() { $("lightbox").hidden = true; $("lightbox").querySelector("img").removeAttribute("src"); BOX = null; }
function stepBox(d) { if (!BOX) return; const j = BOX.i + d; if (j >= 0 && j < BOX.list.length) { BOX.i = j; showBox(); } }
$("lightbox").querySelector(".x").onclick = closeBox; $("lightbox").querySelector(".prev").onclick = () => stepBox(-1);
$("lightbox").querySelector(".next").onclick = () => stepBox(1);
$("lightbox").onclick = e => { if (e.target.id === "lightbox") closeBox(); };
document.addEventListener("keydown", e => { if (!BOX) return; if (e.key === "Escape") closeBox(); else if (e.key === "ArrowLeft") stepBox(-1); else if (e.key === "ArrowRight") stepBox(1); });

// ------------------------------------------------------------------ settings
function card(title, body) { return '<div class="card"><h3>' + esc(title) + "</h3>" + body + "</div>"; }
function renderSettings() {
  const fd = S.feeder || {};
  const cams = '<p class="note">Changing a camera’s clock or offset reprocesses all of its photos (the detector has to run again). Names and notes change instantly.</p>'
    + S.cameras.map(c => '<form class="camform" data-cam="' + esc(c.camera) + '"><div class="row"><b>' + esc(c.camera) + "</b></div>"
      + '<table class="form"><tr><td>Name</td><td><input type="text" name="name" maxlength="80" value="' + esc(c.name) + '"></td></tr>'
      + '<tr><td>Note</td><td><input type="text" name="note" maxlength="500" value="' + esc(c.note || "") + '"></td></tr>'
      + '<tr><td>Clock</td><td><select name="clock">' + ["local", "always_dst", "always_std"].map(k => '<option value="' + k + '"' + (k === c.clock ? " selected" : "") + ">" + clockName(k) + "</option>").join("") + "</select></td></tr>"
      + '<tr><td>Offset</td><td><input class="num" type="number" name="offset_hours" step="0.25" min="-24" max="24" value="' + (c.offset_hours || 0) + '"> hours</td></tr></table>'
      + '<div class="row"><button class="btn primary" type="submit">Save</button><span class="msg"></span></div></form>').join("<hr>") || '<p class="note">No cameras yet: they appear when photos are found.</p>';
  const feeder = '<form id="feederform"><p class="note">An automatic feeder’s drop times are shown on the forecast. Record keeping only: check your state’s baiting rules.</p>'
    + '<div class="row"><label><input type="checkbox" name="enabled"' + (fd.enabled ? " checked" : "") + "> Automatic feeder in use</label></div>"
    + '<div class="row"><label>Since <input type="date" name="since" value="' + esc(fd.since || "") + '"></label></div>'
    + '<div class="row"><label>Drop times <input type="text" name="times" placeholder="06:30, 17:00" value="' + esc((fd.times || []).join(", ")) + '"></label></div>'
    + '<div class="row"><label>Burst <input class="num" type="number" name="seconds" min="0" max="600" value="' + (fd.seconds == null ? "" : fd.seconds) + '"> seconds</label></div>'
    + '<div class="row"><button class="btn primary" type="submit">Save</button><span class="msg"></span></div></form>';
  const refills = '<p class="note">Log trips to the spot (refills, card pulls) the camera may have missed. They count toward “since people were there” in the forecast.</p>'
    + '<form id="refillform" class="row"><input type="datetime-local" name="ts" required><input type="text" name="note" maxlength="200" placeholder="note (optional)"><button class="btn primary" type="submit">Add</button><span class="msg"></span></form><div id="refills"></div>';
  $("setgrid").innerHTML = card("Cameras", cams) + card("Feeder", feeder) + card("Visits to the spot", refills)
    + card("Pair CheapHunter (admin)", '<div id="pair"><p class="spin">Loading…</p></div>') + card("Share read-only access", '<div id="share"><p class="spin">Loading…</p></div>') + card("Server", '<div id="server"><p class="spin">Loading…</p></div>')
    + card("Server settings", '<div id="config"><p class="spin">Loading…</p></div>');
  document.querySelectorAll("form.camform").forEach(f => f.onsubmit = async e => { e.preventDefault(); const c = S.cameras.find(x => x.camera === f.dataset.cam), msg = f.querySelector(".msg");
    const body = {name: f.name.value.trim(), note: f.note.value.trim(), clock: f.clock.value, offset_hours: parseFloat(f.offset_hours.value) || 0};
    if ((body.clock !== c.clock || body.offset_hours !== (c.offset_hours || 0)) && !confirm("Changing the clock reprocesses every photo from " + c.camera + ". Until that finishes its visits disappear from the log. Continue?")) return;
    try { await api("api/v1/cameras/" + encodeURIComponent(c.camera), {method: "PATCH", body}); msg.className = "msg okmsg"; msg.textContent = "Saved"; await reload(); } catch (err) { msg.className = "msg err"; msg.textContent = err.message; } });
  $("feederform").onsubmit = async e => { e.preventDefault(); const f = e.target, msg = f.querySelector(".msg");
    const times = f.times.value.split(/[ ,;]+/).filter(Boolean);
    if (times.some(x => !/^([01]?\d|2[0-3]):[0-5]\d$/.test(x))) { msg.className = "msg err"; msg.textContent = "Times look like 06:30, 17:00"; return; }
    try { await api("api/v1/feeder", {method: "PUT", body: {enabled: f.enabled.checked, since: f.since.value || null, times: times.map(x => x.padStart(5, "0")), seconds: f.seconds.value === "" ? null : +f.seconds.value}});
      msg.className = "msg okmsg"; msg.textContent = "Saved"; await reload(); } catch (err) { msg.className = "msg err"; msg.textContent = err.message; } };
  $("refillform").onsubmit = async e => { e.preventDefault(); const f = e.target, msg = f.querySelector(".msg");
    try { await api("api/v1/refills", {method: "POST", body: {ts: f.ts.value.length === 16 ? f.ts.value + ":00" : f.ts.value, note: f.note.value.trim()}}); f.reset(); msg.textContent = ""; loadRefills(); } catch (err) { msg.className = "msg err"; msg.textContent = err.message; } };
  loadRefills(); loadPair(); loadShare(); loadServer();
}
async function loadRefills() {
  const r = await api("api/v1/refills");
  $("refills").innerHTML = r.length ? '<table class="form">' + r.slice(0, 50).map(x => "<tr><td>" + esc(longTime(x.ts)) + "</td><td>" + esc(x.note) + '</td><td><button class="btn danger" type="button" data-del="' + x.refill_id + '">Delete</button></td></tr>').join("") + "</table>" : '<p class="note">None logged.</p>';
  $("refills").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { await api("api/v1/refills/" + b.dataset.del, {method: "DELETE"}); loadRefills(); });
}
async function loadPair() {
  const p = await api("web/api/pairing");
  $("pair").innerHTML = (p.svg ? '<div class="qr">' + p.svg + '</div><p class="note">In CheapHunter: Forecast → Pair server, then scan this.</p>' : '<p class="banner">Set <code>PUBLIC_URL</code> in .env (the address CheapHunter will use), restart, and the QR code appears here.</p>')
    + '<dl class="kv"><dt>URL</dt><dd>' + esc(p.url || "not set") + '</dd><dt>Token</dt><dd><code class="tok" id="tok">••••••••••••</code> <button class="btn" type="button" id="showtok">Show</button></dd></dl>'
    + '<div class="row"><button class="btn danger" type="button" id="rotate">New token</button><span class="note">Signs out every app and browser using the admin token; pair again afterwards. Share keys keep working.</span></div>';
  $("showtok").onclick = () => { const t = $("tok"); const shown = t.textContent === p.token; t.textContent = shown ? "••••••••••••" : p.token; $("showtok").textContent = shown ? "Show" : "Hide"; };
  $("rotate").onclick = async () => { if (!confirm("Make a new token? CheapHunter and other browsers will need it again.")) return;
    try { await api("web/api/pairing/rotate", {method: "POST", body: {}}); loadPair(); } catch (err) { alert(err.message); } };
}
// share keys: read-only keys for other people. The server enforces what they can reach; this only edits them.
function shareFields(k, scopes) {
  const all = !k || k.cameras == null, has = c => !all && k.cameras.includes(c);
  return '<div class="row">' + Object.entries(scopes).map(([s, d]) => '<label class="ck" title="' + esc(d) + '"><input type="checkbox" name="scope" value="' + esc(s) + '"'
      + (k ? (k.scopes.includes(s) ? " checked" : "") : (s === "forecast" ? " checked" : "")) + "> " + esc(d.split(":")[0]) + "</label>").join(" ") + "</div>"
    + (S.cameras.length > 1 ? '<div class="row"><label class="ck"><input type="checkbox" name="allcams"' + (all ? " checked" : "") + "> All cameras</label> "
      + S.cameras.map(c => '<label class="ck"><input type="checkbox" name="cam" value="' + esc(c.camera) + '"' + (has(c.camera) ? " checked" : "") + (all ? " disabled" : "") + "> " + esc(c.name) + "</label>").join(" ") + "</div>" : "");
}
function shareBody(f) {
  const body = {scopes: [...f.querySelectorAll("[name=scope]:checked")].map(x => x.value)};
  if (f.allcams) body.cameras = f.allcams.checked ? null : [...f.querySelectorAll("[name=cam]:checked")].map(x => x.value);
  return body;
}
function bindAllCams(f) { if (f.allcams) f.allcams.onchange = () => f.querySelectorAll("[name=cam]").forEach(x => x.disabled = f.allcams.checked); }
async function loadShare() {
  const d = await api("api/v1/share-keys"), box = $("share");
  const keys = d.keys.map(k => '<form class="sharekey" data-id="' + k.key_id + '"><div class="row"><input type="text" name="label" maxlength="80" value="' + esc(k.label) + '" aria-label="Label">'
      + '<span class="note">…' + esc(k.hint) + " · made " + esc(longTime(k.created_at)) + " · " + (k.last_used_at ? "last used " + esc(longTime(k.last_used_at)) : "never used") + "</span></div>"
      + shareFields(k, d.scopes) + '<div class="row"><button class="btn primary" type="submit">Save</button><button class="btn danger" type="button" data-revoke>Revoke</button><span class="msg"></span></div></form>').join("<hr>");
  box.innerHTML = '<p class="note">Give someone a key that can only <b>read</b> what you tick: never settings, pairing, photos or this web app. Change what a key can see at any time; revoke it to cut it off.'
      + (S.cameras.length > 1 ? " Camera limits apply to visits and sightings; the forecast isn’t split by camera yet." : "") + "</p>"
    + (keys || '<p class="note">No share keys yet.</p>') + "<hr>"
    + '<form id="newshare"><h4>New share key</h4><div class="row"><input type="text" name="label" maxlength="80" required placeholder="Who it’s for, e.g. Neighbor" aria-label="Label"></div>'
    + shareFields(null, d.scopes) + '<div class="row"><button class="btn primary" type="submit">Make key</button><span class="msg"></span></div></form><div id="newkey"></div>';
  box.querySelectorAll("form.sharekey").forEach(f => { bindAllCams(f);
    f.onsubmit = async e => { e.preventDefault(); const msg = f.querySelector(".msg");
      try { await api("api/v1/share-keys/" + f.dataset.id, {method: "PATCH", body: {label: f.label.value.trim(), ...shareBody(f)}}); msg.className = "msg okmsg"; msg.textContent = "Saved"; }
      catch (err) { msg.className = "msg err"; msg.textContent = err.message; } };
    f.querySelector("[data-revoke]").onclick = async () => { if (!confirm("Revoke “" + f.label.value + "”? Anything using this key stops working right away.")) return;
      try { await api("api/v1/share-keys/" + f.dataset.id, {method: "DELETE"}); loadShare(); } catch (err) { alert(err.message); } }; });
  const nf = $("newshare"); bindAllCams(nf);
  nf.onsubmit = async e => { e.preventDefault(); const msg = nf.querySelector(".msg");
    try { const k = await api("api/v1/share-keys", {method: "POST", body: {label: nf.label.value.trim(), ...shareBody(nf)}});
      await loadShare();
      $("newkey").innerHTML = '<div class="banner"><b>Copy this key now: it won’t be shown again.</b>'
        + (k.qr_svg ? '<div class="qr">' + k.qr_svg + '</div><p class="note">In CheapHunter: Forecast → Pair server, then scan this.</p>' : "")
        + '<dl class="kv"><dt>For</dt><dd>' + esc(k.label) + "</dd><dt>URL</dt><dd>" + esc(k.pairing.url || "PUBLIC_URL not set") + '</dd><dt>Key</dt><dd><code class="tok">' + esc(k.token) + "</code></dd></dl></div>"; }
    catch (err) { msg.className = "msg err"; msg.textContent = err.message; } };
}
async function loadServer() {
  ST = await api("api/v1/status"); CFG = await api("web/api/config");
  const q = ST.queue;
  $("server").innerHTML = '<dl class="kv"><dt>Version</dt><dd>' + esc(ST.version) + "</dd><dt>Photo source</dt><dd>" + esc(ST.source) + "</dd>"
    + "<dt>Last check</dt><dd>" + esc(ST.last_poll ? longTime(ST.last_poll) : "not yet") + " (every " + ST.poll_minutes + " min)</dd>"
    + (ST.last_poll_error ? '<dt>Source error</dt><dd class="err">' + esc(ST.last_poll_error) + "</dd>" : "")
    + "<dt>Photos</dt><dd>" + q.done.toLocaleString() + " done · " + q.pending.toLocaleString() + " waiting · " + q.errors + " failed · " + q.duplicates + " duplicates</dd>"
    + "<dt>Detector</dt><dd>" + (ST.detector_installed ? "installed" : '<span class="err">missing: photos wait until data/models/megadetector.onnx exists</span>') + "</dd>"
    + "<dt>Classifier</dt><dd>" + esc(ST.classifier === "Unclassified" ? "none (animals are not split by species)" : ST.classifier) + "</dd>"
    + "<dt>Forecast built</dt><dd>" + esc(ST.forecast_built_at ? longTime(ST.forecast_built_at) : "not yet") + "</dd></dl>"
    + '<div class="row"><button class="btn" type="button" id="logout">Sign out of this browser</button></div>';
  $("logout").onclick = async () => { await api("web/api/logout", {method: "POST", body: {}}); showLogin(); };
  const yes = v => v ? "on" : "off";
  $("config").innerHTML = '<p class="note">Set in <code>.env</code> on the server; restart the container after changing them.</p><dl class="kv">'
    + "<dt>TZ</dt><dd>" + esc(CFG.tz) + "</dd><dt>LAT / LON</dt><dd>" + (CFG.lat == null ? "not set" : CFG.lat + ", " + CFG.lon + " (rounded)") + "</dd>"
    + "<dt>PUBLIC_URL</dt><dd>" + esc(CFG.public_url || "not set") + "</dd><dt>POLL_MINUTES</dt><dd>" + CFG.poll_minutes + "</dd>"
    + "<dt>VISIT_GAP_MINUTES</dt><dd>" + CFG.visit_gap_minutes + "</dd><dt>MIN_ANIMAL_CONF</dt><dd>" + CFG.min_animal_conf + "</dd>"
    + "<dt>CAMERA_CLOCK</dt><dd>" + esc(clockName(CFG.camera_clock)) + " (for new cameras)</dd><dt>WEATHER_ENABLED</dt><dd>" + yes(CFG.weather_enabled) + "</dd>"
    + "<dt>Models</dt><dd>" + (CFG.models.length ? esc(CFG.models.join(", ")) : "none") + " in " + esc(CFG.models_dir) + "</dd></dl>";
}

// ------------------------------------------------------------------ top level
function renderBanners() {
  const b = [];
  if (ST && !ST.detector_installed) b.push(["", "No detector model installed: new photos wait in the queue" + (ST.queue.pending ? " (" + ST.queue.pending.toLocaleString() + " waiting)" : "") + ". See the README’s “Models”."]);
  else if (ST && ST.queue.pending) b.push(["", ST.queue.pending.toLocaleString() + " photos waiting to be processed. The page updates as they finish."]);
  if (ST && ST.last_poll_error) b.push(["bad", "Can’t read the photo source: " + ST.last_poll_error]);
  if (S && !S.location_set) b.push(["", "LAT and LON aren’t set, so there are no sun times, dawn/dusk or weather. Set them in .env and restart."]);
  $("banners").innerHTML = b.map(([c, t]) => '<div class="banner ' + c + '">' + esc(t) + "</div>").join("");
}
function renderReport() {
  if (!groupsAll().includes(animal)) animal = groupsAll().includes("buck") ? "buck" : (groupsAll()[0] || "any");
  PEOPLE = S.people.map(pt).sort((a, b) => a - b);
  const main = S.cameras.find(c => c.camera === "main") || S.cameras[0];
  $("title").textContent = main ? main.name : "Trail-cam forecast"; document.title = $("title").textContent + " · forecast";
  $("subtitle").textContent = (S.cameras.map(c => c.name).join(" + ") || "No cameras yet") + (S.first ? " · photos " + fmtDay(pt(S.first + "T00:00")) + " – " + fmtDay(pt(S.last + "T00:00")) + ", " + S.last.slice(0, 4) : "")
    + (F && F.built_at ? " · forecast built " + longTime(F.built_at) : "");
  renderToday(); renderWeek(); renderLog(); renderPatterns(); renderGalleries(); renderCameras(); renderMethod(); renderBanners();
  $("foot").innerHTML = "CheapHunter Forecast " + esc(S.version) + " · runs on your own server · weather data by Open-Meteo (CC BY 4.0)";
}
function prepForecast(f) { f._hours = {}; (f.hours || []).forEach(h => f._hours[h.ts.slice(0, 13)] = h); return f; }
async function reload() {
  const [s, f, st] = await Promise.all([api("web/api/season"), api("api/v1/forecast?days=8"), api("api/v1/status")]);
  S = s; F = prepForecast(f); ST = st;
  if (!CFG) CFG = await api("web/api/config");
  renderReport(); if (view() === "settings") renderSettings();
}
const view = () => location.hash === "#settings" ? "settings" : "report";
function route() {
  const v = view(); $("view-report").hidden = v !== "report"; $("view-settings").hidden = v !== "settings";
  document.querySelectorAll("nav.tabs a").forEach(a => a.classList.toggle("on", a.dataset.view === "settings" && v === "settings"));
  if (v === "settings" && S) renderSettings();
  if (v === "report" && location.hash.length > 1) { const el = document.getElementById(location.hash.slice(1)); if (el) el.scrollIntoView(); }
}
window.addEventListener("hashchange", route);
function showLogin() { $("app").hidden = true; $("login").hidden = false; $("token").focus(); }
$("loginform").onsubmit = async e => { e.preventDefault(); $("loginerr").textContent = "";
  try { await api("web/api/login", {method: "POST", body: {token: $("token").value}}); $("token").value = ""; start(); }
  catch (err) { $("loginerr").textContent = err.message === "signed out" ? "Wrong token." : err.message; } };
$("theme").onclick = () => { const d = document.documentElement, cur = d.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),
  n = cur === "dark" ? "light" : "dark"; d.dataset.theme = n; store.set("theme", n); };
$("night").checked = night; $("night").onchange = e => { night = e.target.checked; store.set("night", night ? "1" : "0"); renderWeek(); };
let timer = null;
async function start() {
  try { await reload(); } catch (err) { if (err.message !== "signed out") { $("login").hidden = true; $("app").hidden = false; $("banners").innerHTML = '<div class="banner bad">Couldn’t load: ' + esc(err.message) + "</div>"; } return; }
  $("login").hidden = true; $("app").hidden = false; route();
  clearInterval(timer);
  timer = setInterval(async () => { // pick up new photos and forecasts without a reload
    try { const st = await api("api/v1/status"); const changed = !ST || st.data_as_of !== ST.data_as_of || st.forecast_built_at !== ST.forecast_built_at || st.queue.done !== ST.queue.done;
      ST = st; if (changed) await reload(); else renderBanners(); } catch (e) { /* offline for a moment */ } }, 60e3);
}
start();
})();
