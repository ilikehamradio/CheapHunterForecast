// Settings → Photos → Folders & cameras (server: folders.py, storages.py): every storage the server reads, at the
// same time, each in its own box ("On your NAS (SMB)", "On this server"...), with its top folders. Check the folders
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
    : '<p class="note">Nothing changed yet. Check or uncheck folders, or pick another camera, then Save changes.</p>';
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
    : f.photos ? plural(f.photos, "photo") + " here" + (!f.copies ? "" : f.copies >= f.photos ? " · all are copies of photos already counted, so they aren’t counted again"
      : " · " + f.copies.toLocaleString() + " of them " + (f.copies === 1 ? "is a copy" : "are copies") + " of photos already counted") : f.new ? "not read yet" : "no photos here";
  return '<div class="fcrow' + (off ? " off" : "") + '" data-k="' + esc(k) + '"' + (f.waiting ? ' data-waiting="1"' : "") + ">"
    + '<input type="checkbox" data-read' + (p.read ? " checked" : "") + (dis ? " disabled" : "") + ' aria-label="Read ' + esc(f.place) + '">'
    + '<div class="fn"><span class="fcplace">' + where + "</span><b>" + esc(f.top ? "top folder" : f.folder) + "</b>" + chips
    + '<span class="note">' + (f.top && !f.waiting ? "Photos at the top and in dated folders · " : "") + esc(count) + "</span>"
    + (f.top && tidyable(s) && s.tidy.dismissed ? '<button class="linkbtn" type="button" data-tidyopen="' + s.id + '">Move them into a folder…</button>' : "") + "</div>"
    + '<div class="pick"><select data-cam aria-label="Camera for ' + esc(f.place) + '"' + (dis || (off && !f.waiting) ? " disabled" : "") + ">" + camOptions(ov, f, p, many) + "</select>"
    + '<input type="text" data-name maxlength="64" placeholder="New camera’s name" aria-label="Name of the new camera for ' + esc(f.place) + '" value="' + esc(p.name) + '"' + (p.cam === NEWCAM ? "" : " hidden") + "></div></div>";
}
function storeHtml(ov, s, now, many, ui) {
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
  h += tidyHtml(ov, s, ui || {});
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
  if (s.enabled && s.top_there && !(s.tidy && s.tidy.job && s.tidy.job.state === "running")) foot.push('<button class="btn" type="button" data-tidyscan="' + s.id + '">Look for loose photos</button>');
  if (s.enabled) foot.push('<button class="btn" type="button" data-stop="' + s.id + '"' + (ov.storages.filter(x => x.enabled).length < 2 ? ' disabled title="It’s the only storage"' : "") + ">Stop reading</button>");
  else foot.push('<button class="btn" type="button" data-start="' + s.id + '">Read again</button>');
  if (ov.storages.length > 1) foot.push('<button class="btn danger" type="button" data-remove="' + s.id + '">Remove…</button>');
  return h + '<div class="fcfoot">' + foot.join("") + "</div></div>";
}

