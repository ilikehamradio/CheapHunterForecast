"""Routes of the web app's "Teach it" page (teach.py). Admin token only: share keys get 403, and the crops never
leave this server except to the admin's own browser.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field

from .body import Body
from . import corrections, db, photocache, teach, web

CANT_OPEN = "This photo can't be opened right now."
SKIP_MOST = 1000                # photo ids the page may leave out of /next


class LabelIn(Body):
    det_id: int
    label: str = Field(..., max_length=32)


def router(service, admin) -> APIRouter:
    s = service.settings
    r = APIRouter(prefix="/web/api/teach", tags=["web app: teach"], dependencies=[Depends(admin)])

    def photo_of(det_id):
        x = service.reader().execute("SELECT photo_id FROM detections WHERE det_id = ?", (det_id,)).fetchone()
        return x[0] if x else None

    def corrections_learn():
        fn = getattr(service, "request_learning", None)
        if fn is not None:
            fn()

    def changed(det_id, pid=None):
        """A label counts at once (pipeline.labeled_from_rows): the photo is counted again, in the same transaction."""
        pid = pid if pid is not None else photo_of(det_id)
        if pid is not None:
            corrections.recount_around(service.reader(), s, [pid])

    def clf():
        c = service.classifier
        if not teach.has_embedder(c):
            raise HTTPException(409, "Teaching needs the animal models first: get them in Settings → Advanced → Detection models")
        return c

    def state():
        out = teach.progress(service.reader(), clf(), s)
        out["reclassify_pending"] = service.reclassify_pending
        out["last_reclassify"] = service.last_reclassify
        return out

    @r.get("")
    def get_state():
        return state()

    @r.get("/next")
    def next_crops(limit: int = 12, skip_photos: str = ""):
        skip = [int(x) for x in skip_photos.split(",")[-SKIP_MOST:] if x.isdecimal() and x.isascii()]
        return {"crops": teach.candidates(service.reader(), clf(), s, max(1, min(limit, 48)), skip)}

    @r.get("/photo/{photo_id}")
    def photo_crops(photo_id: int):
        # the photo viewer's "Wrong animal?": this photo's animals, to label first
        return teach.photo_crops(service.reader(), clf(), s, photo_id)

    def picture(path, sid, box, boxes, view, outline):
        """The picture, or None when the photo can't be read (why: the web app's banner and the log, like any photo)."""
        try:
            im = web.load_photo(service.source_for(sid), path)
        except web.Unavailable as e:
            service.photo_trouble.failed(e.kind, e.reason)
            return None
        service.photo_trouble.ok()
        return teach.crop_jpeg(im, box, boxes, view, outline)

    # async, with the read on the photo threads (web.off_loop): a slow photo source holds up no other page
    @r.get("/crop/{det_id}")
    async def crop(det_id: int, request: Request, view: str = "", outline: int = 1):
        if view not in teach.VIEWS:
            raise HTTPException(422, "view is all, photo, small, or left out")
        never = {"Cache-Control": "no-store"}
        con = service.reader()
        try:
            path, sid, pid, box = teach.crop_row(con, det_id)
        except LookupError:
            raise HTTPException(404, "no such box", headers=never)
        got = None
        if box is not None:                      # None: its stored place is junk, or outside the photo
            boxes = teach.counted_boxes(con, s, pid) if view == "all" else []
            try:
                got = await web.off_loop(request, picture, path, sid, box, boxes, view, bool(outline))
            except web.Gone:
                return web.gone()
        if got is None:
            raise HTTPException(503, CANT_OPEN, headers=never)
        data, area = got
        # not for long: a box's number can be used again after a restore
        head = {"Cache-Control": "private, max-age=600"}
        if area:
            head["X-CHF-Area"] = ",".join(f"{v:.5f}" for v in area)
        return Response(data, media_type="image/jpeg", headers=head)

    @r.post("/label")
    def label(body: LabelIn):
        c = clf()
        if not teach.valid_label(body.label, c.head()[0]):
            raise HTTPException(422, f"unknown label {body.label!r}")
        try:
            with db.transaction(service.reader()) as con:       # the label and its counts, or neither
                teach.add_label(con, body.det_id, body.label, s.zone)
                changed(body.det_id)
        except LookupError as e:
            raise HTTPException(404, str(e))
        corrections_learn()
        return state()

    @r.delete("/label/{det_id}")
    def undo(det_id: int):
        pid = photo_of(det_id)
        with db.transaction(service.reader()) as con:
            teach.undo_label(con, det_id, s.zone)
            changed(det_id, pid)
        corrections_learn()
        return state()

    @r.delete("/labels")
    def clear():
        with db.transaction(service.reader()) as c:
            pids = [x[0] for x in c.execute("SELECT DISTINCT photo_id FROM user_labels WHERE photo_id IS NOT NULL")]
            teach.clear_labels(c, s.zone)
            corrections.recount_around(c, s, pids)
        corrections_learn()
        return state()

    @r.post("/train")
    def train():
        try:
            info = teach.train(service.reader(), clf(), s)
        except ValueError as e:
            raise HTTPException(400, str(e))
        service.request_reclassify()
        return {**state(), "result": info}

    @r.post("/revert")
    def revert():
        teach.revert(clf(), s)
        service.request_reclassify()
        return state()

    return r
