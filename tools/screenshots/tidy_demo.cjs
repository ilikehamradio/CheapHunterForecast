// Made-up storages for the "tidy the top" offer in Settings → Photos & storage → Folders & cameras (folders.js, tidy.py),
// answered inside the browser: a photo library on this server, and a NAS share (or a read-only Google Drive
// sign-in) with loose photos at its top. Generic names only (example hosts, made-up folders and counts); nothing is
// sent to the server, and nothing it holds changes. Used by web.cjs. The write warning and the read-only words
// are the server's own (shoot.sh reads them from the code: TIDY_WARNING, TIDY_READONLY).

const CAMERAS = [
  { camera: "creek", name: "Creek bottom", property: "Main property", photos: 1204, sd_card: false },
  { camera: "ridge", name: "Ridge cam", property: "Main property", photos: 13212, sd_card: false },
  { camera: "water", name: "Water hole", property: "Main property", photos: 6438, sd_card: false },
];
const f = (short, folder, photos, camera, extra = {}) => ({
  folder, top: folder === "/", name: folder === "/" ? "Photos at the top and in dated folders" : folder,
  place: short + " › " + (folder === "/" ? "top folder" : folder), photos, read: true, camera,
  camera_exists: CAMERAS.some((c) => c.camera === camera), new_camera_name: folder, in_storage: true, new: false, ...extra,
});
const base = { enabled: true, error: null, down_since: null, folders_more: 0, listed: true, list_error: null, top_there: true };
const SCAN = { photos: 214, videos: 12, bytes: 812e6, loose: 12, dated: ["2026-11-03", "2026-11-10"], card: ["DCIM"], other_files: 3,
  first: "2026-11-03", last: "2026-11-12", cut: false, error: null, scanned_at: "2026-12-22T09:40:00" };
const waitingTop = (short) => f(short, "/", 0, null, { waiting: true, read: false, camera_exists: false, name: "Loose photos at the top", new_camera_name: "Main camera" });

function overview(state) {
  const warning = JSON.parse(process.env.TIDY_WARNING || "null");
  const lib = { ...base, id: 1, kind: "library", short: "This server", where: "On this server", name: "Photo library",
    detail: "this server's own disk", default: false, state: "ok", last_ok: "2026-12-22T09:38:00", photos: 812,
    writable: true, top_there: false, tidy: { scan: null, scanning: false, dismissed: false, job: null, writable: true },
    folders: [f("This server", "ridge", 812, "ridge")] };
  const tidy = { scan: SCAN, scanning: false, dismissed: false, job: null, writable: true, problem: null, accepted: false,
    warning, default_folder: "Unsorted 2026-12-22" };
  const nasFolders = [f("NAS", "Creek bottom", 1204, "creek"), f("NAS", "Water hole", 6438, "water"), waitingTop("NAS")];
  let nas = { ...base, id: 2, kind: "smb", short: "NAS", where: "On your NAS (SMB)", name: "Windows / NAS share (SMB)",
    detail: "nas.example.lan · folder trailcam", default: true, state: "ok", last_ok: "2026-12-22T09:39:00",
    photos: 7642, writable: true, tidy, folders: nasFolders };
  const job = { id: 1, storage: 2, folder: "Unsorted 2026-12-22", camera: "Unsorted 2026-12-22", error: null,
    created_at: "2026-12-22T09:41:00", total: 226, videos: 12, bytes_total: 812e6, failures: [] };
  if (state === "progress") nas.tidy = { ...tidy, accepted: true, warning: null, job: { ...job, state: "running", done: 87, videos_done: 0, skipped: 0, failed: 0, left: 139, finished_at: null, bytes_done: 208e6 } };
  if (state === "done") {
    nas.tidy = { ...tidy, scan: { ...SCAN, photos: 0, videos: 0 }, accepted: true, warning: null, job: { ...job, state: "done", done: 223, videos_done: 12, skipped: 1, failed: 2, left: 0,
      finished_at: "2026-12-22T09:52:00", bytes_done: 812e6, failures: [
        { path: "DCIM/100MEDIA/IMG_0412.JPG", error: "Couldn't move it: the storage didn't answer in time. It's still where it was." },
        { path: "2026-11-10/IMG_0090.JPG", error: "The copy didn't match the original, so the original was kept where it was." }] } };
    nas.folders = [f("NAS", "Creek bottom", 1204, "creek"), f("NAS", "Unsorted 2026-12-22", 211, "Unsorted 2026-12-22", { camera_exists: true }),
      f("NAS", "Water hole", 6438, "water"), waitingTop("NAS")];
  }
  if (state === "readonly") {
    nas = { ...base, id: 2, kind: "drive", short: "Google Drive", where: "On Google Drive", name: "Google Drive",
      detail: "folder Trail cams · read-only", default: false, state: "ok", last_ok: "2026-12-22T09:39:00", photos: 7642,
      writable: false, tidy: { ...tidy, writable: false, warning: null, problem: process.env.TIDY_READONLY },
      folders: [f("Google Drive", "Creek bottom", 1204, "creek"), f("Google Drive", "Water hole", 6438, "water"), waitingTop("Google Drive")] };
    lib.default = true;
  }
  const cams = state === "done" ? [...CAMERAS, { camera: "Unsorted 2026-12-22", name: "Unsorted 2026-12-22", property: "Main property", photos: 211, sd_card: false }] : CAMERAS;
  return { storages: [lib, nas], cameras: cams, show_default: true, default: state === "readonly" ? 1 : 2, default_note: null,
    imports_waiting: null, library: { spec: "local:/drive/CheapHunter/photos", added: true } };
}

async function routeTidy(page, state) {
  const ov = overview(state);
  await page.route("**/web/api/admin/folders**", (r) => r.fulfill({ contentType: "application/json", body: JSON.stringify(ov) }));
  await page.route("**/web/api/admin/storages/**", (r) => {
    const nas = ov.storages[1];
    if (/\/tidy$/.test(new URL(r.request().url()).pathname)) return r.fulfill({ contentType: "application/json", body: JSON.stringify({ ...nas.tidy, storage: 2, cameras: ov.cameras }) });
    return r.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ detail: "Not in the screenshots: nothing is moved." }) });
  });
  await page.route("**/web/api/admin/sources", async (r) => {
    try {
      const res = await r.fetch(), j = await res.json();
      j.storages = ov.storages;
      return await r.fulfill({ response: res, contentType: "application/json", body: JSON.stringify(j) });
    } catch (e) { /* the page closed meanwhile */ }
  });
}

module.exports = { routeTidy, overview };
