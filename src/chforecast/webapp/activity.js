// "Is it working?": the live status block of the Photo source card and the page banner's progress, in plain words,
// from /api/v1/status `activity` (progress.py). Pure functions of that object, so tests can run them in node.
(function (root) {
"use strict";
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const n = x => (x || 0).toLocaleString("en-US");
// a rough length of time: "under a minute", "12 min", "2 h 10 min", "3 days 4 h"
function dur(s) {
  if (s == null) return "";
  if (s < 60) return "under a minute";
  const m = Math.ceil(s / 60);
  if (m < 60) return m + " min";
  const h = Math.floor(m / 60), r = m % 60;
  if (h < 48) return h + " h" + (r ? " " + r + " min" : "");
  const d = Math.floor(h / 24);
  return d + " days" + (h % 24 ? " " + (h % 24) + " h" : "");
}
const ago = s => s == null ? "not yet" : s < 60 ? "just now" : dur(s) + " ago";
const inTime = s => s == null ? "" : s < 60 ? "in under a minute" : "in " + dur(s);
const about = s => s < 60 ? dur(s) : "about " + dur(s);     // never "about under a minute"
const left = (eta, known) => eta != null ? about(eta) + " left" : known === false ? "" : "working out time left…";
const rate = r => r == null ? "" : "≈" + (r >= 10 ? Math.round(r) : r) + "/min";
// the main line: what the server is doing right now
function headline(a, sourceText) {
  const src = sourceText || "your photo source";
  const p = a.pass, c = a.copy;
  switch (a.phase) {
    case "paused": return "Paused: " + (a.paused_reason || "the photo source is paused.");
    case "copying": return "Copying photos: " + n(c.done) + (c.total != null ? " of " + n(c.total) : "") + (c.eta_seconds != null ? " (" + left(c.eta_seconds) + ")" : "");
    case "waiting_models": return "Waiting for Animal spotting: " + n(a.counts.waiting) + " photos wait until the models are downloaded.";
    case "spotting": return "Spotting animals: " + n(p.done) + " of " + n(p.total) + " (" + left(a.eta_seconds) + ")";
    case "starting": return n(a.counts.waiting) + " photos waiting: spotting animals starts in a moment.";
    case "looking": return "Looking for new photos on " + src + "…";
    case "error": return "Couldn’t check " + src + " for new photos. It tries again " + (inTime(a.next_check_in_s) || "soon") + ".";
    default: return a.last_check ? "Up to date: checked " + ago(a.last_check_ago_s) + (a.next_check_in_s != null ? ", next check " + inTime(a.next_check_in_s) : "") + "."
      : "Up to date. The first check for photos hasn’t finished yet.";
  }
}
function bar(pct, label) {
  return '<div class="pbar" role="progressbar" aria-label="' + esc(label) + '" aria-valuemin="0" aria-valuemax="100"' + (pct == null ? "" : ' aria-valuenow="' + pct + '"') + '><i style="width:' + (pct == null ? 3 : Math.max(pct, 1)) + '%"></i></div>';
}
// "Sync photos with storage" (photocheck.py, photosync.py): the running line, and the plain summary after
const CHECK_RUNNING = ["listing", "comparing", "thumbnails", "syncing"];
function checkLine(c) {
  switch (c && c.state) {
    case "listing": return "Checking storage: listing it (names and sizes only, no photo is downloaded)…";
    case "comparing": return "Checking storage: " + n(c.checked) + " of " + n(c.total) + " photos";
    case "thumbnails": return "Making thumbnails ahead: " + n(c.thumbs_done) + " of " + n(c.thumbs_total) + " (slowly, to go easy on the photo source)";
    case "syncing": return "Syncing photos with storage…";
    default: return "";
  }
}
function checkSummary(c) {
  if (!c || c.state === "idle" || CHECK_RUNNING.includes(c.state)) return "";
  const counts = n(c.in_storage) + " photos in storage: " + n(c.found) + " already here, " + n(c.new) + " new, " + n(c.changed) + " changed size · " + n(c.missing) + " here but no longer in storage";
  if (c.state === "done") return "Storage checked. " + counts + (c.thumbs_done ? " · " + n(c.thumbs_done) + " thumbnails made ahead" : "");
  if (c.state === "synced") {
    const r = c.sync || {}, cams = (r.cameras_removed || []).length;
    return "Synced: " + n(r.removed || 0) + " removed, " + n(r.queued || 0) + " added to be checked for animals, " + n(r.moved || 0) + " moved to another camera"
      + (cams ? " · " + n(cams) + (cams === 1 ? " camera" : " cameras") + " with no photos left removed" : "");
  }
  if (c.state === "cancelled") return "Cancelled. " + (c.checked ? n(c.checked) + " of " + n(c.total) + " photos checked. Nothing was changed." : "No photos were checked.");
  return "Couldn’t finish: " + (c.error || "it stopped.");
}
// every background job running now (progress.active_jobs), one line each: phase, X of Y, time left, speed
function jobLine(j) {
  const known = j.total != null;
  return j.label + (known ? ": " + n(j.done) + " of " + n(j.total) + (j.note ? " (" + j.note + ")" : "")
      + (j.eta_seconds != null ? " · " + left(j.eta_seconds) : j.done < j.total ? " · " + left(null) : "")
      + (j.rate_per_min != null ? " (" + rate(j.rate_per_min) + ")" : "")
    : (j.note ? ": " + j.note : "") + "…");
}
const jobLines = a => (a && a.jobs || []).map(j => ({text: jobLine(j), pct: j.total != null ? j.percent : null, kind: j.kind, cancel: j.cancel}));
function jobsHtml(list) {
  return list.map(j => '<div class="job"><p class="srcnow busy"><b>' + esc(j.text) + "</b></p>" + bar(j.pct, j.text)
    + (j.cancel ? '<div class="row"><button class="btn" type="button" data-jobcancel="' + esc(j.cancel) + '">Cancel</button></div>' : "") + "</div>").join("");
}
// the card's live block (HTML)
function html(a, sourceText) {
  if (!a) return "";
  const busy = ["copying", "spotting", "looking", "starting"].includes(a.phase);
  const cls = a.phase === "error" || a.phase === "paused" ? "err" : "";
  let h = '<p class="srcnow' + (busy ? " busy" : "") + '"><b class="' + cls + '">' + esc(headline(a, sourceText)) + "</b></p>";
  if (a.phase === "copying") h += bar(a.copy.percent, "Copying photos");
  else if (a.phase === "spotting") h += bar(a.pass.percent, "Spotting animals");
  const c = a.counts;
  h += '<dl class="kv"><dt>Photos</dt><dd>' + n(c.done) + " done · " + n(c.waiting) + " waiting · " + n(c.failed) + " failed</dd>";
  if (a.phase === "spotting") h += "<dt>Speed</dt><dd>" + (a.rate_per_min != null ? esc(String(a.rate_per_min >= 10 ? Math.round(a.rate_per_min) : a.rate_per_min)) + " photos a minute" : "measuring…") + "</dd>"
    + "<dt>Time left</dt><dd>" + esc(a.eta_seconds != null ? about(a.eta_seconds) + " (rough)" : "working out…") + "</dd>";
  const said = a.phase === "idle" && a.last_check;   // the headline already says when
  if (!said) h += "<dt>Last check</dt><dd>" + esc(a.checking ? "checking now…" : ago(a.last_check_ago_s)) + "</dd>";
  if (!said && !a.checking && a.next_check_in_s != null && a.phase !== "paused") h += "<dt>Next check</dt><dd>" + esc(inTime(a.next_check_in_s)) + "</dd>";
  if (a.last_pass && a.phase === "idle") h += "<dt>Last run</dt><dd>" + n(a.last_pass.photos) + " photos in " + esc(dur(a.last_pass.seconds)) + "</dd>";
  if (a.error && a.phase !== "paused") h += '<dt>Problem</dt><dd class="err">' + esc(plainError(a.error)) + "</dd>";
  h += "</dl>";
  // the other jobs running at the same time (the headline above already shows the one its phase names)
  let said1 = false;
  h += jobsHtml(jobLines(a).filter(j => { if (!said1 && j.kind === a.phase && ["spotting", "copying"].includes(j.kind)) { said1 = true; return false; } return true; }));
  if (a.phase === "waiting_models") h += '<p class="note">Photos are kept and wait in line: nothing is lost. They are checked as soon as Animal spotting is installed.</p>'
    + '<div class="row"><button class="btn primary" type="button" data-jump="mdcard">Go to Download models</button></div>';
  return h;
}
// a source error in plain words; the server's own text follows as the detail
function plainError(e) {
  const s = String(e || "");
  const why = /timed? ?out|timeout/i.test(s) ? "The photo storage didn’t answer in time."
    : /refused|unreachable|no route|name or service|resolve|getaddrinfo|network/i.test(s) ? "The server couldn’t reach the photo storage. Is it switched on and on the network?"
    : /permission|denied|forbidden|401|403|auth/i.test(s) ? "The photo storage turned the server away. Its password or sign-in may have changed."
    : /no such file|not found|doesn.t exist|directory not found|404/i.test(s) ? "The photo folder wasn’t found. Was it moved or renamed?"
    : "Reading the photo storage failed.";
  return why + " Details: " + s;
}
// the page banner while photos wait: {text, pct} (pct null: no bar)
function banner(a) {
  if (!a || !a.counts.waiting) return null;
  let t = n(a.counts.waiting) + " photos waiting";
  if (a.phase === "spotting") t += " · " + left(a.eta_seconds) + (a.rate_per_min != null ? " (" + rate(a.rate_per_min) + ")" : "");
  else if (a.phase === "paused") t += " · paused: " + (a.paused_reason || "the photo source is paused.");
  else if (a.phase === "copying") t += " · copying photos first";
  else t += " · " + left(null);
  return {text: t + ". The page updates as they finish.", pct: a.phase === "spotting" ? a.pass.percent : null};
}
root.chfActivity = {dur, headline, html, banner, plainError, checkLine, checkSummary, CHECK_RUNNING, jobLine, jobLines};
})(typeof window !== "undefined" ? window : globalThis);
