// Saving and sharing photos from the Gallery (gallery.js, gallery-view.js). Save is the original file, as the camera made
// it. Share is a copy written again from the picture alone (no GPS, camera serial number or other hidden details), given
// to this device's own share menu, or saved when the browser has none. One photo at a time, never all in memory for a
// save; nothing goes anywhere but this browser.
"use strict";
(function (root) {
const G = "api/v1/gallery/";
// beside every Share, quietly (docs/legal-review-shared-photos.md)
const LAW = "Some states limit sharing trail-camera photos for hunting: check your state’s regulations.";
// how the pictures are asked for: the owner's sign-in cookie. The shared view (app.js guestGallery) puts its own here: the
// key in a header, never in an address. save: Save and Share are offered; notice: the line above the photos
const net = {guest: false, save: true, notice: "", fetch: (url, o) => fetch(url, Object.assign({credentials: "same-origin"}, o)), src: (img, url) => { img.src = url; }};
// g: {ask(url, options), gone(), save, notice, law}. Pictures are kept in this page's memory only
function asGuest(g) {
  const thumbs = [];
  Object.assign(net, {guest: true, save: g.save, notice: g.notice, fetch: g.ask});
  if (g.save) root.chfGallerySave.LAW = g.law;
  net.src = async (img, url) => {
    try {
      const r = await g.ask(url);
      if (r.status === 401) { g.gone(); return; }
      if (!r.ok) throw new Error("not this one");
      const b = await r.blob();
      if (!img.onload) return;                              // not wanted any more
      const u = URL.createObjectURL(b);
      if (/\/thumb$/.test(url)) { thumbs.push(u); if (thumbs.length > 1500) URL.revokeObjectURL(thumbs.shift()); }   // the open photo starts from its small one
      else img.addEventListener("load", () => setTimeout(() => URL.revokeObjectURL(u), 1e3), {once: true});
      img.src = u;
    } catch (e) { if (img.onerror) img.onerror(); }
  };
}
const num = (n, w) => n + " " + w + (n === 1 ? "" : "s");
// the file name the server gives (Content-Disposition), or null
function nameIn(head) {
  const star = /filename\*=utf-8''([^;]+)/i.exec(head || ""), plain = /filename="([^"]+)"/i.exec(head || "");
  try { return star ? decodeURIComponent(star[1]) : plain ? plain[1] : null; } catch (e) { return null; }
}
// "11 saved, 1 couldn't be: its file is damaged." in one line (why: the server's words for the first one that failed)
function said(done, failed, verb) {
  const why = failed.length ? String(failed[0].why || "").replace(/^This photo[’']s file/, failed.length === 1 ? "its file" : "a file") : "";
  if (!failed.length) return num(done, "photo") + " " + verb + ".";
  return (done ? done + " " + verb + ", " + failed.length : failed.length === 1 ? "The photo" : "All " + failed.length) + " couldn’t be" + (why ? ": " + why : ".");
}
if (!root.document) { root.chfGallerySave = {nameIn, said}; return; }

const ios = () => /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const probe = () => new File([new Uint8Array(3)], "photo.jpg", {type: "image/jpeg"});
const canShare = n => { try { return !!navigator.share && !!navigator.canShare && navigator.canShare({files: Array.from({length: n || 1}, probe)}); } catch (e) { return false; } };
const canCopy = () => !!(root.isSecureContext && navigator.clipboard && navigator.clipboard.write && root.ClipboardItem);
class Stopped extends Error {}

async function get(id, what, signal, host) {
  let r;
  try { r = await net.fetch(G + id + "/" + what, {signal, cache: what === "clean" ? "default" : "no-store"}); if (r.ok) return {blob: await r.blob(), name: nameIn(r.headers.get("Content-Disposition"))}; }
  catch (e) { if (signal && signal.aborted) throw new Stopped(); throw new Error("the server didn’t answer. Check your connection."); }
  if (r.status === 401) { host.signedOut(); throw new Stopped(); }
  let j = null; try { j = await r.json(); } catch (e) { /* not JSON */ }
  throw new Error((j && typeof j.detail === "string" && j.detail) || "the server answered " + r.status + ".");
}
function hand(blob, name) {                              // to the browser's downloads
  const a = document.createElement("a"), url = URL.createObjectURL(blob);
  a.href = url; a.download = name; a.rel = "noopener"; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60e3);
}
const nap = ms => new Promise(r => setTimeout(r, ms));
// each photo in turn: f(photo, number, signal); what failed is kept with why. Stop ends it after the one being read
async function each(list, host, words, f) {
  const ctl = new AbortController(), failed = []; let done = 0, stopped = false;
  const show = i => host.show({text: words + (list.length > 1 ? " " + (i + 1) + " of " + list.length + "…" : "…"), part: list.length > 1 ? i / list.length : null, stop: () => { stopped = true; ctl.abort(); }});
  for (let i = 0; i < list.length && !stopped; i++) {
    show(i);
    try { await f(list[i], i, ctl.signal); done++; }
    catch (e) { if (e instanceof Stopped) { stopped = true; break; } failed.push({p: list[i], why: e.message}); }
  }
  return {done, failed, stopped};
}

let running = null;
async function guard(host, f) { if (running) { root.chfToast.ok("Still busy with the last ones: one moment."); return; } running = f; try { await f(); } catch (e) { host.show({text: "That didn’t work: " + e.message, acts: [{name: "OK", run: () => host.close()}]}); } finally { running = null; } }

function save(list, host) { return guard(host, () => list.length > 1 && ios() ? zip(list, host) : saveEach(list, host, "original", 0)); }
async function saveEach(list, host, what, had, all) {
  all = all || list;
  const out = await each(list, host, "Saving", async (p, i, signal) => {
    const g = await get(p.id, what, signal, host);
    hand(g.blob, what === "clean" ? "trail-photo-" + (had + i + 1) + ".jpg" : g.name || "photo.jpg");
    if (list.length > 1) await nap(150);                  // browsers drop downloads started all at once
  });
  if (out.stopped && !out.done && !out.failed.length) { host.close(); return; }
  const done = had + out.done, acts = [];
  let text = out.stopped ? "Stopped. " + num(done, "photo") + " saved." : said(done, out.failed, "saved");
  if (out.failed.length) acts.push({name: "Try again", main: true, run: () => guard(host, () => saveEach(out.failed.map(x => x.p), host, what, done, all))});
  else if (!out.stopped) text += all.length > 1 ? " Not all there? Your browser may have blocked some." : ios() ? " It’s in Files, under Downloads." : " It’s in your downloads.";
  if (all.length > 1 && what === "original") acts.push({name: "Get one zip file", run: () => guard(host, () => zip(all, host))});
  acts.push({name: "Done", main: !out.failed.length, run: () => host.done()});
  host.show({text, acts});
}
// the originals as one zip, downloaded by the browser itself (it shows how far it is); the server names in it what it couldn't read
async function zip(list, host) {
  host.show({text: "Asking for one zip file…"});
  let r;
  if (net.guest) {                                        // the key goes in a header, so the page fetches it and hands it over
    try {
      r = await net.fetch(G + "zip", {method: "POST", ok: null, headers: {"Content-Type": "application/json"}, body: JSON.stringify({ids: list.map(p => p.id)})});
      if (r.status === 401) { host.signedOut(); return; }
      if (!r.ok) { const j = await r.json().catch(() => null); throw new Error(j && typeof j.detail === "string" ? j.detail : "the server answered " + r.status + "."); }
      hand(await r.blob(), "trail-photos.zip");
    } catch (e) { host.show({text: "No zip file: " + e.message, acts: [{name: "Try again", main: true, run: () => guard(host, () => zip(list, host))}, {name: "Close", run: () => host.close()}]}); return; }
    host.show({text: "Saved as trail-photos.zip. A photo that couldn’t be read is named in a list inside it.", acts: [{name: "Done", main: true, run: () => host.done()}]});
    return;
  }
  try { r = await root.chfToast.send(G + "zip/link", {method: "POST", body: {ids: list.map(p => p.id)}, ok: null, toast: false}); }
  catch (e) { if (e.status === 401) { host.signedOut(); return; } host.show({text: e.message, acts: [{name: "Try again", main: true, run: () => guard(host, () => zip(list, host))}, {name: "Close", run: () => host.close()}]}); return; }
  const a = document.createElement("a"); a.href = r.url.replace(/^\//, ""); a.download = "trail-photos.zip"; document.body.appendChild(a); a.click(); a.remove();
  host.show({text: "Your browser is downloading trail-photos.zip. A photo that couldn’t be read is named in a list inside it.", acts: [{name: "Done", main: true, run: () => host.done()}]});
}

function share(list, host) { return guard(host, () => canShare(list.length) ? shareFiles(list, host, []) : noMenu(list, host)); }
async function shareFiles(list, host, files) {
  const out = await each(list, host, "Getting ready to share", async (p, i, signal) => {
    const g = await get(p.id, "clean", signal, host);
    files.push(new File([g.blob], "trail-photo-" + (files.length + 1) + ".jpg", {type: "image/jpeg"}));
  });
  if (out.stopped) { host.close(); return; }
  if (out.failed.length) {                                // never left out without a word: the owner decides
    const acts = [{name: "Try again", main: true, run: () => guard(host, () => shareFiles(out.failed.map(x => x.p), host, files))}];
    if (files.length) acts.push({name: "Share the other" + (files.length === 1 ? "" : " " + files.length), run: () => menu(files, host)});
    acts.push({name: "Cancel", run: () => host.close()});
    host.show({text: said(files.length, out.failed, "ready"), acts});
    return;
  }
  await menu(files, host);
}
async function menu(files, host) {
  try { await navigator.share({files}); host.done(); }
  catch (e) {
    if (e.name === "AbortError") { host.close(); return; }                       // closed without picking an app
    // getting them ready took longer than a browser allows between the tap and the menu: one more tap
    if (e.name === "NotAllowedError") { host.show({text: num(files.length, "photo") + " ready.", acts: [{name: "Share now", main: true, run: () => menu(files, host)}, {name: "Cancel", run: () => host.close()}]}); return; }
    host.show({text: "This browser couldn’t share " + (files.length === 1 ? "it" : "them") + ".", acts: [{name: "Save " + (files.length === 1 ? "a copy" : "copies") + " to send", main: true, run: () => { files.forEach((f, i) => setTimeout(() => hand(f, f.name), i * 150)); host.done(); }}, {name: "Cancel", run: () => host.close()}]});
  }
}
// no share menu here: a home (http) address, or a browser without one. What works instead, never a dead button
function noMenu(list, host) {
  const one = list.length === 1, acts = [];
  if (one && canCopy()) acts.push({name: "Copy photo", main: true, run: () => guard(host, () => copy(list[0], host))});
  acts.push({name: one ? "Save a copy to send" : "Save copies to send", main: !acts.length, run: () => guard(host, () => saveEach(list, host, "clean", 0))});
  acts.push({name: "Cancel", run: () => host.close()});
  host.show({text: (root.isSecureContext ? "This browser has no share menu." : "The share menu needs a secure (https) address.") + " Without hidden details like GPS, you can:", acts});
}
async function copy(p, host) {
  const png = (async () => {
    const {blob} = await get(p.id, "clean", undefined, host), bmp = await createImageBitmap(blob), c = document.createElement("canvas");
    c.width = bmp.width; c.height = bmp.height; c.getContext("2d").drawImage(bmp, 0, 0); bmp.close();
    return new Promise((ok, no) => c.toBlob(b => b ? ok(b) : no(new Error("the picture couldn’t be copied")), "image/png"));
  })();
  host.show({text: "Copying…"});
  try { await navigator.clipboard.write([new root.ClipboardItem({"image/png": png})]); }
  catch (e) { host.show({text: "Couldn’t copy it here.", acts: [{name: "Save a copy to send", main: true, run: () => guard(host, () => saveEach([p], host, "clean", 0))}, {name: "Cancel", run: () => host.close()}]}); return; }
  host.show({text: "Copied. Paste it into a message.", acts: [{name: "Done", main: true, run: () => host.done()}]});
}
root.chfGallerySave = {save, share, nameIn, said, LAW, net, asGuest};
})(typeof window === "undefined" ? globalThis : window);
