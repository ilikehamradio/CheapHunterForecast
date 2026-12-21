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
import os
import re
import secrets
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field, field_validator

from . import backup, catalog, db, firstrun, hostkey, model_download, models, pairing, providers, settings_store, sharelink, \
    species
from .connect import OAUTH, ConnectError, Rclone, browse_local, check_name, clean_path, link_name, source_text
from .sources import open_source

LOCAL_BASE = Path("/photos")
SOURCES_PREFIX = "/web/api/admin/sources"
QUIET_PREFIXES = (SOURCES_PREFIX, "/web/api/admin/backup", "/web/api/admin/restore")
MAX_UPLOAD = 2 * 1024 ** 3                  # a restore upload (a backup without models is far smaller)
MIN_PASSWORD = 8
CONFIRM = "replace-everything"              # the restore's X-Restore-Confirm header: the web app's big confirm


async def validation_handler(request: Request, exc: RequestValidationError):
    """FastAPI's 422 quotes the input back, which here could be a password: answer 400 with where and what only."""
    if request.url.path.startswith(QUIET_PREFIXES):
        return JSONResponse({"detail": "; ".join(
            f"{'.'.join(str(x) for x in e.get('loc', ())[1:]) or 'body'}: {e.get('msg', 'invalid')}"
            for e in exc.errors())[:500]}, status_code=400)
    return await request_validation_exception_handler(request, exc)


class SettingsPatch(BaseModel):
    source: str | None = Field(None, max_length=500)
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    tz: str | None = Field(None, max_length=64)
    public_url: str | None = Field(None, max_length=300)
    poll_minutes: int | None = Field(None, ge=1, le=1440)
    visit_gap_minutes: int | None = Field(None, ge=1, le=180)
    min_animal_conf: float | None = Field(None, ge=0.05, le=0.95)
    repeat_filter: bool | None = None
    species_off: list[str] | None = Field(None, max_length=64)
    camera_clock: str | None = Field(None, pattern="^(local|always_dst|always_std)$")
    weather_enabled: bool | None = None

    @field_validator("source")
    @classmethod
    def _source(cls, v):
        if v is not None and not (v.startswith("local:/") or v.startswith("rclone:")):
            raise ValueError("must start with local:/ or rclone:")
        return v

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


class OAuthStart(BaseModel):
    provider: str
    name: str = Field("", max_length=32)
    client_id: str = Field("", max_length=300)
    client_secret: str = ""         # length checked in the route: a 422 would echo the value back


class OAuthFinish(BaseModel):
    url: str = Field(..., max_length=4000)


class NewRemote(BaseModel):
    provider: str
    name: str = Field("", max_length=32)
    fields: dict = Field(default_factory=dict)      # checked by providers.build, never echoed


class RawRemote(BaseModel):
    name: str = ""
    config: str                                      # length checked in the route


class ConfigStart(BaseModel):
    type: str = Field(..., max_length=64)
    fields: dict = Field(default_factory=dict)      # checked by catalog.check_values, never echoed


class ConfigAnswer(BaseModel):
    value: str | bool | int | float | None = None   # checked by catalog.check_answer, never echoed


class LinkCheck(BaseModel):
    url: str                                         # length checked in sharelink: a 422 would echo it


class LinkAdd(BaseModel):
    url: str
    password: str = ""
    accept: bool = False
    disclaimer_version: int = 0
    plain_ok: bool = False


class LinkPassword(BaseModel):
    name: str = Field(..., max_length=32)
    password: str = ""                               # checked in connect.set_link_password, never echoed


class LinkAccept(BaseModel):
    name: str = Field(..., max_length=32)
    accept: bool = False
    disclaimer_version: int = 0


class HostKeyCheck(BaseModel):
    host: str
    port: int | str = 22


class ModelsDownload(BaseModel):
    replace: bool = False       # also replace model files that aren't the release's (your own export, or damaged)


class BackupMake(BaseModel):
    password: str = ""          # empty: not protected. Length checked in the route, never echoed


class SourceTest(BaseModel):
    source: str = Field(..., max_length=500)


