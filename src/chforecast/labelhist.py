"""Who changed a box's label, and back: the label_history table, and the owner's mark on a box.

A box the owner labeled ("Wrong animal?", the Teach page) is marked on the box itself: detections.label is what it
counts as, label_source 'user', label_model 'owner'. Every relabel path (teach.reclassify and teach.rescore, the
re-check job, teach.backfill, a photo processed again) leaves 'user' rows alone, and counting takes the owner's label
first anyway (pipeline.labeled_from_rows, user_labels.counted), so a model run never puts its guess back over it.

Every change is written to label_history (old and new label, source, model, the job, when), so one box (unmark) or a
whole model run (undo_job) can be put back.
"""
from __future__ import annotations

import json

from . import db

OWNER = "owner"           # label_model of a box the owner labeled
_COLS = "det_id, photo_id, label, label_prob, label_source, alt_label, alt_prob, label_head, label_model"


def _box(con, det_id):
    return con.execute(f"SELECT {_COLS} FROM detections WHERE det_id = ?", (det_id,)).fetchone()


def record(con, rows, job: str, zone=None, at: str | None = None) -> None:
    """rows: (old box row, new label, new prob, new source, new model)."""
    at = at or db.now_local(zone)
    con.executemany(
        "INSERT INTO label_history (det_id, photo_id, job, old_label, old_prob, old_source, old_alt, old_alt_prob, "
        "old_head, old_model, new_label, new_prob, new_source, new_model, changed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(o["det_id"], o["photo_id"], job, o["label"], o["label_prob"], o["label_source"], o["alt_label"],
          o["alt_prob"], o["label_head"], o["label_model"], lab, prob, src, model, at)
         for o, lab, prob, src, model in rows])


def mark_user(con, det_id: int, counted: str, job: str, zone=None) -> bool:
    """The owner says box det_id counts as counted: say so on the box (label_source 'user'). Inside the caller's
    transaction. False if there's no such box."""
    o = _box(con, det_id)
    if o is None:
        return False
    if o["label_source"] == "user" and o["label"] == counted:
        return True
    record(con, [(o, counted, 1.0, "user", OWNER)], job, zone)
    con.execute("UPDATE detections SET label = ?, label_prob = 1.0, label_source = 'user', label_model = ? "
                "WHERE det_id = ?", (counted, OWNER, det_id))
    return True


def mark_users(con, labels: dict[int, str], job: str, zone=None) -> None:
    """mark_user for many boxes ({det_id: counted}) in two statements: a long visit has hundreds of boxes, and each
    statement takes its turn with whatever else the server is working on."""
    js, now = json.dumps([[d, c] for d, c in labels.items()]), db.now_local(zone)
    con.execute("INSERT INTO label_history (det_id, photo_id, job, old_label, old_prob, old_source, old_alt, old_alt_prob, "
                "old_head, old_model, new_label, new_prob, new_source, new_model, changed_at) SELECT d.det_id, "
                "d.photo_id, ?, d.label, d.label_prob, d.label_source, d.alt_label, d.alt_prob, d.label_head, "
                "d.label_model, json_extract(j.value, '$[1]'), 1.0, 'user', ?, ? FROM json_each(?) j JOIN detections d "
                "ON d.det_id = json_extract(j.value, '$[0]') WHERE NOT (COALESCE(d.label_source, '') = 'user' AND "
                "COALESCE(d.label, '') = json_extract(j.value, '$[1]')) ORDER BY j.key", (job, OWNER, now, js))
    con.execute("UPDATE detections SET label = json_extract(j.value, '$[1]'), label_prob = 1.0, label_source = 'user', "
                "label_model = ? FROM json_each(?) j WHERE det_id = json_extract(j.value, '$[0]') AND NOT ("
                "COALESCE(label_source, '') = 'user' AND COALESCE(label, '') = json_extract(j.value, '$[1]'))", (OWNER, js))


def unmark(con, det_id: int, job: str, zone=None, fallback: tuple | None = None) -> bool:
    """The owner's label on det_id is gone: the box gets back the model's label from before the owner first labeled
    it (label_history), or fallback (label, prob) when that isn't known (labeled before the history was kept), and
    the next model run brings it up to date. Inside the caller's transaction."""
    o = _box(con, det_id)
    if o is None or o["label_source"] != "user":
        return False
    h = con.execute("SELECT * FROM label_history WHERE det_id = ? AND new_source = 'user' "
                    "AND COALESCE(old_source, '') != 'user' ORDER BY hist_id DESC LIMIT 1", (det_id,)).fetchone()
    if h is not None:
        back = (h["old_label"], h["old_prob"], h["old_source"] or "model", h["old_alt"], h["old_alt_prob"],
                h["old_head"], h["old_model"])
    elif fallback is not None and fallback[0] is not None:
        back = (fallback[0], fallback[1], "model", None, None, None, None)
    else:
        return False
    record(con, [(o, back[0], back[1], back[2], back[6])], job, zone)
    con.execute("UPDATE detections SET label = ?, label_prob = ?, label_source = ?, alt_label = ?, alt_prob = ?, "
                "label_head = ?, label_model = ? WHERE det_id = ?", (*back, det_id))
    return True


def undo_job(con, job: str, zone=None) -> list[int]:
    """Put back what a model run (job: 'reclassify', 'recheck:<id>', 'backfill', ...) changed, on the boxes it was
    the last to change and the owner hasn't labeled since. Returns the photo ids whose labels moved (to recount)."""
    rows = con.execute("SELECT h.* FROM label_history h JOIN detections d USING (det_id) WHERE h.job = ? "
                       "AND d.label_source != 'user' AND h.hist_id = (SELECT max(hist_id) FROM label_history h2 "
                       "WHERE h2.det_id = h.det_id) ORDER BY h.hist_id", (job,)).fetchall()
    photos = set()
    with con:
        for h in rows:
            o = _box(con, h["det_id"])
            record(con, [(o, h["old_label"], h["old_prob"], h["old_source"], h["old_model"])], "undo:" + job, zone)
            con.execute("UPDATE detections SET label = ?, label_prob = ?, label_source = ?, alt_label = ?, "
                        "alt_prob = ?, label_head = ?, label_model = ? WHERE det_id = ?",
                        (h["old_label"], h["old_prob"], h["old_source"], h["old_alt"], h["old_alt_prob"],
                         h["old_head"], h["old_model"], h["det_id"]))
            photos.add(h["photo_id"])
    return sorted(p for p in photos if p is not None)
