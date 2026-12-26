"""The new web pages (the "one UI"): the CheapHunter app itself, built for this server and served from its own origin
under /next/, next to the usual web app at / until every screen has moved (docs/one-ui-parity.md).

The pages are static files: the app's server-shell build (CheapHunter `npm run build:server`, copied in by
scripts/build-next-ui.sh into chforecast/webui, or the folder in CHF_UI_DIR). They hold no data and need no sign-in;
everything they show comes from the API with the same sign-in and share-key rules as the usual web app (the admin
cookie chf_token, or a share key in a header, which access.SHARE_ROUTES limits). So:

- same origin: the owner's httpOnly SameSite=Strict cookie signs the pages in; no key is ever given to them;
- a strict Content-Security-Policy on every page and file here: scripts, styles, pictures and requests from this
  server only (pictures also from blob: and data:, for photos fetched with a share key and Ionic's icons), no frames,
  no plugins, no workers, no other site may frame them; Ionic needs inline styles ('unsafe-inline' for style only);
- index.html is never cached (a server upgrade shows its own pages at once); the hashed files are kept for a year;
- only plain file names inside the folder are served: no "..", no hidden files, no folders but assets/.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, Response

PREFIX = "/next"
PACKAGED = Path(__file__).parent / "webui"

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
       "font-src 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'none'; object-src 'none'; "
       "frame-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
HEADERS = {
    "Content-Security-Policy": CSP,
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), payment=(), usb=(), geolocation=(self)",
    "X-Robots-Tag": "noindex, nofollow",
}
IMMUTABLE = "public, max-age=31536000, immutable"
# a hashed build file (Vite: name-<hash>.ext) or another plain file name: letters, digits, dot, dash, underscore
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")
TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png",
         ".webp": "image/webp", ".ico": "image/x-icon", ".json": "application/json", ".txt": "text/plain; charset=utf-8",
         ".woff2": "font/woff2", ".html": "text/html"}

MISSING_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport"
content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>New pages not installed</title>
</head><body style="font-family:sans-serif;max-width:560px;margin:0 auto;padding:24px">
<h1 style="font-size:20px">The new pages aren't in this server version</h1>
<p>This server was built without them. Everything works as usual on the <a href="/">server's usual pages</a>.</p>
</body></html>"""


def ui_dir() -> Path:
    """Where the built pages are: CHF_UI_DIR if set (development, tests), else the copy packaged with the server."""
    d = os.environ.get("CHF_UI_DIR", "").strip()
    return Path(d) if d else PACKAGED


def installed() -> bool:
    return (ui_dir() / "index.html").is_file()


def build() -> str | None:
    """Which CheapHunter app commit the pages were built from (the first 12 characters; tools/build_next_ui.sh and the
    image's build write it next to them), or None: no pages here, or a build that didn't say."""
    try:
        raw = (ui_dir() / ".app-commit").read_text(encoding="ascii", errors="replace")[:80].strip().lower()
    except OSError:
        return None
    return raw[:12] if re.fullmatch(r"[0-9a-f]{7,40}", raw) and installed() else None


def _with(resp: Response, cache: str) -> Response:
    resp.headers.update(HEADERS)
    resp.headers["Cache-Control"] = cache
    return resp


def index() -> Response:
    f = ui_dir() / "index.html"
    if not f.is_file():
        return _with(HTMLResponse(MISSING_HTML, 404), "no-store")
    return _with(HTMLResponse(f.read_text("utf-8")), "no-cache")


def asset(request: Request, name: str, web_file) -> Response:
    """A file of the build: assets/<name> (hashed, kept a year) or a top-level file such as third-party-licenses.txt."""
    if not SAFE_NAME.match(name) or ".." in name:
        raise HTTPException(404)
    f = ui_dir() / "assets" / name
    if not f.is_file():
        raise HTTPException(404)
    ext = f.suffix.lower()
    if ext not in TYPES:
        raise HTTPException(404)
    return _with(web_file(request, f, IMMUTABLE, TYPES[ext]), IMMUTABLE)


def page(request: Request, path: str, web_file) -> Response:
    """Any other address under /next/: a top-level build file (third-party-licenses.txt, the icon) when it is one,
    otherwise the app's own page, which shows the screen for that address (deep links, reloads)."""
    if SAFE_NAME.match(path) and ".." not in path and Path(path).suffix.lower() in TYPES and path != "index.html":
        f = ui_dir() / path
        if f.is_file():
            return _with(web_file(request, f, "no-cache", TYPES[f.suffix.lower()]), "no-cache")
        raise HTTPException(404)
    return index()


def register(app, web_file) -> None:
    @app.get(PREFIX, include_in_schema=False)
    def next_root():
        return Response(status_code=307, headers={"Location": PREFIX + "/", **HEADERS, "Cache-Control": "no-store"})

    @app.get(PREFIX + "/", include_in_schema=False)
    def next_index():
        return index()

    @app.get(PREFIX + "/assets/{name}", include_in_schema=False)
    def next_asset(name: str, request: Request):
        return asset(request, name, web_file)

    @app.get(PREFIX + "/{path:path}", include_in_schema=False)
    def next_page(path: str, request: Request):
        return page(request, path, web_file)
