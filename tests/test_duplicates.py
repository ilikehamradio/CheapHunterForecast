"""The same photo, or one animal, counts once: byte-identical copies under other names, folders or storages, two
boxes of different species on one animal, and burst frames the model gave different species. Synthetic photos
only (flat colors with an EXIF time), a fake detector and a fake classifier."""
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import db, pipeline, recount
from chforecast.api import create_app
from chforecast.models import Det

from .conftest import jpeg

A = {"X-API-Token": "test-token"}
BOX = (0.2, 0.2, 0.4, 0.6)
PART = (0.3, 0.3, 0.25, 0.45)            # inside BOX, about half its area: the same animal's back half
APART = (0.75, 0.1, 0.1, 0.15)           # elsewhere in the frame: another animal
T0 = datetime(2026, 11, 7, 6, 40, 0)


class ByColor:
    """Detector and classifier driven by the photo's flat color: red value -> boxes, and (red value, box) -> label.
    A crop's red value tells its photo; its width (in the worker's half-size copy) tells its box."""

    def __init__(self, boxes, labels):
        self.boxes, self.labels = boxes, labels

    def detect(self, im):
        return list(self.boxes[im.getpixel((5, 5))[0] // 10 * 10])

    def classify(self, crop):
        red = crop.getpixel((crop.width // 2, crop.height // 2))[0] // 10 * 10
        opts = self.labels[red]
        if not isinstance(opts, list):
            return opts
        return min(opts, key=lambda o: abs(o[0] - crop.width))[1]


def service(settings, source, boxes, labels):
    from chforecast.service import Service
    m = ByColor(boxes, labels)
    return Service(settings, detector=m, classifier=m, source=source)


def run(svc):
    svc.poll_once()
    return svc.work_once()


def sightings(svc):
    return [tuple(r) for r in svc.reader().execute(
        "SELECT p.path, s.label, s.count FROM sightings s JOIN photos p USING (photo_id) ORDER BY s.ts, p.path, s.label")]


def season(svc):
    return TestClient(create_app(svc)).get("/web/api/season", headers=A).json()


def log_photos(season_json):
    """Every (group, photo id) the season log shows (the "All deer" sum left out, as the app does)."""
    return [(g, v[4]) for g in season_json["groups"] if g != "deer_all" for v in season_json["log"][g]]


# --------------------------------------------------------------------------- the same file twice
def test_a_renamed_copy_on_the_same_camera_counts_once(settings, source):
    source.add("ridge/IMG_0001.JPG", T0, color=(100, 100, 100))
    source.files["ridge/IMG_0001 (1).JPG"] = source.files["ridge/IMG_0001.JPG"]
    svc = service(settings, source, {100: [Det("animal", 0.9, BOX)]}, {100: ("doe", 0.9, "model")})
    run(svc)
    st = dict(svc.reader().execute("SELECT path, status FROM photos").fetchall())
    assert sorted(st.values()) == ["done", "duplicate"]
    assert [x[1:] for x in sightings(svc)] == [("doe", 1)]
    assert svc.reader().execute("SELECT count(*) FROM visits").fetchone()[0] == 1


def test_the_same_file_in_two_camera_folders_counts_once(settings, source):
    """The SFTP inbox and an SD-card import of the same card sorted into two folders (two cameras), or a re-upload
    under another name: the same bytes, so one photo."""
    source.add("inbox/IMG_0001.JPG", T0, color=(100, 100, 100))
    source.files["card import/2026-11-07/PICT0001.JPG"] = source.files["inbox/IMG_0001.JPG"]
    svc = service(settings, source, {100: [Det("animal", 0.9, BOX)]}, {100: ("doe", 0.9, "model")})
    run(svc)
    rows = svc.reader().execute("SELECT camera, status FROM photos ORDER BY path").fetchall()
    assert sorted(r[1] for r in rows) == ["done", "duplicate"]
    assert len(sightings(svc)) == 1
    assert svc.reader().execute("SELECT count(*) FROM visits").fetchone()[0] == 1
    s = season(svc)
    assert s["tiles"]["photos"] == 1 and [len(s["log"][g]) for g in s["groups"] if g != "deer_all"] == [1]


def test_copies_are_counted_and_said_per_camera_and_folder(settings, source):
    """A camera whose every file is a copy of a photo counted elsewhere shows 0 photos: /status and the Folders &
    cameras overview say how many files were left out as copies, so the page can say why (not a broken camera)."""
    source.add("creek/IMG_0001.JPG", T0, color=(100, 100, 100))
    source.add("creek/IMG_0002.JPG", T0 + timedelta(hours=1), color=(110, 100, 100))
    source.files["trail/PICT0001.JPG"] = source.files["creek/IMG_0001.JPG"]
    svc = service(settings, source, {100: [Det("animal", 0.9, BOX)], 110: []}, {100: ("doe", 0.9, "model")})
    run(svc)
    run(svc)
    c = TestClient(create_app(svc))
    cams = {x["camera"]: x for x in c.get("/api/v1/status", headers=A).json()["cameras"]}
    assert (cams["creek"]["photos"], cams["creek"]["copies"]) == (2, 0)
    assert (cams["trail"]["photos"], cams["trail"]["copies"]) == (0, 1) and cams["trail"]["last_photo"] is None
    rows = {f["folder"]: f for st in c.get("/web/api/admin/folders", headers=A).json()["storages"] for f in st["folders"]}
    assert (rows["trail"]["photos"], rows["trail"]["copies"]) == (1, 1)
    assert (rows["creek"]["photos"], rows["creek"]["copies"]) == (2, 0)


def test_another_photo_with_the_same_time_is_not_a_copy(settings, source):
    """Multi-shot frames can share their second: different bytes are different photos, whatever their time."""
    source.add("ridge/IMG_0001.JPG", T0, color=(100, 100, 100))
    source.files["ridge/IMG_0002.JPG"] = source.files["ridge/IMG_0001.JPG"] + b"\0" * 7   # other bytes and size
    svc = service(settings, source, {100: [Det("animal", 0.9, BOX)]}, {100: ("doe", 0.9, "model")})
    run(svc)
    assert [r[0] for r in svc.reader().execute("SELECT status FROM photos")] == ["done", "done"]


def test_removing_the_photo_kept_brings_its_copy_back(settings, source):
    from chforecast import photosync
    source.add("inbox/IMG_0001.JPG", T0, color=(100, 100, 100))
    source.files["other/IMG_0001.JPG"] = source.files["inbox/IMG_0001.JPG"]
    svc = service(settings, source, {100: [Det("animal", 0.9, BOX)]}, {100: ("doe", 0.9, "model")})
    run(svc)
    kept, path = svc.reader().execute("SELECT photo_id, path FROM photos WHERE status = 'done'").fetchone()
    del source.files[path]                              # its file is gone from the storage
    with svc.writer() as con:
        photosync.remove_photos(con, svc.settings, [kept])
    assert [r[0] for r in svc.reader().execute("SELECT status FROM photos")] == ["queued"]
    run(svc)
    assert [r[0] for r in svc.reader().execute("SELECT status FROM photos")] == ["done"]
    assert len(sightings(svc)) == 1


# --------------------------------------------------------------------------- one animal, one label
def test_two_boxes_of_different_species_on_one_animal_count_once(settings, source):
    source.add("ridge/IMG_0001.JPG", T0, color=(100, 100, 100))
    svc = service(settings, source, {100: [Det("animal", 0.9, BOX), Det("animal", 0.7, PART)]},
                  {100: [(75, ("deer", 0.59, "model")), (47, ("raccoon", 0.51, "model"))]})
    run(svc)
    assert svc.reader().execute("SELECT count(*) FROM detections").fetchone()[0] == 2   # both boxes are kept
    assert [x[1:] for x in sightings(svc)] == [("deer", 1)]                             # one animal, the best label
    s = season(svc)
    assert "raccoon" not in s["groups"]


def test_two_animals_of_different_species_in_one_frame_both_count(settings, source):
    source.add("ridge/IMG_0001.JPG", T0, color=(100, 100, 100))
    svc = service(settings, source, {100: [Det("animal", 0.9, BOX), Det("animal", 0.8, APART)]},
                  {100: [(75, ("deer", 0.8, "model")), (19, ("raccoon", 0.6, "model"))]})
    run(svc)
    assert [x[1:] for x in sightings(svc)] == [("deer", 1), ("raccoon", 1)]


def test_same_animal_rule():
    assert pipeline.same_animal(BOX, PART)
    assert pipeline.same_animal(BOX, (0.22, 0.2, 0.4, 0.6))           # nearly the same box
    assert not pipeline.same_animal(BOX, APART)
    assert not pipeline.same_animal(BOX, (0.3, 0.5, 0.1, 0.1))        # a small animal in front of a big one


# --------------------------------------------------------------------------- bursts
def burst(settings, source, labels, gap=2, red=(100, 110, 120), boxes=None, **kw):
    for i, r in enumerate(red):
        source.add(f"ridge/IMG_{i + 1:04d}.JPG", T0 + timedelta(seconds=gap * i), color=(r, r, r))
    svc = service(settings, source, boxes or {r: [Det("animal", 0.9, BOX)] for r in red},
                  dict(zip(red, labels)))
    run(svc)
    return svc


def test_a_burst_with_one_frame_mislabeled_is_one_deer_visit(settings, source):
    svc = burst(settings, source, [("deer", 0.59, "model"), ("raccoon", 0.51, "model"), ("deer", 0.62, "model")])
    assert [x[1:] for x in sightings(svc)] == [("deer", 1)] * 3      # the frames stay, all counted as deer
    s = season(svc)
    assert [g for g in s["groups"] if g != "deer_all"] == ["deer"]
    assert len(s["log"]["deer"]) == 1 and s["log"]["deer"][0][:2] == ["2026-11-07T06:40:00", "2026-11-07T06:40:04"]
    best = s["log"]["deer"][0][4]
    assert svc.reader().execute("SELECT path FROM photos WHERE photo_id = ?", (best,)).fetchone()[0] \
        == "ridge/IMG_0003.JPG"                                        # never the frame that was a raccoon guess
    lp = log_photos(s)
    assert len(lp) == len({p for _, p in lp})                          # no photo shown twice
    v = TestClient(create_app(svc)).get("/api/v1/visits", headers=A).json()
    assert len(v) == 1 and v[0]["animals_max"] == {"deer": 1} and v[0]["photos"] == 3
    labs = {r["label"] for r in TestClient(create_app(svc)).get("/api/v1/sightings", headers=A).json()}
    assert labs == {"deer"}


def test_the_night_ir_case(settings, source):
    """A night frame (gray, infrared): "Other animal" at 40% next to the deer at 63% in the same minute."""
    svc = burst(settings, source, [("deer", 0.63, "model"), ("other", 0.40, "model")], gap=3, red=(60, 70))
    ir = [r[0] for r in svc.reader().execute("SELECT ir FROM photos")]
    assert ir == [1, 1]
    assert [x[1:] for x in sightings(svc)] == [("deer", 1), ("deer", 1)]
    assert [g for g in season(svc)["groups"] if g != "deer_all"] == ["deer"]


@pytest.mark.parametrize("labels,boxes,want", [
    # the model sure of both: two animals
    ([("deer", 0.8, "model"), ("raccoon", 0.9, "model")], None, {"deer", "raccoon"}),
    # sure of the raccoon only: the unsure deer frame was the raccoon
    ([("deer", 0.7, "model"), ("raccoon", 0.9, "model")], None, {"raccoon"}),
    # a raccoon checked by eye stays
    ([("deer", 0.7, "model"), ("raccoon", 0.5, "taught")], None, {"deer", "raccoon"}),
    # the raccoon in more frames, but the model surer of the deer: neither is folded into the other
    ([("deer", 0.7, "model"), ("raccoon", 0.5, "model"), ("raccoon", 0.55, "model")], None, {"deer", "raccoon"}),
    # the raccoon in more frames and surer: the odd deer frame was the raccoon
    ([("deer", 0.5, "model"), ("raccoon", 0.6, "model"), ("raccoon", 0.55, "model")], None, {"raccoon"}),
])
def test_a_burst_keeps_real_second_species(settings, source, labels, boxes, want):
    svc = burst(settings, source, labels, red=(100, 110, 120)[:len(labels)])
    assert {x[1] for x in sightings(svc)} == want


def test_a_second_species_seen_beside_the_main_one_stays(settings, source):
    red = (100, 110, 120)
    boxes = {100: [Det("animal", 0.9, BOX), Det("animal", 0.8, APART)], 110: [Det("animal", 0.9, APART)],
             120: [Det("animal", 0.9, BOX)]}
    labels = {100: [(75, ("deer", 0.7, "model")), (19, ("raccoon", 0.5, "model"))],
              110: ("raccoon", 0.5, "model"), 120: ("deer", 0.7, "model")}
    for i, r in enumerate(red):
        source.add(f"ridge/IMG_{i + 1:04d}.JPG", T0 + timedelta(seconds=2 * i), color=(r, r, r))
    svc = service(settings, source, boxes, labels)
    run(svc)
    assert {x[1] for x in sightings(svc)} == {"deer", "raccoon"}


def test_frames_further_apart_than_a_burst_keep_their_labels(settings, source):
    svc = burst(settings, source, [("deer", 0.7, "model"), ("raccoon", 0.5, "model")],
                gap=pipeline.BURST_SECONDS + 30, red=(100, 110))
    assert [x[1] for x in sightings(svc)] == ["deer", "raccoon"]


def test_frames_in_any_order_and_removing_one_settles_the_burst(settings, source):
    """Photos arrive in any order; removing the main species' frame leaves the other one as it was seen."""
    for i, r in enumerate((110, 100, 120)):            # the raccoon frame is processed first
        source.add(f"ridge/{chr(97 + i)}.JPG", T0 + timedelta(seconds=[2, 0, 4][i]), color=(r, r, r))
    labels = {100: ("deer", 0.6, "model"), 110: ("raccoon", 0.5, "model"), 120: ("deer", 0.65, "model")}
    svc = service(settings, source, {r: [Det("animal", 0.9, BOX)] for r in labels}, labels)
    run(svc)
    assert [x[1] for x in sightings(svc)] == ["deer"] * 3
    with svc.writer() as con:
        for p in ("ridge/b.JPG", "ridge/c.JPG"):
            pid = con.execute("SELECT photo_id FROM photos WHERE path = ?", (p,)).fetchone()[0]
            pipeline.remove_photo(con, pid, svc.settings)
    assert [x[1:] for x in sightings(svc)] == [("raccoon", 1)]


def test_fold_burst_unit():
    f = pipeline.fold_burst([(1, [("buck", 1, 0.8, 0.7, "model")]), (2, [("raccoon", 1, 0.5, 0.45, "model")]),
                             (3, [("raccoon", 1, 0.4, 0.3, "model"), ("turkey", 1, 0.3, 0.2, "model")]),
                             (4, [("doe", 1, 0.7, 0.6, "model")])])
    assert f[1] == [("buck", 1, 0.8, 0.7, "model")]
    # the deer group is in two frames, the raccoon in two: the deer wins by score; the turkey folds too
    assert f[2] == [("buck", 1, 0.5, 0.0, "model")]
    assert f[3] == [("buck", 2, 0.4, 0.0, "model")]
    assert pipeline.fold_burst([(1, [("doe", 1, 0.7, 0.6, "model")])]) == {1: [("doe", 1, 0.7, 0.6, "model")]}


# --------------------------------------------------------------------------- old data: the recount fixes it
def test_the_recount_fixes_what_older_servers_counted(settings, source, monkeypatch):
    """A database from before these rules: the copy counted as a photo of its own, the second box and the
    burst frame as raccoon visits. The recount on upgrade (count_rules) counts each once, without the models."""
    for i, r in enumerate((100, 110, 120)):
        source.add(f"ridge/IMG_{i + 1:04d}.JPG", T0 + timedelta(seconds=2 * i), color=(r, r, r))
    source.files["copy/IMG_0001.JPG"] = source.files["ridge/IMG_0001.JPG"]
    boxes = {100: [Det("animal", 0.9, BOX), Det("animal", 0.7, PART)], 110: [Det("animal", 0.9, BOX)],
             120: [Det("animal", 0.9, BOX)]}
    labels = {100: [(75, ("deer", 0.59, "model")), (47, ("raccoon", 0.51, "model"))],
              110: ("raccoon", 0.51, "model"), 120: ("deer", 0.62, "model")}
    with monkeypatch.context() as m:                    # the old rules
        m.setattr(pipeline, "same_content", lambda con, sha, pid: None)
        m.setattr(pipeline, "one_label_per_animal", lambda animals: list(animals))
        m.setattr(pipeline, "BURST_SECONDS", -1)
        svc = service(settings, source, boxes, labels)
        run(svc)
        old = season(svc)
    assert "raccoon" in old["groups"] and old["tiles"]["photos"] == 4
    assert len(log_photos(old)) > len({p for _, p in log_photos(old)}) or len(old["log"]["raccoon"]) >= 1
    with svc.writer() as con:
        db.set_meta(con, "count_rules", 1)              # as an older server left it
    svc.detector = None                                 # no model is needed
    con = svc.reader()
    assert db.get_meta(con, "count_rules") != str(recount.RULES_VERSION)
    st = recount.recount(con, svc.settings)
    assert st["copies"] == 1 and st["requeued"] == 0 and st["changed"] >= 1
    assert sorted(r[0] for r in con.execute("SELECT status FROM photos")) == ["done", "done", "done", "duplicate"]
    new = season(svc)
    assert [g for g in new["groups"] if g != "deer_all"] == ["deer"] and len(new["log"]["deer"]) == 1
    assert new["tiles"]["photos"] == 3
    assert db.get_meta(con, "count_rules") == str(recount.RULES_VERSION)
    assert recount.recount(con, svc.settings)["changed"] == 0          # settled: a second recount changes nothing
    assert json.loads(db.get_meta(con, "last_recount"))["copies"] == 0


# --------------------------------------------------------------------------- the fingerprint job
def test_fingerprinting_older_photos_finds_copies(settings, source, monkeypatch):
    from chforecast import hashfill
    import hashlib
    source.add("inbox/IMG_0001.JPG", T0, color=(100, 100, 100))
    source.files["other/IMG_0001.JPG"] = source.files["inbox/IMG_0001.JPG"]
    svc = service(settings, source, {100: [Det("animal", 0.9, BOX)]}, {100: ("doe", 0.9, "model")})
    with monkeypatch.context() as m:   # processed before fingerprints were kept: both done, no hashes
        m.setattr(pipeline, "keep_hash", lambda *a, **k: None)
        run(svc)
    con = svc.reader()
    assert [r[0] for r in con.execute("SELECT status FROM photos")] == ["done", "done"]
    sha = hashlib.sha256(source.files["inbox/IMG_0001.JPG"]).hexdigest()
    for pid, size in con.execute("SELECT photo_id, size FROM photos ORDER BY photo_id").fetchall():
        hashfill.keep(con, pid, size, sha, svc.settings)
    assert sorted(r[0] for r in con.execute("SELECT status FROM photos")) == ["done", "duplicate"]
    assert len(sightings(svc)) == 1
