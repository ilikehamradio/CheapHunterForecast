"""A "Wrong animal?" on one photo changes only that photo. The case behind it: two photos of a doe in the same minute, the
model unsure of the second. The first fixed to Turkey made the second a turkey too, because a burst's unsure frames count
as its main animal (pipeline.fold_burst) and the fixed photo had become the main one."""
from datetime import timedelta

import pytest

from chforecast import corrections, db, pipeline, recount
from tests.test_fix_scope import T0, photo

AT = T0 + timedelta(days=3)


@pytest.fixture
def burst(service):
    """make([(label, prob)] or [[(label, prob), ...]]): one photo each, 10 s apart. Returns their ids."""
    con = service.reader()
    with con:
        con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('creek', 'Creek', '2026-11-01T00:00:00')")

    def make(frames, gap=10):
        with con:
            ids = [photo(con, f"creek/n{i}.jpg", AT + timedelta(seconds=gap * i), f if isinstance(f, list) else [f])
                   for i, f in enumerate(frames)]
        corrections.recount_around(con, service.settings, ids)
        return ids
    return make


def of(sv, pid):
    return {r[0]: r[1] for r in sv.reader().execute("SELECT label, count FROM sightings WHERE photo_id = ?", (pid,))}


def fix(sv, target, label, count=None):
    return corrections.apply(sv.reader(), sv.settings, sv.classifier, target, label, count)["correction_id"]


def settled(sv):
    """A full recount, and each photo counted again on its own (as new photos are), find nothing to change."""
    con = sv.reader()
    assert recount.recount(con, sv.settings, requeue=False)["changed"] == 0
    with con:
        for cam, ts in con.execute("SELECT camera, ts FROM photos ORDER BY ts").fetchall():
            assert pipeline.settle_burst(con, cam, ts, sv.settings) == 0
            assert pipeline.settle_around(con, sv.settings, [(cam, ts)]) == 0


def test_the_unsure_photo_beside_it_stays_a_doe(service, burst):
    a, b = burst([("doe", 0.9), ("doe", 0.5)])
    cid = fix(service, {"photo_id": a, "from": "doe"}, "turkey")
    assert (of(service, a), of(service, b)) == ({"turkey": 1}, {"doe": 1})
    settled(service)
    corrections.undo(service.reader(), service.settings, cid)
    assert (of(service, a), of(service, b)) == ({"doe": 1}, {"doe": 1})
    settled(service)


@pytest.mark.parametrize("label", ["turkey", "buck", "raccoon", "none", "person", "vehicle", "other"])
def test_a_photo_counted_as_its_neighbors_animal_stays_that(service, burst, label):
    """The model's own burst rule made the raccoon frame a doe: it still does, whatever the doe beside it is fixed to."""
    a, b = burst([("doe", 0.9), ("raccoon", 0.5)])
    assert of(service, b) == {"doe": 1}
    fix(service, {"photo_id": a}, label)
    assert of(service, a) == ({} if label in ("none", "person", "vehicle") else {label: 1})
    assert of(service, b) == {"doe": 1}
    settled(service)


def test_fixing_the_fix_and_a_fix_of_nothing(service, burst):
    a, b, c = burst([("doe", 0.9), ("doe", 0.5), [("none", 0.9)]])
    cid = fix(service, {"photo_id": a}, "turkey")
    fix(service, {"correction_id": cid}, "coyote", 2)
    fix(service, {"photo_id": c}, "hog")                   # nothing was counted in it: no frame of the burst before, or now
    assert [of(service, x) for x in (a, b, c)] == [{"coyote": 1}, {"doe": 1}, {"hog": 1}]
    settled(service)


def test_a_photo_with_two_animals_keeps_the_other(service, burst):
    a, b, c = burst([[("raccoon", 0.5), ("coyote", 0.4)], ("doe", 0.9), ("doe", 0.9)])
    assert of(service, a) == {"doe": 2}
    det = service.reader().execute("SELECT min(det_id) FROM detections WHERE photo_id = ?", (a,)).fetchone()[0]
    fix(service, {"photo_id": a, "det_ids": [det]}, "raccoon")
    assert of(service, a) == {"doe": 1, "raccoon": 1} and of(service, b) == of(service, c) == {"doe": 1}
    settled(service)


