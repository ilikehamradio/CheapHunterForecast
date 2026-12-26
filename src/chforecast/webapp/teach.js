// "Teach it" page of the web app: label crops of your own photos (deer first), then train on the server.
// Admin only (the whole web app is). Crops come from this server's photos and stay here.
"use strict";
(function () {
const $ = id => document.getElementById(id);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
// through the toast helper (toast.js): a label, train or revert that fails toasts why
const call = (path, opts) => window.chfToast.send(path, opts);
const NAMES = Object.assign(Object.create(null), {buck: "Buck", doe: "Doe", fawn: "Fawn", deer: "Deer, can’t tell", notdeer: "Not a deer", none: "Not an animal", skip: "Skip"});   // read by a label: nothing inherited
const plural = (n, w) => n + " " + w + (n === 1 ? "" : (w.endsWith("s") ? "es" : "s"));
let T = null, queue = [], cur = null, last = [], busy = false, root = null;
// the photo viewer's "Wrong animal?" (app.js): that photo's animals come first, under a note naming the photo with a
// way back to where it was opened; once they're done the note says so, and the usual queue goes on
let mine = null;     // {pid, cap, back, n, done}
function forPhoto(crops, cap, back) { mine = {pid: crops[0].photo_id, cap: String(cap || "").replace(/\s+/g, " ").trim(), back, n: crops.length, crops: crops.slice()}; }
function mineHtml() {
  if (!mine) return "";
  const on = cur && cur.photo_id === mine.pid, k = on ? mine.n - mine.crops.length : 0;
  return '<div class="banner" role="note" id="tmine">' + (on
      ? "<b>Fixing the photo you picked</b> (" + esc(mine.cap) + ")" + (mine.n > 1 ? ": animal " + k + " of " + mine.n : "") + ". Tap what it really is."
      : "<b>Done with that photo.</b> It counts as you said right away, and photos that look the same follow.")
    + ' <a href="' + esc(mine.back) + '" id="tback">‹&nbsp;Back to the photos</a></div>';
}

function progressHtml() {
  const n = T.counts, need = T.recommend_per_class;
  const bar = (k, w) => { const v = n[k] || 0, pct = Math.min(100, Math.round(100 * v / (T.good_per_class || need)));
    return '<div class="tbar"><span>' + plural(v, w) + '</span><i style="width:' + pct + '%"></i></div>'; };
  const others = Object.keys(n).filter(k => !["buck", "doe", "fawn", "skip"].includes(k) && n[k]).map(k => (NAMES[k] || k) + " " + n[k]).join(", ");
  return '<div class="tprog">' + bar("buck", "buck") + bar("doe", "doe") + bar("fawn", "fawn") + "</div>"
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
function render() {
  if (!root) return;
  const crop = cur ? '<div class="tcrop"><img alt="Animal from your camera" src="web/api/teach/crop/' + cur.det_id + '"></div>'
      + '<p class="note tguess">' + (cur.label ? "You labeled it: " + esc(NAMES[cur.label] || cur.label) + " · " : "") + "Its guess: " + esc(cur.guess) + " (" + Math.round(100 * cur.guess_prob) + "%) · " + esc(cur.camera) + " · " + esc((cur.ts || "").replace("T", " ")) + "</p>"
    : '<p class="note">' + (T.embedded ? "Nothing left to label right now. New photos add more." : "Nothing to label yet: crops appear once photos are processed with the detector and embedder installed.")
      + (T.to_embed ? " " + T.to_embed.toLocaleString() + " older photos are still being prepared for labeling." : "") + "</p>";
  const off = new Set(T.species_off || []);
  const species = T.classes.filter(c => !["buck", "doe", "fawn", "deer", "none"].includes(c) && !off.has(c)).sort();
  const btn = (k, cls) => '<button class="btn tbtn ' + (cls || "") + '" type="button" data-label="' + k + '"' + (cur ? "" : " disabled") + ">" + esc(NAMES[k] || k) + "</button>";
  root.innerHTML = '<h2>Teach it bucks and does</h2>' + mineHtml()
    + '<p class="note">Tap what each animal is. Deer come first, the ones it’s least sure about. The crops come from your own photos and stay on this server. '
    + "Not sure? Tap <b>Deer, can’t tell</b> or <b>Skip</b>: a wrong label hurts more than a missing one. Hunting decisions are yours: this only sorts photos.</p>"
    + '<div class="card">' + progressHtml() + crop
    + '<div class="tbtns">' + btn("buck", "primary") + btn("doe", "primary") + btn("fawn") + btn("deer") + btn("notdeer") + btn("none") + btn("skip", "ghost") + "</div>"
    + '<div class="row"><label>Other species <select id="tspecies"' + (cur ? "" : " disabled") + '><option value="">choose…</option>'
    + species.map(c => '<option value="' + esc(c) + '">' + esc(c) + "</option>").join("") + "</select></label>"
    + '<button class="btn" type="button" id="tundo"' + (last.length ? "" : " disabled") + ">Undo</button></div>"
    + (off.size ? '<p class="note">Not in the list (turned off in <a href="#settings/animals">Settings → Animals</a>): ' + esc([...off].sort().join(", ")) + "</p>" : "") + "</div>"
    + '<div class="card"><h3>Train</h3><p class="note">' + headText() + "</p>"
    + '<div class="row"><button class="btn primary" type="button" id="ttrain"' + (T.can_train ? "" : " disabled") + ">Train now</button>"
    + (T.trained ? '<button class="btn" type="button" id="trevert">Revert to the starter</button>' : "")
    + '<span class="msg" id="tmsg"></span></div>'
    + (T.trained && T.trained.summary ? '<p class="note">Last training: ' + esc(T.trained.summary) + "</p>" : "")
    + (T.reclassify_pending ? '<p class="note spin">Relabeling your photos…</p>' : (T.last_reclassify ? '<p class="note">Relabeled ' + T.last_reclassify.changed.toLocaleString() + " boxes; " + T.last_reclassify.photos_recounted.toLocaleString() + " photos changed their counts.</p>" : ""))
    + "<p class=\"note\">Training runs on this server in a few seconds, then every stored photo is relabeled and the visits and forecast are recounted. Your labels and what it learned stay in this server’s data folder (and its backups); they’re never sent anywhere. Revert goes back to the starter and keeps your labels.</p></div>";
  root.querySelectorAll("button[data-label]").forEach(b => b.onclick = () => tap(b.dataset.label));
  const sp = $("tspecies"); if (sp) sp.onchange = () => { if (sp.value) tap(sp.value); };
  const u = $("tundo"); if (u) u.onclick = undo;
  const tr = $("ttrain"); if (tr) tr.onclick = train;
  const rv = $("trevert"); if (rv) rv.onclick = revert;
}
async function fill() {
  if (queue.length) return;
  const r = await call("web/api/teach/next?limit=12");
  const seen = new Set(last.map(x => x.det_id).concat(mine ? mine.done || [] : []));
  queue = r.crops.filter(c => !seen.has(c.det_id));
}
async function advance() {
  if (mine && mine.crops.length) { cur = mine.crops.shift(); (mine.done = mine.done || []).push(cur.det_id); render(); return; }
  await fill(); cur = queue.shift() || null; render(); }
async function tap(label) {
  if (!cur || busy) return; busy = true;
  try { T = await call("web/api/teach/label", {method: "POST", body: {det_id: cur.det_id, label}, ok: null}); last.push(cur); if (last.length > 20) last.shift(); await advance(); }
  catch (e) { /* toasted; the next crop shows when it worked */ }
  finally { busy = false; }
}
async function undo() {
  const x = last[last.length - 1]; if (!x) return;
  try { T = await call("web/api/teach/label/" + x.det_id, {method: "DELETE", btn: $("tundo"), ok: null}); } catch (e) { return; }
  last.pop(); if (cur) queue.unshift(cur); cur = x; render();
}
async function train() {
  const m = $("tmsg"); m.className = "msg"; m.textContent = "Training…";
  try { const r = await call("web/api/teach/train", {method: "POST", btn: $("ttrain"), ok: x => "Trained: " + x.result.summary, timeout: 600e3}); T = r; render(); poll(); }
  catch (e) { m.textContent = ""; }
}
async function revert() {
  if (!confirm("Go back to the starter classifier? Your labels stay, so you can train again later.")) return;
  try { T = await call("web/api/teach/revert", {method: "POST", btn: $("trevert"), ok: "Back to the starter classifier: your labels are kept"}); } catch (e) { return; }
  queue = []; await advance(); poll();
}
let pollTimer = null;
function poll() { clearTimeout(pollTimer); pollTimer = setTimeout(async () => { try { T = await call("web/api/teach"); render(); if (T.reclassify_pending) poll(); } catch (e) { /* later */ } }, 3000); }
async function show(el) {
  root = el; root.innerHTML = '<p class="spin">Loading…</p>';
  if (mine && !mine.crops.length && mine.shown) mine = null;        // an earlier photo's note: gone on the next visit
  try { T = await call("web/api/teach"); queue = []; if (mine) mine.shown = true; await advance(); }
  catch (e) { root.innerHTML = "<h2>Teach it bucks and does</h2><div class=\"banner\">" + esc(e.message) + "</div>"; }
}
window.chfTeach = {show, forPhoto};
})();
