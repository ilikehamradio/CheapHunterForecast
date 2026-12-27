// First-run setup wizard (the server side is setup_web.py and firstrun.py). Plain JS, no external requests.
// The first step proves this is the owner (the setup code, or the home network); the server then makes the admin
// token and signs this browser in, so every later step is an ordinary admin call.
(function () {
"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const ALL_STEPS = ["claim", "location", "tz", "url", "storage", "photos", "species", "models", "done"];
// what the photos step chose ("upload", "sd", "sftp", "source"): where Open my forecast lands
let AFTER = "";
const AFTER_HASH = {upload: "#upload", sd: "#settings/here", sftp: "#settings/here", source: "#settings/photos"};
let STEPS = ALL_STEPS.filter(s => s !== "storage");   // "storage" only on a Raspberry Pi or with a drive (loadInfo)
let INFO = null, cur = 0;

// through the toast helper (toast.js), with its toasts off: each step shows its error in its own alert line (#serr)
// and moves on to the next step when saved. The shared cards on some steps (models, restore, drive) toast as usual.
const api = (path, opts) => window.chfToast.send(path, {...(opts || {}), toast: false});

// enter: Enter in a text box presses the step's main button (only on steps whose boxes are all the step's own:
// not where a shared card with its own boxes and buttons is shown). Focus goes to the new step's heading, so a
// keyboard or screen-reader user starts at the top of the step, not at the top of the page.
function page(step, title, body, acts, enter) {
  const n = STEPS.indexOf(step);
  $("setup").innerHTML = '<div class="hero hero-sm">' + window.chfPlain.heroArt + '<p class="hero-brand">CheapHunter Forecast</p></div>'
    + (n > 0 ? '<div class="steps" aria-hidden="true">' + STEPS.slice(1).map((s, i) => "<i" + (i < n ? ' class="on"' : "") + "></i>").join("") + "</div>"
      + '<p class="stepno">Step ' + n + " of " + (STEPS.length - 1) + "</p>" : "")
    + (n === 0 ? '<h1 tabindex="-1">' : '<h2 tabindex="-1">') + esc(title) + (n === 0 ? "</h1>" : "</h2>") + body
    + '<div class="err" id="serr" role="alert"></div><div class="acts">' + (acts || "") + "</div>";
  $("setup").dataset.enter = enter ? "1" : "";
  window.scrollTo(0, 0);
  const code = $("scode");
  if (code && window.innerWidth > 640) code.focus();    // the setup code: ready to type
  else { const h = $("setup").querySelector("h1,h2"); if (h) h.focus({preventScroll: true}); }
}
// Enter in a text box: the step's main button, as if pressed (steps that opt in, see page)
function onEnter(e) {
  if (e.key !== "Enter" || e.isComposing || e.shiftKey || e.altKey || e.ctrlKey || e.metaKey || $("setup").dataset.enter !== "1") return;
  const el = e.target;
  if (!(el instanceof HTMLInputElement) || !["text", "url", "number", "search"].includes(el.type)) return;
  const b = $("setup").querySelector(".acts .btn.primary");
  e.preventDefault();
  if (b && !b.disabled) b.click();
}
const err = m => { $("serr").textContent = m || ""; };
const busy = (b, on) => { if (b) { b.disabled = on; } };
function go(step) { cur = STEPS.indexOf(step); ({location: stepLocation, tz: stepTz, url: stepUrl, storage: stepStorage, photos: stepPhotos, species: stepSpecies, models: stepModels, done: stepDone})[step](); }
const next = () => go(STEPS[cur + 1]);
const backBtn = () => '<button class="btn" type="button" id="sback">Back</button>';
function bindBack() { const b = $("sback"); if (b) b.onclick = () => go(STEPS[cur - 1]); }

// ------------------------------------------------------------------ 0: prove it's the owner
function stepClaim(st) {
  const code = new URLSearchParams(location.search).get("code") || "";
  const locked = st.locked_seconds > 0;
  let body = "<p>Let’s get your trail-camera server ready. It takes about two minutes.</p>";
  if (st.home_network && !code) {
    body += '<p class="ok">You’re on the same home network as the server, so you don’t need a setup code.</p>';
    page("claim", "Welcome to CheapHunter Forecast", body, '<button class="btn primary" type="button" id="sclaim">Set up this server</button>');
    $("sclaim").onclick = () => claim({});
    return;
  }
  body += "<p>Enter the setup code from your server" + (code ? " (it’s filled in from your link)" : "") + ".</p>"
    + '<label class="f" for="scode">Setup code</label><input id="scode" class="codein" type="text" autocomplete="one-time-code" autocapitalize="characters" spellcheck="false" maxlength="15" placeholder="XXX-XXX-XXX" value="' + esc(code) + '">'
    + '<p class="note">Where to find it: the setup link at the end of the installer’s output, or in the server’s log (<code>docker compose logs forecast</code>). It looks like <code>…/setup?code=XXX-XXX-XXX</code>. The code works once.</p>'
    + (st.home_network ? "" : '<p class="note">Setup without a code only works from a device on the server’s home network. ' + esc(st.why || "") + "</p>");
  page("claim", "Welcome to CheapHunter Forecast", body, '<button class="btn primary" type="button" id="sclaim"' + (locked ? " disabled" : "") + ">Continue</button>", true);
  if (locked) err("Too many wrong codes. Try again in " + Math.ceil(st.locked_seconds / 60) + " minutes.");
  const go2 = () => { const v = $("scode").value.trim(); if (!v) { err("Enter the setup code."); return; } claim({code: v}); };
  $("sclaim").onclick = go2;
}
async function claim(body) {
  const b = $("sclaim"); busy(b, true); err("");
  try { await api("web/api/setup/claim", {method: "POST", body, btn: b, ok: null}); }
  catch (e) { busy(b, false); err(e.message); return; }
  history.replaceState(null, "", "setup");            // the code is used up: keep it out of the address bar
  await loadInfo(); go("location");
}
async function loadInfo() { INFO = await api("web/api/setup/info");
  STEPS = ALL_STEPS.filter(s => s !== "storage" || (INFO.hardware && INFO.hardware.is_pi) || INFO.drive_present); }

// ------------------------------------------------------------------ 1: location
const round2 = x => Math.round(x * 100) / 100;
function stepLocation() {
  const geo = window.isSecureContext && navigator.geolocation;
  page("location", "Where are your cameras?",
    "<p><b>Needed for the forecast:</b> sunrise and sunset, shooting-light hours, the weather and the typical rut date for your area all come from it. Without it there’s no forecast for the coming week. A rough spot is fine: it’s rounded to about 1 km on this device, and to about 10 km before any weather request. It only goes to your own server.</p>"
    + (geo ? '<p><button class="btn" type="button" id="sgeo">📍 Use my location</button></p>' : "")
    + '<p class="note"><b>' + (geo ? "Not at the cameras?" : "How to find the two numbers:") + '</b> Open a maps app, press and hold your hunting spot, and copy the two numbers it shows (like 33.30, -108.45). Paste them into either box below: both fill in.</p>'
    + '<div class="two"><div><label class="f" for="slat">Latitude</label><input id="slat" data-ll="lat" type="text" inputmode="text" placeholder="e.g. 33.30" value="' + (INFO.lat == null ? "" : INFO.lat) + '"></div>'
    + '<div><label class="f" for="slon">Longitude</label><input id="slon" data-ll="lon" type="text" inputmode="text" placeholder="e.g. -108.45" value="' + (INFO.lon == null ? "" : INFO.lon) + '"></div></div>' + window.chfLatLon.hint()
    + '<p class="note">It’s saved for your first property too. Hunt more than one place? Each property gets its own location in Settings.</p>',
    // the first step after the claim: there's nothing to go back to
    '<button class="btn primary" type="button" id="snext">Save and continue</button>'
    + '<button class="skip" type="button" id="srestore">Moving from another server? Restore a backup instead</button>', true);
  $("srestore").onclick = stepRestore;
  if (geo) $("sgeo").onclick = () => { err(""); $("sgeo").disabled = true; $("sgeo").textContent = "Finding you…";
    navigator.geolocation.getCurrentPosition(p => { $("slat").value = round2(p.coords.latitude); $("slon").value = round2(p.coords.longitude); $("sgeo").disabled = false; $("sgeo").textContent = "📍 Use my location"; },
      e => { $("sgeo").disabled = false; $("sgeo").textContent = "📍 Use my location"; err(e.code === 1 ? "Location access was turned down. Type the numbers instead, or allow location for this page." : "Couldn’t get your location. Type the numbers instead."); },
      {enableHighAccuracy: false, timeout: 15000, maximumAge: 600000}); };
  $("snext").onclick = async () => {
    // both numbers typed or pasted into one box ("33.30, -108.45"): split them, as a paste does
    const one = !$("slat").value.trim() !== !$("slon").value.trim() && window.chfLatLon.parse($("slat").value.trim() || $("slon").value.trim());
    if (one && one.typed) { $("slat").value = one.typed.lat; $("slon").value = one.typed.lon; }
    if (one && one.lat != null) { $("slat").value = one.lat; $("slon").value = one.lon; }
    const a = $("slat").value.trim().replace(",", "."), o = $("slon").value.trim().replace(",", ".");
    // no skipping: every property needs a location (said with the reason, and how to get the numbers)
    if (!a && !o) { err("Add your location to go on: sunrise, sunset, the weather and the rut date come from it. Type the numbers, or press and hold your hunting spot in a maps app to copy them and paste them here."); $("slat").focus(); return; }
    const lat = Number(a), lon = Number(o);
    if (!a || !o || !isFinite(lat) || !isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) { err("Give both numbers: latitude between -90 and 90, longitude between -180 and 180."); return; }
    if (lat === 0 && lon === 0) { err("0, 0 is in the ocean, not where your cameras are. Type your spot’s numbers, or press and hold it in a maps app to copy them."); return; }
    // swapped numbers or a lost minus sign: ask first ("Did you mean …?" under the boxes), never save it silently
    if (!window.chfLatLon.confirmSpot($("slat"), $("slon"))) { err("Check the location above first."); return; }
    err("");
    // the server's location, and the first property's own (its typical rut date comes back with it: shown at the end)
    try { await api("web/api/admin/settings", {method: "PUT", body: {lat: round2(lat), lon: round2(lon)}, btn: $("snext"), ok: null});
      const p = await api("api/v1/properties/1", {method: "PATCH", body: {lat: round2(lat), lon: round2(lon)}, btn: $("snext"), ok: null});
      INFO.lat = round2(lat); INFO.lon = round2(lon); INFO.rut = p && p.rut; next(); } catch (e) { err(e.message); }
  };
}
// the first property's rut date on the last step: the words on the left, the date in the right-hand column
function rutLine() {
  const r = INFO.rut; if (!r) return "";
  const what = r.label.charAt(0).toUpperCase() + r.label.slice(1);
  return '<div class="rutline srut"><span><b>Rut peak.</b> ' + (r.peak ? esc(what) + ". Change it" : "No typical date for this area. Enter yours") + " in Settings → Cameras &amp; properties. Check your state’s regulations.</span>"
    + (r.peak_text ? '<b class="rutdate">' + esc(r.peak_text) + "</b>" : "") + "</div>";
}

// ------------------------------------------------------------------ instead of the steps: restore a backup
// Only after the claim: the restore is an ordinary admin call (Settings has the same card). The server restarts
// with the backup's settings, and its setup counts as finished.
function stepRestore() {
  page("restore", "Restore from a backup",
    '<div id="srestorebox" class="bkcard"></div>',
    '<button class="btn" type="button" id="sback2">Back to setup</button>');
  $("sback2").onclick = () => go("location");
  window.chfBackup.render($("srestorebox"), {setup: true});
}

// ------------------------------------------------------------------ 2: time zone
function stepTz() {
  let guess = ""; try { guess = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { /* old browser */ }
  const zones = INFO.zones, pick = INFO.tz_saved ? INFO.tz : INFO.tz_env || (zones.includes(guess) ? guess : INFO.tz);
  page("tz", "Your time zone",
    "<p>Photo times, sunrise and the forecast all use this time zone. " + (INFO.tz_env ? "It’s set on the server (TZ in .env)." : guess && pick === guess ? "We guessed it from this device." : "") + "</p>"
    + '<label class="f" for="stzq">Search</label><input id="stzq" type="text" placeholder="Type a city, e.g. Chicago" autocomplete="off">'
    + '<label class="f" for="stz">Time zone</label><select id="stz" size="6"></select>'
    + '<p class="note">Pick the zone where the cameras are. Changing it later in Settings works too: the weather is fetched again and the photos are sorted out by themselves.</p>',
    backBtn() + '<button class="btn primary" type="button" id="snext">Save and continue</button>', true);
  bindBack();
  const sel = $("stz"), fill = q => { q = q.toLowerCase().replace(/\s+/g, "_");
    const list = zones.filter(z => !q || z.toLowerCase().includes(q)), keep = sel.value || pick;
    sel.innerHTML = q ? list.slice(0, 400).map(z => '<option value="' + esc(z) + '"' + (z === keep ? " selected" : "") + ">" + esc(z.replace(/_/g, " ")) + "</option>").join("")
      : window.chfPlain.zoneOptions(zones, keep, esc);   // no search yet: the US zones first, by their usual names
    if (!sel.value && list.length) sel.value = list[0]; };
  fill(""); sel.value = pick;
  const o = sel.querySelector("option:checked"); if (o) o.scrollIntoView({block: "nearest"});
  $("stzq").oninput = e => fill(e.target.value.trim());
  $("snext").onclick = async () => { if (!sel.value) { err("Choose a time zone."); return; }
    try { if (sel.value !== INFO.tz || !INFO.tz_saved) await api("web/api/admin/settings", {method: "PUT", body: {tz: sel.value}, btn: $("snext"), ok: null}); INFO.tz = sel.value; INFO.tz_saved = true; next(); } catch (e) { err(e.message); } };
}

// ------------------------------------------------------------------ 3: public address
// Asked as "Where will your phone use it?": at home (the default; the home address this page is open on, or the
// one the server found for itself) or anywhere (a web address the owner set up, with the https warnings).
const HOME_RE = /^(10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|[^.]+\.local|[^.]+\.lan|[^.]+\.home\.arpa|[a-z0-9-]+)$/i;
const LOOP_RE = /^(localhost|127\.\d+\.\d+\.\d+|\[::1\]|.*\.localhost)$/i;
const hostOf = u => { try { return new URL(u).hostname; } catch (e) { return ""; } };
const isHome = h => !!h && !LOOP_RE.test(h) && HOME_RE.test(h);
function homeGuess() {
  if (INFO.public_url && isHome(hostOf(INFO.public_url))) return INFO.public_url;
  if (isHome(location.hostname)) return location.origin;
  const a = (INFO.home_addresses || [])[0];
  return a ? location.protocol + "//" + a + (location.port ? ":" + location.port : "") : "";
}
function stepUrl() {
  const saved = INFO.public_url || "", savedHost = hostOf(saved);
  const away = h => !!h && !LOOP_RE.test(h) && !isHome(h);
  const vals = {home: homeGuess(), anywhere: away(savedHost) ? saved : location.protocol === "https:" && away(location.hostname) ? location.origin : ""};
  let mode = away(savedHost) || (!saved && vals.anywhere) ? "anywhere" : "home", editing = !vals.home, t = null;
  const choice = (k, b, s) => '<button type="button" class="tile big choice" role="radio" data-where="' + k + '"><b>' + esc(b) + "</b><span>" + esc(s) + "</span></button>";
  page("url", "Where will your phone use it?",
    "<p>The CheapHunter app uses your server’s address to reach it, and it goes into the pairing QR code.</p>"
    + '<div class="choices" role="radiogroup" aria-label="Where will your phone use it?">'
    + choice("home", "Only at home, on my Wi-Fi", "Easiest. Your phone reaches the server when it’s on your home Wi-Fi.")
    + choice("anywhere", "Anywhere (I have a web address)", "For example https://forecast.example.com. The guide shows how.") + "</div>"
    + '<div id="swhere"></div>'
    + '<p class="note">Not sure? Pick “Only at home”. You can change it later.</p>',
    backBtn() + '<button class="btn primary" type="button" id="snext">Save and continue</button><button class="skip" type="button" id="sskip">Set it later</button>', true);
  const box = $("swhere");
  // the check runs a moment after typing; it's dropped if the step is gone by then (Save pressed right away)
  const check = async () => { const inp = $("surl"), warn = $("surlwarn"); if (!inp || !warn) return;
    const u = inp.value.trim(); if (!u) { warn.innerHTML = ""; return; }
    let c; try { c = await api("web/api/setup/check-url?url=" + encodeURIComponent(u)); } catch (e) { return; }
    if (!$("surlwarn") || !$("surl") || $("surl").value.trim() !== u) return;
    const m = c.problem || c.warning, w = m && window.chfPlain.urlMessage(m);
    // at home the mild "http:// isn't encrypted" note is said in plain words below; only real problems show here
    $("surlwarn").innerHTML = m && (mode === "anywhere" || c.problem || w.bad) ? '<p class="banner' + (c.problem || w.bad ? " bad" : "") + '">' + w.html + "</p>" : ""; };
  const draw = () => {
    document.querySelectorAll("#setup [data-where]").forEach(b => { const on = b.dataset.where === mode; b.classList.toggle("on", on); b.setAttribute("aria-checked", on ? "true" : "false"); });
    const v = vals[mode];
    const input = (label, ph) => '<label class="f" for="surl">' + label + '</label><input id="surl" type="url" inputmode="url" autocapitalize="off" spellcheck="false" placeholder="' + ph + '" value="' + esc(v) + '">';
    if (mode === "home") box.innerHTML = (editing
      ? input("Address on your Wi-Fi", "http://192.168.50.50:8911") + (vals.home ? "" : '<p class="note">We couldn’t find it from here. Your router’s list of devices shows this computer’s address.</p>')
      : '<p class="where">Your phone will use <b id="shomeaddr">' + esc(v) + '</b> <button class="linkbtn" type="button" id="sedit">Change</button></p>')
      + '<div id="surlwarn"></div><p class="note">Only on your home Wi-Fi. The connection there isn’t encrypted, so the app asks you to OK it once.</p>';
    else box.innerHTML = input("Your web address", "https://forecast.example.com") + '<div id="surlwarn"></div>'
      + '<p class="note">It should start with https://. To get one: <a href="howto#use-https-away-from-home" target="_blank" rel="noopener">use the app away from home</a> (your own reverse proxy, the built-in HTTPS or Tailscale). Never open the server’s port on your router.</p>';
    const inp = $("surl");
    if (inp) inp.oninput = () => { vals[mode] = inp.value; clearTimeout(t); t = setTimeout(check, 350); };
    if ($("sedit")) $("sedit").onclick = () => { editing = true; draw(); $("surl").focus(); };
    check();
  };
  document.querySelectorAll("#setup [data-where]").forEach(b => b.onclick = () => { if (mode === b.dataset.where) return; mode = b.dataset.where; err(""); draw(); });
  draw();
  const leave = () => { clearTimeout(t); t = null; };
  $("snext").onclick = async () => { const u = String(vals[mode] || "").trim().replace(/\/+$/, "");
    if (!u) { leave(); next(); return; }
    try { await api("web/api/admin/settings", {method: "PUT", body: {public_url: u}, btn: $("snext"), ok: null}); INFO.public_url = u; leave(); next(); } catch (e) { err(e.message); } };
  $("sskip").onclick = () => { leave(); next(); };
  $("sback").onclick = () => { leave(); go(STEPS[cur - 1]); };
}

// ------------------------------------------------------------------ on a Raspberry Pi: an external drive for photos
async function stepStorage() {
  const title = "Use an external drive for photos";
  page("storage", title, '<p class="spin">Looking for a drive…</p>', backBtn());
  bindBack();
  let d; try { d = await window.chfStorage.info(); } catch (e) { d = null; }
  if (STEPS[cur] !== "storage") return;
  if (!d) { page("storage", title, "<p>You can set this up later, in <b>Settings → Photos → Storage</b>.</p>", backBtn() + '<button class="btn primary" type="button" id="snext">Continue</button>'); bindBack(); $("snext").onclick = next; return; }
  const pi = d.hardware.is_pi, present = d.drive.present;
  page("storage", title,
    (pi ? "<p>This server is a <b>" + esc(d.hardware.model) + "</b>. Its own memory card is small and wears out, so photos are best kept on a USB stick or an external hard disk.</p>" : "")
    + '<div id="sdrive" class="stcard">' + window.chfStorage.driveHtml(d) + "</div>"
    + '<p class="note">Copying from SD cards and from your phone (SFTP) can be turned on later in Settings.</p>',
    backBtn() + '<button class="btn' + (present && !d.drive.uses_library ? "" : " primary") + '" type="button" id="snext">' + (present ? "Continue" : "Skip for now") + "</button>");
  bindBack();
  window.chfStorage.bindDrive($("sdrive"));
  $("snext").onclick = async () => { try { const i = await api("web/api/setup/info"); INFO.source = i.source; INFO.source_text = i.source_text; } catch (e) { /* keep */ } next(); };
}

// ------------------------------------------------------------------ 4: photos
async function stepPhotos() {
  const local = INFO.source.startsWith("local:");
  page("photos", "Your photos", '<p class="spin">Looking for photos…</p>', backBtn());
  bindBack();
  let t; try { t = await api("web/api/admin/sources/test", {method: "POST", body: {source: INFO.source}, ok: null, timeout: 300e3}); } catch (e) { t = {ok: false, error: e.message}; }
  if (STEPS[cur] !== "photos") return;
  const cams = t.ok ? Object.entries(t.cameras) : [];
  // no photos yet: the ways in, in plain words, easiest first; the Docker folder last, folded (it needs the stack edited)
  const ways = [["upload", "Upload them from this computer or phone", "Pick photos, or a whole SD card’s folder. They’re kept on this server. Right after setup: Upload photos."],
    ["sd", "Put the cameras’ SD cards into the server", "It copies new photos by itself (Settings → Photos → Keep photos on this server → SD-card import)."],
    ["sftp", "Copy them over your home network", "With any file-copy app on a phone or computer (Settings → Photos → Keep photos on this server → SFTP inbox)."],
    ["source", "They’re on a NAS or in the cloud", "Nextcloud, Google Drive, OneDrive, a storage bucket or your own NAS: connect it read-only (Settings → Photos → Photo source)."]];
  const how = "<p>How will you add your trail-camera photos? Pick one and finish setup: the page then opens where you do it. You can use more than one later.</p>"
    + '<div class="tiles setupways">' + ways.map(([k, t, b]) => '<button type="button" class="tile" data-way="' + k + '"><b>' + esc(t) + "</b><span>" + esc(b) + "</span></button>").join("") + "</div>"
    + '<p class="note">Cloud storage step by step: “Photos from cloud storage” in the <a href="https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/setup-guide.md#photos-from-cloud-storage" target="_blank" rel="noopener noreferrer">setup guide</a>.</p>'
    + '<details class="note"><summary>Advanced: a photo folder on this computer or NAS, added to Docker</summary>'
    + "<p>Add the folder to the container in your stack (one folder per camera inside it), then redeploy it (Portainer: Update the stack; a terminal: <code>docker compose up -d</code>):</p>"
    + "<pre>volumes:\n  - /path/to/your/photos:/photos:ro</pre></details>";
  let body;
  if (t.ok && t.photos) {
    body = "<p>Found <b>" + t.photos.toLocaleString() + " photos</b> in " + cams.length + " camera folder" + (cams.length === 1 ? "" : "s") + ":</p>"
      + '<ul class="cams">' + cams.map(([c, n]) => "<li><span>📷 " + esc(c) + "</span><span>" + n.toLocaleString() + "</span></li>").join("") + "</ul>"
      + "<p>Each folder becomes one camera. You can name the cameras and group them into properties later, in Settings.</p>"
      + '<p class="note">The server only reads your photos. It never changes or deletes them.</p>';
    page("photos", "Your photos", body, backBtn() + '<button class="btn primary" type="button" id="snext">Looks right</button>');
  } else {
    body = (local ? "<p>No photos here yet. That’s fine: this is where you choose how they’ll come in.</p>" + how
      : "<p>The server reads photos from <code>" + esc(INFO.source_text) + "</code>, but couldn’t list any" + (t.error ? ": " + esc(t.error) : ".") + "</p><p>You can fix it after this, in <b>Settings → Photos → Photo source</b>.</p>")
      + '<p class="note">That’s fine for now: the server checks for new photos every few minutes once it’s set up.</p>';
    page("photos", "Your photos", body, backBtn() + '<button class="btn primary" type="button" id="snext">Continue</button><button class="skip" type="button" id="sagain">Check again</button>');
    $("sagain").onclick = stepPhotos;
    document.querySelectorAll("#setup [data-way]").forEach(b => b.onclick = () => { AFTER = b.dataset.way; next(); });
  }
  bindBack(); $("snext").onclick = next;
}

// ------------------------------------------------------------------ 5: animals in the area
async function stepSpecies() {
  const title = "Which animals live where your cameras are?";
  page("species", title, '<p class="spin">Loading…</p>', backBtn());
  bindBack();
  let d; try { d = await api("web/api/admin/species"); } catch (e) { d = null; err(e.message); }
  if (STEPS[cur] !== "species") return;
  if (!d) { page("species", title, "<p>You can choose them later, in <b>Settings → Animals</b>.</p>", backBtn() + '<button class="btn primary" type="button" id="snext">Continue</button>'); bindBack(); $("snext").onclick = next; return; }
  page("species", title,
    "<p>Uncheck the animals that don’t live there. The species guesser then never picks them, so a raccoon at night can’t turn into a bear.</p>"
    + window.chfSpecies.html(d)
    + '<p class="note">Not sure? Leave it checked: a wrong label is easy to spot in the visit log, an animal turned off is counted as something else. You can change this later in Settings.</p>',
    backBtn() + '<button class="btn primary" type="button" id="snext">Save and continue</button>');
  bindBack();
  $("snext").onclick = async () => { const off = window.chfSpecies.off($("setup"));
    try { if (JSON.stringify(off) !== JSON.stringify(window.chfSpecies.offNow(d))) await api("web/api/admin/settings", {method: "PUT", body: {species_off: off}, btn: $("snext"), ok: null}); next(); } catch (e) { err(e.message); } };
}

// ------------------------------------------------------------------ 6: models
function stepModels() {
  page("models", "Animal detection", '<div id="smodels"></div><p class="note">Everything else (the forecast pages, settings, pairing the app) works already, so you can also do this later in <b>Settings → Advanced → Detection models</b>.</p>',
    backBtn() + '<button class="btn primary" type="button" id="snext">Continue</button>');
  bindBack(); $("snext").onclick = next;
  // until the models are there, the big Download button is the main action and Continue is "Skip for now"
  window.chfModels.render($("smodels"), {onChange: d => { const b = $("snext"); if (!b) return; const on = d.detector_installed || (d.job && d.job.state === "running");
    b.textContent = on ? "Continue" : "Skip for now"; b.classList.toggle("primary", !!on); }});
}

// ------------------------------------------------------------------ 7: done
async function stepDone() {
  let p; try { p = await api("web/api/pairing"); } catch (e) { p = {error: e.message}; }
  page("done", "You’re all set",
    "<p>Your server is set up, and this browser is signed in.</p>" + rutLine()
    // skipped the location: said once more here, with the way back (the forecast's banner says it too)
    + (INFO.lat == null ? '<p class="banner bad" id="snoloc"><b>No location yet:</b> the forecast has no sunrise, sunset, weather or week forecast until you set where your cameras are. <button class="btn" type="button" id="sgoloc">Set the location</button></p>' : "")
    + "<h3>Connect your phone</h3>"
    + (p.warning ? '<p class="banner' + (window.chfPlain.urlMessage(p.warning).bad ? " bad" : "") + '">' + window.chfPlain.urlMessage(p.warning).html + "</p>" : "")
    + (p.svg ? '<div class="qr">' + p.svg + '</div><p class="note">Open CheapHunter on your phone, tap <b>Forecast</b>, then <b>Scan the code</b>.</p>'
      + '<p class="note">Setting up on the phone itself? It can’t scan its own screen: copy a message to send to yourself, then in the app tap <b>Forecast</b>, then <b>Someone sent me a key</b>, and paste it. It holds your admin access key: send it to no one else.</p>'
      + '<div class="tokrow"><button class="btn" type="button" id="scopypair">Copy the message</button></div><p class="msg" id="scopypairmsg"></p><textarea id="spairtext" class="sharemsg" rows="3" readonly hidden aria-label="Message for your phone"></textarea>'
      : '<p class="note">No QR code yet: the server’s address isn’t set. Add it as <b>Public address</b> in <b>Settings → Connect your phone → Change the server’s address</b>, and the QR code appears there.</p>')
    + "<h3>Save your admin access key</h3>"
    + "<p>It’s the key to your server: it signs in other browsers and the app. Keep it somewhere safe, like a password manager, and don’t share it. (To let someone else see your forecast, make them a read-only share key in Settings instead.)</p>"
    + '<div class="tokrow"><code id="stok">••••••••••••••••</code><button class="btn" type="button" id="sshow">Show</button><button class="btn" type="button" id="scopy">Copy</button></div><p class="msg" id="scopymsg"></p>'
    + (p.token ? '<div class="keysave"><button class="btn primary" type="button" id="skeyfile">Save key as a file</button><button class="btn" type="button" id="skeyprint">Print it</button></div>'
      + '<label class="saved"><input type="checkbox" id="ssaved"> I saved my key somewhere safe</label>' : "")
    + '<p class="note">Forecasts are a guide, not a promise, and not legal advice: check your state’s regulations on seasons, legal shooting hours, baiting and trail cameras.</p>',
    '<button class="btn primary" type="button" id="snext">Open my forecast</button>');
  if ($("sgoloc")) $("sgoloc").onclick = () => go("location");
  const tok = p.token || "";
  const showTok = on => { $("stok").textContent = on ? tok : "••••••••••••••••"; $("sshow").textContent = on ? "Hide" : "Show"; return $("stok"); };
  $("sshow").onclick = () => showTok($("stok").textContent !== tok);
  window.chfPlain.copyButton($("scopy"), () => tok, () => showTok(true), $("scopymsg"));
  const pt = window.chfPlain.pairingText(p);
  if (pt && $("scopypair")) { $("spairtext").value = pt; window.chfPlain.copyButton($("scopypair"), () => pt, () => { $("spairtext").hidden = false; return $("spairtext"); }, $("scopypairmsg")); }
  // Open my forecast waits until the key is saved: the box checked, or the file or print used (all on this device)
  const gate = () => { const b = $("snext"); if (!b || !tok) return; const ok = $("ssaved").checked; b.disabled = !ok; b.title = ok ? "" : "Save your key first: Save key as a file, Print it, or check the box"; };
  if (tok) {
    const where = p.url || location.origin;
    const saved = () => { $("ssaved").checked = true; gate(); };
    $("ssaved").onchange = gate;
    $("skeyfile").onclick = () => { window.chfPlain.saveKeyFile(tok, where); saved(); };
    $("skeyprint").onclick = () => { window.chfPlain.printKey(tok, where); saved(); };
    gate();
  }
  $("snext").onclick = async () => { try { await api("web/api/setup/finish", {method: "POST", body: {}, btn: $("snext"), ok: null}); } catch (e) { /* the forecast opens anyway */ } location.href = "./" + (AFTER_HASH[AFTER] || ""); };
}

// ------------------------------------------------------------------ entry
function alreadySetUp() {
  page("claim", "This server is already set up", "<p>Sign in with its admin access key: you saved it at the end of setup. Lost it? A phone or computer that’s still signed in shows it under <b>Connect your phone → Type the address instead</b>; or see <a href=\"howto#find-a-lost-admin-token\">find a lost admin access key</a>.</p>",
    '<button class="btn primary" type="button" id="snext">Sign in</button>');
  $("snext").onclick = () => { location.href = "./"; };
}
async function check() {
  const onSetup = /\/setup\/?$/.test(location.pathname);
  let st; try { st = await api("web/api/setup/status"); } catch (e) { return false; }
  window.chfSetup.status = st;   // app.js: signed out (st.owner false) goes straight to sign-in, no refused requests
  if (!st.claimed) { show(); stepClaim(st); return true; }
  if (!onSetup) return false;
  show();
  if (!st.signed_in) { alreadySetUp(); return true; }
  try { await loadInfo(); } catch (e) { alreadySetUp(); return true; }
  go(INFO.finished ? "done" : "location");
  return true;
}
function show() { $("setup").onkeydown = onEnter; $("setup").hidden = false; $("login").hidden = true; $("app").hidden = true; document.title = "CheapHunter Forecast · Set up"; }
window.chfSetup = {check};
})();
