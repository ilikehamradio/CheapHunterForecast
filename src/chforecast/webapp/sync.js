// "Sync photos with storage" (photosync.py): what Sync now would do with the owner's camera picks, in plain words.
// Pure functions of the check's details (GET web/api/admin/photos/check), so tests can run them in node.
(function (root) {
"use strict";
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const NEWCAM = "+new";
const folderCamName = f => f === "/" ? "Main camera" : f.replace(/_/g, " ").split(" ").map(w => w && w === w.toLowerCase() ? w[0].toUpperCase() + w.slice(1) : w).join(" ");
// what Sync now would do with the picks (folder -> camera id or NEWCAM) as they are: the server does the same (photosync.apply) and says what it did
function syncEffects(c, picks) {
  const known = new Set(c.cameras.map(x => x.camera)), targets = new Set();
  let moved = 0;
  const added = [];
  c.folders.forEach(f => {
    const v = picks[f.folder] || f.camera, cam = v === NEWCAM ? f.folder : v;
    targets.add(cam);
    if (!known.has(cam)) added.push(folderCamName(f.folder));
    Object.entries(f.cameras).forEach(([k, m]) => { if (k !== cam) moved += m; });
  });
  const gone = c.folders_more ? [] : c.cameras.filter(x => !targets.has(x.camera) && !x.sd_card).map(x => x.name);
  return {removed: c.missing, queued: c.new + c.changed, moved, added, gone};
}
function effectsHtml(e) {
  const li = [];
  if (e.removed) li.push(e.removed.toLocaleString() + " photos that are no longer in your storage are removed from the server, with their sightings.");
  if (e.queued) li.push(e.queued.toLocaleString() + " new or changed photos are added and checked for animals.");
  if (e.moved) li.push(e.moved.toLocaleString() + " photos move to another camera. Their results stay; nothing is checked again.");
  if (e.added.length) li.push("New cameras: " + e.added.map(esc).join(", ") + ".");
  if (e.gone.length) li.push("Cameras left with no photos are removed: " + e.gone.map(esc).join(", ") + ".");
  return li.length ? "<p><b>Sync now will do this:</b></p><ul>" + li.map(x => "<li>" + x + "</li>").join("") + "</ul>" : '<p class="note">Everything already matches: Sync now changes nothing.</p>';
}
root.chfSync = {NEWCAM, folderCamName, syncEffects, effectsHtml};
})(typeof window !== "undefined" ? window : globalThis);
