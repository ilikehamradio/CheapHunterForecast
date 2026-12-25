"""Re-check photos below a confidence: label their animal boxes again with the current model, in the background.

One job at a time, kept in meta (META) so it carries on after a restart where it stopped: {"below": the confidence
under which a box is checked again (1.0 or more: every box), "after": the last box done, "total", "done",
"reason": in plain words for the owner, "started_at"}. Each step takes BATCH boxes in box order, labels them
again (teach.rescore: the head and the owner's lookalikes; the owner's own labels live apart in user_labels and
always win, so a re-check never overwrites them), counts the photos whose labels changed again, and saves where it
got to. The service runs it on a thread of its own at a low priority (nice), pausing while new photos wait to be
processed, with its progress in the owner's status (progress.Jobs, kind "recheck").

Boxes the owner labeled (label_source 'user') are never in it. Each label it changes is in label_history under
"recheck:<job id>", so a whole run can be put back (labelhist.undo_job) and listed (changes).

The "embed" mode (request_embed, after the embedder changed: switch.py) reads the photos again: the stored
embeddings are the old model's, so each box is cropped from its photo and embedded with the new one, BATCH_PHOTOS
photos a step, in photo order. First the photos with a box the owner labeled (phase "owner": their new embeddings
let what the owner taught be trained again, which the service does when the phase ends: job "retrain"), then the
photos with an animal box from before the switch (det_id <= cutoff) the old model was less than "below" sure of, or
couldn't classify (phase "below"). Boxes it was sure of keep their label.

The owner can pause and resume it (PAUSE_META); the job stays where it is, also across a restart.
"""
from __future__ import annotations

import json
import logging
import time

from . import db, labelhist, models, pipeline, teach

log = logging.getLogger(__name__)
META = "recheck_job"
PAUSE_META = "recheck_paused"
BATCH = 500
BATCH_PHOTOS = 10
EVERY = 1.0          # below=EVERY or more: every box with an embedding
SECONDS_PER_BOX = {"bioclip": 0.1, "bioclip2": 0.25}   # for the time estimate (a 4-core home server; int8)


def _where(below: float) -> tuple[str, list]:
    if below >= EVERY:
        return "1 = 1", []
    return "(d.label_prob IS NULL OR d.label_prob < ?)", [below]


def state(con) -> dict | None:
    try:
        v = json.loads(db.get_meta(con, META) or "null")
    except ValueError:
        return None
    if not isinstance(v, dict):
        return None
    v["paused"] = paused(con)
    return v


def paused(con) -> bool:
    return db.get_meta(con, PAUSE_META) == "1"


def pause(con, on: bool = True) -> dict | None:
    """Pause (on) or resume the job. Returns it, or None if there's none (a pause is then dropped)."""
    with con:
        if on and db.get_meta(con, META):
            db.set_meta(con, PAUSE_META, "1")
        else:
            con.execute("DELETE FROM meta WHERE key = ?", (PAUSE_META,))
    return state(con)


def _save(con, job: dict) -> None:
    db.set_meta(con, META, json.dumps({k: v for k, v in job.items() if k != "paused"}))


def request(con, below: float, reason: str, zone) -> dict:
    """Start a re-check of every box under confidence below (or widen and restart the one running: it starts
    from the first box again, with the larger of the two thresholds). A re-check that reads photos (embed mode)
    goes on first; this one starts when it's done."""
    old = state(con)
    if old and old.get("embed"):
        old["then_every"] = max(float(below), float(old.get("then_every") or 0))
        with con:
            _save(con, old)
        return old
    below = max(float(below), float(old["below"])) if old else float(below)
    w, args = _where(below)
    total = con.execute(f"SELECT count(*) FROM embeddings e JOIN detections d USING (det_id) WHERE {w} AND {teach.NOT_USER}",
                        args).fetchone()[0]
    job = {"id": time.time_ns(), "below": below, "after": 0, "done": 0, "total": total, "reason": reason,
           "started_at": db.now_local(zone), "changed": 0, "photos": 0}
    with con:
        _save(con, job)
    return job


# --------------------------------------------------------------------------- embed mode (a new embedder)
def _box_sets(below: float, cutoff: int, fresh: bool = False) -> tuple[str, str, list]:
    """SQL for (any box the embed job reads, the owner's ones) and the first one's parameters: animal boxes from
    before the switch with no embedding from the new model: the owner's, the unclassified ones, those under below.
    The owner's take [cutoff]. fresh: as if the switch were now (every box counts, embedding or not)."""
    base = ("d.cat = 'animal' AND d.label IS NOT NULL AND d.det_id <= ? AND COALESCE(d.flag, '') != 'repeat'"
            + ("" if fresh else " AND NOT EXISTS (SELECT 1 FROM embeddings e WHERE e.det_id = d.det_id)"))
    if below < EVERY:
        return (f"{base} AND (d.label_source IN ('user', 'unclassified') OR d.label_prob IS NULL OR d.label_prob < ?)",
                f"{base} AND d.label_source = 'user'", [cutoff, below])
    return base, f"{base} AND d.label_source = 'user'", [cutoff]


