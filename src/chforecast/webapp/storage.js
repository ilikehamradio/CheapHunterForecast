// Storage on the server itself (server side: storage_web.py, storage.py, sftp.py, sdcard.py): the Import card
// with live status (Server-Sent Events from /api/v1/admin/imports/events, the same stream the app reads), and the
// Storage, SFTP inbox and SD-card import cards in Settings. Plain words; the SFTP password is shown once.
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
let D = null, ES = null, IMPORTS = {active: null, recent: []}, onAfter = null;

async function api(path, opts) {
  opts = opts || {};
  const r = await fetch(path, {method: opts.method || "GET", credentials: "same-origin",
    headers: opts.body !== undefined ? {"Content-Type": "application/json"} : {},
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined});
  let j = null; try { j = await r.json(); } catch (e) { /* empty */ }
  if (!r.ok) throw new Error(j && typeof j.detail === "string" ? j.detail : r.status + " " + r.statusText);
  return j;
}
function size(n) {
  if (n == null) return "?";
  const u = ["bytes", "KB", "MB", "GB", "TB"]; let i = 0;
  while (n >= 1000 && i < u.length - 1) { n /= 1000; i++; }
  return (i ? n.toFixed(n < 10 ? 1 : 0) : n) + " " + u[i];
}
function dur(s) {
  if (s == null) return "";
  if (s < 60) return "under a minute";
  const m = Math.round(s / 60); return m < 60 ? "about " + m + " min" : "about " + Math.round(m / 6) / 10 + " h";
}
const setMsg = (el, text, bad) => { if (!el) return; el.className = "msg " + (bad ? "err" : "okmsg"); el.textContent = text; };

