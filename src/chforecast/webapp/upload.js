// Upload photos (server side: uploads.py, upload_web.py): pick photos or a card's folder (or drag them in), pick the
// camera, and they're saved into the photo storage and checked like every other photo. Owner only: the shared
// view (guest.js) never loads this. Before the first upload to a storage, the write warning must be accepted.
// Settings → Photos has it as a card; the Photos tab opens the same thing in a dialog.
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
// AT_ONCE photos at a time, each streamed from the disk as it's sent (never read into the page). TRIES for a photo the
// server turned down for a passing reason; a dropped connection is tried again for longer (NET_TRIES, the wait
// doubling up to WAIT_MAX), so a Wi-Fi hiccup or a server restart doesn't fail the rest. HAVE: names and sizes per
// "already there?" check. KEY: the run in progress, so a reload can say what got through.
// STALL_MS: a photo with no progress for this long is given up on and tried again (a file in a network or cloud folder
// that never arrives would otherwise wait forever); SLOW_MS: a photo this slow to start says that folder is slow.
// (window.chfUploadTimes: shorter ones for the browser test only, tools/screenshots/upload_big.cjs)
const TIMES = window.chfUploadTimes || {}, STALL_MS = TIMES.stall || 60e3, SLOW_MS = TIMES.slow || 15e3;
const AT_ONCE = 2, TRIES = 4, NET_TRIES = 12, WAIT_MAX = 30e3, SHOWN = 6, HAVE = 1000, DRAW_MS = 250, KEY = "chf-upload-run";

// through the toast helper (toast.js); its errors carry the status and the answer (e.status, e.body). The run's own
// calls (start, each photo, finish, Stop) don't toast one by one: the run ends with one toast that sums it up.
const TOAST = window.chfToast, api = (path, opts) => window.chfToast.send(path, opts);
const size = n => (window.chfStorage ? window.chfStorage.size(n) : n + " bytes");
const isJpegName = f => /\.jpe?g$/i.test(f.name) || f.type === "image/jpeg";
const plural = (n, one, many) => n.toLocaleString() + " " + (n === 1 ? one : many || one + "s");

const timeLeft = s => s < 90 ? "under 2 min left" : "about " + (s < 3600 ? Math.round(s / 60) + " min" : (s / 3600).toFixed(1) + " hours") + " left";
const stash = v => { try { if (v) localStorage.setItem(KEY, JSON.stringify(v)); else localStorage.removeItem(KEY); } catch (e) { /* private mode */ } };
const stashed = () => { try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { return null; } };
const sleep = ms => new Promise(r => setTimeout(r, ms));
// after a reload mid-upload: what got through (RESUME, kept until OK, a new pick or a new run, whenever the card is
// drawn again, by whichever card draws it), worked out once (RESUMING)
let RESUME = null, RESUMING = null;

// "42 added, 3 already there, 1 not a photo"
function summary(c) {
  const parts = [];
  if (c.added) parts.push(c.added.toLocaleString() + " added");
  if (c.already) parts.push(c.already.toLocaleString() + " already there");
  if (c.not_photo) parts.push(plural(c.not_photo, "not a photo", "not photos"));
  if (c.too_big) parts.push(c.too_big.toLocaleString() + " too big");
  if (c.no_date) parts.push(c.no_date.toLocaleString() + " without a date");
  if (c.failed) parts.push(c.failed.toLocaleString() + " didn’t upload");
  return parts.join(", ") || "Nothing uploaded";
}

// the photos without a date (not saved: the server can't tell when they were taken), by name
function noDate(names) {
  if (!names.length) return "";
  const one = names.length === 1, li = a => "<ul>" + a.map(n => "<li>" + esc(n) + "</li>").join("") + "</ul>";
  return '<p class="err">' + (one ? "This photo has no date in it, so it wasn’t saved:" : "These photos have no date in them, so they weren’t saved:") + "</p>"
    + li(names.slice(0, SHOWN)) + (names.length > SHOWN ? "<details><summary>" + (names.length - SHOWN).toLocaleString() + " more</summary>" + li(names.slice(SHOWN, 500))
      + (names.length > 500 ? '<p class="note">And ' + (names.length - 500).toLocaleString() + " more.</p>" : "") + "</details>" : "")
    + '<p class="note">The server needs to know when a photo was taken. Edited photos, and ones sent in a message, often lose their date: pick the ' + (one ? "one" : "ones") + " from the camera’s card.</p>";
}

