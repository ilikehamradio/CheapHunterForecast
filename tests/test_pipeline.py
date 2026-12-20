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


def test_damaged_photo_is_read_as_far_as_it_goes(service, source):
    # regression: a camera that wrote only part of a photo (EXIF time fine, image data cut short) used to fail
    # three times and end as 'error', dropping the photo from coverage; the old pipeline kept it
    import io

    from PIL import Image
    im = Image.effect_noise((640, 360), 60).convert("RGB")                 # noise: data all through the file
    buf = io.BytesIO()
    ex = Image.Exif()
    ex[306] = "2026:11:01 06:00:00"
    im.save(buf, "JPEG", exif=ex, quality=90)
    data = buf.getvalue()
    source.files["feeder/cut.jpg"] = data[:len(data) // 2]
    source.add("feeder/ok.jpg", datetime(2026, 11, 1, 7, 0))
    run(service)
    rows = {r["path"]: r for r in service.reader().execute("SELECT * FROM photos")}
    assert rows["feeder/cut.jpg"]["status"] == "done" and rows["feeder/cut.jpg"]["ts"] == "2026-11-01T06:00:00"
    assert rows["feeder/cut.jpg"]["error"] == pipeline.DAMAGED
    assert rows["feeder/ok.jpg"]["status"] == "done" and rows["feeder/ok.jpg"]["error"] is None


def test_damaged_decode_leaves_pillow_strict():
    import io

    from PIL import Image, ImageFile

    from chforecast.extract import _decode_half
    buf = io.BytesIO()
    Image.effect_noise((320, 180), 60).convert("RGB").save(buf, "JPEG")
    im, damaged = _decode_half(buf.getvalue()[:2000])
    assert damaged and im.size == (160, 90)
    assert ImageFile.LOAD_TRUNCATED_IMAGES is False
    assert _decode_half(buf.getvalue())[1] is False


def test_no_detector_leaves_queue(settings, source):
    from chforecast.service import Service
    from tests.conftest import FakeClassifier
    svc = Service(settings, detector=None, classifier=FakeClassifier(), source=source)
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0))
    svc.poll_once()
    assert svc.work_once() == 0
    assert pipeline.queue_counts(svc.reader()) == {"queued": 1}


def test_nested_duplicate_box_counts_once(settings, source):
    # regression for RT-DETR: a head box inside the whole-animal box was counted as a second animal
    from chforecast.models import Det
    from chforecast.service import Service

    class Nested:
        def detect(self, im):
            return [Det("animal", 0.9, (0.2, 0.2, 0.4, 0.4)), Det("animal", 0.7, (0.25, 0.25, 0.08, 0.08)),
                    Det("animal", 0.8, (0.7, 0.2, 0.2, 0.2))]                     # a separate animal

    class Labels:
        def classify(self, crop):
            return "doe", 0.9, "model"

    svc = Service(settings, detector=Nested(), classifier=Labels(), source=source)
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0))
    run(svc)
    rows = dict(svc.reader().execute("SELECT label, count FROM sightings").fetchall())
    assert svc.reader().execute("SELECT count(*) FROM detections").fetchone()[0] == 3     # all boxes are kept
    assert rows == {"doe": 2}                                                         # the head box isn't counted


def test_counted_drops_same_species_nested_box():
    from chforecast.models import Det
    deer, head = Det("animal", 0.9, (0.2, 0.2, 0.4, 0.4)), Det("animal", 0.7, (0.25, 0.25, 0.08, 0.08))
    lab = ("doe", 0.9, "model")
    assert pipeline.counted([(deer, lab), (head, ("deer", 0.8, "model"))]) == [(deer, lab)]
    assert len(pipeline.counted([(deer, lab), (head, ("raccoon", 0.8, "model"))])) == 2
    assert len(pipeline.counted([(deer, lab), (head, ("deer", 0.8, "model"))], contain=None)) == 2
    assert pipeline.counted([(deer, ("none", 0.9, "model")), (head, None)]) == []
