"""Routes of the re-check (recheck.py) and the species-model switch (switch.py), for the web app and the CheapHunter
app. Admin token only: share keys get 403 on every route.

    GET    /api/v1/recheck                  the job (progress, paused), the switch notice, the model in use, the
                                            latest runs that changed labels
    GET    /api/v1/recheck/estimate?below=  how many boxes and photos a re-check with this threshold would read
    POST   /api/v1/recheck/pause            pause it (it stays where it is, also across a restart)
    POST   /api/v1/recheck/resume           carry on
    GET    /api/v1/recheck/changes?job=     what a run changed, old against new (See what changed)
    POST   /api/v1/recheck/undo             put back what a run changed: {job}; the owner's labels stay
    POST   /api/v1/recheck/notice/dismiss   close the "switched to BioCLIP 2" notice
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from .body import Body
from . import db, labelhist, models, recheck, switch, teach


class JobIn(Body):
    job: str = Field(..., pattern=r"^recheck:\d{1,24}$")


def router(service, admin) -> APIRouter:
    s = service.settings
    r = APIRouter(prefix="/api/v1/recheck", tags=["recheck"])

    def out() -> dict:
        con = service.reader()
        clf = service.classifier
        eid = models.embedder_of(clf)
        job = recheck.state(con)
        if job is not None:
            job = {k: job.get(k) for k in ("id", "embed", "phase", "below", "done", "total", "photos_total", "changed",
                                            "photos", "failed", "reason", "started_at", "paused")}
            job["job"] = f"recheck:{job['id']}"
            left = max(0, (job["total"] or 0) - (job["done"] or 0))
            job["minutes_left"] = round(left * recheck.SECONDS_PER_BOX.get(eid or "", 0.25) / 60) if job["embed"] else None
        return {"job": job, "notice": switch.notice(con), "below": s.recheck_below,
                "model": None if eid is None else {"id": eid, "name": models.EMBEDDERS[eid]["name"]},
                "learns": teach.has_embedder(clf), "runs": recheck.last_jobs(con)}

    @r.get("")
    def get(p=Depends(admin)):
        return out()

    @r.get("/estimate")
    def estimate(below: float = Query(..., ge=0.3, le=1.0), p=Depends(admin)):
        con = service.reader()
        job = recheck.state(con)
        if (job or {}).get("embed"):
            return recheck.counts(con, below, job["cutoff"])
        # no photo re-read running: what one would read if the model changed now (BioCLIP 2 not downloaded yet)
        c = recheck.counts(con, below, fresh=True)
        c["minutes"] = round(c["boxes"] * recheck.SECONDS_PER_BOX["bioclip2"] / 60)  # read with the new model
        return {**c, "if_switched": True}

    @r.post("/pause")
    def pause(p=Depends(admin)):
        service.recheck_pause(True)
        return out()

    @r.post("/resume")
    def resume(p=Depends(admin)):
        service.recheck_pause(False)
        return out()

    @r.get("/changes")
    def changes(job: str = Query(..., pattern=r"^recheck:\d{1,24}$"), limit: int = Query(100, ge=1, le=500),
                offset: int = Query(0, ge=0), p=Depends(admin)):
        return recheck.changes(service.reader(), job, limit, offset)

    @r.post("/undo")
    def undo(body: JobIn, p=Depends(admin)):
        con = service.reader()
        if not con.execute("SELECT 1 FROM label_history WHERE job = ? LIMIT 1", (body.job,)).fetchone():
            raise HTTPException(404, "no such re-check")
        photos = labelhist.undo_job(con, body.job, s.zone)
        if photos:
            with db.patient():                   # the labels are back: their counts always follow
                teach.recount_photos(service.reader(), s, photos)
            service.request_forecast()
        return {"photos": len(photos), **out()}

    @r.post("/notice/dismiss")
    def dismiss(p=Depends(admin)):
        switch.dismiss(service.reader())
        return out()

    return r
