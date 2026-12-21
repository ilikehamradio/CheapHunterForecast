// Made-up answers for the folder picker, for the screenshots and the layout check: a folder on the server,
// /photos, with one wrapper folder "Trailcams" around two camera folders. Answered inside the browser; the demo
// server isn't asked, and nothing is saved (the final "Use as photo source" is never pressed).
const cam = (id, name, photos, date_folders = 0) => ({ id, name, photos, date_folders, loose: 0 });
// mixed: "Keep their results" can't be offered, two cameras on different properties would become one
const MIXED = (long) => ({ mixed: [{ camera: "main", from: [] }], reason: "Can't keep results: 'Creek stand" + long +
  "' (Home) and 'Ridge' (Lease" + long + ") would become one camera, and they belong to different properties. " +
  "Put them in separate camera folders, or switch without keeping results." });

async function routePicker(page, long = "", mixed = false) {
  const inner = [cam("creek_stand" + long, "Creek Stand" + long, 10230), cam("north_ridge", "North Ridge", 8610)];
  await page.route("**/web/api/admin/sources", async (r) => {
    const res = await r.fetch(), j = await res.json();
    j.local_base = "/photos";
    r.fulfill({ response: res, json: j });
  });
  await page.route("**/web/api/admin/sources/browse?*", (r) => {
    const path = new URL(r.request().url()).searchParams.get("path") || "";
    const dirs = path === "" ? ["Trailcams" + long] : path.startsWith("Trailcams") ? ["Creek stand" + long, "North ridge"] : [];
    r.fulfill({ json: { path, dirs, jpgs: 0 } });
  });
  await page.route("**/web/api/admin/sources/test", (r) => {
    const src = JSON.parse(r.request().postData()).source;
    if (src === "local:/photos") return r.fulfill({ json: { ok: true, photos: 18840, cameras: {}, cut: false,
      camera_list: [cam("Trailcams" + long, "Trailcams" + long, 18840)], change: null,
      wrapper: { folder: "Trailcams" + long, source: "local:/photos/Trailcams" + long, cameras: inner } } });
    r.fulfill({ json: { ok: true, photos: 18840, cameras: {}, cut: false, camera_list: inner, wrapper: null,
      change: { processed: 18840, found: 0, missing: 18840, new: 18840, cut: false, remap: { kind: "strip", folder: "Trailcams" + long, photos: 18840, processed: 18840,
        not_found: 0, clash: 0, cut: false, mixed: [], reason: null, ...(mixed ? MIXED(long) : {}) } } } });
  });
}

async function unroutePicker(page) {
  for (const u of ["**/web/api/admin/sources", "**/web/api/admin/sources/browse?*", "**/web/api/admin/sources/test"])
    await page.unroute(u);
}

module.exports = { routePicker, unroutePicker };
