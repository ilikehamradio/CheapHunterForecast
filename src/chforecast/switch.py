"""Switching the species embedder (BioCLIP to BioCLIP 2, or back): the stored embeddings of two models never mix.

The embeddings table and the copies in user_labels.vec only ever hold the embedder in use (meta EMBEDDER_META). When
the server loads a different embedder (BioCLIP 2 was downloaded, or its file removed), ensure():

1. puts the old model's vectors aside (embeddings_stash, label_vec_stash) and takes back any this embedder made
   before (a switch back), all in one transaction;
2. puts the old model's Teach correction aside (trained_classifier.<old>.json) and takes back this one's;
3. starts the re-check job in its "embed" mode (recheck.py): the boxes the owner labeled are read again first (so
   what they taught can be trained again on the new embeddings, automatically), then every animal box whose label
   the old model was less than RECHECK_BELOW sure of, and the unclassified ones. Boxes it was sure of keep their
   label. The owner's labels are never changed (label_source 'user'); every label the job changes is in
   label_history under its job, so the whole run can be undone and compared (See what changed).
4. leaves a notice for the web page and the app (NOTICE_META), until the owner closes it.

Labels made before the switch aren't relabeled by the old model's embeddings any more; teach.backfill leaves the
boxes from before the switch to this job (meta SWITCH_META "cutoff"), except the owner's.
"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

from . import db, models, training

log = logging.getLogger(__name__)
EMBEDDER_META = "embedder"        # which embedder made the vectors in embeddings / user_labels.vec
SWITCH_META = "embedder_switch"   # the last switch: {"from", "to", "at", "cutoff": last det_id before it}
NOTICE_META = "embedder_notice"   # the same, for the notice, until the owner closes it
DEFAULT_BELOW = 0.6


def model_of_len(nbytes: int) -> str | None:
    """The embedder whose float16 vectors are nbytes long."""
    for eid, e in models.EMBEDDERS.items():
        if nbytes == 2 * e["dim"]:
            return eid
    return None


def stored(con) -> str | None:
    """The embedder the stored vectors come from: meta EMBEDDER_META, or worked out from a stored vector (a database
    from before schema 17, or one merged in), or None while none is stored."""
    v = db.get_meta(con, EMBEDDER_META)
    if v in models.EMBEDDERS:
        return v
    row = con.execute("SELECT length(vec) FROM embeddings LIMIT 1").fetchone()
    if row is None:
        row = con.execute("SELECT length(vec) FROM user_labels WHERE length(vec) > 0 LIMIT 1").fetchone()
    return model_of_len(row[0]) if row else None


def _trained(s) -> Path:
    return Path(s.data_dir) / training.TRAINED_FILE


def _stashed_trained(s, eid: str) -> Path:
    return Path(s.data_dir) / training.TRAINED_FILE.replace(".json", f".{eid}.json")


def ensure(con, s, classifier, below: float | None = None) -> dict | None:
    """Called whenever models are loaded. If the classifier's embedder isn't the one the stored vectors come from,
    switch (see the module notes) and return {"from", "to", "boxes", "photos", ...}; else None."""
    new = models.embedder_of(classifier)
    if new is None:
        return None
    old = stored(con)
    if old is None:                        # nothing stored yet: these are the new embedder's from now on
        with con:
            db.set_meta(con, EMBEDDER_META, new)
        return None
    if old == new:
        if db.get_meta(con, EMBEDDER_META) != new:
            with con:
                db.set_meta(con, EMBEDDER_META, new)
        return None
    from . import recheck
    with con:
        con.execute("INSERT OR REPLACE INTO embeddings_stash (model, det_id, vec) SELECT ?, det_id, vec FROM embeddings",
                    (old,))
        con.execute("DELETE FROM embeddings")
        con.execute("INSERT INTO embeddings (det_id, vec) SELECT det_id, vec FROM embeddings_stash WHERE model = ?",
                    (new,))
        con.execute("DELETE FROM embeddings_stash WHERE model = ?", (new,))
        con.execute("INSERT OR REPLACE INTO label_vec_stash (model, label_id, vec) SELECT ?, label_id, vec "
                    "FROM user_labels WHERE length(vec) > 0", (old,))
        con.execute("UPDATE user_labels SET vec = COALESCE((SELECT vec FROM label_vec_stash t WHERE t.model = ? "
                    "AND t.label_id = user_labels.label_id), X'')", (new,))
        con.execute("DELETE FROM label_vec_stash WHERE model = ?", (new,))
        cutoff = con.execute("SELECT COALESCE(max(det_id), 0) FROM detections").fetchone()[0]
        info = {"from": old, "to": new, "at": db.now_local(s.zone), "cutoff": cutoff}
        db.set_meta(con, EMBEDDER_META, new)
        db.set_meta(con, SWITCH_META, json.dumps(info))
        db.set_meta(con, NOTICE_META, json.dumps(info))
    # the Teach correction belongs to the old embedder: kept aside, and this one's (from before) taken back
    t, mine = _trained(s), _stashed_trained(s, new)
    try:
        if t.exists():
            shutil.move(t, _stashed_trained(s, old))
        if mine.exists():
            shutil.move(mine, t)
    except OSError as e:
        log.warning("couldn't put the trained correction aside: %s", e)
    below = DEFAULT_BELOW if below is None else float(below)
    job = recheck.request_embed(con, below, f"Checking older photos with {models.EMBEDDERS[new]['name']}", s.zone,
                                cutoff)
    log.info("embedder switched from %s to %s: re-checking %d boxes in %d photos (below %.2f)", old, new,
             job["total"], job.get("photos_total", 0), below)
    return {**info, "boxes": job["total"], "photos": job.get("photos_total", 0)}


def notice(con) -> dict | None:
    """The switch notice for the web page and the app, until closed: {"from", "to", "name", "at"}."""
    try:
        v = json.loads(db.get_meta(con, NOTICE_META) or "null")
    except ValueError:
        return None
    if not isinstance(v, dict) or v.get("to") not in models.EMBEDDERS:
        return None
    return {"from": v.get("from"), "to": v["to"], "at": v.get("at"),
            "name": models.EMBEDDERS[v["to"]]["name"],
            "from_name": models.EMBEDDERS.get(v.get("from"), {}).get("name", v.get("from"))}


def dismiss(con) -> None:
    with con:
        con.execute("DELETE FROM meta WHERE key = ?", (NOTICE_META,))


def cutoff(con) -> int | None:
    """The last box from before the last switch (teach.backfill leaves those to the re-check), or None."""
    try:
        v = json.loads(db.get_meta(con, SWITCH_META) or "null")
    except ValueError:
        return None
    return int(v["cutoff"]) if isinstance(v, dict) and "cutoff" in v else None
