"""Junk, empty and missing input to every API route (bad-data sweep). Every route gets every kind of nonsense in its
address, its query and each field of its body: never a 500, and afterward the server still polls, works, builds a
forecast and answers its pages, so nothing the junk saved can break it later. Routes that start a download, a cloud
sign-in or a sync are left out (their own tests cover them); nothing leaves this machine."""
import json
import math
import re
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import connect, forecast
from chforecast.api import create_app
from tests.conftest import api_routes

A = {"X-API-Token": "test-token"}
SKIP = re.compile(r"oauth/start|models/download|models/check|photos/sync|photos/check$|sources/test|/events$|"
                  r"/openapi|/restore$|/merge/check$|/backup$")
# every JSON kind, empty, too big, wrong format, odd characters
JUNK = [None, "", " ", "abc", -1, 0, 1e308, -1e308, 1e-9, True, False, [], {}, "x" * 5000, "2026-02-30",
        "2026-13-01T25:61", "../../etc/passwd", "\u0000", "\U0001f98c", [None], {"a": None}, 2 ** 63, -(2 ** 63) - 1,
        [1, "a", None], "NaN", "-Infinity"]
PATH_JUNK = ["0", "-1", "abc", "99999999999999999999", "%2e%2e", "\U0001f98c", "%20", "1.5", "null"]
QUERY_JUNK = ["", "abc", "-1", "0", "2026-02-30", "2026-13-45", "99999999999", "99999999999999999999", "nan",
              "inf", "\U0001f98c", "true", "[]"]


def _schema(spec, op):
    rb = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema", {})
    if "$ref" in rb:
        rb = spec["components"]["schemas"][rb["$ref"].split("/")[-1]]
    return rb.get("properties", {})


def _cases(spec, m, p):
    op = spec["paths"].get(p, {}).get(m.lower(), {})
    props = _schema(spec, op)
    bodies = [None, {}, [], "junk", 5, {"unknown_field": 1}]
    bodies += [{k: j} for k in props for j in JUNK]
    bodies += [{k: None for k in props}, {k: "" for k in props}, {k: [] for k in props}]
    queries = [{q["name"]: j} for q in op.get("parameters", []) if q["in"] == "query" for j in QUERY_JUNK]
    return bodies, queries


def _send(c, m, path, body=None, params=None, headers=A, raw=None):
    kw = {"headers": dict(headers)}
    if raw is not None:
        kw["content"] = raw
        kw["headers"]["Content-Type"] = "application/json"
    elif body is not None:
        kw["content"] = json.dumps(body)
        kw["headers"]["Content-Type"] = "application/json"
    if params:
        kw["params"] = params
    return c.request(m, path, **kw)


def _plain(r):
    """An error answer says something a person can read: a detail that's text, not empty."""
    if r.status_code < 400 or not r.headers.get("content-type", "").startswith("application/json"):
        return True
    d = r.json().get("detail") if isinstance(r.json(), dict) else None
    return d is None or (isinstance(d, str) and d.strip()) or isinstance(d, (dict, list))


@pytest.fixture
def seeded(service, source, monkeypatch):
    monkeypatch.setattr(connect.shutil, "which", lambda n, *a, **k: None)    # no rclone: nothing to reach
    start = datetime(2026, 11, 1)
    for d in range(6):
        source.add(f"feeder/{d}.jpg", start + timedelta(days=d, hours=6))
        source.add(f"ridge/{d}.jpg", start + timedelta(days=d, hours=17))
    service.poll_once()
    service.work_once()
    app = create_app(service)
    return app, TestClient(app, raise_server_exceptions=False)


def _still_works(service, c):
    """After the junk: the saved state still runs the server (poll, work, forecast) and its main pages answer."""
    service.poll_once()
    service.work_once()
    with service.writer() as con:
        fc = forecast.rebuild(con, service.settings)
    json.dumps(fc, allow_nan=False)            # no NaN or infinity in what's shown
    for path in ("/api/v1/status", "/api/v1/forecast", "/web/api/admin/settings", "/api/v1/cameras",
                 "/api/v1/properties", "/web/api/config", "/web/api/season"):
        r = c.get(path, headers=A)
        assert r.status_code < 500, (path, r.text[:300])


