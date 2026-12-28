"""Routes of the Gallery (gallery.py). Admin token only: a share key, with photos or without, gets 403 on every one
(docs/legal-review-shared-photos.md). They only read, the zip's POST too: nothing here changes or deletes a photo.

    GET /api/v1/gallery                  a page of photos, newest first: ?limit= &cursor= &camera= (repeatable) &until=
    GET /api/v1/gallery/days             how many photos each day has: ?camera=
    GET /api/v1/gallery/{id}/thumb       the whole photo, small
    GET /api/v1/gallery/{id}/full        the whole photo at screen size
    GET /api/v1/gallery/{id}/original    the untouched file, as a download
    GET /api/v1/gallery/{id}/clean       full size, written again from the pixels: no GPS or other hidden details
    POST /api/v1/gallery/zip             {"ids": [...]}: the originals of the photos the owner picked, as one zip

A photo that can't be shown answers an error with a plain message, never a stand-in picture: 404 when its file is gone,
415 when the file isn't a readable picture, 503 when its storage can't be reached now (or too many wait: try again).

How it stays light: small pictures are made by THUMB_THREADS threads of their own and wait their turn at the photo
storage next to the detector, not ahead of it, so a fast scroll slows neither new photos nor the other pages. One that
scrolled away before its turn is dropped (web.off_loop).
"""
from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse

from . import gallery, photocache, web
from .sources import pool

THUMB_THREADS = 1 if (os.cpu_count() or 1) <= 2 else 2
OPEN_THREADS = 2
WAITING_MAX = 300                # small pictures asked for and not made yet; more are told to try again
CAMERAS_MAX = 500
ZIP_MAX = 50                     # photos in one zip
ZIPS = 2                         # zips made at once
ZIP_BODY = 4000                  # bytes: 50 ids of 19 digits are a quarter of it
STATUS = {photocache.MISSING: 404, photocache.UNREADABLE: 415}
WORDS = {photocache.MISSING: "This photo's file isn't in the photo folder any more.",
         photocache.UNREADABLE: "This photo's file is damaged and can't be opened."}
OFFLINE = "The photo storage can't be reached right now. Try again in a minute."
NEVER = {"Cache-Control": "no-store"}
# private: only the owner's own browser keeps it, and never for someone signed in another way
KEPT = {"Cache-Control": "private, max-age=86400", "Vary": "Authorization, X-API-Token, Cookie"}

_thumbs = ThreadPoolExecutor(THUMB_THREADS, thread_name_prefix="gallery-small")
_opens = ThreadPoolExecutor(OPEN_THREADS, thread_name_prefix="gallery-open")


