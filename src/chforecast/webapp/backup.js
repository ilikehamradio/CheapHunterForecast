// The "Backup and restore" card (server side: backup.py, /web/api/admin/backup and /restore, and merge.py,
// /web/api/admin/merge for "Bring in results from another server", Settings only), shared by Settings
// (app.js) and the setup wizard right after the claim (setup.js). Plain words, one button each. The password
// travels in the request body (download) or a header (restore), never in a URL, and is never stored here.
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const MIN = 8, MAX_UPLOAD = 2 * 1024 ** 3;
const b64 = s => { const u = new TextEncoder().encode(s); let x = ""; u.forEach(c => { x += String.fromCharCode(c); }); return btoa(x); };
const sleep = ms => new Promise(r => setTimeout(r, ms));

// every request through the toast helper (toast.js): it toasts a failure, and the outcome when ok: names it; the
// lines under the buttons keep the progress and the longer instructions
const T = window.chfToast;
// a backup's password problem, in plain words (the server says needed or wrong)
const pwText = (e, again) => e.body && e.body.password === "needed" ? "This backup is protected with a password. Type it in “Backup password” and press " + again + " again."
  : e.body && e.body.password === "wrong" ? "That password isn’t right for this backup. Check it (it’s case-sensitive) and try again." : "";

// the server's reason as a whole sentence, before another one
const sentence = m => /[.!?]$/.test(m) ? m : m + ".";
// after a restore that changes the admin access key, the sign-in says which key (app.js showLogin): its page's own
// refreshes find themselves signed out, so the sign-in can show before the "Done" below is read
let SIGN_IN = "";
const signInNote = done => { if (done) SIGN_IN = ""; return SIGN_IN; };   // done: signed in, so it's not said again

function downloadHtml() {
  return '<h4>Download a backup</h4>'
    + '<p class="note">One file with everything this server knows: settings, properties, cameras, visits and forecasts, share keys, the admin access key your app is paired with, your storage sign-ins, and what you taught it. <b>Not included:</b> your photos (they stay where they are) and the detection models (download them again with one button under Detection models).</p>'
    + '<form id="bkform">'
    + '<div class="row"><label class="ck"><input type="checkbox" id="bkprotect" checked> Protect with a password</label></div>'
    + '<div id="bkpw"><label class="f" for="bkpass">Password (at least ' + MIN + ' characters)</label><input type="password" id="bkpass" autocomplete="new-password" minlength="' + MIN + '" maxlength="1024">'
    + '<label class="f" for="bkpass2">Type it again</label><input type="password" id="bkpass2" autocomplete="new-password" maxlength="1024">'
    + '<p class="note">Write it down or keep it in a password manager. Without it the backup can’t be opened: nobody can get it back for you.</p></div>'
    + '<p class="banner" id="bkwarn"><b>This file can unlock your server. Keep it somewhere safe.</b> <span id="bkwarn2"></span></p>'
    + '<div class="row"><button class="btn primary bkbig" type="submit" id="bkgo">Download a backup</button></div>'
    + '<div class="msg" id="bkmsg" role="status"></div></form>';
}

// a file to upload: a real button opens the picker (the input stays hidden), the chosen file's name next to it
function picker(id, label, text) {
  return '<label class="f" for="' + id + 'btn">' + label + "</label>"
    + '<div class="row"><button class="btn" type="button" id="' + id + 'btn" data-for="' + id + '" aria-describedby="' + id + 'name">' + text + "</button>"
    + '<span class="fname" id="' + id + 'name">No file chosen</span></div><input type="file" id="' + id + '" hidden tabindex="-1">';
}
function bindPickers(el) {
  el.querySelectorAll("button[data-for]").forEach(b => {
    const i = el.querySelector("#" + b.dataset.for), n = el.querySelector("#" + b.dataset.for + "name");
    b.onclick = () => i.click();
    i.onchange = () => { n.textContent = i.files[0] ? i.files[0].name : "No file chosen"; };
  });
}

function restoreHtml(setup) {
  return (setup ? "" : '<h4>Restore from a backup</h4>')
    + '<p class="note">' + (setup ? "Moving from another CheapHunter Forecast server? Put its backup here and this server takes over everything it had." : "Moving to a new server, or putting things back after a problem? Choose a backup made here or with <code>chforecast backup</code>.") + ' Your photos aren’t touched.</p>'
    + '<form id="rsform">' + picker("rsfile", "Backup file", "Choose the backup file…")
    + '<label class="f" for="rspass">Backup password (if it has one)</label><input type="password" id="rspass" autocomplete="off" maxlength="1024">'
    + '<div class="row"><button class="btn danger bkbig" type="submit" id="rsgo">Restore from a backup…</button></div>'
    + '<div id="rsconfirm" hidden></div><div class="msg" id="rsmsg" role="status"></div></form>';
}

