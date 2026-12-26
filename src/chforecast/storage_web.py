"""Storage, SFTP inbox and SD-card import routes. All of them need the admin token: share keys get 403.

/api/v1/admin/storage and /api/v1/admin/imports[...] are the contract the CheapHunter app uses (docs/api.md):
don't change their shapes. /web/api/admin/storage, /sftp and /sdcard are the web app's Settings cards. Nothing
here returns the SFTP password (except once, right after it is made), its hash, or a card's photos.
"""
from __future__ import annotations

import asyncio
import errno
import json
import tempfile
from contextlib import nullcontext

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import Field

from .body import Body
from . import db, hardware, imports, sftp, storage, uploads

WARNING = ("Home network only. Don't forward this port on your router or expose it to the internet: the inbox is "
           "for your phone and computer at home. The server also refuses connections from outside your home "
           "network.")


# Keep photos (and uploads) on this server failed: what went wrong, that nothing changed, and what to do next
LIBRARY_PROBLEM = ("The server couldn't make its own photo folder ({why}), so nothing was changed. Check that the "
                   "server's storage (its USB drive, or its own disk) has free space and can be written, then try "
                   "again. Settings → Photos → Keep photos on this server shows the drive.")


class CameraPick(Body):
    camera: str = Field(..., min_length=1, max_length=64)
    remember: bool = True


class SftpPatch(Body):
    enabled: bool | None = None
    mode: str | None = Field(None, pattern="^(upload|readwrite)$")


class KeyAdd(Body):
    key: str = Field(..., max_length=16384)


class KeyRemove(Body):
    fingerprint: str = Field(..., max_length=200)


class SdPatch(Body):
    enabled: bool


class CardForget(Body):
    card_key: str = Field(..., max_length=200)


