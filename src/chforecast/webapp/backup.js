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

async function errOf(r) { let j = null; try { j = await r.json(); } catch (e) { /* not json */ } return {detail: j && typeof j.detail === "string" ? j.detail : r.status + " " + r.statusText, password: j && j.password}; }

function downloadHtml() {
  return '<h4>Download a backup</h4>'
    + '<p class="note">One file with everything this server knows: settings, properties, cameras, visits and forecasts, share keys, the admin token your app is paired with, your storage sign-ins, and what you taught it. <b>Not included:</b> your photos (they stay where they are) and the detection models (download them again in one click under Detection models).</p>'
    + '<form id="bkform">'
    + '<div class="row"><label class="ck"><input type="checkbox" id="bkprotect" checked> Protect with a password</label></div>'
    + '<div id="bkpw"><label class="f" for="bkpass">Password (at least ' + MIN + ' characters)</label><input type="password" id="bkpass" autocomplete="new-password" minlength="' + MIN + '" maxlength="1024">'
    + '<label class="f" for="bkpass2">Type it again</label><input type="password" id="bkpass2" autocomplete="new-password" maxlength="1024">'
    + '<p class="note">Write it down or keep it in a password manager. Without it the backup can’t be opened: nobody can get it back for you.</p></div>'
    + '<p class="banner" id="bkwarn"><b>This file can unlock your server. Keep it somewhere safe.</b> <span id="bkwarn2"></span></p>'
    + '<div class="row"><button class="btn primary bkbig" type="submit" id="bkgo">Download a backup</button></div>'
    + '<div class="msg" id="bkmsg" role="status"></div></form>';
}

function restoreHtml(setup) {
  return (setup ? "" : '<h4>Restore from a backup</h4>')
    + '<p class="note">' + (setup ? "Moving from another CheapHunter Forecast server? Put its backup here and this server takes over everything it had." : "Moving to a new server, or putting things back after a problem? Choose a backup made here or with <code>chforecast backup</code>.") + ' Your photos aren’t touched.</p>'
    + '<form id="rsform"><label class="f" for="rsfile">Backup file</label><input type="file" id="rsfile">'
    + '<label class="f" for="rspass">Backup password (if it has one)</label><input type="password" id="rspass" autocomplete="off" maxlength="1024">'
    + '<div class="row"><button class="btn danger bkbig" type="submit" id="rsgo">Restore from a backup…</button></div>'
    + '<div id="rsconfirm" hidden></div><div class="msg" id="rsmsg" role="status"></div></form>';
}

function mergeHtml() {
  return '<h4>Bring in results from another server</h4>'
    + '<p class="note">Already went through the same photos on another CheapHunter Forecast server (or an earlier install)? Bring in what it found, so this server doesn’t process them all again. Only the results come in: this server keeps its own settings, admin token, pairing, share keys and photo source.</p>'
    + '<form id="mgform"><label class="f" for="mgfile">That server’s backup file</label><input type="file" id="mgfile">'
    + '<label class="f" for="mgpass">Backup password (if it has one)</label><input type="password" id="mgpass" autocomplete="off" maxlength="1024">'
    + '<div class="row"><button class="btn primary bkbig" type="submit" id="mggo">Check the file</button></div>'
    + '<div id="mgpreview" hidden></div><div class="msg" id="mgmsg" role="status"></div></form>';
}

function render(el, opts) {
  opts = opts || {};
  el.innerHTML = (opts.setup ? "" : downloadHtml() + "<hr>") + restoreHtml(opts.setup) + (opts.setup ? "" : "<hr>" + mergeHtml());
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
  if (p.unseen) li.push(plural(p.unseen, "photo isn’t", "photos aren’t") + " in this server’s list yet (it hasn’t found them in your photo source): skipped, unless you tick the box below.");
  if (p.cameras_to_add.length) li.push("Cameras to add: " + p.cameras_to_add.map(c => esc(c.name)).join(", ") + ".");
  if (p.properties_to_add.length) li.push("Properties to add: " + p.properties_to_add.map(esc).join(", ") + ".");
  if (p.camera_locations_to_fill.length) li.push("Camera locations to fill in (none set here yet): " + p.camera_locations_to_fill.map(esc).join(", ") + ".");
  return li.length ? "<ul>" + li.map(x => "<li>" + x + "</li>").join("") + "</ul>" : "";
}

