// The open photo of the Gallery (gallery.js): the whole picture on a dark screen. The one before and after by swipe, buttons
// or arrow keys; zoom by pinch, wheel, double tap or buttons, and drag to look around. Plain JS, no dependencies.
"use strict";
(function (root) {
// the largest w x h box of a shape (width / height) that fits a stage
function fitBox(shape, W, H) { const w = Math.min(W, H * shape); return {w, h: w / shape}; }
// how far a photo of size w at zoom s may move from the middle of a stage W wide
const reach = (w, s, W) => Math.max(0, (w * s - W) / 2);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
// a swipe let go at dx after ms: -1 the one before, 1 the next, 0 stays
const swiped = (dx, ms, W) => Math.abs(dx) > W / 3 || Math.abs(dx) > 40 && Math.abs(dx) / Math.max(1, ms) > .4 ? (dx < 0 ? 1 : -1) : 0;
// zoom from z to s keeping the spot (cx, cy from the middle) where it is
function about(z, s, cx, cy) { const k = s / z.s; return {s, x: cx - (cx - z.x) * k, y: cy - (cy - z.y) * k}; }
const pure = {fitBox, reach, swiped, about};
if (!root.document) { root.chfGalleryView = pure; return; }

const $ = id => document.getElementById(id);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const BETWEEN = 28, MAX = 8, TOP = 56, SIDE = 64, STRIP = 56;   // SIDE, STRIP: the arrows' own room, never over the photo
let host = null, v = null, stage = null, isOpen = false, cur = 0, W = 0, H = 0, X = 0;
let tx = 0, z = {s: 1, x: 0, y: 0};                       // how far the row is swiped; the open photo's zoom and place
const slides = new Map();                                 // photo number -> {n, el, pic, p, shape, hi}: the open one and its neighbors

function build() {
  v = document.createElement("div");
  v.className = "gview"; v.id = "gview"; v.hidden = true;
  v.setAttribute("role", "dialog"); v.setAttribute("aria-modal", "true"); v.setAttribute("aria-label", "Photo");
  v.innerHTML = '<div class="gvstage"></div>'
    + '<div class="gvtop"><button type="button" class="gvx" id="gvx" aria-label="Close" title="Close">✕</button><div class="gvcap" id="gvcap" aria-live="polite"></div></div>'
    + '<button type="button" class="gvprev" id="gvprev" aria-label="Newer photo">‹</button><button type="button" class="gvnext" id="gvnext" aria-label="Older photo">›</button>'
    + '<div class="gvbot"><div class="gvsay" id="gvsay" role="status"></div><div class="gvnote" id="gvnote"></div><div class="gvrow"><div class="gvwhat" id="gvwhat" hidden><span role="status"></span><button type="button" id="gvwrong" aria-expanded="false" hidden>Wrong animal?</button></div><div class="gvacts"><button type="button" id="gvout" aria-label="Zoom out" title="Zoom out">−</button><button type="button" id="gvin" aria-label="Zoom in" title="Zoom in">+</button>'
    + '<button type="button" class="main" id="gvsave">Save</button><button type="button" class="main" id="gvshare">Share</button></div></div><p class="gvlaw">' + root.chfGallerySave.LAW + '</p></div><div class="gvfix" id="gvfix"></div>';
  document.body.appendChild(v);
  stage = v.querySelector(".gvstage");
  if (!root.chfGallerySave.net.save) { v.querySelectorAll("#gvsave,#gvshare,.gvlaw").forEach(x => { x.hidden = true; }); v.addEventListener("contextmenu", e => e.preventDefault()); }   // a key that may only look
  $("gvx").onclick = () => close();
  $("gvprev").onclick = () => go(-1); $("gvnext").onclick = () => go(1);
  $("gvin").onclick = () => zoomTo(z.s * 1.8, 0, 0); $("gvout").onclick = () => zoomTo(z.s / 1.8, 0, 0);
  $("gvsave").onclick = () => { const s = slides.get(cur); if (s && s.p) root.chfGallerySave.save([s.p], say); };
  $("gvshare").onclick = () => { const s = slides.get(cur); if (s && s.p) root.chfGallerySave.share([s.p], say); };
  stage.addEventListener("pointerdown", down); stage.addEventListener("pointermove", move);
  stage.addEventListener("pointerup", up); stage.addEventListener("pointercancel", up);
  v.addEventListener("wheel", wheel, {passive: false});
  document.addEventListener("keydown", keys);
  addEventListener("resize", () => { if (isOpen) relay(); });
  if (root.ResizeObserver) new ResizeObserver(() => v.style.setProperty("--gvbot", v.querySelector(".gvbot").offsetHeight + "px")).observe(v.querySelector(".gvbot"));   // the arrows stay above the buttons and messages
}
// Save's and Share's progress and result for the open photo, over the buttons
const say = {
  show(j) { const b = $("gvsay"); b.innerHTML = "<span>" + esc(j.text) + "</span>" + (j.acts || []).map((a, i) => '<button type="button" data-i="' + i + '"' + (a.main ? ' class="main"' : "") + ">" + esc(a.name) + "</button>").join("");
    b.classList.add("on"); b.querySelectorAll("[data-i]").forEach(x => { x.onclick = j.acts[+x.dataset.i].run; }); },
  close() { const b = $("gvsay"); b.classList.remove("on"); b.innerHTML = ""; }, done() { say.close(); }, signedOut: () => host.signedOut()};

// ---- one photo: the small picture at once, the sharp one in its place when it's here
// while an animal is being fixed (gallery-fix.js) the photo is beside the picker, or above it on a narrow screen
// the arrows: in a strip under the photo on an upright phone, else in the margins beside it (app.css has the same sizes)
function measure() {
  const f = $("gvfix"), beside = f.offsetHeight && f.offsetWidth < innerWidth, under = matchMedia("(max-width:759px) and (min-height:481px)").matches;
  X = f.offsetHeight || under ? 0 : SIDE;
  W = innerWidth - 2 * X - (beside ? f.offsetWidth : 0);
  H = Math.max(80, innerHeight - TOP - (f.offsetHeight && !beside ? f.offsetHeight + 8 : beside && innerWidth < 1200 ? 8 : v.querySelector(".gvrow").offsetHeight + v.querySelector(".gvlaw").offsetHeight + 22 + (parseFloat(getComputedStyle(v.querySelector(".gvbot")).paddingBottom) || 8) + (under ? STRIP : 0)));
  Object.assign(stage.style, {left: X + "px", width: W + "px", top: TOP + "px", height: H + "px"});
}
function relay() { measure(); slides.forEach(fit); z = bound(z); paint(); }
function slide(n) {
  if (slides.has(n)) return;
  const s = {n, el: document.createElement("div"), pic: document.createElement("div"), p: null, shape: 1.5, hi: null};
  s.el.className = "gvslide"; s.pic.className = "gvpic"; s.el.appendChild(s.pic); stage.appendChild(s.el);
  slides.set(n, s); fit(s);
  const p = host.known(n);
  if (p) fillIn(s, p); else host.photoAt(n).then(q => { if (q && slides.get(s.n) === s) { fillIn(s, q); if (s.n === cur) caption(); } });
}
function shape(s, img) { if (s.known || !img.naturalWidth || !img.naturalHeight) return; s.known = true; s.shape = img.naturalWidth / img.naturalHeight; fit(s); }
function fit(s) {
  const f = fitBox(s.shape, W, H), st = s.pic.style; s.w = f.w; s.h = f.h;
  st.width = f.w + "px"; st.height = f.h + "px"; st.left = (W - f.w) / 2 + "px"; st.top = (H - f.h) / 2 + "px";
}
function fillIn(s, p) {
  s.p = p;
  const lo = new Image(), t = host.thumb(p.id); lo.alt = ""; lo.draggable = false;
  lo.onload = () => shape(s, lo); lo.onerror = () => lo.remove(); if (t) lo.src = t.src; else root.chfGallerySave.net.src(lo, host.thumbUrl(p.id)); s.pic.appendChild(lo);
  if (t) shape(s, t);
  sharpen(s, "full");
}
function sharpen(s, what) {
  if (what === "clean" && s.clean) return;
  s.clean = what === "clean";
  const img = new Image(); img.alt = host.label(s.p); img.draggable = false; s.loading = img;
  const ready = () => { if (slides.get(s.n) !== s) return; shape(s, img); const old = s.hi; s.pic.appendChild(img); s.hi = img; if (old) old.remove(); s.bad = null; if (s.n === cur) caption(); };
  img.onload = () => img.decode ? img.decode().then(ready, ready) : ready();
  img.onerror = () => { if (what === "clean") s.clean = false; else if (slides.get(s.n) === s) whyNot(s); };
  root.chfGallerySave.net.src(img, host.url(s.p.id, what));
}
async function whyNot(s) {
  let why = "This photo can’t be shown right now: the server isn’t answering.", gone = false;
  try { const r = await root.chfGallerySave.net.fetch(host.url(s.p.id, "full"), {cache: "no-store"});
    if (r.status === 401) { host.signedOut(); return; }
    if (r.ok && !s.again) { s.again = true; sharpen(s, "full"); return; }
    if (r.ok) why = "This photo can’t be shown right now."; else { const j = await r.json(); if (typeof j.detail === "string") why = j.detail; gone = r.status === 404; } } catch (e) { /* no answer */ }
  if (slides.get(s.n) !== s) return;
  s.bad = why; s.gone = gone;
  if (!s.note) { s.note = document.createElement("p"); s.note.className = "gvbad"; s.el.appendChild(s.note); }
  s.note.innerHTML = esc(why) + (gone ? "" : ' <button type="button">Try again</button>');
  const b = s.note.querySelector("button"); if (b) b.onclick = () => retry(s);
  if (s.n === cur) caption();
}
function retry(s) { if (s.note) s.note.remove(); s.note = s.bad = null; s.again = false; sharpen(s, "full"); }
function caption() {
  const s = slides.get(cur), p = s && s.p;
  $("gvcap").innerHTML = p ? "<b>" + esc(host.camera(p) || "Photo") + "</b><span>" + esc(host.day(p)) + "</span>" : "<span>Loading…</span>";
  $("gvprev").disabled = cur <= 0; $("gvnext").disabled = cur >= host.total() - 1;
  $("gvsave").disabled = !p || !!s.gone; $("gvshare").disabled = !p || !!s.bad;
  root.chfGalleryFix.show(p);
  $("gvout").disabled = z.s <= 1.01; $("gvin").disabled = z.s >= MAX - .01 || !!(s && s.bad);
}
function forget(s) { if (s.loading) { s.loading.onload = s.loading.onerror = null; if (!s.loading.complete) s.loading.src = ""; } s.el.remove(); slides.delete(s.n); }
function around() {                                        // the ones beside it are ready before they're swiped to
  for (const n of [cur, cur + 1, cur - 1]) if (n >= 0 && n < host.total()) slide(n);
  slides.forEach(s => { if (Math.abs(s.n - cur) > 1) forget(s); });
}
function paint(glide) {
  stage.classList.toggle("glide", !!glide);
  slides.forEach((s, n) => {
    s.el.style.transform = "translate(" + ((n - cur) * (W + BETWEEN) + tx) + "px,0)";
    s.pic.style.transform = n === cur && z.s !== 1 ? "translate(" + z.x + "px," + z.y + "px) scale(" + z.s + ")" : "";
  });
}
function go(by) {
  const n = cur + by; tx = 0;
  if (n < 0 || n >= host.total()) { paint(true); return; }
  slides.forEach(s => { s.pic.style.transform = ""; });
  slide(n); cur = n; z = {s: 1, x: 0, y: 0};
  const s = slides.get(n); if (s.bad && !s.gone) retry(s);  // it couldn't be read a moment ago: maybe now
  say.close(); around(); paint(true); caption();
}

// ---- zoom
function bound(q) { const s = slides.get(cur); if (!s || q.s <= 1.02) return {s: 1, x: 0, y: 0}; const rx = reach(s.w, q.s, W), ry = reach(s.h, q.s, H); return {s: q.s, x: clamp(q.x, -rx, rx), y: clamp(q.y, -ry, ry)}; }
function setZoom(q, glide) {
  const s = slides.get(cur); if (!s || s.bad) return;
  z = bound(q); paint(glide); caption();
  if (z.s > 1.2 && s.p && s.hi && root.chfGallerySave.net.save) sharpen(s, "clean");       // looking closer: the full-size picture
}
function zoomTo(s, cx, cy) { setZoom(about(z, clamp(s, 1, MAX), cx, cy), true); }
const mid = e => [e.clientX - X - W / 2, e.clientY - TOP - H / 2];

const fingers = new Map(); let drag = null, pinch = null, tap = null;
function two() { const [a, b] = [...fingers.values()]; return {d: Math.hypot(a.x - b.x, a.y - b.y) || 1, x: (a.x + b.x) / 2 - X - W / 2, y: (a.y + b.y) / 2 - TOP - H / 2}; }
function down(e) {
  if (!isOpen || e.button || e.target.closest("button")) return;
  try { stage.setPointerCapture(e.pointerId); } catch (x) { /* it ended already */ }
  fingers.set(e.pointerId, {x: e.clientX, y: e.clientY});
  if (fingers.size === 1) drag = {x: e.clientX, y: e.clientY, z, t: performance.now(), moved: false};
  else if (fingers.size === 2) { drag = tap = null; tx = 0; pinch = Object.assign(two(), {z}); }
}
function move(e) {
  const f = fingers.get(e.pointerId); if (!f) return;
  f.x = e.clientX; f.y = e.clientY;
  if (pinch && fingers.size === 2) {
    const t = two(), q = about(pinch.z, clamp(pinch.z.s * t.d / pinch.d, 1, MAX), pinch.x, pinch.y);
    z = bound({s: q.s, x: q.x + t.x - pinch.x, y: q.y + t.y - pinch.y}); paint();
  } else if (drag) {
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 7) return;
    drag.moved = true;
    if (z.s > 1) z = bound({s: z.s, x: drag.z.x + dx, y: drag.z.y + dy}); else tx = dx;
    paint();
  }
}
function up(e) {
  if (!fingers.delete(e.pointerId)) return;
  if (pinch) { if (fingers.size < 2) { pinch = null; setZoom(z, true); } return; }
  const d = drag; drag = null; if (!d) return;
  if (e.type === "pointercancel") { tx = 0; paint(true); return; }
  if (!d.moved) { tapped(e); return; }
  if (z.s <= 1) go(swiped(tx, performance.now() - d.t, W));
}
function tapped(e) {
  const now = performance.now();
  if (tap && now - tap.t < 320 && Math.hypot(e.clientX - tap.x, e.clientY - tap.y) < 36) { tap = null; const [x, y] = mid(e); zoomTo(z.s > 1 ? 1 : 2.6, x, y); }
  else tap = {t: now, x: e.clientX, y: e.clientY};
}
function wheel(e) {
  if (e.target.closest(".gvfix")) return;                 // the picker scrolls
  e.preventDefault(); if (!isOpen || fingers.size) return;
  const u = e.deltaMode === 1 ? 18 : e.deltaMode === 2 ? 300 : 1, [x, y] = mid(e);
  setZoom(about(z, clamp(z.s * Math.exp(-e.deltaY * u * (e.ctrlKey ? .01 : .0022)), 1, MAX), x, y));
}
function keys(e) {
  if (!isOpen || e.altKey || e.ctrlKey || e.metaKey) return;
  const fixing = root.chfGalleryFix.isOpen();
  const pan = (x, y) => setZoom({s: z.s, x: z.x + x, y: z.y + y}, true), big = z.s > 1;
  const f = fixing ? {Escape: () => root.chfGalleryFix.close()}[e.key] : {Escape: () => close(), ArrowLeft: () => big ? pan(120, 0) : go(-1), ArrowRight: () => big ? pan(-120, 0) : go(1), ArrowUp: () => big && pan(0, 120), ArrowDown: () => big && pan(0, -120),
    PageUp: () => go(-1), PageDown: () => go(1), "+": () => zoomTo(z.s * 1.8, 0, 0), "=": () => zoomTo(z.s * 1.8, 0, 0), "-": () => zoomTo(z.s / 1.8, 0, 0)}[e.key];
  if (f) { e.preventDefault(); f(); }
  else if (e.key === "Tab") {                              // the keyboard stays on the photo's own buttons
    const bs = [...v.querySelectorAll(fixing ? ".gvx,.gvfix button:not([disabled]),.gvfix select:not([disabled])" : "button:not([disabled])")].filter(b => b.offsetParent), i = bs.indexOf(document.activeElement), n = bs[(i + (e.shiftKey ? -1 : 1) + bs.length) % bs.length];
    e.preventDefault(); if (n) n.focus();
  }
}

// ---- open and close
function reset() { isOpen = false; if (root.chfGalleryFix) root.chfGalleryFix.drop(); [...slides.values()].forEach(forget); fingers.clear(); drag = pinch = tap = null; tx = 0; z = {s: 1, x: 0, y: 0}; v.hidden = true; $("app").inert = false; say.close(); }
function open(n, h) {
  host = h; if (!v) build();
  reset(); isOpen = true; cur = n; v.hidden = false; root.chfGalleryFix.bind({root: v, layout: relay, open: () => isOpen}, host.fix()); measure();
  history.pushState({chfGallery: "photo"}, "");            // Back closes the photo
  around(); paint(); caption();
  $("app").inert = true; $("gvx").focus({preventScroll: true});
}
function close(fromBack) {
  if (!isOpen) return;
  const n = cur, steps = root.chfGalleryFix.isOpen() ? 2 : 1; reset();
  if (!fromBack) { root.chfGallery.skipBack(); history.go(-steps); }   // the picker had a step of its own
  host.closed(n);
}
// the page went away (another tab of it, signed out)
function gone() { if (isOpen) reset(); }
// the grid counted its photos again: the open one may have another number now
function renumber() {
  if (!isOpen) return;
  const s = slides.get(cur), n = s && s.p ? host.indexOf(s.p.id) : cur;
  if (n >= 0 && n !== cur) { [...slides.values()].forEach(x => { if (x !== s) forget(x); }); slides.delete(cur); s.n = cur = n; slides.set(n, s); around(); paint(); }
  caption();
}
root.chfGalleryView = Object.assign(pure, {open, close, gone, renumber, isOpen: () => isOpen});
})(typeof window === "undefined" ? globalThis : window);
