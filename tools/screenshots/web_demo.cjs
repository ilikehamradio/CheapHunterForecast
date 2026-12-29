// Made-up answers for states the demo server isn't in (web.cjs, storage.cjs), given inside the browser: nothing is
// downloaded, checked, moved or removed.
"use strict";
const mf = require("../../src/chforecast/models_manifest.json");

const modelsInstalled = (state = "ok") => ({ release: mf.release, title: mf.title, total_size: mf.files.reduce((a, f) => a + f.size, 0), installed: state === "ok",
  source: mf.base_url, hosts: mf.hosts, files: mf.files.map((f) => ({ ...f, url: mf.base_url.replace(/[^/]+$/, f.release || mf.release) + "/" + f.name, state, partial: 0 })),
  job: { state: "idle" }, detector_installed: state === "ok", classifier: state === "ok" ? "Classifier" : "Unclassified", models_dir: "/data/models",
  embedder: { id: "bioclip2", name: "BioCLIP 2" }, labels: { head: "starter", classified: state === "ok", own_model: false } });

// after a switch to BioCLIP 2: the notice, the background re-check half way, and an earlier run
const RECHECK = {
  job: { id: 2, job: "recheck:2", embed: true, phase: "below", below: 0.6, done: 1240, total: 3100, photos_total: 980, changed: 212, photos: 0, failed: 0, reason: "model", started_at: "2026-11-20T14:00:00", paused: false, minutes_left: 8 },
  notice: { from: "bioclip", to: "bioclip2", name: "BioCLIP 2", from_name: "BioCLIP", at: "2026-11-20T14:00:00" },
  below: 0.6, model: { id: "bioclip2", name: "BioCLIP 2" }, learns: true, runs: [{ job: "recheck:1", boxes: 36, photos: 21, at: "2026-11-12T19:40:00", undone: false }] };

const cam = (camera, photos) => ({ camera, name: camera, property: "Main property", photos, sd_card: false });
const syncResult = { state: "done", running: false, percent: null, total: 18840, checked: 18840, found: 18838, missing: 2, changed: 0, thumbs_total: 0, thumbs_done: 0, in_storage: 18850, new: 12, can_sync: true, sync: null,
  folders_more: 0, error: null, started_at: "2026-11-02T06:10:00", finished_at: "2026-11-02T06:11:00", missing_paths: ["Ridge cam/IMG_0412.JPG", "Ridge cam/IMG_0413.JPG"], changed_paths: [],
  folders: [{ folder: "Ridge cam", name: "Ridge cam", files: 12400, found: 12400, changed: 0, new: 0, cameras: { "Ridge cam": 12400 }, camera: "Ridge cam" },
    { folder: "Water hole", name: "Water hole", files: 6438, found: 6438, changed: 0, new: 0, cameras: { "Water hole": 6438 }, camera: "Water hole" },
    { folder: "WaterHole2", name: "WaterHole2", files: 12, found: 0, changed: 0, new: 12, cameras: {}, camera: "WaterHole2" }],
  cameras: [cam("Ridge cam", 12402), cam("Water hole", 6438)] };

// photos kept in the container's own layer: the server's words (storage.py)
const photosAtRisk = async (page) => {
  const text = "Your photos aren't on a lasting volume and will be lost when the server updates.", howto = "keep-your-photos-when-you-update";
  const patch = (url, change) => page.route(url, async (r) => { const res = await r.fetch(), j = await res.json(); change(j); await r.fulfill({ response: res, json: j }); });
  await patch("**/web/api/admin/storage", (j) => { j.drive = { ...(j.drive || {}), keeping: "layer", keeping_text: text, photos_here: true, uses_library: true, keeping_howto: howto }; });
  await patch("**/api/v1/status", (j) => { j.photos_at_risk = { message: text, fix: "Add a photos volume", howto, howto_title: "Keep your photos when you update" }; });
};

// the setup's models step: half way through a download, and ready
function setupModels(state) {
  const m = modelsInstalled(state === "ready" ? "ok" : "missing"), [a, b] = mf.files;
  if (state === "running") m.job = { state: "running", error: null, files: { [a.name]: { done: a.size, total: a.size, state: "installed" }, [b.name]: { done: Math.round(b.size * 0.3), total: b.size, state: "downloading" } } };
  return m;
}

module.exports = { setupModels, modelsInstalled, RECHECK, syncResult, photosAtRisk };
