""""Wrong animal?": the owner fixes what a photo, a visit or a Season log day card shows, and the server learns from it.

A correction is kept apart from the model's labels: each box it covers gets a row in user_labels (counted = what the
box counts as, label = what it trains as), and the model's own label stays in detections. Counting
(pipeline.labeled_from_rows) takes the owner's label over the model's, so the season log, visits, the calendar and
the forecast follow at once, and a model run again (a new head, a re-check, the photo processed again) never
overwrites it. Undo puts back exactly the labels the correction replaced (corrections.prev).

What the server learns, all on this server, numpy only:
1. the corrected boxes count as the owner said, at once ("Checked by you");
2. lookalikes: the corrected boxes become labeled examples (models.with_lookalikes): a box whose embedding is almost
   the same takes the owner's label, in the photos that come in after the fix. The stored ones keep theirs: a fix changes
   the photo it was made on and no other (recheck.as_read);
3. the trained correction (training.py, the Teach page's "Train now") is trained again by itself once there are
   enough labels of two kinds, and kept only if it doesn't do worse on labels it didn't see (learn()). Stored photos
   are labeled again with it, but for the ones beside a fix of one photo (recheck.beside_fixes).

Admin only (the routes use the admin dependency): share keys can't correct, list or undo. Each box also says so itself (label_source 'user', labelhist.py), so no relabel path touches it, and every change
is in label_history. A box the owner calls a
person or a vehicle makes its photo one a share key never gets (web.shown_photos), like the detector's.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta

from . import db, labelhist, models, pipeline, recount, statics, teach, training
from .config import Settings
from .models import DEER, LABELS

log = logging.getLogger(__name__)
ISO = pipeline.ISO

OTHER = "other"              # "Something else": an animal, not one of the list
NOT_ANIMAL = "none"          # "Not an animal": a false trigger (a stump, wind, a branch)
PEOPLE = ("person", "vehicle")
EXTRA = "extra"              # a box left over when the owner said fewer were there at once
MAX_COUNT = 50
REMEMBER_NOW = 200         # boxes in one fix that are remembered while the owner waits (statics.remember)
MAX_PHOTOS = 2000            # one correction covers at most this many photos (a day card, a long visit)
AUTO_TRAIN_EVERY = 5         # owner labels since the last training before training again by itself
NAMES = {**LABELS, "deer": "Deer (not sure if buck or doe)", OTHER: "Something else", NOT_ANIMAL: "Not an animal",
         "person": "Person", "vehicle": "Vehicle"}
TRAINS_AS = {OTHER: training.NOT_DEER}   # what each pick trains as, if not itself


HINT = "stump, salt block, branch"         # what the server most often takes for an animal
COMMON = ("turkey", "raccoon", "coyote", "squirrel", "rabbit")   # the usual ones, right after the deer


def choices(classifier) -> list[dict]:
    """The picker: Not an animal first (with what's usually taken for one), then buck, doe, deer (not sure), fawn and the
    usual others (COMMON); then, marked "more" (a picker may keep them behind a "More animals" button; one that doesn't
    know the mark lists them all), every other animal there's a name for, the model's own classes, Something else,
    Person and Vehicle. Whether the model can tell an animal apart, or it's unchecked in Animals in your area, doesn't matter here: that's about what the server spots
    by itself, and a person looking at the photo knows what it is."""
    classes = dict.fromkeys([*LABELS, *(getattr(classifier, "classes", None) or [])])
    species = sorted((c for c in classes if c not in DEER and c not in ("none", "animal", OTHER)),
                     key=lambda c: (c not in COMMON, COMMON.index(c) if c in COMMON else 0, NAMES.get(c, c)))
    picks = [NOT_ANIMAL, "buck", "doe", "deer", "fawn", *species, OTHER, *PEOPLE]
    return [{"label": c, "name": NAMES.get(c, c.title()),
             "group": "deer" if c in DEER else "people" if c in PEOPLE else "none" if c == NOT_ANIMAL else "animal",
             **({"hint": HINT} if c == NOT_ANIMAL else {}),
             **({} if c in (NOT_ANIMAL, *DEER, *COMMON) else {"more": True})}
            for c in picks]


def valid(label: str, classifier) -> bool:
    return any(c["label"] == label for c in choices(classifier))


def group_labels(group: str | None) -> tuple[str, ...] | None:
    """The labels a Season log group covers ("deer_all": every deer kind); None: any animal."""
    if not group or group == "any":
        return None
    return DEER if group == "deer_all" else (models.group_label(group),)


# --------------------------------------------------------------------------- what a correction covers
CHANGED = "nothing to fix there any more: the photos or their animals changed meanwhile, so load the page again"


def _counted_boxes(con, s: Settings, pids, labels) -> dict:
    """{photo id: [box row, ...]} the boxes that count as an animal in these photos (labels: only those counted as
    one of them), with the label each counts as (row "now")."""
    out = defaultdict(list)
    for i in range(0, len(pids), 500):
        part = pids[i:i + 500]
        q = ",".join("?" * len(part))
        dets = defaultdict(list)
        for r in sorted(db.at_once(con, pipeline.DET_SELECT + f" WHERE d.photo_id IN ({q})", part),
                        key=lambda r: r["det_id"]):
            dets[r["photo_id"]].append(r)
        for pid, rows in dets.items():
            labeled = pipeline.labeled_from_rows(rows, s)
            row_of = {id(x[0]): r for x, r in zip(labeled, rows)}
            for item in pipeline.counted(labeled):
                r = row_of[id(item[0])]
                if labels is None or item[1][0] in labels:
                    out[pid].append({**dict(r), "now": item[1][0], "now_prob": item[1][1]})
    return out


def _animal_boxes(con, s: Settings, pid) -> list:
    """Every animal box of a photo the detector was sure enough of (for a photo where nothing counted: a false
    trigger the owner says was an animal)."""
    return [{**dict(r), "now": pipeline.fix_of(r) or r["label"], "now_prob": r["label_prob"]}
            for r in con.execute(pipeline.DET_SELECT + " WHERE d.photo_id = ? AND d.cat = 'animal' AND d.conf >= ? "
                                 "ORDER BY d.det_id", (pid, s.min_animal_conf))]


def resolve(con, s: Settings, target: dict) -> dict:
    """{photo id: [box rows]} a correction's target covers. target: {"photo_id", "det_ids"?, "from"?} (a photo; from:
    the Season log group it was opened from), {"visit_id", "from"?} (a visit, all its photos), {"card": {"group",
    "start", "end", "cameras"}} (a Season log day card: that animal's photos on those cameras in that time), or
    {"correction_id"} (the boxes an earlier fix still holds: fixing that fix again, and nothing else that has come to
    count as the same animal beside it). LookupError when there's nothing to fix."""
    labels = group_labels(target.get("from"))
    if target.get("correction_id") is not None:
        out = defaultdict(list)
        for r in con.execute(pipeline.DET_SELECT + " JOIN photos p ON p.photo_id = d.photo_id WHERE p.status = 'done' "
                             "AND u.correction_id = ? ORDER BY d.det_id", (int(target["correction_id"]),)):
            out[r["photo_id"]].append({**dict(r), "now": pipeline.fix_of(r), "now_prob": 1.0})
        if not out:
            raise LookupError(CHANGED)
        return dict(out)
    if target.get("photo_id") is not None:
        pid = int(target["photo_id"])
        if not con.execute("SELECT 1 FROM photos WHERE photo_id = ? AND status = 'done'", (pid,)).fetchone():
            raise LookupError("this photo isn't on the server any more, or it's being read again")
        boxes = _counted_boxes(con, s, [pid], labels).get(pid, [])
        if not boxes and labels is not None:
            boxes = _counted_boxes(con, s, [pid], None).get(pid, [])
        if not boxes:
            boxes = _animal_boxes(con, s, pid)
        if target.get("det_ids"):
            want = {int(d) for d in target["det_ids"]}
            boxes = [b for b in _animal_boxes(con, s, pid) if b["det_id"] in want]
        if not boxes:
            raise LookupError("no animal was found in this photo, so there's nothing to fix")
        return {pid: boxes}
    if target.get("visit_id") is not None:
        pids = [r["photo_id"] for r in db.at_once(con, "SELECT DISTINCT photo_id FROM sightings WHERE visit_id = ? "
                                                  + ("" if labels is None else
                                                     f"AND label IN ({','.join('?' * len(labels))})"),
                                                  (int(target["visit_id"]), *(labels or ())))]
    elif target.get("card"):
        c = target["card"]
        labels = group_labels(c.get("group")) if c.get("group") else labels
        cams = [str(x) for x in c.get("cameras") or []]
        where, args = ["ts >= ?", "ts <= ?"], [c["start"], c.get("end") or c["start"]]
        if cams:
            where.append(f"camera IN ({','.join('?' * len(cams))})"); args += cams
        if labels is not None:
            where.append(f"label IN ({','.join('?' * len(labels))})"); args += list(labels)
        pids = [r["photo_id"] for r in db.at_once(
            con, f"SELECT DISTINCT photo_id FROM sightings WHERE {' AND '.join(where)}", args)]
    else:
        raise ValueError("say which photo, visit, day card or fix to change")
    if len(pids) > MAX_PHOTOS:
        raise ValueError(f"that covers {len(pids)} photos: fix them a photo or a day at a time")
    out = {p: b for p, b in _counted_boxes(con, s, sorted(pids), labels).items() if b}
    if not out:
        raise LookupError(CHANGED)
    return out


def look(con, s: Settings, target: dict) -> dict:
    """What a correction of target would change, for the picker, before anything is picked: {"photos", "start", "end",
    "boxes", "most" (at once in one photo), "labels" ([{label, name, boxes}], what those boxes count as now, most
    first), "now" (the one label all of it has now, in the boxes and in the counts: picking it would change nothing;
    else null), "others" (the other animals in the same photos, which stay as they are)}. Reads only."""
    boxes = resolve(con, s, target)
    pids = sorted(boxes)
    labels, others, most = defaultdict(int), defaultdict(int), 1
    mine = {b["det_id"] for bs in boxes.values() for b in bs}
    counts, when = defaultdict(set), []
    for i in range(0, len(pids), 500):
        part = pids[i:i + 500]
        q = ",".join("?" * len(part))
        for r in con.execute(f"SELECT photo_id, label FROM sightings WHERE photo_id IN ({q})", part):
            counts[r[0]].add(r[1])
        when += [r[0] for r in con.execute(f"SELECT ts FROM photos WHERE photo_id IN ({q}) AND ts IS NOT NULL", part)]
    for bs in _counted_boxes(con, s, pids, None).values():
        here = defaultdict(int)
        for b in bs:
            if b["det_id"] not in mine:
                here[b["now"]] += 1
        for lab, n in here.items():
            others[lab] = max(others[lab], n)              # the most at once, like "most"
    settled = True
    for pid, bs in boxes.items():
        for b in bs:
            labels[b["now"] or ""] += 1
            # a burst's frame can count as its main animal although its own box says another (pipeline.fold_burst)
            if b["now"] and b["now"] not in (NOT_ANIMAL, EXTRA, *PEOPLE) and b["now"] not in counts[pid]:
                settled = False
        most = max(most, sum(b["now"] != EXTRA for b in bs))
    kinds = {k for k in labels if k != EXTRA}
    named = lambda d, key: [{"label": k or None, "name": NAMES.get(k, k.title()) if k else "Not sure", key: n}  # noqa: E731
                            for k, n in sorted(d.items(), key=lambda x: (-x[1], x[0])) if k != EXTRA]
    return {"photos": len(pids), "start": min(when) if when else None, "end": max(when) if when else None,
            "boxes": sum(map(len, boxes.values())), "most": most, "labels": named(labels, "boxes"),
            "now": next(iter(kinds)) or None if settled and len(kinds) == 1 else None, "others": named(others, "most")}


# --------------------------------------------------------------------------- making and undoing one
def _area(b) -> float:
    return b["w"] * b["h"]


def apply(con, s: Settings, classifier, target: dict, label: str, count: int | None = None,
          by: str = "web") -> dict:
    """Make a correction: every box the target covers counts as label (count: at most that many at once in each
    photo, the biggest boxes; the rest count as not a separate animal). Then the photos around them are counted
    again. All of it, counts included, is one transaction: a busy database (db.is_busy) or a failure on the way leaves
    everything as it was. Returns the correction as list() has it. ValueError / LookupError: nothing was changed."""
    if not valid(label, classifier):
        raise ValueError(f"unknown animal {label!r}")
    if count is not None and not (1 <= int(count) <= MAX_COUNT):
        raise ValueError(f"how many at once: 1 to {MAX_COUNT}")
    animal = label not in (NOT_ANIMAL, *PEOPLE)
    count = int(count) if count is not None and animal else None
    with db.transaction(con):
        cid = _apply(con, s, target, label, count, by)
    return get(con, cid)


def _apply(con, s: Settings, target: dict, label: str, count: int | None, by: str) -> int:
    boxes = resolve(con, s, target)
    now = db.now_local(s.zone)
    trains = TRAINS_AS.get(label, label)
    prev, rows = [], []
    for pid, bs in boxes.items():
        keep = sorted(bs, key=lambda b: (-_area(b), b["det_id"]))
        some = any(b["now"] != EXTRA for b in bs)
        for i, b in enumerate(keep):
            # how many isn't said: a box an earlier fix left out as not a separate animal stays left out
            extra = i >= count if count is not None else some and b["now"] == EXTRA
            rows.append((b, EXTRA if extra else label, EXTRA if extra else trains))
    det_ids = [b["det_id"] for b, _, _ in rows]
    q = ",".join("?" * len(det_ids))
    old = {r["det_id"]: r for r in db.at_once(
        con, f"SELECT det_id, photo_id, label, vec, labeled_at, counted, correction_id, x, y, w, h, model_label, model_prob "
        f"FROM user_labels WHERE det_id IN ({q})", det_ids)}
    for d in det_ids:
        if d in old:
            o = dict(old[d])
            o["vec"] = o["vec"].hex() if o["vec"] else ""
            prev.append(o)
        else:
            prev.append({"det_id": d, "none": True})
    photos = sorted(boxes)
    cid = con.execute("INSERT INTO corrections (made_at, made_by, label, count, target, photos, prev) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (now, by, label, count, json.dumps(target), json.dumps(photos), json.dumps(prev))).lastrowid
    # one statement each, however many boxes (labelhist.mark_users)
    con.execute("INSERT INTO user_labels (det_id, photo_id, label, vec, labeled_at, counted, correction_id, x, y, w, h, "
                "model_label, model_prob) SELECT d.det_id, d.photo_id, json_extract(j.value, '$[2]'), COALESCE(e.vec, X''), "
                "?, json_extract(j.value, '$[1]'), ?, d.x, d.y, d.w, d.h, d.label, d.label_prob FROM json_each(?) j "
                "JOIN detections d ON d.det_id = json_extract(j.value, '$[0]') LEFT JOIN embeddings e ON "
                "e.det_id = d.det_id WHERE true ON CONFLICT(det_id) DO UPDATE SET label = excluded.label, "
                "vec = excluded.vec, labeled_at = excluded.labeled_at, counted = excluded.counted, "
                "correction_id = excluded.correction_id",
                (now, cid, json.dumps([[b["det_id"], counted, trains_as] for b, counted, trains_as in rows])))
    labelhist.mark_users(con, {b["det_id"]: counted for b, counted, _ in rows}, f"correction:{cid}", s.zone)
    recount_around(con, s, photos)
    log.info("correction %s: %d boxes in %d photos are now %s", cid, len(rows), len(photos), label)
    if len(rows) <= REMEMBER_NOW:
        statics.remember(con, s)                # a stump or a salt block: known on this camera from now on
    return cid                                  # (a big visit's thousands of boxes: a moment later, service.objects_now)


def undo(con, s: Settings, cid: int) -> dict:
    """Put back what correction cid replaced, on the boxes it still holds (a later correction of the same box
    stays). LookupError: no such correction, or it was undone already."""
    with db.transaction(con):
        r = con.execute("SELECT * FROM corrections WHERE correction_id = ?", (cid,)).fetchone()
        if r is None or r["undone_at"]:
            raise LookupError("no such correction, or it was undone already")
        for p in json.loads(r["prev"]):
            mine = con.execute("SELECT 1 FROM user_labels WHERE det_id = ? AND correction_id = ?",
                               (p["det_id"], cid)).fetchone()
            if not mine:
                continue
            u = con.execute("SELECT model_label, model_prob FROM user_labels WHERE det_id = ?", (p["det_id"],)).fetchone()
            con.execute("DELETE FROM user_labels WHERE det_id = ?", (p["det_id"],))
            if p.get("none") or not p.get("counted"):
                labelhist.unmark(con, p["det_id"], f"undo:{cid}", s.zone, tuple(u) if u else None)
            else:
                labelhist.mark_user(con, p["det_id"], p["counted"], f"undo:{cid}", s.zone)
            if not p.get("none"):
                con.execute("INSERT INTO user_labels (det_id, photo_id, label, vec, labeled_at, counted, correction_id, "
                            "x, y, w, h, model_label, model_prob) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (p["det_id"], p["photo_id"], p["label"], bytes.fromhex(p["vec"] or ""), p["labeled_at"],
                             p["counted"], p["correction_id"], p["x"], p["y"], p["w"], p["h"], p["model_label"],
                             p["model_prob"]))
        con.execute("UPDATE corrections SET undone_at = ? WHERE correction_id = ?", (db.now_local(s.zone), cid))
        statics.remember(con, s)
        recount_around(con, s, json.loads(r["photos"]))
    return get(con, cid)


def get(con, cid: int) -> dict:
    r = con.execute("SELECT c.*, (SELECT count(*) FROM user_labels u WHERE u.correction_id = c.correction_id) AS boxes "
                    "FROM corrections c WHERE correction_id = ?", (cid,)).fetchone()
    if r is None:
        raise LookupError("no such correction")
    photos = json.loads(r["photos"])
    name = NAMES.get(r["label"], r["label"].title())
    return {"correction_id": r["correction_id"], "made_at": r["made_at"], "made_by": r["made_by"],
            "label": r["label"], "name": name, "count": r["count"], "target": json.loads(r["target"]),
            "photos": len(photos), "photo_ids": photos[:200], "boxes": r["boxes"], "undone": bool(r["undone_at"]),
            "undone_at": r["undone_at"], "message": message(name, len(photos), bool(r["undone_at"]))}


def message(name: str, photos: int, undone: bool) -> str:
    if undone:
        return "Back to the computer’s guess."
    where = "this photo" if photos == 1 else f"these {photos} photos"
    verb = "counts" if photos == 1 else "count"
    return (f"Saved: {where} now {verb} as {name.lower()}. The server learns from it for the photos "
            "that come in later.")


def listing(con, limit: int = 50) -> list[dict]:
    return [get(con, r[0]) for r in con.execute("SELECT correction_id FROM corrections ORDER BY correction_id DESC "
                                                "LIMIT ?", (max(1, min(limit, 500)),))]


def recount_around(con, s: Settings, photo_ids) -> dict:
    """Count these photos again after their labels changed, with the rest of their bursts and visits
    (recount.recount_labels), in the caller's transaction or one of its own."""
    with db.transaction(con):
        n = recount.recount_labels(con, s, photo_ids)
        db.set_meta(con, "counts_changed_at", db.now_local(s.zone))
    return {"photos": len(photo_ids), "changed": n}


# --------------------------------------------------------------------------- learning
def examples(con) -> tuple[list, list[str]]:
    """The owner's labeled boxes that are examples for lookalikes: a class, with an embedding."""
    rows = con.execute("SELECT label, vec FROM user_labels WHERE length(vec) > 0 AND counted IS NOT NULL "
                       "AND counted NOT IN ('person', 'vehicle', 'extra')").fetchall()
    return [teach.unpack(r["vec"]) for r in rows], [r["label"] for r in rows]


def refresh_examples(con, classifier) -> int:
    """Give the classifier the owner's labeled boxes as lookalike examples. Returns how many."""
    if not hasattr(classifier, "set_examples"):
        return 0
    vecs, labels = examples(con)
    classifier.set_examples(vecs, labels)
    return len(vecs)


LEARN_META = "labels_at_last_train"


def learn(con, classifier, s: Settings) -> dict:
    """After a correction: train the correction to the species head again when there are AUTO_TRAIN_EVERY new
    labels since the last time and enough of two kinds (teach.progress can_train). The new head is kept only if it
    does at least as well as the one before on the labels it didn't train on (or there are too few to test).
    Returns {"trained": bool, "why": str}."""
    if not teach.has_embedder(classifier):
        return {"trained": False, "why": "no species model"}
    n = con.execute("SELECT count(*) FROM user_labels WHERE label != 'skip' AND length(vec) > 0").fetchone()[0]
    last = int(db.get_meta(con, LEARN_META) or 0)
    if n - last < AUTO_TRAIN_EVERY:
        return {"trained": False, "why": f"{n - last} new labels (trains at {AUTO_TRAIN_EVERY})"}
    if not teach.progress(con, classifier, s)["can_train"]:
        return {"trained": False, "why": "not enough labels of two kinds yet"}
    from pathlib import Path
    p = Path(s.data_dir) / training.TRAINED_FILE
    had = p.read_bytes() if p.exists() else None
    info = teach.train(con, classifier, s)
    ev = info.get("estimate") or {}
    worse = bool(ev.get("tested")) and ev["trained"]["accuracy"] < ev["before"]["accuracy"]
    with con:
        db.set_meta(con, LEARN_META, n)
    if worse:                                  # back to the head from before this training
        if had is None:
            p.unlink(missing_ok=True)
        else:
            p.write_bytes(had)
        head, kind = models.head_for(s.models_dir, s.data_dir, models.embedder_of(classifier))
        classifier.set_head(*head, kind=kind)
        log.info("auto-train: did worse on held-out labels (%s), kept the model as it was", info.get("summary"))
        return {"trained": False, "why": "training didn't help yet, kept the model as it was"}
    return {"trained": True, "why": info.get("summary", "")}