function mergeHtml() {
  return '<h4>Bring in results from another server</h4>'
    + '<p class="note">Already went through the same photos on another CheapHunter Forecast server (or an earlier install)? Bring in what it found, so this server doesn’t process them all again. Only the results come in: this server keeps its own settings, admin access key, pairing, share keys and photo source.</p>'
    + '<form id="mgform">' + picker("mgfile", "That server’s backup file", "Choose that server’s backup file…")
    + '<label class="f" for="mgpass">Backup password (if it has one)</label><input type="password" id="mgpass" autocomplete="off" maxlength="1024">'
    + '<div class="row"><button class="btn primary bkbig" type="submit" id="mggo">Check the file</button></div>'
    + '<div id="mgpreview" hidden></div><div class="msg" id="mgmsg" role="status"></div></form>';
}

function render(el, opts) {
  opts = opts || {};
  el.innerHTML = (opts.setup ? "" : downloadHtml() + "<hr>") + restoreHtml(opts.setup) + (opts.setup ? "" : "<hr>" + mergeHtml());
  bindPickers(el);
  if (!opts.setup) bindDownload(el);
  bindRestore(el, opts);
  if (!opts.setup) bindMerge(el);
}

const plural = (n, one, many) => n.toLocaleString() + " " + (n === 1 ? one : many);

function previewList(p) {
  const li = [];
  if (p.path_change) li.push(p.path_change.kind === "add"
    ? "This server’s photo paths start with the folder <b>" + esc(p.path_change.folder) + "</b> and the file’s don’t, so they were matched with that in mind."
    : "The file’s photo paths start with the folder <b>" + esc(p.path_change.folder) + "</b> and this server’s don’t, so they were matched with that in mind.");
  if (p.already) li.push(plural(p.already, "photo is", "photos are") + " processed here already: kept as they are.");
  if (p.different) li.push(plural(p.different, "photo has", "photos have") + " the same name but a different size here (a different file): processed here.");
  if (p.not_processed) li.push(plural(p.not_processed, "photo wasn’t", "photos weren’t") + " processed on the other server either.");
  if (p.unseen) li.push(plural(p.unseen, "photo isn’t", "photos aren’t") + " in this server’s list yet (it hasn’t found them in your photo source): skipped, unless you check the box below.");
  if (p.cameras_to_add.length) li.push("Cameras to add: " + p.cameras_to_add.map(c => esc(c.name)).join(", ") + ".");
  if (p.properties_to_add.length) li.push("Properties to add: " + p.properties_to_add.map(esc).join(", ") + ".");
  if (p.camera_locations_to_fill.length) li.push("Camera locations to fill in (none set here yet): " + p.camera_locations_to_fill.map(esc).join(", ") + ".");
  return li.length ? "<ul>" + li.map(x => "<li>" + x + "</li>").join("") + "</ul>" : "";
}

