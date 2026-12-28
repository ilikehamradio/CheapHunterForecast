// "Wrong animal?" (corrections.py): the owner fixes what a Season log day card, a gallery card or the photo viewer
// shows. The picker opens in the page, right under the card it's for (or under the photo in the viewer), never as
// a pop-up over the page: big buttons, an optional "How many at once?", and ✕ Close. It first asks the server what a
// fix would change (look), so it says plainly whether that's one photo or the whole visit, and a button is off
// ("now") only when everything it would change already counts as that. A tap on an animal is the whole task: the
// picker closes by itself, the card shows the new animal at once with a small spinner on that card only until the
// server says it's saved, and nothing else on the page is drawn again. If the save fails, the card goes back and says
// what wasn't saved and why, with Try again (the choice is kept). There's no Undo or Close step after it: "Wrong
// animal?" again fixes it again. Admin only (the shared view has no buttons; the server refuses share keys).
// The same picker as the CheapHunter app's (FixAnimalSheet.vue): same words, same order (the server's choices).
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const send = (path, opts) => window.chfToast.send(path, opts);
const LOOK_WAIT = 2500;      // ms: a slow answer to "what would this change?" doesn't hold up the picker
let CHOICES = null;          // the server's picker, fetched once
let open = null;             // {el, opts}: the one picker open now
let asked = 0;               // the newest picker asked for (two quick clicks open one)

async function choices() {
  if (!CHOICES) CHOICES = (await send("api/v1/corrections/choices")).choices;
  return CHOICES;
}
// What a fix of o.target would change now (o.look: the server's answer), or null when it can't say (an older server,
// too slow): then nothing is off, and the card's own words are used. Throws when there's nothing to fix any more.
async function look(o) {
  const ask = send("api/v1/corrections/look", {method: "POST", body: {target: o.target}, ok: null, toast: false})
    .catch(e => { if (e.status === 404 && e.body && e.body.detail && e.body.detail !== "Not Found") throw e; return null; });
  o.look = await Promise.race([ask, new Promise(done => setTimeout(() => done(null), LOOK_WAIT))]);
  ask.catch(() => {});
}
const most = o => Math.max(1, o.look ? o.look.most : o.most || 1);
const nowIs = o => o.look ? o.look.now : null;
const clock = ts => { const h = +ts.slice(11, 13); return ((h % 12) || 12) + ":" + ts.slice(14, 16) + (h < 12 ? " AM" : " PM"); };
const MORE = ["More animals", "Show fewer"];
const plural = (n, name) => { const w = window.chfPlain.animalNoun(name); return n + " " + (n === 1 ? w : window.chfPlain.animalNouns(w)); };
const list = xs => xs.length < 2 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1];
// "This changes the doe in the whole visit: 3 photos, 8:00 AM to 8:12 AM."
function scopeText(o) {
  const L = o.look, k = o.kinds && o.kinds.find(x => x.label === o.kind);
  if (!L) return "This changes " + (k ? "the " + k.name.toLowerCase() + " in this visit" : (o.what || "This photo").toLowerCase()) + ".";
  const named = L.labels.filter(x => x.label && x.label !== "none"), what = named.length ? "the " + list(named.map(x => window.chfPlain.animalNoun(x.name))) + " in " : "";
  if (L.photos === 1) return "This changes " + what + "this photo only.";
  const t = L.start && L.end && L.start.slice(0, 10) === L.end.slice(0, 10) && clock(L.start) !== clock(L.end) ? ", " + clock(L.start) + " to " + clock(L.end) : "";
  return "This changes " + what + "the whole visit: " + L.photos + " photos" + t + ".";
}
// other animals in the same photos: they have cards of their own
const othersText = o => { const x = o.look && o.look.others || []; if (!x.length) return "";
  return "Also " + (o.look.photos === 1 ? "in this photo" : "in these photos") + ", not changed: " + list(x.map(a => plural(a.most, a.name))) + "."; };

