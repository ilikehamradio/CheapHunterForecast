"""Security review, fourth round (made-up data only): what the owner said an animal is survives a merge, its undo, a photo
read again and a copy; and a change from another page is refused on plain http too."""
import pytest
from fastapi.testclient import TestClient
from chforecast import corrections, db, merge, pipeline, recount
from chforecast.api import create_app
from tests.conftest import FakeSource
from tests.test_merge import counts, photos_of, processed_backup, quick_kdf, server, stage  # noqa: F401
from tests.test_sec_review2 import whole


class Stop(Exception):
    pass


def rig(tmp_path, src):
    _, f = processed_backup(tmp_path, photos_of())
    sv = server(tmp_path, "mine", src)
    sv.poll_once()
    return sv, stage(sv.settings, f)


def fix_then_stop(sv, staged, unseen=False):
    con, got = sv.reader(), []

    def progress(done, total):
        if done:
            r = con.execute("SELECT photo_id, path FROM photos WHERE status = 'done' LIMIT 1").fetchone()
            corrections.apply(con, sv.settings, sv.classifier, {"photo_id": r["photo_id"]}, "turkey")
            got.append(r["path"])
            raise Stop
    with pytest.raises(Stop):
        merge.apply(sv.settings, staged, unseen, progress=progress)
    return con, got[0]


def counted(con, path):
    return [tuple(r) for r in con.execute("SELECT s.label, s.id_source FROM sightings s JOIN photos p USING (photo_id) "
                                          "WHERE p.path = ?", (path,))]


def test_a_fix_made_during_a_stopped_merge_counts_after_bringing_it_in_again(tmp_path):
    sv, staged = rig(tmp_path, photos_of())
    con, path = fix_then_stop(sv, staged)
    merge.apply(sv.settings, staged)                       # "bring it in once more"
    recount.recount(con, sv.settings)
    assert counted(con, path) == [("turkey", "user")]


def test_a_fix_on_a_photo_queued_again_survives_a_merge(tmp_path):      # v0.1.43 fails this too
    sv, staged = rig(tmp_path, photos_of())
    sv.work_once()
    con = sv.reader()
    r = con.execute("SELECT photo_id, path FROM photos LIMIT 1").fetchone()
    corrections.apply(con, sv.settings, sv.classifier, {"photo_id": r["photo_id"]}, "turkey")
    with con:
        pipeline.requeue(con, r["photo_id"])
    merge.apply(sv.settings, staged)
    recount.recount(con, sv.settings)
    assert counted(con, r["path"]) == [("turkey", "user")]


def test_a_fix_on_an_added_photo_survives_the_undo(tmp_path):
    sv, staged = rig(tmp_path, FakeSource())
    con, path = fix_then_stop(sv, staged, unseen=True)
    sv.source.files.update(photos_of().files)
    sv.poll_once()
    sv.work_once()
    assert counted(con, path) == [("turkey", "user")]


def test_plain_http_change_from_another_port_is_refused(service):
    """What Chromium really sends over http:// to anything but localhost: no Sec-Fetch-Site, an Origin, the cookie."""
    c = TestClient(create_app(service), base_url="http://192.0.2.10:8080")
    assert c.post("/web/api/login", json={"token": "test-token"}).status_code == 200
    r = c.post("/web/api/pairing/code", headers={"Origin": "http://192.0.2.10:9000"})
    assert r.status_code == 403


@pytest.mark.parametrize("hdr,status", [
    ({}, 200),                                                            # neither header: as before
    ({"Origin": "http://192.0.2.10:8080"}, 200),
    ({"Referer": "http://192.0.2.10:8080/#settings"}, 200),
    ({"Origin": "https://forecast.example.com"}, 200),                    # PUBLIC_URL
    ({"Origin": "http://192.0.2.10"}, 403),
    ({"Origin": "http://192.0.2.10:9000", "Referer": "http://192.0.2.10:8080/"}, 403),
    ({"Referer": "http://192.0.2.10:9000/x"}, 403),
    ({"Origin": "https://photos.example.com"}, 403),
    ({"Origin": "https://forecast.example.com:8443"}, 403),
    ({"Origin": "http://192.0.2.10.evil.example:8080"}, 403),
    ({"Origin": "http://192.0.2.10.evil.example:8080"}, 403),
    ({"Origin": "null"}, 403), ({"Origin": "null", "Referer": "http://192.0.2.10:8080/"}, 403),
    ({"Origin": "null", "X-API-Token": "test-token"}, 200),               # no cookie stands in for the key
    ({"Origin": "http://["}, 200),                                        # nobody can tell: SameSite=Strict has to do
    ({"Origin": "https://localhost", "X-API-Token": "test-token"}, 200),  # the app and scripts send the key itself
    ({"Origin": "http://192.0.2.10:9000", "Authorization": "Basic YTpi"}, 403),
    ({"Origin": "http://192.0.2.10:9000", "Sec-Fetch-Site": "same-origin"}, 200),   # the browser's own word first
    # behind a proxy
    ({"Host": "forecast:80", "X-Forwarded-Host": "deer.example.org", "Origin": "http://deer.example.org"}, 200),
    ({"Host": "forecast:80", "X-Forwarded-Host": "deer.example.org", "X-Forwarded-Port": "8443", "Origin": "https://deer.example.org:8443"}, 200),
    ({"Host": "forecast:80", "X-Forwarded-Host": "deer.example.org", "Origin": "http://photos.example.org"}, 403),
    ({"Host": "deer.example.org", "X-Forwarded-For": "192.0.2.7", "Origin": "http://deer.example.org:8443"}, 200),   # $host
    ({"Host": "deer.example.org", "X-Forwarded-For": "192.0.2.7", "Origin": "http://photos.example.org"}, 403),
    ({"Host": "deer.example.org", "Origin": "http://deer.example.org:8443"}, 200),     # the port may have been dropped
    ({"Host": "forecast.example.com", "Origin": "http://forecast.example.com:9000"}, 403),     # PUBLIC_URL knows it
])
def test_a_page_without_sec_fetch_site_is_told_by_its_address(service, hdr, status):
    service.settings.public_url = "https://forecast.example.com"
    c = TestClient(create_app(service), base_url="http://192.0.2.10:8080", cookies={"chf_token": "test-token"})
    assert c.post("/web/api/pairing/code", headers=hdr).status_code == status
    assert c.get("/web/api/config", headers=hdr).status_code in (200, 401)      # reading is never refused by this