function bindMerge(el) {
  const $ = id => el.querySelector("#" + id);
  const msg = $("mgmsg"), box = $("mgpreview");
  const fail = t => { msg.className = "msg err"; msg.textContent = t; };
  const reset = () => { box.hidden = true; box.innerHTML = ""; $("mggo").disabled = false; };
  $("mgform").onsubmit = async e => {
    e.preventDefault(); msg.className = "msg"; msg.textContent = ""; reset();
    const f = $("mgfile").files[0];
    if (!f) { fail("Choose the other server’s backup file first."); return; }
    if (f.size > MAX_UPLOAD) { fail("That file is too large to be a backup of a server (over 2 GB)."); return; }
    msg.textContent = "Uploading… 0%";
    let j;
    try { j = await upload(f, $("mgpass").value, p => { msg.textContent = p < 1 ? "Uploading… " + Math.floor(p * 100) + "%" : "Checking the file and comparing its photos with this server’s…"; },
      "web/api/admin/merge/check", false, $("mggo"), null, (m, e) => pwText(e, "Check the file") || "Couldn’t check the file: " + sentence(m) + " Nothing on this server was changed."); }
    catch (err) { msg.textContent = ""; if (pwText(err)) $("mgpass").focus(); return; }
    $("mgpass").value = ""; msg.textContent = "";
    showPreview(j);
  };
  function showPreview(j) {
    const p = j.preview;
    box.hidden = false;
    box.innerHTML = '<div class="banner bkconfirm mgpreview"><p class="bkbigtext ok">' + (p.match ? plural(p.match, "photo matches", "photos match") : "No photos match") + "</p>"
      + "<p>" + (p.match ? "They get their results from the file (animals, species and times) and aren’t processed here again." : "Nothing in this file is waiting to be processed here.") + " The file has " + plural(p.photos_in_file, "photo", "photos") + ".</p>"
      + previewList(p)
      + (p.unseen ? '<div class="row"><label class="ck"><input type="checkbox" id="mgunseen"> Also add the ' + plural(p.unseen, "photo", "photos") + " this server hasn’t found yet, as processed. Only if your photo source holds the very same files.</label></div>" : "")
      + "<p class=\"note\">Your settings, admin access key, pairing, share keys and photo source stay as they are. Running this twice changes nothing the second time.</p>"
      + '<div class="row"><button class="btn primary bkbig" type="button" id="mgyes">Bring in the results</button><button class="btn" type="button" id="mgno">Cancel</button></div></div>';
    const sync = () => { const on = $("mgunseen") && $("mgunseen").checked; $("mgyes").disabled = !p.match && !on; };
    if ($("mgunseen")) $("mgunseen").onchange = sync;
    sync();
    $("mgno").onclick = async () => { reset(); try { await T.send("web/api/admin/merge", {method: "DELETE", ok: null}); } catch (e) { /* toasted */ } };
    $("mgyes").onclick = () => go(j.id, !!($("mgunseen") && $("mgunseen").checked));
  }
  async function go(id, addUnseen) {
    reset(); $("mggo").disabled = true; msg.className = "msg"; msg.textContent = "Bringing in the results…";
    let j;
    try { j = await T.send("web/api/admin/merge/apply", {method: "POST", body: {id, add_unseen: addUnseen}, ok: null, plain: x => "Couldn’t start: " + x}); }
    catch (e) { $("mggo").disabled = false; msg.textContent = ""; return; }
    while (j.state === "running") {
      if (j.total) msg.innerHTML = "Bringing in the results… " + j.done.toLocaleString() + " of " + plural(j.total, "photo", "photos")
        + ' <progress max="' + j.total + '" value="' + j.done + '"></progress>';
      await sleep(1000);
      try { j = await T.send("web/api/admin/merge"); } catch (e) { /* try again */ }
    }
    $("mggo").disabled = false;
    if (j.state === "failed") { msg.textContent = ""; T.err(j.error || "Couldn’t bring the results in."); return; }
    const s = j.summary;
    T.ok("Results brought in: " + plural(s.merged, "photo", "photos"));
    msg.className = "msg okmsg";
    msg.textContent = "Done: " + plural(s.merged, "photo", "photos") + " got their results"
      + (s.duplicates ? " (and " + plural(s.duplicates, "duplicate", "duplicates") + ")" : "") + ". "
      + (s.cameras_added.length ? "Cameras added: " + s.cameras_added.join(", ") + ". " : "")
      + (s.needs_models ? plural(s.needs_models, "photo needs", "photos need") + " the models at this server’s settings and will be processed here. " : "")
      + (s.changed_meanwhile ? plural(s.changed_meanwhile, "photo was", "photos were") + " processed here meanwhile and kept. " : "")
      + "Visits are recounted and the forecast is rebuilt in the next minute or two.";
  }
}

function bindDownload(el) {
  const $ = id => el.querySelector("#" + id);
  const sync = () => { const on = $("bkprotect").checked; $("bkpw").hidden = !on; $("bkwarn").classList.toggle("bad", !on);
    $("bkwarn2").textContent = on ? "It holds your admin access key and storage sign-ins, locked with your password." : "Without a password, anyone who gets this file can sign in to your server and your photo storage."; };
  $("bkprotect").onchange = sync; sync();
  $("bkform").onsubmit = async e => {
    e.preventDefault();
    const msg = $("bkmsg"), btn = $("bkgo"), on = $("bkprotect").checked, pw = on ? $("bkpass").value : "";
    msg.className = "msg";
    if (on && pw.length < MIN) { msg.className = "msg err"; msg.textContent = "Use a password of at least " + MIN + " characters, or uncheck “Protect with a password”."; return; }
    if (on && pw !== $("bkpass2").value) { msg.className = "msg err"; msg.textContent = "The two passwords don’t match."; return; }
    msg.textContent = "Making the backup…";
    try {
      const r = await T.send("web/api/admin/backup", {method: "POST", body: {password: pw}, btn, response: true, timeout: 0, ok: "Backup downloaded",
        plain: x => "Couldn’t make the backup: " + x});
      const name = ((r.headers.get("content-disposition") || "").match(/filename="([^"]+)"/) || [])[1] || "forecast-backup.tar.gz";
      const url = URL.createObjectURL(await r.blob()), a = document.createElement("a");
      a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      $("bkpass").value = ""; $("bkpass2").value = "";
      msg.className = "msg okmsg"; msg.textContent = "Saved as " + name + ". Copy it off this computer too, e.g. to a USB stick or your cloud storage.";
    } catch (err) { msg.textContent = ""; if (!err.toasted) T.err("Couldn’t make the backup: " + err.message); }
  };
}