def test_a_fix_of_the_whole_visit_and_the_teach_page_still_pull_the_unsure_ones(service, burst):
    a, b = burst([("doe", 0.9), ("raccoon", 0.5)])
    con = service.reader()
    vid = con.execute("SELECT visit_id FROM sightings WHERE photo_id = ?", (a,)).fetchone()[0]
    fix(service, {"visit_id": vid, "from": "doe"}, "turkey")
    assert (of(service, a), of(service, b)) == ({"turkey": 1}, {"turkey": 1})
    # then one photo of it: the one beside it stays what the visit's fix made it
    fix(service, {"photo_id": a}, "hog")
    assert (of(service, a), of(service, b)) == ({"hog": 1}, {"turkey": 1})
    settled(service)
    with con:                                              # the same mark from the Teach page: not about one photo only
        con.execute("UPDATE user_labels SET correction_id = NULL WHERE photo_id = ?", (a,))
    recount.recount(con, service.settings, requeue=False)
    assert of(service, b) == {"hog": 1}


def test_undoing_the_visits_fix_under_a_one_photo_fix(service, burst):
    a, b = burst([("doe", 0.9), ("raccoon", 0.5)])
    con = service.reader()
    vid = con.execute("SELECT visit_id FROM sightings WHERE photo_id = ?", (a,)).fetchone()[0]
    whole = fix(service, {"visit_id": vid, "from": "doe"}, "turkey")
    fix(service, {"photo_id": a}, "hog")
    corrections.undo(con, service.settings, whole)
    assert (of(service, a), of(service, b)) == ({"hog": 1}, {"doe": 1})        # as if the visit had never been fixed
    settled(service)


def test_a_new_photo_joins_the_burst_as_the_model_saw_it(service, burst):
    """Counted one photo at a time (new photos) the same way as by a recount, also beside one fixed to nothing."""
    a, b = burst([("doe", 0.9), ("doe", 0.6)], gap=50)
    fix(service, {"photo_id": b}, "none")
    con, s = service.reader(), service.settings
    with con:
        c = photo(con, "creek/new.jpg", AT + timedelta(seconds=100), [("raccoon", 0.5)])
        rows = con.execute(pipeline.DET_SELECT + " WHERE d.photo_id = ?", (c,)).fetchall()
        pipeline.add_sightings(con, c, AT + timedelta(seconds=100), "creek", False, pipeline.labeled_from_rows(rows, s), s)
    assert [of(service, x) for x in (a, b, c)] == [{"doe": 1}, {}, {"doe": 1}]
    settled(service)


def test_old_and_broken_bookkeeping(service, burst):
    """A fix from before the history was kept, one whose correction is gone, and one with nothing to go back to."""
    a, b = burst([("doe", 0.9), ("doe", 0.5)])
    fix(service, {"photo_id": a}, "turkey")
    con = service.reader()
    with con:
        con.execute("DELETE FROM label_history")
    assert recount.recount(con, service.settings, requeue=False)["changed"] == 0 and of(service, b) == {"doe": 1}
    with con:
        con.execute("UPDATE corrections SET prev = '[]'")
        con.execute("UPDATE user_labels SET model_label = NULL, model_prob = NULL")
    recount.recount(con, service.settings, requeue=False)
    assert (of(service, a), of(service, b)) == ({"turkey": 1}, {"doe": 1})
    with con:
        con.execute("DELETE FROM corrections")
    recount.recount(con, service.settings, requeue=False)                      # nothing says it was one photo: no error
    assert of(service, a) == {"turkey": 1}


def test_an_upgrade_counts_the_photos_pulled_along_again(service, burst):
    a, b = burst([("doe", 0.9), ("doe", 0.5)])
    fix(service, {"photo_id": a}, "turkey")
    con = service.reader()
    with con:                                              # as v0.1.47 left it
        con.execute("UPDATE sightings SET label = 'turkey', score = 0 WHERE photo_id = ?", (b,))
        db.set_meta(con, "count_rules", 4)
    assert db.get_meta(con, "count_rules") != str(recount.RULES_VERSION)       # the service recounts once at start
    recount.recount(con, service.settings)
    assert of(service, b) == {"doe": 1}
