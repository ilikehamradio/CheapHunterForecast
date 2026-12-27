"""The Photo source card's "is it working?" status: phase, progress, rate and time left (progress.py), the
/api/v1/status `activity` object and who may see it, and the card's plain words (webapp/activity.js)."""
import json
import shutil
import subprocess
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import progress
from chforecast.api import create_app
from chforecast.service import PausedSource
from tests.test_sharing import ADMIN, SHARE_ROUTES, hdr, make_key

NOW = "2026-10-01T12:00:00"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


# ------------------------------------------------------------------ math
def test_rate_needs_a_few_photos_over_a_few_seconds():
    assert progress.rate_per_min([], 10) is None
    assert progress.rate_per_min([1, 2], 10) is None                 # too few
    assert progress.rate_per_min([10, 10.5, 11], 11) is None         # too short a span
    assert progress.rate_per_min([0, 20, 40, 60], 60) == 4.0         # 4 photos in a minute
    # only the last five minutes count: an old burst doesn't hold the rate up
    old = [float(t) for t in range(0, 100)]
    assert progress.rate_per_min(old + [700, 760, 820], 820) == 1.5  # 3 photos over 120 s


def test_eta_and_percent():
    assert progress.eta_seconds(0, None) == 0
    assert progress.eta_seconds(10, None) is None and progress.eta_seconds(10, 0) is None
    assert progress.eta_seconds(180, 90) == 120
    assert progress.eta_seconds(18796, 90) == 12531                  # about 3 h 29 min
    assert progress.percent(0, 0) is None and progress.percent(5, None) is None
    assert progress.percent(1, 3) == 33 and progress.percent(3, 3) == 100 and progress.percent(9, 3) == 100


def test_tracker_counts_a_pass_and_remembers_the_last_one():
    clk = Clock()
    t = progress.Tracker(clock=clk)
    assert t.facts() == {"checking": False, "in_pass": False, "pass_done": 0, "rate": None, "last_pass": None}
    t.check_started()
    assert t.facts()["checking"]
    t.check_ended()
    t.pass_begin()
    for _ in range(6):
        clk.t += 10
        t.photo_done()
    f = t.facts()
    assert f["in_pass"] and f["pass_done"] == 6 and f["rate"] == 7.2      # 6 photos over 50 s
    t.pass_end("2026-10-01T12:01:00")
    f = t.facts()
    assert not f["in_pass"] and f["rate"] is None
    assert f["last_pass"] == {"photos": 6, "seconds": 60, "finished_at": "2026-10-01T12:01:00"}
    t.pass_begin()
    t.pass_end("later")                                    # an empty pass doesn't replace the last real one
    assert t.facts()["last_pass"]["photos"] == 6


def facts(**kw):
    return {"checking": False, "in_pass": False, "pass_done": 0, "rate": None, "last_pass": None, **kw}


def snap(f=None, queue=None, **kw):
    args = dict(now_local=NOW, last_poll="2026-10-01T11:57:00", poll_minutes=5, detector_installed=True,
                paused_reason=None, poll_error=None, copy=None)
    args.update(kw)
    return progress.snapshot(f or facts(), queue or {"done": 10}, **args)


def test_snapshot_phases():
    idle = snap()
    assert idle["phase"] == "idle" and idle["last_check_ago_s"] == 180 and idle["next_check_in_s"] == 120
    assert idle["counts"] == {"done": 10, "waiting": 0, "failed": 0, "duplicates": 0} and idle["pass"] is None
    assert snap(facts(checking=True))["phase"] == "looking"
    assert snap(facts(checking=True))["next_check_in_s"] is None
    assert snap(poll_error="connection refused")["phase"] == "error"
    assert snap(queue={"queued": 4})["phase"] == "starting"
    busy = snap(facts(in_pass=True, pass_done=5600, rate=100.0), {"queued": 13240, "done": 5600, "error": 2})
    assert busy["phase"] == "spotting" and busy["pass"] == {"done": 5600, "total": 18840, "percent": 29}
    assert busy["rate_per_min"] == 100.0 and busy["eta_seconds"] == 7944 and busy["counts"]["failed"] == 2
    assert snap(facts(in_pass=True, pass_done=3), {"queued": 9})["eta_seconds"] is None   # no rate yet
    assert snap(queue={"queued": 9}, detector_installed=False)["phase"] == "waiting_models"
    cp = snap(facts(in_pass=True, pass_done=1, rate=5.0), {"queued": 9},
              copy={"files_done": 1200, "files_skipped": 34, "files_total": 18840, "eta_s": 600, "source": "sd",
                    "state": "copying"})
    assert cp["phase"] == "copying" and cp["copy"]["done"] == 1234 and cp["copy"]["percent"] == 6
    p = snap(facts(in_pass=True), {"queued": 9}, paused_reason="waiting for its warning", copy={"files_done": 1})
    assert p["phase"] == "paused" and p["paused_reason"] == "waiting for its warning"
    never = snap(last_poll=None)
    assert never["last_check_ago_s"] is None and never["next_check_in_s"] is None
    assert snap(last_poll="2026-10-01T11:40:00")["next_check_in_s"] == 0   # overdue: never negative


