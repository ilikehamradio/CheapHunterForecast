"""Speed-ups that must give exactly what the slower code gave: stored-time parsing, folder counts in SQL, and the
index the per-camera counts use."""
from collections import Counter, defaultdict
from datetime import datetime

import pytest

from chforecast import db, folders
from chforecast.sources import camera_of

ISO = "%Y-%m-%dT%H:%M:%S"


@pytest.mark.parametrize("ts", ["2026-11-05T06:30:00", "2024-02-29T23:59:59", "1999-01-01T00:00:00"])
def test_parse_ts_matches_strptime(ts):
    got = db.parse_ts(ts)
    assert got == datetime.strptime(ts, ISO) and got.tzinfo is None and type(got) is datetime


def outcome(f, ts):
    try:
        got = f(ts)
        return (got, got.tzinfo, type(got))
    except ValueError:
        return "ValueError"


@pytest.mark.parametrize("ts", ["2026-11-05", "2026-11-05T06:30", "2026-11-05T06:30:00.5", "2026-11-05 06:30:00",
                                "2026-11-05T06:30:00+05", "2026-11-0506:30:00Z", "2026-W45-4T06:30:00",
                                "2026-11-31T06:30:00", "2026-11-05T24:00:00", "2026-11-05T23:59:60", "",
                                "\uff12\uff10\uff12\uff16-11-05T06:30:00", "2026-1-5T6:3:0", "2026-11-05T6:30:0Z",
                                "2026-11- 5T06:30:00", "2026-11-05T 6:30:00"])
def test_parse_ts_fails_or_parses_as_strptime_does(ts):
    # what strptime refused stays refused, and the odd forms it took (unpadded, full-width digits) still parse
    assert outcome(db.parse_ts, ts) == outcome(lambda x: datetime.strptime(x, ISO), ts)


PATHS = ["cam/a.jpg", "cam/sub/b.jpg", "cam//c.jpg", "top.jpg", "./cam/d.jpg", "./e.jpg", "/abs/f.jpg",
         "10-03-2026/g.jpg", "DCIM/100MEDIA/h.jpg", "100MEDIA/i.jpg", "cam/", "cam/.", "cam/./j.jpg", "../k.jpg",
         "Cam 2/l.JPG", "a_b/o.jpg", "a%b/p.jpg", "ünï/q.jpg"]


def naive(con):
    counts, copies, on = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    for sid, path, cam, status in con.execute("SELECT source_id, path, camera, status FROM photos"):
        f = camera_of(path)
        counts[sid][f] += 1
        copies[sid][f] += status == "duplicate"
        on[sid, f][cam] += 1
    return counts, copies, on


def test_folder_counts_match_camera_of_on_every_path(tmp_path):
    con = db.init(tmp_path / "f.db")
    with con:
        con.execute("INSERT INTO sources (source_id, spec, added_at) VALUES (2, 'local:/x', '2026-01-01T00:00:00')")
        for cam in ("cam", "other", "zz"):
            con.execute("INSERT INTO cameras (camera, name, created_at) VALUES (?, ?, '2026-01-01T00:00:00')",
                        (cam, cam))
        rows = []
        for sid in (1, 2):
            for i, p in enumerate(PATHS):
                rows.append((sid, p, "done", None if i % 2 else "other"))
                rows.append((sid, "x" + p if p[0] not in "./" else p + "x", "duplicate", "cam"))   # another folder
            for k, cam in enumerate(["zz", "cam", "zz", "cam"]):          # a tie: zz's photo comes first
                rows.append((sid, f"tie/{k}.jpg", "done", cam))
        con.executemany("INSERT INTO photos (source_id, path, size, status, camera, queued_at) "
                        "VALUES (?, ?, 1, ?, ?, '2026-01-01T00:00:00')", rows)
    counts, copies, on = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    for sid, f, cam, k, dup in folders.folder_counts(con):
        counts[sid][f] += k
        copies[sid][f] += dup
        on[sid, f][cam] += k
    want = naive(con)
    assert (counts, copies, on) == want
    # ties in most_common break by the first photo, as before
    assert on[1, "tie"].most_common(1) == [("zz", 2)]
    for key, c in want[2].items():
        assert list(on[key]) == list(c) and on[key].most_common(1) == c.most_common(1)


def test_camera_counts_use_the_camera_index(tmp_path):
    # /api/v1/status counts every camera's photos: without photos_camera that's a scan of every photo per camera
    con = db.init(tmp_path / "i.db")
    plan = " ".join(r[3] for r in con.execute(
        "EXPLAIN QUERY PLAN SELECT c.camera, count(CASE WHEN p.status = 'done' THEN 1 END), "
        "max(CASE WHEN p.status = 'done' THEN p.ts END) FROM cameras c LEFT JOIN photos p ON p.camera = c.camera "
        "AND p.status IN ('done', 'duplicate') GROUP BY c.camera"))
    assert "photos_camera" in plan


@pytest.mark.parametrize("url", ["/static/app.js", "/static/app.css", "/howto", "/favicon.ico",
                                 "/static/howto/app-activity.webp"])
def test_web_files_answer_if_none_match_with_304(service, url):
    # every page load asks again (no-cache): a browser with the file gets 304, not 560 KB of scripts again
    from fastapi.testclient import TestClient
    from chforecast.api import create_app
    c = TestClient(create_app(service))
    r = c.get(url)
    tag, cache = r.headers["etag"], r.headers["cache-control"]
    assert r.status_code == 200 and r.content
    for asked in (tag, "W/" + tag, f'"other", {tag}', "*"):
        again = c.get(url, headers={"If-None-Match": asked})
        assert again.status_code == 304 and not again.content
        assert again.headers["etag"] == tag and again.headers["cache-control"] == cache
    assert c.get(url, headers={"If-None-Match": '"other"'}).status_code == 200


def test_large_answers_without_secrets_are_gzipped_and_nothing_else(service, source):
    from fastapi.testclient import TestClient
    from chforecast.api import create_app
    c = TestClient(create_app(service))
    H = {"Authorization": "Bearer test-token", "Accept-Encoding": "gzip"}
    start = datetime(2026, 11, 1)
    for d in range(20):
        source.add(f"feeder/{d:02d}.jpg", start.replace(day=1 + d, hour=6))
    service.poll_once()
    service.work_once()
    for url in ("/static/app.js", "/static/app.css", "/", "/howto", "/api/v1/visits?from=2026-11-01&to=2026-11-30",
                "/api/v1/sightings?limit=100", "/web/api/season", "/api/v1/forecast"):
        r = c.get(url, headers=H)
        assert r.status_code == 200, url
        if len(r.content) >= 1024:
            assert r.headers.get("content-encoding") == "gzip" and "Accept-Encoding" in r.headers["vary"], url
    # never an answer that may hold a key, token or sign-in code (BREACH), nor pictures or without Accept-Encoding
    for method, url in (("GET", "/api/v1/status"), ("GET", "/api/v1/share-keys"), ("GET", "/web/api/pairing"),
                        ("POST", "/api/v1/share-keys"), ("GET", "/static/howto/app-activity.webp"),
                        ("GET", "/static/favicon.ico")):
        r = c.request(method, url, headers=H, json={"label": "Friend " * 300, "scopes": ["forecast"]}
                      if method == "POST" else None)
        assert "content-encoding" not in r.headers, url
    r = c.get("/static/app.js", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in r.headers and len(r.content) > 100_000
