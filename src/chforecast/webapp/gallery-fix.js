// "Wrong animal?" on the open photo of the Gallery (gallery-view.js), for the owner: what the server takes the photo for,
// and the Season log's own picker (fixanimal.js) beside it or under it, with its own Close. Everything it does is that
// picker's and the page's (gallery.js's ctx.fix); here is only where it goes. A share key has none of it, and the server
// refuses it one. Plain JS, no dependencies.
"use strict";
(function (root) {
const NOTHING = "No animal found";
// what the photo counts as, from the server's answer: words(photo) is the Season log's own wording
function says(info, words) { return info.animals.length ? words({labels: info.animals}) : info.said ? "Checked by you: " + info.said.toLowerCase() : NOTHING; }
// what a fix is about: this photo unless the whole visit is picked; several animals in it: which one
function aims(id, info, cid) {
  const kinds = info.animals.map(a => a.label), v = info.visit, from = kinds.length === 1 ? kinds[0] : v ? v.group : undefined;
  const target = cid ? {correction_id: cid} : {photo_id: id, from};
  const o = {target, from: kinds.length === 1 ? kinds[0] : null, most: Math.max(1, ...info.animals.map(a => a.count)),
    kinds: !cid && kinds.length > 1 ? info.animals.map(a => ({label: a.label, name: a.name})) : null};
  return v && !cid ? Object.assign(o, {photo: target, only: true, whole: {target: {card: {group: v.group, start: v.start, end: v.end, cameras: v.cameras}}}}) : o;
}
const pure = {says, aims, NOTHING};
if (!root.document) { root.chfGalleryFix = pure; return; }

const $ = id => document.getElementById(id);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
let view = null, tools = null;                            // the viewer's {root, layout, open()}; the page's tools, null for a share key
let p = null, info = null, on = false, back = false;      // the open photo, what it counts as; the panel is open, and Back closed it
const known = new Map(), saving = new Set(), cids = new Map();  // photo id -> its answer; being saved; the last fix of only that photo

function bind(v, t) { view = v; tools = t; known.clear(); saving.clear(); cids.clear(); p = info = null; $("gvwhat").hidden = !t; if (t) $("gvwrong").onclick = press; }
async function ask(id) {
  if (known.has(id)) return known.get(id);
  const r = await tools.api("api/v1/gallery/" + id + "/animals");
  const x = Object.assign({}, r, {animals: r.animals.map(a => ({label: a.label, name: a.name, count: a.count, conf: a.confidence, checked: tools.checked(a.id_source)}))});
  known.set(id, x); return x;
}
// another photo is open (null: not known yet): its words come from the server; without an answer there's no button
function show(q) {
  if (!tools || (q && q.id) === (p && p.id)) return;
  close(); $("gvnote").innerHTML = "";
  p = q; info = null; draw(); if (q) look();
}
async function look() {
  const mine = p;
  let x = null; try { x = await ask(mine.id); } catch (e) { /* no words and no button: the photo is still there to see */ }
  if (p === mine && !saving.has(mine.id)) { info = x; draw(); }
}
function draw() {
  const w = $("gvwhat"), b = $("gvwrong"), busy = !!p && saving.has(p.id), text = info && (p.ts || info.animals.length) ? says(info, tools.words) : "";
  w.querySelector("span").innerHTML = (busy ? '<i class="spinner" aria-hidden="true"></i> ' : "") + esc(text);
  w.classList.toggle("on", !!info && (!!text || info.fixable)); b.hidden = !info || !info.fixable; b.disabled = busy;
  b.textContent = info && !info.animals.length && !info.said ? "Is there an animal?" : "Wrong animal?";
  b.setAttribute("aria-expanded", String(on));
}
// ---- the panel: the picker, or after "Not an animal" the other photos of the same thing (same.js)
function opened() { on = true; view.root.classList.add("fixing"); history.pushState({chfGallery: "fix"}, ""); draw(); view.layout(); }
function closed() {
  $("gvfix").innerHTML = ""; if (!on) return;
  on = false; view.root.classList.remove("fixing"); draw(); view.layout();
  if (!back) { root.chfGallery.skipBack(); history.back(); }
  if (view.open() && !$("gvwrong").hidden) $("gvwrong").focus({preventScroll: true});
}
function close(fromBack) { if (!on) return; back = !!fromBack; if (root.chfFix.isOpen()) root.chfFix.close(); else root.chfSame.close(); closed(); back = false; }
async function press() {
  if (on) { close(); return; }
  if (!info || !info.fixable || saving.has(p.id)) return;
  const q = p, was = info, here = () => view.open() && p === q;
  $("gvnote").innerHTML = "";
  root.chfSame.cancel();
  const o = Object.assign(aims(q.id, was, cids.get(q.id)), {was: says(was, tools.words), what: "This photo", key: null, btn: $("gvwrong"), msg: "gvnote", here, onClose: closed,
    onPick: (label, name, count) => {
      const labels = tools.fixedLabels(was.animals, o.kind || null, label, count); labels.forEach(a => { if (a.label === label) a.name = name; });
      const now = Object.assign({}, was, {animals: labels, said: labels.length ? null : name});
      known.set(q.id, now); saving.add(q.id); if (here()) { info = now; draw(); }
      return () => { saving.delete(q.id); known.set(q.id, was); if (here()) { info = was; draw(); } };
    },
    onSaved: r => {
      const one = !o.whole || o.only;
      saving.delete(q.id); cids.delete(q.id); if (one && !o.kind && r && r.correction_id) cids.set(q.id, r.correction_id);
      changed(); if (here()) { draw(); offer(r, here); }
    }});
  await root.chfFix.inside($("gvfix"), o);
  if (here() && root.chfFix.isOpen()) { opened(); $("gvfix").scrollTop = 0; }
}
// saved: the other photos of the visit may count as something else too, so every answer is asked for again
function changed() { known.clear(); if (p) look(); tools.saved(); }
async function offer(r, here) {
  await root.chfSame.offer(r, $("gvfix"), {inside: true, here, onClose: closed, onCleared: changed});
  if (here() && root.chfSame.isOpen() && !on) opened();
}
root.chfGalleryFix = Object.assign(pure, {bind, show, close, isOpen: () => on,
  drop() { const was = on; back = true; if (was) { if (root.chfFix.isOpen()) root.chfFix.close(); else root.chfSame.close(); closed(); } back = false; if (root.chfSame && !was) root.chfSame.cancel(); p = info = null; return was; }});
})(typeof window === "undefined" ? globalThis : window);
