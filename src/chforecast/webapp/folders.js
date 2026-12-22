// Settings → Photos → Folders & cameras (server: folders.py, storages.py): every storage the server reads, at the
// same time, each in its own box ("On your NAS (SMB)", "On this server"...), with its top folders. Tick the folders
// to read and pick the camera each one is from. Every folder says where it is ("NAS › creek"), in the box, the
// camera picker and the "Save will do this" list, so folders with look-alike names on two storages are never mixed
// up. With more than one storage, one is the Default: where SD-card imports, the SFTP inbox and uploads go.
// Owner only: the shared view (guest.js) never loads this, and the server refuses share keys on its routes.
"use strict";
(function (root) {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const NEWCAM = "+new", NOCAM = "?";      // NOCAM: loose photos at the top, no camera picked yet
const plural = (n, one, many) => n.toLocaleString() + " " + (n === 1 ? one : many || one + "s");
const key = (sid, folder) => sid + "|" + folder;

// ------------------------------------------------------------------ pure: what the owner changed, in plain words
// The picks start as the server has them: read or not, and the camera ("" = the new camera named like the folder,
// when there's none yet).
function initial(ov) {
  const st = {};
  ov.storages.forEach(s => s.folders.forEach(f => {
    st[key(s.id, f.folder)] = {read: f.read, cam: f.waiting ? NOCAM : f.camera_exists ? f.camera : "", name: ""};
  }));
  return st;
}
function camName(ov, id) {
  const c = ov.cameras.find(x => x.camera === id);
  return c ? c.name : id;
}
// the camera a pick means, as the owner reads it
function target(ov, f, p) {
  if (p.cam === NOCAM) return null;
  if (p.cam === NEWCAM) return p.name.trim() ? "new camera “" + p.name.trim() + "”" : null;
  if (p.cam === "") return "new camera “" + f.new_camera_name + "”";
  return camName(ov, p.cam);
}
// the picks to send: only the folders the owner changed
function changes(ov, start, now) {
  const out = [];
  ov.storages.forEach(s => s.folders.forEach(f => {
    const k = key(s.id, f.folder), a = start[k], b = now[k];
    if (!b || (a.read === b.read && a.cam === b.cam && !(b.cam === NEWCAM && b.name.trim()))) return;
    if (b.cam === NEWCAM && !b.name.trim()) return;              // a new camera without a name yet: not sent
    if (b.cam === NOCAM && b.read) return;                       // loose photos at the top: their camera first
    out.push({storage: s.id, folder: f.folder, read: b.read, camera: b.cam === "" || b.cam === NEWCAM ? null : b.cam,
              new_name: b.cam === NEWCAM ? b.name.trim() : null});
  }));
  return out;
}
// what Save would do, one line each, every folder named with its storage ("NAS › creek → Creek camera")
function effects(ov, start, now) {
  const li = [];
  ov.storages.forEach(s => s.folders.forEach(f => {
    const k = key(s.id, f.folder), a = start[k], b = now[k];
    if (!b) return;
    const place = esc(f.place), cam = target(ov, f, b);
    if (a.read && !b.read) {
      li.push(place + " isn’t read any more." + (f.photos ? " Its " + plural(f.photos, "photo") + " here stay, with their results." : ""));
      return;
    }
    if (f.waiting) {
      if (b.read && cam) li.push(place + " → " + esc(cam) + ": the loose photos at the top are read as that camera and checked for animals.");
      else if (b.read) li.push(place + ": pick the camera the loose photos at the top are from.");
      else if (cam) li.push(place + " stays unread; its camera will be " + esc(cam) + ".");
      return;
    }
    if (!a.read && b.read) li.push(place + " is read again: new photos there are added and checked for animals.");
    if (b.read && cam && (a.cam !== b.cam || (b.cam === NEWCAM && b.name.trim()))) {
      li.push(place + " → " + esc(cam) + (f.photos ? ": " + plural(f.photos, "photo") + " move there. Their results stay; nothing is checked again." : "."));
    }
    if (b.cam === NEWCAM && !b.name.trim()) li.push(place + ": type the new camera’s name.");
  }));
  return li;
}
// pending: how many picks Save would send. Picks only take effect when Save is pressed: until then it says so.
function effectsHtml(lines, pending) {
  return lines.length ? "<p><b>Save will do this:</b></p><ul>" + lines.map(x => "<li>" + x + "</li>").join("") + "</ul>"
      + (pending ? '<p class="fcpend"><b>Not saved yet.</b> Nothing changes until you press Save changes.</p>' : "")
    : '<p class="note">Nothing changed yet. Tick or untick folders, or pick another camera, then Save changes.</p>';
}
// the Save button's words: what it would save, or why there's nothing to save
function saveLabel(pending) {
  return pending ? "Save " + plural(pending, "change") : "Save changes";
}

// ------------------------------------------------------------------ the card
// The one-time fingerprinting of older photos (server: hashfill.py), while it isn't finished: one small line.
function fingerprintHtml(fp) {
  if (!fp || fp.finished || !fp.total) return "";
  return '<p class="note fcfp" id="fcfp">Fingerprinting older photos so moved ones are recognized: '
    + fp.done.toLocaleString() + " of " + fp.total.toLocaleString() + "."
    + (fp.waiting && fp.waiting >= fp.left ? " Waiting for a storage that can’t be read now." : "") + "</p>";
}

const clock = t => { const d = t ? new Date(t) : null; return d && !isNaN(d) ? d.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"}) : ""; };
function stateHtml(s) {
  if (!s.enabled) return '<span class="fcstate off">Not read: stopped</span>';
  if (s.state === "down") return '<span class="fcstate bad">Not answering' + (s.down_since ? " since " + esc(clock(s.down_since)) : "") + "</span>";
  if (s.state === "paused") return '<span class="fcstate bad">Paused</span>';
  if (s.state === "ok") return '<span class="fcstate ok">Checked' + (s.last_ok ? " at " + esc(clock(s.last_ok)) : "") + "</span>";
  return '<span class="fcstate">Not checked yet</span>';
}
function camOptions(ov, f, p, many) {
  return (f.waiting ? '<option value="' + NOCAM + '"' + (p.cam === NOCAM ? " selected" : "") + ">Pick a camera…</option>"
    : f.camera_exists ? "" : '<option value=""' + (p.cam === "" ? " selected" : "") + ">New camera “" + esc(f.new_camera_name) + "”</option>")
    + ov.cameras.map(c => '<option value="' + esc(c.camera) + '"' + (p.cam === c.camera ? " selected" : "") + ">" + esc(c.name)
      + (many && c.property ? " (" + esc(c.property) + ")" : "") + "</option>").join("")
    + '<option value="' + NEWCAM + '"' + (p.cam === NEWCAM ? " selected" : "") + ">New camera…</option>";
}
function rowHtml(ov, s, f, p, many) {
  const k = key(s.id, f.folder), off = !p.read, dis = !s.enabled || s.state === "down" || s.state === "paused";
  const where = esc(s.short) + " › ";
  const chips = (f.new ? ' <span class="chg new">new folder</span>' : "") + (f.in_storage === false && f.photos ? ' <span class="chg gone">not in the storage now</span>' : "")
    + (f.waiting ? ' <span class="chg new">no camera yet</span>' : "");
  const count = f.waiting ? "Loose photos at the top · not read until you pick their camera"
    : f.photos ? plural(f.photos, "photo") + " here" : f.new ? "not read yet" : "no photos here";
  return '<div class="fcrow' + (off ? " off" : "") + '" data-k="' + esc(k) + '"' + (f.waiting ? ' data-waiting="1"' : "") + ">"
    + '<input type="checkbox" data-read' + (p.read ? " checked" : "") + (dis ? " disabled" : "") + ' aria-label="Read ' + esc(f.place) + '">'
    + '<div class="fn"><span class="fcplace">' + where + "</span><b>" + esc(f.folder === "main" ? "top folder" : f.folder) + "</b>" + chips
    + '<span class="note">' + (f.folder === "main" && !f.waiting ? "Photos at the top and in dated folders · " : "") + esc(count) + "</span></div>"
    + '<div class="pick"><select data-cam aria-label="Camera for ' + esc(f.place) + '"' + (dis || (off && !f.waiting) ? " disabled" : "") + ">" + camOptions(ov, f, p, many) + "</select>"
    + '<input type="text" data-name maxlength="64" placeholder="New camera’s name" aria-label="Name of the new camera for ' + esc(f.place) + '" value="' + esc(p.name) + '"' + (p.cam === NEWCAM ? "" : " hidden") + "></div></div>";
}
function storeHtml(ov, s, now, many) {
  const dis = s.state === "down" || s.state === "paused";
  const head = '<div class="fchead"><div class="nm"><b>' + esc(s.where) + "</b>"
    + (ov.show_default && s.default ? ' <span class="fcdef">Default</span>' : "")
    + '<span class="note">' + esc(s.kind === "library" ? "Photo library · " + s.detail : s.name + (s.detail ? " · " + s.detail : "")) + "</span></div>" + stateHtml(s) + "</div>";
  let h = '<div class="fcstore' + (dis ? " down" : "") + (s.enabled ? "" : " stopped") + '" data-sid="' + s.id + '">' + head;
  if (s.state === "down") h += '<p class="fcmsg err">Can’t reach this storage' + (s.error ? ": " + esc(s.error) : "") + ". Its " + plural(s.photos, "photo")
    + " and their results stay, and new photos are read when it answers again. The other storages are read as usual.</p>";
  else if (s.state === "paused" && s.error) h += '<p class="fcmsg err">' + esc(s.error) + "</p>";
  else if (s.list_error) h += '<p class="fcmsg note">Couldn’t look at its folders just now: the folders below are the ones the server has photos from.</p>';
  else if (!s.listed && s.enabled && s.state !== "down") h += '<p class="fcmsg note">Still looking at its folders: the ones below are those the server has photos from. Reload in a minute.</p>';
  h += s.folders.length ? s.folders.map(f => rowHtml(ov, s, f, now[key(s.id, f.folder)], many)).join("")
    : '<p class="fcmsg note">No folders with photos yet.</p>';
  if (s.folders_more) h += '<p class="fcmsg note">' + plural(s.folders_more, "more folder") + " aren’t listed; they’re read as the camera named like each.</p>";
  const foot = [];
  if (ov.show_default) {
    if (s.default) foot.push('<span class="note">' + (s.writable ? "New SD-card imports, SFTP-inbox photos and uploads go here."
      : "<b>Can’t take writes:</b> SD-card imports and SFTP-inbox photos wait on this server. Pick a default that can.") + "</span>");
    else if (s.enabled) foot.push('<button class="btn" type="button" data-default="' + s.id + '"' + (s.writable ? "" : ' disabled title="This storage can only be read"') + ">Make default</button>");
  }
  foot.unshift('<span class="note fccount">' + plural(s.photos, "photo") + " from here" + (!s.writable && !(ov.show_default && s.default) ? " · read-only for the server" : "") + "</span>");
  if (s.enabled) foot.push('<button class="btn" type="button" data-stop="' + s.id + '"' + (ov.storages.filter(x => x.enabled).length < 2 ? ' disabled title="It’s the only storage"' : "") + ">Stop reading</button>");
  else foot.push('<button class="btn" type="button" data-start="' + s.id + '">Read again</button>');
  if (ov.storages.length > 1) foot.push('<button class="btn danger" type="button" data-remove="' + s.id + '">Remove…</button>');
  return h + '<div class="fcfoot">' + foot.join("") + "</div></div>";
}

function render(el, opts) {
  opts = opts || {};
  const TOAST = window.chfToast, api = (path, o) => TOAST.send(path, o);
  let ov = null, start = {}, now = {}, saving = false;
  const draw = () => {
    const many = new Set(ov.cameras.map(c => c.property)).size > 1;
    let h = '<p class="note">The server reads every storage below at the same time. Tick the folders that hold trail-camera photos and pick the camera each one is from. '
      + "Each folder shows where it is (like <b>" + esc(ov.storages[0] ? ov.storages[0].short : "NAS") + " › creek</b>), so look-alike names on two storages aren’t mixed up. "
      + "A folder you don’t change is read as the camera named like it. Your storage itself is never changed.</p>";
    if (ov.default_note) h += '<div class="banner" id="fcnote"><p>' + esc(ov.default_note.message) + '</p><div class="row"><button class="btn" type="button" id="fcnoteok">OK</button></div></div>';
    if (ov.imports_waiting) h += '<div class="banner bad" id="fcwait"><p>' + esc(ov.imports_waiting.problem || (ov.imports_waiting.waiting + " imported photos wait on this server.")) + "</p></div>";
    h += fingerprintHtml(ov.fingerprints);
    h += ov.storages.map(s => storeHtml(ov, s, now, many)).join("");
    h += '<div class="fcfx" id="fcfx" aria-live="polite"></div>'
      + '<div class="fcacts"><button class="btn" type="button" id="fcadd">Add a storage</button><span class="sp"></span><button class="btn primary" type="button" id="fcsave" aria-describedby="fcfx">Save changes</button></div>';
    el.innerHTML = h;
    bind();
    fx();
  };
  const fx = () => {
    const out = el.querySelector("#fcfx"), save = el.querySelector("#fcsave");
    if (!out) return;
    const n = changes(ov, start, now).length;
    out.innerHTML = effectsHtml(effects(ov, start, now), n);
    if (saving) return;                       // the button says Saving… until the server answers
    save.disabled = !n;
    save.textContent = saveLabel(n);
    save.classList.toggle("pending", !!n);
    save.title = n ? "" : "Nothing to save yet: change a tick or a camera first";
  };
  const load = async (fresh) => {
    try { ov = await api("web/api/admin/folders" + (fresh ? "?fresh=1" : "")); }
    catch (err) { el.innerHTML = '<p class="err">' + esc(err.message) + "</p>"; return; }
    start = initial(ov); now = JSON.parse(JSON.stringify(start)); draw();
  };
  const took = (r) => {           // an action's answer: the new overview, and a moved default said out loud
    if (r && r.overview) { ov = r.overview; start = initial(ov); now = JSON.parse(JSON.stringify(start)); draw(); }
    if (r && r.default_note) TOAST.ok(r.default_note.message);
    if (opts.onChange) opts.onChange(r);
  };
  function bind() {
    el.querySelectorAll(".fcrow").forEach(row => {
      const p = now[row.dataset.k], read = row.querySelector("[data-read]"), sel = row.querySelector("[data-cam]"), name = row.querySelector("[data-name]");
      read.onchange = () => { p.read = read.checked; row.classList.toggle("off", !p.read); sel.disabled = !p.read && !row.dataset.waiting; fx(); };
      sel.onchange = () => {
        p.cam = sel.value; name.hidden = p.cam !== NEWCAM; if (!name.hidden) name.focus();
        if (sel.value !== NOCAM && !p.read && row.dataset.waiting) { p.read = read.checked = true; row.classList.remove("off"); }
        fx();
      };
      name.oninput = () => { p.name = name.value; fx(); };
    });
    el.querySelector("#fcsave").onclick = async (e) => {
      const picks = changes(ov, start, now), btn = e.currentTarget;
      if (!picks.length) { TOAST.err("Nothing to save yet: change a tick or a camera first.", btn); return; }
      saving = true; btn.textContent = "Saving…"; btn.setAttribute("aria-busy", "true");
      let r = null;
      try { r = await api("web/api/admin/folders", {method: "POST", body: {folders: picks}, btn, timeout: 300e3,
        ok: r => "Saved" + (r.moved ? ": " + plural(r.moved, "photo") + " moved, nothing checked again" : "")}); }
      catch (err) { /* the toast said why; the picks stay, to save again */ }
      finally { saving = false; btn.removeAttribute("aria-busy"); }
      if (r) took(r); else fx();
    };
    el.querySelector("#fcadd").onclick = () => { if (opts.onAdd) opts.onAdd(); };
    const ok = el.querySelector("#fcnoteok");
    if (ok) ok.onclick = async () => { try { await api("web/api/admin/storages/note/seen", {method: "POST", body: {}, ok: null}); } catch (e) { return; } ov.default_note = null; draw(); };
    const label = sid => { const s = ov.storages.find(x => x.id === +sid); return s ? s.where + (s.detail ? " (" + s.detail + ")" : "") : "this storage"; };
    el.querySelectorAll("[data-default]").forEach(b => b.onclick = async () => {
      try { took(await api("web/api/admin/storages/" + b.dataset.default + "/default", {method: "POST", body: {}, btn: b,
        ok: "Default storage: " + label(b.dataset.default) + ". New imports and uploads go there."})); } catch (e) { /* said */ } });
    el.querySelectorAll("[data-stop]").forEach(b => b.onclick = async () => {
      if (!confirm("Stop reading " + label(b.dataset.stop) + "? Its photos and results stay on the server, and you can read it again any time.")) return;
      try { took(await api("web/api/admin/storages/" + b.dataset.stop + "/stop", {method: "POST", body: {}, btn: b, ok: "Stopped reading it"})); } catch (e) { /* said */ } });
    el.querySelectorAll("[data-start]").forEach(b => b.onclick = async () => {
      try { took(await api("web/api/admin/storages/" + b.dataset.start + "/start", {method: "POST", body: {}, btn: b, ok: "Reading it again"})); } catch (e) { /* said */ } });
    el.querySelectorAll("[data-remove]").forEach(b => b.onclick = async () => {
      const s = ov.storages.find(x => x.id === +b.dataset.remove), how = await askRemove(s);
      if (!how) return;
      try { took(await api("web/api/admin/storages/" + s.id + "/remove", {method: "POST", body: {photos: how}, btn: b,
        ok: r => "Storage removed" + (r.photos_removed ? ": " + plural(r.photos_removed, "photo") + " removed from the server" : ": its photos and results stay")})); } catch (e) { /* said */ } });
  }
  load(false);
  return {reload: load};
}

// Remove…: keep its photos and results (the default), or remove them too. Nothing in the storage itself changes.
function askRemove(s) {
  return new Promise(resolve => {
    const d = document.createElement("dialog"); d.className = "confirm fcremove"; d.setAttribute("aria-labelledby", "fcremh");
    d.innerHTML = '<h3 id="fcremh">Remove ' + esc(s.where) + "?</h3>"
      + '<p class="note">The server stops reading it. Nothing in the storage itself is changed or deleted.</p>'
      + '<label><input type="radio" name="how" value="keep" checked> Keep its ' + plural(s.photos, "photo") + " and their results on the server</label><br>"
      + '<label><input type="radio" name="how" value="remove"> Remove its ' + plural(s.photos, "photo") + " and their sightings from the server</label>"
      + '<div class="row"><button class="btn" type="button" value="">Cancel</button><button class="btn danger" type="button" value="go">Remove storage</button></div>';
    let out = null;
    d.querySelectorAll("button").forEach(b => b.onclick = () => { out = b.value === "go" ? d.querySelector("[name=how]:checked").value : null; d.close(); });
    d.addEventListener("close", () => { d.remove(); resolve(out); });
    document.body.appendChild(d); d.showModal(); d.querySelector('button[value=""]').focus();
  });
}

root.chfFolders = {render, initial, changes, effects, effectsHtml, saveLabel, fingerprintHtml, NEWCAM, NOCAM};
})(typeof window !== "undefined" ? window : globalThis);
