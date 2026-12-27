"""Routes of the web app's "Teach it" page (teach.py). Admin token only: share keys get 403, and the crops never
leave this server except to the admin's own browser.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field

from .body import Body
from . import corrections, db, teach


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
    def next_crops(limit: int = 12):
        return {"crops": teach.candidates(service.reader(), clf(), s, max(1, min(limit, 48)))}

    @r.get("/photo/{photo_id}")
    def photo_crops(photo_id: int):
        # the photo viewer's "Wrong animal?": this photo's animals, to label first
        return teach.photo_crops(service.reader(), clf(), s, photo_id)

    @r.get("/crop/{det_id}")
    def crop(det_id: int):
        try:
            data = teach.crop_jpeg(service.reader(), service.storages, det_id)
        except LookupError:
            raise HTTPException(404, "no such box")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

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
