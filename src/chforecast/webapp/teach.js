// "Teach it" page of the web app: name the animals in your own photos (deer first), then train on the server.
// One photo at a time, all its animals in view: the outlined one is asked about, then the next one in the same photo.
// The picture is clean (outline=0) and the outlines are drawn here, so moving on needs no new picture.
// Admin only (the whole web app is). Crops come from this server's photos and stay here.
"use strict";
(function () {
const $ = id => document.getElementById(id);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
// through the toast helper (toast.js): a label, train or revert that fails toasts why
const call = (path, opts) => window.chfToast.send(path, opts);
const NAMES = Object.assign(Object.create(null), {buck: "Buck", doe: "Doe", fawn: "Fawn", deer: "Deer, can’t tell", notdeer: "Not a deer", none: "Not an animal", skip: "Skip"});   // read by a label: nothing inherited
const plural = (n, w) => n + " " + w + (n === 1 ? "" : (w.endsWith("s") ? "es" : "s"));
const BATCH = 6;             // photos asked for at once; as many in a row that can't be opened, and it stops and says so
const WHOLE = [0, 0, 1, 1];
let T = null, root = null, busy = false, waiting = false, seq = 0;
// P: the photo shown {pid, items, n (animals), url, area, ar, cur}; an item is one box: the server's fields, ans (the owner's
// answer), done (asked and answered), k (which animal of the photo it is; two boxes on one animal share it)
let P = null, queue = [], pre = new Map(), loading = null, filling = null, fails = 0, stopped = null;
const passed = new Set(), failed = new Set(), made = new Set();
let changed = 0;             // when the question moved on to another animal: the second tap of a double tap isn't its answer
let last = [];               // what Undo takes back, newest last: {P, it, ans, done} for an answer, {P, it, next} for Next photo
// a photo to start on (forPhoto): its animals first, under a note naming the photo with a way back to where it was
// opened; once they're done the note says so, and the usual photos go on
let mine = null;             // {pid, cap, back, crop, state: "" | "done" | "bad", shown}
function forPhoto(crops, cap, back) { mine = {pid: crops[0].photo_id, cap: String(cap || "").replace(/\s+/g, " ").trim(), back, crop: crops[0], state: "", shown: false}; }
const when = ts => { const d = new Date(String(ts || "") + "Z"); return Number.isNaN(+d) ? "" : d.toLocaleString("en-US", {month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "UTC"}); };
const nameIt = l => NAMES[l] || String(l).charAt(0).toUpperCase() + String(l).slice(1);

// ---- one photo's animals (no page in it: tests run these)
// the one asked for first, then left to right; boxes on the same animal are one animal
function arrange(crops, first, fresh) {
  const mid = c => c.x + c.w / 2, seen = new Set();
  const xs = (Array.isArray(crops) ? crops : []).filter(c => c && c.det_id != null && [c.x, c.y, c.w, c.h].every(Number.isFinite) && c.w > 0 && c.h > 0 && !seen.has(c.det_id) && seen.add(c.det_id))
    .sort((a, b) => (b.det_id === first) - (a.det_id === first) || mid(a) - mid(b))
    .map(c => Object.assign({}, c, {same: Array.isArray(c.same) ? c.same : [], ans: c.label || null, done: !!c.label && !fresh}));
  let n = 0;
  xs.forEach((c, i) => { const twin = xs.slice(0, i).find(o => o.same.includes(c.det_id) || c.same.includes(o.det_id)); c.k = twin ? twin.k : ++n; });
  return {items: xs, n};
}
// the next animal to ask about: not a second box on one that's named ("not an animal" was about that box alone)
const nextOf = items => items.find(c => !c.done && !items.some(o => o !== c && o.k === c.k && o.done && o.ans !== "none")) || null;
// the one box drawn for each animal: the one asked about, else the answered one, else its first
function drawn(items, cur) {
  const by = new Map();
  items.forEach(c => { const o = by.get(c.k), v = c === cur ? 3 : c.done && c.ans !== "none" ? 2 : c.done ? 0 : 1; if (!o || v > o.v) by.set(c.k, {c, v}); });
  return [...by.values()].map(x => x.c).sort((a, b) => b.w * b.h - a.w * a.h);      // small ones on top
}
// an answer written in full on a box that overlaps the one asked about would cover it: only its check mark then
const touching = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
// a tap at (px, py) on a picture of W x H pixels: the smallest box under it, else the nearest one within a fingertip
function hit(boxes, area, px, py, W, H) {
  const rs = boxes.map(c => { const l = (c.x - area[0]) / area[2] * W, t = (c.y - area[1]) / area[3] * H, w = c.w / area[2] * W, h = c.h / area[3] * H;
    return {c, size: w * h, on: px >= l - 6 && px <= l + w + 6 && py >= t - 6 && py <= t + h + 6, near: Math.abs(px - l - w / 2) <= Math.max(22, w / 2) && Math.abs(py - t - h / 2) <= Math.max(22, h / 2), d: Math.hypot(px - l - w / 2, py - t - h / 2)}; });
  const on = rs.filter(r => r.on).sort((a, b) => a.size - b.size)[0] || rs.filter(r => r.near).sort((a, b) => a.d - b.d)[0];
  return on ? on.c : null;
}
// an animal that's small in the picture gets a close-up beside it, on the side with more room, never over the animal:
// {side, wide (share of the picture's width)}, or null when it's large enough to judge as it is
function closeUp(c, area) {
  const w = c.w / area[2], left = (c.x - area[0]) / area[2], right = 1 - left - w;
  if (w >= 0.22 || c.h / area[3] >= 0.5) return null;
  return {side: left >= right ? "left" : "right", wide: Math.min(0.46, Math.max(left, right) - 0.03)};
}
function areaOf(text) {
  const v = String(text || "").split(",").map(Number);
  return v.length === 4 && v.every(Number.isFinite) && v[2] > 0 && v[3] > 0 ? v : WHOLE;
}

// ---- getting photos
// {P} or {why: "gone" (nothing to ask), "open" (the photo can't be opened), "net" (the server didn't answer), message}
async function load(c) {
  const fresh = !!mine && c.photo_id === mine.pid && !mine.state;
  try {
    const j = await call("web/api/teach/photo/" + c.photo_id), a = arrange(j && j.crops, c.det_id, fresh);
    if (!a.items.length) return {why: "gone"};
    const r = await call("web/api/teach/crop/" + a.items[0].det_id + "?view=all&outline=0", {response: true});
    if (r.status !== 200) return {why: "gone"};
    const url = URL.createObjectURL(await r.blob()), im = new Image();
    im.src = url;
    try { await im.decode(); } catch (e) { URL.revokeObjectURL(url); return {why: "open"}; }
    const p = {pid: c.photo_id, items: a.items, n: a.n, url, area: areaOf(r.headers.get("X-CHF-Area")), ar: im.naturalWidth / im.naturalHeight, cur: null, shown: false};
    made.add(p);
    return {P: p};
  } catch (e) { return e.status === 404 ? {why: "gone"} : e.status === 503 && !(e.body && e.body.busy) ? {why: "open"} : {why: "net", message: e.message}; }
}
const get = c => { let p = pre.get(c.photo_id); if (!p) pre.set(c.photo_id, p = load(c)); return p; };
const out = pid => passed.has(pid) || failed.has(pid);
function fill() {
  if (queue.length) return Promise.resolve();
  return filling || (filling = call("web/api/teach/next?limit=" + BATCH + "&skip_photos=" + [...passed, ...failed].slice(-1000).join(","))
    .then(r => { const at = new Set(queue.map(c => c.photo_id)); queue = queue.concat(r.crops.filter(c => !out(c.photo_id) && !at.has(c.photo_id) && !(P && P.pid === c.photo_id))); })
    .finally(() => { filling = null; }));
}
// the photo after this one is fetched ahead, so an answer shows it at once
function ahead() { fill().then(() => { if (queue[0] && P) get(queue[0]); }).catch(() => { /* asked again when it's needed */ }); }
function tidy() { const keep = new Set(last.map(x => x.P)); made.forEach(p => { if (p.shown && p !== P && !keep.has(p) && !pre.has(p.pid)) { URL.revokeObjectURL(p.url); made.delete(p); } }); }
function put(p, cur) { P = p; p.shown = true; p.cur = cur; stopped = null; waiting = false; fails = 0; changed = performance.now(); draw(); tidy(); ahead(); }
// on to the next photo that can be shown. One that can't is left out for this visit, nothing saved for it
async function step() {
  const my = ++seq, stop = x => { waiting = false; stopped = x; draw(); };
  P = null; stopped = null; waiting = true; draw();
  for (;;) {
    let c = null;
    try { if (!queue.length) await fill(); } catch (e) { if (my === seq) stop({text: e.message}); return; }
    if (my !== seq) return;
    while (queue.length && !c) { c = queue.shift(); if (out(c.photo_id)) c = null; }
    if (!c) { stop(failed.size ? {text: "The photos that are left can’t be opened right now. Nothing was saved for them.", all: true} : null); return; }
    loading = c;
    const r = await get(c);
    if (my !== seq) return;
    loading = null; pre.delete(c.photo_id);
    const first = r.P && nextOf(r.P.items);
    if (first) { put(r.P, first); return; }
    if (r.why === "net") { queue.unshift(c); stop({text: r.message}); return; }
    if (r.why === "open") {
      failed.add(c.photo_id);
      if (mine && c.photo_id === mine.pid) mine.state = "bad";
      if (++fails >= BATCH) { stop({text: "Your photos can’t be opened right now. Nothing was saved for them."}); return; }
    } else { passed.add(c.photo_id); if (r.P) r.P.shown = true; }
  }
}
function again() { if (stopped && stopped.all) failed.clear(); fails = 0; step(); }
function leave() { passed.add(P.pid); if (mine && P.pid === mine.pid) mine.state = "done"; step(); }
function advance() { const n = nextOf(P.items); if (n) { P.cur = n; changed = performance.now(); draw(); } else leave(); }
const remember = x => { last.push(x); if (last.length > 40) last.shift(); };

// ---- what the owner taps
// a double tap answers once: its second tap comes when the next animal is already asked about (the keyboard has detail 0)
const DOUBLE = 350;
const tooSoon = (e, now) => e.detail > 0 && now - changed < DOUBLE;
const save = (it, label, btn) => call("web/api/teach/label", {method: "POST", body: {det_id: it.det_id, label}, ok: null, btn, plain: (m, e) => e.status === 404 ? "That animal isn’t in the photo’s list any more, so nothing was saved. On to the next one." : m});
async function tap(label) {
  if (!P || busy) return; busy = true;
  const p = P, it = p.cur; $("tundo").disabled = true;       // on a slow server: the button tapped and Undo are off until it's saved
  try { T = await save(it, label, root.querySelector('.tbtn[data-label="' + label + '"]')); if (p !== P) return; remember({P: p, it, ans: it.ans, done: it.done}); it.ans = label; it.done = true; side(); advance(); }
  catch (e) { if (e.status === 404 && p === P) { p.items = p.items.filter(c => c !== it); advance(); } /* else toasted: the same animal stays */ }
  finally { busy = false; if ($("tundo")) $("tundo").disabled = !last.length; }
}
function nextPhoto() { if (!P || busy) return; remember({P, it: P.cur, next: true}); leave(); }
async function undo() {
  const x = last[last.length - 1]; if (!x || busy) return; busy = true;
  try {
    if (!x.next) T = x.done && x.ans ? await save(x.it, x.ans) : await call("web/api/teach/label/" + x.it.det_id, {method: "DELETE", btn: $("tundo"), ok: null});
    last.pop();
    if (!x.next) { x.it.ans = x.ans; x.it.done = x.done; }
    if (x.P !== P) {                       // back to the photo before: the one shown now (or on its way) comes next
      seq++;
      if (P) { queue.unshift({photo_id: P.pid, det_id: P.cur.det_id}); pre.set(P.pid, Promise.resolve({P})); }
      else if (loading) queue.unshift(loading);
      loading = null; passed.delete(x.P.pid);
      if (mine && mine.pid === x.P.pid) mine.state = "";
    }
    side(); put(x.P, x.it);
  } catch (e) { if (e.status === 404) { last.pop(); draw(); } /* toasted */ }
  finally { busy = false; }
}
// A picture large, in the How-to pages' picture zoom (howto-zoom.js): ✕, Esc and Back close it, and the focus goes to
// back. It opens at once on the picture that's here (small), and src takes its place when it's in; one that can't be
// opened is said there (bad). For this page and the things that aren't animals (same.js)
let pushed = false, gone = null;           // Back closes it: its own step in the history; what to do once that step is taken back
function large(small, src, alt, back, bad, closed) {
  const Z = window.chfZoom; if (!Z) return;
  let open = true; const im = new Image();
  const tip = t => { const el = document.querySelector(".zoombox .zoomtip"); if (!el) return; el.setAttribute("role", "status"); if (el._how === undefined) el._how = el.textContent; el.textContent = t || el._how; };
  Z.open({src: small, alt, isConnected: true, focus: () => { open = false; tip(""); if (closed) closed();
    const there = () => setTimeout(() => { if (back && back.isConnected) back.focus({preventScroll: true}); });
    if (pushed) { pushed = false; gone = there; history.back(); } else there(); }});   // (after Back has settled, or the focus is lost)
  tip("Loading…");
  if (!pushed) { history.pushState({chfPhoto: true}, ""); pushed = true; }
  im.onload = () => { const pic = document.querySelector(".zoombox img"); if (open && pic) { pic.src = im.src; tip(""); } };
  im.onerror = () => { if (open) tip(bad); };
  im.src = src;
}
function whole(near) {                       // near: the close-up's button; that animal alone, large
  if (!P) return;
  const p = P; p.wide = true;
  large(near ? near.firstChild.src : p.url, "web/api/teach/crop/" + p.cur.det_id + (near ? "?outline=0" : "?view=photo"), near ? "The outlined animal, close up" : "The whole photo", near || $("tfull"),
    (near ? "The close-up" : "The whole photo") + " can’t be opened right now.", () => { p.wide = false; });
}
// (loaded before app.js: a step back that only closes the picture isn't one for the page)
window.addEventListener("popstate", e => { if (!pushed && !gone) return; e.stopImmediatePropagation(); if (gone) gone(); gone = null; if (pushed) { pushed = false; window.chfZoom.close(); } });

// ---- drawing
function mineHtml() {
  if (!mine) return "";
  return '<div class="banner" role="note" id="tmine">' + (mine.state === "bad" ? "<b>This photo can’t be opened right now</b> (" + esc(mine.cap) + "), so its animals can’t be named here."
      : mine.state === "done" ? "<b>Done with that photo.</b> It counts as you said right away, and photos that come in later and look the same follow."
      : "<b>Fixing the photo you picked</b> (" + esc(mine.cap) + "). Tap what it really is.")
    + ' <a href="' + esc(mine.back) + '" id="tback">‹&nbsp;Back to the photos</a></div>';
}
function progressHtml() {
  const n = T.counts, need = T.recommend_per_class;
  const bar = (k, w) => { const v = n[k] || 0, pct = Math.min(100, Math.round(100 * v / (T.good_per_class || need)));
    return '<div class="tbar"><span>' + plural(v, w) + '</span><i style="width:' + pct + '%"></i></div>'; };
  const others = Object.keys(n).filter(k => !["buck", "doe", "fawn", "skip"].includes(k) && n[k]).map(k => (NAMES[k] || k) + " " + n[k]).join(", ");
  return '<h3>Labeled so far</h3><div class="tprog">' + bar("buck", "buck") + bar("doe", "doe") + bar("fawn", "fawn") + "</div>"
    + '<p class="note"><b>' + need + " of each to start, " + T.good_per_class + "+ for good results.</b> "
      + (T.good ? "Plenty of bucks and does: more labels still help a little."
        : T.ready ? "Enough to train. Keep going: at " + T.good_per_class + " of each it gets about 4 in 5 right, at " + need + " about 3 in 4."
        : "Train when you have " + need + " bucks and " + need + " does labeled (it can train from " + T.min_per_class + " of each, but expect mistakes).")
    + (others ? " Also labeled: " + esc(others) + "." : "") + "</p>";
}
function headText() {
  const h = T.head || "", t = T.trained;
  const base = h.startsWith("custom") ? "your own classifier.json" : "the starter (zero-shot " + esc(T.model || "BioCLIP") + ")";
  return "Species now come from " + base + (h.endsWith("+trained") && t ? ", plus what you taught it on " + esc(t.trained_at.replace("T", " ")) + " (" + plural(t.n, "label") + ")." : ".");
}
function trainHtml() {
  return '<h3>Train</h3><p class="note">' + headText() + "</p>"
    + '<div class="row"><button class="btn primary" type="button" id="ttrain"' + (T.can_train ? "" : " disabled") + ">Train now</button>"
    + (T.trained ? '<button class="btn" type="button" id="trevert">Revert to the starter</button>' : "")
    + '<span class="msg" id="tmsg"></span></div>'
    + (T.trained && T.trained.summary ? '<p class="note">Last training: ' + esc(T.trained.summary) + "</p>" : "")
    + (T.reclassify_pending ? '<p class="note spin">Relabeling your photos…</p>' : (T.last_reclassify ? '<p class="note">Relabeled ' + T.last_reclassify.changed.toLocaleString() + " boxes; " + T.last_reclassify.photos_recounted.toLocaleString() + " photos changed their counts.</p>" : ""))
    + "<p class=\"note\">Training runs on this server in a few seconds, then every stored photo is relabeled and the visits and forecast are recounted. Your labels and what it learned stay in this server’s data folder (and its backups); they’re never sent anywhere. Revert goes back to the starter and keeps your labels.</p>";
}
function side() {
  if (!root || !$("tprogcard")) return;
  $("tprogcard").innerHTML = progressHtml();
  const m = $("tmsg"), was = m ? m.textContent : ""; $("ttraincard").innerHTML = trainHtml(); $("tmsg").textContent = was === "Training…" ? was : "";
  $("ttrain").onclick = train; if ($("trevert")) $("trevert").onclick = revert;
}
// the page once; draw() then changes only what a tap changes, so nothing jumps and the button tapped stays put
function shell() {
  const off = new Set(T.species_off || []);
  const species = T.classes.filter(c => !["buck", "doe", "fawn", "deer", "none"].includes(c) && !off.has(c)).sort();
  const btn = (k, cls) => '<button class="btn tbtn ' + (cls || "") + '" type="button" data-label="' + k + '" disabled>' + esc(nameIt(k)) + "</button>";
  root.innerHTML = '<h2>Teach it bucks and does</h2><div id="tminebox"></div>'
    + '<div class="tcols"><div class="card tmain"><div class="task" aria-live="polite"><h3 id="tq"></h3><span class="note" id="tof"></span></div>'
    + '<div class="tpic" id="tpic"></div><p class="note tguess" id="tguess"></p>'
    + '<div class="tbtns" role="group" aria-labelledby="tq">' + btn("buck") + btn("doe") + btn("fawn") + btn("deer") + btn("notdeer") + btn("none") + btn("skip", "ghost")
    + '<button class="btn tbtn ghost" type="button" id="tnext" title="Leave the rest of this photo unlabeled">Next photo</button></div>'
    + '<div class="row"><label>Other species <select id="tspecies" disabled><option value="">choose…</option>'
    + species.map(c => '<option value="' + esc(c) + '">' + esc(c) + "</option>").join("") + "</select></label>"
    + '<button class="btn" type="button" id="tundo" disabled>Undo</button></div>'
    + (off.size ? '<p class="note">Not in the list (turned off in <a href="#settings/animals">Settings → Animals</a>): ' + esc([...off].sort().join(", ")) + "</p>" : "")
    // under the photo, not over it: the photo, its question and the answers are the first thing on the screen
    + '<p class="note" id="tabout">Name the animals in your own photos, the ones it’s least sure about first. They stay on this server. '
    + "Not sure? Tap <b>Deer, can’t tell</b> or <b>Skip</b>: a wrong label hurts more than a missing one. Hunting decisions are yours: this only sorts photos.</p></div>"
    + '<div class="tside"><div class="card" id="tprogcard"></div><div class="card" id="ttraincard"></div></div></div>';
  root.querySelectorAll("button[data-label]").forEach(b => b.onclick = () => tap(b.dataset.label));
  root.querySelector(".tbtns").addEventListener("click", e => { if (tooSoon(e, performance.now())) e.stopPropagation(); }, true);
  const sp = $("tspecies"); sp.onchange = () => { const v = sp.value; sp.value = ""; if (v) tap(v); };
  $("tundo").onclick = undo; $("tnext").onclick = nextPhoto;
  side();
}
const NONE = () => (T.embedded ? "Nothing left to label right now. New photos add more." : "Nothing to label yet: animals appear here once photos are processed with the detection models installed.")
  + (T.to_embed ? " " + T.to_embed.toLocaleString() + " older photos are still being prepared for labeling." : "");
let hadFocus = null;
function draw() {
  if (!root || !$("tpic")) return;
  $("tminebox").innerHTML = mineHtml();
  const it = P && P.cur;
  const act = document.activeElement; if (act && act.matches && act.matches(".tbtn, #tspecies") && !it) hadFocus = act;
  root.querySelectorAll(".tbtn, #tspecies").forEach(b => { b.disabled = !it; });
  $("tnext").hidden = !P || P.n < 2; $("tundo").disabled = !last.length;
  $("tq").textContent = it ? "What is the outlined animal?" : stopped ? "Photos can’t be shown" : waiting ? "What is this animal?" : "Nothing to label right now";
  $("tof").textContent = it && P.n > 1 ? "Animal " + it.k + " of " + P.n + " in this photo" : "";
  const pct = it && Number.isFinite(it.guess_prob) ? " (" + Math.round(100 * it.guess_prob) + "%)" : "";
  $("tguess").innerHTML = it ? (it.ans ? "You labeled it: <b>" + esc(nameIt(it.ans)) + "</b> · " : "") + "Its guess: " + esc(it.guess) + pct + " · " + esc(it.camera) + " · " + esc(when(it.ts))
    + "<br>" + (P.n > 1 ? "Tap another animal to name it, or the photo to see all of it." : "Tap the photo to see all of it.") : "&nbsp;<br>&nbsp;";
  const pic = $("tpic");
  if (!it) {
    pic.dataset.pid = "";
    pic.innerHTML = stopped ? '<div class="tsay" role="alert"><p>' + esc(stopped.text) + '</p><button class="btn" type="button" id="tagain">Try again</button></div>'
      : waiting ? '<p class="tsay spin">Loading the next photo…</p>' : '<p class="tsay">' + esc(NONE()) + "</p>";
    if ($("tagain")) $("tagain").onclick = again;
    return;
  }
  if (pic.dataset.pid !== String(P.pid)) {
    pic.dataset.pid = P.pid;
    pic.innerHTML = '<div class="tshot"><button type="button" class="tfull" id="tfull" aria-label="See the whole photo"><img alt="Photo from your camera" src="' + esc(P.url) + '"></button></div>';
    const s = pic.firstChild; s.style.setProperty("--ar", P.ar);
    s.onclick = e => {
      const r = s.getBoundingClientRect(), key = e.detail === 0, b = e.target.closest(".tbox");      // the keyboard has picked already
      const c = key ? b && P.items.find(x => String(x.det_id) === b.dataset.det) : hit(drawn(P.items, P.cur), P.area, e.clientX - r.left, e.clientY - r.top, r.width, r.height);
      if (busy) return;
      const near = e.target.closest(".tnear"); if (near) { whole(near); return; }
      if (c && c !== P.cur) { P.cur = c; draw(); if (key) $("tfull").focus({preventScroll: true}); } else whole();
    };
  }
  const s = pic.firstChild, A = P.area, side4 = c => [["left", (c.x - A[0]) / A[2]], ["top", (c.y - A[1]) / A[3]], ["right", 1 - (c.x + c.w - A[0]) / A[2]], ["bottom", 1 - (c.y + c.h - A[1]) / A[3]]]
    .map(([k, v]) => k + ":max(3px,calc(" + (100 * v).toFixed(3) + "% - 6px))").join(";");
  s.querySelectorAll(".tbox").forEach(b => b.remove());
  s.insertAdjacentHTML("beforeend", drawn(P.items, it).map(c => c === it ? '<span class="tbox on" style="' + side4(c) + '"></span>'
    : '<button type="button" class="tbox" data-det="' + esc(c.det_id) + '" style="' + side4(c) + '" aria-label="Animal ' + c.k + " of " + P.n + (c.done ? ", you said " + esc(nameIt(c.ans)) + ". Change it" : ". Name it next") + '">'
      + (c.done ? '<span class="tans">✓' + (touching(c, it) ? "" : " " + esc(nameIt(c.ans))) + "</span>" : "") + "</button>").join(""));
  const z = closeUp(it, A), had = s.querySelector(".tnear");
  if (had && (!z || had.dataset.det !== String(it.det_id))) had.remove();
  if (z && !(had && had.isConnected)) {
    const b = document.createElement("button"), im = new Image();
    b.type = "button"; b.className = "tnear"; b.dataset.det = it.det_id; b.hidden = true; b.setAttribute("aria-label", "Close-up of the outlined animal. See it large");
    b.style[z.side] = "4px"; b.style.width = (100 * z.wide).toFixed(2) + "%";
    im.alt = ""; im.onload = () => { b.hidden = false; }; im.onerror = () => b.remove();      // the photo is still there
    im.src = "web/api/teach/crop/" + it.det_id + "?view=small"; b.append(im); s.append(b);
  }
  if (hadFocus && hadFocus.isConnected && (!document.activeElement || document.activeElement === document.body)) hadFocus.focus({preventScroll: true});
  hadFocus = null;
}
async function train() {
  const m = $("tmsg"); m.className = "msg"; m.textContent = "Training…";
  try { const r = await call("web/api/teach/train", {method: "POST", btn: $("ttrain"), ok: x => "Trained: " + x.result.summary, timeout: 600e3}); m.textContent = ""; T = r; side(); poll(); }
  catch (e) { m.textContent = ""; }
}
async function revert() {
  if (!confirm("Go back to the starter classifier? Your labels stay, so you can train again later.")) return;
  try { T = await call("web/api/teach/revert", {method: "POST", btn: $("trevert"), ok: "Back to the starter classifier: your labels are kept"}); } catch (e) { return; }
  side(); poll();
}
let pollTimer = null;
function poll() { clearTimeout(pollTimer); pollTimer = setTimeout(async () => { try { T = await call("web/api/teach"); side(); if (T.reclassify_pending) poll(); } catch (e) { /* later */ } }, 3000); }
async function show(el) {
  root = el; root.innerHTML = '<p class="spin">Loading…</p>';
  if (mine && mine.shown) mine = null;                              // an earlier photo's note: gone on the next visit
  const my = ++seq;
  P = null; stopped = loading = null; waiting = false; fails = 0; made.forEach(p => { p.shown = true; }); queue = []; pre = new Map(); last = []; passed.clear(); failed.clear(); tidy();
  try {
    T = await call("web/api/teach"); if (my !== seq) return;
    shell();
    if (mine) { mine.shown = true; queue = [mine.crop]; }
    step();
  } catch (e) { root.innerHTML = "<h2>Teach it bucks and does</h2><div class=\"banner\">" + esc(e.message) + "</div>"; }
}
window.chfTeach = {show, forPhoto, large, arrange, nextOf, drawn, hit, areaOf, touching, closeUp, tooSoon};
})();