// ------------------------------------------------------------------ tidy the top (server: tidy.py)
// Loose photos at the top of a storage (and its dated and memory-card folders) aren't a camera. The offer moves
// them into a new folder the owner names, as a camera the owner picks: only with an explicit yes, after the write
// warning, one photo at a time (copied, checked, then the original deleted).
const fmtDay = d => { const x = d ? new Date(d + "T12:00:00") : null; return x && !isNaN(x) ? x.toLocaleDateString([], {month: "short", day: "numeric", year: "numeric"}) : ""; };
function tidyable(s) {
  const t = s.tidy;
  return !!(t && s.enabled && t.scan && (t.scan.photos || t.scan.videos) && !(t.job && ["running", "stopped", "failed"].includes(t.job.state)));
}
// what was found, in plain words ("12 loose photos, 2 dated folders and a memory card’s DCIM folder · Nov 3 – Nov 12, 2026")
function foundWords(sc) {
  const bits = [];
  if (sc.loose) bits.push(plural(sc.loose, "loose photo"));
  if (sc.dated && sc.dated.length) bits.push(plural(sc.dated.length, "dated folder") + " (" + sc.dated.slice(0, 3).map(esc).join(", ") + (sc.dated.length > 3 ? "…" : "") + ")");
  if (sc.card && sc.card.length) bits.push((sc.card.length === 1 ? "a memory card’s " + esc(sc.card[0]) + " folder" : plural(sc.card.length, "memory-card folder")));
  const when = sc.first ? (sc.first === sc.last ? fmtDay(sc.first) : fmtDay(sc.first) + " – " + fmtDay(sc.last)) : "";
  return (bits.length > 1 ? bits.slice(0, -1).join(", ") + " and " + bits[bits.length - 1] : bits.join("")) + (when ? " · file dates " + esc(when) : "");
}
function tidyCamOptions(ov, u) {
  return '<option value=""' + (u.cam === "" ? " selected" : "") + ">A new camera (the folder’s name)</option>"
    + ov.cameras.map(c => '<option value="' + esc(c.camera) + '"' + (u.cam === c.camera ? " selected" : "") + ">" + esc(c.name) + "</option>").join("")
    + '<option value="' + NEWCAM + '"' + (u.cam === NEWCAM ? " selected" : "") + ">A new camera named…</option>";
}
function jobBar(j) {
  const pct = j.total ? Math.round(100 * (j.done + j.skipped + j.failed) / j.total) : 0;
  return '<div class="pbar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '"><i style="width:' + pct + '%"></i></div>';
}
function tidyHtml(ov, s, ui) {
  const t = s.tidy, u = ui[s.id] || {};
  if (!t || !s.enabled) return "";
  const j = t.job, box = (cls, inner) => '<div class="fctidy' + (cls ? " " + cls : "") + '" id="fctidy' + s.id + '" aria-live="polite">' + inner + "</div>";
  if (j && j.state === "running") {
    return box("run", "<p><b>Moving photos into “" + esc(j.folder) + "”…</b> " + (j.done + j.skipped + j.failed).toLocaleString() + " of " + itemsWords(j.total - (j.videos || 0), j.videos || 0) + " done.</p>"
      + jobBar(j) + '<p class="note">Each photo is copied, the copy checked, then the original deleted. You can leave this page: it goes on, and picks up where it stopped if the server restarts.</p>'
      + '<div class="row"><button class="btn" type="button" data-tidystop="' + s.id + '">Stop after this photo</button></div>');
  }
  if (j && (j.state === "stopped" || j.state === "failed")) {
    return box("bad", "<p><b>" + (j.state === "stopped" ? "Moving photos into “" + esc(j.folder) + "” is stopped." : "Moving photos into “" + esc(j.folder) + "” stopped.") + "</b> "
      + plural(j.done, "photo") + " moved, " + j.left.toLocaleString() + " still at the top. Nothing was lost: every photo is in one place or the other.</p>"
      + (j.error ? '<p class="err">' + esc(j.error) + "</p>" : "") + jobBar(j)
      + '<div class="row"><button class="btn primary" type="button" data-tidyresume="' + s.id + '">Continue</button></div>');
  }
  if (j && j.state === "done" && !u.seen && !(root.localStorage && localStorage.getItem("chf-tidy-seen-" + j.id))) {
    const left = [];
    if (j.failed) left.push(plural(j.failed, "photo") + " couldn’t be moved and " + (j.failed === 1 ? "is" : "are") + " still at the top:<ul class=\"paths\">" + j.failures.map(x => "<li>" + esc(x.path) + (x.error ? " · " + esc(x.error) : "") + "</li>").join("") + "</ul>");
    if (j.skipped) left.push(plural(j.skipped, "photo") + " " + (j.skipped === 1 ? "was" : "were") + " gone before " + (j.skipped === 1 ? "it" : "they") + " could be moved.");
    return box("ok", "<p><b>Done: " + itemsWords(j.done - (j.videos_done || 0), j.videos_done || 0) + " moved into “" + esc(j.folder) + "”</b>, read as the camera " + esc(camName(ov, j.camera)) + ". Photos the server had read keep their results; nothing is checked again.</p>"
      + "<p>Rename that folder or split it into camera folders whenever you like: Folders & cameras keeps up. Other files and hidden files were left where they were.</p>"
      + left.map(x => '<p class="note">' + x + "</p>").join("")
      + '<div class="row"><button class="btn" type="button" data-tidyseen="' + s.id + '" data-job="' + j.id + '">OK</button></div>');
  }
  const sc = t.scan, total = sc ? (sc.photos || 0) + (sc.videos || 0) : 0;
  if (!u.open && (t.dismissed || !sc || !total)) return t.scanning && !t.dismissed && !sc ? box("", '<p class="note">Looking for loose photos at the top of this storage…</p>') : "";
  if (t.scanning && !sc) return box("", '<p class="note">Looking for loose photos at the top of this storage…</p>');
  if (sc && sc.error) return box("bad", '<p class="err">' + esc(sc.error) + "</p>");
  if (!sc || !total) return box("", '<p class="note">No loose photos at the top of this storage: every photo is in a folder.</p><div class="row"><button class="btn" type="button" data-tidyclose="' + s.id + '">OK</button></div>');
  const what = itemsWords(sc.photos || 0, sc.videos || 0), head = "<p><b>We found " + what + " at the top of this storage that " + (total === 1 ? "isn’t" : "aren’t") + " in a camera folder.</b></p>"
    + '<p class="note">' + foundWords(sc) + (sc.cut ? " · there may be more" : "") + "</p>";
  if (!t.writable) {
    return box("bad", head + '<p class="err">' + esc(t.problem) + "</p>"
      + '<div class="row"><button class="btn primary" type="button" data-tidypick="' + s.id + '">Pick their camera</button><button class="btn" type="button" data-tidyleave="' + s.id + '">Leave them where they are</button></div>');
  }
  const folder = u.folder != null ? u.folder : t.default_folder, cam = u.cam != null ? u.cam : "", dest = u.dest || NEWDEST;
  const there = destFolders(s), into = there.find(f => f.folder === dest);
  return box("", head + "<p>Move them into a folder so you can sort them later?</p>"
    + '<div class="fctform"><label>Move them into<select data-tidydest><option value="' + NEWDEST + '"' + (dest === NEWDEST ? " selected" : "") + ">A new folder…</option>"
    + there.map(f => '<option value="' + esc(f.folder) + '"' + (dest === f.folder ? " selected" : "") + ">" + esc(f.folder) + (f.camera && camName(ov, f.camera) !== f.folder ? " (" + esc(camName(ov, f.camera)) + ")" : "") + "</option>").join("") + "</select></label>"
    + (into ? '<p class="note fctinto">They join the folder <b>' + esc(into.folder) + "</b> and its camera <b>" + esc(camName(ov, into.camera)) + "</b>. A name that’s taken there gets ~2: nothing is overwritten.</p>"
      : '<label>New folder’s name<input type="text" data-tidyfolder maxlength="100" value="' + esc(folder) + '"></label>'
      + '<label>Camera for these photos<select data-tidycam>' + tidyCamOptions(ov, {cam}) + "</select></label>"
      + '<input type="text" data-tidyname maxlength="64" placeholder="New camera’s name" aria-label="New camera’s name" value="' + esc(u.name || "") + '"' + (cam === NEWCAM ? "" : " hidden") + ">") + "</div>"
    + '<p class="note">Photos and trail-cam videos move (videos aren’t checked for animals). Other files and hidden files stay where they are. Each one is copied, the copy checked, then the original deleted. This writes to your storage: keep your own backup.</p>'
    + '<div class="row"><button class="btn primary" type="button" data-tidygo="' + s.id + '">Move ' + what + "…</button>"
    + '<button class="btn" type="button" data-tidyleave="' + s.id + '">Leave them where they are</button></div>');
}
const NEWDEST = "+newfolder";
// "214 photos and 12 videos"
function itemsWords(p, v) {
  return v ? (p ? plural(p, "photo") + " and " : "") + plural(v, "video") : plural(p, "photo");
}
// the camera folders there now, that the loose photos could join (read ones only, never the top)
function destFolders(s) {
  return (s.folders || []).filter(f => !f.top && f.read && f.in_storage !== false && !f.waiting);
}
// the last yes: what will happen, in plain words (the write warning, when it isn't accepted yet, comes with it)
function confirmMove(lead) {
  return new Promise(resolve => {
    const d = document.createElement("dialog"); d.className = "confirm fctconfirm"; d.setAttribute("aria-labelledby", "fctch");
    d.innerHTML = '<h3 id="fctch">Move these photos?</h3><p>' + lead + "</p>"
      + '<p class="note"><b>This changes files in your storage.</b> It’s your storage and your responsibility: keep your own backup of it. If the move stops partway, nothing is lost.</p>'
      + '<div class="row"><button class="btn" type="button" value="">Cancel</button><button class="btn primary" type="button" value="go">Move photos</button></div>';
    let ok = false;
    d.querySelectorAll("button").forEach(b => b.onclick = () => { ok = b.value === "go"; d.close(); });
    d.addEventListener("close", () => { d.remove(); resolve(ok); });
    document.body.appendChild(d); d.showModal(); d.querySelector('button[value=""]').focus();
  });
}

