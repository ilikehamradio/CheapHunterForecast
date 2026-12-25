"""Re-check photos below a confidence: label their animal boxes again with the current model, in the background.

One job at a time, kept in meta (META) so it carries on after a restart where it stopped: {"below": the confidence
under which a box is checked again (1.0 or more: every box), "after": the last box done, "total", "done",
"reason": in plain words for the owner, "started_at"}. Each step takes BATCH boxes in box order, labels them
again (teach.rescore: the head and the owner's lookalikes; the owner's own labels live apart in user_labels and
always win, so a re-check never overwrites them), counts the photos whose labels changed again, and saves where it
got to. The service runs it on a thread of its own at a low priority (nice), pausing while new photos wait to be
processed, with its progress in the owner's status (progress.Jobs, kind "recheck").

Boxes the owner labeled (label_source 'user') are never in it. Each label it changes is in label_history under
"recheck:<job id>", so a whole run can be put back (labelhist.undo_job).

Today it works from the stored embeddings (no photo is read), which is what "Wrong animal?" needs: the server
learned lookalikes or trained its correction. A model switch that needs every image looked at again can reuse it
with its own step (re-embedding from the photo, as teach.backfill does).
"""
from __future__ import annotations

import json
import logging
import time

from . import db, teach

log = logging.getLogger(__name__)
META = "recheck_job"
BATCH = 500
EVERY = 1.0          # below=EVERY or more: every box with an embedding


def _where(below: float) -> tuple[str, list]:
    if below >= EVERY:
        return "1 = 1", []
    return "(d.label_prob IS NULL OR d.label_prob < ?)", [below]


def state(con) -> dict | None:
    try:
        v = json.loads(db.get_meta(con, META) or "null")
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def request(con, below: float, reason: str, zone) -> dict:
    """Start a re-check of every box under confidence below (or widen and restart the one running: it starts
    from the first box again, with the larger of the two thresholds)."""
    old = state(con)
    below = max(float(below), float(old["below"])) if old else float(below)
    w, args = _where(below)
    total = con.execute(f"SELECT count(*) FROM embeddings e JOIN detections d USING (det_id) WHERE {w} AND {teach.NOT_USER}",
                        args).fetchone()[0]
    job = {"id": time.time_ns(), "below": below, "after": 0, "done": 0, "total": total, "reason": reason,
           "started_at": db.now_local(zone), "changed": 0, "photos": 0}
    with con:
        db.set_meta(con, META, json.dumps(job))
    return job


def step(con, classifier, s, known=None, foreign: bool = False, batch: int = BATCH) -> dict | None:
    """One batch of the job; returns the job (finished: "finished": True, and it's cleared), or None if there's
    none."""
    job = state(con)
    if job is None:
        return None
    w, args = _where(job["below"])
    rows = con.execute(f"SELECT {teach.RESCORE_COLS} FROM embeddings e JOIN detections d USING (det_id) "
                       f"WHERE e.det_id > ? AND {w} AND {teach.NOT_USER} ORDER BY e.det_id LIMIT ?",
                       (job["after"], *args, batch)).fetchall()
    if not rows:
        with con:
            con.execute("DELETE FROM meta WHERE key = ?", (META,))
        log.info("re-check done: %s", job)
        return {**job, "finished": True}
    changed, _, photos = teach.rescore(con, classifier, rows, known, foreign, job=f"recheck:{job.get('id')}")
    if photos:
        teach.recount_photos(con, s, sorted(photos))
    job.update(after=rows[-1]["det_id"], done=job["done"] + len(rows), changed=job["changed"] + changed,
               photos=job["photos"] + len(photos))
    job["total"] = max(job["total"], job["done"])
    cur = state(con)
    if cur is None or cur.get("id") != job.get("id"):
        return cur                       # restarted meanwhile (a new correction): that one goes on
    with con:
        db.set_meta(con, META, json.dumps(job))
    return job