function bindMerge(el) {
  const $ = id => el.querySelector("#" + id);
  const msg = $("mgmsg"), box = $("mgpreview");
  const fail = t => { msg.className = "msg err"; msg.textContent = t; };
  const api = (method, path, body) => fetch("web/api/admin/merge" + path, {method, credentials: "same-origin",
    headers: body ? {"Content-Type": "application/json"} : {}, body: body ? JSON.stringify(body) : undefined});
  const reset = () => { box.hidden = true; box.innerHTML = ""; $("mggo").disabled = false; };
  $("mgform").onsubmit = async e => {
    e.preventDefault(); msg.className = "msg"; msg.textContent = ""; reset();
    const f = $("mgfile").files[0];
    if (!f) { fail("Choose the other server’s backup file first."); return; }
    if (f.size > MAX_UPLOAD) { fail("That file is too large to be a backup of a server (over 2 GB)."); return; }
    $("mggo").disabled = true; msg.textContent = "Uploading… 0%";
    let r;
    try { r = await upload(f, $("mgpass").value, p => { msg.textContent = p < 1 ? "Uploading… " + Math.floor(p * 100) + "%" : "Checking the file and comparing its photos with this server’s…"; }, "web/api/admin/merge/check", false); }
    catch (err) { $("mggo").disabled = false; fail("Couldn’t check the file: " + err.message); return; }
    $("mggo").disabled = false;
    if (r.status === 401) { fail("You were signed out. Sign in again, then try once more."); return; }
    if (r.status !== 200) {
      if (r.body.password === "needed") { fail("This backup is protected with a password. Type it in “Backup password” and press Check the file again."); $("mgpass").focus(); return; }
      if (r.body.password === "wrong") { fail("That password isn’t right for this backup. Check it (it’s case-sensitive) and try again."); $("mgpass").focus(); return; }
      fail("Couldn’t check the file: " + (r.body.detail || r.status) + ". Nothing on this server was changed."); return;
    }
    $("mgpass").value = ""; msg.textContent = "";
    showPreview(r.body);
  };
  function showPreview(j) {
    const p = j.preview;
    box.hidden = false;
    box.innerHTML = '<div class="banner bkconfirm mgpreview"><p class="bkbigtext ok">' + (p.match ? plural(p.match, "photo matches", "photos match") : "No photos match") + "</p>"
      + "<p>" + (p.match ? "They get their results from the file (animals, species and times) and aren’t processed here again." : "Nothing in this file is waiting to be processed here.") + " The file has " + plural(p.photos_in_file, "photo", "photos") + ".</p>"
      + previewList(p)
      + (p.unseen ? '<div class="row"><label class="ck"><input type="checkbox" id="mgunseen"> Also add the ' + plural(p.unseen, "photo", "photos") + " this server hasn’t found yet, as processed. Only if your photo source holds the very same files.</label></div>" : "")
      + "<p class=\"note\">Your settings, admin token, pairing, share keys and photo source stay as they are. Running this twice changes nothing the second time.</p>"
      + '<div class="row"><button class="btn primary bkbig" type="button" id="mgyes">Bring in the results</button><button class="btn" type="button" id="mgno">Cancel</button></div></div>';
    const sync = () => { const on = $("mgunseen") && $("mgunseen").checked; $("mgyes").disabled = !p.match && !on; };
    if ($("mgunseen")) $("mgunseen").onchange = sync;
    sync();
    $("mgno").onclick = async () => { reset(); await api("DELETE", ""); };
    $("mgyes").onclick = () => go(j.id, !!($("mgunseen") && $("mgunseen").checked));
  }
  async function go(id, addUnseen) {
    reset(); $("mggo").disabled = true; msg.className = "msg"; msg.textContent = "Bringing in the results…";
    const r = await api("POST", "/apply", {id, add_unseen: addUnseen});
    if (!r.ok) { $("mggo").disabled = false; const x = await errOf(r); fail("Couldn’t start: " + x.detail); return; }
    let j = await r.json();
    while (j.state === "running") {
      if (j.total) msg.innerHTML = "Bringing in the results… " + j.done.toLocaleString() + " of " + plural(j.total, "photo", "photos")
        + ' <progress max="' + j.total + '" value="' + j.done + '"></progress>';
      await sleep(1000);
      try { j = await (await api("GET", "")).json(); } catch (e) { /* try again */ }
    }
    $("mggo").disabled = false;
    if (j.state === "failed") { fail(j.error || "Couldn’t bring the results in."); return; }
    const s = j.summary;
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
    $("bkwarn2").textContent = on ? "It holds your admin token and storage sign-ins, locked with your password." : "Without a password, anyone who gets this file can sign in to your server and your photo storage."; };
  $("bkprotect").onchange = sync; sync();
  $("bkform").onsubmit = async e => {
    e.preventDefault();
    const msg = $("bkmsg"), btn = $("bkgo"), on = $("bkprotect").checked, pw = on ? $("bkpass").value : "";
    msg.className = "msg";
    if (on && pw.length < MIN) { msg.className = "msg err"; msg.textContent = "Use a password of at least " + MIN + " characters, or untick “Protect with a password”."; return; }
    if (on && pw !== $("bkpass2").value) { msg.className = "msg err"; msg.textContent = "The two passwords don’t match."; return; }
    btn.disabled = true; msg.textContent = "Making the backup…";
    try {
      const r = await fetch("web/api/admin/backup", {method: "POST", credentials: "same-origin", headers: {"Content-Type": "application/json"}, body: JSON.stringify({password: pw})});
      if (!r.ok) { const x = await errOf(r); throw new Error(x.detail); }
      const name = ((r.headers.get("content-disposition") || "").match(/filename="([^"]+)"/) || [])[1] || "forecast-backup.tar.gz";
      const url = URL.createObjectURL(await r.blob()), a = document.createElement("a");
      a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      $("bkpass").value = ""; $("bkpass2").value = "";
      msg.className = "msg okmsg"; msg.textContent = "Downloaded " + name + ". Copy it off this computer too, e.g. to a USB stick or your cloud storage.";
    } catch (err) { msg.className = "msg err"; msg.textContent = "Couldn’t make the backup: " + err.message; }
    btn.disabled = false;
  };
}

