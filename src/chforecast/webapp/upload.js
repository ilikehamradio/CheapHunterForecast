// Upload photos (server side: uploads.py, upload_web.py): pick photos or a card's folder (or drag them in), pick the
// camera, and they're saved into the photo storage and checked like every other photo. Owner only: the shared
// view (guest.js) never loads this. Before the first upload to a storage, the write warning must be accepted.
// Settings → Photos has it as a card; the Photos tab opens the same thing in a dialog.
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const AT_ONCE = 2, TRIES = 4, SHOWN = 6;

class ApiError extends Error { constructor(m, status, body) { super(m); this.status = status; this.body = body || {}; } }
async function api(path, opts) {
  opts = opts || {};
  const r = await fetch(path, {method: opts.method || "GET", credentials: "same-origin",
    headers: opts.body !== undefined ? {"Content-Type": "application/json"} : {},
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined});
  let j = null; try { j = await r.json(); } catch (e) { /* empty */ }
  if (!r.ok) throw new ApiError(j && typeof j.detail === "string" ? j.detail : r.status + " " + r.statusText, r.status, j);
  return j;
}
const size = n => (window.chfStorage ? window.chfStorage.size(n) : n + " bytes");
const isJpegName = f => /\.jpe?g$/i.test(f.name) || f.type === "image/jpeg";
const plural = (n, one, many) => n.toLocaleString() + " " + (n === 1 ? one : many || one + "s");

// "42 added, 3 already there, 1 not a photo"
function summary(c) {
  const parts = [];
  if (c.added) parts.push(c.added.toLocaleString() + " added");
  if (c.already) parts.push(c.already.toLocaleString() + " already there");
  if (c.not_photo) parts.push(plural(c.not_photo, "not a photo", "not photos"));
  if (c.too_big) parts.push(c.too_big.toLocaleString() + " too big");
  if (c.failed) parts.push(c.failed.toLocaleString() + " didn’t upload");
  return parts.join(", ") || "Nothing uploaded";
}

// every file under a dropped folder (Chrome, Edge, Firefox, Safari all have webkitGetAsEntry)
async function dropped(dt) {
  const items = [...(dt.items || [])].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  if (!items.length) return [...(dt.files || [])];
  const out = [];
  async function walk(e) {
    if (e.isFile) { await new Promise(res => e.file(f => { out.push(f); res(); }, res)); return; }
    if (!e.isDirectory || e.name.startsWith(".")) return;
    const rd = e.createReader();
    for (;;) { const batch = await new Promise(res => rd.readEntries(res, () => res([]))); if (!batch.length) break; for (const x of batch) await walk(x); }
  }
  for (const e of items) await walk(e);
  return out;
}

// the write warning (uploads.WRITE_WARNING): every point, a tick box, then "Upload". true only for that.
function confirmWrite(w) {
  return new Promise(resolve => {
    const d = document.createElement("dialog"); d.className = "confirm photowarn"; d.setAttribute("aria-labelledby", "wrdlgh");
    d.innerHTML = '<h3 id="wrdlgh">' + esc(w.title) + '</h3><div class="banner bad disclaimer"><ul>' + w.points.map(p => "<li>" + esc(p) + "</li>").join("") + "</ul>"
      + '<label class="accept"><input type="checkbox" name="accept"> ' + esc(w.accept) + "</label></div>"
      + '<div class="row"><button class="btn" type="button" value="cancel">Cancel</button><button class="btn primary" type="button" value="on" disabled>Upload</button></div>';
    let ok = false;
    const tick = d.querySelector("[name=accept]"), on = d.querySelector('button[value="on"]');
    tick.onchange = () => { on.disabled = !tick.checked; };
    d.querySelectorAll("button").forEach(b => b.onclick = () => { ok = b.value === "on" && tick.checked; d.close(); });
    d.addEventListener("close", () => { d.remove(); resolve(ok); });
    document.body.appendChild(d); d.showModal(); d.querySelector('button[value="cancel"]').focus();
  });
}

