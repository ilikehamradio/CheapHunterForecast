// The detection models card (server side: model_download.py, /web/api/admin/models), shared by the setup wizard
// (setup.js) and Settings (app.js). Plain words, one big button, a progress bar with time left, a friendly error
// with Try again; file names, hashes and where they come from are under "Details". The download runs on the
// server, which checks every file's SHA-256 before using it; this page only starts it and shows its progress.
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const MB = n => Math.round(n / 1e6).toLocaleString() + " MB";

// through the toast helper (toast.js): a change toasts how it went
const api = (path, opts) => window.chfToast.send(path, opts);

// the server's error, in plain words (the exact message stays under Details)
function friendly(e) {
  e = String(e || "");
  if (/couldn.t write/i.test(e)) return "The server can’t save files in its models folder. See Details, and the setup guide’s step 3.";
  if (/disk space/i.test(e)) return "Your server doesn’t have enough free disk space for the models (about 500 MB). Free up some space, then try again.";
  if (/SHA-256|size|more data/i.test(e)) return "The download got damaged on the way, so the server threw it away to keep you safe. Please try again.";
  if (/already running/i.test(e)) return "A download is already running on this server. Give it a few minutes.";
  if (/cancelled/i.test(e)) return "The download was stopped. Press Try again to carry on where it left off.";
  if (/40[34]|410|redirect|refus/i.test(e)) return "The download isn’t available right now. Please try again later, or see Details for another way.";
  return "The server couldn’t reach GitHub to download the models. Check that the server is connected to the internet, then try again. It carries on where it left off.";
}
const ago = s => s < 60 ? "less than a minute" : s < 3600 ? Math.round(s / 60) + " minute" + (Math.round(s / 60) === 1 ? "" : "s") : (s / 3600).toFixed(1) + " hours";

// your own species model (classifier.json) and photos labeled by another model (server: teach.py)
function speciesModel(L) {
  if (!L) return "";
  const n = (L.other_model || {}).photos || 0;
  // what labels new photos is the head in use (L.head), not whether a classifier.json is in the models folder: a
  // file that couldn't be loaded leaves the built-in list in use, and the card says so
  const inUse = (L.head || "").split("+")[0], idle = L.own_model && inUse === "starter";
  let h = '<div class="mown"><p><b>Species model:</b> ' + esc(inUse === "custom" || (L.own_model && !inUse) ? "your own (classifier.json)" : "the built-in species list")
    + ((L.head || "").endsWith("+trained") ? ", plus what you taught it (Teach)" : "") + "</p>";
  if (idle) h += '<div class="banner" data-prio="4">There’s a classifier.json in the models folder, but this server isn’t using it, so new photos are labeled with the built-in species list'
    + (L.own_model_error ? " (it couldn’t be loaded: " + esc(L.own_model_error) + ")" : "") + ". Install it again below to check it.</div>";
  if (L.relabel_pending) h += '<p class="note">Updating animal labels… (the progress line at the top of the page shows how far along it is)</p>';
  if (L.classified && n && !L.relabel_chosen) h += '<div class="banner" data-prio="5">' + n.toLocaleString() + " photo" + (n === 1 ? " was" : "s were")
    + " labeled by a different species model than this server has. Install that model (classifier.json) to keep them consistent, or relabel them all with this server’s model."
    + '<div class="row"><button class="btn" type="button" data-m="relabel">Relabel with this server’s model</button></div></div>';
  // a real button opens the file picker (the input stays hidden): text that opens one doesn't look clickable
  h += '<p><b>Install your own species model</b></p>'
    + '<div class="row"><button class="btn" type="button" data-for="headfile" aria-describedby="headnote">Upload classifier.json…</button>'
    + '<input type="file" id="headfile" accept=".json,application/json" data-m="headfile" hidden tabindex="-1"><span class="msg" data-m="headmsg"></span></div>'
    + '<p class="note" id="headnote">A classifier.json you made with the export tools (classes, coef, intercept) for this server’s embedder. The one it replaces is kept as classifier.json.bak, and your photos are labeled again with the new one. It stays on your server. You’re responsible for the model you install.</p></div>';
  return h;
}

