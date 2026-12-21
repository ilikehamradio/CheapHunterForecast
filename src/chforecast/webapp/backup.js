// The "Backup and restore" card (server side: backup.py, /web/api/admin/backup and /restore), shared by Settings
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

function render(el, opts) {
  opts = opts || {};
  el.innerHTML = (opts.setup ? "" : downloadHtml() + "<hr>") + restoreHtml(opts.setup);
  if (!opts.setup) bindDownload(el);
  bindRestore(el, opts);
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

function upload(file, pw, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", "web/api/admin/restore"); x.withCredentials = true;
    x.setRequestHeader("Content-Type", "application/octet-stream");
    x.setRequestHeader("X-Restore-Confirm", "replace-everything");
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
