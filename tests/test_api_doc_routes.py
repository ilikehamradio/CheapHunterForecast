"""docs/api.md against the real routes: every route is documented with its method, and every route the doc names
exists. A route added without a line in the doc, or a doc line left behind by a removed route, fails here."""
import re
from pathlib import Path

import pytest

from chforecast.api import create_app
from tests.conftest import api_routes

DOC = Path(__file__).resolve().parents[1] / "docs" / "api.md"
METHODS = "GET|POST|PUT|PATCH|DELETE"
ROOTS = ("/api/", "/web/api/")
# Real routes the API doc leaves out on purpose, each with the reason. Nothing else may be missing.
NOT_IN_THE_DOC = {
    ("GET", "/static/{name}"): "the page's files, not an API; the doc names them as `GET /static/...`",
    ("GET", "/static/howto/{name}"): "the How-to page's pictures, not an API (the same line in the doc)",
}


def norm(path: str) -> str:
    """One spelling per path: any {name} is {}, no query string."""
    return re.sub(r"\{[^}]*\}", "{}", path.split("?")[0])


def documented(text: str):
    """What the doc says: (routes, paths, prefixes).

    routes: every (method, path) written in a code span as `METHOD /path` (`GET/PUT /path` is both; a query string
    is dropped). Two short forms are read, and only right after such a span, joined by a comma, " · " or " and ":
    a full path (`GET /api/v1/visits`, `/api/v1/sightings`) takes the methods before it, and a last part
    (`POST /api/v1/share-keys/{id}/revoke`, `/restore`) takes the methods and replaces the path's last part.
    paths: every /api/... or /web/api/... path anywhere in the text. prefixes: those written as a family
    (`/web/api/photos/...`, `/api/v1/*`), which only need to start a real route."""
    routes, paths, prefixes = set(), set(), set()
    span = re.compile(r"`([^`\n]+)`")
    first = re.compile(rf"^((?:{METHODS})(?:/(?:{METHODS}))*) (/[^\s`]*)")
    for line in text.split("\n"):
        prev = None                                   # (methods, path, where the span ended)
        for m in span.finditer(line):
            s = m.group(1)
            hit = first.match(s)
            if hit:
                methods, path = hit.group(1).split("/"), norm(hit.group(2))
            elif prev and s.startswith("/") and line[prev[2]:m.start()] in (", ", " · ", " and "):
                methods = prev[0]
                path = norm(s) if s.startswith(ROOTS) else prev[1].rsplit("/", 1)[0] + norm(s)
            else:
                prev = None
                continue
            prev = (methods, path, m.end())
            if "…" in path or path.endswith(("...", "*")):
                continue                              # a family of routes, checked as a prefix below
            routes.update((x, path) for x in methods)
    for p in re.findall(r"(?<![\w.{}/<>])(/(?:api|web/api)/[\w/{}\-.*]*)", text):
        if p.endswith(("...", "*")) or p in ("/api/v1", "/web/api"):       # "the `/api/v1` routes"
            prefixes.add(p.rstrip(".*"))
        else:
            paths.add(norm(p.rstrip(".")))
    return routes, paths, prefixes


@pytest.fixture
def real(service):
    return [(m, norm(p)) for m, p in api_routes(create_app(service)) if (m, p) not in NOT_IN_THE_DOC]


def test_the_doc_reader_reads_the_short_forms():
    routes, paths, prefixes = documented(
        "| `GET/PUT /api/v1/feeder?property=` | x |\n"
        "`POST /api/v1/share-keys/{id}/revoke`, `/restore`, and later `/api/v1/health`\n"
        "`GET /api/v1/visits`, `/api/v1/sightings` but `/web/api/photos/...` and `/api/v1/*`\n"
        "see `POST /web/api/admin/storages/{id}/stop` · `/start` or `GET …/tidy`\n")
    assert routes == {("GET", "/api/v1/feeder"), ("PUT", "/api/v1/feeder"), ("POST", "/api/v1/share-keys/{}/revoke"),
                      ("POST", "/api/v1/share-keys/{}/restore"), ("GET", "/api/v1/visits"),
                      ("GET", "/api/v1/sightings"), ("POST", "/web/api/admin/storages/{}/stop"),
                      ("POST", "/web/api/admin/storages/{}/start")}
    assert "/api/v1/health" in paths and ("GET", "/api/v1/health") not in routes     # named in passing: no method
    assert prefixes == {"/web/api/photos/", "/api/v1/"}


def test_every_route_is_in_api_md_with_its_method(real):
    routes, _, _ = documented(DOC.read_text())
    missing = sorted(set(real) - routes)
    assert not missing, "routes docs/api.md doesn't document (write each as `METHOD /path`):\n" + "\n".join(
        f"  {m} {p}" for m, p in missing)


def test_every_route_api_md_names_exists(real):
    routes, paths, prefixes = documented(DOC.read_text())
    real_paths = {p for _, p in real}
    gone = sorted(f"{m} {p}" for m, p in routes - set(real))
    gone += sorted(p for p in paths if p not in real_paths)
    gone += sorted(p + "..." for p in prefixes if not any(r.startswith(p) for r in real_paths))
    assert not gone, "docs/api.md names routes the server doesn't have:\n" + "\n".join("  " + g for g in gone)


def test_the_left_out_routes_are_real(service):
    """The list of routes left out on purpose can't outlive the routes."""
    assert set(NOT_IN_THE_DOC) <= set(api_routes(create_app(service)))