// opts: {target, photo (the target for only the photo shown, on a visit's card), from (the group it shows now),
// was ("Probably raccoon · 1:28 AM"), most (how many at once), kinds, key (the card's), onPick(label, name, count):
// show it on the card now, returns what puts the card back; onSaved(result), onFailed(error), onClose()}
function html(picks, o) {
  const now = nowIs(o), n = most(o);
  // the usual animals and what it shows now; the rest behind More animals, which opens them in the same grid
  const shows = new Set([now, o.from].concat(o.look ? o.look.labels.map(x => x.label) : [])), away = c => c.more && !shows.has(c.label);
  const btn = c => '<button type="button" class="btn fixpick' + (c.group === "none" ? " fixnone" : "") + (c.group === "deer" ? " deer" : "") + '" data-label="' + esc(c.label) + '"' + (away(c) ? " data-away" + (o.more ? "" : " hidden") : "")
    + (c.label === now ? ' disabled data-now title="What it is now"' : "") + ">" + esc(c.name)
    + (c.label === now ? " <small>(now)</small>" : "") + (c.hint ? ' <small class="fixhint">' + esc(c.hint) + "</small>" : "") + "</button>";
  const none = picks.filter(c => c.group === "none"), rest = picks.filter(c => c.group !== "none");   // a stump isn't one more animal: a row of its own
  // a card with more than one kind ("Buck + Doe": one deer visit): which one is wrong, or the whole visit
  const which = o.kinds && o.kinds.length > 1 ? '<div class="fixwhich" role="group" aria-label="Which one is wrong?"><span class="lbl">Which one is wrong?</span>'
    + o.kinds.map(k => '<button type="button" class="chip" data-kind="' + esc(k.label) + '" aria-pressed="' + (o.kind === k.label) + '">' + esc(k.name) + "</button>").join("")
    + '<button type="button" class="chip" data-kind="" aria-pressed="' + !o.kind + '">All of them</button></div>' : "";
  // a visit of several photos: all of it, or only the photo on the card
  const scope = o.photo && (o.only || !o.look || o.look.photos > 1) ? '<div class="fixwhich" role="group" aria-label="What to change"><span class="lbl">What to change</span>'
    + '<button type="button" class="chip" data-only="" aria-pressed="' + !o.only + '">The whole visit</button>'
    + '<button type="button" class="chip" data-only="1" aria-pressed="' + !!o.only + '">Only this photo</button></div>' : "";
  const also = othersText(o);
  // on a phone the picker is taller than the screen: the card's photo stays in view at its top (app.css; o.pic)
  return (o.pic ? '<img class="fixphoto" src="' + esc(o.pic) + '" alt="The photo you’re fixing">' : "") + '<div class="fixhead"><h4 id="fixh">What is it really?</h4>'
    + '<button type="button" class="btn fixx" aria-label="Close, keep it as it is">✕ Close</button></div>'
    + (o.was ? '<p class="note fixwas">It says: ' + esc(o.was) + "</p>" : "") + which + scope
    + '<p class="fixscope" role="status">' + esc(scopeText(o)) + (also ? " <span>" + esc(also) + "</span>" : "") + "</p>"
    + none.map(btn).join("") + '<div class="fixgrid" role="group" aria-labelledby="fixh">' + rest.filter(c => !away(c)).map(btn).join("")
    + (rest.some(away) ? '<button type="button" class="btn fixmore" aria-expanded="' + !!o.more + '">' + MORE[+!!o.more] + "</button>" : "")
    + rest.filter(away).map(btn).join("") + "</div>"
    + '<div class="fixcount"><label>How many at once? <select class="fixn" aria-label="How many at once">'
    + [...Array(Math.max(6, n))].map((_, i) => '<option value="' + (i + 1) + '"' + (i + 1 === n ? " selected" : "") + ">" + (i + 1) + "</option>").join("")
    + "</select></label>" + (n > 1 ? ' <span class="note">It counted ' + n + ". If that’s wrong, change it, then tap the animal.</span>" : "") + "</div>"
    + '<p class="note">It counts right away, and the server learns from it for the photos that come in later. '
    + "Picked the wrong one? Fix it again.</p>";
}
function close() {
  asked++;
  if (!open) return;
  const o = open; open = null;
  if (o.el.isConnected) o.el.remove();
  if (o.card && o.card.isConnected) { o.card.classList.remove("fixing"); const b = o.card.querySelector(".fixbtn"); if (b) { b.setAttribute("aria-expanded", "false"); b.focus(); } }
  if (o.opts.onClose) o.opts.onClose();
}
function bind(el, o) {
  el.querySelector(".fixx").onclick = () => close();
  const again = async sel => {            // what's fixed changed: ask what that covers, then draw the picker for it
    const mine = o.asked = (o.asked || 0) + 1;
    el.querySelectorAll(".fixpick, .fixn").forEach(b => { b.disabled = true; });
    const s = el.querySelector(".fixscope"); if (s) s.innerHTML = '<i class="spinner" aria-hidden="true"></i> Checking what this changes…';
    let gone = null;
    try { await look(o); } catch (e) { gone = e; }
    if (mine !== o.asked || !open || open.el !== el) return;
    if (gone) { window.chfToast.err(gone.message); close(); return; }
    el.innerHTML = html(CHOICES, o); bind(el, o);
    const f = el.querySelector(sel); if (f) f.focus({preventScroll: true});
  };
  const press = (b, attr) => el.querySelectorAll("[" + attr + "]").forEach(x => x.setAttribute("aria-pressed", String(x === b)));
  // the target for the kind and the photos picked
  const aim = () => {
    if (!o.whole) o.whole = {target: JSON.parse(JSON.stringify(o.target))};
    const t = JSON.parse(JSON.stringify(o.only ? o.photo : o.whole.target));
    if (o.kind) { if (t.card) t.card.group = o.kind; else t.from = o.kind; }
    o.target = t;
  };
  el.querySelectorAll("[data-kind]").forEach(b => b.onclick = () => { o.kind = b.dataset.kind || null; press(b, "data-kind"); aim(); again('[data-kind="' + CSS.escape(o.kind || "") + '"]'); });
  el.querySelectorAll("[data-only]").forEach(b => b.onclick = () => { o.only = !!b.dataset.only; press(b, "data-only"); aim(); again('[data-only="' + b.dataset.only + '"]'); });
  el.querySelectorAll(".fixpick").forEach(b => b.onclick = () => save(el, o, b.dataset.label));
  const more = el.querySelector(".fixmore");         // stays where it is; nothing shown goes away
  if (more) more.onclick = () => { o.more = !o.more; more.setAttribute("aria-expanded", String(o.more)); more.textContent = MORE[+o.more];
    el.querySelectorAll("[data-away]").forEach(b => { b.hidden = !o.more; }); };
  // the same animal, only fewer or more of them: its button works once the number is changed
  const n = el.querySelector(".fixn"), now = el.querySelector("[data-now]");
  if (now) n.onchange = () => { now.disabled = +n.value === most(o); };
}
async function save(el, o, label) {
  const n = el.querySelector(".fixn"), count = n && +n.value !== most(o) ? +n.value : undefined;
  const name = ((CHOICES || []).find(c => c.label === label) || {name: label}).name;
  const target = JSON.parse(JSON.stringify(o.target)), card = open && open.card;   // as picked
  close();                                                        // the task is done: the picker goes by itself
  put(o, card, {target, label, name, count});
}
async function put(o, card, p) {
  const back = o.onPick ? o.onPick(p.label, p.name, p.count) : null;    // the card shows it now, with its spinner
  if (window.chfSame) window.chfSame.cancel();                          // no offer any more for the fix before
  let r;
  try {
    r = await send("api/v1/corrections", {method: "POST", body: {target: p.target, label: p.label, count: p.count}, ok: null, toast: false, keepalive: true});
  } catch (e) { if (typeof back === "function") back(); failed(o, card, p, e); if (o.onFailed) o.onFailed(e); return; }
  if (o.onSaved) o.onSaved(r);
}
// Not saved: the card (or the viewer) is back as it was and says so, with the choice kept behind Try again. When
// trying again can't help (the photo went, or changed meanwhile), a toast says why.
function failed(o, card, p, e) {
  const text = "Not saved: " + p.name + ". " + String(e.message || "").replace(/^Not saved(, and nothing was changed)?: /, "").replace(/^./, c => c.toUpperCase());
  // the viewer may show another photo by now, or be closed: then the photo's card says it
  if (!card && o.home && !(o.here && o.here())) card = o.home();
  const host = card || (o.here && o.here() ? document.getElementById(o.msg || "lbmsg") : null);
  if (e.toasted) return;
  if (!host || !host.isConnected || !(e.status === 0 || e.status >= 500)) { window.chfToast.err(text); return; }
  const d = document.createElement("div"), t = document.createElement("p"), b = document.createElement("button");
  d.className = "fixfail"; d.setAttribute("role", "alert"); t.textContent = text;
  b.type = "button"; b.className = "btn"; b.textContent = "Try again";
  b.onclick = () => { d.remove(); put(o, card, p); };
  d.append(t, b);
  clear(host);
  if (!card) host.innerHTML = "";
  host.appendChild(d); host.hidden = false;
}
const clear = host => host.querySelectorAll(".fixfail").forEach(x => x.remove());
// the choices and what a fix covers, then the picker; null: nothing to open (it says why), or another was asked for
async function ready(o, btn) {
  const mine = ++asked, sp = document.createElement("i");
  sp.className = "spinner"; sp.setAttribute("aria-hidden", "true");
  if (btn) { btn.setAttribute("aria-busy", "true"); btn.appendChild(sp); }
  let picks = null, err = null;
  try { [picks] = await Promise.all([choices(), look(o)]); } catch (e) { err = e; }
  sp.remove(); if (btn) btn.removeAttribute("aria-busy");
  if (mine !== asked) return null;
  if (err) { if (!err.toasted) window.chfToast.err(err.message); return null; }
  return picks;
}
function show(el, card, o, picks) {
  el.setAttribute("role", "region"); el.setAttribute("aria-label", "Fix a wrong animal");
  el.innerHTML = html(picks, o);
  open = {el, card, opts: o}; bind(el, o);
}
// in view below the page's sticky tabs, from its top when it's taller than what's left
const settle = el => {
  const box = el.closest(".lightbox"), stage = box && box.querySelector(".stage"), stuck = stage && getComputedStyle(stage).position === "sticky";
  const bar = el.closest(".gvfix") ? 0 : box ? stuck ? stage.offsetHeight : 0 : Math.max(0, ...[...document.querySelectorAll("nav.tabs")].filter(x => getComputedStyle(x).position === "sticky").map(x => x.offsetHeight));
  el.style.scrollMarginTop = bar + 8 + "px"; el.style.setProperty("--bar", bar + "px");
  el.scrollIntoView({block: el.offsetHeight + bar + 8 > innerHeight ? "start" : "nearest"}); el.querySelector(".fixpick:not([disabled])").focus({preventScroll: true}); };