// Detection models shows at most one orange notice (U6): the most pressing one, by data-prio (a failed download, the
// re-check after a model switch, BioCLIP 2 ready, an unused classifier.json, photos from another model). The others
// stay where they are with their buttons, as plain notes, so nothing is out of reach and there's one piece of advice.
function oneNotice(root) {
  if (!root) return;
  const bs = [...root.querySelectorAll(".banner[data-prio]")].sort((a, b) => a.dataset.prio - b.dataset.prio);
  bs.forEach((b, i) => b.classList.toggle("quiet", i > 0));
}
function render(el, opts) {
  opts = opts || {};
  el.dataset.mroot = "";
  let timer = null, samples = [], open = false;
  const stop = () => { clearTimeout(timer); timer = null; };

  function eta(done, total) {
    const now = Date.now() / 1000;
    samples.push([now, done]); samples = samples.filter(s => now - s[0] < 30);
    if (samples.length < 3) return "working out the time left…";
    const [t0, d0] = samples[0], rate = (done - d0) / (now - t0);
    if (!(rate > 0)) return "waiting for the connection…";
    const s = (total - done) / rate;
    return (s < 60 ? "" : "about ") + ago(s) + " left";          // never "about less than a minute"
  }

  function draw(d, msg) {
    const job = d.job || {}, running = job.state === "running";
    const need = d.files.filter(f => f.state === "missing").reduce((a, f) => a + f.size, 0);
    const ready = d.detector_installed && d.classifier !== "Unclassified";
    let html = "";
    if (running) {
      let total = 0, done = 0;
      Object.values(job.files || {}).forEach(j => { if (j.state !== "kept") { total += j.total; done += j.done; } });
      const pct = total ? Math.min(100, Math.floor(done * 100 / total)) : 0;
      const checking = Object.values(job.files || {}).some(j => j.state === "checking");
      html += "<p><b>Downloading the animal-spotting models…</b></p>"
        + '<div class="mprog"><progress max="100" value="' + pct + '" aria-label="Download progress">' + pct + "%</progress><b>" + pct + "%</b></div>"
        + '<p class="note">' + MB(done) + " of " + MB(total) + " · " + esc(checking && pct >= 99 ? "checking the files…" : eta(done, total)) + "</p>"
        + '<p class="note">You can leave this page or close the browser: the server keeps downloading, and starts using the models by itself when they’re ready.</p>';
    } else if (ready && need && d.embedder && d.embedder.id === "bioclip") {
      samples = [];
      html += '<p class="ok mbig">✓ Ready: your server can spot animals and tell species apart.</p>'
        + '<div class="banner mnew" data-prio="3"><p><b>A better animal model is ready for you: BioCLIP 2.</b> It tells species apart better, most of all at night (on our test photos: 91 of 100 right before any teaching, up from 79).</p>'
        + "<p>It’s a one-time download of about <b>" + MB(need) + "</b>. Then the server checks again, in the background, the photos the old model wasn’t sure of. "
        + "Your own fixes are never changed, and you can undo the check. Until then, everything keeps working as it is.</p></div>";
    } else if (ready) {
      samples = [];
      html += '<p class="ok mbig">✓ Ready: your server can spot animals and tell species apart.</p>';
    } else if (d.installed && !d.detector_installed) {
      html += '<p class="ok mbig">✓ Downloaded. The server is loading the models…</p>';
    } else if (d.detector_installed) {
      html += '<p class="ok mbig">✓ Your server can spot animals.</p><p>The species part isn’t installed, so animals are counted but not told apart.</p>';
    } else {
      html += "<p>Your server needs its <b>animal-spotting brains</b>: two free AI models that find animals in your photos and tell a deer from a raccoon.</p>"
        + "<p>It’s a one-time download of about <b>" + MB(need || d.total_size) + "</b>. Until then, your photos wait safely in line.</p>";
    }
    if (!running && (job.state === "error" || job.state === "cancelled")) html += '<div class="banner bad mfail" data-prio="1">' + esc(friendly(job.error)) + "</div>";
    if (!running && job.state === "done" && ready && (job.installed || []).length) html += '<p class="note">Downloaded and checked. New photos are being looked at now.</p>';
    if (msg) html += '<p class="note">' + esc(msg) + "</p>";
    if (opts.settings) html += speciesModel(d.labels) + '<div data-m="recheck"></div>';

    const acts = [];
    if (running) acts.push('<button class="btn" type="button" data-m="cancel">Stop</button>');
    else if (need) acts.push('<button class="btn primary mbtn" type="button" data-m="download">' + (job.state === "error" || job.state === "cancelled" ? "Try again"
      : ready && d.embedder && d.embedder.id === "bioclip" ? "Download BioCLIP 2" : "Download models") + "</button>");
    html += '<div class="row macts">' + acts.join("") + '<span class="msg" data-m="msg"></span></div>'
      + '<p class="note">Made by Microsoft AI for Good Lab (MegaDetector) and the Imageomics Institute (BioCLIP 2), under free, open licenses.'
      + (d.embedder ? " Telling species apart with: " + esc(d.embedder.name) + "." : "") + "</p>";

    // the details: what exactly, from where, how it's checked, the offline way, and the check/replace actions
    const st = {ok: "installed, matches", unchecked: "installed (not checked yet)", other: "installed, your own copy (doesn’t match)", missing: "not installed"};
    html += '<details class="mdetails"' + (open ? " open" : "") + "><summary>Details</summary>"
      + '<table class="form mtable"><tr><th>File</th><th>Size</th><th>Status</th></tr>' + d.files.map(f => "<tr><td><code>" + esc(f.name) + "</code><br><small class=\"note\">" + esc(f.what) + "</small></td><td>" + MB(f.size) + "</td><td>" + esc(st[f.state] || f.state) + "</td></tr>"
        + '<tr><td colspan="3"><small class="note">SHA-256 <code class="hash">' + esc(f.sha256) + "</code>" + (f.url ? '<br>From <code class="hash">' + esc(f.url) + "</code>" : "") + "</small></td></tr>").join("") + "</table>"
      + '<p class="note">From this project’s GitHub releases (each file’s address is above; hosts: ' + d.hosts.map(h => "<code>" + esc(h) + "</code>").join(", ") + "). "
      + "The server checks each file against the SHA-256 above, which is built into the server, and throws away anything that doesn’t match. "
      + "Only the files are requested: nothing about you, your location or your photos is sent.</p>"
      + '<p class="note">Credits: MegaDetector v6 (MDV6-apa-rtdetr-c), Microsoft AI for Good Lab, Apache-2.0; BioCLIP 2 (and BioCLIP before it), Imageomics Institute, MIT. Converted to ONNX by this project, which isn’t made or endorsed by them. License texts are attached to the release.</p>'
      + '<p class="note">No internet on the server, or want to build them yourself? Copy <code>megadetector.onnx</code> and <code>embedder-bioclip2.onnx</code> into <code>' + esc(d.models_dir) + "</code> (setup guide, step 3). The server finds them within a minute, no restart needed. "
      + "A server that still has only <code>embedder.onnx</code> (BioCLIP) keeps using it until BioCLIP 2 is there; after that you can delete <code>embedder.onnx</code> to free about 345 MB.</p>"
      + (job.error ? '<p class="note">Last error: <code>' + esc(job.error) + "</code></p>" : "")
      + (opts.settings && !running ? '<div class="row"><button class="btn" type="button" data-m="check">Check the files</button>'
        + (d.files.some(f => f.state === "other") ? '<button class="btn" type="button" data-m="replace">Replace with the release’s files</button>' : "") + "</div>" : "")
      + "</details>";
    el.innerHTML = html;
    const det = el.querySelector("details"); if (det) det.ontoggle = () => { open = det.open; };
    el.querySelectorAll("button[data-m]").forEach(b => b.onclick = () => act(b.dataset.m, b));
    const file = el.querySelector('input[data-m="headfile"]');
    if (file) file.onchange = () => install(file);
    el.querySelectorAll("button[data-for]").forEach(b => b.onclick = () => { const i = el.querySelector("#" + b.dataset.for); i.value = ""; i.click(); });
    if (opts.onChange) opts.onChange(d);
    const rc = el.querySelector('[data-m="recheck"]');
    oneNotice(el);
    if (rc) recheck(rc);
    stop();
    const relabelling = d.labels && d.labels.relabel_pending;
    if (running || (d.installed && !d.detector_installed) || relabelling) timer = setTimeout(refresh, running ? 1000 : 3000);
  }
  async function refresh() {
    if (!document.body.contains(el)) { stop(); return; }
    try { draw(await api("web/api/admin/models")); } catch (e) { timer = setTimeout(refresh, 5000); }
  }
  async function install(input) {
    const f = input.files && input.files[0], m = el.querySelector('[data-m="headmsg"]');
    if (!f) return;
    if (m) { m.className = "msg"; m.textContent = "Installing…"; }
    try {
      const j = await api("web/api/admin/models/classifier", {method: "POST", raw: f, type: "application/json", fail: "Not installed",
        plain: x => "Not installed: " + x, ok: "Installed your species model: your photos are being labeled again with it"});
      draw(j);
    } catch (e) { if (m) m.textContent = ""; input.value = ""; }
  }
  async function act(what, b) {
    if (what === "relabel" && !confirm("Relabel every photo with this server’s species model? Labels that came from the other model are replaced.")) return;
    const m = el.querySelector('[data-m="msg"]');
    if (what === "check" && m) m.textContent = "Checking the files (a few seconds)…";
    const done = {download: "Download started", replace: "Download started", cancel: "Download stopped", relabel: "Relabeling with this server’s species model",
      check: d => d.files.every(f => f.state === "ok") ? "Checked: both files match the release" : d.files.some(f => f.state === "other") ? "Checked: a file isn’t the release’s (your own export, or damaged)" : "Checked the files"};
    try {
      samples = [];
      const d = await api("web/api/admin/models/" + (what === "replace" ? "download" : what), {method: "POST", body: what === "download" || what === "replace" ? {replace: what === "replace"} : {},
        btn: b, ok: done[what], plain: what === "download" || what === "replace" ? friendly : undefined});
      b.disabled = true;                              // until the card is drawn again
      draw(d);
    } catch (e) { if (m) m.textContent = ""; }
  }
  el.innerHTML = '<p class="spin">Loading…</p>';
  refresh();
  return {refresh, stop};
}
// ---------------------------------------------------------------- the re-check (server: recheck.py, switch.py)
// After the species model changed, the server reads again, in the background, the photos the old model wasn't sure
// of. Here: how far along it is, Pause / Resume, the threshold (with how many photos it would read, before it
// starts), and each run's "See what changed" (old against new, each opens the photo) with Undo for the whole run.
const NAMES = Object.assign(Object.create(null), {buck: "Buck", doe: "Doe", fawn: "Fawn", deer: "Deer", turkey: "Turkey", bear: "Black bear", coyote: "Coyote",
  raccoon: "Raccoon", rabbit: "Rabbit", bird: "Bird", squirrel: "Squirrel", opossum: "Opossum", fox: "Fox", bobcat: "Bobcat",
  hog: "Feral hog", skunk: "Skunk", armadillo: "Armadillo", dog: "Dog", cat: "Cat", elk: "Elk", other: "Other animal",
  animal: "Animal", none: "Not an animal"});      // read by a label, which can be any text: nothing inherited
