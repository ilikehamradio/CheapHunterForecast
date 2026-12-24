"""Check for new versions (updates.py): off by default and silent when off, once a day when on, polite to GitHub's
API (ETag, 403/429 backoff, short timeout), shown to the admin only. Every HTTP answer here is a fake: no test
reaches GitHub (tests/conftest.py blocks the network as well)."""
import io
import json
import threading
import time
import urllib.error
from email.message import Message

import pytest
from fastapi.testclient import TestClient

from chforecast import __version__, updates
from chforecast.api import create_app
from chforecast.config import Settings

ADMIN = {"Authorization": "Bearer test-token"}


# ---------------------------------------------------------------- a fake GitHub
class Resp(io.BytesIO):
    def __init__(self, body, headers=None, status=200):
        super().__init__(json.dumps(body).encode())
        self.status = status
        self.headers = Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v


def http_error(code, headers=None):
    h = Message()
    for k, v in (headers or {}).items():
        h[k] = v
    return urllib.error.HTTPError(updates.URL, code, "x", h, io.BytesIO(b"{}"))


class FakeGitHub:
    """An opener that answers like api.github.com/.../releases/latest, and records every request."""

    def __init__(self, tag="v9.9.9", etag='"abc"'):
        self.tag, self.etag = tag, etag
        self.requests = []
        self.answers = []          # queued: a dict (200 body), an int (HTTP error), an exception

    def open(self, req, timeout=None):
        self.requests.append((req, timeout))
        if self.answers:
            a = self.answers.pop(0)
            if isinstance(a, int):
                raise http_error(a)
            if isinstance(a, BaseException):
                raise a
            return Resp(a, {"ETag": self.etag})
        if self.etag and req.get_header("If-none-match") == self.etag:
            raise http_error(304)
        return Resp({"tag_name": self.tag, "draft": False, "prerelease": False,
                     "html_url": f"https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/{self.tag}"},
                    {"ETag": self.etag})


class NoNetwork:
    def open(self, req, timeout=None):
        raise AssertionError("contacted the network while the update check is off: " + req.full_url)


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def svc(service):
    yield service
    service.updates.stop(1)


def checker(service, opener, clock=None):
    """The service's own checker (its database), with a fake GitHub and clock."""
    u = service.updates
    u.opener = opener
    if clock is not None:
        u.clock = clock
    return u


# ---------------------------------------------------------------- comparing versions
@pytest.mark.parametrize("latest,current,expected", [
    ("0.1.30", "0.1.29", True),
    ("v0.1.30", "0.1.29", True),
    ("0.2.0", "0.1.29", True),
    ("1.0.0", "0.9.99", True),
    ("0.1.10", "0.1.9", True),          # numbers, not text: 10 > 9
    ("0.1.29", "0.1.29", False),
    ("0.1.28", "0.1.29", False),
    ("0.1.9", "0.1.10", False),
    ("0.2.0-rc.1", "0.1.29", False),    # a pre-release is never offered
    ("0.2.0", "0.2.0-rc.1", True),      # the release after its own pre-release
    ("models-v1", "0.1.29", False),     # not a version
    ("", "0.1.29", False),
    (None, "0.1.29", False),
    ("0.1.30", "dev", False),
])
def test_version_compare(latest, current, expected):
    assert updates.newer(latest, current) is expected


def test_parse():
    assert updates.parse("v1.2.3") == (1, 2, 3, None)
    assert updates.parse("1.3.0-rc.1") == (1, 3, 0, "rc.1")
    assert updates.parse("1.2") is None and updates.parse("v1.2.3.4") is None


# ---------------------------------------------------------------- off by default, and off means no request
def test_off_by_default():
    assert Settings().update_check is False
    assert Settings.from_env().update_check is False


def test_env_turns_it_on(monkeypatch):
    monkeypatch.setenv("UPDATE_CHECK", "true")
    assert Settings.from_env().update_check is True


def test_off_means_no_request_ever(svc):
    u = checker(svc, NoNetwork())
    assert svc.settings.update_check is False
    st = u.check()
    assert st == {"update_check": False, "update_available": False, "latest_version": None, "checked_at": None,
                  "release_url": None}


def test_off_loop_never_asks(svc):
    """The real loop, started with no delay: while the setting is off it waits on its event and asks nothing."""
    u = checker(svc, NoNetwork())
    u.first_delay = 0
    u.start()
    time.sleep(0.3)
    u.kick()                   # a settings change that leaves it off
    time.sleep(0.3)
    assert u._thread.is_alive()
    u.stop(2)
    assert not u._thread.is_alive()


def test_turned_off_hides_what_was_seen(svc):
    gh = FakeGitHub()
    u = checker(svc, gh)
    svc.update_settings({"update_check": True})
    assert u.check()["update_available"] is True
    svc.update_settings({"update_check": False})
    assert u.status() == {"update_check": False, "update_available": False, "latest_version": None,
                          "checked_at": None, "release_url": None}


