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
root.chfPlain = {urlMessage, GUIDE};
})(typeof window !== "undefined" ? window : globalThis);