// a backup file up to the server, with progress; its errors toast (plain: in words for this card)
function upload(file, pw, onProgress, url, confirm, btn, ok, plain) {
  const headers = {};
  if (confirm !== false) headers["X-Restore-Confirm"] = "replace-everything";
  if (pw) headers["X-Backup-Password"] = b64(pw);
  return T.send(url || "web/api/admin/restore", {method: "POST", raw: file, headers, progress: onProgress, btn, ok, plain, timeout: 0});
}

async function waitForRestart(msg, signIn, run) {
  // the server stops (health fails), then comes back; then reload, or first say to sign in with the restored token. A
  // restart too quick to be seen failing shows as another run (health says which; run: the one that took the backup)
  let down = false; const t0 = Date.now();
  while (Date.now() - t0 < 180000) {
    await sleep(1500);
    let ok = false, now = ""; try { const h = await T.send("api/v1/health", {cache: "no-store"}); ok = true; now = h && h.run; } catch (e) { ok = false; }
    if (!ok) down = true;
    if (ok && (down || (run && now && now !== run) || Date.now() - t0 > 30000)) {
      if (!signIn) { location.href = "./"; return; }
      msg.className = "msg okmsg";
      msg.innerHTML = "Done: the server is running with the backup. Sign in with the admin access key of the server this backup came from (the one you saved when you set it up). Your CheapHunter app keeps working if it was paired with that server."
        + '<div class="row"><button class="btn primary bkbig" type="button" id="rssignin">Sign in</button></div>';
      msg.querySelector("#rssignin").onclick = () => { location.href = "./"; };
      return;
    }
  }
  msg.className = "msg err"; msg.textContent = "The server hasn’t come back yet. Wait a minute and reload this page. If it still doesn’t answer, restart it (in Portainer: Containers → cheaphunter-forecast → Restart).";
}

function bindRestore(el, opts) {
  const $ = id => el.querySelector("#" + id);
  const msg = $("rsmsg"), box = $("rsconfirm");
  const fail = t => { msg.className = "msg err"; msg.textContent = t; };
  $("rsform").onsubmit = e => {
    e.preventDefault(); msg.className = "msg"; msg.textContent = "";
    const f = $("rsfile").files[0];
    if (!f) { fail("Choose the backup file first."); return; }
    if (f.size > MAX_UPLOAD) { fail("That file is too large to be a backup of this server (over 2 GB)."); return; }
    box.hidden = false;
    box.innerHTML = '<div class="banner bad bkconfirm"><p class="bkbigtext">This replaces everything on this server</p>'
      + "<p>Settings, properties, cameras, visits, share keys, the admin access key and storage sign-ins all become what’s in <b>" + esc(f.name) + "</b>. What’s on this server now is gone. Your photos aren’t touched.</p>"
      + "<p>The server restarts by itself when it’s done. If the backup came from another server, sign in afterward with <b>that</b> server’s admin access key.</p>"
      + '<div class="row"><button class="btn danger bkbig" type="button" id="rsyes">Replace everything</button><button class="btn" type="button" id="rsno">Cancel</button></div></div>';
    $("rsno").onclick = () => { box.hidden = true; box.innerHTML = ""; };
    $("rsyes").onclick = () => go(f);
  };
  async function go(f) {
    box.hidden = true; box.innerHTML = ""; msg.className = "msg";
    msg.textContent = "Uploading… 0%";
    let b;
    try { b = await upload(f, $("rspass").value, p => { msg.textContent = p < 1 ? "Uploading… " + Math.floor(p * 100) + "%" : "Checking the backup…"; }, null, true, $("rsgo"),
      "The backup checks out", (m, e) => pwText(e, "Restore") || (e.status === 401 ? "You were signed out. Sign in again, then try once more." : "Couldn’t restore: " + sentence(m) + " Nothing on this server was changed.")); }
    catch (err) { msg.textContent = ""; if (pwText(err)) $("rspass").focus(); return; }
    $("rspass").value = ""; $("rsgo").disabled = true;
    const signin = b.token_changes ? " Afterward, sign in with the admin access key of the server this backup came from." : "";
    if (!b.restarting) { msg.className = "msg okmsg"; msg.textContent = "The backup checks out. Restart the server to finish (in Portainer: Containers → cheaphunter-forecast → Restart)." + signin; return; }
    msg.className = "msg okmsg"; msg.textContent = "The backup checks out. Restoring: the server is restarting, and this page reloads by itself in a moment." + signin;
    if (b.token_changes) SIGN_IN = "The server is running with the backup. Sign in with the admin access key of the server this backup came from.";
    if (opts.onRestored) opts.onRestored(b);
    waitForRestart(msg, b.token_changes, b.run);
  }
}

window.chfBackup = {render, signInNote};
})();