# ---------------------------------------------------------------- one check
def test_check_sends_only_the_request_and_a_user_agent(svc):
    gh = FakeGitHub()
    u = checker(svc, gh)
    svc.update_settings({"update_check": True})
    st = u.check()
    (req, timeout), = gh.requests
    assert req.full_url == "https://api.github.com/repos/ilikehamradio/CheapHunterForecast/releases/latest"
    assert req.get_method() == "GET" and req.data is None
    assert timeout == updates.TIMEOUT <= 15
    headers = {k.lower(): v for k, v in req.header_items()}
    assert headers["user-agent"] == f"CheapHunterForecast/{__version__} (update check; " \
                                    "+https://github.com/ilikehamradio/CheapHunterForecast)"
    assert set(headers) == {"user-agent", "accept", "x-github-api-version"}     # no token, cookie or id
    assert st["update_available"] is True and st["latest_version"] == "9.9.9" and st["checked_at"]
    assert st["release_url"] == "https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/v9.9.9"


def test_same_version_is_no_update(svc):
    u = checker(svc, FakeGitHub(tag="v" + __version__))
    svc.update_settings({"update_check": True})
    st = u.check()
    assert st["update_available"] is False and st["latest_version"] == __version__


def test_etag_is_sent_back_and_304_keeps_the_answer(svc):
    gh = FakeGitHub()
    u = checker(svc, gh)
    svc.update_settings({"update_check": True})
    u.check()
    st = u.check()
    assert gh.requests[0][0].get_header("If-none-match") is None
    assert gh.requests[1][0].get_header("If-none-match") == '"abc"'
    assert st["latest_version"] == "9.9.9" and st["update_available"] is True
    assert u.state()["ok"] is True


@pytest.mark.parametrize("body", [
    {"tag_name": "v9.9.9", "draft": True},
    {"tag_name": "v9.9.9", "prerelease": True},
    {"tag_name": "v10.0.0-rc.1"},
    {"tag_name": "models-v1"},
    ["not", "a", "release"],
])
def test_drafts_prereleases_and_other_tags_are_ignored(svc, body):
    gh = FakeGitHub()
    gh.answers = [body]
    u = checker(svc, gh)
    svc.update_settings({"update_check": True})
    st = u.check()
    assert st["update_available"] is False and st["latest_version"] is None
    assert u.state()["ok"] is False


def test_a_strange_release_link_is_replaced_with_the_projects_own(svc):
    gh = FakeGitHub()
    gh.answers = [{"tag_name": "v9.9.9", "html_url": "https://example.com/phish"}]
    u = checker(svc, gh)
    svc.update_settings({"update_check": True})
    assert u.check()["release_url"] == "https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/v9.9.9"


@pytest.mark.parametrize("code", [403, 429])
def test_rate_limited_backs_off_longer_each_time(svc, code):
    clock = Clock()
    gh = FakeGitHub()
    gh.answers = [code, code]
    u = checker(svc, gh, clock)
    svc.update_settings({"update_check": True})
    u.check()
    first = u.due()
    assert first >= updates.RETRY
    clock.t += first
    u.check()
    assert u.due() >= 2 * updates.RETRY
    assert u.status()["update_available"] is False


def test_rate_limit_honors_retry_after_and_reset(svc):
    clock = Clock()

    class Limited(FakeGitHub):
        def open(self, req, timeout=None):
            self.requests.append(req)
            raise http_error(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(clock.t) + 5 * 3600)})
    u = checker(svc, Limited(), clock)
    svc.update_settings({"update_check": True})
    u.check()
    assert 5 * 3600 - 1 <= u.due() <= 5 * 3600 + 1

    class After(FakeGitHub):
        def open(self, req, timeout=None):
            raise http_error(429, {"Retry-After": str(3 * 3600)})
    u.opener = After()
    u.check()
    assert u.due() >= 3 * 3600


def test_failures_are_silent(svc, caplog):
    clock = Clock()
    gh = FakeGitHub()
    gh.answers = [TimeoutError("timed out"), urllib.error.URLError("no route"), 500]
    u = checker(svc, gh, clock)
    svc.update_settings({"update_check": True})
    with caplog.at_level("DEBUG", logger="chforecast.updates"):
        for _ in range(3):
            st = u.check()
            clock.t += u.due()
    assert st["update_available"] is False
    assert all(r.levelname == "DEBUG" for r in caplog.records if r.name == "chforecast.updates")
    assert u.state()["fails"] == 3


def test_good_answer_after_failures_clears_the_backoff(svc):
    clock = Clock()
    gh = FakeGitHub()
    gh.answers = [500]
    u = checker(svc, gh, clock)
    svc.update_settings({"update_check": True})
    u.check()
    clock.t += u.due()
    assert u.check()["update_available"] is True
    assert u.state()["fails"] == 0 and u.state()["backoff_until"] is None


# ---------------------------------------------------------------- scheduling
def test_once_a_day_after_a_good_answer(svc):
    clock = Clock()
    u = checker(svc, FakeGitHub(), clock)
    svc.update_settings({"update_check": True})
    u.check()
    assert u.due() == updates.EVERY
    clock.t += updates.EVERY - 10
    assert u.due() == 10
    # a restart: checks again soon (after an hour at least), not a day later and not straight away
    clock.t = 1_000_000.0 + 120
    assert u.due(starting=True) == updates.MIN_GAP - 120