# ------------------------------------------------------------------ API
@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def test_status_has_activity_through_a_real_pass(client, service, source):
    st = client.get("/api/v1/status", headers=ADMIN).json()
    assert st["activity"]["phase"] == "idle" and st["activity"]["last_check"] is None
    assert set(st["queue"]) == {"pending", "done", "errors", "duplicates"}           # the app's fields stay
    for m in range(4):
        source.add(f"north/IMG_{m}.JPG", datetime(2026, 10, 1, 6, m))
    service.poll_once()
    a = client.get("/api/v1/status", headers=ADMIN).json()["activity"]
    assert a["phase"] == "starting" and a["counts"]["waiting"] == 4 and a["last_check_ago_s"] is not None
    assert a["next_check_in_s"] is not None and a["next_check_in_s"] <= service.settings.poll_minutes * 60
    seen = []
    real = service.activity.photo_done

    def done():
        real()
        seen.append(client.get("/api/v1/status", headers=ADMIN).json()["activity"])
    service.activity.photo_done = done
    assert service.work_once() == 4
    assert [s["phase"] for s in seen] == ["spotting"] * 3 + ["idle"]
    assert [s["pass"]["done"] for s in seen] == [1, 2, 3, 4] and {s["pass"]["total"] for s in seen} == {4}
    a = client.get("/api/v1/status", headers=ADMIN).json()["activity"]
    assert a["phase"] == "idle" and a["pass"] is None and a["counts"]["done"] == 4
    assert a["last_pass"]["photos"] == 4


def test_status_activity_when_paused_failing_or_without_models(client, service, source):
    service.source = PausedSource(source)
    a = client.get("/api/v1/status", headers=ADMIN).json()["activity"]
    assert a["phase"] == "paused" and a["paused_reason"].startswith("this photo source is a public share link")
    service.source = source

    def broken():
        raise OSError("connection refused")
    source.list = broken
    service.poll_once()
    a = client.get("/api/v1/status", headers=ADMIN).json()["activity"]
    assert a["phase"] == "error" and a["error"] == "connection refused"
    del source.list
    source.add("north/IMG_1.JPG", datetime(2026, 10, 1, 6, 0))
    service.poll_once()
    service.detector = None
    a = client.get("/api/v1/status", headers=ADMIN).json()["activity"]
    assert a["phase"] == "waiting_models" and a["counts"]["waiting"] == 1 and a["error"] is None


