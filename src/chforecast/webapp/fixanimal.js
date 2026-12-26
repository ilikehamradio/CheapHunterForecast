// "Wrong animal?" (corrections.py): the owner fixes what a Season log day card, a gallery card or the photo viewer
// shows. The picker opens in the page, right under the card it's for (or under the photo in the viewer), never as
// a pop-up over the page: big buttons, an optional "How many at once?", and ✕ Close. A tap on an animal is the
// whole task: the picker closes by itself, the card shows the new animal at once with a small spinner on that card
// only until the server says it's saved, and nothing else on the page is drawn again. If the save fails, the card
// goes back and a toast says so. There's no Undo or Close step after it: "Wrong animal?" again fixes it again.
// Admin only (the shared view has no buttons; the server refuses share keys).
// The same picker as the CheapHunter app's (FixAnimalSheet.vue): same words, same order (the server's choices).
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const send = (path, opts) => window.chfToast.send(path, opts);
let CHOICES = null;          // the server's picker, fetched once
let open = null;             // {el, opts}: the one picker open now

async function choices() {
  if (!CHOICES) CHOICES = (await send("api/v1/corrections/choices")).choices;
  return CHOICES;
}

// opts: {target, from (the group it shows now), was ("Probably raccoon · 1:28 AM"), most (how many at once),
// key (the card's), onPick(label, name, count): show it on the card now, returns what puts the card back;
// onSaved(result), onFailed(error), onClose()}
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
    + "server learns from it: photos that look like it get checked again. Picked the wrong one? Fix it again.</p>";
}
function close() {
  if (!open) return;
  const o = open; open = null;
  if (o.el.isConnected) o.el.remove();
  if (o.card && o.card.isConnected) { o.card.classList.remove("fixing"); const b = o.card.querySelector(".fixbtn"); if (b) { b.setAttribute("aria-expanded", "false"); b.focus(); } }
  if (o.opts.onClose) o.opts.onClose();
}
function bind(el, o) {
  el.querySelector(".fixx").onclick = () => close();
  el.querySelectorAll(".fixwhich [data-kind]").forEach(b => b.onclick = () => {
    const k = b.dataset.kind || null;
    if (!o.whole) o.whole = {group: o.target.card ? o.target.card.group : null, from: o.from, most: o.most, was: o.was};
    o.kind = k; o.from = k || o.whole.from; o.most = k ? null : o.whole.most;
    if (o.target.card) o.target.card.group = k || o.whole.group;
    else o.target.from = k || o.whole.from || undefined;
    el.innerHTML = html(CHOICES, o); bind(el, o);
    const again = el.querySelector('.fixwhich [data-kind="' + CSS.escape(k || "") + '"]'); if (again) again.focus();
  });
  el.querySelectorAll(".fixpick:not([disabled])").forEach(b => b.onclick = () => save(el, o, b.dataset.label));
}
async function save(el, o, label) {
  const n = el.querySelector(".fixn"), count = n && +n.value !== (o.most || 1) ? +n.value : undefined;
  const name = ((CHOICES || []).find(c => c.label === label) || {name: label}).name;
  const target = JSON.parse(JSON.stringify(o.target));           // as picked (Which one is wrong?)
  close();                                                        // the task is done: the picker goes by itself
  const back = o.onPick ? o.onPick(label, name, count) : null;    // the card shows it now, with its spinner
  let r;
  try {
    r = await send("api/v1/corrections", {method: "POST", body: {target, label, count}, ok: null,
      plain: m => "Couldn’t save the fix, so the card shows what it did before: " + m});
  } catch (e) { if (typeof back === "function") back(); if (o.onFailed) o.onFailed(e); return; }
  if (o.onSaved) o.onSaved(r);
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
const isOpen = () => !!open;
window.chfFix = {forCard, inside, close, isOpen};
})();
