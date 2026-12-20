from datetime import datetime

from chforecast import pipeline


def visits(service):
    return [tuple(r) for r in service.reader().execute(
        "SELECT start_ts, end_ts, photos FROM visits ORDER BY start_ts")]


def run(service):
    service.poll_once()
    return service.work_once()


def test_visits_group_and_merge_out_of_order(service, source):
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0))
    source.add("feeder/b.jpg", datetime(2026, 11, 1, 6, 5))
    source.add("feeder/c.jpg", datetime(2026, 11, 1, 6, 25))
    assert run(service) == 3
    assert visits(service) == [("2026-11-01T06:00:00", "2026-11-01T06:05:00", 2),
                               ("2026-11-01T06:25:00", "2026-11-01T06:25:00", 1)]
    # a later card fills the gap (exactly VISIT_GAP_MINUTES from each side): the two visits merge
    source.add("feeder/d.jpg", datetime(2026, 11, 1, 6, 15))
    assert run(service) == 1
    assert visits(service) == [("2026-11-01T06:00:00", "2026-11-01T06:25:00", 4)]


def test_duplicates_and_requeue_on_change(service, source):
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0))
    source.add("feeder/copy/a.jpg", datetime(2026, 11, 1, 6, 0))      # same card copied twice
    run(service)
    q = pipeline.queue_counts(service.reader())
    assert q == {"done": 1, "duplicate": 1}
    # the file changes (re-exported): it's reprocessed and its old results are dropped
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 9, 0), color=(10, 10, 10))
    run(service)
    assert visits(service)[0][0] == "2026-11-01T09:00:00"


def test_camera_clock_change_reprocesses(service, source):
    source.add("feeder/a.jpg", datetime(2026, 1, 10, 7, 0))
    run(service)
    con = service.reader()
    with service.writer() as c:
        c.execute("UPDATE cameras SET clock = 'always_dst' WHERE camera = 'feeder'")
        c.execute("UPDATE photos SET status = 'queued' WHERE camera = 'feeder'")
        service.reset_camera(c, "feeder")
    assert con.execute("SELECT count(*) FROM visits").fetchone()[0] == 0
    service.work_once()
    assert visits(service) == [("2026-01-10T06:00:00", "2026-01-10T06:00:00", 1)]


def test_bad_photo_retries_then_errors(service, source):
    source.files["feeder/bad.jpg"] = b"not a jpeg"
    for _ in range(3):
        run(service)
    row = service.reader().execute("SELECT status, attempts FROM photos").fetchone()
    assert tuple(row) == ("error", 3)


def test_no_detector_leaves_queue(settings, source):
    from chforecast.service import Service
    from tests.conftest import FakeClassifier
    svc = Service(settings, detector=None, classifier=FakeClassifier(), source=source)
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0))
    svc.poll_once()
    assert svc.work_once() == 0
    assert pipeline.queue_counts(svc.reader()) == {"queued": 1}
