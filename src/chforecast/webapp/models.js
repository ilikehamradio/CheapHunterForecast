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

// your own species model (classifier.json) and photos labelled by another model (server: teach.py)
function speciesModel(L) {
  if (!L) return "";
  const n = (L.other_model || {}).photos || 0;
  // what labels new photos is the head in use (L.head), not whether a classifier.json is in the models folder: a
  // file that couldn't be loaded leaves the built-in list in use, and the card says so
  const inUse = (L.head || "").split("+")[0], idle = L.own_model && inUse === "starter";
  let h = '<div class="mown"><p><b>Species model:</b> ' + esc(inUse === "custom" || (L.own_model && !inUse) ? "your own (classifier.json)" : "the built-in species list")
    + ((L.head || "").endsWith("+trained") ? ", plus what you taught it (Teach)" : "") + "</p>";
  if (idle) h += '<div class="banner">There’s a classifier.json in the models folder, but this server isn’t using it, so new photos are labelled with the built-in species list'
    + (L.own_model_error ? " (it couldn’t be loaded: " + esc(L.own_model_error) + ")" : "") + ". Install it again below to check it.</div>";
  if (L.relabel_pending) h += '<p class="note">Updating animal labels… (the progress line at the top of the page shows how far along it is)</p>';
  if (L.classified && n && !L.relabel_chosen) h += '<div class="banner">' + n.toLocaleString() + " photo" + (n === 1 ? " was" : "s were")
    + " labelled by a different species model than this server has. Install that model (classifier.json) to keep them consistent, or relabel them all with this server’s model."
    + '<div class="row"><button class="btn" type="button" data-m="relabel">Relabel with this server’s model</button></div></div>';
  // a real button opens the file picker (the input stays hidden): text that opens one doesn't look clickable
  h += '<p><b>Install your own species model</b></p>'
    + '<div class="row"><button class="btn" type="button" data-for="headfile" aria-describedby="headnote">Upload classifier.json…</button>'
    + '<input type="file" id="headfile" accept=".json,application/json" data-m="headfile" hidden tabindex="-1"><span class="msg" data-m="headmsg"></span></div>'
    + '<p class="note" id="headnote">A classifier.json you made with the export tools (classes, coef, intercept) for this server’s embedder. The one it replaces is kept as classifier.json.bak, and your photos are labelled again with the new one. It stays on your server. You’re responsible for the model you install.</p></div>';
  return h;
}

function render(el, opts) {
  opts = opts || {};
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
    if (!running && (job.state === "error" || job.state === "cancelled")) html += '<div class="banner bad mfail">' + esc(friendly(job.error)) + "</div>";
    if (!running && job.state === "done" && ready && (job.installed || []).length) html += '<p class="note">Downloaded and checked. New photos are being looked at now.</p>';
    if (msg) html += '<p class="note">' + esc(msg) + "</p>";
    if (opts.settings) html += speciesModel(d.labels);

    const acts = [];
    if (running) acts.push('<button class="btn" type="button" data-m="cancel">Stop</button>');
    else if (need) acts.push('<button class="btn primary mbtn" type="button" data-m="download">' + (job.state === "error" || job.state === "cancelled" ? "Try again" : "Download models") + "</button>");
    html += '<div class="row macts">' + acts.join("") + '<span class="msg" data-m="msg"></span></div>'
      + '<p class="note">Made by Microsoft AI for Good Lab (MegaDetector) and the Imageomics Institute (BioCLIP), under free, open licences.</p>';

    // the details: what exactly, from where, how it's checked, the offline way, and the check/replace actions
    const st = {ok: "installed, matches", unchecked: "installed (not checked yet)", other: "installed, your own copy (doesn’t match)", missing: "not installed"};
    html += '<details class="mdetails"' + (open ? " open" : "") + "><summary>Details</summary>"
      + '<table class="form mtable"><tr><th>File</th><th>Size</th><th>Status</th></tr>' + d.files.map(f => "<tr><td><code>" + esc(f.name) + "</code><br><small class=\"note\">" + esc(f.what) + "</small></td><td>" + MB(f.size) + "</td><td>" + esc(st[f.state] || f.state) + "</td></tr>"
        + '<tr><td colspan="3"><small class="note">SHA-256 <code class="hash">' + esc(f.sha256) + "</code></small></td></tr>").join("") + "</table>"
      + '<p class="note">From this project’s GitHub release <code>' + esc(d.release) + "</code>: <code>" + esc(d.source) + "/</code> (hosts: " + d.hosts.map(h => "<code>" + esc(h) + "</code>").join(", ") + "). "
      + "The server checks each file against the SHA-256 above, which is built into the server, and throws away anything that doesn’t match. "
      + "Only the files are requested: nothing about you, your location or your photos is sent.</p>"
      + '<p class="note">Credits: MegaDetector v6 (MDV6-apa-rtdetr-c), Microsoft AI for Good Lab, Apache-2.0; BioCLIP, Imageomics Institute, MIT. Converted to ONNX by this project, which isn’t made or endorsed by them. Licence texts are attached to the release.</p>'
      + '<p class="note">No internet on the server, or want to build them yourself? Copy <code>megadetector.onnx</code> and <code>embedder.onnx</code> into <code>' + esc(d.models_dir) + "</code> (setup guide, step 3). The server finds them within a minute, no restart needed.</p>"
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
        plain: x => "Not installed: " + x, ok: "Installed your species model: your photos are being labelled again with it"});
      draw(j);
    } catch (e) { if (m) m.textContent = ""; input.value = ""; }
  }
  async function act(what, b) {
    if (what === "relabel" && !confirm("Relabel every photo with this server’s species model? Labels that came from the other model are replaced.")) return;
    const m = el.querySelector('[data-m="msg"]');
    if (what === "check" && m) m.textContent = "Checking the files (a few seconds)…";
    const done = {download: "Download started", replace: "Download started", cancel: "Download stopped", relabel: "Relabelling with this server’s species model",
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
window.chfModels = {render, speciesModel};
})();