// ------------------------------------------------------------------ the Import card (live)
const STATE = {detected: "Card found", copying: "Copying", verifying: "Checking the copies", done: "Done", failed: "Didn’t finish", cancelled: "Stopped"};
function importLine(i) {
  const what = i.source === "sd" ? "SD card" + (i.card_label ? " “" + i.card_label + "”" : "") : i.source === "upload" ? "Uploaded photos (Upload photos)" : "Upload from a phone or computer (SFTP)";
  const counts = (i.files_total != null ? (i.files_done + i.files_skipped + (i.files_failed || 0)) + " of " + i.files_total + " files" : i.files_done + " files")
    + (i.files_skipped ? " (" + i.files_skipped + " were there already)" : "") + (i.files_failed ? " (" + i.files_failed + " not added)" : "");
  return {what, counts};
}
function importHtml(i, big) {
  const L = importLine(i), active = ["detected", "copying", "verifying"].includes(i.state);
  const pct = i.bytes_total ? Math.min(100, Math.round(100 * i.bytes_done / i.bytes_total)) : null;
  let h = '<div class="imp' + (big ? " big" : "") + '" data-id="' + esc(i.id) + '"><div class="row"><b>' + esc(L.what) + "</b><span class=\"imps " + esc(i.state) + '">' + esc(STATE[i.state] || i.state) + "</span></div>";
  if (i.camera) h += '<p class="note">Camera: <b>' + esc(i.camera) + "</b></p>";
  if (big && i.state === "copying") h += '<div class="pbar" role="progressbar" aria-valuemin="0" aria-valuemax="100"' + (pct == null ? "" : ' aria-valuenow="' + pct + '"') + '><i style="width:' + (pct == null ? 5 : pct) + '%"></i></div>';
  if (!(i.state === "detected" && i.files_total == null)) h += '<p class="note">' + esc(L.counts) + (i.bytes_total ? " · " + size(i.bytes_done) + " of " + size(i.bytes_total) : i.bytes_done ? " · " + size(i.bytes_done) : "")
    + (i.rate_bps ? " · " + size(i.rate_bps) + "/s" : "") + (i.eta_s != null ? " · " + dur(i.eta_s) + " left" : "") + "</p>";
  if (i.error) h += '<p class="' + (i.state === "failed" ? "err" : "note") + '">' + esc(i.error) + "</p>";
  if (i.source === "sd" && big) h += i.safe_to_remove ? (active && i.state === "detected" && !i.camera ? "" : '<p class="ok"><b>✓ Safe to take the card out.</b></p>') : '<p class="err"><b>Don’t take the card out yet.</b></p>';
  if (big && i.state === "detected" && i.source === "sd" && !i.camera) h += pickHtml(i);
  if (big && active) h += '<div class="row"><button class="btn" type="button" data-cancel="' + esc(i.id) + '">' + (i.state === "detected" ? "Don’t copy this card" : "Stop") + '</button><span class="msg"></span></div>';
  return h + "</div>";
}
function pickHtml(i) {
  const cams = (D && D.cameras) || [];
  return '<form class="pickcam" data-id="' + esc(i.id) + '"><p>Which camera is this card from? Asked once: next time it’s copied by itself.</p>'
    + '<label class="f" for="pc-' + esc(i.id) + '">Camera</label><input id="pc-' + esc(i.id) + '" name="camera" list="pcl-' + esc(i.id) + '" maxlength="64" required placeholder="e.g. North feeder" autocomplete="off">'
    + '<datalist id="pcl-' + esc(i.id) + '">' + cams.map(c => '<option value="' + esc(c) + '">').join("") + "</datalist>"
    + '<div class="row"><button class="btn primary" type="submit">Copy the card</button><span class="msg"></span></div></form>';
}
function renderImports(el) {
  if (!el) return;
  // the one in progress, or else one that ended in the last half hour (so "safe to take the card out" stays up)
  const last = IMPORTS.recent[0], fresh = last && last.finished_at && Date.now() - Date.parse(last.finished_at) < 30 * 60e3;
  const a = IMPORTS.active || (fresh ? last : null), recent = IMPORTS.recent.filter(i => !a || i.id !== a.id).slice(0, 5);
  el.innerHTML = (a ? importHtml(a, true) : '<p class="note">Nothing being copied right now. Put a camera’s SD card in the server, or upload photos over SFTP: it shows up here as it happens.</p>')
    + (recent.length ? "<h4>Recent</h4>" + recent.map(i => importHtml(i, false)).join("") : "");
  el.querySelectorAll("[data-cancel]").forEach(b => b.onclick = async () => { b.disabled = true;
    try { await api("api/v1/admin/imports/" + encodeURIComponent(b.dataset.cancel) + "/cancel", {method: "POST", body: {}}); } catch (e) { setMsg(b.nextElementSibling, e.message, true); b.disabled = false; } });
  el.querySelectorAll("form.pickcam").forEach(f => f.onsubmit = async e => { e.preventDefault(); const msg = f.querySelector(".msg");
    try { await api("api/v1/admin/imports/" + encodeURIComponent(f.dataset.id) + "/camera", {method: "POST", body: {camera: f.elements.camera.value.trim(), remember: true}}); setMsg(msg, "Copying…"); } catch (err) { setMsg(msg, err.message, true); } });
}
function upsert(i) {
  if (["detected", "copying", "verifying"].includes(i.state)) IMPORTS.active = i;
  else if (IMPORTS.active && IMPORTS.active.id === i.id) { IMPORTS.active = null; if (onAfter) onAfter(i); }
  IMPORTS.recent = [i, ...IMPORTS.recent.filter(x => x.id !== i.id)].slice(0, 20);
}
async function renderImportCard(el) {
  try { IMPORTS = await api("api/v1/admin/imports"); } catch (e) { el.innerHTML = '<p class="err">' + esc(e.message) + "</p>"; return; }
  renderImports(el);
  if (ES) ES.close();
  if (!window.EventSource) return;
  ES = new EventSource("api/v1/admin/imports/events");             // the sign-in cookie goes along (same origin)
  ES.addEventListener("import", ev => { const box = document.getElementById("impcard"); if (!box) { ES.close(); ES = null; return; }
    try { upsert(JSON.parse(ev.data)); } catch (e) { return; }
    if (box.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;   // don't wipe a camera name being typed
    renderImports(box); });
}

// ------------------------------------------------------------------ Storage
function driveHtml(wizard) {
  const d = D.drive, hw = D.hardware;
  let h = !wizard && hw.model ? "<p>This server is a <b>" + esc(hw.model) + "</b>.</p>" : "";
  if (d.present) {
    h += '<dl class="kv"><dt>Drive</dt><dd>' + esc(d.label) + " (" + esc(d.fs) + ")</dd><dt>Free</dt><dd>" + size(d.free_bytes) + " of " + size(d.total_bytes) + "</dd>"
      + '<dt>Health</dt><dd class="' + (d.health === "ok" ? "ok" : "err") + '">' + esc(d.health_text) + "</dd></dl>";
    if (d.low_space) h += '<p class="banner bad"><b>The drive is almost full.</b> New photos may not fit. Move old ones off it, or use a bigger drive.</p>';
  } else {
    h += "<p>No external drive is set up. Photos from SD cards and the SFTP inbox are kept on this server’s own disk" + (d.where_free_bytes != null ? " (" + size(d.where_free_bytes) + " free)" : "") + ".</p>";
    if (d.where_low_space) h += '<p class="banner bad"><b>Space is low.</b> Add an external drive (below), or free up space.</p>';
    h += '<details><summary>Use a USB stick or hard disk for photos' + (hw.is_pi ? " (recommended on a Raspberry Pi)" : "") + "</summary>"
      + "<ol><li>On any computer, rename the drive to <code>CHFPHOTOS</code> (Windows: right-click it in File Explorer → Rename. Mac: click its name in Finder). Keep its photos, nothing is erased.</li>"
      + "<li>Plug it into the server.</li><li>Add these lines to the server’s <code>.env</code> file (Portainer: the stack’s environment variables):"
      + '<label class="f" for="drfs">How is the drive formatted?</label><select id="drfs"><option value="exfat">exFAT (most USB sticks and drives)</option><option value="vfat">FAT32 (small or older sticks)</option><option value="ntfs3">NTFS (many Windows hard disks)</option><option value="ext4">ext4 (formatted on Linux)</option></select>'
      + '<pre id="drenv"></pre></li><li>Restart the server: <code>docker compose up -d</code> (Portainer: update the stack).</li></ol>'
      + '<p class="note">Not sure how it’s formatted? Windows: right-click the drive → Properties. Mac: Disk Utility. Step by step with pictures: “Raspberry Pi” in the setup guide.</p></details>';
  }
  if (wizard && !d.present) return h;
  h += d.uses_library ? '<p class="ok">✓ The server reads photos from here.</p>' + (D.upload_reminder ? '<p class="note upremind">' + esc(D.upload_reminder) + "</p>" : "")
    : '<p class="note">The server reads photos from somewhere else right now (Photo source). Photos copied here are only analysed once it reads from here.</p><div class="row"><button class="btn primary" type="button" id="uselib">Read photos from ' + (d.present ? "the drive" : "here") + '</button><span class="msg" id="uselibmsg"></span></div>';
  return h;
}
function bindDrive(el) {
  const fs = el.querySelector("#drfs"), env = el.querySelector("#drenv");
  if (fs) { const show = () => { env.textContent = "DRIVE=photo-drive\nDRIVE_FS=" + fs.value + (fs.value === "ext4" ? "\nDRIVE_OPTIONS=noatime" : ""); }; fs.onchange = show; show(); }
  const b = el.querySelector("#uselib");
  if (b) b.onclick = async () => { b.disabled = true; try { D = await api("web/api/admin/storage/use-library", {method: "POST", body: {}}); if (EL) renderAll(); else { el.innerHTML = driveHtml(true); bindDrive(el); } } catch (e) { setMsg(el.querySelector("#uselibmsg"), e.message, true); b.disabled = false; } };
}

// ------------------------------------------------------------------ SFTP inbox
function sftpHtml(pw) {
  const f = D.sftp, host = location.hostname || "your-server";
  let h = '<p class="note">Copy photos from your phone or computer straight onto the server, with any SFTP app. They’re sorted into the photo library (one folder per camera) when you disconnect.</p>'
    + '<p class="banner bad"><b>Home network only.</b> ' + esc(f.warning.replace(/^Home network only\. /, "")) + "</p>"
    + '<div class="row"><label class="ck"><input type="checkbox" id="sfon"' + (f.enabled ? " checked" : "") + "> Turn on the SFTP inbox</label></div>";
  if (f.error) h += '<p class="err">' + esc(f.error) + "</p>";
  if (pw) h += '<div class="banner"><p><b>Your SFTP password.</b> Write it down or save it in your SFTP app now: it’s shown only this once.</p><div class="tokrow"><code id="sfpw">' + esc(pw) + '</code><button class="btn" type="button" id="sfcopy">Copy</button></div><p class="msg" id="sfcopymsg"></p></div>';
  if (f.enabled) {
    h += '<h4>How to connect</h4><dl class="kv"><dt>Server</dt><dd><code>' + esc(host) + "</code> (this server’s address on your home network)</dd><dt>Port</dt><dd><code>" + f.port + "</code></dd><dt>User name</dt><dd><code>" + esc(f.user) + "</code></dd>"
      + "<dt>Password</dt><dd>" + (f.has_password ? "the one shown when you turned it on (or make a new one below)" : "none: key sign-in only") + "</dd>"
      + "<dt>Folder</dt><dd>make one folder per camera, e.g. <code>/North feeder</code>, and put that camera’s photos in it</dd>"
      + "<dt>Fingerprint</dt><dd><code>" + esc(f.fingerprint || "") + "</code><br><small class=\"note\">Your app shows this the first time it connects. Accept only if it matches.</small></dd></dl>"
      + "<details><summary>Apps that work</summary><p class=\"note\">Any app that speaks SFTP works; these are free examples, listed in no order and not endorsed. Android: a file manager with SFTP, e.g. Material Files or Solid Explorer. iPhone: the Files app can’t do SFTP; a file manager such as FE File Explorer or Secure ShellFish can. Windows: WinSCP or FileZilla. Mac: FileZilla or Cyberduck. Linux: the file manager (type <code>sftp://" + esc(f.user) + "@" + esc(host) + ":" + f.port + "</code> as the address).</p></details>"
      + '<h4>Access</h4><div class="row"><label class="ck"><input type="radio" name="sfmode" value="upload"' + (f.mode !== "readwrite" ? " checked" : "") + "> Upload only (safest): add photos, can’t read or delete what’s there</label></div>"
      + '<div class="row"><label class="ck"><input type="radio" name="sfmode" value="readwrite"' + (f.mode === "readwrite" ? " checked" : "") + "> Read and write inside the inbox</label></div>"
      + '<h4>Sign-in</h4><div class="row"><button class="btn" type="button" id="sfnewpw">' + (f.has_password ? "Make a new password" : "Add a password") + "</button>" + (f.has_password && f.keys.length ? '<button class="btn" type="button" id="sfnopw">Turn off the password</button>' : "") + "</div>"
      + '<p class="note">Or sign in with a key: paste the <b>public</b> key (the <code>.pub</code> file, one line). Never paste a private key.</p>'
      + (f.keys.length ? "<ul class=\"keys\">" + f.keys.map(k => "<li><code>" + esc(k.type) + "</code> " + esc(k.comment) + '<br><small><code>' + esc(k.fingerprint) + '</code></small> <button class="btn" type="button" data-rmkey="' + esc(k.fingerprint) + '">Remove</button></li>').join("") + "</ul>" : "")
      + '<form id="sfkey"><textarea name="key" rows="2" maxlength="16384" placeholder="ssh-ed25519 AAAA… my phone" aria-label="Public key"></textarea><div class="row"><button class="btn" type="submit">Add key</button></div></form>';
  }
  return h + '<p class="msg" id="sfmsg"></p>';
}
function bindSftp(el, pw) {
  const msg = el.querySelector("#sfmsg");
  const redo = (d, p) => { D.sftp = d; el.innerHTML = sftpHtml(p); bindSftp(el, p); };
  el.querySelector("#sfon").onchange = async e => { try { const d = await api("web/api/admin/sftp", {method: "PUT", body: {enabled: e.target.checked}}); redo(d, d.password); } catch (err) { setMsg(msg, err.message, true); e.target.checked = !e.target.checked; } };
  if (pw && window.chfPlain) window.chfPlain.copyButton(el.querySelector("#sfcopy"), () => pw, () => el.querySelector("#sfpw"), el.querySelector("#sfcopymsg"));
  el.querySelectorAll("input[name=sfmode]").forEach(r => r.onchange = async () => { try { redo(await api("web/api/admin/sftp", {method: "PUT", body: {mode: r.value}})); setMsg(el.querySelector("#sfmsg"), "Saved"); } catch (err) { setMsg(msg, err.message, true); } });
  const np = el.querySelector("#sfnewpw");
  if (np) np.onclick = async () => { if (D.sftp.has_password && !confirm("Make a new password? The old one stops working, and open connections are closed.")) return;
    try { const d = await api("web/api/admin/sftp/password", {method: "POST", body: {}}); redo(d, d.password); } catch (err) { setMsg(msg, err.message, true); } };
  const nop = el.querySelector("#sfnopw");
  if (nop) nop.onclick = async () => { try { redo(await api("web/api/admin/sftp/password", {method: "DELETE"})); } catch (err) { setMsg(msg, err.message, true); } };
  el.querySelectorAll("[data-rmkey]").forEach(b => b.onclick = async () => { try { redo(await api("web/api/admin/sftp/keys/remove", {method: "POST", body: {fingerprint: b.dataset.rmkey}})); } catch (err) { setMsg(msg, err.message, true); } });
  const kf = el.querySelector("#sfkey");
  if (kf) kf.onsubmit = async e => { e.preventDefault(); try { redo(await api("web/api/admin/sftp/keys", {method: "POST", body: {key: kf.elements.key.value}})); } catch (err) { setMsg(msg, err.message, true); } };
}

// ------------------------------------------------------------------ SD-card import
function sdHtml() {
  const s = D.sd, hw = D.hardware;
  let h = '<p class="note">Put a trail camera’s SD card into the server (its own slot, or a USB card reader), and new photos and videos are copied to the photo library by themselves. The card is only read: nothing on it is ever changed or deleted, so clear it in the camera as usual.</p>';
  if (!s.supported) h += '<p class="banner">' + esc(s.reason) + (hw.is_pi ? " On a Raspberry Pi it takes one extra word when starting the server." : "") + "</p>";
  h += '<div class="row"><label class="ck"><input type="checkbox" id="sdon"' + (s.enabled ? " checked" : "") + "> Copy camera SD cards by themselves</label></div>";
  if (s.cards.length) h += "<h4>Cards it knows</h4><ul class=\"keys\">" + s.cards.map(c => "<li>" + esc(c.label || "(no name)") + " → <b>" + esc(c.camera) + '</b> <button class="btn" type="button" data-forget="' + esc(c.card_key) + '">Forget</button></li>').join("") + "</ul>";
  return h + '<p class="msg" id="sdmsg"></p>';
}
function bindSd(el) {
  const msg = el.querySelector("#sdmsg");
  el.querySelector("#sdon").onchange = async e => { try { D.sd = await api("web/api/admin/sdcard", {method: "PUT", body: {enabled: e.target.checked}}); el.innerHTML = sdHtml(); bindSd(el); setMsg(el.querySelector("#sdmsg"), "Saved"); } catch (err) { setMsg(msg, err.message, true); } };
  el.querySelectorAll("[data-forget]").forEach(b => b.onclick = async () => { try { D.sd = await api("web/api/admin/sdcard/forget", {method: "POST", body: {card_key: b.dataset.forget}}); el.innerHTML = sdHtml(); bindSd(el); } catch (err) { setMsg(msg, err.message, true); } });
}

// ------------------------------------------------------------------ entry
let EL = null;
function renderAll() {
  if (!EL) return;
  EL.drive.innerHTML = driveHtml(); bindDrive(EL.drive);
  EL.sftp.innerHTML = sftpHtml(); bindSftp(EL.sftp);
  EL.sd.innerHTML = sdHtml(); bindSd(EL.sd);
}
async function render(els, opts) {
  EL = els; onAfter = (opts || {}).onImported || null;
  try { D = await api("web/api/admin/storage"); } catch (e) { Object.values(els).forEach(x => { if (x) x.innerHTML = '<p class="err">' + esc(e.message) + "</p>"; }); return; }
  renderAll();
  // the caller may add the Import card only now that it knows what's set up (Settings: only with SD cards or SFTP on)
  const imp = opts && opts.importsFor ? opts.importsFor(D) : els.imports;
  if (imp) renderImportCard(imp);
}
// the setup wizard's "Where to keep photos" step
async function info() { return api("web/api/admin/storage"); }
window.chfStorage = {render, info, driveHtml: d => { D = d; return driveHtml(true); }, bindDrive, size};
})();
