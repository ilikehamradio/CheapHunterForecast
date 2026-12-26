// Files that are exact copies of photos already counted (server: copies.py): the list, a clear question, then the
// delete, a few files at a time so the page can say how far it is. Opened from the Cameras table; the owner's only.
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const send = (path, opts) => window.chfToast.send(path, opts);
const AT_ONCE = 5;
const copies = n => n.toLocaleString() + (n === 1 ? " copy" : " copies");
const when = ts => { const d = new Date(ts + "Z"); return Number.isNaN(+d) ? "" : d.toLocaleString("en-US", {month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", timeZone: "UTC"}); };
const list = xs => '<ul class="cpfiles">' + xs.join("") + "</ul>";

function card(x) {
  return '<div class="sametile"><img class="cppic" src="web/api/photos/' + x.kept.id + '/thumb" alt="" loading="lazy"><div class="samecap"><span>'
    + esc(when(x.ts)) + "<br>Delete <b>" + esc(x.name) + "</b><br>Keep <b>" + esc(x.kept.name) + '</b></span><button type="button" class="btn" data-pid="' + x.kept.id + '">Whole photo</button></div></div>';
}
function html(o, name) {
  const n = o.items.length;
  return "<h3 id=\"cpdlgh\">Copies from " + esc(name) + "</h3>" + (o.waiting || []).map(w => '<p class="banner bad">' + esc(w) + "</p>").join("")
    + (n ? '<p class="note">Each file is the same photo as one that stays, byte for byte. It’s compared once more right before it goes.</p><div class="samegrid">' + o.items.map(card).join("") + "</div>" : "")
    + (o.more ? '<p class="note">' + copies(o.more) + " more after these.</p>" : "")
    + o.read_only.map(r => "<p>" + esc(r.message) + "</p>" + list(r.files.map(f => "<li>" + esc(f) + "</li>"))).join("")
    + (o.stays.length ? "<p><b>These stay</b></p>" + list(o.stays.map(s => "<li>" + esc(s.path) + "<br><small class=\"note\">" + esc(s.reason) + "</small></li>")) : "")
    + (o.total ? "" : '<p class="note">No copies here any more.</p>')
    + '<div class="row cpacts"><button type="button" class="btn cpclose">Close</button>' + (n ? '<button type="button" class="btn danger cpgo">Delete ' + copies(n) + "…</button>" : "") + "</div>";
}
const askHtml = n => '<h3 id="cpdlgh">Delete ' + copies(n) + " from your photo storage?</h3><p>The other copy of each photo stays. Deleting is final: there’s no undo. Software can fail, so keep your own backup.</p>"
  + '<div class="row"><button type="button" class="btn cpback">Cancel</button><button type="button" class="btn danger cpyes">Delete ' + copies(n) + "</button></div>";
function doneHtml(gone, skipped, problem) {
  return '<h3 id="cpdlgh">' + (gone ? copies(gone) + " deleted" : "Nothing was deleted") + "</h3>" + (problem ? '<p class="banner bad">' + esc(problem) + "</p>" : "")
    + (skipped.length ? "<p>These stay:</p>" + list(skipped.map(s => "<li>" + esc(s.name) + '<br><small class="note">' + esc(s.reason) + "</small></li>")) : "")
    + '<div class="row"><button type="button" class="btn primary cpclose">Done</button></div>';
}

async function open(cam, name, opts) {
  let o;
  try { o = await send("web/api/admin/copies?camera=" + encodeURIComponent(cam), {btn: opts.btn, timeout: 120e3}); } catch (e) { return; }
  const d = document.createElement("dialog"); d.className = "confirm cpdlg"; d.setAttribute("aria-labelledby", "cpdlgh");
  let busy = false, changed = false;
  d.addEventListener("cancel", e => { if (busy) e.preventDefault(); });
  d.addEventListener("close", () => { d.remove(); if (changed) opts.onDone(); });
  const on = (sel, fn) => { const b = d.querySelector(sel); if (b) b.onclick = fn; };
  function show() {
    d.innerHTML = html(o, name);
    on(".cpclose", () => d.close());
    on(".cpgo", ask);
    d.querySelectorAll("[data-pid]").forEach(b => b.onclick = () => big(b.dataset.pid));
  }
  // the whole photo, here in the dialog (the page's own viewer is behind it), and back to the same place in the list
  function big(pid) {
    const y = d.scrollTop;
    d.innerHTML = '<h3 id="cpdlgh">Whole photo</h3><img class="cpbig" src="web/api/photos/' + pid + '" alt=""><div class="row"><button type="button" class="btn cpback">Back to the list</button></div>';
    on(".cpback", () => { show(); d.scrollTop = y; const b = d.querySelector('[data-pid="' + pid + '"]'); if (b) b.focus({preventScroll: true}); });
    d.querySelector(".cpback").focus({preventScroll: true});
  }
  function ask() {
    d.innerHTML = askHtml(o.items.length);
    on(".cpback", show); on(".cpyes", go);
    d.querySelector(".cpback").focus();
  }
  async function go() {
    let warning = null, gone = 0, problem = null;
    const ids = o.items.map(x => x.id), skipped = [];
    if (o.warning) {
      if (!await window.chfUpload.confirmWrite(o.warning, {go: "Delete " + copies(ids.length), danger: true})) { show(); return; }
      warning = {accept: true, version: o.warning.version};
    }
    busy = changed = true;
    for (let i = 0; i < ids.length && !problem; i += AT_ONCE) {
      d.innerHTML = '<h3 id="cpdlgh">Deleting ' + copies(ids.length) + '</h3><p class="spin" aria-live="polite">' + i + " of " + ids.length + " checked…</p>";
      try {
        const r = await send("web/api/admin/copies/delete", {method: "POST", body: {ids: ids.slice(i, i + AT_ONCE), warning}, timeout: 900e3, ok: null, toast: false});
        gone += r.deleted.length; skipped.push(...r.skipped); problem = r.problem;
      } catch (e) { problem = e.message; }
    }
    busy = false;
    d.innerHTML = doneHtml(gone, skipped, problem);
    on(".cpclose", () => d.close());
  }
  show();
  document.body.appendChild(d); d.showModal();
}
window.chfCopies = {open, html, askHtml, doneHtml};      // the html ones: for the tests
})();