def counts(con, below: float, cutoff: int | None = None, fresh: bool = False) -> dict:
    """What an embed re-check with this threshold would read: {"boxes", "photos", "owner", "minutes"} (minutes: a
    rough estimate on a 4-core home server), for the setting's "this would check..." line before it starts.
    fresh: what a switch now would read (before BioCLIP 2 is downloaded)."""
    if cutoff is None:
        cutoff = con.execute("SELECT COALESCE(max(det_id), 0) FROM detections").fetchone()[0]
    anyset, owner, args = _box_sets(float(below), cutoff, fresh)
    boxes, photos = con.execute(f"SELECT count(*), count(DISTINCT d.photo_id) FROM detections d WHERE {anyset}",
                                args).fetchone()
    mine = con.execute(f"SELECT count(*) FROM detections d WHERE {owner}", [cutoff]).fetchone()[0]
    eid = db.get_meta(con, "embedder") or "bioclip"
    return {"boxes": boxes, "photos": photos, "owner": mine, "below": float(below),
            "minutes": round(boxes * SECONDS_PER_BOX.get(eid, 0.25) / 60)}


def request_embed(con, below: float, reason: str, zone, cutoff: int) -> dict:
    """Start the embed re-check (after the embedder changed, switch.py), replacing any job: a re-check from stored
    embeddings would use the old model's."""
    c = counts(con, below, cutoff)
    job = {"id": time.time_ns(), "embed": True, "phase": "owner", "below": float(below), "cutoff": int(cutoff),
           "after": 0, "done": 0, "total": c["boxes"], "photos_total": c["photos"], "reason": reason,
           "started_at": db.now_local(zone), "changed": 0, "photos": 0, "failed": 0}
    with con:
        _save(con, job)
    return job


def rethreshold(con, below: float) -> dict | None:
    """The owner changed the threshold while an embed re-check runs: go on with the new one (the boxes done stay
    done; a lower threshold just leaves more of the rest as they are)."""
    job = state(con)
    if not job or not job.get("embed"):
        return job
    c = counts(con, below, job["cutoff"])
    job.update(below=float(below), total=job["done"] + c["boxes"], photos_total=c["photos"])
    if job["phase"] == "below":
        job["after"] = 0                     # a higher threshold adds boxes in photos already passed
    with con:
        _save(con, job)
    return state(con)


def _embed_step(con, classifier, s, source, known, foreign, batch_photos) -> dict:
    job = state(con)
    anyset, owner, args = _box_sets(job["below"], job["cutoff"])
    which, wargs = (owner, [job["cutoff"]]) if job["phase"] == "owner" else (anyset, args)
    pids = [r[0] for r in con.execute(f"SELECT DISTINCT d.photo_id FROM detections d WHERE {which} AND d.photo_id > ? "
                                      "ORDER BY d.photo_id LIMIT ?", (*wargs, job["after"], batch_photos))]
    if not pids:
        if job["phase"] == "owner":
            job.update(phase="below", after=0, retrain=True)
        else:
            job["finished"] = True
        return job
    from .extract import _decode_half
    fp = getattr(classifier, "fingerprint", None)
    model = models.model_name(classifier)
    tag = f"recheck:{job['id']}"
    changed, photos = 0, set()
    for pid in pids:
        row = con.execute("SELECT path, source_id FROM photos WHERE photo_id = ?", (pid,)).fetchone()
        dets = con.execute(f"SELECT {labelhist._COLS}, x, y, w, h FROM detections d WHERE d.photo_id = ? AND {anyset}",
                           (pid, *args)).fetchall()
        if row is None or not dets:
            continue
        try:
            im, _ = _decode_half(pipeline._reader(source, row["source_id"]).read(row["path"]))
            V = classifier.embed_many([models.square_crop(im, (d["x"], d["y"], d["w"], d["h"])) for d in dets])
        except Exception as e:
            log.info("re-check: photo %s couldn't be read: %s", row["path"], e)
            job["failed"] = job.get("failed", 0) + 1
            job["done"] += len(dets)
            continue
        teach._immediate(con)
        try:
            for d, v in zip(dets, V):
                lab, p1, _src, alt, p2 = classifier.classify_vec(v)
                blob = pipeline.pack(v)
                con.execute("INSERT OR REPLACE INTO embeddings (det_id, vec) VALUES (?, ?)", (d["det_id"], blob))
                con.execute("UPDATE user_labels SET vec = ? WHERE det_id = ?", (blob, d["det_id"]))
                if d["label_source"] == "user":
                    continue                                   # the owner's label: never changed
                if not (foreign or teach._own(d, known) or lab == d["label"]):
                    continue                                   # another model's label, as everywhere else
                if lab != d["label"]:
                    labelhist.record(con, [(d, lab, p1, "model", model)], tag)
                    changed += 1
                    photos.add(pid)
                con.execute("UPDATE detections SET label = ?, label_prob = ?, label_source = 'model', alt_label = ?, "
                            "alt_prob = ?, label_head = ?, label_model = ? WHERE det_id = ? "
                            "AND COALESCE(label_source, '') != 'user'", (lab, p1, alt, p2, fp, model, d["det_id"]))
            con.commit()
        except Exception:
            con.rollback()
            raise
        job["done"] += len(dets)
    if photos:
        teach.recount_photos(con, s, sorted(photos))
    job.update(after=pids[-1], changed=job["changed"] + changed, photos=job["photos"] + len(photos))
    job["total"] = max(job["total"], job["done"])
    return job