function upload(file, pw, onProgress, url, confirm) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", url || "web/api/admin/restore"); x.withCredentials = true;
    x.setRequestHeader("Content-Type", "application/octet-stream");
    if (confirm !== false) x.setRequestHeader("X-Restore-Confirm", "replace-everything");
    if (pw) x.setRequestHeader("X-Backup-Password", b64(pw));
    x.upload.onprogress = e => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    x.onload = () => { let j = null; try { j = JSON.parse(x.responseText); } catch (e) { /* not json */ } resolve({status: x.status, body: j || {}}); };
    x.onerror = () => reject(new Error("the upload didn’t get through. Check the connection and try again."));
    x.send(file);
  });
}

async function waitForRestart(msg, signIn) {
  // the server stops (health fails), then comes back; then reload, or first say to sign in with the restored token
  let down = false; const t0 = Date.now();
  while (Date.now() - t0 < 180000) {
    await sleep(1500);
    let ok = false; try { ok = (await fetch("api/v1/health", {cache: "no-store"})).ok; } catch (e) { ok = false; }
    if (!ok) down = true;
    if (ok && (down || Date.now() - t0 > 30000)) {
      if (!signIn) { location.href = "./"; return; }
      msg.className = "msg okmsg";
      msg.innerHTML = "Done: the server is running with the backup. Sign in with the admin token of the server this backup came from (the one you saved when you set it up). Your CheapHunter app keeps working if it was paired with that server."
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
      + "<p>Settings, properties, cameras, visits, share keys, the admin token and storage sign-ins all become what’s in <b>" + esc(f.name) + "</b>. What’s on this server now is gone. Your photos aren’t touched.</p>"
      + "<p>The server restarts by itself when it’s done. If the backup came from another server, sign in afterwards with <b>that</b> server’s admin token.</p>"
      + '<div class="row"><button class="btn danger bkbig" type="button" id="rsyes">Replace everything</button><button class="btn" type="button" id="rsno">Cancel</button></div></div>';
    $("rsno").onclick = () => { box.hidden = true; box.innerHTML = ""; };
    $("rsyes").onclick = () => go(f);
  };
  async function go(f) {
    box.hidden = true; box.innerHTML = ""; $("rsgo").disabled = true; msg.className = "msg";
    msg.textContent = "Uploading… 0%";
    let r;
    try { r = await upload(f, $("rspass").value, p => { msg.textContent = p < 1 ? "Uploading… " + Math.floor(p * 100) + "%" : "Checking the backup…"; }); }
    catch (err) { $("rsgo").disabled = false; fail("Couldn’t restore: " + err.message); return; }
    $("rsgo").disabled = false;
    if (r.status === 401) { fail("You were signed out. Sign in again, then try once more."); return; }
    if (r.status !== 200) {
      if (r.body.password === "needed") { fail("This backup is protected with a password. Type it in “Backup password” and press Restore again."); $("rspass").focus(); return; }
      if (r.body.password === "wrong") { fail("That password isn’t right for this backup. Check it (it’s case-sensitive) and try again."); $("rspass").focus(); return; }
      fail("Couldn’t restore: " + (r.body.detail || r.status) + ". Nothing on this server was changed."); return;
    }
    $("rspass").value = ""; $("rsgo").disabled = true;
    const b = r.body;
    const signin = b.token_changes ? " Afterwards, sign in with the admin token of the server this backup came from." : "";
    if (!b.restarting) { msg.className = "msg okmsg"; msg.textContent = "The backup checks out. Restart the server to finish (in Portainer: Containers → cheaphunter-forecast → Restart)." + signin; return; }
    msg.className = "msg okmsg"; msg.textContent = "The backup checks out. Restoring: the server is restarting, and this page reloads by itself in a moment." + signin;
    if (opts.onRestored) opts.onRestored(b);
    waitForRestart(msg, b.token_changes);
  }
}

window.chfBackup = {render};
})();
