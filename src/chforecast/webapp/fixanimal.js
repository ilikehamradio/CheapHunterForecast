// "Wrong animal?" (corrections.py): the owner fixes what a Season log day card, a gallery card or the photo viewer
// shows. The picker opens in the page, right under the card it's for (or under the photo in the viewer), never as
// a pop-up over the page: big buttons, an optional "How many at once?", and ✕ Close. Saving says plainly that the
// server learns from it, with Undo. Admin only (the shared view has no buttons; the server refuses share keys).
// The same picker as the CheapHunter app's (FixAnimalSheet.vue): same words, same order (the server's choices).
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const send = (path, opts) => window.chfToast.send(path, opts);
let CHOICES = null;          // the server's picker, fetched once
let open = null;             // {el, opts}: the one picker open now
let last = null;             // the last correction saved, for Undo after the page is drawn again

async function choices() {
  if (!CHOICES) CHOICES = (await send("api/v1/corrections/choices")).choices;
  return CHOICES;
}

// opts: {target, from (the group it shows now), was ("Probably raccoon · 1:28 AM"), most (how many at once),
// key (to find the card again after a redraw), onSaved(result), onUndone(result), onClose()}
function html(list, o) {
  const btn = c => '<button type="button" class="btn fixpick' + (c.group === "deer" ? " deer" : "") + '" data-label="' + esc(c.label) + '"'
    + (c.label === o.from ? ' disabled aria-disabled="true" title="What it shows now"' : "") + ">" + esc(c.name)
    + (c.label === o.from ? ' <small>(now)</small>' : "") + "</button>";
  const many = o.most && o.most > 1;
  // a card with more than one kind ("Buck + Doe": one deer visit): which one is wrong, or the whole visit
  const which = o.kinds && o.kinds.length > 1 ? '<div class="fixwhich" role="group" aria-label="Which one is wrong?"><span class="lbl">Which one is wrong?</span>'
    + o.kinds.map(k => '<button type="button" class="chip" data-kind="' + esc(k.label) + '" aria-pressed="' + (o.kind === k.label) + '">' + esc(k.name) + "</button>").join("")
    + '<button type="button" class="chip" data-kind="" aria-pressed="' + !o.kind + '">The whole visit</button></div>' : "";
  return '<div class="fixhead"><h4 id="fixh">What is it really?</h4>'
    + '<button type="button" class="btn fixx" aria-label="Close, keep it as it is">✕ Close</button></div>'
    + (o.was ? '<p class="note fixwas">It says: ' + esc(o.was) + "</p>" : "") + which
    + '<div class="fixgrid" role="group" aria-labelledby="fixh">' + list.map(btn).join("") + "</div>"
    + '<div class="fixcount"><label>How many at once? <select class="fixn" aria-label="How many at once">'
    + [...Array(Math.max(6, o.most || 1))].map((_, i) => '<option value="' + (i + 1) + '"' + (i + 1 === (o.most || 1) ? " selected" : "") + ">" + (i + 1) + "</option>").join("")
    + "</select></label>" + (many ? ' <span class="note">It counted ' + o.most + ". Change it if that was wrong.</span>" : "") + "</div>"
    + '<p class="note">Pick what it really is. ' + esc(o.kind ? "The " + (o.kinds.find(k => k.label === o.kind) || {name: o.kind}).name.toLowerCase() + " in this visit" : o.what || "This photo") + " will count as that right away, and the "
    + "server learns from it: photos that look like it get checked again. You can undo it.</p>";
}
function doneHtml(r) {
  return '<div class="fixhead"><h4>' + (r.undone ? "Undone" : "Fixed") + '</h4><button type="button" class="btn fixx" aria-label="Close">✕ Close</button></div>'
    + '<p class="fixmsg" role="status">' + esc(r.message) + "</p>"
    + (r.undone ? "" : '<div class="row"><button type="button" class="btn fixundo">Undo</button></div>');
}
function close() {
  if (!open) return;
  const o = open; open = null;
  if (o.el.isConnected) o.el.remove();
  if (o.card && o.card.isConnected) { o.card.classList.remove("fixing"); const b = o.card.querySelector(".fixbtn"); if (b) { b.setAttribute("aria-expanded", "false"); b.focus(); } }
  if (o.opts.onClose) o.opts.onClose();
}
function bind(el, o) {
  el.querySelector(".fixx").onclick = () => { last = null; close(); };
  el.querySelectorAll(".fixwhich [data-kind]").forEach(b => b.onclick = () => {
    const k = b.dataset.kind || null;
    if (!o.whole) o.whole = {group: o.target.card ? o.target.card.group : null, from: o.from, most: o.most, was: o.was};
    o.kind = k; o.from = k || o.whole.from; o.most = k ? null : o.whole.most;
    if (o.target.card) o.target.card.group = k || o.whole.group;
    else o.target.from = k || o.whole.from || undefined;
    el.innerHTML = html(CHOICES, o); bind(el, o);
    const again = el.querySelector('.fixwhich [data-kind="' + (k || "") + '"]'); if (again) again.focus();
  });
  el.querySelectorAll(".fixpick:not([disabled])").forEach(b => b.onclick = () => save(el, o, b.dataset.label, b));
}
async function save(el, o, label, b) {
  const n = el.querySelector(".fixn"), count = n && +n.value !== (o.most || 1) ? +n.value : undefined;
  let r;
  try { r = await send("api/v1/corrections", {method: "POST", body: {target: o.target, label, count}, btn: b, ok: null}); }
  catch (e) { return; }
  last = {key: o.key, r, opts: o};
  showDone(el, o, r);
  if (o.onSaved) o.onSaved(r);
}
function showDone(el, o, r) {
  el.innerHTML = doneHtml(r); el.classList.add("done");
  el.querySelector(".fixx").onclick = () => { last = null; close(); };
  const u = el.querySelector(".fixundo");
  if (u) u.onclick = async () => {
    let x;
    try { x = await send("api/v1/corrections/" + r.correction_id, {method: "DELETE", btn: u, ok: null}); } catch (e) { return; }
    last = {key: o.key, r: x, opts: o};
    showDone(el, o, x);
    if (o.onUndone) o.onUndone(x);
  };
  const m = el.querySelector(".fixmsg"); if (m) { m.setAttribute("tabindex", "-1"); if (el.contains(document.activeElement) || !document.activeElement || document.activeElement === document.body) m.focus({preventScroll: true}); }
}
// the picker for a card: right after it in its gallery (a whole row), the card outlined
async function forCard(card, o) {
  if (open && open.card === card) { close(); return; }
  close();
  let list;
  try { list = await choices(); } catch (e) { return; }
  const el = document.createElement("div");
  el.className = "fixpanel"; el.setAttribute("role", "region"); el.setAttribute("aria-label", "Fix a wrong animal");
  el.innerHTML = html(list, o);
  card.after(el); card.classList.add("fixing");
  const b = card.querySelector(".fixbtn"); if (b) b.setAttribute("aria-expanded", "true");
  open = {el, card, opts: o}; bind(el, o);
  el.scrollIntoView({block: "nearest"}); el.querySelector(".fixpick:not([disabled])").focus({preventScroll: true});
}
// the picker inside the photo viewer, under the photo (the viewer's own message area)
async function inside(host, o) {
  close();
  let list;
  try { list = await choices(); } catch (e) { return; }
  const el = document.createElement("div");
  el.className = "fixpanel inviewer"; el.setAttribute("role", "region"); el.setAttribute("aria-label", "Fix a wrong animal");
  el.innerHTML = html(list, o); host.innerHTML = ""; host.appendChild(el); host.hidden = false;
  open = {el, card: null, opts: o}; bind(el, o);
  el.scrollIntoView({block: "nearest"}); el.querySelector(".fixpick:not([disabled])").focus({preventScroll: true});
}
// after the page is drawn again (the counts changed): the "Saved, Undo" note comes back on the card it was for
// (found by key), or at the top of root when that card isn't shown any more (it's another animal now)
function restore(root) {
  if (!last || !root || !last.key || last.opts.root !== root.id) return;
  if (open && open.el.isConnected) return;
  const card = root.querySelector('[data-fixkey="' + CSS.escape(last.key || "") + '"]');
  const el = document.createElement("div");
  el.className = "fixpanel"; el.setAttribute("role", "region"); el.setAttribute("aria-label", "Fix a wrong animal");
  if (card) { card.after(el); card.classList.add("fixing"); }
  else { const g = root.querySelector(".gallery"); if (!g) return; g.before(el); }
  open = {el, card, opts: last.opts};
  showDone(el, last.opts, last.r);
}
const isOpen = () => !!open;
window.chfFix = {forCard, inside, close, restore, isOpen, forget: () => { last = null; }};
})();
