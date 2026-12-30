"""Routes of the Gallery (gallery.py). For the admin, and a Privileged share key given the Gallery (access.py): only its
cameras' photos, never one held back from it, copies without hidden details whichever route gives them, nothing kept by
its browser. Every other share key gets 403 on all of it (docs/legal-review-shared-photos.md). They only read, the zip's POST too: nothing here changes or deletes a photo.

    GET /api/v1/gallery                  a page of photos, newest first: ?limit= &cursor= &camera= (repeatable) &until=
                                         &animal= (only the photos of one choice of /animals; the answer repeats it)
    GET /api/v1/gallery/days             how many photos each day has: ?camera= &animal=
    GET /api/v1/gallery/animals          the choices of animal, with how many photos each has: ?camera=
    GET /api/v1/gallery/{id}/animals     what the server takes the photo for, and whether that can be fixed: admin only
    GET /api/v1/gallery/{id}/thumb       the whole photo, small
    GET /api/v1/gallery/{id}/full        the whole photo at screen size
    GET /api/v1/gallery/{id}/original    the untouched file, as a download
    GET /api/v1/gallery/{id}/clean       full size, written again from the pixels: no GPS or other hidden details
    POST /api/v1/gallery/zip             {"ids": [...]}: the originals of the photos the owner picked, as one zip
    POST /api/v1/gallery/zip/link        the same list -> {"url"}: an address a browser can download that zip from, once
    GET /api/v1/gallery/zip/{key}        that download; it needs the owner's sign-in like the rest (both: the
                                         admin only; a share key goes in a header, which a plain address can't send)

A photo that can't be shown answers an error with a plain message, never a stand-in picture: 404 when its file is gone,
415 when the file isn't a readable picture, 503 when its storage can't be reached now (or too many wait: try again).

How it stays light: small pictures are made by THUMB_THREADS threads of their own and wait their turn at the photo
storage next to the detector, not ahead of it, so a fast scroll slows neither new photos nor the other pages. One that
scrolled away before its turn is dropped (web.off_loop).
"""
from __future__ import annotations

import json
import os
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse

from . import access, corrections, db, gallery, photocache, web
from .models import LABEL_PREFIX, LABELS, group_key, group_label
from .sources import pool

THUMB_THREADS = 1 if (os.cpu_count() or 1) <= 2 else 2
OPEN_THREADS = 2
WAITING_MAX = 300                # small pictures asked for and not made yet; more are told to try again
CAMERAS_MAX = 500
ZIP_MAX = 50                     # photos in one zip
ZIPS = 2                         # zips made at once
LINK_SECONDS = 120               # how long a zip's address waits for its download
LINKS_MAX = 50
ZIP_BODY = 4000                  # bytes: 50 ids of 19 digits are a quarter of it
STATUS = {photocache.MISSING: 404, photocache.UNREADABLE: 415}
WORDS = {photocache.MISSING: "This photo's file isn't in the photo folder any more.",
         photocache.UNREADABLE: "This photo's file is damaged and can't be opened."}
OFFLINE = "The photo storage can't be reached right now. Try again in a minute."
NEVER = {"Cache-Control": "no-store"}
NONE, PEOPLE = "none", "people"  # the two choices of animal that are none; the others go by the Season log's groups
UNKNOWN = "That isn't an animal this server knows."
# private: only the owner's own browser keeps it, and never for someone signed in another way
KEPT = {"Cache-Control": "private, max-age=86400", "Vary": "Authorization, X-API-Token, Cookie"}

_thumbs = ThreadPoolExecutor(THUMB_THREADS, thread_name_prefix="gallery-small")
_opens = ThreadPoolExecutor(OPEN_THREADS, thread_name_prefix="gallery-open")


def animal_key(label: str) -> str:
    """The choice of one label: its Season log group, but for a label named like NONE or PEOPLE."""
    return LABEL_PREFIX + label if label in (NONE, PEOPLE) else group_key(label)


