"""The server's web pages: the CheapHunter app itself, built for this server and served from its own origin, at its plain
address (/).

The pages are static files: the app's server-shell build (CheapHunter `npm run build:server`, copied in by
tools/build_pages.sh into chforecast/webui, or the folder in CHF_UI_DIR). They hold no data and need no sign-in;
everything they show comes from the API with the server's sign-in and share-key rules (the admin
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
from urllib.parse import quote

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, Response

# The first word of every address the pages have (their router: CheapHunter src/server/router.ts). Named one by one, so
# any other address, and a mistyped API one above all, is still a plain 404. tests/test_one_ui.py keeps them the same
SCREENS = ("account", "forecast", "how-it-works", "howto", "patterns", "photos", "settings", "setup", "signin", "teach")
# the ones with addresses under them (/settings/location, /howto/<name>)
DEEPER = ("forecast", "howto", "settings")
LICENSES = "third-party-licenses.txt"
# where the pages used to be (/next/..., and the pages before them at /old): a bookmark goes on to the plain address
MOVED = ("next", "old")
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
content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>No web pages in this build</title>
</head><body style="font-family:sans-serif;max-width:560px;margin:0 auto;padding:24px">
<h1 style="font-size:20px">This server was built without its web pages</h1>
<p>The server itself is running, and the CheapHunter app can use it. The published image has the pages; a build from
source gets them with <code>tools/build_pages.sh /path/to/CheapHunter</code>.</p>
</body></html>"""


def ui_dir() -> Path:
    """Where the built pages are: CHF_UI_DIR if set (development, tests), else the copy packaged with the server."""
    d = os.environ.get("CHF_UI_DIR", "").strip()
    return Path(d) if d else PACKAGED


def installed() -> bool:
    return (ui_dir() / "index.html").is_file()


def build() -> str | None:
    """Which CheapHunter app commit the pages were built from (the first 12 characters; tools/build_pages.sh and the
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
    """A file of the build: assets/<name> (hashed, kept a year)."""
    if not SAFE_NAME.match(name) or ".." in name:
        raise HTTPException(404)
    f = ui_dir() / "assets" / name
    if not f.is_file():
        raise HTTPException(404)
    ext = f.suffix.lower()
    if ext not in TYPES:
        raise HTTPException(404)
    return _with(web_file(request, f, IMMUTABLE, TYPES[ext]), IMMUTABLE)


def is_page(path: str) -> bool:
    """An address of the pages or one of their files: no data, open to anyone (the setup gate and gzip ask this)."""
    first = path.strip("/").split("/", 1)[0]
    return path == "/" or first in SCREENS or first in MOVED or path == "/" + LICENSES or path.startswith("/assets/")


def moved_to(path: str, query: str) -> str:
    """The plain address for one that moved. Always on this server: never "//other.site" or a backslash."""
    rest = path.replace("\\", "/").strip("/")
    return "/" + quote(rest, safe="/-._~") + ("?" + query if query else "")


def register(app, web_file) -> None:
    def show():
        return index()

    # "/" and every screen's address give the same page, which shows the screen for that address (deep links, reloads)
    app.get("/", include_in_schema=False)(show)
    for name in SCREENS:
        app.get(f"/{name}", include_in_schema=False)(show)
        if name in DEEPER:
            def deeper(path: str):
                return index()
            app.get(f"/{name}/{{path:path}}", include_in_schema=False)(deeper)

    @app.get("/assets/{name}", include_in_schema=False)
    def page_asset(name: str, request: Request):
        return asset(request, name, web_file)

    @app.get("/" + LICENSES, include_in_schema=False)
    def page_licenses(request: Request):
        f = ui_dir() / LICENSES
        if not f.is_file():
            raise HTTPException(404)
        return _with(web_file(request, f, "no-cache", TYPES[".txt"]), "no-cache")

    def moved(request: Request, path: str = ""):
        return Response(status_code=307, headers={"Location": moved_to(path, request.url.query), **HEADERS, "Cache-Control": "no-store"})

    @app.get("/next", include_in_schema=False)
    @app.get("/old", include_in_schema=False)
    def moved_root(request: Request):
        return moved(request)

    @app.get("/next/{path:path}", include_in_schema=False)
    def moved_page(path: str, request: Request):
        return moved(request, path)


# every route register() adds: no data, so no token is needed (access.PUBLIC_ROUTES)
ROUTES = {("GET", "/"), ("GET", "/assets/{name}"), ("GET", "/" + LICENSES), ("GET", "/next"), ("GET", "/next/{path:path}"),
          ("GET", "/old"), *(("GET", f"/{n}") for n in SCREENS), *(("GET", f"/{n}/{{path:path}}") for n in DEEPER)}
