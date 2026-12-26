"""Origin: null (a form on a page that hides its address) never makes a change with the sign-in cookie, and nothing of
this server's own depends on it. Made-up data only."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from chforecast import api
from chforecast.api import create_app


def test_a_no_referrer_form_on_another_port_is_refused(service):
    """Chromium sends Origin: null for a form posted from a no-referrer page; the app's own page uses fetch, never null."""
    c = TestClient(create_app(service), base_url="http://192.0.2.10:8080")
    assert c.post("/web/api/login", json={"token": "test-token"}).status_code == 200
    r = c.post("/web/api/pairing/code", headers={"Origin": "null"})
    assert r.status_code == 403 and "came from another page" in r.json()["detail"]
    # the app's sign-in form comes from a page of the app itself, which may be nameless: its one-time code decides
    assert c.post("/app-signin", data={"code": "x"}, headers={"Origin": "null"}).status_code == 400


def test_the_web_pages_never_send_a_null_origin():
    # what would: a form the browser posts itself, or a fetch in another mode than the default (cors)
    for f in Path(api.__file__).parent.joinpath("webapp").glob("*.*"):
        if f.suffix in (".js", ".html"):
            assert not re.search(r"""method=\\?["']?post|\.submit\(\)|sendBeacon|\bmode:\s*["'](same-origin|no-cors)""", f.read_text(), re.I), f.name
