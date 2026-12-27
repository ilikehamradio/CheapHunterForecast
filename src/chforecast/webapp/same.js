// Things that aren't animals (statics.py): after the owner says "Not an animal", the server remembers that stump or salt
// block on that camera. offer(): the older photos that may show the same thing, right under the card just fixed (never
// over the page), for the owner to look at before any is cleared. Only photos that are on the screen can be cleared:
// the ones as good as certain start out picked, the others only when tapped. settings(): what's remembered, by camera,
// each with Remove. Admin only (the shared view has none of it; the server refuses share keys).
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const send = (path, opts) => window.chfToast.send(path, opts);
const FIRST = 6;                                    // photos shown before "Show all"
const photos = n => n + (n === 1 ? " photo" : " photos");
const when = (ts, time) => { const d = new Date(ts + "Z"); return Number.isNaN(+d) ? "" : d.toLocaleDateString("en-US", {month: "short", day: "numeric", timeZone: "UTC"})
  + (time ? ", " + d.toLocaleTimeString("en-US", {hour: "numeric", minute: "2-digit", timeZone: "UTC"}) : ""); };
const crop = det => "web/api/teach/crop/" + det + "?view=small";

function tile(x, on, canOpen) {
  return '<div class="sametile"><button type="button" class="samepick" data-det="' + x.det_id + '" aria-pressed="' + !!on + '" aria-label="' + esc(when(x.ts, true)) + '">'
    + '<img src="' + crop(x.det_id) + '" alt="" loading="lazy"><span class="sametick" aria-hidden="true">✓</span></button>'
    + '<div class="samecap"><span>' + esc(when(x.ts, true)) + "</span>" + (canOpen ? '<button type="button" class="btn sameopen" data-pid="' + x.photo_id + '">Whole photo</button>' : "") + "</div></div>";
}
// st: {list, total, all (every one shown), picked (Set of det ids)}
function html(st, canOpen) {
  const shown = st.all ? st.list : st.list.slice(0, FIRST), sure = shown.filter(x => x.sure), maybe = shown.filter(x => !x.sure);
  const grid = xs => '<div class="samegrid">' + xs.map(x => tile(x, st.picked.has(x.det_id), canOpen)).join("") + "</div>";
  const n = st.picked.size;
  return '<div class="samehead"><h4>' + (st.total === 1 ? "1 more photo may show" : st.total + " more photos may show") + " the same thing. Clear "
    + (st.total === 1 ? "it" : "them") + ' too?</h4><button type="button" class="btn samex">✕ No</button></div>'
    + '<p class="note">These show just that spot. Pick only the ones with <b>no animal</b> there. Other animals in the photo still count.</p>'
    + (sure.length ? grid(sure) : "")
    + (maybe.length ? '<p class="samemaybe">' + (sure.length ? "Not sure about these. " : "") + "Tap the ones with no animal:</p>" + grid(maybe) : "")
    + '<div class="sameacts">' + (shown.length < st.list.length ? '<button type="button" class="btn sameall">Show all ' + st.list.length + "</button>" : "<span></span>")
    + '<button type="button" class="btn primary samego"' + (n ? "" : " disabled") + ">" + (n ? "Clear " + photos(n) : "Pick photos to clear") + "</button></div>";
}
let open = null;
function close() { if (!open) return; const o = open; open = null; if (o.el.isConnected) o.el.remove(); if (o.onClose) o.onClose(); }

