// Made-up storages for Settings → Photos → Folders & cameras (folders.js), answered inside the browser: a photo
// library on this server, a NAS share over SMB and an S3 bucket that isn't answering. Generic names only (example
// hosts, made-up folders); nothing is sent to the server, and nothing it holds changes. Used by layout.cjs (the
// layout check) and shoot.cjs (the docs screenshot).

const CAMERAS = [
  { camera: "creek", name: "Creek bottom", property: "Main property", photos: 1204, sd_card: false },
  { camera: "cam08", name: "Cam08", property: "Main property", photos: 752, sd_card: false },
  { camera: "main", name: "Main camera", property: "Main property", photos: 96, sd_card: false },
  { camera: "ridge", name: "Ridge cam", property: "Main property", photos: 13212, sd_card: false },
  { camera: "water", name: "Water hole", property: "Main property", photos: 6438, sd_card: false },
];
const f = (short, folder, photos, camera, extra = {}) => ({
  folder, top: folder === "/", name: folder === "/" ? "Photos at the top and in dated folders" : folder,
  place: short + " › " + (folder === "/" ? "top folder" : folder), photos, read: true, camera,
  camera_exists: CAMERAS.some((c) => c.camera === camera), new_camera_name: folder.replace(/_/g, " ").replace(/\b\w/g, (x) => x.toUpperCase()),
  in_storage: true, new: false, ...extra,
});
const base = { enabled: true, error: null, down_since: null, folders_more: 0, listed: true, list_error: null };

function overview() {
  return {
    storages: [
      { ...base, id: 1, kind: "library", short: "This server", where: "On this server", name: "Photo library",
        detail: "the USB drive or this server's own disk", default: false, state: "ok", last_ok: "2026-10-03T15:40:00",
        photos: 908, writable: true, spec: "local:/drive/CheapHunter/photos",
        folders: [f("This server", "ridge", 812, "ridge"), f("This server", "/", 96, "main")] },
      { ...base, id: 2, kind: "smb", short: "NAS", where: "On your NAS (SMB)", name: "Windows / NAS share (SMB)",
        detail: "nas.example.lan · folder trailcam", default: true, state: "ok", last_ok: "2026-10-03T15:38:00",
        photos: 18850, writable: true, spec: "rclone:nas:trailcam",
        folders: [f("NAS", "Food plot", 0, "Food plot", { new: true }), f("NAS", "Old cards", 0, "Old cards", { read: false }),
          f("NAS", "Ridge cam", 12400, "ridge"), f("NAS", "Water hole", 6438, "water"),
          f("NAS", "WaterHole2", 12, "WaterHole2"),
          f("NAS", "/", 0, null, { waiting: true, read: false, camera_exists: false, name: "Loose photos at the top" })] },
      { ...base, id: 3, kind: "s3", short: "Wasabi", where: "On Wasabi (S3)", name: "Wasabi",
        detail: "bucket trailcam-photos", default: false, state: "down", last_ok: "2026-10-03T15:05:00",
        down_since: "2026-10-03T15:12:00", error: "couldn't list the photos: connection timed out", photos: 1956,
        writable: true, spec: "rclone:wasabi:trailcam-photos", listed: false,
        folders: [f("Wasabi", "cam07", 1204, "creek"), f("Wasabi", "cam08", 752, "cam08")] },
    ],
    cameras: CAMERAS, show_default: true, default: 2, default_note: null, imports_waiting: null,
    library: { spec: "local:/drive/CheapHunter/photos", added: true },
  };
}

async function routeFolders(page, opts = {}) {
  const ov = overview();
  if (opts.note) ov.default_note = { message: "The default storage is now On this server: On your NAS (SMB) was stopped. New SD-card imports, SFTP-inbox photos and uploads go there.", to_id: 1 };
  await page.route("**/web/api/admin/folders**", (r) => {
    if (r.request().method() === "GET") return r.fulfill({ contentType: "application/json", body: JSON.stringify(ov) });
    return r.fulfill({ contentType: "application/json", body: JSON.stringify({ moved: 12, cameras_added: ["Back forty"], cameras_removed: [], read_on: 0, read_off: 0, overview: ov }) });
  });
  await page.route("**/web/api/admin/storages/**", (r) => r.fulfill({ contentType: "application/json", body: JSON.stringify({ overview: ov, default_note: null }) }));
  // the Photo source card says "3 storages at once" and offers them for Sync
  await page.route("**/web/api/admin/sources", async (r) => {
    try {
      const res = await r.fetch(), j = await res.json();
      j.storages = ov.storages;
      return await r.fulfill({ response: res, contentType: "application/json", body: JSON.stringify(j) });
    } catch (e) { /* the page closed meanwhile (a reload after Save) */ }
  });
}

// picks like an owner would make them: WaterHole2 goes to Water hole, Food plot gets a new camera "Back forty"
async function makePicks(page) {
  const row = (place) => page.locator(`.fcrow:has(select[aria-label="Camera for ${place}"])`);
  await row("NAS › WaterHole2").locator("select").selectOption("water");
  await row("NAS › Food plot").locator("select").selectOption("+new");
  await row("NAS › Food plot").locator("input[data-name]").fill("Back forty");
}

module.exports = { routeFolders, makePicks, overview };
