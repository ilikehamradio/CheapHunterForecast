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
  if (/^PUBLIC_URL is plain http:\/\/ on your home network/.test(s))
    return {bad: false, text: "Your server’s address starts with http://, so the connection isn’t encrypted. Fine at home; for use away from home, set up https (see the setup guide).",
      html: "Your server’s address starts with http://, so the connection isn’t encrypted. Fine at home; for use away from home, set up https (" + link("see the setup guide") + ")."};
  if (/^PUBLIC_URL is plain http:\/\//.test(s))
    return {bad: true, text: "Your server’s address starts with http:// and isn’t on your home network, so the connection isn’t encrypted: anyone along the way could read your token and take control of this server. Set up https before you use it (see the setup guide).",
      html: "Your server’s address starts with http:// and isn’t on your home network, so the connection isn’t encrypted: anyone along the way could read your token and take control of this server. Set up https before you use it (" + link("see the setup guide") + ")."};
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
root.chfPlain = {urlMessage, GUIDE, copyText, selectText, copyButton};
})(typeof window !== "undefined" ? window : globalThis);