def test_the_loop_checks_soon_after_start_then_waits(svc):
    gh = FakeGitHub()
    u = checker(svc, gh)
    u.first_delay = 0.2
    svc.update_settings({"update_check": True})
    u.start()
    deadline = time.monotonic() + 5
    while not gh.requests and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.3)
    assert len(gh.requests) == 1           # one check, then a day's wait
    u.stop(2)


def test_turning_it_on_checks_shortly_and_off_stops(svc):
    gh = FakeGitHub()
    u = checker(svc, gh)
    u.first_delay = 0.2
    u.start()
    time.sleep(0.3)
    assert gh.requests == []               # off: nothing
    svc.update_settings({"update_check": True})      # kicks the loop
    deadline = time.monotonic() + 5
    while not gh.requests and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(gh.requests) == 1
    u.stop(2)


def test_service_stop_ends_the_loop(svc):
    svc.updates.opener = NoNetwork()
    svc.updates.start()
    svc.updates.stop(2)
    assert not svc.updates._thread.is_alive()


# ---------------------------------------------------------------- the API: admin only, the fields, no secrets
@pytest.fixture
def client(svc):
    with TestClient(create_app(svc)) as c:
        yield c


def _share_key(client):
    r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast"]})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_status_has_the_fields(client, svc):
    st = client.get("/api/v1/status", headers=ADMIN).json()
    assert st["update_check"] is False and st["update_available"] is False
    assert st["latest_version"] is None and st["checked_at"] is None
    svc.updates.opener = FakeGitHub()
    svc.update_settings({"update_check": True})
    svc.updates.check()
    st = client.get("/api/v1/status", headers=ADMIN).json()
    assert st["update_available"] is True and st["latest_version"] == "9.9.9" and st["checked_at"]
    assert st["release_url"].startswith("https://github.com/ilikehamradio/CheapHunterForecast/releases/")
    blob = json.dumps({k: st[k] for k in ("update_check", "update_available", "latest_version", "checked_at",
                                          "release_url")})
    assert "test-token" not in blob and "etag" not in blob.lower() and "abc" not in blob


def test_app_switch_reads_and_writes_the_same_setting(client, svc):
    svc.updates.opener = NoNetwork()
    assert client.get("/api/v1/admin/update-check", headers=ADMIN).json()["update_check"] is False
    r = client.put("/api/v1/admin/update-check", headers=ADMIN, json={"enabled": True})
    assert r.status_code == 200 and r.json()["update_check"] is True
    assert svc.settings.update_check is True
    web = client.get("/web/api/admin/settings", headers=ADMIN).json()
    assert web["values"]["update_check"] is True and "update_check" in web["overridden"]
    assert web["env_names"]["update_check"] == "UPDATE_CHECK"
    r = client.put("/api/v1/admin/update-check", headers=ADMIN, json={"enabled": False})
    assert r.json()["update_check"] is False and svc.settings.update_check is False
    assert client.put("/api/v1/admin/update-check", headers=ADMIN, json={"enabled": "maybe"}).status_code == 422


def test_web_settings_save_it(client, svc):
    svc.updates.opener = NoNetwork()
    r = client.put("/web/api/admin/settings", headers=ADMIN, json={"update_check": True})
    assert r.status_code == 200 and r.json()["values"]["update_check"] is True
    assert client.delete("/web/api/admin/settings/update_check", headers=ADMIN).json()["values"]["update_check"] is False


def test_share_keys_never_see_or_change_it(client):
    key = _share_key(client)
    assert client.get("/api/v1/status", headers=key).status_code == 403
    assert client.get("/api/v1/admin/update-check", headers=key).status_code == 403
    assert client.put("/api/v1/admin/update-check", headers=key, json={"enabled": True}).status_code == 403
    assert client.put("/web/api/admin/settings", headers=key, json={"update_check": True}).status_code == 403
    assert client.get("/api/v1/admin/update-check").status_code == 401


def test_saved_setting_survives_a_restart(svc, settings, source):
    from chforecast.service import Service
    from tests.conftest import FakeClassifier, FakeDetector
    svc.update_settings({"update_check": True})
    again = Service(Settings(data_dir=settings.data_dir, source=settings.source, tz=settings.tz,
                             weather_enabled=False, api_token="test-token"),
                    detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    assert again.settings.update_check is True


def test_only_one_check_at_a_time(svc):
    """The loop and a settings change never ask twice at once."""
    gate = threading.Event()

    class Slow(FakeGitHub):
        def open(self, req, timeout=None):
            self.requests.append(req)
            gate.wait(2)
            return super().open(req, timeout)
    gh = Slow()
    u = checker(svc, gh)
    svc.update_settings({"update_check": True})
    t = threading.Thread(target=u.check)
    t.start()
    time.sleep(0.1)
    assert not u._lock.acquire(blocking=False)
    gate.set()
    t.join(3)