def router(service, admin) -> APIRouter:
    r = APIRouter(prefix="/api/v1/gallery", tags=["gallery"], dependencies=[Depends(admin)])
    cache = service.gallery_cache
    waiting = {"n": 0, "zips": 0}                # only touched on the event loop

    def cams(camera: list[str]) -> list[str]:
        if len(camera) > CAMERAS_MAX:
            raise HTTPException(422, f"at most {CAMERAS_MAX} cameras at once")
        return sorted(set(camera))

    @r.get("")
    def photos(limit: int = Query(120, ge=1, le=200), cursor: str | None = None, camera: list[str] = Query([]),
               until: str | None = None):
        try:
            at = None if cursor is None else gallery.decode_cursor(cursor)
            before = None if until is None else gallery.day_after(until)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return gallery.page(service.reader(), limit, at, cams(camera), before)

    @r.get("/days")
    def days(camera: list[str] = Query([])):
        return gallery.days(service.reader(), cams(camera))

    def row(pid: int):
        found = gallery.photo_row(service.reader(), pid)
        if found is None:
            raise HTTPException(404, "This photo isn't in the gallery any more.", headers=NEVER)
        return found

    async def run(request, threads, level, fn, *args):
        """fn on the gallery's threads; None when the browser has gone. Errors become plain answers."""
        try:
            out = await web.off_loop(request, fn, *args, threads=threads, level=level)
        except web.Gone:
            return None
        except gallery.CantOpen as e:
            service.photo_trouble.failed(e.kind, e.reason)
            raise HTTPException(STATUS.get(e.kind, 503), WORDS.get(e.kind, OFFLINE), headers=NEVER)
        service.photo_trouble.ok()
        return out

    def make_thumb(name: str, path: str, sid) -> bytes:
        with photocache.making("gallery-" + name):       # asked for twice at once: made once
            f = cache.get(name)
            if f is not None:
                try:
                    return f.read_bytes()
                except OSError:
                    pass
            data = gallery.picture(gallery.read(service.source_for(sid), path), gallery.THUMB_PX)
            cache.put(name, data)
        return data

    @r.get("/{pid}/thumb")
    async def thumb(pid: int, request: Request):
        path, size, sid = row(pid)
        name = gallery.thumb_name(service.spec_for(sid), path, size)
        f = cache.get(name)
        if f is not None:
            try:
                return Response(f.read_bytes(), media_type="image/jpeg", headers=KEPT)
            except OSError:                              # emptied this moment: made again
                pass
        if waiting["n"] >= WAITING_MAX:
            raise HTTPException(503, "Too many photos at once. Try again in a moment.",
                                headers={**NEVER, "Retry-After": "2"})
        waiting["n"] += 1
        try:
            data = await run(request, _thumbs, pool.DETECT, make_thumb, name, path, sid)
        finally:
            waiting["n"] -= 1
        return web.gone() if data is None else Response(data, media_type="image/jpeg", headers=KEPT)

    @r.get("/{pid}/full")
    async def full(pid: int, request: Request):
        path, _, sid = row(pid)
        data = await run(request, _opens, pool.INTERACTIVE, lambda: gallery.picture(
            gallery.read(service.source_for(sid), path), gallery.FULL_PX))
        return web.gone() if data is None else Response(data, media_type="image/jpeg", headers=KEPT)

    @r.get("/{pid}/clean")
    async def clean(pid: int, request: Request):
        path, _, sid = row(pid)
        data = await run(request, _opens, pool.INTERACTIVE, lambda: gallery.clean(service.source_for(sid), path))
        return web.gone() if data is None else Response(data, media_type="image/jpeg", headers={
            **KEPT, "Content-Disposition": 'inline; filename="trail-photo.jpg"'})

    @r.get("/{pid}/original")
    async def original(pid: int, request: Request):
        path, _, sid = row(pid)

        def get():
            src = service.source_for(sid)
            return gallery.local_file(src, path) or gallery.read(src, path)
        got = await run(request, _opens, pool.INTERACTIVE, get)
        if got is None:
            return web.gone()
        name = gallery.safe_name(path)
        if isinstance(got, bytes):
            # as FileResponse writes it: a name with letters outside ASCII goes in the encoded form
            head = f'filename="{name}"' if name.isascii() else f"filename*=utf-8''{quote(name)}"
            return Response(got, media_type="image/jpeg", headers={**NEVER, "Content-Disposition": "attachment; " + head})
        return FileResponse(got, media_type="image/jpeg", filename=name, headers=NEVER)

    async def picked(request: Request) -> list[int]:
        """The photo ids of a zip, from {"ids": [1, 2]}: 1 to ZIP_MAX of them, each once."""
        bad = HTTPException(422, f"Pick 1 to {ZIP_MAX} photos for one zip file.")
        raw = await request.body()
        if len(raw) > ZIP_BODY:
            raise bad
        try:
            body = json.loads(raw)
            ids = body.get("ids") if isinstance(body, dict) else None
        except (ValueError, RecursionError):
            raise bad from None
        if not isinstance(ids, list) or any(type(x) is not int or not 0 < x <= gallery.MAX_ID for x in ids):
            raise bad
        ids = list(dict.fromkeys(ids))
        if not 0 < len(ids) <= ZIP_MAX:
            raise bad
        return ids

    @r.post("/zip")
    async def zipped(request: Request):
        ids = await picked(request)
        rows = {x["photo_id"]: x for x in service.reader().execute(
            "SELECT photo_id, path, source_id, ts FROM photos WHERE status = 'done' AND photo_id IN "
            f"({','.join('?' * len(ids))})", ids)}
        if not rows:
            raise HTTPException(404, "These photos aren't in the gallery any more.", headers=NEVER)
        if waiting["zips"] >= ZIPS:
            raise HTTPException(503, "Two zip files are being made already. Try again when one is done.",
                                headers={**NEVER, "Retry-After": "30"})

        def one(z, pid):
            x = rows.get(pid)
            if x is None:
                z.missed(f"Photo {pid}", "It isn't in the gallery any more.")
                return b""
            try:
                data = gallery.read(service.source_for(x["source_id"]), x["path"])
            except gallery.CantOpen as e:
                service.photo_trouble.failed(e.kind, e.reason)
                z.missed(gallery.safe_name(x["path"]), WORDS.get(e.kind, OFFLINE))
                return b""
            return z.add(x["path"], x["ts"], data)

        async def body():
            waiting["zips"] += 1
            z = gallery.Zip()
            try:
                for pid in ids:
                    # beside the detector, not ahead of it: a big save doesn't hold up new photos
                    data = await web.off_loop(request, one, z, pid, threads=_opens, level=pool.DETECT)
                    for i in range(0, len(data), 1 << 18):
                        yield data[i:i + (1 << 18)]
                yield z.end()
            except web.Gone:
                return
            finally:
                waiting["zips"] -= 1
        return StreamingResponse(body(), media_type="application/zip", headers={
            **NEVER, "Content-Disposition": 'attachment; filename="trail-photos.zip"'})

    return r
