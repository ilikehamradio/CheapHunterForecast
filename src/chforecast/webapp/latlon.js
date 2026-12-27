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
  let t = pairText(clean(text));
  if (t == null) return null;
  const cd = /^([-+]?\d+),(\d+)\s*[,;]?\s+([-+]?\d+),(\d+)$/.exec(t);   // "36,07, -84,87": decimal commas
  if (cd) t = cd[1] + "." + cd[2] + ", " + cd[3] + "." + cd[4];
  const m = PAIR.exec(clean(t));
  if (!m) return null;
  if (/^[-+]?\d+$/.test(m[1].trim()) && /^[-+]?\d+$/.test(m[2].trim())) return null;   // "33,30" may be one number with a decimal comma
  let a = comp(m[1]), b = comp(m[2]);
  if (!a || !b) return null;
  const NS = h => h === "N" || h === "S", EW = h => h === "E" || h === "W";
  if (EW(a.h) && (NS(b.h) || !b.h) && !NS(a.h)) [a, b] = [b, a];   // labeled "W 108, N 33": the letters say which is which
  if ((a.h && !NS(a.h)) || (b.h && !EW(b.h))) return {error: "Those letters don’t fit: latitude is N or S, longitude E or W."};
  const lat = a.v, lon = b.v;
  if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180) {
    // inside the range, but nowhere the server covers, and the same numbers swapped or with the minus sign put
    // back are: ask, never guess ("-75.50, 40.10" is in Antarctica, "33.30, 108.45" in Asia)
    const g = a.h || b.h ? null : suggest(lat, lon);
    return g ? {error: "That spot is outside the United States and Canada. Did you mean " + g.lat + ", " + g.lon + "?", suggest: g, typed: {lat, lon}} : {lat, lon};
  }
  if (Math.abs(lat) > 90 && Math.abs(lat) <= 180 && Math.abs(lon) <= 90)
    return {error: "That looks swapped: latitude (between -90 and 90) comes first, then longitude."};
  return {error: "Out of range: latitude is between -90 and 90, longitude between -180 and 180."};
}
// roughly the United States and Canada (with Alaska, Hawaii and Puerto Rico): the area the server covers
const HOME = (lat, lon) => lat >= 17 && lat <= 84 && lon >= -180 && lon <= -50;
// for a point outside that area: the same two numbers swapped, or with a west longitude's minus sign, when that
// lands inside it; else null (a real spot elsewhere, or one that's fine)
function suggest(lat, lon) {
  if (typeof lat !== "number" || typeof lon !== "number" || !isFinite(lat) || !isFinite(lon) || HOME(lat, lon)) return null;
  for (const [a, o] of [[lon, lat], [lat, -Math.abs(lon)], [lon, -Math.abs(lat)]])
    if (Math.abs(a) <= 90 && HOME(a, o)) return {lat: a, lon: o};
  return null;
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
// the tip line of a pair: in its container, or the nearest one above it (a form row keeps it under the boxes)
function hintOf(box) {
  for (let p = box; p; p = p.parentElement) { const h = p.querySelector && p.querySelector(".llhint"); if (h) return h; }
  return null;
}
function say(box, text, bad) {
  const h = hintOf(box);
  if (!h) return;
  h.textContent = text;
  h.classList.toggle("err", !!bad);
  h.classList.toggle("note", !bad);
}
// "Did you mean 33.30, -108.45?" under the boxes, with one tap to take it and one to keep the spot as typed (a real
// place elsewhere). Kept: remembered on the latitude box until its numbers change.
function ask(box, lat, lon, g, typed) {
  const h = hintOf(box);
  if (!h) return;
  say(box, "That spot is outside the United States and Canada. Did you mean " + g.lat + ", " + g.lon + "? ", true);
  const row = document.createElement("span"); row.className = "llask"; h.appendChild(row);   // the two answers, on their own line
  const btn = (text, fn) => { const b = document.createElement("button"); b.type = "button"; b.className = "btn"; b.textContent = text;
    b.onclick = () => { fn(); for (const x of [lat, lon]) x.dispatchEvent(new Event("input", {bubbles: true})); say(box, HINT, false); }; row.appendChild(b); };
  btn("Use " + g.lat + ", " + g.lon, () => { lat.value = String(g.lat); lon.value = String(g.lon); delete lat.dataset.llkeep; });
  btn("Keep " + typed.lat + ", " + typed.lon, () => { lat.dataset.llkeep = typed.lat + "," + typed.lon; });
}
// before a save: true when the two numbers can go as they are; else the question is shown and the save waits
function confirmSpot(lat, lon) {
  const a = Number(lat.value), o = Number(lon.value), pr = partner(lat);
  if (lat.value === "" || lon.value === "" || !pr) return true;
  const g = suggest(a, o);
  if (!g || lat.dataset.llkeep === a + "," + o) return true;
  ask(pr.box, lat, lon, g, {lat: a, lon: o});
  return false;
}
function onPaste(e) {
  const el = e.target;
  if (!el || !el.dataset || (el.dataset.ll !== "lat" && el.dataset.ll !== "lon")) return;
  const text = (e.clipboardData || root.clipboardData || {getData: () => ""}).getData("text");
  const r = parse(text), pr = partner(el);
  if (!pr) return;
  if (!r) {   // a single number pastes as usual; anything else would be dropped by the box without a word
    if (/^\s*[-+]?\d+(?:[.,]\d+)?\s*$/.test(text)) return;
    e.preventDefault();
    say(pr.box, "That isn’t a location we can read, so nothing was changed. Paste two numbers like 33.30, -108.45.", true);
    return;
  }
  e.preventDefault();
  const lat = el.dataset.ll === "lat" ? el : pr.other, lon = el.dataset.ll === "lon" ? el : pr.other;
  if (r.suggest) { lat.value = String(r.typed.lat); lon.value = String(r.typed.lon); ask(pr.box, lat, lon, r.suggest, r.typed); return; }
  if (r.error) { say(pr.box, r.error + " Nothing was changed.", true); return; }
  lat.value = String(r.lat); lon.value = String(r.lon);
  for (const x of [lat, lon]) x.dispatchEvent(new Event("input", {bubbles: true}));
  say(pr.box, HINT, false);
}
function hint() { return '<small class="note llhint">' + HINT.replace(/&/g, "&amp;").replace(/</g, "&lt;") + "</small>"; }
root.chfLatLon = {parse, hint, HINT, suggest, confirmSpot};
if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("paste", onPaste, true);
})(typeof window !== "undefined" ? window : globalThis);