// the panel in el for an offer's answer; opts: {openPhoto(list, i), onClose, onCleared}
function panel(el, r, opts) {
  close();
  const st = {list: r.photos, total: r.total, all: r.photos.length <= FIRST, picked: new Set()};
  const pickShown = xs => xs.forEach(x => { if (x.sure) st.picked.add(x.det_id); });
  pickShown(st.list.slice(0, FIRST));
  open = {el, onClose: opts.onClose};
  const draw = focus => {
    el.innerHTML = html(st, !!opts.openPhoto);
    el.querySelector(".samex").onclick = close;
    el.querySelectorAll(".samepick").forEach(b => b.onclick = () => {
      const d = +b.dataset.det, on = !st.picked.has(d);
      if (on) st.picked.add(d); else st.picked.delete(d);
      b.setAttribute("aria-pressed", String(on));
      const go = el.querySelector(".samego"), n = st.picked.size;
      go.disabled = !n; go.textContent = n ? "Clear " + photos(n) : "Pick photos to clear";
    });
    // a picture that can't be loaded can't be judged: it can't be picked
    el.querySelectorAll(".samepick img").forEach(im => im.onerror = () => {
      const b = im.closest(".samepick"); b.disabled = true; st.picked.delete(+b.dataset.det); b.setAttribute("aria-pressed", "false"); b.classList.add("bad");
      const go = el.querySelector(".samego"), n = st.picked.size; go.disabled = !n; go.textContent = n ? "Clear " + photos(n) : "Pick photos to clear";
    });
    el.querySelectorAll(".sameopen").forEach(b => b.onclick = () => {
      const list = st.list.map(x => ({pid: x.photo_id, cap: when(x.ts, true), t: x.ts, g: null}));
      opts.openPhoto(list, st.list.findIndex(x => x.photo_id === +b.dataset.pid));
    });
    const all = el.querySelector(".sameall");
    if (all) all.onclick = () => { st.all = true; pickShown(st.list.slice(FIRST)); draw(".samego"); };
    el.querySelector(".samego").onclick = () => go(st, opts);
    if (focus) { const f = el.querySelector(focus); if (f) f.focus({preventScroll: true}); }
  };
  draw();
}
async function go(st, opts) {
  const by = {};
  st.list.forEach(x => { if (st.picked.has(x.det_id)) (by[x.object_id] = by[x.object_id] || []).push(x.det_id); });
  close();                                          // the task is done: it goes at once, the server finishes behind it
  const batches = []; let n = 0;
  try {
    for (const id of Object.keys(by)) {
      const r = await send("api/v1/objects/" + id + "/clear", {method: "POST", body: {det_ids: by[id]}, ok: null, plain: m => "Couldn’t clear the photos: " + m});
      batches.push(r.batch); n += r.photos;
    }
  } catch (e) { /* the toast said why; what was cleared before it can still be undone */ }
  if (!batches.length) return;
  const t = window.chfToast.ok(photos(n) + " cleared. " + (n === 1 ? "It doesn’t" : "They don’t") + " count as an animal any more.");
  if (t && !t.querySelector(".toastundo")) {
    const u = document.createElement("button");
    u.type = "button"; u.className = "linkbtn toastundo"; u.textContent = "Undo";
    u.onclick = async () => {
      u.disabled = true;
      try {
        for (const b of batches) await send("api/v1/objects/cleared/" + b, {method: "DELETE", ok: null, plain: m => "Couldn’t undo: " + m});
        t.remove(); window.chfToast.ok(photos(n) + " count again.");
        if (opts.onCleared) opts.onCleared();
      } catch (e) { u.disabled = false; }
    };
    t.insertBefore(u, t.querySelector(".toastx"));
  }
  if (opts.onCleared) opts.onCleared();
}
// The fix is saved at once and the server looks for more photos behind it: ask for them (same_id) every second, for 20
// at most. Quiet: no spinner, no message when there are none, it takes too long or the server can't say.
const EVERY = 1000, TRIES = 20;
let asked = 0;                                      // the newest fix's: the wait for the one before ends
const cancel = () => { asked++; };
async function found(id, still) {
  const mine = ++asked, end = Date.now() + EVERY * TRIES;
  while (Date.now() < end) {
    await new Promise(done => setTimeout(done, EVERY));
    if (mine !== asked || !still()) return null;
    let r;
    try { r = await send("api/v1/objects/offers/" + id, {toast: false, timeout: 5000}); } catch (e) { return null; }
    if (mine !== asked || !still()) return null;
    if (r.state !== "working") return r.state === "ready" ? r.same : null;
  }
  return null;
}
// after a fix to "Not an animal" (the answer of POST api/v1/corrections): the offer under host (a card: after it in its
// gallery; the viewer's message area: in it). Quiet when there's nothing to offer, or the page moved on.
async function offer(saved, host, opts) {
  opts = opts || {};
  cancel();
  if (!saved || !host) return;
  const still = () => host.isConnected && host.getClientRects().length > 0 && (!opts.here || opts.here());
  const r = saved.same || (saved.same_id ? await found(saved.same_id, still) : null);
  if (!r || !r.total || !still()) return;
  if (window.chfFix && window.chfFix.isOpen()) return;                  // the owner is fixing the next one already
  const el = document.createElement("div");
  el.className = "samepanel" + (opts.inside ? " inviewer" : "");
  el.setAttribute("role", "region"); el.setAttribute("aria-label", "More photos of the same thing");
  if (opts.inside) host.appendChild(el); else host.after(el);
  panel(el, r, opts);
}

