// Toasts: short feedback after a button press (Settings, the setup wizard, Teach): saved, or why not, in plain
// words. Plain JS, no dependencies. Every request that changes something on the server goes through send() below,
// which shows the server's error as a toast and, when asked (ok: "Time zone saved"), a success toast; the per-file
// api() helpers are thin wrappers around it. tests/test_toasts.py checks that every change goes through it, so a new
// button can't silently skip feedback.
"use strict";
(function () {
const OK_MS = 6000, OK_MAX_MS = 12000, OK_CHARS_PER_S = 15, ERR_MS = 8000, MAX = 4, TIMEOUT = 120e3, GET_TIMEOUT = 60e3;
// how long a success toast stays: at least 6 s, about 1 s per 15 characters for a long one, at most 12 s
const okMs = text => Math.min(OK_MAX_MS, Math.max(OK_MS, Math.ceil(String(text).length / OK_CHARS_PER_S) * 1000));
const BUSY_TRIES = 3, BUSY_PAUSE = 3000;      // a "busy" answer to a change: sent again this many times, this far apart
const NET = "Couldn’t reach the server. Check your connection, then try again.";
const SLOW = "Couldn’t reach the server: no answer in time. It may still be working on it, so check again in a minute.";
const GET_SLOW = "Couldn’t reach the server: no answer in time. Check your connection, then try again.";
// one shared "can't reach the server" state: a request that gets no answer at all (no network, the server down)
// says so to every listener (app.js shows a banner and keeps trying); the next answer of any kind says it's back
let reachable = true;
const netFns = [];
function net(up) { if (up === reachable) return; reachable = up; netFns.forEach(f => { try { f(up); } catch (e) { /* a listener's own problem */ } }); }
const onNet = f => { netFns.push(f); };
let box = null;

// one live region for every toast, made before the first one so screen readers announce it. Inside an open modal
// dialog (Upload photos on the Photos tab) while there is one: anything outside it is hidden behind its backdrop.
function host() {
  if (!box || !box.isConnected) {
    box = document.createElement("div");
    box.id = "toasts"; box.className = "toasts"; box.setAttribute("aria-live", "polite");
  }
  const modal = [...document.querySelectorAll("dialog[open]")].filter(d => { try { return d.matches(":modal"); } catch (e) { return false; } }).pop();
  const parent = modal || document.body;
  if (box.parentElement !== parent) parent.appendChild(box);
  return box;
}
if (document.body) host(); else document.addEventListener("DOMContentLoaded", host);

const hit = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
// at the bottom of the window; at the top, under the sticky bars, when that would cover the button just pressed
function place(near) {
  const b = host();
  b.classList.remove("top"); b.style.top = "";
  if (!near || !near.isConnected || !b.children.length) return;
  const n = near.getBoundingClientRect(), ts = [...b.children].map(t => t.getBoundingClientRect());
  if (!n.width || !ts.some(r => hit(r, n))) return;
  const r = {left: Math.min(...ts.map(q => q.left)), right: Math.max(...ts.map(q => q.right))};
  const bars = [...document.querySelectorAll("nav.tabs, #setnav")].filter(x => getComputedStyle(x).position === "sticky")
    .map(x => x.getBoundingClientRect()).filter(q => q.width && q.left < r.right && q.right > r.left && q.top < innerHeight / 2);
  b.classList.add("top"); b.style.top = Math.max(8, ...bars.map(q => q.bottom + 8)) + "px";
}

// kind: "ok" (green, polite, gone after 6 to 12 s, by its length) or "err" (red, an alert, stays 8 s); near: the
// button pressed. Either waits while the pointer is on it or it has the keyboard focus, and goes with its ×.
function show(kind, text, near) {
  if (!text) return null;
  const b = host();
  // the same words already showing (a double tap, two quick saves): that one stays and starts its time again, so
  // toasts never stack up identical ones over the page
  const same = [...b.children].find(x => x.dataset.kind === kind && x.dataset.text === String(text));
  if (same) { same.again(); place(near); return same; }
  const t = document.createElement("div"), m = document.createElement("span"), x = document.createElement("button");
  t.className = "toast " + (kind === "err" ? "err" : "ok"); t.dataset.kind = kind; t.dataset.text = String(text);
  t.setAttribute("role", kind === "err" ? "alert" : "status");
  m.className = "toastmsg"; m.textContent = text;
  x.type = "button"; x.className = "toastx"; x.setAttribute("aria-label", "Close"); x.textContent = "×";
  t.append(m, x);
  let timer = null, hover = false, focus = false;
  const close = () => { clearTimeout(timer); t.remove(); };
  const later = () => { clearTimeout(timer); if (!hover && !focus) timer = setTimeout(close, kind === "err" ? ERR_MS : okMs(text)); };
  x.onclick = close;
  t.again = later;
  // the timer waits while the pointer is on it or the keyboard focus is in it, and starts again from the top after
  t.onmouseenter = () => { hover = true; clearTimeout(timer); }; t.onmouseleave = () => { hover = false; later(); };
  t.addEventListener("focusin", () => { focus = true; clearTimeout(timer); });
  t.addEventListener("focusout", e => { if (!t.contains(e.relatedTarget)) { focus = false; later(); } });
  while (b.children.length >= MAX) b.firstElementChild.remove();
  b.appendChild(t);
  later();
  place(near);
  return t;
}
const ok = (text, near) => show("ok", text, near);
const err = (text, near) => show("err", text, near);

// the server's error, in plain words: its own message when it gives one, else "Couldn't save: <why>"
function reasonOf(j, r, change, fail) {
  const d = j && j.detail;
  if (typeof d === "string" && d) return d;
  const why = Array.isArray(d) ? d.map(x => ((x && x.msg) || "").replace(/^Value error, /, "")).filter(Boolean).join("; ") : "";
  return (fail || (change ? "Couldn’t save" : "Couldn’t load")) + ": "
    + (why || (r.status >= 500 ? "the server had a problem (error " + r.status + ")" : "the server answered " + (r.status + " " + (r.statusText || "")).trim()));
}
const failure = (message, status, body) => { const e = new Error(message); e.status = status; e.body = body || {}; return e; };

// a file upload with progress (XMLHttpRequest: fetch can't report it), answered like fetch's Response
// (onXhr gets it, so a Stop button can abort it)
function upload(path, method, headers, data, progress, onXhr) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open(method, path); x.withCredentials = true;
    Object.entries(headers).forEach(([k, v]) => x.setRequestHeader(k, v));
    x.upload.onprogress = e => { if (e.lengthComputable) progress(e.loaded / e.total); };
    x.onload = () => resolve({status: x.status, ok: x.status >= 200 && x.status < 300, statusText: x.statusText,
      json: async () => JSON.parse(x.responseText)});
    x.onerror = x.ontimeout = () => reject(new Error("network"));
    x.onabort = () => { const e = new Error("stopped"); e.aborted = true; reject(e); };
    if (onXhr) onXhr(x);
    x.send(data);
  });
}

