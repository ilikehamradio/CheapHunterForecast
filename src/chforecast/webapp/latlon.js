// Paste "lat, lon" into either box of a latitude/longitude pair and both fill. Accepts what map apps copy:
// "33.30, -108.45", "33.30 -108.45", "(33.30, -108.45)", a maps link with @lat,lon or ?q=lat,lon or /place/lat,lon,
// geo:lat,lon, "33.3° N, 108.45° W" and degrees-minutes-seconds like 33°18'00.0"N 108°27'00.0"W.
// A pair of inputs is marked data-ll="lat" and data-ll="lon" in one container; an element with class "llhint" in
// that container shows the tip, and a short error when the pasted pair is out of range. One delegated listener,
// so rows added later work too. Nothing leaves the page.
(function (root) {
"use strict";
const HINT = "Tip: paste “lat, lon” from Google Maps into either box.";
const NUM = "[-+]?\\d+(?:\\.\\d+)?";
const H = "[NSEWnsew]";
// one coordinate: decimal degrees, or degrees with minutes (and seconds); a hemisphere letter before or after
const VAL = NUM + "(?:\\s*°)?(?:\\s*\\d+(?:\\.\\d+)?\\s*')?(?:\\s*\\d+(?:\\.\\d+)?\\s*\")?";
const COMP = "(?:" + H + "\\s*" + VAL + "|" + VAL + "\\s*" + H + "|" + VAL + ")";
const PAIR = new RegExp("^(" + COMP + ")(?:\\s*[,;]\\s*|\\s+)(" + COMP + ")$");
const ONE = new RegExp("^(" + H + ")?\\s*([-+]?)(\\d+(?:\\.\\d+)?)(?:\\s*°)?(?:\\s*(\\d+(?:\\.\\d+)?)\\s*')?(?:\\s*(\\d+(?:\\.\\d+)?)\\s*\")?\\s*(" + H + ")?$");

function clean(s) {
  return String(s == null ? "" : s).replace(/[\u2212\u2012\u2013\u2014\uFE63\uFF0D]/g, "-")   // Unicode minus and dashes
    .replace(/[º˚]/g, "°").replace(/[′‘’`´]/g, "'").replace(/[″“”]|''/g, '"').replace(/\u00a0/g, " ").trim();
}
// one coordinate -> {v, h} (h: hemisphere letter or ""), or null
function comp(s) {
  const m = ONE.exec(s.trim());
  if (!m || (m[1] && m[6])) return null;
  const h = (m[1] || m[6] || "").toUpperCase(), deg = Number(m[3]), min = m[4] ? Number(m[4]) : 0, sec = m[5] ? Number(m[5]) : 0;
  if ((m[4] || m[5]) && !/^\d+$/.test(m[3])) return null;   // 33.5°10' isn't a coordinate
  if (m[5] && m[4] && !/^\d+$/.test(m[4])) return null;
  if (min >= 60 || sec >= 60 || (h && m[2])) return null;    // "-33 S" is ambiguous
  let v = deg + min / 60 + sec / 3600;
  if (m[2] === "-" || h === "S" || h === "W") v = -v;
  return {v: Math.round(v * 1e6) / 1e6, h};
}
// the text of a pair, without any link around it
function pairText(s) {
  let t = s;
  try { t = decodeURIComponent(s.replace(/\+/g, " ")); } catch (e) { t = s.replace(/\+/g, " "); }
  t = clean(t);
  const at = new RegExp("@(" + NUM + "),(" + NUM + ")(?:[,z/]|$)").exec(t);
  if (/^https?:\/\//i.test(t) || /^geo:/i.test(t)) {
    if (/^geo:/i.test(t)) return t.slice(4).split(/[;?]/)[0];
    const q = /[?&](?:q|query|ll|center|destination|daddr)=([^&#]+)/i.exec(t);
    if (q && PAIR.test(clean(q[1]))) return q[1];
    const pl = /\/(?:place|search|dir)\/([^/?#]+)/i.exec(t);
    if (pl && PAIR.test(clean(pl[1]))) return pl[1];
    if (at) return at[1] + "," + at[2];
    return null;
  }
  return t.replace(/^[(\[]\s*(.*?)\s*[)\]]$/, "$1");
}
// "lat, lon" text -> {lat, lon}; {error} for a pair that can't be a location; null when it isn't a pair at all
// (a single number, a word), so the paste goes ahead as normal
function parse(text) {
  const t = pairText(clean(text));
  if (t == null) return null;
  const m = PAIR.exec(clean(t));
  if (!m) return null;
  if (/^[-+]?\d+$/.test(m[1].trim()) && /^[-+]?\d+$/.test(m[2].trim())) return null;   // "33,30" may be one number with a decimal comma
  let a = comp(m[1]), b = comp(m[2]);
  if (!a || !b) return null;
  const NS = h => h === "N" || h === "S", EW = h => h === "E" || h === "W";
  if (EW(a.h) && (NS(b.h) || !b.h) && !NS(a.h)) [a, b] = [b, a];   // labelled "W 108, N 33": the letters say which is which
  if ((a.h && !NS(a.h)) || (b.h && !EW(b.h))) return {error: "Those letters don’t fit: latitude is N or S, longitude E or W."};
  const lat = a.v, lon = b.v;
  if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180) return {lat, lon};
  if (Math.abs(lat) > 90 && Math.abs(lat) <= 180 && Math.abs(lon) <= 90)
    return {error: "That looks swapped: latitude (between -90 and 90) comes first, then longitude."};
  return {error: "Out of range: latitude is between -90 and 90, longitude between -180 and 180."};
}
// the smallest container holding both boxes of a pair
function partner(el) {
  const want = el.dataset.ll === "lat" ? "lon" : "lat";
  for (let p = el.parentElement; p; p = p.parentElement) {
    const o = p.querySelector('[data-ll="' + want + '"]');
    if (o) return {box: p, other: o};
  }
  return null;
}
function say(box, text, bad) {
  const h = box && box.querySelector(".llhint");
  if (!h) return;
  h.textContent = text;
  h.classList.toggle("err", !!bad);
  h.classList.toggle("note", !bad);
}
function onPaste(e) {
  const el = e.target;
  if (!el || !el.dataset || (el.dataset.ll !== "lat" && el.dataset.ll !== "lon")) return;
  const text = (e.clipboardData || root.clipboardData || {getData: () => ""}).getData("text");
  const r = parse(text), pr = partner(el);
  if (!r || !pr) return;   // a single number pastes as usual
  e.preventDefault();
  if (r.error) { say(pr.box, r.error, true); return; }
  const lat = el.dataset.ll === "lat" ? el : pr.other, lon = el.dataset.ll === "lon" ? el : pr.other;
  lat.value = String(r.lat); lon.value = String(r.lon);
  for (const x of [lat, lon]) x.dispatchEvent(new Event("input", {bubbles: true}));
  say(pr.box, HINT, false);
}
function hint() { return '<small class="note llhint">' + HINT.replace(/&/g, "&amp;").replace(/</g, "&lt;") + "</small>"; }
root.chfLatLon = {parse, hint, HINT};
if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("paste", onPaste, true);
})(typeof window !== "undefined" ? window : globalThis);