def router(service, admin, save=None) -> APIRouter:
    # Who may open the Gallery, decided here and nowhere else: `who` guards every route, and every photo a route lists or
    # opens goes through cams(), row() or the zip's own list, each limited to the cameras its caller may see
    # (Principal.allowed; None: every camera) and the photos it may open (web.open_photo). `admin`: the admin, or a share
    # key with the gallery scope. `save`: the same, for the routes that give copies to keep. api.share_gate checks first.
    who, save = admin, save or admin

    r = APIRouter(prefix="/api/v1/gallery", tags=["gallery"], dependencies=[Depends(who)])
    cache = service.gallery_cache
    waiting = {"n": 0, "zips": 0}                # only touched on the event loop

    def kept(p: access.Principal) -> dict:
        """The admin's browser may keep a picture; a share key's keeps none, so a revoked key shows nothing more."""
        return KEPT if p.admin else NEVER

    def mine(p: access.Principal) -> list[str] | None:
        """The cameras this caller may see; None: every one."""
        allowed = p.allowed(service.reader())
        return None if allowed is None else sorted(allowed)

    def cams(camera: list[str], p: access.Principal) -> list[str] | None:
        """The cameras asked for that this caller may see (none asked for: all of those)."""
        if len(camera) > CAMERAS_MAX:
            raise HTTPException(422, f"at most {CAMERAS_MAX} cameras at once")
        allowed = mine(p)
        if not camera:
            return allowed
        return sorted(set(camera) if allowed is None else set(camera) & set(allowed))

    def seen(p: access.Principal):
        """The photos this caller may open (gallery._only's may); None: every one."""
        return None if p.admin else web.open_photo(p)

    def only(animal: str | None, p: access.Principal):
        """seen(), and of those only the photos of this choice of animal. A share key gets the same "unknown" for people
        and vehicles as for any word, and for an animal that's only in photos it can't see."""
        if animal is None:
            return seen(p)
        if animal == NONE:
            what = gallery.NO_ANIMAL
        elif animal == PEOPLE and p.admin:
            what = web.PEOPLE_PHOTO
        elif animal == "deer_all":
            what = gallery.with_animal(corrections.group_labels(animal))
        else:
            label = group_label(animal)
            known = {*LABELS, *(getattr(service.classifier, "classes", None) or [])} - {NONE}
            if animal_key(label) != animal or label not in known and label not in gallery.animals(
                    service.reader(), mine(p), seen(p))[0]:
                raise HTTPException(422, UNKNOWN)
            what = gallery.with_animal([label])
        return gallery.both(seen(p), what)

    @r.get("/animals")
    def animals(camera: list[str] = Query([]), p: access.Principal = Depends(who)):
        c, at, may = service.reader(), cams(camera, p), seen(p)
        by, deer = gallery.animals(c, at, may)
        n = {**{animal_key(lab): k for lab, k in by.items()}, "deer_all": deer}
        names = {animal_key(lab): name for lab, name in ((lab, web.group_defs({lab})[group_key(lab)][0]) for lab in by)}
        names["deer_all"] = web.group_defs({"deer"})["deer_all"][0]
        out = [{"key": k, "name": names[k], "photos": n[k]} for k in web.group_order(n)]
        out.append({"key": NONE, "name": "No animal", "photos": gallery.count(c, at, gallery.both(may, gallery.NO_ANIMAL))})
        if p.admin:
            out.append({"key": PEOPLE, "name": "People or vehicles", "photos": gallery.count(c, at, web.PEOPLE_PHOTO)})
        return {"animals": [x for x in out if x["photos"]]}

    @r.get("/{pid}/animals")
    def photo_animals(pid: int, p: access.Principal = Depends(who)):
        """For "Wrong animal?" on the open photo: what it counts as; fixable: a fix has something to go on (corrections
        work on the boxes the detector found); visit: the Season log card it's on, when that has more photos."""
        if not p.admin:                          # fixing is the owner's (access.SHARE_ROUTES leaves this route out too)
            raise HTTPException(403, "this is a read-only share key: it can't do that")
        c = service.reader()
        x = c.execute("SELECT ts FROM photos WHERE photo_id = ? AND status = 'done'", (pid,)).fetchone() \
            if 0 < pid <= gallery.MAX_ID else None
        if x is None:
            raise HTTPException(404, "This photo isn't in the gallery any more.", headers=NEVER)
        rows = c.execute("SELECT label, count, confidence, id_source, visit_id FROM sightings WHERE photo_id = ? "
                         "ORDER BY label", (pid,)).fetchall()
        said, fixable = None, db.usable_ts(x["ts"])      # one without a usable date is never counted: nothing to fix
        if fixable:
            try:
                boxes = corrections.resolve(c, service.settings, {"photo_id": pid})[pid]
                if not rows and all(b["fix"] for b in boxes):
                    said = next((corrections.NAMES.get(b["fix"], b["fix"]) for b in boxes if b["fix"] != corrections.EXTRA), None)
            except LookupError:
                fixable = False
        return Response(web.json_body({
            "animals": [{"label": r["label"], "name": LABELS.get(r["label"], r["label"].title()), "count": r["count"],
                         "confidence": r["confidence"], "id_source": r["id_source"]} for r in rows],
            "said": said, "fixable": fixable,
            "visit": web.visit_card(c, x["ts"], rows, service.settings.visit_gap_minutes, service.settings.zone) if fixable else None}),
            media_type="application/json", headers=NEVER)

    @r.get("")
    def photos(limit: int = Query(120, ge=1, le=200), cursor: str | None = None, camera: list[str] = Query([]),
               until: str | None = None, animal: str | None = None, p: access.Principal = Depends(who)):
        try:
            at = None if cursor is None else gallery.decode_cursor(cursor)
            before = None if until is None else gallery.day_after(until)
        except ValueError as e:
            raise HTTPException(422, str(e))
        out = gallery.page(service.reader(), limit, at, cams(camera, p), before, only(animal, p))
        if animal is not None:                   # how a client knows it from a server too old to filter
            out["animal"] = animal
        if not p.admin:                          # the size of the original isn't the size of the copy it can save
            for x in out["photos"]:
                x["size"] = None
        return out

    @r.get("/days")
    def days(camera: list[str] = Query([]), animal: str | None = None, p: access.Principal = Depends(who)):
        out = gallery.days(service.reader(), cams(camera, p), only(animal, p))
        return out if animal is None else {**out, "animal": animal}

    def row(pid: int, p: access.Principal):
        web.share_photo(service.reader(), p, pid)        # a share key: 403 unless it may open this photo
        found = gallery.photo_row(service.reader(), pid, mine(p))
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
    async def thumb(pid: int, request: Request, p: access.Principal = Depends(who)):
        path, size, sid = row(pid, p)
        name = gallery.thumb_name(service.spec_for(sid), path, size)
        f = cache.get(name)
        if f is not None:
            try:
                return Response(f.read_bytes(), media_type="image/jpeg", headers=kept(p))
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
        return web.gone() if data is None else Response(data, media_type="image/jpeg", headers=kept(p))

    @r.get("/{pid}/full")
    async def full(pid: int, request: Request, p: access.Principal = Depends(who)):
        path, _, sid = row(pid, p)
        data = await run(request, _opens, pool.INTERACTIVE, lambda: gallery.picture(
            gallery.read(service.source_for(sid), path), gallery.FULL_PX))
        return web.gone() if data is None else Response(data, media_type="image/jpeg", headers=kept(p))

    @r.get("/{pid}/clean")
    async def clean(pid: int, request: Request, p: access.Principal = Depends(save)):
        path, _, sid = row(pid, p)
        data = await run(request, _opens, pool.INTERACTIVE, lambda: gallery.clean(service.source_for(sid), path))
        return web.gone() if data is None else Response(data, media_type="image/jpeg", headers={
            **kept(p), "Content-Disposition": 'inline; filename="trail-photo.jpg"'})

    @r.get("/{pid}/original")
    async def original(pid: int, request: Request, p: access.Principal = Depends(save)):
        path, _, sid = row(pid, p)
        if not p.admin:                          # never the file itself: it may hold a GPS position or a serial number
            data = await run(request, _opens, pool.INTERACTIVE, lambda: gallery.clean(service.source_for(sid), path))
            return web.gone() if data is None else Response(data, media_type="image/jpeg", headers={
                **NEVER, "Content-Disposition": 'attachment; filename="trail-photo.jpg"'})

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

    links: dict[str, tuple[float, list[int]]] = {}       # one-use addresses: key -> (until, ids); in memory only

    @r.post("/zip/link")
    async def zip_link(request: Request):
        ids, now = await picked(request), time.monotonic()
        for k in [k for k, (until, _) in links.items() if until < now]:
            del links[k]
        while len(links) >= LINKS_MAX:
            del links[next(iter(links))]
        key = secrets.token_urlsafe(24)
        links[key] = (now + LINK_SECONDS, ids)
        return Response(json.dumps({"url": f"{r.prefix}/zip/{key}"}), media_type="application/json", headers=NEVER)

    @r.get("/zip/{key}")
    async def zip_get(key: str, request: Request, p: access.Principal = Depends(who)):
        until, ids = links.pop(key, (0, []))
        if not ids or until < time.monotonic():
            raise HTTPException(404, "This download has been used or has run out. Go back to the Gallery and save again.",
                                headers=NEVER)
        return zip_of(request, ids, p)

    @r.post("/zip")
    async def zipped(request: Request, p: access.Principal = Depends(save)):
        return zip_of(request, await picked(request), p)

    def zip_of(request: Request, ids: list[int], p: access.Principal) -> Response:
        rows = gallery.photo_rows(service.reader(), ids, mine(p), seen(p))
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
            # a share key: clean copies, named by their time, never by the file's own name
            path = x["path"] if p.admin else f"trail-photo {(x['ts'] or 'no date')[:16].replace('T', ' ').replace(':', '.')}.jpg"
            try:
                data = (gallery.read if p.admin else gallery.clean)(service.source_for(x["source_id"]), x["path"])
            except gallery.CantOpen as e:
                service.photo_trouble.failed(e.kind, e.reason)
                z.missed(gallery.safe_name(path), WORDS.get(e.kind, OFFLINE))
                return b""
            return z.add(path, x["ts"], data)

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