def router(service, admin) -> APIRouter:
    s = service.settings
    rc = Rclone(s.data_dir)
    r = APIRouter(prefix="/web/api/admin", tags=["web app admin"], dependencies=[Depends(admin)])

    def fail(e: Exception):
        raise HTTPException(400, str(e))

    def settings_out():
        env = service.env_settings
        over = settings_store.load(service.reader())
        return {"values": settings_store.snapshot(s), "env": settings_store.snapshot(env),
                "overridden": sorted(over), "env_names": settings_store.EDITABLE, "tz": s.tz,
                "warnings": {"public_url": pairing.url_warning(s.public_url)},
                "recount": {"pending": service.recount_pending,
                            "last": json.loads(db.get_meta(service.reader(), "last_recount") or "null")}}

    @r.get("/timezones")
    def timezones():
        return firstrun.zones()

    @r.get("/settings")
    def get_settings():
        return settings_out()

    def need_link_ack(spec: str):
        name = link_name(spec)
        if name and not sharelink.ack_ok(service.link_ack(name)):
            raise HTTPException(400, "this photo source is a public share link: read and accept its warning in "
                                     "Settings → Photo source first")

    @r.put("/settings")
    def put_settings(body: SettingsPatch):
        changes = body.model_dump(exclude_unset=True)
        if changes.get("source"):
            need_link_ack(changes["source"])
        if ("lat" in changes) != ("lon" in changes):
            raise HTTPException(422, "set LAT and LON together")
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
        return {**st, "detector_installed": service.detector is not None,
                "classifier": type(service.classifier).__name__,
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
        except (binascii.Error, UnicodeDecodeError):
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
            return JSONResponse({"ok": True, "restarting": hook is not None, **info},
                                background=BackgroundTask(hook) if hook else None)
        finally:
            restore_lock.release()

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
        try:
            more = rc.catalog()
        except ConnectError:
            more = []
        return {"current": s.source, "current_text": source_text(s.source, s.data_dir), "remotes": remotes,
                "error": err, "pending": rc.pending(), "config": rc.config_current(),
                "share_link": service.link_status(), "disclaimer": sharelink.DISCLAIMER,
                "local_base": str(LOCAL_BASE) if LOCAL_BASE.is_dir() else None,
                "oauth": {k: v[2] for k, v in OAUTH.items()},
                "providers": providers.specs_out(), "groups": list(catalog.GROUPS),
                "dedicated": catalog.dedicated_entries(), "catalog": more}

    @r.get("/sources/form")
    def generated_form(type: str = ""):
        """The form for any other service, built from the storage engine's own description of it."""
        try:
            return rc.form(type[:64])
        except ConnectError as e:
            fail(e)

    @r.post("/sources/config/start")
    def config_start(body: ConfigStart):
        """Save a generated form and go on with the service's own questions (a code, a choice, a browser
        sign-in) one step at a time. On failure nothing is kept and the error never quotes a secret."""
        try:
            return rc.config_start(body.type, body.fields)
        except ConnectError as e:
            fail(e)

    @r.post("/sources/config/answer")
    def config_answer(body: ConfigAnswer):
        try:
            return rc.config_answer(body.value)
        except ConnectError as e:
            fail(e)

    @r.get("/sources/config")
    def config_current():
        return {"config": rc.config_current()}

    @r.post("/sources/config/cancel")
    def config_cancel():
        rc.cancel()
        return {"ok": True}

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
            raise HTTPException(400, "read the warning about public links and tick the box to accept it first")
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

    @r.post("/sources/sharelink/accept")
    def link_accept(body: LinkAccept):
        """Accept the (new) disclaimer for a saved share link; a paused link source starts reading again."""
        if not sharelink.is_link_remote(body.name):
            raise HTTPException(404, "not a share link")
        if not body.accept or body.disclaimer_version != sharelink.DISCLAIMER_VERSION:
            raise HTTPException(400, "tick the box to accept the warning first")
        ack = service.record_link_ack(body.name)
        if link_name(s.source) == body.name:
            service.reopen_source()
        return {"ok": True, "accepted_at": ack["accepted_at"], "version": ack["version"]}

    @r.post("/sources/oauth/start")
    def oauth_start(body: OAuthStart):
        if len(body.client_secret) > 300:
            raise HTTPException(400, "the client secret is too long")
        try:
            return {"auth_url": rc.start_oauth(body.provider, body.name, body.client_id, body.client_secret)}
        except ConnectError as e:
            fail(e)

    @r.post("/sources/oauth/finish")
    def oauth_finish(body: OAuthFinish):
        try:
            return rc.finish_oauth(body.url)
        except ConnectError as e:
            fail(e)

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

    @r.post("/sources/remotes/raw")
    def add_raw(body: RawRemote):
        """"Other": a pasted rclone config section, for any backend rclone has."""
        if len(body.config) > 32 * 1024 or len(body.name) > 32:
            raise HTTPException(400, "that config is too long")
        try:
            return rc.add_raw(body.name, body.config)
        except ConnectError as e:
            fail(e)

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
        if s.source.startswith(f"rclone:{name}:"):
            raise HTTPException(409, "this remote is the current photo source: switch source first")
        try:
            rc.delete(name)
        except ConnectError as e:
            fail(e)
        if sharelink.is_link_remote(name):
            service.forget_link(name)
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

    @r.post("/sources/test")
    def test_source(body: SourceTest):
        """List a candidate source without saving it: how many photos, in which camera folders."""
        spec = body.source
        try:
            if spec.startswith("rclone:"):
                name = spec[len("rclone:"):].split(":", 1)[0]
                check_name(name)
                need_link_ack(spec)
                clean_path(spec.split(":", 2)[2] if spec.count(":") >= 2 else "")
            if spec.startswith("local:") and not Path(spec[len("local:"):]).is_dir():
                raise ConnectError(f"no such folder on the server: {spec[len('local:'):]}")
            src = open_source(spec, s.data_dir)
            entries = src.list()
        except HTTPException:
            raise
        except Exception as e:
            return {"ok": False, "error": str(e)[:500]}
        from collections import Counter
        from .sources import camera_of
        cams = Counter(camera_of(e.path) for e in entries)
        return {"ok": True, "photos": len(entries), "cameras": dict(cams.most_common(20))}

    return r