def test_share_keys_never_see_activity(client, service):
    """/api/v1/status is admin only: a share key with every scope gets 403, and none of the routes a share key may
    reach carries the new fields."""
    key = make_key(client, scopes=("forecast", "activity"))
    r = client.get("/api/v1/status", headers=hdr(key))
    assert r.status_code == 403 and "activity" not in r.text
    assert client.get("/api/v1/status").status_code == 401
    assert client.get("/api/v1/status", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert ("GET", "/api/v1/status") not in SHARE_ROUTES
    for _, path in SHARE_ROUTES:
        body = client.get(path, headers=hdr(key)).text
        for field in ("pass_done", "rate_per_min", "eta_seconds", "last_check_ago_s", "next_check_in_s",
                      "paused_reason"):
            assert field not in body, (path, field)


# ------------------------------------------------------------------ the card's words
ACT = {"phase": "idle", "paused_reason": None, "error": None, "pass": None, "copy": None, "rate_per_min": None,
       "eta_seconds": None, "counts": {"done": 120, "waiting": 0, "failed": 1, "duplicates": 0},
       "last_check": NOW, "last_check_ago_s": 180, "next_check_in_s": 120, "checking": False, "last_pass": None}
STATES = {
    "idle": {},
    "looking": {"phase": "looking", "checking": True, "next_check_in_s": None},
    "spotting": {"phase": "spotting", "pass": {"done": 5600, "total": 18840, "percent": 29}, "rate_per_min": 101.6,
                 "eta_seconds": 7800, "counts": {"done": 5600, "waiting": 13240, "failed": 0, "duplicates": 0}},
    "measuring": {"phase": "spotting", "pass": {"done": 2, "total": 50, "percent": 4},
                  "counts": {"done": 2, "waiting": 48, "failed": 0, "duplicates": 0}},
    "copying": {"phase": "copying", "copy": {"done": 1234, "total": 18840, "percent": 6, "eta_seconds": None}},
    "paused": {"phase": "paused", "paused_reason": "the share link’s warning needs accepting again."},
    "error": {"phase": "error", "error": "dial tcp: connection refused"},
    "waiting_models": {"phase": "waiting_models", "counts": {"done": 0, "waiting": 18796, "failed": 0, "duplicates": 0}},
}


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_card_and_banner_words_for_every_state():
    from chforecast.web import WEB_DIR
    states = {k: {**ACT, **v} for k, v in STATES.items()}
    js = ("globalThis.window = globalThis; require(%s); const A = window.chfActivity, S = %s;"
          "console.log(JSON.stringify(Object.fromEntries(Object.entries(S).map(([k, a]) => [k, "
          "{html: A.html(a, 'the photo drive'), banner: A.banner(a)}]))))"
          % (json.dumps(str(WEB_DIR / "activity.js")), json.dumps(states)))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    h = {k: v["html"] for k, v in out.items()}
    assert "Up to date: checked 3 min ago, next check in 2 min." in h["idle"] and "120 done · 0 waiting · 1 failed" in h["idle"]
    assert "<dt>Last check</dt>" not in h["idle"] and "<dt>Last check</dt>" in h["spotting"]   # said once
    assert "Looking for new photos on the photo drive…" in h["looking"] and "checking now…" in h["looking"]
    assert "Spotting animals: 5,600 of 18,840 (about 2 h 10 min left)" in h["spotting"]
    assert 'role="progressbar"' in h["spotting"] and 'aria-valuenow="29"' in h["spotting"]
    assert "102 photos a minute" in h["spotting"]
    assert "working out time left…" in h["measuring"] and "measuring…" in h["measuring"]
    assert "Copying photos: 1,234 of 18,840" in h["copying"] and 'aria-valuenow="6"' in h["copying"]
    assert "Paused: the share link’s warning needs accepting again." in h["paused"] and "Next check" not in h["paused"]
    assert "Couldn’t check the photo drive" in h["error"] and "couldn’t reach the photo storage" in h["error"]
    assert "Details: dial tcp: connection refused" in h["error"]
    assert "18,796 photos wait until the models are downloaded" in h["waiting_models"]
    assert 'data-jump="mdcard">Go to Download models</button>' in h["waiting_models"]
    assert all("<script" not in v for v in h.values())
    b = {k: v["banner"] for k, v in out.items()}
    assert b["idle"] is None
    assert b["spotting"] == {"text": "13,240 photos waiting · about 2 h 10 min left (≈102/min). The page updates as they finish.",
                             "pct": 29}
    assert b["measuring"]["text"].startswith("48 photos waiting · working out time left…")


def test_card_is_wired_into_the_page(client):
    page = client.get("/").text
    assert page.index("static/activity.js") < page.index("static/app.js")
    app = client.get("/static/app.js").text
    assert '<div id="srclive" class="srclive"></div><div id="srccard">' in app
    assert '<div id="synclive" class="srclive"></div><div id="synccard">' in app
    assert "IntersectionObserver" in app and "document.hidden" in app and "setTimeout(tickLive, 5000)" in app
    assert "window.chfActivity.banner(ST.activity)" in app


# ------------------------------------------------------------------ every background job, stacked
def test_jobs_each_have_their_own_progress_and_eta():
    clk = Clock()
    jobs = progress.Jobs(clock=clk)
    check = jobs.begin("linkcheck", "Checking photo links", None, note="listing the photo source", cancel="x/cancel")
    merge = jobs.begin("merge", "Bringing in results", 1000)
    [c, m] = jobs.list()
    assert c["total"] is None and c["eta_seconds"] is None and c["note"] == "listing the photo source"
    assert c["cancel"] == "x/cancel" and m["cancel"] is None
    assert m["done"] == 0 and m["eta_seconds"] is None and m["percent"] == 0       # no rate yet
    check.update(0, 18840, note="")
    for i in range(1, 7):                    # the check goes 10x faster than the merge
        clk.t += 10
        check.update(i * 1500)
        merge.update(i * 50)
    [c, m] = jobs.list()
    assert c["done"] == 9000 and c["percent"] == 47 and c["rate_per_min"] == 9000.0
    assert c["eta_seconds"] == round((18840 - 9000) / 9000 * 60)
    assert m["rate_per_min"] == 300.0 and m["eta_seconds"] == round(700 / 300 * 60)
    merge.update(1000)
    assert jobs.list()[1]["eta_seconds"] == 0
    check.end()
    assert [j["kind"] for j in jobs.list()] == ["merge"]
    merge.end()
    merge.end()                              # twice is harmless
    assert jobs.list() == []


def test_snapshot_lists_spotting_copies_and_reported_jobs_together():
    facts = {"checking": False, "in_pass": True, "pass_done": 1240, "rate": 95.0, "last_pass": None}
    copies = [{"source": "sd", "state": "copying", "files_done": 10, "files_skipped": 2, "files_total": None,
               "eta_s": None},
              {"source": "sftp", "state": "verifying", "files_done": 5, "files_skipped": 0, "files_total": 8,
               "eta_s": 30},
              {"source": "sd", "state": "done", "files_done": 1, "files_skipped": 0, "files_total": 1, "eta_s": 0}]
    other = progress.Jobs().begin("merge", "Bringing in results", 10)
    a = progress.snapshot(facts, {"queued": 17600, "done": 1240}, now_local=NOW, last_poll=NOW, poll_minutes=5,
                          detector_installed=True, paused_reason=None, poll_error=None, copies=copies,
                          jobs=[other.to_api(0)])
    kinds = [(j["kind"], j["label"]) for j in a["jobs"]]
    assert kinds == [("spotting", "Spotting animals"), ("copying", "Copying from SD card"),
                     ("copying", "Copying from the SFTP inbox"), ("merge", "Bringing in results")]
    sp = a["jobs"][0]
    assert (sp["done"], sp["total"], sp["rate_per_min"]) == (1240, 18840, 95.0)
    assert sp["eta_seconds"] == round(17600 / 95 * 60)
    assert a["jobs"][2]["note"] == "checking the copies" and a["jobs"][2]["eta_seconds"] == 30
    # nothing running: an empty list
    idle = progress.snapshot({**facts, "in_pass": False, "pass_done": 0}, {}, now_local=NOW, last_poll=NOW,
                             poll_minutes=5, detector_installed=True, paused_reason=None, poll_error=None)
    assert idle["jobs"] == []


def test_status_shows_concurrent_jobs(client, service):
    a = service.jobs.begin("merge", "Bringing in results", 100)
    b = service.jobs.begin("thumbnails", "Rebuilding thumbnails", 1500, cancel="web/api/admin/photos/check/cancel")
    jobs = client.get("/api/v1/status", headers=ADMIN).json()["activity"]["jobs"]
    assert [j["label"] for j in jobs] == ["Bringing in results", "Rebuilding thumbnails"]
    a.end()
    b.end()
    assert client.get("/api/v1/status", headers=ADMIN).json()["activity"]["jobs"] == []


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_job_lines_words():
    from chforecast.web import WEB_DIR
    jobs = [{"kind": "spotting", "label": "Spotting animals", "note": "", "done": 1240, "total": 18840,
             "percent": 6, "rate_per_min": 95, "eta_seconds": 7200, "cancel": None},
            {"kind": "thumbnails", "label": "Rebuilding thumbnails", "note": "", "done": 312, "total": 1500,
             "percent": 20, "rate_per_min": None, "eta_seconds": 360, "cancel": "web/api/admin/photos/check/cancel"},
            {"kind": "linkcheck", "label": "Checking photo links", "note": "", "done": 9000, "total": 18840,
             "percent": 47, "rate_per_min": None, "eta_seconds": 240, "cancel": "c"},
            {"kind": "copying", "label": "Copying from SD card", "note": "", "done": 3, "total": None,
             "percent": None, "rate_per_min": None, "eta_seconds": None, "cancel": None},
            {"kind": "merge", "label": "Bringing in results", "note": "comparing the photos", "done": 0, "total": None,
             "percent": None, "rate_per_min": None, "eta_seconds": None, "cancel": None},
            {"kind": "merge", "label": "Bringing in results", "note": "", "done": 10, "total": 100,
             "percent": 10, "rate_per_min": None, "eta_seconds": None, "cancel": None}]
    act = {**ACT, **STATES["spotting"], "jobs": jobs}
    js = ("globalThis.window = globalThis; require(%s); const A = window.chfActivity, a = %s;"
          "console.log(JSON.stringify({lines: A.jobLines(a), html: A.html(a, 'x')}))"
          % (json.dumps(str(WEB_DIR / "activity.js")), json.dumps(act)))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert [x["text"] for x in out["lines"]] == [
        "Spotting animals: 1,240 of 18,840 · about 2 h left (≈95/min)",
        "Rebuilding thumbnails: 312 of 1,500 · about 6 min left",
        "Checking photo links: 9,000 of 18,840 · about 4 min left",
        "Copying from SD card…",
        "Bringing in results: comparing the photos…",
        "Bringing in results: 10 of 100 · working out time left…"]
    assert [x["pct"] for x in out["lines"]] == [6, 20, 47, None, None, 10]
    h = out["html"]
    # the headline shows spotting; the other five follow, each with its own bar, Cancel where it can be canceled
    assert h.count('class="job"') == 5 and "Spotting animals: 1,240" not in h.split('class="job"', 1)[1]
    assert h.count('data-jobcancel="web/api/admin/photos/check/cancel"') == 1 and h.count("data-jobcancel=") == 2
    assert h.count('role="progressbar"') == 6


def test_banner_stacks_the_jobs(client):
    app = client.get("/static/app.js").text
    assert "window.chfActivity.jobLines(ST.activity)" in app and 'b.push(["jobs", null, null, jobs])' in app
    assert 'lines.map(l => \'<div class="jobline">\'' in app


def test_imports_copying_show_as_jobs(client, service):
    from chforecast.imports import Import
    with service.hub._lock:
        service.hub._live["a"] = Import(id="a", source="sd", state="copying", files_total=200, files_done=50)
        service.hub._live["b"] = Import(id="b", source="sftp", state="copying")
        service.hub._live["c"] = Import(id="c", source="sd", state="done")
    jobs = client.get("/api/v1/status", headers=ADMIN).json()["activity"]["jobs"]
    assert sorted((j["label"], j["done"], j["total"]) for j in jobs) == [
        ("Copying from SD card", 50, 200), ("Copying from the SFTP inbox", 0, None)]
    with service.hub._lock:
        service.hub._live.clear()


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_short_time_left_never_says_about_under_a_minute():
    """Under a minute left read "about under a minute left" in the banner and the Photo source card, and the model
    download said "about less than a minute left"."""
    from chforecast.web import WEB_DIR
    job = {"kind": "spotting", "label": "Spotting animals", "note": "", "done": 100, "total": 303, "percent": 33,
           "rate_per_min": 262, "eta_seconds": 40, "cancel": None}
    act = {**ACT, **STATES["spotting"], "eta_seconds": 40, "rate_per_min": 262, "jobs": [job]}
    js = ("globalThis.window = globalThis; require(%s); const A = window.chfActivity, a = %s;"
          "console.log(JSON.stringify({line: A.jobLines(a)[0].text, html: A.html(a, 'x')}))"
          % (json.dumps(str(WEB_DIR / "activity.js")), json.dumps(act)))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["line"] == "Spotting animals: 100 of 303 · under a minute left (≈262/min)"
    assert "<dd>under a minute (rough)</dd>" in out["html"] and "about under" not in out["html"]
    models = (WEB_DIR / "models.js").read_text()
    assert '(s < 60 ? "" : "about ") + ago(s) + " left"' in models and '"about " + ago(' not in models


def test_the_last_check_follows_a_changed_time_zone(service, monkeypatch):
    """Setup changes the time zone minutes after the first check: it read "2 h ago"."""
    from datetime import datetime, timezone
    from chforecast import clock, db
    assert service.last_poll is None
    now = datetime(2026, 10, 1, 18, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(clock, "now", lambda zone=None: now.astimezone(zone))
    service.poll_once()
    assert service.last_poll == "2026-10-01T12:00:00"      # Denver
    service.settings.tz = "America/New_York"
    assert service.last_poll == "2026-10-01T14:00:00" == db.now_local(service.settings.zone)
