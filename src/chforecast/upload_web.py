"""Upload photos (uploads.py): the routes the web app and the CheapHunter app use. Admin token only: a share key
gets 403 from the central guard (api.share_gate: none of these is on access.SHARE_ROUTES) and from this router's own
admin guard. docs/api.md has the contract.

    GET  /api/v1/admin/uploads                    where uploads go, the warning, limits, cameras
    POST /api/v1/admin/uploads/connection         save with another connection ({"name": ""}: the source's own)
    POST /api/v1/admin/uploads                    start a batch: {camera, files, bytes[, warning]} -> Import
    POST /api/v1/admin/uploads/{id}/have          [[name, size], ...] -> {have: [indexes already there]}
    PUT  /api/v1/admin/uploads/{id}/files?name=   one photo, the raw file as the body -> its result
    POST /api/v1/admin/uploads/{id}/finish        the batch is complete -> Import
    (cancel and live progress: /api/v1/admin/imports/{id}/cancel and /api/v1/admin/imports/events, storage_web.py)
"""
from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import Field

from .body import Body
from . import uploads
from .uploads import Refused

CHUNK = 1 << 20                           # written and hashed this much at a time, off the event loop


class Begin(Body):
    camera: str = Field(..., min_length=1, max_length=255)   # a camera there (any folder name), or a new one (64)
    files: int = Field(..., ge=1)
    bytes: int = Field(0, ge=0)
    warning: dict | None = None          # {"accept": true, "version": WRITE_WARNING_VERSION}, the first time
    storage: int | None = None           # Save to: a storage id (GET's "choices"); none: the default storage


class Have(Body):
    files: list[tuple[str, int]] = Field(..., max_length=uploads.MAX_FILES)   # [name, size] of each photo


class Connection(Body):
    name: str = Field("", max_length=40)


def _refused(e: Refused) -> JSONResponse:
    return JSONResponse({"detail": e.message, **e.extra}, status_code=e.status)


def router(service, admin) -> APIRouter:
    r = APIRouter(dependencies=[Depends(admin)], tags=["uploads"])
    up: uploads.Uploads = service.uploads

    def cameras() -> list[dict]:
        return [{"camera": row[0], "name": row[1], "default": bool(row[2])} for row in
                service.reader().execute("SELECT camera, name, is_default FROM cameras ORDER BY name COLLATE NOCASE")]

    @r.get("/api/v1/admin/uploads")
    def info(storage: int | None = None):
        """Where uploads go (the default storage, or ?storage=<id>), its warning, and the storages to pick from."""
        t = up.target(storage)
        con = service.reader()
        a = uploads.ack(con, t.key) if t.key else None
        return {"target": t.out(), "accepted": uploads.ack_ok(con, t.key),
                "accepted_at": a["accepted_at"] if a and uploads.ack_ok(con, t.key) else None,
                "warning": uploads.warning_for(t.where, t.kind), "reminder": uploads.WRITE_REMINDER,
                "limits": up.limits(), "cameras": cameras(),
                "detector_installed": service.detector is not None,   # without the models, new photos wait in line
                "connections": up.connections() if t.source_connection and storage in (None, service.storages.default)
                else [], "choices": up.choices()}

    @r.post("/api/v1/admin/uploads/connection")
    def set_connection(body: Connection):
        try:
            up.set_connection(body.name)
        except Refused as e:
            return _refused(e)
        return info()

    @r.post("/api/v1/admin/uploads", status_code=201)
    def begin(body: Begin):
        try:
            imp = up.begin(body.camera, body.files, body.bytes, body.warning, sid=body.storage)
        except Refused as e:
            return _refused(e)
        return JSONResponse(service.hub.api(imp), status_code=201)

    @r.put("/api/v1/admin/uploads/{import_id}/files")
    async def put_file(import_id: str, request: Request, name: str = Query(..., min_length=1, max_length=255)):
        """One photo: the file itself is the body (any Content-Type). Streamed to a temporary file on the server's
        own disk, never held in memory, and cut off past the size limit. The answer: {name, result, saved_as,
        message}; result is added | already | not_photo | too_big | failed."""
        length = request.headers.get("content-length")
        try:
            n = int(length) if length else None
        except ValueError:
            n = None
        try:
            b, tmp = up.receive(import_id, name, n)
        except Refused as e:
            if e.extra.get("result") == "too_big":
                try:
                    batch = up.get(import_id)
                    up._count(batch, "too_big", 0)
                except Refused:
                    pass
            return _refused(e)
        # the disk write and the hash run in a worker thread, about 1 MB at a time: a slow disk (a Pi's SD card, a
        # USB stick) never holds up the server's other requests while hundreds of photos come in
        h, size, too_big, buf = hashlib.sha256(), 0, False, bytearray()

        def put(f, data: bytes):
            h.update(data)
            f.write(data)
        try:
            with open(tmp, "xb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > uploads.MAX_FILE_BYTES:
                        too_big = True
                        break
                    buf += chunk
                    if len(buf) >= CHUNK:
                        await run_in_threadpool(put, f, bytes(buf))
                        buf.clear()
                if buf and not too_big:
                    await run_in_threadpool(put, f, bytes(buf))
        except OSError as e:
            tmp.unlink(missing_ok=True)
            raise HTTPException(507 if e.errno == 28 else 500, "The server couldn't take the photo: its own disk "
                                "is full or failing." if e.errno == 28 else "The server couldn't take the photo.")
        except BaseException:
            tmp.unlink(missing_ok=True)       # the phone went away mid-photo: nothing is kept
            raise
        if n is not None and not too_big and size != n:
            # the body ended before (or after) the Content-Length it announced: a connection that closed cleanly
            # mid-photo. Nothing is kept, so a partial photo never counts as there (/have) and the app sends it again
            tmp.unlink(missing_ok=True)
            return JSONResponse({"detail": f"The photo arrived incomplete ({size:,} of {n:,} bytes). Nothing was "
                                 "saved: send it again.", "result": "failed", "incomplete": True}, status_code=400)
        try:
            return await run_in_threadpool(up.store, b, tmp, name, size if not too_big else uploads.MAX_FILE_BYTES + 1,
                                           h.hexdigest())
        except Refused as e:
            return _refused(e)

    @r.post("/api/v1/admin/uploads/{import_id}/have")
    def have(import_id: str, body: Have):
        """Which of these photos (name and size) the camera has already: the page leaves them out, so uploading the
        same photos again (after a reload, a dropped connection) sends only the rest. -> {"have": [indexes]}"""
        try:
            return {"have": up.have(import_id, body.files)}
        except Refused as e:
            return _refused(e)

    @r.post("/api/v1/admin/uploads/{import_id}/finish")
    def finish(import_id: str):
        try:
            imp = up.finish(import_id)
        except Refused as e:
            return _refused(e)
        return service.hub.api(imp)

    return r