function render(el, opts) {
  opts = opts || {};
  const TOAST = window.chfToast, api = (path, o) => TOAST.send(path, o);
  let ov = null, start = {}, now = {}, saving = false, timer = null;
  const ui = {};                  // per storage: the offer's inputs and whether it was opened by hand
  const draw = () => {
    const many = new Set(ov.cameras.map(c => c.property)).size > 1;
    let h = '<p class="note">The server reads every storage below at the same time. Check the folders that hold trail-camera photos and pick the camera each one is from. '
      + "Each folder shows where it is (like <b>" + esc(ov.storages[0] ? ov.storages[0].short : "NAS") + " › creek</b>), so look-alike names on two storages aren’t mixed up. "
      + "A folder you don’t change is read as the camera named like it. Your storage itself is never changed.</p>";
    if (ov.default_note) h += '<div class="banner" id="fcnote"><p>' + esc(ov.default_note.message) + '</p><div class="row"><button class="btn" type="button" id="fcnoteok">OK</button></div></div>';
    if (ov.imports_waiting) h += '<div class="banner bad" id="fcwait"><p>' + esc(ov.imports_waiting.problem || (ov.imports_waiting.waiting + " imported photos wait on this server.")) + "</p></div>";
    h += fingerprintHtml(ov.fingerprints);
    h += ov.storages.map(s => storeHtml(ov, s, now, many, ui)).join("");
    h += '<div class="fcfx" id="fcfx" aria-live="polite"></div>'
      + '<div class="fcacts"><button class="btn" type="button" id="fcadd">Add a storage</button><span class="sp"></span><button class="btn primary" type="button" id="fcsave" aria-describedby="fcfx">Save changes</button></div>';
    el.innerHTML = h;
    bind();
    fx();
    watch();
  };
  // a move running: its progress every 2 seconds, then the whole card again when it's done
  const watch = () => {
    clearTimeout(timer);
    const run = ov.storages.find(s => s.tidy && s.tidy.job && s.tidy.job.state === "running");
    if (!run || !el.isConnected) return;
    timer = setTimeout(async () => {
      let o = null;
      try { o = await api("web/api/admin/storages/" + run.id + "/tidy"); } catch (e) { watch(); return; }
      if (!o.job || o.job.state !== "running") { load(true); return; }
      run.tidy.job = o.job;
      const box = el.querySelector("#fctidy" + run.id);
      if (box) box.outerHTML = tidyHtml(ov, run, ui);
      bindTidy();
      watch();
    }, 2000);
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
    save.title = n ? "" : "Nothing to save yet: change a checkbox or a camera first";
  };
  const load = async (fresh) => {
    try { ov = await api("web/api/admin/folders" + (fresh ? "?fresh=1" : "")); }
    catch (err) { TOAST.loadFailed(el, err, () => load(fresh)); return; }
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
      if (!picks.length) { TOAST.err("Nothing to save yet: change a checkbox or a camera first.", btn); return; }
      saving = true; btn.textContent = "Saving…"; btn.setAttribute("aria-busy", "true");
      let r = null;
      try { r = await api("web/api/admin/folders", {method: "POST", body: {folders: picks}, btn, timeout: 300e3,
        ok: r => "Saved" + (r.moved ? ": " + plural(r.moved, "photo") + " moved, nothing checked again" : "")}); }
      catch (err) { /* the toast said why; the picks stay, to save again */ }
      finally { saving = false; btn.removeAttribute("aria-busy"); }
      if (r) took(r); else fx();
    };
    el.querySelector("#fcadd").onclick = () => { if (opts.onAdd) opts.onAdd(); };
    bindTidy();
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
  function bindTidy() {
    const st = sid => ov.storages.find(x => x.id === +sid), u = sid => (ui[sid] = ui[sid] || {});
    el.querySelectorAll(".fctidy").forEach(box => {
      const sid = +box.id.replace("fctidy", ""), f = box.querySelector("[data-tidyfolder]"), c = box.querySelector("[data-tidycam]"), n = box.querySelector("[data-tidyname]");
      if (f) f.oninput = () => { u(sid).folder = f.value; };
      const dd = box.querySelector("[data-tidydest]");
      if (dd) dd.onchange = () => { u(sid).dest = dd.value; draw(); const again = el.querySelector("#fctidy" + sid + " [data-tidydest]"); if (again) again.focus(); };
      if (c) c.onchange = () => { u(sid).cam = c.value; n.hidden = c.value !== NEWCAM; if (!n.hidden) n.focus(); };
      if (n) n.oninput = () => { u(sid).name = n.value; };
    });
    el.querySelectorAll("[data-tidyopen]").forEach(b => b.onclick = () => { u(b.dataset.tidyopen).open = true; draw(); el.querySelector("#fctidy" + b.dataset.tidyopen).scrollIntoView({block: "nearest"}); });
    el.querySelectorAll("[data-tidyclose]").forEach(b => b.onclick = () => { u(b.dataset.tidyclose).open = false; draw(); });
    el.querySelectorAll("[data-tidyscan]").forEach(b => b.onclick = async () => {
      const sid = b.dataset.tidyscan;
      let o = null;
      try { o = await api("web/api/admin/storages/" + sid + "/tidy/scan", {method: "POST", body: {}, btn: b, timeout: 300e3, ok: null}); } catch (e) { return; }
      Object.assign(st(sid).tidy, {scan: o.scan, scanning: false, writable: o.writable, problem: o.problem, warning: o.warning, job: o.job && o.job.state !== "done" ? o.job : null});
      u(sid).open = true; draw();
    });
    el.querySelectorAll("[data-tidyleave]").forEach(b => b.onclick = async () => {
      const sid = b.dataset.tidyleave;
      try { took(await api("web/api/admin/storages/" + sid + "/tidy/dismiss", {method: "POST", body: {}, btn: b, ok: "Left where they are. Pick their camera in the top folder’s row when you like."})); } catch (e) { return; }
      u(sid).open = false;
    });
    el.querySelectorAll("[data-tidypick]").forEach(b => b.onclick = () => {
      const sel = el.querySelector('.fcstore[data-sid="' + b.dataset.tidypick + '"] .fcrow[data-waiting] select');
      if (sel) { sel.scrollIntoView({block: "center"}); sel.focus(); }
    });
    el.querySelectorAll("[data-tidyseen]").forEach(b => b.onclick = () => {
      try { localStorage.setItem("chf-tidy-seen-" + b.dataset.job, "1"); } catch (e) { /* private mode */ }
      u(b.dataset.tidyseen).seen = true; draw();
    });
    el.querySelectorAll("[data-tidystop]").forEach(b => b.onclick = async () => {
      try { took(await api("web/api/admin/storages/" + b.dataset.tidystop + "/tidy/stop", {method: "POST", body: {}, btn: b, timeout: 180e3, ok: "Stopped. Every photo is in one place or the other."})); } catch (e) { /* said */ }
    });
    el.querySelectorAll("[data-tidyresume]").forEach(b => b.onclick = async () => {
      const sid = b.dataset.tidyresume, s = st(sid);
      let warning = null;
      if (s.tidy.warning) {
        if (!await root.chfUpload.confirmWrite(s.tidy.warning, {go: "Continue moving"})) return;
        warning = {accept: true, version: s.tidy.warning.version};
      }
      try { await api("web/api/admin/storages/" + sid + "/tidy/resume", {method: "POST", body: {warning}, btn: b, ok: "Moving the photos again"}); } catch (e) { return; }
      load(true);
    });
    el.querySelectorAll("[data-tidygo]").forEach(b => b.onclick = async () => {
      const sid = b.dataset.tidygo, s = st(sid), v = u(sid), sc = s.tidy.scan;
      const into = destFolders(s).find(f => f.folder === (v.dest || NEWDEST));
      const folder = into ? into.folder : (v.folder != null ? v.folder : s.tidy.default_folder).trim(), cam = v.cam || "", name = (v.name || "").trim();
      if (!folder) { TOAST.err("Give the new folder a name first.", b); return; }
      if (!into && cam === NEWCAM && !name) { TOAST.err("Type the new camera’s name first.", b); return; }
      const camWords = into ? "its camera " + esc(camName(ov, into.camera)) : cam === NEWCAM ? "a new camera “" + esc(name) + "”" : cam ? "the camera " + esc(camName(ov, cam)) : "a new camera “" + esc(folder) + "”";
      const lead = "Move <b>" + itemsWords(sc.photos || 0, sc.videos || 0) + "</b> from the top of <b>" + esc(s.short) + "</b> into " + (into ? "the folder" : "a new folder") + " <b>“" + esc(folder) + "”</b>, read as " + camWords
        + ". Each one is copied, the copy checked, then the original deleted" + (into ? "; a name that’s taken there gets ~2, nothing is overwritten" : "") + ". Other files and hidden files stay where they are.";
      let warning = null;
      if (s.tidy.warning) {
        if (!await root.chfUpload.confirmWrite(s.tidy.warning, {lead, go: "Move photos"})) return;
        warning = {accept: true, version: s.tidy.warning.version};
      } else if (!await confirmMove(lead)) return;
      const body = into ? {folder, existing: true, warning} : {folder, camera: cam && cam !== NEWCAM ? cam : null, new_name: cam === NEWCAM ? name : null, warning};
      let r = null;
      try { r = await api("web/api/admin/storages/" + sid + "/tidy/start", {method: "POST", body, btn: b, timeout: 300e3, toast: false, ok: null}); }
      catch (e) {
        if (e.body && e.body.needs_ack && e.body.warning) { s.tidy.warning = e.body.warning; b.click(); return; }
        TOAST.err(e.message, b); return;
      }
      TOAST.ok("Moving " + itemsWords(sc.photos || 0, sc.videos || 0) + " into “" + folder + "”", b);
      ui[sid] = {};
      took(r);
    });
  }
  load(false);
  // after an upload: show the new camera folder, unless a change here isn't saved yet (that would be lost)
  const refresh = () => { if (JSON.stringify(now) === JSON.stringify(start)) load(true); };
  return {reload: load, refresh};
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

root.chfFolders = {render, initial, changes, effects, effectsHtml, saveLabel, fingerprintHtml, tidyHtml, foundWords, itemsWords, NEWCAM, NOCAM};
})(typeof window !== "undefined" ? window : globalThis);
