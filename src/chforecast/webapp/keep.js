// Settings keeps the owner's place when part of it is drawn again: after a save, a share-key action, a models
// action, the minute's status check. The cards are drawn again in place (app.js redraws only what changed), and
// this file makes sure that:
// - the card being used stays where it was on screen, at every frame (until the owner scrolls),
// - focus goes back to the button that was pressed, or to its new copy when the card was drawn again,
// - folds that were open stay open,
// - what was typed but not saved is put back, except in the form that was just saved (it shows what the server has).
// It works from what changes in the page (a MutationObserver on Settings), so every card gets it without code of
// its own. Nothing here is sent anywhere.
(function () {
"use strict";
const ROOT = () => document.getElementById("setgrid");
const CARD = ".scard";
const HOLD_MS = 20000;         // a slow save (a recount, a big import) still keeps the place this long
const PENDING_MS = 15000;      // a card drawn as "Loading…" first, then filled: what to put back waits this long
let press = null;              // {el, scope}: the last button pressed in Settings; scope = its form (or card)
let hold = null;               // {title, top, until}: the card to keep where it is on screen
let lastFocus = null;          // the last thing focused in Settings: refocused when it's drawn again
let pending = [];              // [{target, path, kind, value, until}]: put back once the new copy is there

const visible = el => !!el && el.isConnected && el.getClientRects().length > 0;
const cardTitle = c => { const h = c && c.querySelector("h3"); return h ? h.textContent : null; };
const findCard = t => { const r = ROOT(); return r && [...r.querySelectorAll(CARD)].find(c => cardTitle(c) === t) || null; };
// the card the owner is looking at: the one that crosses the top part of the window, under the sticky bars
function topCard() {
  const r = ROOT(); if (!r) return null;
  const bars = [...document.querySelectorAll("nav.tabs, #setnav")].reduce((y, b) => { const q = b.getBoundingClientRect(); return q.bottom > 0 && q.top < 1 + y && q.height < innerHeight / 3 ? Math.max(y, q.bottom) : y; }, 0);
  const line = bars + Math.min(120, innerHeight / 4);
  const cs = [...r.querySelectorAll(CARD)].filter(visible);
  return cs.find(c => { const q = c.getBoundingClientRect(); return q.top <= line && q.bottom > line; }) || cs.find(c => c.getBoundingClientRect().top > line) || null;
}
// start keeping the place: the card of el (a pressed button), else of the focus, else the one in view
function begin(el) {
  const r = ROOT(); if (!r || !visible(r)) return;
  let c = el && el.closest ? el.closest(CARD) : null;
  if (!visible(c) && document.activeElement && r.contains(document.activeElement)) c = document.activeElement.closest(CARD);
  if (!visible(c)) c = topCard();
  const t = cardTitle(c);
  hold = t ? {title: t, top: c.getBoundingClientRect().top, until: Date.now() + HOLD_MS, y: scrollY} : null;
}
function settle() {
  if (!hold) return;
  if (Date.now() > hold.until) { hold = null; return; }
  const c = findCard(hold.title);
  if (visible(c)) { const d = c.getBoundingClientRect().top - hold.top; if (Math.abs(d) >= 0.5) window.scrollBy(0, d); }
  hold.y = scrollY;
}
// the owner scrolls or uses the section list: their place is wherever they go now
const stop = () => { hold = null; };
const SCROLL_KEYS = new Set(["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown", " "]);
addEventListener("wheel", stop, {capture: true, passive: true});
addEventListener("touchmove", stop, {capture: true, passive: true});
addEventListener("keydown", e => { const t = e.target, field = t && t.closest && t.closest("input, select, textarea, [contenteditable]");
  if (SCROLL_KEYS.has(e.key) && !field && !(e.key === " " && t.closest && t.closest("button, summary, a"))) stop(); }, true);
addEventListener("hashchange", stop);
// a scroll that isn't the page settling (the scroll bar dragged, a link to another card): the same. Changes to the
// page are settled before it's painted (settle), so a scroll event finds the page where settle left it.
addEventListener("scroll", () => { if (hold && Math.abs(scrollY - hold.y) > 1) stop(); }, {passive: true});

// what the owner presses in Settings
const BUTTON = "button, .btn, input[type=submit], input[type=button]";
document.addEventListener("click", e => {
  const r = ROOT(), b = e.target.closest && e.target.closest(BUTTON);
  if (!r || !b || !r.contains(b)) return;
  if (b.closest("#setnav")) { stop(); return; }
  press = {el: b, scope: b.closest("form") || b.closest(CARD)}; begin(b);
}, true);
document.addEventListener("submit", e => {
  const r = ROOT(); if (!r || !r.contains(e.target)) return;
  const b = e.submitter || e.target.querySelector("[type=submit]");
  press = {el: b || e.target, scope: e.target}; begin(b || e.target);
}, true);
// typing in the form that was saved makes it the owner's again: put back what they type there too
document.addEventListener("input", e => { if (press && press.scope && press.scope.contains(e.target) && e.isTrusted) press = null; }, true);
document.addEventListener("focusin", e => { const r = ROOT(); if (r && r.contains(e.target)) lastFocus = e.target; }, true);

// ---------------------------------------------------------------- finding the new copy of an element
// Each step down from the redrawn box: the element's tag, id, name and data keys, and which one of its kind it is.
function sig(el) {
  let s = el.tagName;
  if (el.id) s += "#" + el.id;
  const n = el.getAttribute("name"); if (n) s += "[name=" + n + "]";
  if (el.type === "checkbox" || el.type === "radio") s += "=" + el.value;
  for (const k of ["id", "cam", "sec", "m", "del", "delprop", "revoke", "restore", "delete", "rotate", "forget", "jobcancel"])
    if (el.dataset && k in el.dataset) s += "[" + k + "=" + el.dataset[k] + "]";
  return s;
}
const nth = (el, sibs) => sibs.filter(x => sig(x) === sig(el)).indexOf(el);
// the path of el inside a removed piece (top: the removed node, siblings: what was removed with it)
function pathIn(el, top, siblings) {
  const steps = [];
  for (let n = el; n; n = n.parentElement) {
    if (n.id) { steps.unshift({id: n.id}); return steps; }       // an id: found again by it
    if (n === top) { steps.unshift({sig: sig(n), i: nth(n, siblings)}); return steps; }
    steps.unshift({sig: sig(n), i: nth(n, [...n.parentElement.children])});
  }
  return null;
}
// the new copy of a path in target, or the deepest part of it that's still there (deep: false)
function resolve(target, path) {
  let at = target, deep = true;
  for (let k = 0; k < path.length; k++) {
    const st = path[k];
    let next = null;
    if (st.id) { const x = document.getElementById(st.id); next = x && target.contains(x) ? x : null; }
    else next = [...at.children].filter(x => sig(x) === st.sig)[st.i] || null;
    if (!next) { deep = false; break; }
    at = next;
  }
  return {el: at, deep};
}
const FIELD = "input, select, textarea";
const SKIP_TYPES = new Set(["password", "file", "hidden", "submit", "button", "reset", "image"]);
function dirty(f) {
  if (SKIP_TYPES.has(f.type)) return false;
  if (f.type === "checkbox" || f.type === "radio") return f.checked !== f.defaultChecked;
  if (f.tagName === "SELECT") return [...f.options].some(o => o.selected !== o.defaultSelected);
  return f.value !== f.defaultValue;
}
const valueOf = f => f.type === "checkbox" || f.type === "radio" ? f.checked : f.tagName === "SELECT" && f.multiple ? [...f.selectedOptions].map(o => o.value) : f.value;
function putBack(f, v) {
  if (f.type === "checkbox" || f.type === "radio") { if (f.checked === v) return; f.checked = v; }
  else if (f.tagName === "SELECT" && f.multiple) [...f.options].forEach(o => { o.selected = v.includes(o.value); });
  else if (f.tagName === "SELECT") { if (![...f.options].some(o => o.value === v) || f.value === v) return; f.value = v; }
  else { if (f.value === v) return; f.value = v; }
  f.dispatchEvent(new Event("input", {bubbles: true}));      // the card's own checks see it (a Save that needs a change)
}
const focusable = el => visible(el) && !el.disabled && (el.tabIndex >= 0 || el.matches("a[href], button, input, select, textarea, summary"));

// ---------------------------------------------------------------- what a redraw took away
function collect(records) {
  const now = Date.now(), lost = document.activeElement === null || document.activeElement === document.body;
  for (const m of records) {
    if (m.type !== "childList" || !m.removedNodes.length || m.target === ROOT()) continue;   // Settings opened: a fresh page
    const gone = [...m.removedNodes].filter(n => n.nodeType === 1);
    for (const top of gone) {
      // the form just saved (or the card of a button outside a form) shows what the server has now
      const keepOut = el => !!(press && press.scope && (press.scope.contains(el) || press.scope.contains(m.target)));
      const fields = top.matches(FIELD) ? [top] : [...top.querySelectorAll(FIELD)];
      for (const f of fields) {
        if (!dirty(f) || keepOut(f)) continue;
        const path = pathIn(f, top, gone); if (path) pending.push({target: m.target, path, kind: "value", value: valueOf(f), until: now + PENDING_MS});
      }
      const folds = top.matches("details") ? [top] : [...top.querySelectorAll("details")];
      for (const d of folds) {
        if (!d.open) continue;
        const path = pathIn(d, top, gone); if (path) pending.push({target: m.target, path, kind: "open", until: now + PENDING_MS});
      }
      if (lost && lastFocus && (top === lastFocus || top.contains(lastFocus))) {
        const path = pathIn(lastFocus, top, gone);
        if (path) { pending = pending.filter(p => p.kind !== "focus"); pending.push({target: m.target, path, kind: "focus", until: now + PENDING_MS}); }
        lastFocus = null;
      }
    }
  }
}
function apply() {
  const now = Date.now(), left = [];
  for (const p of pending) {
    if (now > p.until || !p.target.isConnected) continue;
    if (p.kind === "focus") {
      const a = document.activeElement;
      if (a && a !== document.body) continue;                  // something was focused on purpose meanwhile
      const {el, deep} = resolve(p.target, p.path);
      if (deep && focusable(el)) { el.focus({preventScroll: true}); continue; }
      if (deep && el.disabled) { left.push(p); continue; }     // busy for a moment: once it's back
      if (!deep && p.target.querySelector(".spin")) { left.push(p); continue; }   // still loading
      // what was pressed is gone (a property deleted): the card's heading, so the keyboard stays in this card
      const h = p.target.closest(CARD) && p.target.closest(CARD).querySelector("h3");
      if (h) { if (!h.hasAttribute("tabindex")) h.setAttribute("tabindex", "-1"); h.focus({preventScroll: true}); }
      continue;
    }
    const {el, deep} = resolve(p.target, p.path);
    if (!deep) { left.push(p); continue; }                     // not drawn yet ("Loading…" first)
    if (p.kind === "open") { if (el.tagName === "DETAILS" && !el.open) el.open = true; }
    else if (el.matches(FIELD) && !SKIP_TYPES.has(el.type)) putBack(el, p.value);
  }
  pending = left;
}
// the observer runs after each change and before the page is painted, so nothing is seen jumping
let MO = null, RO = null, observed = null;
function watch() {
  const r = ROOT();
  if (!r || r === observed) return;
  observed = r;
  if (MO) MO.disconnect();
  MO = new MutationObserver(records => { collect(records); apply(); settle(); });
  MO.observe(r, {childList: true, subtree: true, attributes: true, attributeFilter: ["open", "hidden", "disabled", "class"]});
  if (window.ResizeObserver) { if (RO) RO.disconnect(); RO = new ResizeObserver(() => { apply(); settle(); }); RO.observe(r); }
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", watch); else watch();
// app.js: keep() before a redraw (a press already began keeping the place: that one stays), stop() when it takes
// the owner to another card itself, watch() once Settings is drawn
const keep = () => { if (!hold) begin(); };
window.chfKeep = {begin, keep, stop, watch, settle};
})();