def router(service, admin) -> APIRouter:
    s = service.settings
    r = APIRouter(dependencies=[Depends(admin)])
    hub = service.hub

    def fingerprint() -> str | None:
        try:
            return sftp.fingerprint(s.data_dir)
        except Exception:
            return None

    # ---------------------------------------------------------------- the app's contract (docs/api.md)
    @r.get("/api/v1/admin/storage", tags=["storage"])
    def storage_status():
        supported, reason = service.sd.status()
        login = service.inbox.login.summary()
        return {"hardware": hardware.info(),
                "drive": service.drive.status(),
                "sftp": {"enabled": bool(s.sftp_enabled), "port": int(s.sftp_port), "user": login["user"],
                         "fingerprint": fingerprint() if s.sftp_enabled or login["user"] else None},
                "auto_import": {"enabled": bool(s.sd_import), "supported": supported, "reason": reason}}

    @r.get("/api/v1/admin/imports", tags=["storage"])
    def list_imports():
        return hub.listing()

    @r.get("/api/v1/admin/imports/events", tags=["storage"])
    async def import_events(request: Request):
        """Server-Sent Events: `event: import` (an Import) on every change, at most once a second while copying;
        `event: ping` every 15 seconds."""
        q = hub.subscribe()
        first = hub.active()

        async def gen():
            try:
                yield "retry: 5000\n\n"
                if first is not None:
                    yield _event("import", hub.api(first))
                while True:
                    try:
                        data = await asyncio.wait_for(q.get(), hub.ping_every)
                    except asyncio.TimeoutError:
                        if await request.is_disconnected():
                            return
                        yield _event("ping", {})
                        continue
                    yield _event("import", data)
            finally:
                hub.unsubscribe(q)
        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @r.post("/api/v1/admin/imports/{import_id}/cancel", tags=["storage"], status_code=202)
    def cancel_import(import_id: str):
        imp = hub.cancel(import_id)
        if imp is None:
            raise HTTPException(404, "no such import")
        if imp.state in imports.FINAL:
            raise HTTPException(409, "this import has finished already")
        return JSONResponse(hub.api(imp), status_code=202)

    @r.post("/api/v1/admin/imports/{import_id}/camera", tags=["storage"])
    def pick_camera(import_id: str, body: CameraPick):
        """For a card seen for the first time: which camera it belongs to (asked once). Starts the copy."""
        imp = hub.get(import_id)
        if imp is None:
            raise HTTPException(404, "no such import")
        if imp.source != "sd" or imp.state != "detected":
            raise HTTPException(409, "this import isn't waiting for a camera")
        try:
            cam = imports.clean_camera(body.camera)
        except ValueError as e:
            raise HTTPException(422, str(e))
        if body.remember and imp.card_key:
            with service.writer() as c:
                c.execute("INSERT INTO card_cameras (card_key, camera, label, assigned_at) VALUES (?, ?, ?, ?) "
                          "ON CONFLICT (card_key) DO UPDATE SET camera = excluded.camera, label = excluded.label, "
                          "assigned_at = excluded.assigned_at", (imp.card_key, cam, imp.card_label, imports.utcnow()))
            service.sd.push_config()
        if not service.sd.assign(import_id, cam):
            raise HTTPException(503, "the SD-card add-on isn't answering")
        imp.camera = cam
        return hub.api(imp)

    # ---------------------------------------------------------------- the web app's Settings cards
    def sftp_out(password: str | None = None) -> dict:
        login = service.inbox.login.summary()
        st = service.inbox.status()
        return {"enabled": bool(s.sftp_enabled), "mode": s.sftp_mode, "port": int(s.sftp_port), "user": sftp.USER,
                "has_password": login["has_password"], "keys": login["keys"], "set_up": bool(login["user"]),
                "fingerprint": fingerprint(), "running": st["running"], "error": st["error"],
                "warning": WARNING, "folder": "/", **({"password": password} if password else {})}

    def sd_out() -> dict:
        supported, reason = service.sd.status()
        cards = [{"card_key": row["card_key"], "camera": row["camera"], "label": row["label"]}
                 for row in service.reader().execute("SELECT card_key, camera, label FROM card_cameras ORDER BY label")]
        return {"enabled": bool(s.sd_import), "supported": supported, "reason": reason, "cards": cards}

    def cameras() -> list[str]:
        return [row[0] for row in service.reader().execute("SELECT camera FROM cameras ORDER BY camera")]

    @r.get("/web/api/admin/storage", tags=["web app admin"])
    def web_storage():
        return {"hardware": hardware.info(), "drive": service.drive.details(), "sftp": sftp_out(), "sd": sd_out(),
                "cameras": cameras(), "source": s.source, "upload_reminder": uploads.WRITE_REMINDER}

    @r.post("/web/api/admin/storage/use-library", tags=["web app admin"])
    def use_library():
        """Read photos from the library on the drive (or the server's own disk): where uploads and cards go."""
        try:
            storage.ensure_dirs(s)
            with tempfile.NamedTemporaryFile(dir=storage.library_dir(s), prefix=".chf-write-check-"):
                pass                                      # it can really be written, before anything is changed
        except OSError as e:
            raise HTTPException(507 if e.errno == errno.ENOSPC else 500, LIBRARY_PROBLEM.format(
                why=(e.strerror or "it can't be written").lower()))
        service.add_storage(storage.library_source(s), make_default=True)   # the others are still read
        return web_storage()

    @r.put("/web/api/admin/sftp", tags=["web app admin"])
    def put_sftp(body: SftpPatch):
        changes, pw = {}, None
        if body.mode is not None:
            changes["sftp_mode"] = body.mode
        if body.enabled is not None:
            changes["sftp_enabled"] = body.enabled
            if body.enabled and not service.inbox.login.summary()["user"]:
                with db.transaction(service.reader()):
                    pass                                       # busy? said before a password is made, not after
                pw = service.inbox.login.set_password()        # first time: a password to show once
        if changes:
            with db.patient() if pw else nullcontext():        # it's shown only once: never lost to a busy database
                service.update_settings(changes)
        out = sftp_out(pw)
        if s.sftp_enabled and service.started and not out["running"]:
            out["error"] = out["error"] or "The SFTP inbox didn't start."
        return out

    @r.post("/web/api/admin/sftp/password", tags=["web app admin"])
    def new_sftp_password():
        pw = service.inbox.login.set_password()
        service.inbox.drop_sessions()
        return sftp_out(pw)

    @r.delete("/web/api/admin/sftp/password", tags=["web app admin"])
    def clear_sftp_password():
        if not service.inbox.login.authorized_keys():
            raise HTTPException(409, "add a key first, or there would be no way to sign in")
        service.inbox.login.clear_password()
        service.inbox.drop_sessions()
        return sftp_out()

    @r.post("/web/api/admin/sftp/keys", tags=["web app admin"])
    def add_sftp_key(body: KeyAdd):
        try:
            service.inbox.login.add_key(body.key)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return sftp_out()

    @r.post("/web/api/admin/sftp/keys/remove", tags=["web app admin"])
    def remove_sftp_key(body: KeyRemove):
        if not service.inbox.login.remove_key(body.fingerprint):
            raise HTTPException(404, "no such key")
        service.inbox.drop_sessions()
        return sftp_out()

    @r.put("/web/api/admin/sdcard", tags=["web app admin"])
    def put_sd(body: SdPatch):
        service.update_settings({"sd_import": body.enabled})
        return sd_out()

    @r.post("/web/api/admin/sdcard/forget", tags=["web app admin"])
    def forget_card(body: CardForget):
        with service.writer() as c:
            n = c.execute("DELETE FROM card_cameras WHERE card_key = ?", (body.card_key,)).rowcount
        if not n:
            raise HTTPException(404, "no such card")
        service.sd.push_config()
        return sd_out()

    return r


def _event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"