// ------------------------------------------------------------------------------- Settings
// the whole photo a thing's small picture was cut from, large, the thing outlined (teach.js large)
function whole(b) {
  const src = b.querySelector("img").getAttribute("src");
  window.chfTeach.large(src, src.replace("view=small", "view=photo"), "The whole photo", b, "The whole photo can’t be opened right now. This is just the part around it.");
}
function rowHtml(o, i) {
  const seen = o.since ? (when(o.since) === when(o.last) ? when(o.since) : when(o.since) + " to " + when(o.last)) : "";
  return '<li class="samerow" data-id="' + o.object_id + '">' + (o.det_id ? '<button type="button" class="samepic" title="See the whole photo" aria-label="See the whole photo of thing ' + (i + 1) + '"><img src="' + crop(o.det_id) + '" alt="" loading="lazy"></button>' : '<div class="samepic"></div>')
    + '<div class="sameinfo"><b>Thing ' + (i + 1) + (o.night ? " (at night)" : "") + "</b><small>" + esc(seen) + (o.ended_at ? ". Not looked for in new photos: the camera was moved" : "") + "</small>"
    + (o.more ? '<button type="button" class="linkbtn samemore">' + photos(o.more) + " may show it too. See " + (o.more === 1 ? "it" : "them") + "</button>" : "") + "</div>"
    + '<div class="samenum"><b>' + (o.left_out + o.marked) + "</b><small>" + (o.left_out + o.marked === 1 ? "photo" : "photos") + " left out</small>"
    + '<button type="button" class="btn samerm" aria-label="Remove thing ' + (i + 1) + '">Remove</button></div></li>';
}
function listHtml(cams) {
  if (!cams.length) return '<p class="note">Nothing yet. When the server takes a stump, a salt block or a bucket for an animal, open the photo, tap <b>Wrong animal?</b> and pick <b>Not an animal</b>. The server remembers it here and leaves it out of new photos from that camera.</p>';
  return '<p class="note">Stumps, salt blocks and other things you said are not animals. New photos of them aren’t counted. Remove one and its photos count again.</p>'
    + cams.map(c => '<section class="samecam" data-cam="' + esc(c.camera) + '"><div class="samecamhead"><h4>' + esc(c.name) + "</h4>"
      + (c.objects.some(o => !o.ended_at) ? '<button type="button" class="btn samemoved">I moved this camera</button>' : "") + '</div><ul class="samelist">'
      + c.objects.map(rowHtml).join("") + "</ul></section>").join("");
}
async function settings(el, opts) {
  opts = opts || {};
  if (!el) return;
  let r;
  try { r = await send("api/v1/objects"); } catch (e) { window.chfToast.loadFailed(el, e, () => settings(el, opts)); return; }
  if (!el.isConnected) return;
  el.innerHTML = listHtml(r.cameras);
  const again = () => settings(el, opts);
  el.querySelectorAll(".samerow").forEach(row => {
    const id = row.dataset.id, rm = row.querySelector(".samerm"), more = row.querySelector(".samemore"), pic = row.querySelector("button.samepic");
    if (pic) pic.onclick = () => whole(pic);
    rm.onclick = async () => { try { await send("api/v1/objects/" + id, {method: "DELETE", btn: rm, ok: "Removed. Its photos count again.", plain: m => "Couldn’t remove it: " + m}); } catch (e) { /* the toast says why */ } again(); };
    if (more) more.onclick = async () => {
      let o;
      try { o = await send("api/v1/objects/offer", {method: "POST", body: {object_id: +id}, btn: more, ok: null}); } catch (e) { return; }
      if (!o.total || !row.isConnected) { again(); return; }
      const p = document.createElement("li"); p.className = "samepanel";
      row.after(p); panel(p, o, Object.assign({}, opts, {onCleared: () => setTimeout(again, 1500)}));
      p.scrollIntoView({block: "nearest"});
    };
  });
  el.querySelectorAll(".samemoved").forEach(b => b.onclick = async () => {
    try { await send("api/v1/objects/camera/" + encodeURIComponent(b.closest(".samecam").dataset.cam) + "/moved", {method: "POST", btn: b, ok: "Saved. New photos from this camera start fresh."}); } catch (e) { return; }
    again();
  });
}
window.chfSame = {offer, cancel, settings, close, isOpen: () => !!open, html, listHtml};      // html, listHtml: for the tests
})();
