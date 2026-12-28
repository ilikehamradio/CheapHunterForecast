// The shared view: what a read-only share key opens in the web app. It is the owner's page (app.js in its guest
// mode), read-only: no Settings, no Teach, nothing that changes anything, only the tabs the key's scopes allow.
// This file is the glue: the key, the one fetch that sends it, the photos as blobs, the notices, signing out.
//
// Every request goes to a share route (access.SHARE_ROUTES; the server answers anything else with 403):
// api/v1/whoami, web/api/season (filtered to the key's cameras by the server: web.share_season), api/v1/forecast
// with the Forecast scope, and with the opt-in Photos permission (its warning accepted by the owner) the two image
// routes, /web/api/photos/{id} and its /thumb, for the photo ids the server listed for this key. The server checks
// each one against the key's cameras and strips the photo's hidden details.
//
// The key is kept in this browser's localStorage under its own slot (chf-guest), apart from the admin sign-in
// (an httpOnly cookie), and sent in the Authorization header with credentials: "omit", so the two never mix.
// Photos are fetched the same way, as blobs shown from object URLs: the key never goes in a URL. Everything loads
// when the page is opened (or the cameras are changed): nothing is polled or pushed afterward.
(function () {
"use strict";
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const SLOT = "chf-guest";
const store = {get(k) { try { return localStorage.getItem(SLOT + k); } catch (e) { return null; } },
  set(k, v) { try { localStorage.setItem(SLOT + k, v); } catch (e) { /* private mode */ } },
  drop(k) { try { localStorage.removeItem(SLOT + k); } catch (e) { /* private mode */ } }};
const PREFIX = "chs_";       // access.PREFIX: every share key starts with it, the admin access key never does
const GONE = "This share key was revoked or no longer works. Ask the person who shared it for a new one.";
// access.ACTIVITY_NOTICE, word for word (the app shows the same), every time activity is on screen
const ACTIVITY_NOTICE = "Some states restrict sharing recent game sightings or trail-camera data during hunting season. You're responsible for following your state's laws.";
// access.PHOTOS_NOTICE, word for word, on screen whenever the key includes photos
const PHOTOS_NOTICE = "Photos are shared with you for personal viewing only. Some states restrict using or sharing trail-camera photos for hunting: you're responsible for following your state's laws. Don't pass the photos or this key on.";
// access.SAVE_NOTICE, word for word, instead of it when the key may save photos (a Privileged key)
const SAVE_NOTICE = "Photos are shared with you for personal use only. Some states restrict using or sharing trail-camera photos for hunting: you're responsible for following your state's laws, and for who gets the photos you save. Don't pass this key on.";

// access.SAVE_LINE, word for word, by Save and Share in the Gallery
const SAVE_LINE = "For personal use. Before you share a photo, check your state's regulations and other people's privacy.";

class Gone extends Error {}
// the one request this page makes: the key in a header, never a cookie
async function ask(url, o) {
  const key = store.get("");
  if (!key) throw new Gone(GONE);
  return fetch(url, Object.assign({}, o, {credentials: "omit", headers: Object.assign({}, o && o.headers, {"Authorization": "Bearer " + key})}));
}
async function call(url) {
  const r = await ask(url);
  if (r.status === 401) throw new Gone(GONE);
  if (!r.ok) { let m = r.status + " " + r.statusText; try { const j = await r.json(); if (typeof j.detail === "string") m = j.detail; } catch (e) { /* not json */ }
    const e = new Error(m); e.status = r.status; throw e; }
  return r;
}
const get = path => call(path).then(r => r.json());
// a photo as an object URL, revoked when the page redraws or signs out
const URLS = [];
let gen = 0;                 // bumped by dropPhotos: a photo that comes in after it is dropped at once
function blob(url) {
  const g = gen;
  return call(url).then(r => r.blob()).then(b => { const u = URL.createObjectURL(b);
    if (g !== gen) { URL.revokeObjectURL(u); throw new Error("dropped"); }
    URLS.push(u); return u; });
}
function dropPhotos() { gen++; URLS.splice(0).forEach(u => URL.revokeObjectURL(u)); }

// Sign out (or a key that stopped working): forget the key and start the page afresh, so nothing of the shared
// view stays in it. The message shows under the sign-in box after the reload.
function signOut(msg) {
  store.drop(""); dropPhotos();
  try { sessionStorage.setItem(SLOT + "-msg", msg || ""); } catch (e) { /* private mode */ }
  history.replaceState(null, "", location.pathname + location.search);
  location.reload();
}

// The notice above the page (F20): one short box, always shown, with the state-law reminder; the full notices
// (read-only, what the key includes, the activity and photo notices word for word) behind More
function banners(me) {
  const can = s => (me.scopes || []).includes(s), pics = can("photos") || can("gallery");
  const what = [can("forecast") ? "the forecast" : "", can("activity") ? "the season’s activity" : ""].filter(Boolean).join(" and ") || "what the owner picked";
  return '<div class="banner gnote" role="note" id="gnote"><b>Shared with you · read-only.</b> Follow your state’s hunting and trail-camera laws'
      + (can("save") ? ", and check them before you share a photo." : pics ? "; don’t pass these photos on." : ".")
      + ' <button class="gmorebtn" type="button" id="gmore" aria-expanded="false" aria-controls="gfull">More</button>'
      + '<div class="gfull" id="gfull" hidden><p>Someone shared this view with you. It’s read-only: ' + what
      + (pics ? ", with photos" : ", never photos") + ". Follow your state’s laws on hunting, trail cameras and sharing game sightings."
      + " Forecasts and shooting times are estimates, not legal advice.</p>"
      + (can("activity") ? '<p id="gactnote">' + esc(ACTIVITY_NOTICE) + "</p>" : "")
      + (pics ? '<p class="gbad" id="gphotonote"><b>Shared photos.</b> ' + esc(can("save") ? SAVE_NOTICE : PHOTOS_NOTICE)
        + " The server removes each photo’s hidden details (GPS position, camera data)" + (can("people") ? ". Some photos may show people or vehicles: respect their privacy.</p>"
          : " and never shares photos with a person or vehicle in them.</p>") : "")
      + "</div></div>";
}
// More / Less on the notice (the page draws the notice again on each reload: one listener for all of them)
document.addEventListener("click", e => {
  const b = e.target.closest && e.target.closest("#gmore"), f = b && document.getElementById("gfull");
  if (!f) return;
  f.hidden = !f.hidden; b.setAttribute("aria-expanded", String(!f.hidden)); b.textContent = f.hidden ? "More" : "Less";
});

// ------------------------------------------------------------------ the hooks app.js uses
window.chfGuest = {
  isShareKey: t => String(t || "").trim().startsWith(PREFIX),
  // sign in with a share key: "" when it works (the page then starts afresh in the shared view), or the message
  async signIn(token) {
    store.set("", String(token).trim());
    try { const me = await get("api/v1/whoami"); if (me.role !== "share") { store.drop(""); return "That isn’t a share key."; } }
    catch (e) { store.drop(""); return e instanceof Gone ? "That share key doesn’t work: it may have been revoked. Ask the person who shared it for a new one." : e.message; }
    history.replaceState(null, "", location.pathname + location.search);
    location.reload(); return "";
  },
  // a share key remembered from before: open(ctx) runs the owner's page in guest mode (true); nothing remembered:
  // false. failed(error): the server couldn't be reached.
  resume(open, failed) {
    if (!store.get("")) return false;
    get("api/v1/whoami").then(me => {
      if (me.role !== "share") { signOut(""); return; }   // the admin access key belongs on the normal sign-in
      return open({me, get, blob, ask, dropPhotos, signOut, Gone, GONE, SAVE_LINE, photosNotice: (me.scopes || []).includes("save") ? SAVE_NOTICE : PHOTOS_NOTICE, banners: () => banners(me)});
    }).catch(e => { if (e instanceof Gone || e.status === 403) signOut(GONE); else failed(e); });
    return true;
  },
  forget() { store.drop(""); },
  // the message a sign-out left for the sign-in page, once
  message() { let m = ""; try { m = sessionStorage.getItem(SLOT + "-msg") || ""; sessionStorage.removeItem(SLOT + "-msg"); } catch (e) { /* private mode */ } return m; },
};
})();