// every file under a dropped folder (Chrome, Edge, Firefox, Safari all have webkitGetAsEntry)
async function dropped(dt, onCount) {
  const items = [...(dt.items || [])].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  if (!items.length) return [...(dt.files || [])];
  const out = [];
  async function walk(e) {
    if (e.isFile) { await new Promise(res => e.file(f => { out.push(f); if (onCount && out.length % 100 === 0) onCount(out.length); res(); }, res)); return; }
    if (!e.isDirectory || e.name.startsWith(".")) return;
    const rd = e.createReader();
    for (;;) { const batch = await new Promise(res => rd.readEntries(res, () => res([]))); if (!batch.length) break; for (const x of batch) await walk(x); }
  }
  for (const e of items) await walk(e);
  return out;
}

// the write warning (uploads.WRITE_WARNING): every point, a checkbox, then "Upload" (or opts.go). true only for that.
// opts.lead: a paragraph above the points (what's about to be written). Folders & cameras reuses it (folders.js).
function confirmWrite(w, opts) {
  opts = opts || {};
  return new Promise(resolve => {
    const d = document.createElement("dialog"); d.className = "confirm photowarn"; d.setAttribute("aria-labelledby", "wrdlgh");
    // the photo library on this server's own disk: a short notice, with the full warning folded under Details
    const list = ps => "<ul>" + ps.map(p => "<li>" + esc(p) + "</li>").join("") + "</ul>";
    const body = w.short ? '<div class="banner disclaimer">' + list(w.short.points) + '<details class="wrfull"><summary>Details</summary>' + list(w.points) + "</details>"
      : '<div class="banner bad disclaimer">' + list(w.points);
    d.innerHTML = '<h3 id="wrdlgh">' + esc(w.short ? w.short.title : w.title) + "</h3>" + (opts.lead ? '<p class="wrlead">' + opts.lead + "</p>" : "")
      + body + '<label class="accept"><input type="checkbox" name="accept"> ' + esc(w.accept) + "</label></div>"
      + '<div class="row"><button class="btn" type="button" value="cancel">Cancel</button><button class="btn ' + (opts.danger ? "danger" : "primary") + '" type="button" value="on" disabled>' + esc(opts.go || "Upload") + "</button></div>";
    let ok = false;
    const tick = d.querySelector("[name=accept]"), on = d.querySelector('button[value="on"]');
    tick.onchange = () => { on.disabled = !tick.checked; };
    d.querySelectorAll("button").forEach(b => b.onclick = () => { ok = b.value === "on" && tick.checked; d.close(); });
    d.addEventListener("close", () => { d.remove(); resolve(ok); });
    document.body.appendChild(d); d.showModal(); d.querySelector('button[value="cancel"]').focus();
  });
}

// one photo: PUT with the file as the body, with upload progress (errors: e.status 0 the connection, -1 stopped,
// -2 stalled: nothing moved for STALL_MS, e.g. a file in a cloud folder that's never downloaded to this computer)
async function send(id, file, onProgress, run) {
  let x = null, stalled = false, timer = null;
  const watch = () => { clearTimeout(timer); timer = setTimeout(() => { stalled = true; if (x) x.abort(); }, STALL_MS); };
  try {
    watch();
    return await api("api/v1/admin/uploads/" + encodeURIComponent(id) + "/files?name=" + encodeURIComponent(file.name),
      {method: "PUT", raw: file, progress: p => { if (p >= 1) clearTimeout(timer); else watch(); onProgress(p); }, onXhr: r => { x = r; run.xhrs.add(r); }, ok: null, toast: false});
  } catch (e) {
    if (stalled && !run.stop) { const s = new Error("Couldn’t read this photo: nothing came from its folder for a minute. If it’s in a network or cloud folder, copy the photos to this computer first."); s.status = -2; throw s; }
    throw e;
  } finally { clearTimeout(timer); if (x) run.xhrs.delete(x); }
}