def step(con, classifier, s, known=None, foreign: bool = False, batch: int = BATCH, source=None,
         batch_photos: int = BATCH_PHOTOS) -> dict | None:
    """One batch of the job; returns the job (finished: "finished": True, and it's cleared; paused: unchanged, with
    "paused": True), or None if there's none. source: the photo source, for the embed mode (without it an embed
    job waits)."""
    job = state(con)
    if job is None:
        return None
    if job.get("paused"):
        return job
    if job.get("embed"):
        if source is None or models.embedder_of(classifier) is None:
            return job
        job = _embed_step(con, classifier, s, source, known, foreign, batch_photos)
        cur = state(con)
        if cur is None or cur.get("id") != job.get("id"):
            return cur
        if job.get("finished"):
            with con:
                con.execute("DELETE FROM meta WHERE key = ?", (META,))
            log.info("re-check (new model) done: %s", job)
            if job.get("then_every"):                     # a correction came in meanwhile: that re-check now
                request(con, job["then_every"], "Checking your photos again with what you taught it", s.zone)
            return job
        with con:
            _save(con, job)
        return job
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
        _save(con, job)
    return job


# --------------------------------------------------------------------------- what a run changed
def last_jobs(con, limit: int = 5) -> list[dict]:
    """The latest re-check runs that changed labels, newest first: {"job", "boxes", "photos", "at", "undone"}."""
    rows = con.execute("SELECT job, count(DISTINCT det_id) AS boxes, count(DISTINCT photo_id) AS photos, "
                       "max(changed_at) AS at FROM label_history WHERE job LIKE 'recheck:%' GROUP BY job "
                       "ORDER BY max(hist_id) DESC LIMIT ?", (limit,)).fetchall()
    undone = {r[0][len("undo:"):] for r in con.execute(
        "SELECT DISTINCT job FROM label_history WHERE job LIKE 'undo:recheck:%'")}
    return [{"job": r["job"], "boxes": r["boxes"], "photos": r["photos"], "at": r["at"], "undone": r["job"] in undone}
            for r in rows]


def changes(con, job: str, limit: int = 200, offset: int = 0) -> dict:
    """What a re-check run changed, old against new, one row per box (its latest change by the run): {"total",
    "items": [{"det_id", "photo_id", "old", "old_prob", "new", "new_prob", "now", "owner"}]} ("now": the box's
    label today; "owner": the owner has labeled it since, so an Undo of the run leaves it)."""
    total = con.execute("SELECT count(DISTINCT det_id) FROM label_history WHERE job = ?", (job,)).fetchone()[0]
    rows = con.execute("SELECT h.det_id, h.photo_id, h.old_label, h.old_prob, h.new_label, h.new_prob, d.label AS now, "
                       "d.label_source FROM label_history h LEFT JOIN detections d USING (det_id) WHERE h.job = ? "
                       "AND h.hist_id = (SELECT max(hist_id) FROM label_history h2 WHERE h2.job = h.job "
                       "AND h2.det_id = h.det_id) ORDER BY h.photo_id DESC, h.det_id LIMIT ? OFFSET ?",
                       (job, int(limit), int(offset))).fetchall()
    rnd = lambda v: None if v is None else round(v, 3)  # noqa: E731
    return {"total": total, "items": [
        {"det_id": r["det_id"], "photo_id": r["photo_id"], "old": r["old_label"], "old_prob": rnd(r["old_prob"]),
         "new": r["new_label"], "new_prob": rnd(r["new_prob"]), "now": r["now"], "owner": r["label_source"] == "user"}
        for r in rows]}
