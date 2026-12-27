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

A "Wrong animal?" changes the photo it was made on, and no other stored one through it: a lookalike counts only for the
photos read after it was made (as_read), and the photos beside a fix of one photo keep their labels when the server
trains itself (beside_fixes). Every relabel of stored photos goes by that (relabel and step here).
"""
from __future__ import annotations

import json
import logging
import time
from datetime import timedelta

import numpy as np

from . import db, labelhist, models, pipeline, teach, training

log = logging.getLogger(__name__)
META = "recheck_job"
PAUSE_META = "recheck_paused"
TRAINED_META = "head_trained_by_itself"     # the head (its fingerprint) the server trained after a fix, by itself
BATCH = 500
BATCH_PHOTOS = 10
NEAR = timedelta(days=2)     # a photo further than this from a fixed one isn't in its visit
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


# --------------------------------------------------------------------------- what a fix may not change
class _Scored:
    """The classifier, with the probabilities worked out already for the rows teach.rescore is given."""
    def __init__(self, classifier, P):
        self._classifier, self._P = classifier, P

    def __getattr__(self, k):
        return getattr(self._classifier, k)

    def predict(self, X):
        return self._P


class OnItsOwn:
    """The classifier without the owner's lookalikes, for stored photos embedded for the first time (teach.backfill): what
    a fix taught since is for later photos."""
    examples = None

    def __init__(self, classifier):
        self._classifier = classifier

    def __getattr__(self, k):
        return getattr(self._classifier, k)

    def classify_embedding(self, crop) -> tuple:
        v, classes = self._classifier.embed(crop), self._classifier.head()[0]
        return (*_top(training.predict(np.asarray(v)[None], self._classifier.head())[0], classes), v)


def _top(p, classes) -> tuple:
    """(label, prob, "model", alt_label, alt_prob), as Classifier.classify_vec answers."""
    j, k = (int(x) for x in np.argsort(p)[::-1][:2]) if len(p) > 1 else (0, None)
    return classes[j], float(p[j]), "model", None if k is None else classes[k], None if k is None else float(p[k])


def as_read(con, classifier, X, pids, now=None) -> tuple[np.ndarray, np.ndarray]:
    """(P, keep) for stored boxes with these embeddings in these photos: the class probabilities, each box with only the
    owner's lookalikes that were there when its photo was read (one made since is for later photos), and which boxes to
    leave as they are: a lookalike made since says what the box's label (now) says already, and without it the label would
    change (an older version spread a fix to stored photos: that isn't taken back)."""
    P, keep = teach.predict(classifier, X), np.zeros(len(X), bool)
    if getattr(classifier, "examples", None) is None:
        return P, keep
    off, classes = set(getattr(classifier, "species_off", None) or []), list(classifier.head()[0])
    ex = [r for r in con.execute("SELECT label, vec, labeled_at FROM user_labels WHERE length(vec) = ? AND counted IS NOT "
                                 "NULL AND counted NOT IN ('person', 'vehicle', 'extra')", (2 * X.shape[1],))
          if r["label"] in classes and r["label"] not in off and r["label"] != "none"]
    if not ex:
        return P, keep
    E, lab = models.make_examples([teach.unpack(r["vec"]) for r in ex], [r["label"] for r in ex], classes)
    made = np.array([str(r["labeled_at"] or "") for r in ex])
    read, ids = {}, sorted(set(pids))
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        read.update((r[0], r[1]) for r in con.execute(
            f"SELECT photo_id, processed_at FROM photos WHERE photo_id IN ({','.join('?' * len(part))})", part))
    since = made[None, :] >= np.array([str(read.get(p) or "") for p in pids])[:, None]
    sim = getattr(classifier, "_sim", None) or models.LOOKALIKE_SIM
    for i in np.flatnonzero(((np.asarray(X, np.float32) @ E.T >= sim) & since).any(1)):
        old, own = ~since[i], training.predict(X[i:i + 1], classifier.head())
        p = models.with_lookalikes(own, X[i:i + 1], (E[old], lab[old]), classes, sim)[0] if old.any() else own[0]
        if now is not None and now[i] is not None and classes[int(P[i].argmax())] == now[i] != classes[int(p.argmax())]:
            keep[i] = True
        P[i] = p
    return P, keep


def beside_fixes(con, s, pids) -> set:
    """Which of these photos are in a visit in which the owner fixed one photo ("Only this photo", the photo viewer): on
    a camera of the same property, within the visit gap of that photo or in a visit that is. Going by times, not by the
    visit's photos: one fixed to Not an animal is in no visit any more."""
    pids = sorted(set(pids))
    fixed = {r[0] for r in con.execute(
        "SELECT CASE WHEN json_valid(target) THEN json_extract(target, '$.photo_id') END FROM corrections "
        "WHERE undone_at IS NULL")} - {None} if pids else set()
    # a fix of such a fix is about its photo too
    fixed |= {r[0] for r in con.execute("SELECT DISTINCT u.photo_id FROM user_labels u JOIN corrections k USING "
                                        "(correction_id) WHERE json_valid(k.target) AND json_valid(k.photos) AND "
                                        "json_extract(k.target, '$.correction_id') IS NOT NULL AND "
                                        "json_array_length(k.photos) = 1")} - {None} if pids else set()
    if not fixed:
        return set()
    gap, where, spans = timedelta(minutes=s.visit_gap_minutes), {}, {}

    def at(ids):
        ids = sorted(ids)
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            yield from con.execute("SELECT p.photo_id, p.ts, c.property_id FROM photos p JOIN cameras c USING (camera) "
                                   f"WHERE p.photo_id IN ({','.join('?' * len(part))}) AND {db.TS_OK}", part)
    for r in at(pids):
        where[r["photo_id"]] = (r["property_id"], r["ts"])
    if not where:
        return set()
    # only the fixes near these photos (a season has thousands of photos and maybe hundreds of fixes)
    first = (db.parse_ts(min(t for _, t in where.values())) - NEAR).strftime(pipeline.ISO)
    last = (db.parse_ts(max(t for _, t in where.values())) + NEAR).strftime(pipeline.ISO)
    for r in at(x for x in fixed if isinstance(x, int)):
        t, prop = db.parse_ts(r["ts"]), r["property_id"]
        if not first <= r["ts"] <= last:
            continue
        lo, hi = (t - gap).strftime(pipeline.ISO), (t + gap).strftime(pipeline.ISO)
        spans.setdefault(prop, []).append((lo, hi))
        spans[prop] += [tuple(v) for v in con.execute(
            "SELECT start_ts, end_ts FROM visits WHERE property_id = ? AND start_ts <= ? AND end_ts >= ? AND "
            "start_ts >= ?", (prop, hi, lo, pipeline.earliest_start(con, prop, t - gap)))]
    return {p for p, (prop, ts) in where.items() if any(a <= ts <= b for a, b in spans.get(prop, ()))}


def _rescore(con, classifier, s, rows, known, foreign: bool, job: str, trained: bool) -> tuple[int, int, set]:
    """teach.rescore, without changing what a fix may not change (as_read; trained: also beside_fixes, for a head the
    server trained by itself). A box left as it is goes under the current head, so nothing asks for it again."""
    rows = [r for r in rows if r["label_source"] != "user"]
    if not rows:
        return 0, 0, set()
    P, keep = as_read(con, classifier, np.stack([teach.unpack(r["vec"]) for r in rows]), [r["photo_id"] for r in rows],
                      [r["label"] for r in rows])
    if trained:
        near = beside_fixes(con, s, [r["photo_id"] for r in rows])
        keep |= np.array([r["photo_id"] in near and r["label"] is not None for r in rows])
    if foreign:
        keep[:] = False                       # the owner asked for every box to be labeled again
    keep &= np.array([teach._own(r, known) for r in rows])
    fp = getattr(classifier, "fingerprint", None) or models.head_fingerprint(classifier.head())
    stay = [(fp, r["det_id"]) for r, k in zip(rows, keep) if k and r["label_source"] == "model" and r["label_head"] != fp]
    if stay:
        teach._immediate(con)
        con.executemany("UPDATE detections SET label_head = ? WHERE det_id = ? AND label_source = 'model'", stay)
        con.commit()
    go = [i for i, k in enumerate(keep) if not k]
    return teach.rescore(con, _Scored(classifier, P[go]), [rows[i] for i in go], known, foreign, job=job)


def relabel(con, classifier, s, known=None, foreign: bool = False, trained: bool = False, on_progress=None,
            batch: int = teach.BATCH) -> dict:
    """Every stored box with the current head after it changed, as teach.reclassify, but for what a fix may not change
    (_rescore). trained: the server trained the head by itself, after a fix. Answers as teach.reclassify."""
    total_n = con.execute("SELECT count(*) FROM embeddings").fetchone()[0]
    last, total, changed, kept, photos = 0, 0, 0, 0, set()
    while rows := con.execute(f"SELECT {teach.RESCORE_COLS} FROM embeddings e JOIN detections d USING (det_id) "
                              "WHERE e.det_id > ? ORDER BY e.det_id LIMIT ?", (last, batch)).fetchall():
        last = rows[-1]["det_id"]
        total += sum(r["label_source"] != "user" for r in rows)
        c, k, ph = _rescore(con, classifier, s, rows, known, foreign, "reclassify", trained)
        changed, kept = changed + c, kept + k
        photos |= ph
        if on_progress:
            on_progress(total, max(total, total_n))
    return {"boxes": total, "changed": changed, "kept": kept, "photos": sorted(photos)}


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
            P, _ = as_read(con, classifier, np.asarray(V, np.float32), [pid] * len(dets))
            for d, v, p in zip(dets, V, P):
                lab, p1, _src, alt, p2 = _top(p, classifier.head()[0])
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
    changed, _, photos = _rescore(con, classifier, s, rows, known, foreign, f"recheck:{job.get('id')}", True)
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