// what happens to the new photos next: without the animal models they wait, and nothing is being checked yet
const nextWords = info => info.detector_installed === false ? "The new photos are saved. They wait in line until the animal-spotting models are downloaded (Settings → Advanced → Detection models)."
  : "The new photos are being checked for animals now: they show up here as they’re done.";

function render(el, opts) {
  opts = opts || {};
  // Save to (several storages): the camera's own storage when it can take uploads, else the default storage, until
  // the owner picks one (STORE: a storage id, null for the default)
  let INFO = null, files = [], skipped = {not_photo: 0, too_big: 0}, run = null, STORE = null, PICKED = false, CAM = null, TOUCHED = false;
  el.innerHTML = '<p class="spin">Loading…</p>';
  async function load() {
    try { INFO = await api("api/v1/admin/uploads" + (STORE != null ? "?storage=" + STORE : "")); } catch (e) { TOAST.loadFailed(el, e, load); return; }
    draw();
  }
  function storeHtml() {
    const ch = INFO.choices;
    if (!ch || ch.storages.length < 2) return "";
    const cur = STORE != null ? STORE : ch.default;
    return '<label class="f" for="upstore">Save to</label><select id="upstore">' + ch.storages.map(x => '<option value="' + x.id + '"' + (x.id === cur ? " selected" : "")
      + (x.ok ? "" : " disabled") + ">" + esc(x.where + (x.default ? " (default storage)" : "") + (x.ok ? "" : ": can’t take uploads")) + "</option>").join("") + "</select>"
      + '<p class="note">Each camera’s photos go to the storage that already has them, unless you pick another here.</p>';
  }
  function bindStore() {
    const s = el.querySelector("#upstore");
    if (s) s.onchange = () => { PICKED = true; STORE = +s.value === INFO.choices.default ? null : +s.value; CAM = camera() || CAM; load(); };
  }
  // a camera picked: its photos go where that camera's photos are (unless the owner picked a storage)
  function followCamera(cam) {
    const ch = INFO.choices;
    if (PICKED || !ch || ch.storages.length < 2) return;
    const want = ch.camera_storage[cam] != null ? ch.camera_storage[cam] : null, cur = STORE;
    const next = want === ch.default ? null : want;
    if (next !== cur) { STORE = next; CAM = cam; load(); }
  }
  function camOptions() {
    // the camera picked here already, else the owner's default camera, else the only one; else they pick
    const cs = INFO.cameras, def = cs.find(c => c.default) || (cs.length === 1 ? cs[0] : null), at = cs.find(c => c.camera === CAM) || cs.find(c => CAM && c.name === CAM),
      last = at ? at.camera : CAM != null ? CAM : def ? def.camera : null;
    return (last == null && cs.length ? '<option value="" data-none disabled selected>Pick a camera…</option>' : "") + cs.map(c => '<option value="' + esc(c.camera) + '"' + (c.camera === last ? " selected" : "") + ">" + esc(c.name) + (c.name !== c.camera ? " (" + esc(c.camera) + ")" : "") + "</option>").join("")
      + '<option value="" data-new' + (last === "" || (last && !cs.some(c => c.camera === last)) ? " selected" : "") + ">New camera…</option>";
  }
  function draw() {
    const t = INFO.target, L = INFO.limits;
    let h = '<p class="note">Add trail-camera photos from this computer: pick photos, or a whole SD card’s folder. They’re checked for animals like every other photo.</p>';
    if (!t.ok && t.fix && t.fix.kind === "use_library") { drawFix(t.fix); return; }
    if (!t.ok) { el.innerHTML = h + storeHtml() + '<p class="banner bad upprob">' + esc(t.problem) + "</p>"; bindStore(); return; }
    h += storeHtml();
    h += '<p class="upwhere">Saved to <b>' + esc(t.where) + "</b>, in a folder for each camera. Uploading never overwrites or deletes anything there.</p>";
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
    const isNew = () => { const o = cam.selectedOptions[0]; return !!o && "new" in o.dataset; };
    const showNew = () => { nw.hidden = !isNew(); if (!nw.hidden) nw.focus(); };
    if (isNew()) { nw.hidden = false; nw.value = CAM || ""; }
    cam.onchange = () => { TOUCHED = true; CAM = cam.value; showNew(); if (cam.value) followCamera(cam.value); }; if (!INFO.cameras.length) { nw.hidden = false; }
    bindStore();
    if (!PICKED && STORE == null && cam.value && INFO.choices && INFO.choices.camera_storage[cam.value] != null
        && INFO.choices.camera_storage[cam.value] !== INFO.choices.default) followCamera(cam.value);
    const conn = el.querySelector("#upconn");
    if (conn) conn.onchange = async () => { try { INFO = await api("api/v1/admin/uploads/connection", {method: "POST", body: {name: conn.value}, btn: conn, ok: "Saved: uploads go through that connection"}); draw(); }
      catch (e) { conn.value = t.connection; } };
    // a phone (and some computers) take a while to hand over hundreds of picked photos: say so meanwhile
    el.querySelectorAll("[data-for]").forEach(b => b.onclick = () => { const i = el.querySelector("#" + b.dataset.for); i.value = ""; waiting(true); i.click(); });
    el.querySelectorAll("#upfiles, #updir").forEach(i => { i.onchange = e => { waiting(false); pick([...e.target.files]); }; i.addEventListener("cancel", () => waiting(false)); });
    const drop = el.querySelector("#updrop");
    drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = async e => { e.preventDefault(); drop.classList.remove("over"); if (run) return;
      const box = el.querySelector("#uppick"); box.innerHTML = '<p class="spin">Reading what you dropped…</p>';
      pick(await dropped(e.dataTransfer, n => { box.innerHTML = '<p class="spin">Reading what you dropped: ' + n.toLocaleString() + " files so far…</p>"; })); };
    drawPick();
    showResume();
    resumed();
  }
  // the photo storage can only be read: say so plainly, with the one-tap way out (the same as Settings → Photos →
  // Keep photos on this server → Storage → Read photos from here), then the file picker. "Not now" (the dialog only)
  // closes. If the change fails, the reason and what to do, with Try again: never a dead end.
  function drawFix(fix, failed) {
    el.innerHTML = '<p class="upfix">' + esc(fix.message) + "</p>"
      + (failed ? '<p class="banner bad upprob" role="alert">' + esc(failed) + "</p>" : "")
      + '<div class="row upfixbtns"><button class="btn primary" type="button" id="uplib">' + esc(failed ? "Try again" : fix.button) + "</button>"
      + (opts.close ? '<button class="btn" type="button" id="upnotnow">Not now</button>' : "") + "</div>" + storeHtml();
    bindStore();
    const nn = el.querySelector("#upnotnow");
    if (nn) nn.onclick = () => opts.close();
    const b = el.querySelector("#uplib");
    b.onclick = async () => {
      b.textContent = "Setting it up…";
      try { await api("web/api/admin/storage/use-library", {method: "POST", body: {}, btn: b, ok: "Uploads are kept on this server now", toast: false}); }
      catch (e) { drawFix(fix, e.message || "That didn’t work. Try again."); return; }
      STORE = null; await load();
      const pickBtn = el.querySelector('[data-for="upfiles"]');
      if (pickBtn) { pickBtn.focus(); pickBtn.click(); }
    };
  }
  // after Choose: when the page is back in front and the photos haven't come yet, "Getting them ready"
  let WAIT = null;
  function waiting(on) {
    clearTimeout(WAIT); window.removeEventListener("focus", onFocus);
    const box = el.querySelector("#uppick");
    if (box && box.querySelector(".upready")) drawPick();
    if (on) window.addEventListener("focus", onFocus);
  }
  function onFocus() {
    window.removeEventListener("focus", onFocus);
    WAIT = setTimeout(() => { const box = el.querySelector("#uppick"); if (!box || run) return;
      box.innerHTML = '<p class="spin upready">Getting the photos you picked ready… With hundreds of photos this can take a minute or two.</p>';
      WAIT = setTimeout(() => waiting(false), 180e3); }, 600);
  }
  // the page was reloaded or closed during an upload: say what got through (the batch is closed here)
  async function resumed() {
    if (!RESUMING) RESUMING = closeOld();
    await RESUMING;
    showResume();
  }
  async function closeOld() {
    const was = stashed(); if (!was) return;
    stash(null);
    try { await api("api/v1/admin/uploads/" + encodeURIComponent(was.id) + "/finish", {method: "POST", body: {}, ok: null, toast: false}); } catch (e) { /* closed already */ }
    let got = null;
    try { const L = await api("api/v1/admin/imports"); got = (L.recent || []).concat(L.active ? [L.active] : []).filter(i => (was.ids || [was.id]).includes(i.id)); } catch (e) { /* offline */ }
    const c = {added: 0, already: 0, failed: 0};
    (got || []).forEach(i => { c.added += i.files_done || 0; c.already += i.files_skipped || 0; c.failed += i.files_failed || 0; });
    RESUME = '<div class="banner upsum upresume"><p><b>Your last upload stopped</b> (the page was closed or reloaded) after '
      + (got ? plural(c.added + c.already + c.failed, "photo") + " of " + was.total.toLocaleString() + ": " + esc(summary(c)) : "an unknown number of photos") + ".</p>"
      + "<p class=\"note\">To send the rest, pick the same photos again for camera “" + esc(was.camera) + "”: the ones already there are left out.</p>"
      + '<div class="row"><button class="btn" type="button" id="upok">OK</button></div></div>';
  }
  function showResume() {
    const box = el.querySelector("#uprun"); if (!box || run || !RESUME) return;
    box.innerHTML = RESUME;
    box.querySelector("#upok").onclick = () => { RESUME = null; box.innerHTML = ""; };
  }
  const setMsg = (text, bad) => { const m = el.querySelector("#upmsg"); if (m) { m.className = "msg " + (bad ? "err" : "okmsg"); m.textContent = text; } };
  function pick(list) {
    if (run) return;
    RESUME = null;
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
    return (cam.value || (nw.hidden ? "" : nw.value)).trim();
  }
  async function begin(camName, list, warning) {
    const body = {camera: camName, files: list.length, bytes: list.reduce((a, f) => a + f.size, 0)};
    if (STORE != null) body.storage = STORE;
    if (warning) body.warning = warning;
    return api("api/v1/admin/uploads", {method: "POST", body, ok: null, toast: false});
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
      TOAST.err("Nothing was uploaded: " + e.message); return;
    }
    INFO.accepted = true;
    CAM = camName;                        // the next photos picked here start with it too
    const list = files.slice(), was = skipped; files = []; skipped = {not_photo: 0, too_big: 0};
    run = {id: imp.id, ids: [imp.id], camera: camName, list, todo: list, next: 0, active: new Map(), done: 0, bytes: 0, total: list.reduce((a, f) => a + f.size, 0),
      counts: {added: 0, already: 0, not_photo: was.not_photo, too_big: was.too_big, no_date: 0, failed: 0}, failed: [], undated: [], stop: false, fatal: null, xhrs: new Set(),
      t0: Date.now(), sent: 0, samples: [], wait: null, checking: true};
    stash({id: run.id, ids: run.ids, camera: camName, total: list.length});
    window.addEventListener("beforeunload", leaving);
    el.querySelector("#uppick").innerHTML = "";
    el.querySelectorAll("#upcam, #upnew, #upfiles, #updir, #upconn, #upstore").forEach(x => { x.disabled = true; });
    drawRun(true);
    await leaveOutWhatsThere();
    run.checking = false; drawRun(true);
    // redrawn every second as well: a stuck photo sends no progress, and the "trying again in N s" counts down
    const tick = setInterval(() => drawRun(), 1000);
    await Promise.all([...Array(Math.min(AT_ONCE, run.todo.length || 1)).keys()].map(worker));
    let fin = null;
    if (!run.fatal) { try { fin = await api("api/v1/admin/uploads/" + encodeURIComponent(run.id) + "/finish", {method: "POST", body: {}, ok: null, toast: false}); } catch (e) { /* closed already: the counts here stand */ } }
    clearInterval(tick);
    window.removeEventListener("beforeunload", leaving);
    stash(null);
    try { INFO = await api("api/v1/admin/uploads" + (STORE != null ? "?storage=" + STORE : "")); } catch (e) { /* keep what we had */ }   // the new camera is in the list now
    const r = run; run = null; drawDone(r, fin);
    if (opts.onDone) opts.onDone(r.counts);
  }
  function leaving(e) { if (run) { e.preventDefault(); e.returnValue = ""; return ""; } }
  // the photos the camera has already (the same name and size) aren't sent again: one short call per HAVE photos
  async function leaveOutWhatsThere() {
    const there = new Set();
    for (let i = 0; i < run.list.length && !run.stop; i += HAVE) {
      const part = run.list.slice(i, i + HAVE);
      try { (await api("api/v1/admin/uploads/" + encodeURIComponent(run.id) + "/have", {method: "POST", body: {files: part.map(f => [f.name, f.size])}, ok: null, toast: false})).have.forEach(j => there.add(i + j)); }
      catch (e) { return; }                                                           // an older server: send them all, it skips them itself
    }
    if (!there.size) return;
    run.todo = run.list.filter((f, i) => !there.has(i));
    run.list.forEach((f, i) => { if (there.has(i)) { run.done++; run.bytes += f.size; run.counts.already++; } });
  }
  async function worker() {
    while (run && !run.stop && run.next < run.todo.length) {
      const f = run.todo[run.next++];
      // row.t: when its last byte moved; row.stuck: nothing came for SLOW_MS (or it stalled), until bytes move again
      const row = {file: f, p: 0, t: Date.now(), stuck: false}; run.active.set(f, row); drawRun();
      const slowT = setTimeout(() => { if (run && !row.p && !run.wait) { run.slow = row.stuck = true; drawRun(true); } }, SLOW_MS);
      let res = null, err = null, tries = 0;
      for (let i = 0; !run.stop; i++) {
        try { res = await send(run.id, f, p => { if (p > row.p) { row.t = Date.now(); row.stuck = false; } row.p = p; drawRun(); }, run); err = null; break; }
        catch (e) {
          err = e; row.p = 0;
          if (e.status === -1) break;                                                 // stopped
          if (e.status === -2) run.slow = row.stuck = true;
          if (e.status === 409 && e.body && e.body.finished) {                        // closed meanwhile: carry on in a new one
            try { const imp = await begin(run.camera, run.todo.slice(run.next - 1)); run.id = imp.id; run.ids.push(imp.id); stash({id: run.id, ids: run.ids, camera: run.camera, total: run.list.length}); continue; } catch (e2) { err = e2; }
          }
          if (e.status === 413) { res = {result: "too_big"}; err = null; break; }
          if (e.status === 409 || e.status === 507 || e.status === 403 || e.status === 401) { run.fatal = e.message; run.stop = true; break; }
          // no answer, or the server restarting (502 to 504): wait and try again, longer each time
          const net = e.status === 0 || (e.status >= 502 && e.status <= 504);
          if (++tries >= (net ? NET_TRIES : TRIES)) break;
          const ms = Math.min(WAIT_MAX, 1000 * 2 ** i);
          if (net) { run.wait = {until: Date.now() + ms}; drawRun(true); }
          await sleep(ms);
          if (run.wait && run.wait.until <= Date.now()) { run.wait = null; drawRun(true); }
        }
      }
      clearTimeout(slowT);
      run.active.delete(f);
      run.done++; run.bytes += f.size;
      if (res) { run.sent += f.size; run.wait = null; }
      const kind = res && res.reason === "no_date" ? "no_date" : res && run.counts[res.result] !== undefined ? res.result : "failed";
      run.counts[kind]++;
      if (kind === "no_date") run.undated.push(f.name);
      if (kind === "failed") run.failed.push({file: f, why: err ? err.message : (res && res.message) || ""});
      drawRun();
    }
  }
  // "820 MB of 1.7 GB · 12.4 MB/s · about 2 min left": the speed over the last 20 seconds. While a photo is stuck
  // there's no honest time left: "waiting for a slow photo…" (with the speed if the others still move)
  function speedLine(now, inFlight) {
    const sent = run.sent + inFlight;
    run.samples.push([now, sent]); while (run.samples.length > 2 && now - run.samples[0][0] > 20e3) run.samples.shift();
    const [t1, b1] = run.samples[0], bps = now - t1 > 1500 ? (sent - b1) / ((now - t1) / 1000) : 0;
    const left = run.total - run.bytes - inFlight;
    const rows = [...run.active.values()], stuck = r => r.stuck || (r.p < 1 && now - r.t > SLOW_MS);
    if (rows.some(stuck)) return size(run.bytes + inFlight) + " of " + size(run.total)
      + (bps > 0 && !rows.every(stuck) ? " · " + size(bps) + "/s" : "") + " · waiting for a slow photo…";
    return size(run.bytes + inFlight) + " of " + size(run.total) + (bps > 0 ? " · " + size(bps) + "/s · " + timeLeft(left / bps) : "");
  }
  // the skeleton is drawn once per run (so the Stop button stays put); the counts and bars are updated in place, at
  // most every DRAW_MS (a fast connection reports progress hundreds of times a second)
  let drawT = 0, drawQ = null;
  function drawRun(now) {
    if (!now) { if (drawQ) return; const wait = DRAW_MS - (Date.now() - drawT); if (wait > 0) { drawQ = setTimeout(() => { drawQ = null; drawRun(true); }, wait); return; } }
    drawT = Date.now();
    const box = el.querySelector("#uprun"); if (!box || !run) return;
    if (!box.querySelector("#upstat")) {
      box.innerHTML = '<p id="upstat"></p><div class="pbar" id="upbar" role="progressbar" aria-label="All photos" aria-valuemin="0" aria-valuemax="100"><i></i></div>'
        + '<p class="note" id="upspeed"></p><p class="err" id="upwait" role="status" hidden></p>'
        + '<ul class="upfiles" id="upfl"></ul><div class="row"><button class="btn" type="button" id="upstop">Stop</button></div>'
        + '<p class="note">Keep this page open until it’s done. Photos sent so far are kept if you stop.</p>'
        + '<p class="note upslow" id="upslow" hidden>The photos are slow to read. If they’re in a network or cloud folder (a NAS, a synced drive), it’s faster and safer to copy them to this computer first, then upload them from there.</p>';
      box.querySelector("#upstop").onclick = async () => { if (!run) return; run.stop = true; run.xhrs.forEach(x => x.abort());
        try { await api("api/v1/admin/imports/" + encodeURIComponent(run.id) + "/cancel", {method: "POST", body: {}, ok: null, toast: false}); } catch (e) { /* finished already */ } };
    }
    const inFlight = [...run.active.values()].reduce((a, r) => a + r.p * r.file.size, 0);
    const pct = run.total ? Math.min(100, Math.round(100 * (run.bytes + inFlight) / run.total)) : 0;
    box.querySelector("#upstat").innerHTML = run.checking ? "<b>Checking which of the " + plural(run.list.length, "photo") + " camera “" + esc(run.camera) + "” has already…</b>"
      : "<b>Uploading to camera “" + esc(run.camera) + "”</b>: " + run.done.toLocaleString() + " of " + run.list.length.toLocaleString() + " · " + esc(summary(run.counts));
    const bar = box.querySelector("#upbar"); bar.setAttribute("aria-valuenow", pct); bar.firstChild.style.width = pct + "%";
    box.querySelector("#upspeed").textContent = run.checking ? "" : speedLine(Date.now(), inFlight);
    box.querySelector("#upslow").hidden = !run.slow;
    const w = box.querySelector("#upwait"); w.hidden = !run.wait;
    if (run.wait) w.textContent = "Lost the connection to the server. Trying again in " + Math.max(1, Math.round((run.wait.until - Date.now()) / 1000)) + " s…";
    box.querySelector("#upfl").innerHTML = [...run.active.values()].slice(0, SHOWN).map(r => '<li><span class="upname">' + esc(r.file.name) + '</span><div class="pbar thin" role="progressbar" aria-label="' + esc(r.file.name) + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + Math.round(r.p * 100) + '"><i style="width:' + Math.round(r.p * 100) + '%"></i></div></li>').join("");
  }
  function drawDone(r, fin) {
    draw();
    const box = el.querySelector("#uprun"); if (!box) return;
    const left = r.todo.length - r.next;
    if (r.fatal || r.counts.failed || r.counts.no_date) TOAST.err((left ? "Upload stopped: " : "Upload done, with problems: ") + summary(r.counts) + (r.fatal ? ". " + r.fatal : ""));
    else TOAST.ok((left ? "Upload stopped: " : "Upload done: ") + summary(r.counts));
    let h = '<div class="banner' + (r.fatal || r.counts.failed || r.counts.no_date ? " bad" : "") + ' upsum"><p><b>' + esc(summary(r.counts)) + ".</b>"
      + (left ? " " + plural(left, "photo wasn’t", "photos weren’t") + " sent." : "") + "</p>";
    if (r.fatal) h += '<p class="err">' + esc(r.fatal) + "</p>";
    if (r.counts.added && !r.fatal) h += '<p class="note">' + nextWords(INFO) + "</p>";
    h += noDate(r.undated);
    if (r.slow) h += '<p class="note">The photos were slow to read. If they’re in a network or cloud folder (a NAS, a synced drive), copy them to this computer first, then upload them from there.</p>';
    if (r.failed.length) h += "<details><summary>Which ones didn’t upload</summary><ul>" + r.failed.slice(0, 50).map(x => "<li>" + esc(x.file.name) + (x.why ? ": " + esc(x.why) : "") + "</li>").join("") + "</ul></details>";
    const again = r.failed.map(x => x.file).concat(r.todo.slice(r.next));
    if (again.length && !r.fatal) h += '<div class="row"><button class="btn primary" type="button" id="upagain">' + (again.length === 1 ? "Try it again" : "Try those " + again.length.toLocaleString() + " again") + "</button></div>";
    box.innerHTML = h + "</div>";
    const b = box.querySelector("#upagain");
    if (b) b.onclick = () => { const cam = el.querySelector("#upcam"); if ([...cam.options].some(o => o.value === r.camera)) cam.value = r.camera; else { cam.querySelector("[data-new]").selected = true; const nw = el.querySelector("#upnew"); nw.hidden = false; nw.value = r.camera; }
      skipped = {not_photo: 0, too_big: 0}; files = again; drawPick(); };
  }
  load();
  return {reload: load, busy: () => !!run, idle: () => !run && !files.length && !TOUCHED && !(el.querySelector("#uprun") || {}).innerHTML};
}

// the Photos tab's button: the same uploader in a dialog
function openDialog(opts) {
  const d = document.createElement("dialog"); d.className = "updlg"; d.setAttribute("aria-labelledby", "updlgh");
  d.innerHTML = '<div class="row uphead"><h3 id="updlgh">Upload photos</h3><button class="btn" type="button" value="close" aria-label="Close">Close</button></div><div class="upbody"></div>';
  const u = render(d.querySelector(".upbody"), Object.assign({}, opts, {close: () => d.close()}));
  d.querySelector('button[value="close"]').onclick = () => { if (u.busy() && !confirm("Stop uploading? Photos sent so far are kept.")) return; d.close(); };
  d.addEventListener("cancel", e => { if (u.busy()) e.preventDefault(); });
  d.addEventListener("close", () => d.remove());
  document.body.appendChild(d); d.showModal();
  return d;
}
window.chfUpload = {render, openDialog, summary, confirmWrite, noDate};
})();
