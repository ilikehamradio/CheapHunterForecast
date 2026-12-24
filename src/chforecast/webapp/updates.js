// Check for new versions (server side: updates.py), the owner's only: the Updates card in Settings → Status and the
// "Version X is out" banner at the top of the report. Off by default. The server does the asking (once a day, to
// GitHub's releases API); this page only reads the answer from /api/v1/status, which share keys can't open, and the
// shared view (guest.js) never draws either. The banner's ✕ hides it in this browser until the next version.
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const api = (path, opts) => window.chfToast.send(path, opts);
const HOWTO = "howto#update-the-server", ABOUT = "howto#get-told-when-a-new-version-is-out";
const KEY = "chf-update-dismissed";
const EXPLAIN = "Once a day, the server asks GitHub for the newest version number. Nothing about you is sent.";
const RELEASES = "https://github.com/ilikehamradio/CheapHunterForecast/releases";
// only the project's own release pages are linked, whatever the server was told
const notes = st => (st.release_url && st.release_url.startsWith(RELEASES + "/")) ? st.release_url : RELEASES;
const dismissed = v => { try { return localStorage.getItem(KEY) === v; } catch (e) { return false; } };
const dismiss = v => { try { localStorage.setItem(KEY, v); } catch (e) { /* private window: shown again next time */ } };
const outLine = st => "<b>Version " + esc(st.latest_version) + " is out</b> (you have " + esc(st.version) + ").";
const links = (st, cls) => ' <a class="' + cls + '" href="' + HOWTO + '" data-test="update-howto">How to update</a>'
  + ' <a href="' + esc(notes(st)) + '" target="_blank" rel="noopener noreferrer" data-test="update-notes">Release notes</a>';

// the banner: only with the check on, a newer version found, and not dismissed for that version
function banner(st) {
  if (!st || !st.update_check || !st.update_available || !st.latest_version || dismissed(st.latest_version)) return "";
  return '<div class="banner updban" id="updban" data-test="update-banner"><span class="updtext">' + outLine(st) + links(st, "btn bannerbtn") + "</span>"
    + '<button class="updx" type="button" id="updx" aria-label="Hide until the next version" title="Hide until the next version">✕</button></div>';
}
function bindBanner(root, st, redraw) {
  const x = root.querySelector("#updx");
  if (x) x.onclick = () => { dismiss(st.latest_version); redraw(); };
}

// the Updates card: the switch, what it found, and the way to the update steps (always there, on or off)
function card(el, st, opts) {
  if (!el) return;
  const on = !!st.update_check, when = st.checked_at ? opts.longTime(st.checked_at) : "";
  let found = "";
  if (on && st.update_available) found = '<p class="banner" data-test="update-found">' + outLine(st) + links(st, "btn bannerbtn") + "</p>";
  else if (on && st.latest_version) found = '<p class="note" data-test="update-none">You have the newest version (' + esc(st.version) + "). Last checked " + esc(when) + ".</p>";
  else if (on) found = '<p class="note" data-test="update-none">Not checked yet: the first check runs within a few minutes. Without internet, it keeps trying quietly.</p>';
  el.innerHTML = '<div class="row"><label class="ck"><input type="checkbox" id="updon"' + (on ? " checked" : "") + "> Check for new versions</label></div>"
    + '<p class="note">' + esc(EXPLAIN) + ' Off by default. <a href="' + ABOUT + '">More about this</a></p>' + found
    + (on && st.update_available ? "" : '<p class="note">This server: version ' + esc(st.version) + '. <a href="' + HOWTO + '">How to update the server</a></p>');
  el.querySelector("#updon").onchange = async e => {
    const want = e.target.checked;
    try {
      await api("web/api/admin/settings", {method: "PUT", body: {update_check: want}, btn: e.target, ok: want ? "Check for new versions: on" : "Check for new versions: off"});
      if (opts.onChange) await opts.onChange();
    } catch (err) { e.target.checked = !want; }
  };
}

window.chfUpdates = {banner, bindBanner, card, EXPLAIN, HOWTO};
})();
