"""Admin routes of the web app: server settings and connecting the photo source. Every route needs the admin
token (share keys get 403). Nothing here returns an rclone token, password or key, and a malformed request to the
photo-source and backup routes gets a 400 that doesn't echo what was sent (validation_handler), not FastAPI's 422
that would. Backup and restore (backup.py) are here too: a download, and an upload that is checked, then put in
place by a clean restart.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import re
import secrets
import threading
from collections import Counter
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask
from pydantic import Field, field_validator

from .body import Body
from . import backup, db, fcmodel, firstrun, folders, hostkey, merge, model_download, models, pairing, photocheck, places, \
    providers, reroot, settings_store, sharelink, species, storages, tidy
from .connect import OAUTH, REVOKE, ConnectError, Rclone, browse_local, check_name, choices, clean_path, link_name, \
    source_problem, source_text
from .sources import camera_of, camera_summary, open_source, root_relation, wrapper_folder

log = logging.getLogger(__name__)
LOCAL_BASE = Path("/photos")
SOURCES_PREFIX = "/web/api/admin/sources"
QUIET_PREFIXES = (SOURCES_PREFIX, "/web/api/admin/backup", "/web/api/admin/restore", "/web/api/admin/merge")
MAX_UPLOAD = 2 * 1024 ** 3                  # a restore upload (a backup without models is far smaller)
MIN_PASSWORD = 8
RUN = secrets.token_hex(8)       # this run of the server, in /api/v1/health: another one after a restart (the pages wait for it after a restore)
CONFIRM = "replace-everything"              # the restore's X-Restore-Confirm header: the web app's big confirm


# pydantic's words for the common mistakes, in plain ones (the rest keep pydantic's message)
PLAIN_ERRORS = {"int_parsing": "should be a whole number", "int_from_float": "should be a whole number",
                "float_parsing": "should be a number", "bool_parsing": "should be true or false",
                "missing": "is missing", "json_invalid": "isn't valid JSON", "string_too_long": "is too long",
                "string_too_short": "can't be empty", "string_pattern_mismatch": "isn't in the right form",
                "list_type": "should be a list", "int_type": "should be a whole number", "float_type": "should be a number",
                "string_type": "should be text"}


# the settings by the names their boxes have on the page, not the server's own ("Visit gap (min) should be 180 or less")
FIELD_NAMES = {"poll_minutes": "Check for new photos every (min)", "visit_gap_minutes": "Visit gap (min)",
               "min_animal_conf": "Minimum animal confidence", "repeat_filter": "Ignore repeat detections",
               "photo_reads": "Photos read at once",
               "thumb_warmup": "Background thumbnails", "thumb_warmup_mb_s": "Background thumbnails speed (MB/s)",
               "recheck_below": "Which photos are checked again", "public_url": "Public address", "tz": "Time zone",
               "camera_clock": "Clock for new cameras", "weather_enabled": "Use the weather forecast",
               "species_off": "Animals in your area", "season_opener": "Deer season opens", "rut_peak": "Peak of the rut"}
# a number outside its range: the limit in plain words, not pydantic's "Input should be less than or equal to 90"
RANGE_ERRORS = {"less_than_equal": "should be {} or less", "greater_than_equal": "should be {} or more",
                "less_than": "should be less than {}", "greater_than": "should be more than {}"}
RANGE_KEYS = {"less_than_equal": "le", "greater_than_equal": "ge", "less_than": "lt", "greater_than": "gt"}
LATLON_RANGE = "Latitude goes from -90 to 90 and longitude from -180 to 180. Check the numbers."


def _range_words(e: dict) -> str | None:
    t = e.get("type")
    if t == "finite_number":
        return "should be an ordinary number"
    if t not in RANGE_ERRORS:
        return None
    limit = (e.get("ctx") or {}).get(RANGE_KEYS[t])
    if limit is None:
        return "is out of range"
    if isinstance(limit, float) and limit.is_integer():
        limit = int(limit)
    return RANGE_ERRORS[t].format(limit)


def plain_errors(errors) -> str:
    """One plain line from pydantic's error list: "days: should be a whole number". Never the value that was sent
    (it could be a password), and each problem once."""
    out = []
    for e in errors:
        where = ".".join(str(x) for x in e.get("loc", ())[1:]) or "body"
        msg = PLAIN_ERRORS.get(e.get("type")) or _range_words(e) \
            or str(e.get("msg", "invalid")).removeprefix("Value error, ")
        line = f"{FIELD_NAMES.get(where, where)}: {msg}"
        if e.get("type") in RANGE_ERRORS and where.rsplit(".", 1)[-1] in ("lat", "lon"):
            line = LATLON_RANGE          # what to enter, as the web page says it
        if line not in out:
            out.append(line)
    return "; ".join(out)[:500]


async def validation_handler(request: Request, exc: RequestValidationError):
    """FastAPI's 422 quotes the input back, which could be a password, as a list only a programmer can read: answer
    with one plain line, where and what only. The photo-source and backup routes answer 400, the rest 422."""
    return JSONResponse({"detail": plain_errors(exc.errors())},
                        status_code=400 if request.url.path.startswith(QUIET_PREFIXES) else 422)


OVERFLOW = "A number in this request is too big. Check it and try again."
_HUGE_ID = re.compile(r"/[0-9]{19,}(/|$)")


async def overflow_handler(request: Request, exc: OverflowError):
    """A number too big for the database (an id like 99999999999999999999 in the address or the body) or for a
    date: a plain answer, never a 500. An id in the address that no item can have is simply not found."""
    if _HUGE_ID.search(request.url.path):
        return JSONResponse({"detail": "Not found: nothing has that number."}, status_code=404)
    return JSONResponse({"detail": OVERFLOW}, status_code=422)


def _check_source(v):
    if v is not None and not (v.startswith("local:/") or v.startswith("rclone:")):
        raise ValueError("must start with local:/ or rclone:")
    return v


class SettingsPatch(Body):
    source: str | None = Field(None, max_length=500)
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    tz: str | None = Field(None, max_length=64)
    public_url: str | None = Field(None, max_length=300)
    poll_minutes: int | None = Field(None, ge=1, le=1440)
    visit_gap_minutes: int | None = Field(None, ge=1, le=180)
    min_animal_conf: float | None = Field(None, ge=0.05, le=0.95)
    recheck_below: float | None = Field(None, ge=0.3, le=1.0)
    repeat_filter: bool | None = None
    species_off: list[str] | None = Field(None, max_length=64)
    camera_clock: str | None = Field(None, pattern="^(local|always_dst|always_std)$")
    weather_enabled: bool | None = None
    photo_reads: int | None = Field(None, ge=0, le=16)        # 0: automatic
    thumb_warmup: bool | None = None
    thumb_warmup_mb_s: float | None = Field(None, ge=0, le=100)  # 0: automatic
    update_check: bool | None = None
    season_opener: str | None = Field(None, max_length=10)    # month-day ("11-15"); "" clears it
    rut_peak: str | None = Field(None, max_length=10)

    @field_validator("season_opener", "rut_peak")
    @classmethod
    def _season_date(cls, v):
        if v is None or not v.strip():
            return None if v is None else ""
        md = fcmodel.md_text(v)
        if not md:
            raise ValueError("a month and day, like 11-15")
        return md

    @field_validator("source")
    @classmethod
    def _source(cls, v):
        return _check_source(v)

    @field_validator("species_off")
    @classmethod
    def _species(cls, v):
        if v is None:
            return v
        bad = [x for x in v if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", x)]
        if bad:
            raise ValueError("species are class names like bear or elk")
        if set(v) & set(models.ALWAYS_ON):
            raise ValueError("deer (buck, doe, fawn) and 'not an animal' can't be turned off")
        return v

    @field_validator("tz")
    @classmethod
    def _tz(cls, v):
        if v is not None and v not in firstrun.zones():
            raise ValueError("not a time zone this server knows, e.g. America/Chicago")
        return v

    @field_validator("public_url")
    @classmethod
    def _url(cls, v):
        v = v.strip().rstrip("/") if v else v
        if v and pairing.url_problem(v):      # http is accepted, with a warning (settings_out)
            raise ValueError(pairing.INVALID)
        return v


class OAuthStart(Body):
    provider: str
    name: str = Field("", max_length=32)
    client_id: str = Field("", max_length=300)
    client_secret: str = ""         # length checked in the route: a 422 would echo the value back
    replace: str = Field("", max_length=32)   # a saved sign-in of this service to sign in again (Change)


class OAuthFinish(Body):
    url: str = Field(..., max_length=4000)


class NewRemote(Body):
    provider: str
    name: str = Field("", max_length=32)
    fields: dict = Field(default_factory=dict)      # checked by providers.build, never echoed


class EditRemote(Body):
    provider: str
    fields: dict = Field(default_factory=dict)      # checked by providers.build, never echoed; blank secret: keep it
    clear: list[str] = Field(default_factory=list, max_length=10)   # saved secrets to remove


class LinkCheck(Body):
    url: str                                         # length checked in sharelink: a 422 would echo it


class LinkAdd(Body):
    url: str
    password: str = ""
    accept: bool = False
    disclaimer_version: int = 0
    plain_ok: bool = False


class LinkPassword(Body):
    name: str = Field(..., max_length=32)
    password: str = ""                               # checked in connect.set_link_password, never echoed


class LinkChange(Body):
    name: str = Field(..., max_length=32)
    url: str = ""                                    # blank: keep the link, change only its password
    password: str = ""
    accept: bool = False                             # a new link: its warning accepted again
    disclaimer_version: int = 0
    plain_ok: bool = False


class LinkAccept(Body):
    name: str = Field(..., max_length=32)
    accept: bool = False
    disclaimer_version: int = 0


class HostKeyCheck(Body):
    host: str
    port: int | str = 22


class ModelsDownload(Body):
    replace: bool = False       # also replace model files that aren't the release's (your own export, or damaged)


class BackupMake(Body):
    password: str = ""          # empty: not protected. Length checked in the route, never echoed


class MergeApply(Body):
    id: str = Field(..., pattern="^[0-9a-f]{32}$")
    add_unseen: bool = False


class PhotoCheck(Body):
    prebuild: bool = True
    storage: int | None = None        # which storage to check (Folders & cameras); none: the default storage


class FolderPick(Body):
    storage: int
    folder: str = Field(..., min_length=1, max_length=255)
    read: bool = True
    camera: str | None = Field(None, max_length=64)      # a camera there now; none: the one named like the folder
    new_name: str | None = Field(None, max_length=64)    # a new camera with this name


class FolderPicks(Body):
    folders: list[FolderPick] = Field(..., max_length=2000)


class StorageAdd(Body):
    source: str = Field(..., max_length=500)
    default: bool = False


class StorageRemove(Body):
    photos: str = Field("keep", pattern="^(keep|remove)$")


class TidyStart(Body):
    folder: str = Field(..., min_length=1, max_length=200)
    camera: str | None = Field(None, max_length=64)       # a camera there now; none: a new one (new_name)
    new_name: str | None = Field(None, max_length=64)
    warning: dict | None = None                          # {accept: true, version}: the write warning, accepted
    existing: bool = False                               # folder is a camera folder there now: they join its camera


class TidyResume(Body):
    warning: dict | None = None


class CopiesDelete(Body):
    ids: list[int] = Field(min_length=1, max_length=20)      # a few at a time: the page shows how far it is
    warning: dict | None = None


class PhotoSync(Body):
    cameras: dict[str, str] = Field(default_factory=dict, max_length=5000)   # folder -> camera id, or "+new"
    remove_all: bool = False


class SourceTest(Body):
    source: str = Field(..., max_length=500)


class SourceUse(Body):
    source: str = Field(..., max_length=500)
    remap: bool = False         # move the photos already known to their paths in the new folder (reroot.py)

    @field_validator("source")
    @classmethod
    def _source(cls, v):
        return _check_source(v)


def router(service, admin) -> APIRouter:
    s = service.settings
    rc = Rclone(s.data_dir)
    r = APIRouter(prefix="/web/api/admin", tags=["web app admin"], dependencies=[Depends(admin)])

    def fail(e: Exception):
        raise HTTPException(400, str(e))

    def settings_out():
        env = service.env_settings
        over = settings_store.load(service.reader())
        lat, lon, src = places.default_location(service.reader(), s)
        return {"values": settings_store.snapshot(s), "env": settings_store.snapshot(env),
                # the location properties without their own use (admin only): the one saved here, else the middle
                # of the camera spots ("cameras": the Location card says so), else none
                "location_used": {"source": src, "lat": None if lat is None else round(lat, 2),
                                  "lon": None if lon is None else round(lon, 2)},
                "overridden": sorted(over), "env_names": settings_store.EDITABLE, "tz": s.tz,
                "warnings": {"public_url": pairing.url_warning(s.public_url), "env": env.env_problems},
                "recount": {"pending": service.recount_pending,
                            "last": json.loads(db.get_meta(service.reader(), "last_recount") or "null")}}

    @r.get("/timezones")
    def timezones():
        return firstrun.zones()

    @r.get("/settings")
    def get_settings():
        return settings_out()

    def need_link_ack(spec: str):
        """A share link needs its warning accepted, and only supported connections are read (connect.problem):
        refused here, not just hidden in the web app."""
        p = source_problem(spec, s.data_dir)
        if p:
            raise HTTPException(400, p["message"])
        name = link_name(spec)
        if name and not sharelink.ack_ok(service.link_ack(name)):
            raise HTTPException(400, "this photo source is a public share link: read and accept its warning in "
                                     "Settings → Photos & storage first")

    @r.put("/settings")
    def put_settings(body: SettingsPatch):
        changes = body.model_dump(exclude_unset=True)
        for k in ("public_url", "season_opener", "rut_peak"):
            if k in changes and changes[k] is None:
                changes[k] = ""                  # null clears it, like ""
        empty = sorted(k for k, v in changes.items() if v is None and k not in ("lat", "lon"))
        if empty:
            raise HTTPException(422, f"{empty[0]} can't be empty: pick a value, or use Reset to go back to the "
                                     "default.")
        if changes.get("source"):
            need_link_ack(changes["source"])
        if ("lat" in changes) != ("lon" in changes) or (changes.get("lat") is None) != (changes.get("lon") is None):
            raise HTTPException(422, "Give both the latitude and the longitude, or leave both empty.")
        if changes.get("lat") == 0 and changes.get("lon") == 0:
            # what an empty GPS or a blank form gives: in the ocean, never a hunting spot
            raise HTTPException(422, "0, 0 is in the ocean, not where your cameras are. Type your spot's numbers, "
                                     "or press and hold it in a maps app to copy them.")
        if "tz" in changes and not changes["tz"]:
            raise HTTPException(422, "choose a time zone")
        if changes.get("source"):
            try:
                open_source(changes["source"], s.data_dir)
            except Exception as e:
                fail(e)
        service.update_settings(changes)
        return settings_out()

    @r.get("/species")
    def get_species():
        """The "which animals live where your cameras are" checklist (species.py). Saved with PUT /settings
        {"species_off": [...]}: the server then relabels the stored boxes and recounts."""
        out = species.choices(species.head_classes(service.classifier, s), s.species_off)
        return {**out, "overridden": "species_off" in settings_store.load(service.reader()),
                "classified": hasattr(service.classifier, "raw_head"),
                "reclassify_pending": service.reclassify_pending, "last_reclassify": service.last_reclassify}

    @r.post("/recount")
    def start_recount():
        """Recount sightings and visits from the stored detections, on the worker thread (recount.py)."""
        service.request_recount()
        return settings_out()

    @r.delete("/settings/{key}")
    def reset_setting(key: str):
        if key not in settings_store.EDITABLE:
            raise HTTPException(404, "not an editable setting")
        service.reset_setting(key)
        return settings_out()

    # ---------------------------------------------------------------- models (model_download.py)
    def models_out(verify: bool = False):
        dl = service.downloader
        if not dl.running:
            service.maybe_reload_models()          # a finished download, or files copied in by hand
        st = dl.status(verify=verify)
        eid = models.embedder_of(service.classifier)
        return {**st, "detector_installed": service.detector is not None,
                "embedder": None if eid is None else {"id": eid, "name": models.EMBEDDERS[eid]["name"]},
                "classifier": type(service.classifier).__name__, "labels": service.labels_status(),
                "models_dir": "/data/models" if str(s.models_dir) == "/data/models" else str(s.models_dir)}

    @r.get("/models")
    def models_status():
        """Which model files are there, whether they are the release's, and the download's progress."""
        return models_out()

    @r.post("/models/download")
    def models_download(body: ModelsDownload):
        """Download the detector and embedder from the project's GitHub release, in the background. Only what's
        missing, unless replace. Poll GET /models for progress; the server loads them when they're in place."""
        if not service.downloader.start(replace=body.replace):
            raise HTTPException(409, "a model download is already running")
        return models_out()

    @r.post("/models/check")
    def models_check():
        """Hash the model files against the release's (a few seconds), then report as GET /models does."""
        if service.downloader.running:
            raise HTTPException(409, "a model download is running")
        try:
            return models_out(verify=True)
        except OSError as e:
            raise HTTPException(500, f"couldn't read the model files: {e}")

    @r.post("/models/cancel")
    def models_cancel():
        service.downloader.cancel()
        return models_out()

    @r.post("/models/classifier")
    async def models_install_classifier(request: Request):
        """Install your own species model: the request body is a classifier.json ({"classes", "coef",
        "intercept"}, models.check_head_json). It goes to MODELS_DIR/classifier.json (the old one kept as
        classifier.json.bak), the head is loaded again and the stored labels follow it. The file's contents are
        never logged nor echoed back."""
        limit = models.MAX_HEAD_BYTES
        try:
            size = int(request.headers.get("content-length") or 0)
        except ValueError:
            size = 0
        if size > limit:
            raise HTTPException(413, f"that file is too large for a species model (at most {limit // 1024 ** 2} MB)")
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > limit:
                raise HTTPException(413, f"that file is too large for a species model (at most {limit // 1024 ** 2} MB)")
        if not data:
            raise HTTPException(400, "choose a classifier.json file")
        try:
            await run_in_threadpool(models.install_head, s.models_dir, bytes(data), models.head_dim(service.classifier, s.models_dir))
        except ValueError as e:
            raise HTTPException(400, str(e))
        except OSError as e:
            log.warning("couldn't save classifier.json in the models folder: %s", e.strerror or type(e).__name__)
            raise HTTPException(500, "couldn't write classifier.json in the models folder")
        log.info("installed a species model (classifier.json) from the web app")
        await run_in_threadpool(service.reload_head)
        return models_out()

    @r.post("/models/relabel")
    def models_relabel():
        """Relabel the photos labeled by another species model with this server's (on the worker thread)."""
        if not service.request_relabel_other_model():
            raise HTTPException(409, "install the species model (embedder) first")
        return models_out()

    # ---------------------------------------------------------------- backup and restore (backup.py)
    restore_lock = threading.Lock()

    @r.post("/backup")
    def make_backup(body: BackupMake):
        """A backup, streamed as a download: the same archive as `chforecast backup` (without models), encrypted
        if a password is given. The password is used only for this file, and never logged or kept."""
        pw = body.password
        if pw and len(pw) < MIN_PASSWORD:
            raise HTTPException(400, f"use a password of at least {MIN_PASSWORD} characters")
        if len(pw) > 1024:
            raise HTTPException(400, "that password is too long")
        tmp = s.data_dir / f".backup-download-{secrets.token_hex(8)}"
        try:
            backup.write_archive(s, tmp, password=pw or None)
            f = open(tmp, "rb")
        except backup.BackupError as e:
            raise HTTPException(500, f"couldn't make the backup: {e}")
        finally:
            tmp.unlink(missing_ok=True)             # the open file stays readable; nothing is left behind
        size = os.fstat(f.fileno()).st_size

        def chunks():
            with f:
                while b := f.read(1024 * 1024):
                    yield b
        name = backup.download_name(bool(pw))
        return StreamingResponse(chunks(), media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="{name}"', "Content-Length": str(size),
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @r.post("/restore")
    async def restore_upload(request: Request):
        """Upload a backup (the file is the request body) to replace everything on this server. It is checked
        completely first (backup.stage); then the server restarts by itself and puts it in place. The password,
        if the backup has one, comes base64-encoded in X-Backup-Password, never in the URL."""
        if request.headers.get("x-restore-confirm") != CONFIRM:
            raise HTTPException(400, "confirm that this replaces everything on this server")
        try:
            size = int(request.headers.get("content-length") or 0)
        except ValueError:
            size = 0
        if size > MAX_UPLOAD:
            raise HTTPException(413, "that file is too large to be a backup of this server")
        try:
            pw = base64.b64decode(request.headers.get("x-backup-password", ""), validate=True).decode("utf-8")
        except (binascii.Error, ValueError):        # ValueError: not ASCII (UnicodeDecodeError is one too)
            raise HTTPException(400, "the password couldn't be read: type it again")
        if not restore_lock.acquire(blocking=False):
            raise HTTPException(409, "a restore is already running")
        try:
            if backup.pending_path(s).exists() and getattr(service, "restore_staged", False):
                raise HTTPException(409, "a restore is waiting for the server to restart")
            upload = s.data_dir / f".restore-upload-{secrets.token_hex(8)}"
            got = 0
            try:
                fd = os.open(upload, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as out:
                    async for chunk in request.stream():
                        got += len(chunk)
                        if got > MAX_UPLOAD:
                            raise HTTPException(413, "that file is too large to be a backup of this server")
                        out.write(chunk)
                if not got:
                    raise HTTPException(400, "choose a backup file")
                info = await run_in_threadpool(backup.stage, s, upload, pw)
            except backup.PasswordNeeded as e:
                return JSONResponse({"detail": str(e), "password": "needed"}, status_code=400)
            except backup.WrongPassword as e:
                return JSONResponse({"detail": str(e), "password": "wrong"}, status_code=400)
            except backup.BackupError as e:
                raise HTTPException(400, str(e))
            finally:
                upload.unlink(missing_ok=True)
            hook = getattr(service, "restart_hook", None)
            service.restore_staged = True
            return JSONResponse({"ok": True, "restarting": hook is not None, "run": RUN, **info},
                                background=BackgroundTask(hook) if hook else None)
        finally:
            restore_lock.release()

    # ---------------------------------------------------------------- results from another server (merge.py)
    job = {"state": "idle", "id": None, "done": 0, "total": 0, "summary": None, "error": None, "preview": None}
    job_lock = threading.Lock()
    merge.clear_leftovers(s)                           # a file checked before a restart: check it again

    def job_out():
        return {k: job[k] for k in ("state", "done", "total", "summary", "error", "preview")} | {"id": job["id"]}

    async def read_upload(request: Request) -> tuple[Path, str]:
        try:
            size = int(request.headers.get("content-length") or 0)
        except ValueError:
            size = 0
        if size > MAX_UPLOAD:
            raise HTTPException(413, "that file is too large to be a backup of this server")
        try:
            pw = base64.b64decode(request.headers.get("x-backup-password", ""), validate=True).decode("utf-8")
        except (binascii.Error, ValueError):        # ValueError: not ASCII (UnicodeDecodeError is one too)
            raise HTTPException(400, "the password couldn't be read: type it again")
        upload = s.data_dir / f".merge-upload-{secrets.token_hex(8)}"
        got = 0
        try:
            fd = os.open(upload, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as out:
                async for chunk in request.stream():
                    got += len(chunk)
                    if got > MAX_UPLOAD:
                        raise HTTPException(413, "that file is too large to be a backup of this server")
                    out.write(chunk)
            if not got:
                raise HTTPException(400, "choose a backup file")
        except BaseException:
            upload.unlink(missing_ok=True)
            raise
        return upload, pw

    @r.get("/merge")
    def merge_status():
        """The merge's state: idle (or a checked file waiting, with its preview), running (done of total photos),
        done (with what it did) or failed."""
        return job_out()

    @r.post("/merge/check")
    async def merge_check(request: Request):
        """Upload another server's backup (the file is the request body, its password base64 in X-Backup-Password)
        and see what would be brought in. Checked as a restore checks it; nothing here changes yet."""
        if job["state"] == "running":
            raise HTTPException(409, "results are being brought in already: wait for that to finish")
        upload, pw = await read_upload(request)
        token = secrets.token_hex(16)
        staged = merge.staged_path(s, token)
        try:
            await run_in_threadpool(merge.clear_staged, s)
            version = await run_in_threadpool(merge.open_file, s, upload, pw, staged)
            pv = await run_in_threadpool(merge.preview, s, staged, False)
            pv_all = await run_in_threadpool(merge.preview, s, staged, True)
        except backup.PasswordNeeded as e:
            return JSONResponse({"detail": str(e), "password": "needed"}, status_code=400)
        except backup.WrongPassword as e:
            return JSONResponse({"detail": str(e), "password": "wrong"}, status_code=400)
        except backup.BackupError as e:
            staged.unlink(missing_ok=True)
            raise HTTPException(400, str(e))
        finally:
            upload.unlink(missing_ok=True)
        with job_lock:
            job.update(state="idle", id=token, done=0, total=0, summary=None, error=None,
                       preview={**pv, "schema": version, "with_unseen": {
                           "cameras_to_add": pv_all["cameras_to_add"], "properties_to_add": pv_all["properties_to_add"]}})
        return job_out()

    @r.post("/merge/apply")
    def merge_apply(body: MergeApply):
        """Bring in the checked file's results, in the background; GET /merge shows the progress."""
        with job_lock:
            if job["state"] == "running":
                raise HTTPException(409, "results are being brought in already")
            staged = merge.staged_path(s, body.id)
            if body.id != job["id"] or not staged.is_file():
                raise HTTPException(409, "check the file again first (it was cleared, or the server restarted)")
            job.update(state="running", done=0, total=0, summary=None, error=None)

        jl = service.jobs.begin("merge", "Bringing in results", None, note="comparing the photos")

        def progress(done, total):
            job.update(done=done, total=total)
            jl.update(done, total, note="")

        def run():
            outcome = {}
            try:
                try:
                    res = merge.apply(s, staged, add_unseen=body.add_unseen, progress=progress)
                except Exception as e:                 # plain words only: never a path or a secret
                    # all or nothing (merge.apply): whatever stopped it, it was taken back
                    log.exception("merge failed")
                    outcome.update(state="failed", error="Couldn't bring the results in" + (
                        f": {e}" if isinstance(e, backup.BackupError) else "") + (
                        "." if isinstance(e, merge.NotTakenBack) else f". So {merge.NOTHING_MERGED}."))
                    service.request_forecast()         # one built meanwhile saw some of it; also wakes the worker
                    return
                outcome.update(state="done", summary=res)  # the results are in for good, whatever the follow-ups do
                try:
                    service.ensure_embedder()          # vectors from another embedder: kept apart
                    if res["merged"]:
                        service.request_recount()      # repeat flags at this server's settings, then the forecast
                    else:
                        service.request_forecast()
                except Exception:                      # logged; the results stay
                    log.exception("after the merge: the recount couldn't be asked for")
            finally:
                try:
                    jl.end(outcome.get("state", "failed"))
                    staged.unlink(missing_ok=True)
                finally:
                    # The terminal status must not be visible before history and staged-file cleanup finish.
                    # Otherwise the next check can race the previous job's cleanup.
                    with job_lock:
                        job.update(id=None, **outcome)
        threading.Thread(target=run, name="merge", daemon=True).start()
        return job_out()

    @r.delete("/merge")
    def merge_clear():
        """Forget a checked file (it is deleted) and the last result."""
        with job_lock:
            if job["state"] == "running":
                raise HTTPException(409, "results are being brought in: wait for that to finish")
            merge.clear_staged(s)
            job.update(state="idle", id=None, done=0, total=0, summary=None, error=None, preview=None)
        return job_out()

    # ---------------------------------------------------------------- photo source
    @r.get("/sources")
    def sources():
        try:
            remotes = rc.remotes()
        except ConnectError as e:
            remotes, err = [], str(e)
        else:
            err = None
        current_remote = s.source[len("rclone:"):].split(":", 1)[0] if s.source.startswith("rclone:") else ""
        for x in remotes:
            if x["name"] == current_remote:
                x["current"] = True
                x["folder"] = s.source.split(":", 2)[2] if s.source.count(":") >= 2 else ""
            if x.get("share_link"):
                ack = service.link_ack(x["name"]) or {}
                x["accepted_at"], x["accepted_ok"] = ack.get("accepted_at"), sharelink.ack_ok(ack)
        sts = service.storage_status()
        for st in sts:
            st["spec"] = service.spec_for(st["id"])         # the picker tells places that are storages already
        return {"current": s.source, "current_text": source_text(s.source, s.data_dir), "remotes": remotes,
                "storages": sts,
                "error": err, "pending": rc.pending(), "share_link": service.link_status(),
                "source_problem": source_problem(s.source, s.data_dir), "disclaimer": sharelink.DISCLAIMER,
                "local_base": str(LOCAL_BASE) if LOCAL_BASE.is_dir() else None,
                "oauth": {k: v[2] for k, v in OAUTH.items()}, "revoke": REVOKE,
                "providers": providers.specs_out(), "groups": list(providers.GROUPS), "choices": choices()}

    # ---------------------------------------------------------------- share links
    @r.post("/sources/sharelink/check")
    def link_check(body: LinkCheck):
        """What a pasted link is (no network): readable here, needs its service's sign-in, or unknown."""
        try:
            return sharelink.classify(body.url)
        except sharelink.LinkError as e:
            fail(e)

    @r.post("/sources/sharelink")
    def link_add(body: LinkAdd):
        """Connect a share link. Only after the disclaimer is accepted (its current version): the acceptance is
        recorded with the connection. The link and its password are never returned."""
        if not body.accept or body.disclaimer_version != sharelink.DISCLAIMER_VERSION:
            raise HTTPException(400, "read the warning about public links and check the box to accept it first")
        try:
            out = rc.add_link(body.url, body.password, body.plain_ok)
        except ConnectError as e:
            fail(e)
        service.record_link_ack(out["name"], out["kind"], out["host"])
        return out

    @r.post("/sources/sharelink/password")
    def link_password(body: LinkPassword):
        """Change a saved share link's password (blank keeps it). Tested before it's kept."""
        try:
            return rc.set_link_password(body.name, body.password)
        except ConnectError as e:
            fail(e)

    @r.post("/sources/sharelink/change")
    def link_change(body: LinkChange):
        """Change a saved share link: a new link (tested before the saved one is replaced; its warning accepted
        again), or only its password. The connection keeps its name, so the photo source does too."""
        new_link = bool(body.url.strip())
        if new_link and (not body.accept or body.disclaimer_version != sharelink.DISCLAIMER_VERSION):
            raise HTTPException(400, "read the warning about public links and check the box to accept it first")
        try:
            out = rc.update_link(body.name, body.url, body.password, body.plain_ok)
        except ConnectError as e:
            fail(e)
        if new_link:
            service.record_link_ack(body.name, out.get("kind", ""), out.get("host", ""))
        if out.get("changed") and link_name(s.source) == body.name:
            service.reopen_source()
        return {k: out[k] for k in ("name", "ok", "changed", "link_changed") if k in out} | (
            {"start": out["start"]} if "start" in out else {})

    @r.post("/sources/sharelink/accept")
    def link_accept(body: LinkAccept):
        """Accept the (new) disclaimer for a saved share link; a paused link source starts reading again."""
        if not sharelink.is_link_remote(body.name):
            raise HTTPException(404, "not a share link")
        if not body.accept or body.disclaimer_version != sharelink.DISCLAIMER_VERSION:
            raise HTTPException(400, "check the box to accept the warning first")
        ack = service.record_link_ack(body.name)
        if link_name(s.source) == body.name:
            service.reopen_source()
        return {"ok": True, "accepted_at": ack["accepted_at"], "version": ack["version"]}

    @r.post("/sources/oauth/start")
    def oauth_start(body: OAuthStart):
        if len(body.client_secret) > 300:
            raise HTTPException(400, "the client secret is too long")
        try:
            return {"auth_url": rc.start_oauth(body.provider, body.name, body.client_id, body.client_secret,
                                               replace=body.replace)}
        except ConnectError as e:
            fail(e)

    @r.post("/sources/oauth/finish")
    def oauth_finish(body: OAuthFinish):
        try:
            out = rc.finish_oauth(body.url)
        except ConnectError as e:
            fail(e)
        if out.get("changed") and s.source.startswith(f"rclone:{out['name']}:"):
            service.reopen_source()                  # signed in again: the photo source reads with the new sign-in
        return out

    @r.post("/sources/oauth/cancel")
    def oauth_cancel():
        rc.cancel()
        return {"ok": True}

    @r.post("/sources/remotes")
    def add_remote(body: NewRemote):
        """Check the form, save the remote and list its first folder (the connection test). On failure nothing is
        kept and the error never quotes a secret."""
        try:
            return rc.add(body.provider, body.name, body.fields)
        except ConnectError as e:
            fail(e)

    @r.get("/sources/remotes/{name}")
    def edit_remote_form(name: str):
        """A saved connection's values for the Change form: no secret, only which ones are saved."""
        try:
            out = rc.edit_form(name)
        except ConnectError as e:
            fail(e)
        out.pop("_opts")
        return out

    @r.put("/sources/remotes/{name}")
    def edit_remote(name: str, body: EditRemote):
        """Change a saved connection (a new password, user or address). Tested before it's kept; on failure the old
        settings stay and the error never quotes a secret. The photo source using it reads with the new ones."""
        try:
            out = rc.update(name, body.provider, body.fields, body.clear)
        except ConnectError as e:
            fail(e)
        if s.source.startswith(f"rclone:{name}:"):
            service.reopen_source()
        return out

    @r.post("/sources/sftp/hostkey")
    def sftp_hostkey(body: HostKeyCheck):
        """The SFTP server's host key fingerprint, for the user to confirm before it's trusted. Only the start of
        the SSH handshake is made: nothing is logged in to."""
        try:
            plan = providers.build("sftp", {"host": body.host, "port": str(body.port), "user": "x", "pass": "x"})
            k = hostkey.scan(plan.host, plan.port)
        except (providers.FormError, hostkey.HostKeyError) as e:
            fail(e)
        return {"host": plan.host, "port": plan.port, "fingerprint": k["fingerprint"], "key_type": k["key_type"]}

    @r.get("/sources/plain-warning")
    def plain_warning(host: str = "", kind: str = "ftp"):
        """How strongly to warn about sending a password unencrypted: milder for a private or local address."""
        return providers.plain_warning(kind, host[:253])

    @r.delete("/sources/remotes/{name}")
    def delete_remote(name: str):
        """Remove a connection and its saved sign-in, password or key. The photo source's own connection only when
        it's no longer supported (connect.problem): the server isn't reading from it anyway."""
        current = s.source.startswith(f"rclone:{name}:")
        if current and not source_problem(s.source, s.data_dir):
            raise HTTPException(409, "this remote is the current photo source: switch source first")
        used = [sid for sid, spec in service.storages.specs.items() if spec.startswith(f"rclone:{name}:")]
        if used and not current:
            raise HTTPException(409, "a storage reads from this connection: remove it in Folders and cameras first")
        try:
            rc.delete(name)
        except ConnectError as e:
            fail(e)
        if sharelink.is_link_remote(name):
            service.forget_link(name)
        if current:
            service.reopen_source()
        return {"ok": True}

    @r.get("/sources/browse")
    def browse(remote: str, path: str = ""):
        try:
            if remote == "local":
                if not LOCAL_BASE.is_dir():
                    raise ConnectError(f"{LOCAL_BASE} isn't mounted (set PHOTO_DIR in .env)")
                return browse_local(LOCAL_BASE, path)
            need_link_ack(f"rclone:{remote}:")
            return rc.browse(remote, path)
        except ConnectError as e:
            fail(e)

    def check_spec(spec: str):
        if spec.startswith("rclone:"):
            name = spec[len("rclone:"):].split(":", 1)[0]
            check_name(name)
            need_link_ack(spec)
            clean_path(spec.split(":", 2)[2] if spec.count(":") >= 2 else "")
        if spec.startswith("local:") and not Path(spec[len("local:"):]).is_dir():
            raise ConnectError(f"no such folder on the server: {spec[len('local:'):]}")

    @r.post("/sources/test")
    def test_source(body: SourceTest):
        """Preview a candidate source without saving it: how its photos would be read as cameras, whether the
        folder looks like a wrapper above the camera folders, and what switching does to the photos already
        processed. A quick listing (sources.SAMPLE_*): `cut` says it stopped early and counts are "at least"."""
        spec = body.source
        try:
            check_spec(spec)
            entries, cut = open_source(spec, s.data_dir).sample()
        except HTTPException:
            raise
        except Exception as e:
            return {"ok": False, "error": str(e)[:500]}
        cams = Counter(camera_of(e.path) for e in entries)
        wrap = wrapper_folder(entries)
        if wrap:
            wrap["source"] = spec.rstrip("/") + "/" + wrap["folder"] if spec.startswith("local:") or \
                not spec.endswith(":") else spec + wrap["folder"]
        return {"ok": True, "photos": len(entries), "cameras": dict(cams.most_common(20)), "cut": cut,
                "camera_list": camera_summary(entries)[:50], "wrapper": wrap, "change": change_of(spec, entries, cut)}

    def change_of(spec: str, entries, cut: bool) -> dict | None:
        """What switching to spec does to the photos already known: None when it's the current source. Worked out
        from the preview's listing the way pipeline.ingest matches files, by path and size: `found`, the photos
        processed whose file is in it; `missing`, the rest (their results stay, their photos won't show); `new`,
        the files that would be queued. With `cut` (a partial listing) found and new are "at least", and missing
        is "at most": the photos not seen may be in the part not looked at."""
        if s.source and spec.rstrip("/") == s.source.rstrip("/"):
            return None
        con = service.reader()
        known, found, processed = {}, 0, 0
        listing = {e.path: e.size for e in entries}
        for path, size, status in con.execute("SELECT path, size, status FROM photos"):
            known[path] = size
            if status in ("done", "duplicate"):
                processed += 1
                found += listing.get(path) == size
        new = sum(1 for e in entries if known.get(e.path) != e.size)
        rel = root_relation(s.source, spec) if s.source else None
        remap = None
        if rel and processed:
            remap = {"kind": rel[0], "folder": rel[1], "cut": cut, **reroot.summary(con, *rel, listing)}
        return {"processed": processed, "found": found, "missing": processed - found, "new": new, "cut": cut,
                "remap": remap}

    @r.post("/sources/use")
    def use_source(body: SourceUse):
        """Make this the photo source. remap: move the photos already known to their paths in the new folder
        instead of processing them again (one level above or below the current folder only)."""
        spec = body.source
        try:
            check_spec(spec)
        except ConnectError as e:
            fail(e)
        try:
            open_source(spec, s.data_dir)
            result = service.change_source(spec, remap=body.remap)
        except HTTPException:
            raise
        except Exception as e:
            if db.is_busy(e):
                raise                            # "busy, try again" (api.busy_handler), not a problem with the folder
            fail(Exception(str(e)[:500]))
        return {"ok": True, "remap": result, "current": s.source}

    # ---------------------------------------------------------------- Folders & cameras (folders.py, storages.py)
    @r.get("/folders")
    def folders_get(fresh: bool = False):
        """Every storage read now, its top folders, which are read and the camera of each. Names and counts only:
        no password, key or sign-in."""
        return service.folders.get(fresh=fresh)

    @r.post("/folders")
    def folders_save(body: FolderPicks):
        try:
            out = service.save_folders([p.model_dump() for p in body.folders])
        except folders.FolderError as e:
            raise HTTPException(409, str(e))
        except folders.Busy as e:
            raise HTTPException(503, "Not saved: " + str(e))
        return {**out, "overview": service.folders.get()}

    def storage_call(fn, *a):
        try:
            out = fn(*a)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {**out, "overview": service.folders.get()}

    @r.post("/storages")
    def storage_add(body: StorageAdd):
        """Read one more storage, at the same time as the others (a folder the picker showed)."""
        spec = body.source
        try:
            check_spec(spec)
            open_source(spec, s.data_dir)
        except HTTPException:
            raise
        except Exception as e:
            fail(Exception(str(e)[:500]))
        return storage_call(service.add_storage, spec, body.default)

    @r.post("/storages/{sid}/stop")
    def storage_stop(sid: int):
        return storage_call(service.stop_storage, sid, False)

    @r.post("/storages/{sid}/start")
    def storage_start(sid: int):
        return storage_call(service.stop_storage, sid, True)

    @r.post("/storages/{sid}/default")
    def storage_default(sid: int):
        return storage_call(service.make_default_storage, sid)

    @r.post("/storages/{sid}/remove")
    def storage_remove(sid: int, body: StorageRemove):
        return storage_call(service.remove_storage, sid, body.photos == "remove")

    # ---------------------------------------------------------------- tidy the top of a storage (tidy.py)
    def tidy_call(fn, *a, wrap=None):
        """fn's answer (wrap(answer) when given), or the refusal as {detail: plain words, ...} (like uploads)."""
        try:
            out = fn(*a)
        except tidy.TidyError as e:
            return JSONResponse({"detail": e.message, **e.extra}, status_code=e.status)
        return wrap(out) if wrap else out

    @r.get("/storages/{sid}/tidy")
    def tidy_offer(sid: int):
        """The offer to move loose photos at the top into a folder: the quick look, whether the server may write
        there and the write warning when it isn't accepted yet. Counts, names and dates only."""
        return tidy_call(service.tidy.offer, sid)

    @r.post("/storages/{sid}/tidy/scan")
    def tidy_scan(sid: int):
        """Look at the top of the storage again (reads only)."""
        def go():
            if sid not in service.storages.srcs:
                raise tidy.TidyError(404, "That storage isn't read now.")
            service.tidy.forget(sid)
            service.tidy.scan(sid, wait=True)
            return service.tidy.offer(sid)
        return tidy_call(go)

    @r.post("/storages/{sid}/tidy/start")
    def tidy_start(sid: int, body: TidyStart):
        """The owner's explicit yes: move the loose photos into the folder they named. Writes to the storage."""
        return tidy_call(service.tidy.start, sid, body.folder, body.camera, body.new_name, body.warning,
                         body.existing, wrap=lambda j: {"job": j, "overview": service.folders.get()})

    @r.post("/storages/{sid}/tidy/stop")
    def tidy_stop(sid: int):
        return tidy_call(service.tidy.stop, sid, wrap=lambda j: {"job": j, "overview": service.folders.get()})

    @r.post("/storages/{sid}/tidy/resume")
    def tidy_resume(sid: int, body: TidyResume):
        return tidy_call(service.tidy.resume, sid, body.warning, wrap=lambda j: {"job": j})

    @r.post("/storages/{sid}/tidy/dismiss")
    def tidy_dismiss(sid: int):
        """Leave them where they are: the offer isn't shown by itself again (the box keeps a way back to it)."""
        service.tidy.dismiss(sid, True)
        return {"ok": True, "overview": service.folders.get()}

    # ---------------------------------------------------------------- exact copies of photos (copies.py)
    @r.get("/copies")
    def copies_list(camera: str):
        """The camera's files that are copies of photos already counted: which can be deleted, and why not the rest."""
        return tidy_call(service.copies.listing, camera)

    @r.post("/copies/delete")
    def copies_delete(body: CopiesDelete):
        """The owner's explicit yes: delete these copies, each compared byte for byte right before."""
        return tidy_call(service.copies.delete, body.ids, body.warning)

    @r.post("/storages/note/seen")
    def storage_note_seen():
        with service.writer() as con:
            storages.clear_note(con)
        return {"ok": True}

    # ---------------------------------------------------------------- sync photos with storage (check, then sync)
    @r.get("/photos/check")
    def photo_check():
        """The last or current check, with the missing and changed photos' paths (relative to the source)."""
        return service.photo_check.status(details=True)

    @r.post("/photos/check", status_code=202)
    def photo_check_start(body: PhotoCheck):
        try:
            if body.storage is not None and body.storage not in service.storages.srcs:
                raise HTTPException(404, "that storage isn't read now")
            return service.photo_check.start(service, prebuild=body.prebuild, sid=body.storage)
        except photocheck.Busy:
            raise HTTPException(409, "a check is running already: wait for it, or cancel it")

    @r.post("/photos/check/cancel")
    def photo_check_cancel():
        return {"cancelled": service.photo_check.cancel()}

    @r.post("/photos/sync", status_code=202)
    def photo_sync(body: PhotoSync):
        """Apply the last check to the database (photosync.py): the storage is only listed, never written to."""
        try:
            return service.photo_check.sync(service, mapping=body.cameras, remove_all=body.remove_all)
        except photocheck.Busy:
            raise HTTPException(409, "a check or sync is running already: wait for it")
        except photocheck.NotReady as e:
            raise HTTPException(409, str(e))

    return r