// one photo: PUT with the file as the body, upload progress from XMLHttpRequest
function send(id, file, onProgress, run) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    run.xhrs.add(x);
    x.open("PUT", "api/v1/admin/uploads/" + encodeURIComponent(id) + "/files?name=" + encodeURIComponent(file.name));
    x.setRequestHeader("Content-Type", "application/octet-stream");
    x.upload.onprogress = e => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    x.onload = () => { run.xhrs.delete(x); let j = null; try { j = JSON.parse(x.responseText); } catch (e) { /* not json */ }
      if (x.status >= 200 && x.status < 300) resolve(j); else reject(new ApiError(j && j.detail ? j.detail : "HTTP " + x.status, x.status, j)); };
    x.onerror = x.ontimeout = () => { run.xhrs.delete(x); reject(new ApiError("The connection dropped", 0)); };
    x.onabort = () => { run.xhrs.delete(x); reject(new ApiError("Stopped", -1)); };
    x.send(file);
  });
}

function render(el, opts) {
  opts = opts || {};
  let INFO = null, files = [], skipped = {not_photo: 0, too_big: 0}, run = null;
  el.innerHTML = '<p class="spin">Loading…</p>';
  async function load() {
    try { INFO = await api("api/v1/admin/uploads"); } catch (e) { el.innerHTML = '<p class="err">' + esc(e.message) + "</p>"; return; }
    draw();
  }
  function camOptions() {
    const last = (() => { try { return localStorage.getItem("chf-upload-camera") || ""; } catch (e) { return ""; } })();
    return INFO.cameras.map(c => '<option value="' + esc(c.camera) + '"' + (c.camera === last ? " selected" : "") + ">" + esc(c.name) + (c.name !== c.camera ? " (" + esc(c.camera) + ")" : "") + "</option>").join("")
      + '<option value="">New camera…</option>';
  }
  function draw() {
    const t = INFO.target, L = INFO.limits;
    let h = '<p class="note">Add trail-camera photos from this computer: pick photos, or a whole SD card’s folder. They’re checked for animals like every other photo.</p>';
    if (!t.ok) { el.innerHTML = h + '<p class="banner bad upprob">' + esc(t.problem) + "</p>"; return; }
    h += '<p class="upwhere">Saved to <b>' + esc(t.where) + "</b>, in a folder for each camera. Nothing there is ever overwritten or deleted.</p>";
    if (t.becomes_source) h += '<p class="note">Nothing is set up to hold photos yet, so they’re kept on this server, and the server reads photos from there from now on.</p>';
    if (INFO.connections && INFO.connections.length > 1) h += '<label class="f" for="upconn">Save with</label><select id="upconn">'
      + INFO.connections.map(c => '<option value="' + esc(c.name) + '"' + (c.name === t.connection ? " selected" : "") + ">" + esc(c.label) + (c.detail ? " · " + esc(c.detail) : "") + (c.name === t.source_connection ? " (the photo source’s own)" : "") + "</option>").join("") + "</select>"
      + '<p class="note">A connection that can write to the same folder, if the photo source’s own can only read.</p>';
    h += '<p class="note upremind">' + (INFO.accepted ? "You accepted the warning about the server writing here" + (INFO.accepted_at ? " on " + esc(INFO.accepted_at.slice(0, 10)) : "") + ". Keep your own backup." : esc(INFO.reminder)) + "</p>";
    h += '<label class="f" for="upcam">Which camera are they from?</label><select id="upcam">' + camOptions() + "</select>"
      + '<input id="upnew" type="text" maxlength="64" placeholder="New camera’s name, e.g. North feeder" aria-label="New camera’s name" hidden>'
      + '<div class="updrop" id="updrop" tabindex="-1"><p><b>Drag photos or a card’s folder here</b></p><p class="note">or</p><div class="row">'
      + '<button class="btn primary" type="button" data-for="upfiles">Choose photos</button><input id="upfiles" type="file" accept="image/jpeg,.jpg,.jpeg" multiple hidden>'
      + '<button class="btn" type="button" data-for="updir">Choose a folder</button><input id="updir" type="file" webkitdirectory multiple hidden></div>'
      + '<p class="note">JPEG photos, up to ' + size(L.max_file_bytes) + " each and " + L.max_files.toLocaleString() + " at a time.</p></div>"
      + '<div id="uppick"></div><div id="uprun" aria-live="polite"></div><p class="msg" id="upmsg"></p>';
    el.innerHTML = h;
    const cam = el.querySelector("#upcam"), nw = el.querySelector("#upnew");
    const showNew = () => { nw.hidden = cam.value !== ""; if (!nw.hidden) nw.focus(); };
    cam.onchange = showNew; if (!INFO.cameras.length) { nw.hidden = false; }
    const conn = el.querySelector("#upconn");
    if (conn) conn.onchange = async () => { conn.disabled = true; try { INFO = await api("api/v1/admin/uploads/connection", {method: "POST", body: {name: conn.value}}); draw(); }
      catch (e) { setMsg(e.message, true); conn.disabled = false; conn.value = t.connection; } };
    el.querySelectorAll("[data-for]").forEach(b => b.onclick = () => { const i = el.querySelector("#" + b.dataset.for); i.value = ""; i.click(); });
    el.querySelector("#upfiles").onchange = e => pick([...e.target.files]);
    el.querySelector("#updir").onchange = e => pick([...e.target.files]);
    const drop = el.querySelector("#updrop");
    drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = async e => { e.preventDefault(); drop.classList.remove("over"); pick(await dropped(e.dataTransfer)); };
    drawPick();
  }
  const setMsg = (text, bad) => { const m = el.querySelector("#upmsg"); if (m) { m.className = "msg " + (bad ? "err" : "okmsg"); m.textContent = text; } };
  function pick(list) {
    if (run) return;
    const L = INFO.limits;
    skipped = {not_photo: 0, too_big: 0};
    files = [];
    for (const f of list) {
      if (f.name.startsWith(".") || !isJpegName(f)) { if (!f.name.startsWith(".")) skipped.not_photo++; continue; }
      if (f.size > L.max_file_bytes) { skipped.too_big++; continue; }
      files.push(f);
    }
    if (files.length > L.max_files) { setMsg("That’s " + files.length.toLocaleString() + " photos: upload at most " + L.max_files.toLocaleString() + " at a time.", true); files = []; }
    drawPick();
  }
  function drawPick() {
    const box = el.querySelector("#uppick"); if (!box) return;
    if (!files.length && !skipped.not_photo && !skipped.too_big) { box.innerHTML = ""; return; }
    const bytes = files.reduce((a, f) => a + f.size, 0);
    box.innerHTML = '<p>' + (files.length ? "<b>" + plural(files.length, "photo") + "</b> picked (" + size(bytes) + ")." : "No JPEG photos in what you picked.")
      + (skipped.not_photo ? " " + plural(skipped.not_photo, "file isn’t a photo", "files aren’t photos") + " (left out)." : "")
      + (skipped.too_big ? " " + plural(skipped.too_big, "photo is", "photos are") + " too big (left out)." : "") + "</p>"
      + (files.length ? '<div class="row"><button class="btn primary" type="button" id="upgo">Upload ' + plural(files.length, "photo") + '</button><button class="btn" type="button" id="upclear">Clear</button></div>' : "");
    const go = box.querySelector("#upgo"); if (go) go.onclick = start;
    const cl = box.querySelector("#upclear"); if (cl) cl.onclick = () => { files = []; skipped = {not_photo: 0, too_big: 0}; drawPick(); };
  }
  function camera() {
    const cam = el.querySelector("#upcam"), nw = el.querySelector("#upnew");
    return (cam.value || nw.value).trim();
  }
  async function begin(camName, list, warning) {
    const body = {camera: camName, files: list.length, bytes: list.reduce((a, f) => a + f.size, 0)};
    if (warning) body.warning = warning;
    return api("api/v1/admin/uploads", {method: "POST", body});
  }
  async function start() {
    const camName = camera();
    if (!camName) { setMsg("Pick the camera, or type a new camera’s name.", true); return; }
    let warning = null;
    if (!INFO.accepted) {
      if (!await confirmWrite(INFO.warning)) { setMsg("Nothing was uploaded.", false); return; }
      warning = {accept: true, version: INFO.warning.version};
    }
    let imp;
    try { imp = await begin(camName, files, warning); }
    catch (e) {
      if (e.body && e.body.needs_ack) { INFO.accepted = false; INFO.warning = e.body.warning; return start(); }
      setMsg(e.message, true); return;
    }
    INFO.accepted = true;
    try { localStorage.setItem("chf-upload-camera", camName); } catch (e) { /* private mode */ }
    const list = files.slice(), was = skipped; files = []; skipped = {not_photo: 0, too_big: 0};
    run = {id: imp.id, camera: camName, list, next: 0, active: new Map(), done: 0, bytes: 0, total: list.reduce((a, f) => a + f.size, 0),
      counts: {added: 0, already: 0, not_photo: was.not_photo, too_big: was.too_big, failed: 0}, failed: [], stop: false, fatal: null, xhrs: new Set()};
    el.querySelector("#uppick").innerHTML = "";
    el.querySelectorAll("#upcam, #upnew, #upfiles, #updir, #upconn").forEach(x => { x.disabled = true; });
    drawRun();
    await Promise.all([...Array(Math.min(AT_ONCE, list.length)).keys()].map(worker));
    let fin = null;
    if (!run.fatal) { try { fin = await api("api/v1/admin/uploads/" + encodeURIComponent(run.id) + "/finish", {method: "POST", body: {}}); } catch (e) { /* closed already: the counts here stand */ } }
    try { INFO = await api("api/v1/admin/uploads"); } catch (e) { /* keep what we had */ }   // the new camera is in the list now
    const r = run; run = null; drawDone(r, fin);
    if (opts.onDone) opts.onDone(r.counts);
  }
  async function worker() {
    while (run && !run.stop && run.next < run.list.length) {
      const f = run.list[run.next++];
      const row = {file: f, p: 0}; run.active.set(f, row); drawRun();
      let res = null, err = null;
      for (let i = 0; i < TRIES && !run.stop; i++) {
        try { res = await send(run.id, f, p => { row.p = p; drawRun(); }, run); err = null; break; }
        catch (e) {
          err = e;
          if (e.status === -1) break;                                                 // stopped
          if (e.status === 409 && e.body && e.body.finished) {                        // closed meanwhile: carry on in a new one
            try { const imp = await begin(run.camera, run.list.slice(run.next - 1)); run.id = imp.id; continue; } catch (e2) { err = e2; }
          }
          if (e.status === 413) { res = {result: "too_big"}; err = null; break; }
          if (e.status === 409 || e.status === 507 || e.status === 403 || e.status === 401) { run.fatal = e.message; run.stop = true; break; }
          await new Promise(r => setTimeout(r, 1000 * 2 ** i));                       // a flaky connection: wait, try again
        }
      }
      run.active.delete(f);
      run.done++; run.bytes += f.size;
      const kind = res && run.counts[res.result] !== undefined ? res.result : "failed";
      run.counts[kind]++;
      if (kind === "failed") run.failed.push({file: f, why: err ? err.message : (res && res.message) || ""});
      drawRun();
    }
  }
  // the skeleton is drawn once per run (so the Stop button stays put); the counts and bars are updated in place
  function drawRun() {
    const box = el.querySelector("#uprun"); if (!box || !run) return;
    if (!box.querySelector("#upstat")) {
      box.innerHTML = '<p id="upstat"></p><div class="pbar" id="upbar" role="progressbar" aria-label="All photos" aria-valuemin="0" aria-valuemax="100"><i></i></div>'
        + '<ul class="upfiles" id="upfl"></ul><div class="row"><button class="btn" type="button" id="upstop">Stop</button></div>';
      box.querySelector("#upstop").onclick = async () => { if (!run) return; run.stop = true; run.xhrs.forEach(x => x.abort());
        try { await api("api/v1/admin/imports/" + encodeURIComponent(run.id) + "/cancel", {method: "POST", body: {}}); } catch (e) { /* finished already */ } };
    }
    const pct = run.total ? Math.min(100, Math.round(100 * (run.bytes + [...run.active.values()].reduce((a, r) => a + r.p * r.file.size, 0)) / run.total)) : 0;
    box.querySelector("#upstat").innerHTML = "<b>Uploading to camera “" + esc(run.camera) + "”</b>: " + run.done.toLocaleString() + " of " + run.list.length.toLocaleString() + " · " + esc(summary(run.counts));
    const bar = box.querySelector("#upbar"); bar.setAttribute("aria-valuenow", pct); bar.firstChild.style.width = pct + "%";
    box.querySelector("#upfl").innerHTML = [...run.active.values()].slice(0, SHOWN).map(r => '<li><span class="upname">' + esc(r.file.name) + '</span><div class="pbar thin" role="progressbar" aria-label="' + esc(r.file.name) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + Math.round(r.p * 100) + '"><i style="width:' + Math.round(r.p * 100) + '%"></i></div></li>').join("");
  }
  function drawDone(r, fin) {
    draw();
    const box = el.querySelector("#uprun"); if (!box) return;
    const left = r.list.length - r.done;
    let h = '<div class="banner' + (r.fatal || r.counts.failed ? " bad" : "") + ' upsum"><p><b>' + esc(summary(r.counts)) + ".</b>"
      + (left ? " " + plural(left, "photo wasn’t", "photos weren’t") + " sent." : "") + "</p>";
    if (r.fatal) h += '<p class="err">' + esc(r.fatal) + "</p>";
    if (r.counts.added && !r.fatal) h += '<p class="note">The new photos are being checked for animals now: they show up here as they’re done.</p>';
    if (r.failed.length) h += "<details><summary>Which ones didn’t upload</summary><ul>" + r.failed.slice(0, 50).map(x => "<li>" + esc(x.file.name) + (x.why ? ": " + esc(x.why) : "") + "</li>").join("") + "</ul></details>";
    const again = r.failed.map(x => x.file).concat(r.list.slice(r.done));
    if (again.length && !r.fatal) h += '<div class="row"><button class="btn primary" type="button" id="upagain">Try those ' + again.length.toLocaleString() + " again</button></div>";
    box.innerHTML = h + "</div>";
    const b = box.querySelector("#upagain");
    if (b) b.onclick = () => { const cam = el.querySelector("#upcam"); if ([...cam.options].some(o => o.value === r.camera)) cam.value = r.camera; else { cam.value = ""; const nw = el.querySelector("#upnew"); nw.hidden = false; nw.value = r.camera; }
      skipped = {not_photo: 0, too_big: 0}; files = again; drawPick(); };
  }
  load();
  return {reload: load, busy: () => !!run};
}

// the Photos tab's button: the same uploader in a dialog
function openDialog(opts) {
  const d = document.createElement("dialog"); d.className = "updlg"; d.setAttribute("aria-labelledby", "updlgh");
  d.innerHTML = '<div class="row uphead"><h3 id="updlgh">Upload photos</h3><button class="btn" type="button" value="close" aria-label="Close">Close</button></div><div class="upbody"></div>';
  const u = render(d.querySelector(".upbody"), opts);
  d.querySelector('button[value="close"]').onclick = () => { if (u.busy() && !confirm("Stop uploading? Photos sent so far are kept.")) return; d.close(); };
  d.addEventListener("cancel", e => { if (u.busy()) e.preventDefault(); });
  d.addEventListener("close", () => d.remove());
  document.body.appendChild(d); d.showModal();
  return d;
}
window.chfUpload = {render, openDialog, summary};
})();