// opts: method, body (sent as JSON) or raw (a file or blob, sent as it is, with type), headers, btn (disabled
// while it runs, against double clicks), ok (the success toast: text, or a function of the answer; null: the page
// shows it otherwise), fail (the start of the error toast when the server gives no message), toast: false (the
// caller shows the error itself), plain (puts the server's message in plainer words: plain(message, error)), response (give back the Response, for a download), progress (upload progress; onXhr gets the request, to abort it),
// keepalive (a small change goes on being sent when the page is closed right after),
// timeout (ms; changes give up after 2 minutes unless told otherwise, 0 never), onResponse (sees it first).
// Toasts only for changes (not GET), so loading a page never toasts.
async function send(path, opts) {
  opts = opts || {};
  const method = (opts.method || "GET").toUpperCase(), change = method !== "GET" && method !== "HEAD";
  const btn = opts.btn || null, was = btn ? btn.disabled : false, raw = opts.raw !== undefined;
  const headers = Object.assign(raw ? {"Content-Type": opts.type || "application/octet-stream"} : opts.body !== undefined ? {"Content-Type": "application/json"} : {}, opts.headers || {});
  const body = raw ? opts.raw : opts.body !== undefined ? JSON.stringify(opts.body) : undefined;
  const ms = opts.timeout === undefined ? (change ? TIMEOUT : GET_TIMEOUT) : opts.timeout;
  let ctl = null, timer = null;
  const had = !!btn && document.activeElement === btn;   // a disabled button loses focus: it gets it back after
  if (btn) btn.disabled = true;
  try {
    let r;
    const ask = async () => { clearTimeout(timer);
      ctl = ms && !opts.progress && window.AbortController ? new AbortController() : null; timer = ctl ? setTimeout(() => ctl.abort(), ms) : null;
      try {
      r = opts.progress ? await upload(path, method, headers, body, opts.progress, opts.onXhr)
        : await fetch(path, {method, credentials: opts.credentials || "same-origin", headers, body, signal: ctl ? ctl.signal : undefined, cache: opts.cache, keepalive: !!opts.keepalive});
    } catch (e) {
      if (e.aborted) throw failure("Stopped", -1);
      const late = !!(ctl && ctl.signal.aborted);
      if (!late || !change) net(false);     // no answer at all (a slow change may still be running: not "down")
      throw failure(late ? (change ? SLOW : GET_SLOW) : NET, 0);
    } };
    await ask();
    // the server's database was busy with a long job (X-Busy): nothing was saved, so the same change is sent again
    for (let i = 0; i < BUSY_TRIES && change && !raw && isBusy(r); i++) {
      net(true);
      if (i === 0 && opts.toast !== false) ok("The server is busy. Still trying…", btn);
      await new Promise(done => setTimeout(done, BUSY_PAUSE));
      await ask();
    }
    net(true);
    if (opts.onResponse) opts.onResponse(r);
    if (opts.response && r.ok) { if (change && opts.ok) ok(typeof opts.ok === "function" ? opts.ok(r) : opts.ok, btn); return r; }
    let j = null;
    if (r.status !== 204) { try { j = await r.json(); } catch (e) { /* empty, or not JSON */ } }
    if (!r.ok) throw failure(reasonOf(j, r, change, opts.fail), r.status, j);
    if (change && opts.ok) ok(typeof opts.ok === "function" ? opts.ok(j) : opts.ok, btn);
    return j;
  } catch (e) {
    if (change && opts.toast !== false && !e.toasted) { err(opts.plain && e.status ? opts.plain(e.message, e) : e.message, btn); e.toasted = true; }
    throw e;
  } finally {
    clearTimeout(timer);
    if (btn) { btn.disabled = was;
      const a = document.activeElement; if (had && !was && btn.isConnected && (!a || a === document.body)) btn.focus({preventScroll: true}); }
  }
}
const isBusy = r => r.status === 503 && !!r.headers && r.headers.get("X-Busy") === "1";
// the submit button of a form's submit event, for btn
const submitter = e => e.submitter || (e.target && e.target.querySelector && e.target.querySelector("button[type=submit], button:not([type])")) || null;

// a card that couldn't load: why, in plain words, and a Try again button (retry runs when it's pressed)
function loadFailed(el, e, retry) {
  if (!el || !el.isConnected) return;
  const p = document.createElement("p"), b = document.createElement("button");
  p.className = "err loadfail"; p.setAttribute("role", "alert");
  p.textContent = (!e || e.status === 0 || !e.message ? "Couldn’t load this: the server isn’t answering." : e.message) + " ";
  b.type = "button"; b.className = "btn"; b.textContent = "Try again"; b.setAttribute("data-retry", "");
  b.onclick = () => { el.innerHTML = '<p class="spin">Loading…</p>'; retry(); };
  if (retry) p.appendChild(b);
  el.replaceChildren(p);
}

window.chfToast = {send, isBusy, show, ok, err, submitter, NET, okMs, onNet, reachable: () => reachable, loadFailed};
})();