def test_a_proxy_that_hides_the_address_keeps_working_until_public_url_is_set(service):
    service.settings.public_url = ""
    c = TestClient(create_app(service), base_url="http://192.0.2.10:8080", cookies={"chf_token": "test-token"})
    hdr = {"Host": "forecast:80", "Origin": "http://deer.example.org"}              # and not a word from the proxy
    assert c.post("/web/api/pairing/code", headers=hdr).status_code == 200
    assert c.post("/web/api/pairing/code", headers={**hdr, "X-Forwarded-For": "192.0.2.7"}).status_code == 200
    r = c.post("/web/api/login", json={"token": "test-token"})                      # what covers the rest
    assert "samesite=strict" in r.headers["set-cookie"].lower()
    service.settings.public_url = "http://deer.example.net"
    assert c.post("/web/api/pairing/code", headers=hdr).status_code == 403
    service.settings.public_url = "http://deer.example.org"
    assert c.post("/web/api/pairing/code", headers=hdr).status_code == 200


def test_a_fix_where_no_box_is_found_any_more_keeps_its_box(tmp_path):
    """The owner's animal stays when the photo is read again, or brought in, with its box somewhere else or gone."""
    sv, staged = rig(tmp_path, photos_of())
    sv.work_once()
    con = sv.reader()
    ids = [r[0] for r in con.execute("SELECT photo_id FROM photos ORDER BY photo_id LIMIT 2")]
    for pid in ids:
        corrections.apply(con, sv.settings, sv.classifier, {"photo_id": pid}, "turkey")
    with con:
        con.execute("UPDATE user_labels SET x = 0.0, y = 0.0, w = 0.05, h = 0.05")
        for pid in ids:
            pipeline.requeue(con, pid)
    before = whole(sv.settings.db_path)

    def stop(done, total):
        if done == total:
            raise Stop
    with pytest.raises(Stop):
        merge.apply(sv.settings, staged, progress=stop)
    assert whole(sv.settings.db_path) == before
    assert merge.apply(sv.settings, staged)["merged"] == 2
    recount.recount(con, sv.settings)
    q = "SELECT count(*) FROM sightings WHERE label = 'turkey' AND id_source = 'user'"
    assert con.execute(q).fetchone()[0] == 2
    with con:
        pipeline.requeue(con, ids[0])
    sv.work_once()
    assert con.execute(q).fetchone()[0] == 2
    # another file under the same name is another photo: no animal is put into it
    with con:
        con.execute("DELETE FROM detections WHERE photo_id = ?", (ids[0],))
        con.execute("UPDATE photo_hashes SET sha256 = 'other' WHERE photo_id = ?", (ids[0],))
        pipeline.requeue(con, ids[0])
    sv.work_once()
    assert con.execute(q).fetchone()[0] == 1


def test_a_fix_on_a_photo_that_turns_out_to_be_a_copy_counts_on_the_one_kept(tmp_path):
    src = photos_of()
    sv, _ = rig(tmp_path, src)
    sv.work_once()
    con = sv.reader()
    kept = con.execute("SELECT photo_id, path FROM photos ORDER BY photo_id LIMIT 1").fetchone()
    src.files["zz/copy.JPG"] = src.files[kept["path"]]
    sv.poll_once()
    pid = con.execute("SELECT photo_id FROM photos WHERE path = 'zz/copy.JPG'").fetchone()[0]
    box = con.execute("SELECT x, y, w, h FROM detections WHERE photo_id = ?", (kept["photo_id"],)).fetchone()
    with con:
        con.execute("INSERT INTO user_labels (photo_id, label, vec, labeled_at, counted, x, y, w, h) "
                    "VALUES (?, 'turkey', x'', '', 'turkey', ?, ?, ?, ?)", (pid, *box))
    sv.work_once()
    assert con.execute("SELECT status FROM photos WHERE photo_id = ?", (pid,)).fetchone()[0] == "duplicate"
    assert counted(con, kept["path"]) == [("turkey", "user")]


def test_an_added_photo_the_owner_labeled_waits_for_its_file(tmp_path):
    sv, staged = rig(tmp_path, FakeSource())
    con, path = fix_then_stop(sv, staged, unseen=True)
    assert counts(con) == {"error": 1} and not merge.unfinished(con)       # the others are gone, this one waits
    sv.poll_once()
    sv.work_once()
    assert counts(con) == {"error": 1}                                     # not there yet: not tried, not lost
    assert merge.apply(sv.settings, staged, True)["merged"] == 6           # or the results come in again
    recount.recount(con, sv.settings)
    assert counted(con, path) == [("turkey", "user")]
    assert db.get_meta(con, "last_merge")
