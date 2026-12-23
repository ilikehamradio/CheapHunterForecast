"""A stranger can't make the server hold a huge request body in memory: FastAPI reads a JSON body (and /app-signin
its form body) before any sign-in check, so every body is capped (api.BodyLimit), except the few routes that stream
a file to disk with limits of their own."""
from fastapi.testclient import TestClient

from chforecast.api import BodyLimit, create_app

BIG = BodyLimit.BODY_MAX + 1


def test_a_huge_body_is_refused_before_any_sign_in(service):
    c = TestClient(create_app(service))
    r = c.post("/app-signin", content=b"a" * BIG, headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413 and "too large" in r.json()["detail"]
    r = c.post("/web/api/login", content=b'{"token": "' + b"a" * BIG + b'"}', headers={"content-type": "application/json"})
    assert r.status_code == 413
    r = c.post("/web/api/admin/folders", content=b"[" + b"1," * (BIG // 2) + b"1]",
               headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_a_huge_body_without_a_length_is_cut_off_too(service):
    c = TestClient(create_app(service))

    def chunks():
        for _ in range(BIG // (1 << 20) + 2):
            yield b"a" * (1 << 20)
    r = c.post("/app-signin", content=chunks(), headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413


def test_ordinary_requests_and_streamed_uploads_are_left_alone(service):
    c = TestClient(create_app(service))
    assert c.post("/app-signin", content=b"code=nope").status_code == 400          # a wrong code, as before
    assert c.post("/web/api/login", json={"token": "wrong"}).status_code in (401, 403)
    # the streamed routes keep their own limits: a big body there reaches the route's sign-in check, not the cap
    r = c.put("/api/v1/admin/uploads/1/files", content=b"a" * BIG)
    assert r.status_code in (401, 403)
    r = c.post("/web/api/admin/restore", content=b"a" * BIG)
    assert r.status_code in (401, 403)


def test_the_upload_batch_json_routes_are_capped_but_a_real_have_check_fits(service):
    """Only PUT .../files streams; the have check is JSON read before sign-in, so it's capped, and the biggest
    batch's list (5000 photos with long names) still fits well under the cap."""
    c = TestClient(create_app(service))
    r = c.post("/api/v1/admin/uploads/1/have", content=b'{"files": [' + b'["a", 1],' * (BIG // 9) + b'["a", 1]]}',
               headers={"content-type": "application/json"})
    assert r.status_code == 413
    r = c.post("/api/v1/admin/uploads", content=b'{"camera": "' + b"a" * BIG + b'"}',
               headers={"content-type": "application/json"})
    assert r.status_code == 413
    import json
    from chforecast import uploads
    biggest = json.dumps({"files": [["IMG_" + "x" * 240 + f"{i:05d}.JPG", 8_000_000] for i in range(uploads.MAX_FILES)]})
    assert len(biggest) < BodyLimit.BODY_MAX
    r = c.post("/api/v1/admin/uploads/1/have", content=biggest.encode(), headers={"content-type": "application/json"})
    assert r.status_code in (401, 403)                 # reaches the route's sign-in check, not the cap