def test_every_route_survives_junk(service, seeded):
    app, c = seeded
    spec = app.openapi()
    bad, vague, n = [], [], 0
    for m, p in api_routes(app):
        if SKIP.search(p):
            continue
        bodies, queries = _cases(spec, m, p)
        paths = [p] if "{" not in p else [re.sub(r"\{[^}]+\}", j, p) for j in PATH_JUNK] + \
            [re.sub(r"\{[^}]+\}", "feeder", p)]
        for pp in paths:
            for b in bodies:
                r = _send(c, m, pp, body=b)
                n += 1
                if r.status_code >= 500:
                    bad.append((m, pp, str(b)[:60], r.status_code))
                elif not _plain(r):
                    vague.append((m, pp, str(b)[:60], r.text[:80]))
            for raw in (b"{", b"NaN", b'{"a": NaN}', b"\xff\xfe", b"[" * 200 + b"]" * 200):
                r = _send(c, m, pp, raw=raw)
                n += 1
                if r.status_code >= 500:
                    bad.append((m, pp, raw[:20], r.status_code))
            for q in queries:
                r = _send(c, m, pp, params=q)
                n += 1
                if r.status_code >= 500:
                    bad.append((m, pp, q, r.status_code))
    assert n > 5000
    assert not bad, bad[:20]
    assert not vague, vague[:20]
    _still_works(service, c)


@pytest.mark.parametrize("hdr", [{}, {"X-API-Token": ""}, {"X-API-Token": "\U0001f98c"},
                                 {"Authorization": "Bearer"}, {"Authorization": "Bearer \u00e9\u00e9"},
                                 {"Authorization": "Basic !!!"}, {"X-API-Token": "x" * 10000},
                                 {"Cookie": "chf_session=\u00e9; chf=\U0001f98c"}])
def test_no_or_junk_sign_in_is_refused_plainly(seeded, hdr):
    app, c = seeded
    hdr = {k: v.encode("utf-8") for k, v in hdr.items()}      # raw bytes, as a client could send them
    for m, p in api_routes(app):
        if SKIP.search(p) or "{" in p:
            continue
        r = c.request(m, p, headers=hdr)
        assert r.status_code < 500, (m, p, r.status_code)


@pytest.mark.parametrize("tok", ["", " ", "\U0001f98c", "\u201ctest-token\u201d", "test-token\u0000", "x" * 600,
                                 "ABCD-EFGH-JKLM", "abcd efgh jklm", "0000-0000-0000", "chd_", "\n"])
def test_login_with_junk_never_crashes(seeded, tok):
    _, c = seeded
    r = c.post("/web/api/login", json={"token": tok})
    assert r.status_code in (400, 401, 422, 429), (tok, r.status_code, r.text)
    assert isinstance(r.json()["detail"], str) and r.json()["detail"].strip()


def test_a_huge_id_is_not_found_and_a_huge_number_is_too_big(seeded):
    _, c = seeded
    r = c.delete("/api/v1/refills/99999999999999999999", headers=A)
    assert r.status_code == 404 and "nothing has that number" in r.json()["detail"]
    r = c.patch("/api/v1/cameras/feeder", headers=A, json={"property_id": 2 ** 63})
    assert r.status_code in (404, 422) and r.json()["detail"]


def test_no_nan_anywhere_in_forecast_json(seeded):
    _, c = seeded
    for path in ("/api/v1/forecast", "/web/api/season", "/api/v1/status"):
        r = c.get(path, headers=A)
        assert r.status_code == 200
        # starlette writes NaN as the bare word NaN, which no browser can read
        assert not re.search(r"\bNaN\b|\bInfinity\b", r.text), path
        assert not any(isinstance(v, float) and not math.isfinite(v) for v in _walk(r.json()))


def _walk(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from _walk(v)
    elif isinstance(x, list):
        for v in x:
            yield from _walk(v)
    else:
        yield x


def test_true_or_false_is_never_taken_as_a_number(seeded):
    """Pydantic alone reads true as 1: a camera at latitude 1, an offset of an hour. Every number field says no."""
    app, c = seeded
    spec = app.openapi()
    checked = 0
    for m, p in api_routes(app):
        if SKIP.search(p):
            continue
        op = spec["paths"].get(p, {}).get(m.lower(), {})
        for k, f in _schema(spec, op).items():
            kinds = {f.get("type")} | {x.get("type") for x in f.get("anyOf", [])}
            if kinds & {"number", "integer"} and "boolean" not in kinds:
                pp = re.sub(r"\{[^}]+\}", "feeder", p)
                for v in (True, False):
                    r = _send(c, m, pp, body={k: v})
                    assert r.status_code in (400, 401, 403, 404, 409, 422), (m, pp, k, v, r.status_code)
                    if r.status_code in (400, 422) and k in r.text:
                        assert "number" in r.json()["detail"]
                checked += 1
    assert checked >= 10