const nm = k => NAMES[k] || String(k || "?");
const pct = p => p == null ? "" : " (" + Math.round(p * 100) + "% sure)";
const n = x => (x || 0).toLocaleString();
const RC = {timer: null, open: null, est: null};
function minutes(m) { return m == null ? "" : m < 2 ? "a minute or two" : m < 90 ? "about " + m + " minutes" : "about " + (m / 60).toFixed(1).replace(/\.0$/, "") + " hours"; }

async function recheck(el) {
  clearTimeout(RC.timer);
  let d;
  try { d = await api("api/v1/recheck"); } catch (e) { el.innerHTML = ""; return; }
  if (!document.body.contains(el)) return;
  const j = d.job, below = Math.round((d.below || 0.6) * 100);
  let h = "";
  if (d.notice) h += '<div class="banner mnotice" data-prio="2" role="status"><p><b>Your server now tells species apart with ' + esc(d.notice.name) + ".</b> "
    + "Photos it was already sure of keep their labels; the ones the old model (" + esc(d.notice.from_name) + ") was less than " + below + "% sure of are being checked again. "
    + "Your own fixes are never changed.</p>"
    + '<div class="row"><button class="btn" type="button" data-r="dismiss">OK, got it</button></div></div>';
  if (j) {
    const total = Math.max(j.total || 0, 1), p = Math.min(100, Math.floor((j.done || 0) * 100 / total));
    const what = j.embed ? (j.phase === "owner" ? "Reading the photos you labeled with the new model first…" : "Checking older photos with the new model…") : "Checking your photos again…";
    h += '<div class="mrecheck"><p><b>' + esc(j.paused ? "Paused: " + what.replace("…", "") : what) + "</b></p>"
      + '<div class="mprog"><progress max="100" value="' + p + '" aria-label="Re-check progress">' + p + "%</progress><b>" + p + "%</b></div>"
      + '<p class="note">' + n(j.done) + " of " + n(j.total) + " animals" + (j.photos_total ? " in " + n(j.photos_total) + " photos" : "")
      + (j.changed ? " · " + n(j.changed) + " changed so far" : "") + (j.minutes_left != null && !j.paused ? " · " + minutes(j.minutes_left) + " left" : "")
      + (j.failed ? " · " + n(j.failed) + " photo" + (j.failed === 1 ? "" : "s") + " couldn’t be read" : "") + "</p>"
      + '<p class="note">It runs in the background at a low priority, after any new photos. Your own fixes are never changed.</p>'
      + '<div class="row"><button class="btn" type="button" data-r="' + (j.paused ? "resume" : "pause") + '">' + (j.paused ? "Resume" : "Pause") + "</button></div></div>";
  }
  // the threshold, with what it would read before it's changed
  if (j && j.embed || d.notice) h += '<details class="mdetails" data-r="exp"' + (RC.open === "exp" ? " open" : "") + "><summary>Expert: which photos are checked again</summary>"
    + '<p class="note">Animals the old model was less sure of than this are read again with the new one. Higher checks more photos and takes longer.</p>'
    + '<div class="row"><label for="rcbelow">Less than</label> <select id="rcbelow" data-r="below">' + [40, 50, 60, 70, 80, 90, 100].map(v => '<option value="' + v + '"' + (v === below ? " selected" : "") + ">" + (v === 100 ? "every photo" : v + "% sure") + "</option>").join("") + "</select>"
    + ' <button class="btn" type="button" data-r="apply">Use this</button></div><p class="note" data-r="est" aria-live="polite"></p></details>';
  const runs = (d.runs || []).filter(r => r.boxes);
  if (runs.length) h += '<details class="mdetails" data-r="runs"' + (RC.open === "runs" ? " open" : "") + "><summary>See what changed</summary>"
    + runs.map(r => '<div class="mrun"><p>' + esc(r.at ? r.at.replace("T", " ").slice(0, 16) : "") + ": " + n(r.boxes) + " animal" + (r.boxes === 1 ? "" : "s") + " in " + n(r.photos) + " photo" + (r.photos === 1 ? "" : "s") + " got a new label"
      + (r.undone ? " (undone)" : "") + '</p><div class="row"><button class="btn" type="button" data-r="list" data-job="' + esc(r.job) + '">Show them</button>'
      + (r.undone ? "" : '<button class="btn" type="button" data-r="undo" data-job="' + esc(r.job) + '">Undo this check</button>') + '</div><div data-list="' + esc(r.job) + '"></div></div>').join("")
    + "</details>";
  el.innerHTML = h;
  oneNotice(el.closest("[data-mroot]"));
  el.querySelectorAll("details[data-r]").forEach(x => x.ontoggle = () => { RC.open = x.open ? x.dataset.r : (RC.open === x.dataset.r ? null : RC.open); });
  el.querySelectorAll("button[data-r]").forEach(b => b.onclick = () => ract(el, b));
  const sel = el.querySelector('[data-r="below"]');
  if (sel) { sel.onchange = () => estimate(el, +sel.value); estimate(el, +sel.value); }
  if (j && !j.paused) RC.timer = setTimeout(() => recheck(el), 4000);
}
async function estimate(el, v) {
  const out = el.querySelector('[data-r="est"]');
  if (!out) return;
  try {
    const c = await window.chfToast.send("api/v1/recheck/estimate?below=" + (v / 100));
    out.textContent = c.boxes ? "This would read " + n(c.photos) + " photo" + (c.photos === 1 ? "" : "s") + " (" + n(c.boxes) + " animals), " + minutes(c.minutes) + " on a typical home server." : "No photos left to check at this setting.";
  } catch (e) { out.textContent = ""; }
}
async function ract(el, b) {
  const w = b.dataset.r, job = b.dataset.job;
  try {
    if (w === "pause" || w === "resume") await api("api/v1/recheck/" + w, {method: "POST", body: {}, btn: b, ok: w === "pause" ? "Paused: it carries on where it stopped when you press Resume" : "Carrying on"});
    else if (w === "dismiss") await api("api/v1/recheck/notice/dismiss", {method: "POST", body: {}, btn: b, ok: null});
    else if (w === "apply") { const v = +el.querySelector('[data-r="below"]').value / 100; await api("web/api/admin/settings", {method: "PUT", body: {recheck_below: v}, btn: b, ok: "Saved: the check goes on with this setting"}); }
    else if (w === "undo") {
      if (!confirm("Put back the labels this check changed? Your own fixes stay as they are.")) return;
      const r = await api("api/v1/recheck/undo", {method: "POST", body: {job}, btn: b, ok: x => "Put back the labels in " + n(x.photos) + " photo" + (x.photos === 1 ? "" : "s")});
      void r;
    } else if (w === "list") { await list(el, job, b); return; }
  } catch (e) { return; }
  recheck(el);
}
async function list(el, job, b) {
  const box = el.querySelector('[data-list="' + job + '"]');
  if (!box) return;
  if (box.innerHTML) { box.innerHTML = ""; b.textContent = "Show them"; return; }
  let c;
  try { c = await api("api/v1/recheck/changes?job=" + encodeURIComponent(job) + "&limit=100"); } catch (e) { return; }
  b.textContent = "Hide them";
  const items = c.items || [], shots = items.map(x => ({pid: x.photo_id, cap: nm(x.old) + " → " + nm(x.new)}));
  box.innerHTML = '<ul class="mchanges">' + items.map((x, i) => '<li><a class="mchg" href="#" data-i="' + i + '"><img loading="lazy" alt="" src="web/api/teach/crop/' + x.det_id + '?view=small"><span><s>' + esc(nm(x.old)) + "</s>" + esc(pct(x.old_prob))
    + " → <b>" + esc(nm(x.new)) + "</b>" + esc(pct(x.new_prob)) + (x.owner ? ' <small class="note">you fixed it since</small>' : x.now && x.now !== x.new ? ' <small class="note">now ' + esc(nm(x.now)) + "</small>" : "") + "</span></a></li>").join("") + "</ul>"
    + (c.total > items.length ? '<p class="note">Showing the newest ' + items.length + " of " + n(c.total) + ".</p>" : "");
  box.querySelectorAll("a.mchg").forEach(a => a.onclick = e => { e.preventDefault(); if (window.chfOpenBox) window.chfOpenBox(shots, +a.dataset.i); });
}

window.chfModels = {render, speciesModel, recheck};
})();
