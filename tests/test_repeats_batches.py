"""repeats.find works out many boxes in one step: the same boxes marked as by its rules read one box at a time."""
import random
from datetime import datetime, timedelta

import pytest

from chforecast import db, repeats
from chforecast.config import Settings


def by_the_rules(photos, boxes, gap):
    """The docstring's rules, box by box. No embeddings here, so only the SHARE rule can mark one."""
    out = set()
    burst, n = {}, 0
    for a, b in zip([None, *photos], photos):
        n += a is None or (b[1] - a[1]).total_seconds() > gap
        burst[b[0]] = n
    for pid, t, ir in photos:
        ref = [p for p in photos if abs((p[1] - t).total_seconds()) <= repeats.WINDOW_HOURS * 3600 and p[2] == ir
               and burst[p[0]] != burst[pid]]
        for det, x, y, w, h, conf, label in boxes.get(pid, []):
            if label is None or conf >= repeats.MAX_CONF or len(ref) < repeats.MIN_PHOTOS:
                continue
            hit = set()
            for q, tq, _ in ref:
                for _, x2, y2, w2, h2, _, _ in boxes.get(q, []):
                    iw = max(0, min(x + w, x2 + w2) - max(x, x2))
                    ih = max(0, min(y + h, y2 + h2) - max(y, y2))
                    if iw * ih / (w * h + w2 * h2 - iw * ih + 1e-9) >= repeats.IOU:
                        hit.add((q, tq.date()))
            if len({d for _, d in hit}) >= repeats.MIN_DAYS and len(hit) >= repeats.SHARE * len(ref):
                out.add(det)
    return out


@pytest.mark.parametrize("seed", range(6))
def test_the_same_boxes_as_one_at_a_time(tmp_path, seed, monkeypatch):
    rnd = random.Random(seed)
    monkeypatch.setattr(repeats, "BLOCK", rnd.choice([1, 7, 64]))
    s = Settings(data_dir=tmp_path)
    con = db.init(tmp_path / "forecast.db")
    con.execute("PRAGMA foreign_keys = OFF")
    stump = (rnd.random() * .6, rnd.random() * .6, .1, .2)
    t, photos, boxes, det = datetime(2026, 11, 1, 6), [], {}, 0
    for pid in range(1, 260):
        t += timedelta(minutes=rnd.choice([0, 1, 5, 40, 200]))
        ir = int(not 7 <= t.hour < 18)
        photos.append((pid, t, ir))
        con.execute("INSERT INTO photos (photo_id, path, size, queued_at, status, ts, camera, ir) "
                    "VALUES (?, ?, 1, '', 'done', ?, 'c', ?)", (pid, f"{pid}.jpg", t.isoformat(), ir))
        found = []
        if rnd.random() < .65:                  # the stump, a little different every time
            found.append(tuple(v + rnd.uniform(-.02, .02) for v in stump))
        for _ in range(rnd.choice([0, 0, 1, 2])):
            found.append((rnd.random() * .9, rnd.random() * .9, rnd.random() * .5, rnd.random() * .5))
        if rnd.random() < .05:                  # junk: no size, outside the photo
            found.append(rnd.choice([(0, 0, 0, 0), (-3.0, 5.0, .1, .1), (.5, .5, -.1, .2), (0, 0, 1, 1)]))
        for b in found:
            det += 1
            row = (det, *b, rnd.choice([.3, .6, .89, .9, .95]), rnd.choice(["deer", "none", None]))
            boxes.setdefault(pid, []).append(row)
            con.execute("INSERT INTO detections (det_id, photo_id, cat, x, y, w, h, conf, label) "
                        "VALUES (?, ?, 'animal', ?, ?, ?, ?, ?, ?)", (det, pid, *row[1:]))
    want = by_the_rules(photos, boxes, s.visit_gap_minutes * 60)
    assert repeats.find(con, s) == want
    assert want, "the stump is marked in this data"
    some = {p[0] for p in rnd.sample(photos, 20)}
    mine = {b[0] for p in some for b in boxes.get(p, [])}
    assert repeats.find(con, s, some) == want & mine
    con.close()