// the picker for a card: right after it in its gallery (a whole row), the card outlined
async function forCard(card, o) {
  if (open && open.card === card) { close(); return; }
  close();
  const b = card.querySelector(".fixbtn"), picks = await ready(o, b);
  if (!picks || !card.isConnected) return;
  clear(card);
  const el = document.createElement("div"), pic = card.querySelector("img"); el.className = "fixpanel";
  o.pic = pic && (pic.currentSrc || pic.getAttribute("src")) || null;
  show(el, card, o, picks);
  card.after(el); card.classList.add("fixing");
  if (b) b.setAttribute("aria-expanded", "true");
  settle(el);
}
// the picker inside the photo viewer, under the photo (the viewer's own message area). The Gallery's open photo has its own
// place for it, button and line for what went wrong (gallery-fix.js: host, o.btn, o.msg)
async function inside(host, o) {
  close();
  const picks = await ready(o, o.btn || document.getElementById("lbwrong"));
  if (!picks || (o.here && !o.here())) { if (o.onClose) o.onClose(); return; }
  const el = document.createElement("div"); el.className = "fixpanel inviewer";
  show(el, null, o, picks);
  host.innerHTML = ""; host.appendChild(el); host.hidden = false;
  settle(el);
}
const isOpen = () => !!open;
window.chfFix = {forCard, inside, close, isOpen, html};   // html: for the tests
})();
