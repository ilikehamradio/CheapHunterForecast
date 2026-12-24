// Plain words for the server's address messages (pairing.py). The server's own wording is for the CLI and the log;
// the web app shows these instead. The http warning is never dropped: every plain-http message stays a warning, and
// the one for an address off the home network stays the strong one.
(function (root) {
"use strict";
const GUIDE = "https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/setup-guide.md#step-3-of-7-your-servers-address";
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const link = text => '<a href="' + GUIDE + '" target="_blank" rel="noopener noreferrer">' + text + "</a>";
// {text, html, bad}: text is plain (for alerts), html has the guide link, bad says it's the strong warning
function urlMessage(raw) {
  const s = String(raw == null ? "" : raw);
  const lo = s.match(/^PUBLIC_URL is this server's own name \((.*?)\):.*?reach it on(?:, like (.*?))?\.$/);
  if (lo) { const like = lo[2] ? " Try " + lo[2] + "." : "";
    const t = "Your phone can’t reach this address: " + lo[1] + " only works on the computer running the server. Use the address other devices on your home network reach it on." + like;
    return {bad: true, text: t, html: esc(t)}; }
  if (/^PUBLIC_URL is plain http:\/\/ on your home network/.test(s))
    return {bad: false, text: "Your server’s address starts with http://, so the connection isn’t encrypted. Fine at home; for use away from home, set up https (see the setup guide).",
      html: "Your server’s address starts with http://, so the connection isn’t encrypted. Fine at home; for use away from home, set up https (" + link("see the setup guide") + ")."};
  if (/^PUBLIC_URL is plain http:\/\//.test(s))
    return {bad: true, text: "Your server’s address starts with http:// and isn’t on your home network, so the connection isn’t encrypted: anyone along the way could read your access key and take control of this server. Set up https before you use it (see the setup guide).",
      html: "Your server’s address starts with http:// and isn’t on your home network, so the connection isn’t encrypted: anyone along the way could read your access key and take control of this server. Set up https before you use it (" + link("see the setup guide") + ")."};
  if (/^PUBLIC_URL is not set/.test(s))
    return {bad: true, text: "Your server’s address isn’t set yet. Use its https:// address (see the setup guide).",
      html: "Your server’s address isn’t set yet. Use its https:// address (" + link("see the setup guide") + ")."};
  if (/^PUBLIC_URL must be/.test(s))
    return {bad: true, text: "That isn’t a web address. It should start with https:// (or http://), like https://forecast.example.com.",
      html: "That isn’t a web address. It should start with https:// (or http://), like https://forecast.example.com."};
  const t = s.replace(/^PUBLIC_URL\b/, "The public address").replace(/\bPUBLIC_URL\b/g, "the public address");
  return {bad: /internet/.test(s), text: t, html: esc(t)};
}
// Copy text (a token, a message) to the clipboard without showing it. navigator.clipboard only exists on https (and
// localhost), so plain http falls back to a hidden textarea and execCommand("copy"). Resolves true when copied;
// false means the caller should show the text selected so it can be copied by hand. The text is never logged.
async function copyText(text) {
  const g = typeof window !== "undefined" ? window : globalThis;
  if (g.navigator && g.navigator.clipboard && g.isSecureContext !== false) {
    try { await g.navigator.clipboard.writeText(text); return true; } catch (e) { /* try the fallback */ }
  }
  if (typeof document === "undefined" || !document.execCommand) return false;
  const ta = document.createElement("textarea");
  ta.value = text; ta.setAttribute("readonly", ""); ta.setAttribute("aria-hidden", "true"); ta.tabIndex = -1;
  ta.style.cssText = "position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;pointer-events:none";
  document.body.appendChild(ta);
  let ok = false;
  try { ta.select(); ta.setSelectionRange(0, text.length); ok = document.execCommand("copy"); } catch (e) { ok = false; }
  ta.remove();
  return !!ok;
}
// select an element's text, for copying by hand
function selectText(el) {
  if (el.select) { el.focus(); el.select(); return; }
  const r = document.createRange(); r.selectNodeContents(el); const s = getSelection(); s.removeAllRanges(); s.addRange(r);
}
// A Copy button: copies getText() and says "Copied" for a moment. If copying isn't possible, reveal() shows the text
// (and returns the element holding it), which is selected, with plain words in msg saying to copy it by hand.
// msg is a polite live region, so a screen reader hears "Copied" too.
function copyButton(btn, getText, reveal, msg) {
  const label = btn.textContent;
  if (msg) { msg.setAttribute("role", "status"); msg.setAttribute("aria-live", "polite"); }
  btn.onclick = async () => {
    const ok = await copyText(getText());
    if (ok) {
      btn.textContent = "Copied ✓"; if (msg) { msg.className = "msg okmsg vh"; msg.textContent = "Copied to the clipboard."; }
      clearTimeout(btn._chfT); btn._chfT = setTimeout(() => { btn.textContent = label; if (msg && msg.classList.contains("vh")) msg.textContent = ""; }, 2000);
      return;
    }
    const el = reveal(); if (el) selectText(el);
    if (msg) { msg.className = "msg"; msg.textContent = "This browser wouldn’t copy it. It’s shown and selected: press Ctrl+C (or long-press → Copy)."; }
  };
}
// The page footer, the same for the admin report (app.js) and the shared view (guest.js): the Open-Meteo
// attribution (CC BY 4.0), the "your responsibility" line and the optional tip jar. lead is HTML, already escaped.
function footer(lead, method) {
  return lead + (method ? ' · <a href="' + method + '" data-test="foot-method">How it works</a>' : "") + " · <a href=\"https://open-meteo.com/\" rel=\"noopener\">Weather data by Open-Meteo.com</a>"
    + " (<a href=\"https://creativecommons.org/licenses/by/4.0/\" rel=\"noopener\">CC BY 4.0</a>)"
    + " · provided as is, without warranty: follow your state’s hunting, trail-camera and privacy laws (README: “Your responsibility”)"
    // optional tip jar: a plain link only (no Ko-fi widget, script, iframe or tracking parameters), opened in a new tab
    + "<br>Like CheapHunter? It’s free and always will be. If it helped you, <a href=\"https://ko-fi.com/cheaphunter\" target=\"_blank\" rel=\"noopener noreferrer\">tip whatever it was worth to you</a>."
    + " It keeps the updates coming. ☕ Tips are optional, aren’t tax-deductible, and don’t buy support or features. The software stays as is under the GPL.";
}
// The scenic header banner (index.html draws the art once, as #chf-art): the art for a banner, and its small line
// of facts in pieces that wrap whole (app.js, guest.js, setup.js). parts are plain text; empty ones are left out.
const heroArt = '<svg class="hero-art" aria-hidden="true" focusable="false"><use href="#chf-art"/></svg>';
function heroLine(parts) { return parts.filter(Boolean).map(t => "<span>" + esc(t) + "</span>").join(""); }
// what was just put in focus, brought on screen only if it isn't (under the sticky bars counts as off screen)
function showIfHidden(el) {
  const r = el.getBoundingClientRect(), bars = [...document.querySelectorAll("nav.tabs, #setnav")].reduce((y, b) => { const q = b.getBoundingClientRect();
    return getComputedStyle(b).position === "sticky" && q.width > innerWidth / 2 && q.top < innerHeight / 3 && q.bottom > 0 ? Math.max(y, q.bottom) : y; }, 0);
  if (r.top >= bars && r.bottom <= innerHeight) return;
  if (root.chfKeep) root.chfKeep.stop();
  window.scrollBy(0, r.top < bars ? r.top - bars - 8 : Math.min(r.top - bars - 8, r.bottom - innerHeight + 8));
}
// The Season log's day panel: the small heading over that day's photos, tying them to the day picked on the
// calendar. day is already worded by the page's own day formatter (app.js fmtDay: "Wed Dec 23", the server's
// wall-clock day, no ordinals). group is the animal picker's name ("All deer"), noun the same in a sentence ("deer").
// all: the All pill (every animal's visits that day); n: the visits shown; latest: the page picked this day itself
// (nothing clicked yet), the newest with a visit of the animal; none: the animal has no visits at all; photos: false
// for a share key without the photos scope; others: other animals' visits that day; cov: hours the camera ran.
// {head, note}: plain text, the caller escapes.
function dayCaption(o) {
  const what = o.photos ? "photos" : "visits", visits = n => n + " visit" + (n === 1 ? "" : "s");
  const count = o.all ? visits(o.n) + ", all animals" : o.group + " · " + visits(o.n);
  const noPhotos = o.photos ? "" : "Photos aren’t shared with this key.";
  const also = o.others ? "Other animals were spotted that day: pick All or one of them above to see their " + what + "."
    : o.cov ? "No other animals were spotted either." : "No camera was running that day.";
  const join = (...a) => a.filter(Boolean).join(" ");
  if (o.n && o.latest) return {head: "Latest day with " + o.noun + " visits: " + o.day + " · " + count,
    note: join("Pick a day on the calendar to see that day’s " + what + ".", noPhotos)};
  if (o.n) return {head: (o.photos ? "Photos from " : "Visits on ") + o.day + " · " + count, note: noPhotos};
  if (o.none) return {head: "No " + o.noun + " visits yet · showing the newest camera day, " + o.day, note: join(also, noPhotos)};
  return {head: "No " + o.noun + " " + what + " on " + o.day, note: join(also, noPhotos)};
}
// Time zones: the US ones first, by the names people use, then every zone. zoneOptions gives the <option>s (and
// <optgroup>s) for a <select>; a zone in both lists is marked selected in the first only.
const US_ZONES = [["America/New_York", "Eastern (New York)"], ["America/Chicago", "Central (Chicago)"],
  ["America/Denver", "Mountain (Denver)"], ["America/Phoenix", "Arizona (no daylight saving)"],
  ["America/Los_Angeles", "Pacific (Los Angeles)"], ["America/Anchorage", "Alaska"], ["Pacific/Honolulu", "Hawaii"]];
function zoneOptions(zones, selected, esc) {
  const us = US_ZONES.filter(([z]) => zones.includes(z));
  const inUs = us.some(([z]) => z === selected);
  const opt = (z, t, sel) => '<option value="' + esc(z) + '"' + (sel ? " selected" : "") + ">" + esc(t) + "</option>";
  return (us.length ? '<optgroup label="United States">' + us.map(([z, t]) => opt(z, t, z === selected)).join("") + "</optgroup>" : "")
    + '<optgroup label="All time zones">' + zones.map(z => opt(z, z.replace(/_/g, " "), !inUs && z === selected)).join("") + "</optgroup>";
}
// The admin pairing as text, for setting up on the same phone that has the app (a phone can't scan its own screen):
// steps, then the same data the QR code holds, which the app reads from a pasted message. null without a QR code.
function pairingText(p) {
  if (!p || !p.kind || !p.token || !p.url) return null;
  const d = {v: p.v, kind: p.kind, url: p.url, token: p.token, role: p.role || "admin"};
  if (p.fp) d.fp = p.fp;
  return "Pairing for my CheapHunter Forecast server. In the CheapHunter app, tap Forecast on the map's toolbar, tap the gear, "
    + "then paste this whole text under \"Or paste the key someone sent you\" and tap Pair. It holds the admin access key: "
    + "never send it to anyone.\n\n" + JSON.stringify(d);
}
root.chfPlain = {pairingText, US_ZONES, zoneOptions, urlMessage, dayCaption, showIfHidden, GUIDE, copyText, selectText, copyButton, footer, heroArt, heroLine};
})(typeof window !== "undefined" ? window : globalThis);
