// The shared view: what a read-only share key opens in the web app. It reads only the share routes of /api/v1
// (whoami, properties, forecast, and with the Activity scope visits and sightings), the same data the CheapHunter
// app gets for that key. The server enforces every limit (access.SHARE_ROUTES, 403 for anything else); this page
// only leaves out what the key can't read. No settings, status or admin pages: none of their routes are ever
// called from here. Photos only when the owner gave this key the opt-in Photos permission (and accepted its
// warning): then the two image routes, /web/api/photos/{id} and its /thumb, for the photo ids the server listed
// for this key. The server checks each one against the key's cameras and strips the photo's hidden details.
//
// The key is kept in this browser's localStorage under its own slot (chf-guest), apart from the admin sign-in
// (an httpOnly cookie), and sent in the Authorization header with credentials: "omit", so the two never mix.
// Photos are fetched the same way, as blobs shown from object URLs: the key never goes in a URL.
(function () {
"use strict";
const $ = id => document.getElementById(id), pad = n => String(n).padStart(2, "0");
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const SLOT = "chf-guest";
const store = {get(k) { try { return localStorage.getItem(SLOT + k); } catch (e) { return null; } },
  set(k, v) { try { localStorage.setItem(SLOT + k, v); } catch (e) { /* private mode */ } },
  drop(k) { try { localStorage.removeItem(SLOT + k); } catch (e) { /* private mode */ } }};
const PREFIX = "chs_";       // access.PREFIX: every share key starts with it, the admin token never does
const GONE = "This share key was revoked or no longer works. Ask the person who shared it for a new one.";
// access.ACTIVITY_NOTICE, word for word (the app shows the same), every time activity is on screen
const ACTIVITY_NOTICE = "Some states restrict sharing recent game sightings or trail-camera data during hunting season. You're responsible for following your state's laws.";
// access.PHOTOS_NOTICE, word for word, on screen whenever the key includes photos
const PHOTOS_NOTICE = "Photos are shared with you for personal viewing only. Some states restrict using or sharing trail-camera photos for hunting: you're responsible for following your state's laws. Don't pass the photos or this key on.";
const ACTIVITY_DAYS = 14;    // the app's getActivity: the last two weeks, newest first
const MON = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], MO = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

class Gone extends Error {}
// the one request this page makes: the key in a header, never a cookie
async function call(url) {
  const key = store.get("");
  if (!key) throw new Gone(GONE);
  const r = await fetch(url, {credentials: "omit", headers: {"Authorization": "Bearer " + key}});
  if (r.status === 401) throw new Gone(GONE);
  if (!r.ok) { let m = r.status + " " + r.statusText; try { const j = await r.json(); if (typeof j.detail === "string") m = j.detail; } catch (e) { /* not json */ }
    const e = new Error(m); e.status = r.status; throw e; }
  return r;
}
const get = path => call("api/v1/" + path).then(r => r.json());
// a photo (thumb: "/thumb") as an object URL, revoked when the page redraws or signs out
const URLS = [];
let gen = 0;                 // bumped by dropPhotos: a photo that comes in after it is dropped at once
function photo(pid, thumb) {
  const g = gen;
  return call("web/api/photos/" + pid + thumb).then(r => r.blob()).then(b => { const u = URL.createObjectURL(b);
    if (g !== gen) { URL.revokeObjectURL(u); throw new Error("dropped"); }
    URLS.push(u); return u; });
}
function dropPhotos() { gen++; URLS.splice(0).forEach(u => URL.revokeObjectURL(u)); QUEUE.length = 0; }

// times are the server's wall-clock values ("2026-12-21T06:00:00"), read as they are, never shifted to this browser's zone
function wall(s) { const [d, t] = s.split("T"), [y, m, dd] = d.split("-").map(Number), [hh, mm] = (t || "0:0").split(":").map(Number);
  return new Date(Date.UTC(y, m - 1, dd, hh || 0, mm || 0)); }
const dayName = d => MON[(d.getUTCDay() + 6) % 7] + " " + MO[d.getUTCMonth()] + " " + d.getUTCDate();
const ampm = h => ((h % 12) || 12) + (h < 12 ? "am" : "pm");
const clock = d => { const h = d.getUTCHours(); return ((h % 12) || 12) + ":" + pad(d.getUTCMinutes()) + (h < 12 ? " am" : " pm"); };
function rate(r) { return r >= 1.5 ? ["much better than usual", "r5"] : r >= 1.15 ? ["better than usual", "r4"] : r > 0.87 ? ["about usual", "r3"] :
  r > 0.67 ? ["worse than usual", "r2"] : ["much worse than usual", "r1"]; }
const qOf = r => r < 0.6 ? 1 : r < 0.87 ? 2 : r < 1.15 ? 3 : r < 2 ? 4 : 5;

let ME = null, PROPS = [], FC = null, ACT = null, animal = "deer_all", weekProp = null, night = false;   // like the report: every load starts at All deer
let SEL = (() => { try { return JSON.parse(store.get("-sel")) || null; } catch (e) { return null; } })();   // null | {p: id} | {c: id}
const can = s => !!ME && (ME.scopes || []).includes(s);
const cams = () => PROPS.flatMap(p => p.cameras.map(c => ({...c, property_id: p.property_id, property: p.name})));
const selQuery = () => !SEL ? "" : SEL.c ? "cameras=" + encodeURIComponent(SEL.c) : "properties=" + SEL.p;

function root() {
  let g = $("guest");
  if (!g) { g = document.createElement("div"); g.id = "guest"; document.querySelector(".viz-root").appendChild(g); }
  return g;
}
function hideAdmin() { $("app").hidden = true; $("login").hidden = true; $("setup").hidden = true; }

function toLogin(msg) {
  store.drop(""); dropPhotos(); closePhoto();
  const g = $("guest"); if (g) { g.hidden = true; g.innerHTML = ""; }
  $("app").hidden = true; $("login").hidden = false; $("loginerr").textContent = msg || ""; $("token").focus();
}

// ------------------------------------------------------------------ the page
function shell() {
  const g = root(); g.hidden = false;
  g.innerHTML = '<header class="top gtop hero">' + window.chfPlain.heroArt + '<div class="hero-text"><p class="gbadge">Shared view · read-only</p><h1>CheapHunter Forecast</h1><p class="hero-view" id="gtitle"></p>'
    + '<p class="sub" id="gsub"></p></div><div class="row"><button class="btn" type="button" id="gout">Sign out</button></div></header>'
    + '<nav class="tabs" aria-label="Sections"><a href="#gweek">This week</a>' + (can("activity") ? '<a href="#gact">Recent activity</a>' : "") + "</nav>"
    + '<div class="banner" role="note" id="gnote">Someone shared this view with you. It’s read-only: forecasts' + (can("photos") ? " and recent activity, with photos"
      : (can("activity") ? " and recent activity as text" : "") + ", never photos") + ". Follow your state’s laws on hunting, trail cameras and sharing game sightings.</div>"
    + (can("photos") ? '<div class="banner bad" role="note" id="gphotonote"><b>Shared photos.</b> ' + esc(PHOTOS_NOTICE) + "</div>" : "")
    + '<div class="sbar"><div class="pick" id="gpick"></div></div>'
    + (can("forecast") ? '<section id="gweek"><div class="sechead"><h2>This week</h2><div class="ctl"><label class="ck"><input type="checkbox" id="gnight"> show night hours</label></div></div>'
      + '<p class="note">The model’s odds for the next 7 days, from the camera history and the weather forecast. Ratings compare each window with a usual stretch of shooting light this season. It’s a guide, not a promise, and not legal advice: <b>check your state’s regulations: seasons, bag limits, legal shooting hours, and rules on baiting and trail cameras</b> (shooting light here is an estimate: 30 min before sunrise to 30 min after sunset).</p>'
      + '<div id="gbest" class="best"></div><div class="card" id="gweekcard"><div id="gweektabs"></div><div class="scroll"><div id="gweekgrid"></div></div><div class="legend2" id="gweeklegend"></div></div><ul class="note gnotes" id="gnotes"></ul></section>'
      : '<section id="gweek"><h2>This week</h2><p class="note">This key doesn’t include the forecast. What a share key can read is up to the person who shared it.</p></section>')
    + (can("activity") ? '<section id="gact"><h2>Recent activity</h2><div class="banner" role="note">' + esc(ACTIVITY_NOTICE) + '</div><div id="gactbody"><p class="spin">Loading activity…</p></div></section>' : "")
    + '<p class="note">Forecasts and shooting times are estimates, not legal advice.</p>'
    + '<p class="foot">' + window.chfPlain.footer("CheapHunter Forecast · a read-only shared view") + "</p>"
    + (can("photos") ? '<div class="lightbox" id="gbox" hidden role="dialog" aria-modal="true" aria-label="Photo"><div class="stage"><img alt="">'
      + '<div class="lbwait" hidden><i class="spinner" aria-hidden="true"></i><span>Loading photo…</span></div></div><p class="cap"></p>'
      + '<button class="x" type="button" aria-label="Close">×</button><span class="vh" role="status" id="gboxstatus"></span></div>' : "");
  const box = $("gbox");
  if (box) { box.querySelector(".x").onclick = closePhoto; box.onclick = e => { if (e.target === box) closePhoto(); };
    box.addEventListener("keydown", e => { if (e.key === "Escape") { e.preventDefault(); closePhoto(); } }); }
  $("gout").onclick = () => toLogin("");
  const n = $("gnight"); if (n) { n.checked = night; n.onchange = () => { night = n.checked; renderWeek(); }; }
}

function renderHead() {
  const where = !SEL ? (PROPS.length > 1 ? "All properties" : "All cameras") : SEL.p ? (PROPS.find(p => p.property_id === SEL.p) || {}).name
    : (cams().find(c => c.camera === SEL.c) || {}).name;
  $("gtitle").textContent = (ME.label ? ME.label + " · " : "") + (where || "Trail-cam forecast");
  document.title = "Cheap Hunter Forecast · Shared view";
  const shown = !SEL ? cams() : SEL.p ? cams().filter(c => c.property_id === SEL.p) : cams().filter(c => c.camera === SEL.c);
  $("gsub").innerHTML = window.chfPlain.heroLine([shown.map(c => c.name).join(" + ") || "No cameras shared",
    FC && FC.built_at ? "forecast built " + dayName(wall(FC.built_at)) + " · " + clock(wall(FC.built_at)) : ""]);
}

function animals() { return FC && FC.animals ? Object.keys(FC.animals) : []; }
const nameOf = g => (FC && FC.animals[g] && FC.animals[g].name) || (FC && FC.skipped && FC.skipped[g] && FC.skipped[g].name) || g;
function renderPicker() {
  const all = animals(), cs = cams(), multi = PROPS.length > 1;
  let h = "";
  if (all.length) {
    const main = all.filter(g => ["buck", "doe", "deer_all"].includes(g)), more = all.filter(g => !main.includes(g));
    h += '<div class="seg" role="group" aria-label="Animal">' + main.map(g => '<button type="button" data-a="' + esc(g) + '" aria-pressed="' + (g === animal) + '">' + esc(nameOf(g)) + "</button>").join("")
      + (more.length ? '<select id="gmore" aria-label="Other animals"><option value="">More…</option>' + more.map(g => '<option value="' + esc(g) + '"' + (g === animal ? " selected" : "") + ">" + esc(nameOf(g)) + "</option>").join("") + "</select>" : "") + "</div>";
  }
  if (cs.length > 1) {
    const cur = !SEL ? "all" : SEL.p ? "p:" + SEL.p : "c:" + SEL.c, opt = (v, l) => '<option value="' + esc(v) + '"' + (v === cur ? " selected" : "") + ">" + l + "</option>";
    let o = opt("all", multi ? "All properties" : "All cameras");
    PROPS.forEach(p => { if (multi) o += opt("p:" + p.property_id, esc(p.name) + " (all cameras)");
      p.cameras.forEach(c => { o += opt("c:" + c.camera, (multi ? "\u2003" : "") + esc(c.name)); }); });
    h += '<label class="selpick">Showing <select id="gsel" aria-label="Which cameras">' + o + "</select></label>";
  }
  const box = $("gpick"); box.innerHTML = h; box.parentElement.hidden = !h;
  box.querySelectorAll("[data-a]").forEach(b => b.onclick = () => setAnimal(b.dataset.a));
  const m = $("gmore"); if (m) m.onchange = () => { if (m.value) setAnimal(m.value); };
  const s = $("gsel"); if (s) s.onchange = () => { const v = s.value;
    SEL = v === "all" ? null : v[0] === "p" ? {p: +v.slice(2)} : {c: v.slice(2)}; store.set("-sel", SEL ? JSON.stringify(SEL) : ""); load().catch(fail); };
}
function setAnimal(a) { animal = a; renderPicker(); renderWeek(); }

// ------------------------------------------------------------------ this week (from /forecast only)
function weekBlocks() {
  const bs = (FC.properties || []).filter(b => b.animals && b.animals[animal]);
  return bs.map(b => ({pid: b.property_id, name: b.name, P: b.animals[animal].hours || [], W: b.hours || []}));
}
function renderWeek() {
  if (!can("forecast") || !$("gbest")) return;
  const m = FC && FC.animals ? FC.animals[animal] : null, card = $("gweekcard");
  $("gnotes").innerHTML = ((FC && FC.notes) || []).map(n => "<li>" + esc(n) + "</li>").join("");
  const blocks = m ? weekBlocks() : [];
  if (!m || !blocks.some(b => b.P.length)) {
    const skip = FC && FC.skipped && FC.skipped[animal];
    $("gbest").innerHTML = '<p class="note">' + (!FC || FC.status === "building" ? "The forecast is still being built. Check back in a few minutes."
      : !animals().length ? "No forecast for these cameras yet." : skip ? esc(skip.note) : !m ? "No forecast for " + esc(nameOf(animal)) + " yet."
      : "No weather forecast yet, so no odds for the coming week.") + "</p>";
    card.hidden = true; return;
  }
  card.hidden = false;
  const u = m.usual, u2 = 1 - (1 - u) * (1 - u), multi = blocks.length > 1;
  // best sits: the server's own windows (in shooting light), the top three
  const sits = (m.windows || []).slice(0, 3);
  $("gbest").innerHTML = "<h3>Best sits for " + esc(nameOf(animal).toLowerCase()) + '</h3><div class="sits">' + (sits.map((w, k) => {
    const a = wall(w.start), b = wall(w.end), [txt, cls] = rate(w.p / u2);
    return '<div class="sit ' + cls + '"><div class="rank">' + (k + 1) + "</div><div>" + (multi && w.property ? '<div class="where">' + esc(w.property) + "</div>" : "")
      + '<div class="when">' + dayName(a) + " · " + ampm(a.getUTCHours()) + "–" + ampm(b.getUTCHours()) + '</div><div class="rt">' + txt + " <b>×" + (w.p / u2).toFixed(1) + "</b></div>"
      + '<div class="wx">about ' + Math.round(100 * w.p) + "% chance of a visit</div></div></div>";
  }).join("") || '<p class="note">No shooting-light hours left this week.</p>') + "</div>";
  if (multi && !blocks.some(b => b.pid === weekProp)) weekProp = (sits.length && blocks.some(b => b.pid === sits[0].property_id)) ? sits[0].property_id : blocks[0].pid;
  const cur = multi ? blocks.find(b => b.pid === weekProp) : blocks[0];
  $("gweektabs").innerHTML = multi ? '<div class="seg wtabs" role="group" aria-label="Property">' + blocks.map(b => '<button type="button" data-wp="' + b.pid + '" aria-pressed="' + (b.pid === weekProp) + '">' + esc(b.name) + "</button>").join("") + "</div>" : "";
  $("gweektabs").querySelectorAll("[data-wp]").forEach(x => x.onclick = () => { weekProp = +x.dataset.wp; renderWeek(); });
  const W = {}; cur.W.forEach(h => W[h.ts.slice(0, 13)] = h);
  const days = {}; cur.P.forEach(h => { (days[h.ts.slice(0, 10)] = days[h.ts.slice(0, 10)] || {})[+h.ts.slice(11, 13)] = h.p; });
  const keys = Object.keys(days).sort().slice(0, 7);
  let g = '<table class="wk"><thead><tr><th></th>' + [...Array(24).keys()].map(h => "<th>" + (h % 3 === 0 ? ampm(h) : "") + "</th>").join("") + '<th class="dsum">Day</th><th class="dsum">Weather</th></tr></thead><tbody>';
  keys.forEach((d, i) => {
    const row = days[d]; let e = 0, n = 0; const temps = [];
    g += '<tr><th class="rh">' + (i === 0 ? "Today" : dayName(wall(d + "T00:00"))) + "</th>";
    for (let h = 0; h < 24; h++) {
      const p = row[h], w = W[d + "T" + pad(h)] || {}, ok = !!w.shooting_light;
      if (w.temp_f != null) temps.push(w.temp_f);
      if (p === undefined) { g += '<td class="hq0" title="' + esc(dayName(wall(d + "T00:00")) + " " + ampm(h) + ": no forecast") + '"></td>'; continue; }
      if (night || ok) { e += p; n++; }
      const r = p / u;
      g += '<td class="hq' + qOf(r) + (ok || night ? "" : " off") + '" title="' + esc(dayName(wall(d + "T00:00")) + " " + ampm(h) + ": " + rate(r)[0] + " (×" + r.toFixed(1) + "), about " + Math.round(100 * p) + "%" + (ok ? "" : " · outside shooting light")) + '"></td>';
    }
    const [dw, dc] = rate(e / (u * Math.max(1, n)));
    g += '<td class="dsum">' + (n ? '<span class="tag ' + dc + '">' + dw.replace(" than usual", "") + "</span>" : "") + '</td><td class="dsum wxs">'
      + (temps.length ? Math.round(Math.min(...temps)) + "–" + Math.round(Math.max(...temps)) + "°F" : "") + "</td></tr>";
  });
  $("gweekgrid").innerHTML = g + "</tbody></table>";
  $("gweeklegend").innerHTML = "<span>Compared with a usual hour of shooting light: <b>cold</b></span>"
    + [[1, "much worse"], [2, "worse"], [3, "usual"], [4, "better"], [5, "×2 or more"]].map(([q, l]) => '<i class="hq' + q + '">' + l + "</i>").join("") + "<span><b>hot</b></span>"
    + "<span>Faded = outside shooting light. Hover a square for details.</span>";
}

// ------------------------------------------------------------------ recent activity: text and counts, like the app
function visitSummary(v) { // the app's visitSummary: "2 doe, 1 buck" or "3 deer (2 bucks, 1 doe)"
  const a = v.animals_max || {}, parts = Object.entries(a).filter(([, n]) => n > 0).sort((x, y) => y[1] - x[1] || x[0].localeCompare(y[0])).map(([k, n]) => n + " " + k);
  const named = "buck" in a || "doe" in a;
  const sex = named ? [] : [v.bucks ? v.bucks + " buck" + (v.bucks === 1 ? "" : "s") : "", v.does ? v.does + " doe" + (v.does === 1 ? "" : "s") : ""].filter(Boolean);
  const main = parts.join(", ") || "Animals";
  return sex.length ? main + " (" + sex.join(", ") + ")" : main;
}
const FIRST_VISITS = 12;     // the newest visits; the rest fold away under "Show N more"
// with photos: the visit's best photo the server lets this key see (photo_id), as a thumbnail that opens it
const shotBtn = (v, cap) => '<button type="button" class="gshot" data-pid="' + (+v.photo_id) + '" data-cap="' + esc(cap) + '" aria-label="Open the photo: ' + esc(cap) + '">'
  + '<span class="frame busy" aria-busy="true"><img alt=""><span class="ph"><i class="spinner" aria-hidden="true"></i>Loading…</span></span></button>';
const visitList = (vs, when, where) => '<ul class="gvisits">' + vs.map(v => { const text = "<b>" + esc(visitSummary(v)) + '</b><span class="sub">' + esc(when(v) + (where(v) ? " · " + where(v) : "")) + "</span>";
  return can("photos") && v.photo_id ? '<li class="withph">' + shotBtn(v, visitSummary(v) + " · " + when(v)) + '<span class="gtext">' + text + "</span></li>" : "<li>" + text + "</li>"; }).join("") + "</ul>";
function renderActivity() {
  const box = $("gactbody"); if (!box) return;
  if (ACT && ACT.error) { box.innerHTML = '<p class="err">' + esc(ACT.error) + "</p>"; return; }
  if (!ACT) { box.innerHTML = '<p class="spin">Loading activity…</p>'; return; }
  const names = new Map(cams().map(c => [c.camera, c.name])), pname = id => (PROPS.find(p => p.property_id === id) || {}).name;
  const when = v => { const a = wall(v.start_ts), b = wall(v.end_ts || v.start_ts); return dayName(a) + " · " + clock(a) + (b > a ? " – " + clock(b) : ""); };
  const where = v => [!SEL && PROPS.length > 1 ? pname(v.property_id) : "", (v.cameras || []).map(c => names.get(c) || c).join(", ")].filter(Boolean).join(" · ");
  const by = new Map(); ACT.sightings.forEach(s => { if (typeof s.label === "string") by.set(s.label, (by.get(s.label) || 0) + 1); });
  const labels = [...by].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  box.innerHTML = '<div class="card"><h3>Last ' + ACTIVITY_DAYS + " days</h3>" + (labels.length ? '<dl class="kv">' + labels.map(([l, n]) => "<dt>" + esc(l) + "</dt><dd>" + n + " sighting" + (n === 1 ? "" : "s") + "</dd>").join("") + "</dl>" : '<p class="note">No sightings in this time.</p>') + "</div>"
    + '<div class="card"><h3>Visits</h3>' + (ACT.visits.length ? visitList(ACT.visits.slice(0, FIRST_VISITS), when, where)
      + (ACT.visits.length > FIRST_VISITS ? "<details><summary>Show " + (ACT.visits.length - FIRST_VISITS) + " more</summary>" + visitList(ACT.visits.slice(FIRST_VISITS), when, where) + "</details>" : "")
      : '<p class="note">No visits in this time.</p>') + "</div>"
    + (can("photos") ? '<p class="note">From the owner’s CheapHunter Forecast server, newest first. Tap a photo to see it bigger. The server removes each photo’s hidden details (GPS position, camera data) before sending it, and never shares photos with a person or vehicle in them. For personal viewing only.</p>'
      : '<p class="note">Text and counts from the owner’s CheapHunter Forecast server, newest first. Photos stay on the server.</p>');
  if (can("photos")) { bindShots(box); box.querySelectorAll("details").forEach(d => d.addEventListener("toggle", () => { if (d.open) bindShots(d); })); }
}

// ------------------------------------------------------------------ photos (only with the Photos permission)
// Thumbnails load a few at a time, only those on screen (not the ones folded under "Show N more" until it opens),
// once per page load. A spinner shows until each is in; "Photo not available" if it can't come.
const QUEUE = [], AT_ONCE = 4;
let busy = 0;
function bindShots(root) {
  root.querySelectorAll("button.gshot").forEach(b => {
    if (!b.onclick) b.onclick = () => openPhoto(+b.dataset.pid, b.dataset.cap, b);
    if (!b.dataset.q && !b.closest("details:not([open])")) { b.dataset.q = "1"; QUEUE.push(b); }
  });
  pump();
}
function pump() {
  while (busy < AT_ONCE && QUEUE.length) {
    const b = QUEUE.shift(), f = b.querySelector(".frame"), im = f.querySelector("img");
    busy++;
    photo(b.dataset.pid, "/thumb").then(u => new Promise(res => { im.onload = im.onerror = res; im.src = u; }))
      .then(() => { f.classList.remove("busy"); f.removeAttribute("aria-busy"); })
      .catch(e => { if (e instanceof Gone) { toLogin(e.message); return; } f.classList.remove("busy"); f.removeAttribute("aria-busy"); f.classList.add("bad"); f.querySelector(".ph").textContent = "Photo not available"; })
      .finally(() => { busy--; pump(); });
  }
}
let boxSeq = 0, boxFrom = null;
function openPhoto(pid, cap, from) {
  const lb = $("gbox"); if (!lb) return;
  const seq = ++boxSeq, w = lb.querySelector(".lbwait"), st = $("gboxstatus");
  boxFrom = from || document.activeElement;
  lb.hidden = false; lb.classList.add("busy"); lb.classList.remove("bad"); lb.setAttribute("aria-busy", "true");
  w.hidden = false; st.textContent = "Loading photo…"; lb.querySelector(".cap").textContent = cap || "";
  lb.querySelector(".stage img").removeAttribute("src"); lb.querySelector(".x").focus();
  photo(pid, "").then(u => new Promise(res => { const im = lb.querySelector(".stage img"); im.onload = im.onerror = res; if (seq === boxSeq) im.src = u; else res(); }))
    .then(() => { if (seq !== boxSeq) return; lb.classList.remove("busy"); lb.removeAttribute("aria-busy"); w.hidden = true; st.textContent = ""; })
    .catch(e => { if (e instanceof Gone) { toLogin(e.message); return; } if (seq !== boxSeq) return;
      lb.classList.remove("busy"); lb.removeAttribute("aria-busy"); w.hidden = true; lb.classList.add("bad"); st.textContent = "Photo not available"; });
}
function closePhoto() {
  const lb = $("gbox"); boxSeq++;
  if (!lb || lb.hidden) return;
  lb.hidden = true; lb.querySelector(".stage img").removeAttribute("src");
  if (boxFrom && boxFrom.focus && document.contains(boxFrom)) boxFrom.focus(); boxFrom = null;
}

// ------------------------------------------------------------------ loading
async function load() {
  const q = selQuery(), from = (() => { const d = new Date(); d.setDate(d.getDate() - ACTIVITY_DAYS); return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + "T00:00:00"; })();
  const amp = q ? "&" + q : "";
  dropPhotos(); closePhoto(); ACT = null; renderActivity();
  const [fc] = await Promise.all([
    can("forecast") ? get("forecast?days=8" + amp) : Promise.resolve(null),
    can("activity") ? Promise.all([get("visits?from=" + encodeURIComponent(from) + "&limit=100" + amp), get("sightings?from=" + encodeURIComponent(from) + "&limit=5000" + amp)])
      .then(([v, s]) => { ACT = {visits: Array.isArray(v) ? v : [], sightings: Array.isArray(s) ? s : []}; })
      .catch(e => { if (e instanceof Gone) throw e; ACT = {error: e.status === 403 ? "This key isn’t allowed to see activity here. The owner decides what a share key can read." : "Couldn’t load activity: " + e.message}; })
      : Promise.resolve()]);
  FC = fc;
  if (animals().length && !animals().includes(animal)) animal = animals().includes("deer_all") ? "deer_all" : animals()[0];
  renderHead(); renderPicker(); renderWeek(); renderActivity();
}
function fail(e) {
  if (e instanceof Gone) { toLogin(e.message); return; }
  if (SEL && e.status && (e.status === 403 || e.status === 404)) { SEL = null; store.drop("-sel"); load().catch(fail); return; }   // a remembered camera the key no longer has
  const g = root(); g.insertAdjacentHTML("afterbegin", '<div class="banner bad">Couldn’t load: ' + esc(e.message) + "</div>");
}
async function start() {
  hideAdmin();
  try { ME = await get("whoami"); } catch (e) { if (e instanceof Gone || e.status === 403) { toLogin(GONE); return; } throw e; }
  if (ME.role !== "share") { toLogin(""); return; }   // the admin token belongs on the normal sign-in
  PROPS = await get("properties").catch(e => { if (e instanceof Gone) throw e; return []; });
  if (SEL && !(SEL.p ? PROPS.some(p => p.property_id === SEL.p) : cams().some(c => c.camera === SEL.c))) { SEL = null; store.drop("-sel"); }
  // loaded when the page opens, on a reload and when the cameras change: never polled in the background, like the
  // app's activity screen (no live updates of sightings)
  shell(); await load();
}

// ------------------------------------------------------------------ the hooks app.js uses
window.chfGuest = {
  isShareKey: t => String(t || "").trim().startsWith(PREFIX),
  // sign in with a share key: "" when the shared view opened, or the message to show under the token box
  async signIn(token) {
    store.set("", String(token).trim());
    try { const me = await get("whoami"); if (me.role !== "share") { store.drop(""); return "That isn’t a share key."; } }
    catch (e) { store.drop(""); return e instanceof Gone ? "That share key doesn’t work: it may have been revoked. Ask the person who shared it for a new one." : e.message; }
    start().catch(fail); return "";
  },
  // a share key remembered from before: open the shared view (true), or nothing remembered (false)
  resume() { if (!store.get("")) return false; start().catch(fail); return true; },
  forget() { store.drop(""); },
};
})();
