"""REST API for CheapHunter, plus the browser web app (web.py) at /.

A new server starts unclaimed (firstrun.py): until someone finishes the first step of setup, only /setup, its two
public routes, /api/v1/health and the static files answer; everything else is 503 {"setup_required": true}.

Every /api/v1 route except /health needs `Authorization: Bearer <token>` or `X-API-Token: <token>` (the web app's
cookie works too). The token is either the admin token, which can do everything, or a read-only share key the
admin made (access.py), which can only read the routes its scopes allow. The only /api/v1 routes that serve photos are the
Gallery's (gallery_web.py), for the admin token and a Privileged key given the Gallery. The web app's photo routes are under /web/api; a share key
reaches them only with the opt-in photos scope (access.py).
"""
from __future__ import annotations

import json
import math
import logging
import re
import secrets
import shutil
import sqlite3
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.background import BackgroundTask
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, StrictBool, StrictInt, StringConstraints, field_validator

from .body import Body
from . import (API_VERSION, __version__, access, activity, admin_web, appsignin, auditfile, clock, coverage, db, devices, events, fcmodel, firstrun, forecast, gallery_web, hashfill, jobhistory, odds, pages, pairing, pipeline, rut,
               places, recheck_web, setup_web, statics, statics_web, storage_web, teach_web, upload_web, views, web, corrections_web)
from .pipeline import queue_counts

log = logging.getLogger(__name__)
ISO_RE = r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?$"
NOT_A_DATE = "that isn't a date: use YYYY-MM-DD, or YYYY-MM-DDTHH:MM"


def real_date(v):
    """A date or time in ISO_RE's form that is also on the calendar (not 2026-13-45)."""
    if v is not None:
        try:
            datetime.fromisoformat(v)
        except ValueError:
            raise ValueError(NOT_A_DATE) from None
    return v


def check_dates(**given):
    """The from/to of a query: 422 for one that isn't on the calendar, instead of an empty answer."""
    for name, v in given.items():
        try:
            real_date(v)
        except ValueError:
            raise HTTPException(422, f"{name}: {NOT_A_DATE}") from None


def words(items) -> str:
    """["a", "b", "c"] -> "a, b or c"."""
    items = [str(x) for x in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " or " + items[-1] if items else ""


# A name or label people see: spaces around it are dropped, and a blank one (or only spaces) is refused, so no
# camera, property or share key shows up as an empty chip or cell
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class FixesSeen(Body):
    photo_ids: list[StrictInt] = Field(..., max_length=db.FIXES_MOST)


class Redeem(Body):
    code: str = Field(max_length=40)
    name: str | None = Field(None, max_length=30)     # "CheapHunter app"; the list adds the system (devices.py)


class CameraPatch(Body):
    name: Name | None = None
    note: str | None = Field(None, max_length=500)
    clock: str | None = Field(None, pattern="^(local|always_dst|always_std)$")
    offset_hours: float | None = Field(None, ge=-24, le=24)
    property_id: int | None = None                   # move the camera to this property
    lat: float | None = Field(None, ge=-90, le=90)   # where the camera is; send both as null to clear
    lon: float | None = Field(None, ge=-180, le=180)
    # the way it faces: whole degrees clockwise from true north, 0-359 (360 is north too: saved as 0); null clears it
    facing: StrictInt | None = Field(None, ge=0, le=360)
    # how wide it sees: field of view in whole degrees, 1-360; null clears it
    fov: StrictInt | None = Field(None, ge=1, le=360)
    # how far it sees, in meters (for which cameras watch the same spot, views.py); null: the default (30 m)
    range_m: StrictInt | None = Field(None, ge=views.MIN_RANGE_M, le=views.MAX_RANGE_M)
    # true: the camera new uploads start with (the one before it stops being it); false: it isn't
    default: StrictBool | None = None

    @field_validator("facing")
    @classmethod
    def _north(cls, v):
        return 0 if v == 360 else v


class CameraView(Body):
    """The owner's "Same spot as" for one camera: auto (worked out from the map), own (on its own) or same: the same
    spot as the cameras in `with`, a list with the whole group (views.set_group), or one camera's id, as older apps
    send it (that camera and whatever it's grouped with: views.set_view)."""
    view: str = Field(..., pattern="^(auto|own|same)$")
    with_: Annotated[str, StringConstraints(min_length=1, max_length=200)] | Annotated[list[
        Annotated[str, StringConstraints(min_length=1, max_length=200)]], Field(min_length=1, max_length=500)] | None \
        = Field(None, alias="with")


class Refill(Body):
    """A trip to the cameras ("I was at a camera"). camera and kind are optional, so older apps that send only ts,
    note and property_id still work. With a camera, the property is that camera's."""
    ts: str = Field(..., pattern=ISO_RE)
    note: str = Field("", max_length=200)
    property_id: int = 1
    camera: str | None = Field(None, min_length=1, max_length=200)
    # what was done: pulled the card, filled the feeder, checked the camera, something else; "": not said. Or what
    # happened to one camera (events.KINDS; needs the camera): removed (taken down) and off (it had stopped) end the
    # forecast's wait for its photos and the hours it watched, installed and on start them again, moved is noted; awaiting (its card is still in it) and signal (it stopped
    # sending) make its hours without photos unknown until newer photos come. feeder: fixed or serviced it, a trip like refill
    kind: str = Field("", pattern="^(|card|refill|check|other|removed|installed|off|on|moved|awaiting|signal|feeder)$")

    _date = field_validator("ts")(real_date)


def _coord(limit: int, what: str):
    def check(v):
        if v is None:
            return None
        try:
            v = float(v) if isinstance(v, str) else v
        except ValueError:
            v = None
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"a number, like {'33.30' if limit == 90 else '-108.45'}")
        if abs(v) > limit:
            raise ValueError(f"a {what} is between -{limit} and {limit}")
        return float(v)
    return check


Lat = Annotated[float | None, BeforeValidator(_coord(90, "latitude"))]
Lon = Annotated[float | None, BeforeValidator(_coord(180, "longitude"))]


class PropertyNew(Body):
    name: Name
    note: str = Field("", max_length=500)
    # required: sunrise, sunset, the weather and the typical rut date all come from it (left out: a plain 422)
    lat: Lat = None
    lon: Lon = None


class PropertyPatch(Body):
    name: Name | None = None
    note: str | None = Field(None, max_length=500)
    lat: Lat = None                # a location can't be taken away
    lon: Lon = None
    # this property's peak of the rut ("11-15"): the owner's own date (rut_source "manual"). rut_reset (or ""): back
    # to the typical date for its location (rut.py); where there's none, no date (the server-wide one is used)
    rut_peak: str | None = Field(None, max_length=10)
    rut_reset: bool | None = None

    @field_validator("rut_reset", mode="before")
    @classmethod
    def _rut_reset(cls, v):
        if v is not None and not isinstance(v, bool):
            raise ValueError("send true to go back to the typical date, or leave it out")
        return v

    @field_validator("rut_peak")
    @classmethod
    def _rut_peak(cls, v):
        return admin_web.SettingsPatch._season_date(v)


class Feeder(Body):
    enabled: bool = False
    since: str | None = Field(None, pattern=ISO_RE)
    times: list[str] = Field(default_factory=list, max_length=12)
    seconds: int | None = Field(None, ge=0, le=600)

    _date = field_validator("since")(real_date)


class PhotosAck(Body):
    """The owner accepts access.PHOTOS_DISCLAIMER, once for the server: needed before any key gets photos. Strict
    types: consent is a JSON true, never a string or 1 coerced into one."""
    accept: StrictBool = False
    version: StrictInt = 0


class UpdateCheck(Body):
    """Check for new versions (updates.py): the same setting as Settings → Status → Updates in the web app."""
    enabled: bool


Tier = Literal["standard", "privileged"]      # access.TIERS


class ShareKeyNew(Body):
    label: Name
    tier: Tier = "standard"
    relation: str = Field("", max_length=80)                    # who they are: the owner's own words, admin only
    scopes: list[str] = Field(..., min_length=1, max_length=len(access.ITEMS))
    properties: list[int] | None = Field(None, max_length=200)  # every camera on these, now and later
    cameras: list[str] | None = Field(None, max_length=200)     # plus these; both None: every camera
    photos_ack: PhotosAck | None = None                         # with the photos scope: required
    privileged_ack: PhotosAck | None = None                     # a Privileged key: access.PRIVILEGED_NOTE, once


class ShareKeyPatch(Body):
    label: Name | None = None
    relation: str | None = Field(None, max_length=80)
    tier: Tier | None = None                                    # left out: unchanged
    scopes: list[str] | None = Field(None, min_length=1, max_length=len(access.ITEMS))
    properties: list[int] | None = Field(None, max_length=200)  # left out: unchanged
    cameras: list[str] | None = Field(None, max_length=200)     # both sent as null: every camera
    photos_ack: PhotosAck | None = None                         # turning photos on: required
    privileged_ack: PhotosAck | None = None


class ApiCORS:
    """CORS for /api/v1 only, so a browser build of CheapHunter on another origin can call the API with its token.
    The web app (/, /web/api) stays same-origin. No credentials: the API uses a bearer token, not cookies."""

    def __init__(self, app, origins: list[str]):
        self.app = app
        self.cors = CORSMiddleware(app, allow_origins=origins, allow_credentials=False,
                                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                                   allow_headers=["Authorization", "X-API-Token", "Content-Type"], max_age=600)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/api/v1/"):
            return await self.cors(scope, receive, send)
        return await self.app(scope, receive, send)


APP_ORIGINS = ("https://localhost", "capacitor://localhost")   # the CheapHunter app's WebView (Android, iOS)
STORAGE_PATHS = ("/api/v1/admin/storage", "/api/v1/admin/imports")


class StorageCORS:
    """CORS for the storage and import routes (the app reads the live import stream with fetch()): the app's own
    WebView origins, plus ALLOWED_ORIGINS. The exact origin is echoed (never *), only the Authorization header is
    allowed, no credentials (the API uses a bearer token, not cookies). Any other origin gets no CORS headers.
    The routes still need the admin token: this only lets the app's page read the answers."""

    def __init__(self, app, origins):
        self.app = app
        self.origins = set(APP_ORIGINS) | set(origins)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(STORAGE_PATHS):
            return await self.app(scope, receive, send)
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        origin = headers.get(b"origin", b"").decode("latin-1")
        if origin not in self.origins:
            return await self.app(scope, receive, send)
        cors = [(b"access-control-allow-origin", origin.encode("latin-1")), (b"vary", b"Origin")]
        if scope["method"] == "OPTIONS" and b"access-control-request-method" in headers:
            await send({"type": "http.response.start", "status": 204, "headers": [
                *cors, (b"access-control-allow-methods", b"GET, POST, OPTIONS"),
                (b"access-control-allow-headers", b"Authorization"), (b"access-control-max-age", b"600"),
                (b"content-length", b"0")]})
            await send({"type": "http.response.body", "body": b""})
            return

        async def send_cors(msg):
            if msg["type"] == "http.response.start":
                hs = [(k, v) for k, v in msg.get("headers", [])
                      if k.lower() not in (b"access-control-allow-origin", b"access-control-allow-credentials")]
                vary = [v for k, v in hs if k.lower() == b"vary"]
                hs = [(k, v) for k, v in hs if k.lower() != b"vary"]
                merged = b", ".join(sorted({x.strip() for v in vary for x in v.split(b",")} | {b"Origin"}))
                msg = {**msg, "headers": [*hs, cors[0], (b"vary", merged)]}
            await send(msg)
        return await self.app(scope, receive, send_cors)


class Compress:
    """gzip for the large answers that hold no secret, when the client takes it: the forecast (400 KB of JSON with
    a busy season, 31 KB zipped), the season page (850 KB, 95 KB), visits and sightings, and the web app's own
    files (590 KB of scripts and styles, 170 KB). Only these: an answer that holds a key, token or sign-in code
    is never compressed, so its length can't tell anything about it (BREACH). Pictures and the live import stream
    are left as they are (Starlette's excluded types)."""

    PATHS = ("/api/v1/forecast", "/api/v1/visits", "/api/v1/sightings", "/web/api/season")
    FILES = (".js", ".css", ".json", ".html", ".svg")

    def __init__(self, app):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1024, compresslevel=6)

    def wanted(self, scope) -> bool:
        path = scope.get("path", "")
        return (scope["type"] == "http" and scope.get("method") in ("GET", "HEAD")
                and (path in self.PATHS or (pages.is_page(path) and not path.startswith("/assets/"))
                     or (path.startswith(("/static/", "/assets/")) and path.endswith(self.FILES))))

    async def __call__(self, scope, receive, send):
        if self.wanted(scope):
            return await self.gzip(scope, receive, send)
        return await self.app(scope, receive, send)


class SecurityHeaders:
    """Every response: no other site may show this server inside its own page (X-Frame-Options and CSP
    frame-ancestors, against clickjacking), and browsers take each file as the type it's sent as (nosniff). Nothing
    here frames the server: the CheapHunter app opens /app-signin as a page of its own (a WebView screen or a new
    tab), never in a frame. A header a route set itself is kept.

    The Content-Security-Policy also lets a page run scripts only from this server's own files (no inline script, no
    eval, nothing from another site), so text that got into a page as markup can't run as a script. Images come from
    here or from blob: (the shared view's photos); styles may be inline (style="" in the pages). No page is sent a
    referrer."""

    CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; "
           "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
           "frame-ancestors 'none'")
    HEADERS = ((b"x-frame-options", b"DENY"), (b"content-security-policy", CSP.encode()),
               (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"))

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with(msg):
            if msg["type"] == "http.response.start":
                have = {k.lower() for k, _ in msg.get("headers", ())}
                msg["headers"] = [*msg.get("headers", ()), *((k, v) for k, v in self.HEADERS if k not in have)]
            await send(msg)
        return await self.app(scope, receive, send_with)


class SameSiteOnly:
    """A change made with the web app's sign-in cookie (the admin's, or the app's Server settings session) must come
    from this server's own page. The cookies are SameSite=Strict, which keeps other sites out, but not other
    addresses on the same site: another service on the same domain (forecast.example.com and
    photos.example.com) or on another port of the same computer. Browsers say where a request came from
    (Sec-Fetch-Site): a change from anywhere but this page itself is refused with 403. Reads, requests that carry
    their key in a header (the CheapHunter app, scripts) and the sign-in routes, whose body holds the key or a
    one-time code itself, are left alone.

    Browsers leave Sec-Fetch-Site out on plain http to anything but localhost (a server on the home network), and old
    ones always do. Then the page's address (Origin, else Referer) decides, but only when it is certain (own_page): an
    owner behind a proxy that hides the address must never be locked out.

    "Carries its key in a header" is exactly what the sign-in check reads (web.token_of): X-API-Token, or
    Authorization: Bearer with a key after it. Then the cookie isn't used at all, so there is nothing to protect.
    Any other Authorization header carries no key and the cookie still signs the request in: a proxy's HTTP Basic
    sign-in (docs/reverse-proxy.md, "Protect everything"), which the browser adds to every request, other sites'
    too, must not switch this check off. Signing out acts on the cookie whatever key is sent, so it is always
    checked."""

    SAFE = (b"GET", b"HEAD", b"OPTIONS")
    COOKIES = (web.COOKIE.encode(), appsignin.COOKIE.encode())
    OPEN = ("/web/api/login", "/app-signin", "/web/api/setup/claim")
    COOKIE_ONLY = ("/web/api/logout",)       # reads the cookie itself, even when a key came in a header
    REFUSED = json.dumps({"detail": "This change came from another page, not this server's own: open the server's "
                                    "address in the browser and try again there."}).encode()


    def __init__(self, app, settings):
        self.app, self.settings = app, settings

    @staticmethod
    def address(url: str) -> tuple | None:
        """(host, port as written or None, the scheme's port) of a web address or a Host header; None: neither."""
        try:
            u = urlsplit(url if "://" in url else "//" + url)
            return (u.hostname.rstrip("."), u.port, {"http": 80, "https": 443}.get(u.scheme)) if u.hostname else None
        except ValueError:
            return None

    def own_page(self, h: dict) -> bool:
        """False only when Origin (or Referer) is certainly not this server's page. The cookies are SameSite=Strict, so
        no other site gets to use them; what's left is another port or name beside this server. Certain is: the host
        name the request came to with another port than the one it came to; or, when the server knows its address
        (PUBLIC_URL, or the X-Forwarded-Host of a proxy), a page that is neither there nor on the host the request
        came to. So is Origin "null": what a browser sends for a form on a page that hides where it is. This server's
        pages (the installed one, a shared view and the app's Server settings screen too) save with fetch or
        XMLHttpRequest, which name the page; the app's one form goes to /app-signin (OPEN).
        Anything else goes through, as before this check: a proxy may put its own upstream's name in Host, or
        drop the port from it, and say nothing. (A page can't make a browser send X-Forwarded headers without asking
        this server first, CORS, so they're good for this whoever sent them.)"""
        def text(k):
            return h.get(k, b"").decode("latin-1").split(",")[0].strip()
        says = text(b"origin") or text(b"referer")
        if says.lower() == "null":
            return False
        page = self.address(says) if "://" in says else None
        port = page and (page[1] or page[2])
        if not port:
            return True

        def at(addr):
            """True: the page is there. False: it isn't. None: the same name, and no port to compare."""
            if page[0] != addr[0]:
                return False
            if addr[1] or addr[2]:
                return port == (addr[1] or addr[2])
            return True if port in (80, 443) else None
        came = self.address(text(b"host"))
        known = [a for a in (self.address(self.settings.public_url or ""), self.address(text(b"x-forwarded-host"))) if a]
        fits = [at(a) for a in (came, *known) if a]
        fport = text(b"x-forwarded-port")
        if True in fits or (fport == str(port) and any(page[0] == a[0] for a in (came, *known) if a)):
            return True
        if any(page[0] == a[0] and (a[1] or a[2]) for a in (came, *known) if a):
            return False                     # this server's name, another port
        return None in fits or not known

    def refused(self, scope) -> bool:
        if scope["type"] != "http" or scope["method"].encode() in self.SAFE or scope["path"] in self.OPEN:
            return False
        h = {}
        for k, v in scope.get("headers", ()):
            h.setdefault(k.lower(), v)
        site = h.get(b"sec-fetch-site")
        if self.own_page(h) if site is None else site.strip().lower() in (b"same-origin", b"none"):
            return False
        if scope["path"] not in self.COOKIE_ONLY and web.token_of(h.get(b"authorization", b"").decode("latin-1"),
                                                                  h.get(b"x-api-token", b"").decode("latin-1")):
            return False                     # the key itself was sent: no cookie stands in for it
        return any(c.strip().split(b"=", 1)[0].strip() in self.COOKIES
                   for c in h.get(b"cookie", b"").split(b";"))

    async def __call__(self, scope, receive, send):
        if self.refused(scope):
            return await _send(send, 403, self.REFUSED, [(b"content-type", b"application/json")])
        return await self.app(scope, receive, send)


class MarkRequest:
    """Marks what runs for a web request (db.IN_REQUEST): its writes wait REQUEST_WAIT for the database, not as long as
    a background job, so the page or the app hears "busy" while it still listens."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        t = db.IN_REQUEST.set(True)
        try:
            return await self.app(scope, receive, send)
        finally:
            db.IN_REQUEST.reset(t)


def busy_answer(service, request: Request) -> JSONResponse:
    """A write that couldn't get its turn at the database in time: nothing of it was saved, so it can be sent again
    as it is. Says what the server is busy with when that's known. X-Busy tells it from the "not set up yet" 503."""
    jobs = [j["label"] for j in service.jobs.list() if j.get("label")]
    if not jobs and service.hub.active() is not None:
        jobs = ["Bringing in photos"]
    doing = f' with "{jobs[0]}"' if jobs else " saving other work"
    what = "" if request.method in ("GET", "HEAD") else "Not saved, and nothing was changed: "
    text = what + f"the server is busy{doing}. Try again in a minute."
    return JSONResponse({"detail": text[0].upper() + text[1:], "busy": True}, 503,
                        headers={"Retry-After": "5", "X-Busy": "1", "Cache-Control": "no-store"})


class HeadAsGet:
    """HEAD answers as GET does, without the body (uptime monitors often check a page with HEAD, which FastAPI's GET
    routes answer with 405). The request goes through every check as the GET it stands for: the same sign-in, share
    key and setup rules; only the body is left out (the headers, Content-Length included, are the GET's)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "HEAD":
            return await self.app(scope, receive, send)

        async def no_body(msg):
            if msg["type"] == "http.response.body":
                if msg.get("more_body"):
                    return
                msg = {"type": "http.response.body", "body": b"", "more_body": False}
            await send(msg)
        return await self.app({**scope, "method": "GET"}, receive, no_body)


class BodyLimit:
    """Request bodies of at most BODY_MAX bytes, read before any sign-in check (FastAPI reads a JSON body before
    its dependencies run): a stranger can't make the server hold a huge body in memory. The few routes that stream
    a file to disk with limits of their own (photo uploads, a backup to restore, a species model, a database to
    merge) are left to those. Of the upload routes only the photo itself (PUT .../files) streams: the batch's JSON
    routes (start, connection, the have check) are capped like the rest."""

    BODY_MAX = 16 * 1024 * 1024
    STREAMED = ("/api/v1/admin/uploads", "/web/api/admin/restore", "/web/api/admin/models/classifier",
                "/web/api/admin/merge/check")

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or (path.startswith(self.STREAMED) and
                                       (not path.startswith("/api/v1/admin/uploads") or path.endswith("/files"))):
            return await self.app(scope, receive, send)
        too_big = {"v": False}
        started = {"v": False}
        for k, v in scope.get("headers", ()):
            if k == b"content-length":
                try:
                    too_big["v"] = int(v) > self.BODY_MAX
                except ValueError:
                    too_big["v"] = True
        if not too_big["v"]:
            seen = 0

            async def receive_capped():
                nonlocal seen
                msg = await receive()
                if msg["type"] == "http.request":
                    seen += len(msg.get("body", b""))
                    if seen > self.BODY_MAX:
                        too_big["v"] = True
                        return {"type": "http.disconnect"}       # the app stops reading; the 413 is sent below
                return msg

            async def send_seen(msg):
                if msg["type"] == "http.response.start":
                    if too_big["v"]:
                        return
                    started["v"] = True
                elif not started["v"]:
                    return
                await send(msg)
            try:
                await self.app(scope, receive_capped, send_seen)
            except Exception:
                if not too_big["v"]:
                    raise
            if not too_big["v"] or started["v"]:
                return
        body = json.dumps({"detail": f"that request is too large (at most {self.BODY_MAX // 1024 ** 2} MB)"}).encode()
        await send({"type": "http.response.start", "status": 413, "headers": [
            (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
            (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": body})


class PeerRecorder:
    """Outermost: keeps the address that really connected (scope["chf.peer"]) before ProxyHeadersMiddleware replaces
    the client with the one in X-Forwarded-For. The home-network check needs both (firstrun.lan_verdict)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            c = scope.get("client")
            scope["chf.peer"] = c[0] if c else None
        return await self.app(scope, receive, send)


SETUP_OPEN = ("/api/v1/health", firstrun.SETUP_PATH, "/web/api/setup/status", "/web/api/setup/claim", "/favicon.ico")
SETUP_REQUIRED = ("This server isn't set up yet. Open the setup link from the server's log or installer "
                  "(it looks like https://your-server/setup?code=XXX-XXX-XXX), or open /setup from your home network.")


class SetupGate:
    """While the server is unclaimed, answer only the setup page and its API, /api/v1/health and static files."""

    def __init__(self, app, fr):
        self.app, self.fr = app, fr

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or self.fr.claimed():
            return await self.app(scope, receive, send)
        path = scope["path"]
        # the pages (pages.py) are static files too: they read /web/api/setup/status and open /setup themselves
        if path in SETUP_OPEN or path.startswith("/static/") or (path != "/" and pages.is_page(path)):
            return await self.app(scope, receive, send)
        if path == "/" and scope["method"] in ("GET", "HEAD"):
            q = scope.get("query_string", b"").decode("latin1")
            return await _send(send, 307, b"", [(b"location", (firstrun.SETUP_PATH + ("?" + q if q else "")).encode())])
        body = json.dumps({"detail": SETUP_REQUIRED, "setup_required": True, "setup_url": firstrun.SETUP_PATH}).encode()
        return await _send(send, 503, body, [(b"content-type", b"application/json"), (b"retry-after", b"60")])


async def _send(send, status, body, headers):
    await send({"type": "http.response.start", "status": status,
                "headers": [*headers, (b"content-length", str(len(body)).encode()), (b"cache-control", b"no-store")]})
    await send({"type": "http.response.body", "body": body})


def web_file(request: Request, f, cache: str, media_type: str | None = None) -> Response:
    """A file of the web app, with its ETag: "no-cache" makes the browser ask again on every load, and a copy it has
    already gets a short 304 instead of the whole file again (Starlette's FileResponse sends the ETag but doesn't
    answer If-None-Match; its StaticFiles does, and this does the same)."""
    resp = FileResponse(f, media_type=media_type, headers={"Cache-Control": cache}, stat_result=f.stat())
    tag = resp.headers["etag"]
    asked = request.headers.get("if-none-match")
    if asked and (asked.strip() == "*" or tag in (t.strip().removeprefix("W/") for t in asked.split(","))):
        return Response(status_code=304, headers={"ETag": tag, "Cache-Control": cache})
    return resp


def create_app(service) -> FastAPI:
    """service: object with .settings, .reader() -> sqlite connection, .wake(), .status_extra(), .activity_status()."""
    s = service.settings
    def share_gate(request: Request):
        """The central guard, before every route: a share key reaches only access.SHARE_ROUTES (with the scope
        each names) and access.PUBLIC_ROUTES. Anything else, including a route added later without a guard of
        its own, is 403 for it. The admin token, no token and a wrong token pass on to the route's own guard."""
        p = caller(request)
        if p is None or p.admin:
            return
        route = request.scope.get("route")
        key = ("GET" if request.method == "HEAD" else request.method, getattr(route, "path", None))
        if key in access.PUBLIC_ROUTES:
            return
        if key == ("GET", "/web/api/photos/{pid}/info"):     # a read, but not one a share key gets
            raise HTTPException(403, "this is a read-only share key: photo details are for the server owner only")
        if key not in access.SHARE_ROUTES:
            raise HTTPException(403, "this is a read-only share key: it can't do that")
        need = access.SHARE_ROUTES[key]
        if need is not None and not p.can(need):
            raise HTTPException(403, f"this share key doesn't include {need!r}")
        if key in access.PHOTO_ROUTES:
            # a second check here, before the route's own: the photo must be one of this key's (web.share_photo)
            web.share_photo(service.reader(), p, request.path_params.get("pid"))

    # No built-in docs pages (Swagger UI, ReDoc): they load their scripts and styles from an outside CDN, which
    # would be a third-party contact the privacy notes don't list. The schema itself is served below, owner only.
    app = FastAPI(title="CheapHunter Forecast", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None, dependencies=[Depends(share_gate)])
    origins = [o.strip().rstrip("/") for o in s.allowed_origins.split(",") if o.strip()]
    if origins:     # off by default
        app.add_middleware(ApiCORS, origins=origins)
    fr = getattr(service, "firstrun", None) or firstrun.FirstRun(s, allow_lan=s.setup_allow_lan)
    service.firstrun = app.state.firstrun = fr
    # outermost last: PeerRecorder -> ProxyHeadersMiddleware (X-Forwarded-For/-Proto from TRUSTED_PROXIES) -> SetupGate
    app.add_middleware(Compress)            # innermost: around the routes' own answers only
    app.add_middleware(SetupGate, fr=fr)
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=s.trusted_proxies)
    app.add_middleware(StorageCORS, origins=origins)
    app.add_middleware(MarkRequest)
    app.add_middleware(PeerRecorder)
    app.add_middleware(BodyLimit)
    app.add_middleware(SameSiteOnly, settings=s)        # a cookie-signed change only from this server's own page
    app.add_middleware(SecurityHeaders)     # on every answer, errors and the setup gate's included
    app.add_middleware(HeadAsGet)           # outermost: a HEAD is checked and answered as its GET, minus the body

    signins = service.app_signin = appsignin.AppSignin(lambda: pairing.get_token(s),
                                                       alive=lambda d: devices.exists(service.reader(), d))
    codes = service.pair_codes = devices.PairCodes()

    def resolve(tok: str) -> access.Principal | None:
        if not tok:
            return None
        # bytes: compare_digest refuses a str with non-ASCII characters (a pasted emoji or curly quote)
        if secrets.compare_digest(tok.encode("utf-8", "surrogateescape"), pairing.get_token(s).encode()):
            return access.ADMIN
        if tok.startswith(devices.PREFIX):          # a device added with a pairing code (devices.py)
            dev = devices.lookup(service.reader(), tok)
            if dev is None:
                return None
            now = db.now_local(s.zone)
            last = service.reader().execute("SELECT last_used_at FROM devices WHERE device_id = ?", (dev,)).fetchone()
            if last is not None and devices.needs_touch(last[0], now):
                with db.no_wait(service.reader()) as c:
                    c.execute("UPDATE devices SET last_used_at = ? WHERE device_id = ?", (now, dev))
            return access.Principal("admin", device=dev)
        p = access.lookup(service.reader(), tok)
        if p is not None:
            now = db.now_local(s.zone)
            last = service.reader().execute("SELECT last_used_at FROM share_keys WHERE key_id = ?",
                                            (p.key_id,)).fetchone()
            if last is not None and access.needs_touch(last[0], now):
                with db.no_wait(service.reader()) as c:
                    c.execute("UPDATE share_keys SET last_used_at = ? WHERE key_id = ?", (now, p.key_id))
        return p

    def caller(request: Request) -> access.Principal | None:
        # X-API-Token works alongside a proxy's username/password (e.g. an NPM Access List), which takes over
        # the Authorization header for HTTP Basic auth. Looked up once per request (share_gate, then the route).
        # The app's Server settings screen signs in with its own session cookie (appsignin.py), used only when no
        # token was sent: never as a header, so it can't stand in for the admin token on the API.
        if not hasattr(request.state, "principal"):
            tok = web.request_token(request)
            p = resolve(tok)
            if p is None and not tok and signins.valid(request.cookies.get(appsignin.COOKIE, "")):
                p = access.ADMIN_APP
            request.state.principal = p
        return request.state.principal

    def principal(request: Request) -> access.Principal:
        p = caller(request)
        if p is None:
            # a share-key holder never saw the word "token": plain words for both cases
            raise HTTPException(401, "That key doesn't work here: check you copied all of it" if web.request_token(request)
                                else "Sign in first: no access key was sent", headers={"WWW-Authenticate": "Bearer"})
        return p

    # Every route but /health depends on exactly one of these. admin: the admin token only. scope(x): the admin
    # token, or a share key given scope x. tests/test_sharing.py fails if a route is reachable with a share key
    # and isn't on its list of share routes.
    def admin(p: access.Principal = Depends(principal)) -> access.Principal:
        if not p.admin:
            raise HTTPException(403, "this is a read-only share key: it can't do that")
        return p

    def scope(name: str):
        def dep(p: access.Principal = Depends(principal)) -> access.Principal:
            if not p.can(name):
                raise HTTPException(403, f"this share key doesn't include {name!r}")
            return p
        return dep

    def con():
        return service.reader()

    v1 = "/api/v1"

    @app.get("/api/openapi.json", dependencies=[Depends(admin)], include_in_schema=False)
    def openapi_schema():
        """The OpenAPI schema, for anyone writing their own client. Admin token only, and no docs page."""
        return app.openapi()

    @app.get(v1 + "/health")
    def health():
        return {"ok": True, "version": __version__, "api_version": API_VERSION, "ui_build": pages.build(), "run": admin_web.RUN}

    @app.get(v1 + "/whoami")
    def whoami(p: access.Principal = Depends(principal)):
        """Which kind of key this is, so a client can show the right screens. The server enforces it anyway."""
        return p.describe()

    @app.get(v1 + "/status", dependencies=[Depends(admin)])
    def status():
        c = con()
        q = queue_counts(c)
        fc = c.execute("SELECT built_at, data_as_of FROM forecasts WHERE selection = '' "
                       "ORDER BY forecast_id DESC LIMIT 1").fetchone()
        # +status: read from the newest time down (photos_ts), not every processed photo (the web app asks every 5 s)
        last = c.execute("SELECT max(ts) FROM photos WHERE +status = 'done' AND ts <= ?",
                         (db.future_cutoff(s.zone),)).fetchone()[0]
        future = db.future_photos(c, s.zone)
        cams = [dict(r) for r in c.execute(
            "SELECT c.camera, c.name, c.property_id, c.clock, c.offset_hours, "
            "count(CASE WHEN p.status = 'done' THEN 1 END) AS photos, "
            "count(CASE WHEN p.status = 'duplicate' THEN 1 END) AS copies, "    # the same file as a photo counted already
            "max(CASE WHEN p.status = 'done' THEN p.ts END) AS last_photo "
            "FROM cameras c LEFT JOIN photos p ON p.camera = c.camera AND p.status IN ('done', 'duplicate') "
            "GROUP BY c.camera")]
        can = service.copies.cameras_deletable(c) if any(x["copies"] for x in cams) else set()
        for x in cams:
            x["copies_deletable"] = x["camera"] in can      # exact copies on a storage the server can write to
            if x["last_photo"] is not None and not db.usable_ts(x["last_photo"]):     # a date no camera has: the newest real one
                x["last_photo"] = c.execute("SELECT max(ts) FROM photos WHERE camera = ? AND status = 'done' AND " + db.TS_OK,
                                            (x["camera"],)).fetchone()[0]
        # weather works when every property with cameras has its own location or the server default to fall back on
        # (admin only, so every property is in scope and its name may be listed)
        missing = places.missing_locations(c, s)
        return {"version": __version__, "api_version": API_VERSION, "data_as_of": last,
                "future_photos": future, "future_note": db.future_note(future),
                "odd_times": service.odd_notice(), "fixes_to_check": db.fixes_notice(c),
                "forecast_built_at": fc["built_at"] if fc else None,
                "queue": {"pending": q.get("queued", 0), "done": q.get("done", 0), "errors": q.get("error", 0),
                          "duplicates": q.get("duplicate", 0)},
                "cameras": cams, "location_set": not missing,
                "properties_without_location": missing, **service.status_extra(),
                "waiting_for_camera": pipeline.waiting_for_camera(c),
                "fingerprints": hashfill.progress(c, service.storages.skip()),
                "photo_total": sum(q.values()), "job_history": jobhistory.recent(c),
                "activity": service.activity_status(q)}

    @app.post(v1 + "/status/fixes-to-check/seen", dependencies=[Depends(admin)])
    def fixes_seen(body: FixesSeen):
        """The owner looked at these photos (db.fixes_notice): off the list. Ones that came since stay on it."""
        with service.writer() as c:
            db.set_fixes_to_check(c, [x for x in db.fixes_to_check(c) if x not in set(body.photo_ids)])
            return {"fixes_to_check": db.fixes_notice(c)}

    @app.post(v1 + "/status/odd-times/seen", dependencies=[Depends(admin)])
    def odd_times_seen():
        """The owner closed the notice about photos with a date no camera has: said again only if there are more."""
        with service.writer() as c:
            odd = db.odd_photos(c)
            db.set_meta(c, db.ODD_SEEN_META, odd["photos"] if odd else 0)
        return {"odd_times": service.odd_notice()}

    # ---------------------------------------------------------------- camera selections
    def csv(v: str | None) -> list[str]:
        return [x.strip() for x in (v or "").split(",") if x.strip()]

    def pick(p: access.Principal, cameras: str | None, properties: str | None) -> list[str] | None:
        """The cameras a request selects (see places.resolve); None: every camera."""
        try:
            props = [int(x) for x in csv(properties)]
        except ValueError:
            raise HTTPException(422, "properties are numbers, comma-separated")
        try:
            return places.resolve(con(), csv(cameras), props, p.allowed(con()))
        except (LookupError, PermissionError) as e:
            if p.limited:   # a key learns nothing about cameras it can't see, not even whether they exist (web.py too)
                raise HTTPException(403, "this share key can't see that camera or property") from None
            raise HTTPException(404 if isinstance(e, LookupError) else 403, str(e)) from None

    SEL_DOC = {"cameras": Query(None, description="camera ids, comma-separated"),
               "properties": Query(None, description="property ids, comma-separated; adds all their cameras")}

    @app.get(v1 + "/forecast")
    def get_forecast(animal: str | None = None, days: int = Query(7, ge=1, le=16),
                     cameras: str | None = SEL_DOC["cameras"], properties: str | None = SEL_DOC["properties"],
                     p: access.Principal = Depends(scope("forecast"))):
        """Forecast for a camera selection: every camera the key can see by default. The top level describes the
        first property in the selection (the only one, usually); properties[] has each one's hours and windows,
        and each animal's windows are the best sits across all of them."""
        sel = pick(p, cameras, properties)
        # a key whose cameras have all moved away sees nothing (never the every-camera forecast, whose key is '')
        fc = forecast.get(con(), s, sel) if sel != [] else forecast.build(con(), s, [])
        if fc is None:
            return {"status": "building", "animals": {}, "hours": [], "properties": []}
        hours = fc.get("hours") or next((q["hours"] for q in fc.get("properties", []) if q["hours"]), [])
        if hours:
            first = datetime.fromisoformat(hours[0]["ts"]).replace(hour=0)
            cut = (first + timedelta(days=days)).isoformat()
            for blk in [fc, *fc.get("properties", [])]:
                blk["hours"] = [h for h in blk["hours"] if h["ts"] < cut]
                for a in blk["animals"].values():
                    a["hours"] = [h for h in a.get("hours", []) if h["ts"] < cut]
                    a["windows"] = [w for w in a["windows"] if w["start"] < cut]
        for blk in [fc, *fc.get("properties", []), {"animals": fc.get("skipped") or {}}]:
            for a in blk["animals"].values():
                odds.trim(a, days)
        if animal:
            if animal not in fc["animals"]:
                raise HTTPException(404, f"no forecast for {animal}: pick {words(sorted(fc['animals']))}")
            fc["animals"] = {animal: fc["animals"][animal]}
            for q in fc.get("properties", []):
                q["animals"] = {k: v for k, v in q["animals"].items() if k == animal}
        # JSON values only (it is stored as JSON): sent without a pass over every value (about 1 MB for a year)
        fc = forecast.for_owner(fc) if p.admin else forecast.for_guest(fc, p.can("activity"))
        return Response(web.json_body(fc), media_type="application/json")

    @app.get(v1 + "/properties")
    def get_properties(p: access.Principal = Depends(principal)):
        """Properties and their cameras that this key can see. Notes and the properties' locations are for the admin
        only; a camera's place also for a Privileged key with Camera places."""
        c = con()
        allowed = p.allowed(c)
        cams = defaultdict(list)
        for r in c.execute("SELECT camera, property_id, name, lat, lon, facing, fov, range_m, is_default FROM cameras "
                           "ORDER BY name"):
            if allowed is None or r["camera"] in allowed:
                cams[r["property_id"]].append({"camera": r["camera"], "name": r["name"],
                                               **({k: r[k] for k in web.PLACE} if p.can("places") else {}),
                                               **({"default": bool(r["is_default"])} if p.admin else {})})
        out = []
        for pl in places.places(c, s).values():
            if not p.admin and not cams.get(pl.property_id):
                continue
            d = {"property_id": pl.property_id, "name": pl.name, "cameras": cams.get(pl.property_id, [])}
            if p.admin:
                r = c.execute("SELECT note, lat, lon, rut_peak, rut_source, rut_preset, rut_region FROM properties "
                              "WHERE property_id = ?", (pl.property_id,)).fetchone()
                d.update(note=r["note"], lat=r["lat"], lon=r["lon"], rut_peak=r["rut_peak"], rut=rut_out(r, pl),
                         default=pl.property_id == places.DEFAULT_PROPERTY,
                         location_from=pl.source)        # own, default (the server's), cameras or null (none to use)
                d["delete_blocked"] = why_not_delete(c, pl.property_id)
            out.append(d)
        return out

    @app.post(v1 + "/properties", dependencies=[Depends(admin)], status_code=201)
    def add_property(body: PropertyNew):
        loc = latlon(body.lat, body.lon, required=True)
        with service.writer() as c:
            pid = c.execute("INSERT INTO properties (name, note, lat, lon, created_at) VALUES (?, ?, ?, ?, ?)",
                            (body.name.strip(), body.note, *loc, db.now_local(s.zone))).lastrowid
            c.execute("INSERT OR IGNORE INTO feeders (property_id) VALUES (?)", (pid,))
            rut.apply(c, pid)                 # its typical rut date, from the table built into the server
        service.request_forecast()
        return property_out(pid)

    @app.patch(v1 + "/properties/{property_id}", dependencies=[Depends(admin)])
    def patch_property(property_id: int, body: PropertyPatch):
        got = body.model_fields_set
        with service.writer() as c:
            if not c.execute("SELECT 1 FROM properties WHERE property_id = ?", (property_id,)).fetchone():
                raise HTTPException(404, "no such property")
            if body.name is not None:
                c.execute("UPDATE properties SET name = ? WHERE property_id = ?", (body.name.strip(), property_id))
            if body.note is not None:
                c.execute("UPDATE properties SET note = ? WHERE property_id = ?", (body.note, property_id))
            if body.rut_reset and body.rut_peak is not None:
                raise HTTPException(422, "Send a new rut date or rut_reset, not both.")
            before = c.execute("SELECT rut_peak FROM properties WHERE property_id = ?", (property_id,)).fetchone()[0]
            if {"lat", "lon"} & got:
                c.execute("UPDATE properties SET lat = ?, lon = ? WHERE property_id = ?",
                          (*latlon(body.lat, body.lon, required=True), property_id))
                cams = [r[0] for r in c.execute("SELECT camera FROM cameras WHERE property_id = ?", (property_id,))]
                pipeline.relight(c, s, cams)
                rut.apply(c, property_id)     # the typical date for the new spot (the owner's own date stays)
            if body.rut_peak:                 # the owner's own date
                c.execute("UPDATE properties SET rut_peak = ?, rut_source = 'manual' WHERE property_id = ?",
                          (body.rut_peak, property_id))
            if body.rut_reset or body.rut_peak == "":   # back to the typical date for where it is (none there: no date)
                c.execute("UPDATE properties SET rut_source = '' WHERE property_id = ?", (property_id,))
                rut.apply(c, property_id)
            moved = c.execute("SELECT rut_peak FROM properties WHERE property_id = ?",
                              (property_id,)).fetchone()[0] != before
        if {"lat", "lon"} & got or moved:
            # new sun times and weather, or a new rut date: the forecast now (it says "Checking…") and its self-check
            service.setup_changed()
        else:
            service.request_forecast()
        return property_out(property_id)

    @app.delete(v1 + "/properties/{property_id}", dependencies=[Depends(admin)], status_code=204)
    def del_property(property_id: int):
        with service.writer() as c:
            if not c.execute("SELECT 1 FROM properties WHERE property_id = ?", (property_id,)).fetchone():
                raise HTTPException(404, "no such property")
            why = why_not_delete(c, property_id)
            if why:
                raise HTTPException(409, why)
            c.execute("DELETE FROM refills WHERE property_id = ?", (property_id,))
            c.execute("DELETE FROM feeder_log WHERE property_id = ?", (property_id,))
            c.execute("DELETE FROM issued WHERE property_id = ?", (property_id,))
            c.execute("DELETE FROM feeders WHERE property_id = ?", (property_id,))
            c.execute("DELETE FROM properties WHERE property_id = ?", (property_id,))
        service.request_forecast()

    def latlon(lat, lon, required: bool = False) -> tuple:
        if required and lat is None and lon is None:
            raise HTTPException(422, "Every property needs its location: sunrise, sunset, the weather and the "
                                     "typical rut date come from it. Give its latitude and longitude.")
        if (lat is None) != (lon is None):
            raise HTTPException(422, "Give both the latitude and the longitude." if required
                                else "give both latitude and longitude, or neither")
        if lat == 0 and lon == 0:
            # what an empty GPS or a blank form gives (Settings refuses it too)
            raise HTTPException(422, "0, 0 is in the ocean, not a hunting spot. Give the property's latitude and "
                                     "longitude." if required else
                                "0, 0 is in the ocean, not where your cameras are. Type your spot's numbers, "
                                "or press and hold it in a maps app to copy them.")
        return lat, lon

    def why_not_delete(c, pid: int) -> str | None:
        """Why this property can't be deleted now, or None. The web app shows it on the Delete button up front."""
        if pid == places.DEFAULT_PROPERTY:
            return "the first property can't be deleted: new cameras land there. Rename it instead."
        if c.execute("SELECT 1 FROM cameras WHERE property_id = ?", (pid,)).fetchone():
            return "move this property's cameras to another property first"
        users = [k["label"] for k in access.list_keys(c) if pid in (k["properties"] or [])]
        if users:   # removing it could leave a key with no limit, which would mean every camera
            return f"share key(s) {', '.join(users)} use this property: edit or revoke them first"
        return None

    def property_out(pid: int) -> dict:
        r = con().execute("SELECT property_id, name, note, lat, lon, rut_peak, rut_source, rut_preset, rut_region "
                          "FROM properties WHERE property_id = ?", (pid,)).fetchone()
        d = {k: r[k] for k in ("property_id", "name", "note", "lat", "lon", "rut_peak")}
        return {**d, "rut": rut_out(r, places.place_of(con(), s, pid)), "default": pid == places.DEFAULT_PROPERTY}

    def rut_out(r, pl) -> dict:
        """The property's rut date for the Properties card (rut.info), with the server-wide date it falls back to
        when it has none of its own ("": none either)."""
        return {**rut.info(r), "fallback": fcmodel.md_text(s.rut_peak)}

    def need_property(c, pid: int):
        if not c.execute("SELECT 1 FROM properties WHERE property_id = ?", (pid,)).fetchone():
            raise HTTPException(404, "no such property")

    # ---------------------------------------------------------------- activity
    @app.get(v1 + "/visits")
    def visits(frm: str | None = Query(None, alias="from", pattern=ISO_RE), to: str | None = Query(None, pattern=ISO_RE),
               camera: str | None = None, cameras: str | None = SEL_DOC["cameras"],
               properties: str | None = SEL_DOC["properties"], limit: int = Query(500, ge=1, le=5000),
               p: access.Principal = Depends(scope("activity"))):
        check_dates(**{"from": frm, "to": to})
        sel = pick(p, ",".join(filter(None, [camera, cameras])) or None, properties)
        if sel == []:       # a key with no cameras left sees no visits
            return []
        where, args = ["1 = 1"], []
        if frm:
            where.append("start_ts >= ?"); args.append(frm)
        if to:
            where.append("start_ts < ?"); args.append(to)
        if sel is not None:
            # only visits seen entirely by selected cameras: a visit's counts mix every camera that saw it
            for cam in set(places.camera_props(con())) - set(sel):
                where.append("instr(',' || cameras || ',', ',' || ? || ',') = 0"); args.append(cam)
            if camera:
                where.append("instr(',' || cameras || ',', ',' || ? || ',') > 0"); args.append(camera)
        part = p.can("photos") and p.held_back
        if part:            # a share key with photos: only visits with a photo it may open (visits_as_seen)
            where.append("EXISTS (SELECT 1 FROM sightings s JOIN photos p USING (photo_id) WHERE "
                         f"s.visit_id = visits.visit_id AND {web.OPEN_PHOTO})"); args.extend(web.OPEN_ARGS)
        rows = con().execute("SELECT visit_id, property_id, start_ts, end_ts, photos, animals_max, bucks, does, cameras, "
                             f"best_photo_id FROM visits WHERE {' AND '.join(where)} ORDER BY start_ts DESC LIMIT ?",
                             (*args, limit)).fetchall()
        rows = [dict(r) for r in rows]
        if part:
            rows = visits_as_seen(rows)
        out = []
        for r in rows:
            d = {**r, "animals_max": json.loads(r["animals_max"]), "cameras": r["cameras"].split(",")}
            bp = d.pop("best_photo_id")
            if p.can("photos"):
                d["photo_id"] = bp
            else:                      # no photos, and no count of them
                del d["photos"]
            out.append(d)
        return out

    def visits_as_seen(rows: list[dict]) -> list[dict]:
        """Visits for a share key with photos: one with a photo held back from it (a person or a vehicle in it) is
        worked out again from the others, so nothing in it says there is one more: not its times, animals or count."""
        out = []
        for i in range(0, len(rows), 500):
            part = rows[i:i + 500]
            q = ",".join("?" * len(part))
            hidden = {r[0] for r in con().execute(
                f"SELECT DISTINCT s.visit_id FROM sightings s JOIN photos p USING (photo_id) WHERE s.visit_id IN ({q}) "
                f"AND NOT ({web.OPEN_PHOTO})", (*(r["visit_id"] for r in part), *web.OPEN_ARGS))}
            for r in part:
                if r["visit_id"] in hidden:
                    seen = con().execute(
                        "SELECT s.photo_id, s.ts, s.camera, s.label, s.count, s.score FROM sightings s JOIN photos p "
                        f"USING (photo_id) WHERE s.visit_id = ? AND {web.OPEN_PHOTO} ORDER BY s.ts, s.photo_id, s.sighting_id",
                        (r["visit_id"], *web.OPEN_ARGS)).fetchall()
                    if not seen:       # held back a moment ago
                        continue
                    r |= pipeline.visit_values(seen)
                out.append(r)
        return sorted(out, key=lambda r: r["start_ts"], reverse=True)

    @app.get(v1 + "/sightings")
    def sightings(frm: str | None = Query(None, alias="from", pattern=ISO_RE),
                  to: str | None = Query(None, pattern=ISO_RE), camera: str | None = None,
                  cameras: str | None = SEL_DOC["cameras"], properties: str | None = SEL_DOC["properties"],
                  label: str | None = None, limit: int = Query(1000, ge=1, le=10000),
                  p: access.Principal = Depends(scope("activity"))):
        check_dates(**{"from": frm, "to": to})
        sel = pick(p, ",".join(filter(None, [camera, cameras])) or None, properties)
        where, args = ["1 = 1"], []
        for cond, val in (("s.ts >= ?", frm), ("s.ts < ?", to), ("s.label = ?", label)):
            if val:
                where.append(cond); args.append(val)
        if sel is not None:
            where.append(f"s.camera IN ({','.join('?' * len(sel))})" if sel else "0"); args.extend(sel)
        if p.can("photos") and p.held_back:     # one in a photo held back from this key isn't listed: it would say there is one
            where.append(f"EXISTS (SELECT 1 FROM photos p WHERE p.photo_id = s.photo_id AND {web.OPEN_PHOTO})")
            args.extend(web.OPEN_ARGS)
        rows = con().execute(
            "SELECT s.sighting_id, s.visit_id, s.ts, s.camera, s.label, s.count, s.confidence, s.id_source, "
            f"s.light, s.moon, s.photo_id FROM sightings s WHERE {' AND '.join(where)} ORDER BY s.ts DESC LIMIT ?",
            (*args, limit)).fetchall()
        # each sighting gets the recorded weather at its own property's location
        pls, cp = places.places(con(), s), places.camera_props(con())
        # only the hours these rows fall in (by the primary key), not every recorded hour of each point
        need: dict[str, set[str]] = {}
        for r in rows:
            pt = pls[cp.get(r["camera"], 1)].point
            if pt is not None:
                need.setdefault(pt, set()).add(r["ts"][:13] + ":00")
        wx = {}
        for pt, hours in need.items():
            hours = sorted(hours)
            for i in range(0, len(hours), 500):
                part = hours[i:i + 500]
                for w in con().execute("SELECT ts, temp_f, pressure_hpa, wind_mph, precip_in, cloud_pct FROM "
                                       f"weather_hourly WHERE point = ? AND ts IN ({','.join('?' * len(part))})",
                                       (pt, *part)):
                    wx[pt, w["ts"]] = w
        out = []
        for r in rows:
            d = dict(r)
            pid = d.pop("photo_id")
            if p.can("photos"):
                d["photo_id"] = pid
            w = wx.get((pls[cp.get(r["camera"], 1)].point, r["ts"][:13] + ":00"))
            d.update(air_temp_f=w and w["temp_f"], wind_mph=w and w["wind_mph"], precip_in=w and w["precip_in"],
                     cloud_pct=w and w["cloud_pct"],
                     pressure_inhg=None if not w or w["pressure_hpa"] is None else round(w["pressure_hpa"] * 0.02953, 2))
            out.append(d)
        return out

    # ---------------------------------------------------------------- cameras, refills, feeders (admin)
    CAM_COLS = "camera, name, note, clock, offset_hours, property_id, lat, lon, facing, fov, range_m, " \
               + views.VIEW_SQL + ", is_default"

    def regroup_views():
        """Cameras that watch the same spot count as one (views.py): the forecast is built again, and its self-check
        runs again on the new counts (the season log follows on its own: its cache key has the cameras' settings)."""
        service.setup_changed()

    def cam_out(r) -> dict:
        d = dict(r)
        g = d.pop("view_group")
        d["default"] = bool(d.pop("is_default"))
        d["view"] = "auto" if g is None else "own" if g == views.OWN else "hand"
        return d

    @app.get(v1 + "/cameras", dependencies=[Depends(admin)])
    def get_cameras():
        return [cam_out(r) for r in con().execute(f"SELECT {CAM_COLS} FROM cameras")]

    @app.get(v1 + "/camera-views", dependencies=[Depends(admin)])
    def camera_views():
        """Which cameras watch the same spot: groups worked out from the map (location, facing, field of view and
        range) or set by hand, and each camera's setting. Admin only: it comes from the cameras' locations."""
        return views.summary(con())

    @app.put(v1 + "/cameras/{camera}/view", dependencies=[Depends(admin)])
    def put_camera_view(camera: str, body: CameraView):
        """Set "Same view as…" for a camera; a setting by hand always wins over the map. Returns the groups."""
        with service.writer() as c:
            before = views.camera_groups(c)
            try:
                if body.view == "same" and isinstance(body.with_, list):
                    views.set_group(c, camera, body.with_)
                else:
                    views.set_view(c, camera, body.view, body.with_ if isinstance(body.with_, str) else None)
            except LookupError as e:
                raise HTTPException(404, "no such camera" + (f": {e.args[0]}" if e.args and e.args[0] != camera else ""))
            except ValueError as e:
                raise HTTPException(422, str(e))
            regrouped = views.camera_groups(c) != before
        if regrouped:
            regroup_views()
        return views.summary(con())

    @app.patch(v1 + "/cameras/{camera}", dependencies=[Depends(admin)])
    def patch_camera(camera: str, body: CameraPatch):
        changes = body.model_dump(exclude_none=True, exclude={"property_id", "lat", "lon", "facing", "fov", "range_m",
                                                                   "default"})
        got = body.model_fields_set
        with service.writer() as c:
            cur = c.execute("SELECT name, clock, offset_hours FROM cameras WHERE camera = ?", (camera,)).fetchone()
            if cur is None:
                raise HTTPException(404, "no such camera")
            before = views.camera_groups(c) if {"lat", "lon", "facing", "fov", "range_m"} & got else None
            was = c.execute("SELECT lat, lon, facing, fov FROM cameras WHERE camera = ?", (camera,)).fetchone()
            # a property without a location of its own (and no server default) uses its cameras' spots
            spots = places.locations(c, s) if {"lat", "lon"} & got else None
            moved = False
            # the web form always sends the name, clock and offset: only a real change updates the photo times, or
            # makes the name the owner's
            changes = {k: v for k, v in changes.items() if k not in cur.keys() or v != cur[k]}
            for k, v in changes.items():
                c.execute(f"UPDATE cameras SET {k} = ? WHERE camera = ?", (v, camera))
            if "name" in changes:     # the owner's name: it stays when the camera's folder is renamed
                c.execute("UPDATE cameras SET name_set = 1 WHERE camera = ?", (camera,))
            if {"lat", "lon"} & got:
                c.execute("UPDATE cameras SET lat = ?, lon = ? WHERE camera = ?", (*latlon(body.lat, body.lon), camera))
            moved = spots is not None and service.relight_moved(c, spots)
            for k in ("facing", "fov", "range_m"):   # null clears; the view groups follow (views.py)
                if k in got:
                    c.execute(f"UPDATE cameras SET {k} = ? WHERE camera = ?", (getattr(body, k), camera))
            if body.default is not None:
                if body.default:
                    c.execute("UPDATE cameras SET is_default = 0 WHERE is_default = 1 AND camera != ?", (camera,))
                c.execute("UPDATE cameras SET is_default = ? WHERE camera = ?", (int(body.default), camera))
            if statics.view_changed(was, c.execute(
                    "SELECT lat, lon, facing, fov FROM cameras WHERE camera = ?", (camera,)).fetchone()):
                statics.end_camera(c, s, camera)      # what stood in its view before isn't there now
            regrouped = before is not None and views.camera_groups(c) != before
            if body.property_id is not None:
                need_property(c, body.property_id)
                if places.property_of_camera(c, camera) != body.property_id:
                    pipeline.move_camera(c, camera, body.property_id, s)
                    statics.end_camera(c, s, camera)
                    moved = True              # its hours are fitted with another property's now
            retime = bool({"clock", "offset_hours"} & changes.keys())
            if retime:
                # photo times depend on the clock setting: worked out again from the stored camera times on the
                # worker thread, with the sightings, visits and forecast (no photo is processed again)
                service.request_retime(c, [camera])
        if retime:
            service.retime_soon()
        if regrouped:                 # which cameras watch the same spot changed: they're counted again
            regroup_views()
        if moved and not regrouped:   # (regroup_views has asked for both)
            service.setup_changed()
        service.wake()
        return cam_out(con().execute(f"SELECT {CAM_COLS} FROM cameras WHERE camera = ?", (camera,)).fetchone())

    @app.get(v1 + "/coverage")
    def get_coverage(property: int | None = Query(None, description="one property; default all"),
                     camera: str | None = Query(None, max_length=200, description="one camera; default all"),
                     cameras: str | None = SEL_DOC["cameras"], properties: str | None = SEL_DOC["properties"],
                     p: access.Principal = Depends(admin)):
        """Which hours each camera and each property was watched, the gaps and why, what the owner logged about the cameras
        and the feeder's settings over time (coverage.py). property and camera narrow it (nothing on both, or an unknown one: an
        empty answer); cameras and properties pick several, as for the forecast (an unknown one: 404)."""
        c, picked = con(), pick(p, cameras, properties)
        sel = {k for k, q in places.camera_props(c).items() if property in (None, q) and camera in (None, k) and (picked is None or k in picked)}
        return coverage.build(c, s, sel)

    @app.get(v1 + "/activity", dependencies=[Depends(admin)])
    def get_activity(animal: str = Query("deer_all", max_length=100), property: int | None = Query(None, description="one property"),
                     camera: str | None = Query(None, max_length=200), spot: str | None = Query(None, max_length=300)):
        """When an animal came, from the photos: by hour, day and week, camera and spot, beside the hours a camera watched
        (activity.py). 404 for an animal, property, camera or spot that isn't there."""
        try:
            return activity.build(con(), s, animal, property, camera, spot)
        except LookupError as e:
            raise HTTPException(404, e.args[0])

    @app.get(v1 + "/forecast/check", dependencies=[Depends(admin)])
    def forecast_check():
        """How good the forecast is on the owner's own photos: next to plain guesses, and as it was given (forecast.check_report)."""
        return forecast.check_report(con())

    @app.get(v1 + "/admin/audit-export", dependencies=[Depends(admin)])
    def audit_export():
        """The history without anything private, as a small SQLite file (auditfile.py). Made on request, kept nowhere."""
        d = Path(tempfile.mkdtemp(prefix="audit-", dir=s.data_dir))
        drop = lambda: shutil.rmtree(d, ignore_errors=True)
        try:
            auditfile.write(con(), d / "a.db", s)
        except BaseException:
            drop()
            raise
        name = f"cheaphunter-forecast-history-{clock.now(s.zone):%Y-%m-%d}.db"
        return FileResponse(d / "a.db", filename=name, media_type="application/vnd.sqlite3", background=BackgroundTask(drop),
                            headers={"Cache-Control": "no-store"})

    @app.get(v1 + "/refills", dependencies=[Depends(admin)])
    def refills(property: int | None = Query(None, description="one property; default all")):
        q, args = "SELECT refill_id, property_id, ts, note, camera, kind FROM refills", ()
        if property is not None:
            q, args = q + " WHERE property_id = ?", (property,)
        return [dict(r) for r in con().execute(q + " ORDER BY ts DESC", args)]

    @app.post(v1 + "/refills", dependencies=[Depends(admin)], status_code=201)
    def add_refill(body: Refill):
        pid = body.property_id
        if body.kind in events.KINDS and body.camera is None:
            raise HTTPException(422, "pick the camera you took down" if body.kind == fcmodel.TAKEN_DOWN else "pick the camera")
        # a visit hasn't happened yet when it's dated after now (a day of slack for clocks and time zones): a
        # typo'd year would count as "people were just there" for years, and a taken-down one would end the wait
        # for that camera's card for good (never believed if it's stored anyway: fcmodel.taken_down)
        if body.ts > db.future_cutoff(service.settings.zone):
            raise HTTPException(422, "That date is in the future, so the camera can’t have been taken down then. "
                                     "Check the year." if body.kind == fcmodel.TAKEN_DOWN else
                                "That date is in the future. A visit is logged once it has happened: check the year.")
        with service.writer() as c:
            if body.camera is not None:
                row = c.execute("SELECT property_id FROM cameras WHERE camera = ?", (body.camera,)).fetchone()
                if not row:
                    raise HTTPException(404, "no such camera")
                if "property_id" in body.model_fields_set and body.property_id != row[0]:
                    raise HTTPException(422, "that camera is on another property")
                pid = row[0]
            need_property(c, pid)
            rid = c.execute("INSERT INTO refills (property_id, ts, note, camera, kind) VALUES (?, ?, ?, ?, ?)",
                            (pid, body.ts, body.note, body.camera, body.kind)).lastrowid
        if body.kind in events.KINDS:
            service.setup_changed()       # the hours it watched, and whether it's waited for: built and checked again now
        else:
            service.request_forecast()
        return {"refill_id": rid, "property_id": pid, "ts": body.ts, "note": body.note, "camera": body.camera,
                "kind": body.kind}

    @app.delete(v1 + "/refills/{refill_id}", dependencies=[Depends(admin)], status_code=204)
    def del_refill(refill_id: int):
        with service.writer() as c:
            row = c.execute("SELECT kind FROM refills WHERE refill_id = ?", (refill_id,)).fetchone()
            c.execute("DELETE FROM refills WHERE refill_id = ?", (refill_id,))
        if row and row[0] in events.KINDS:
            service.setup_changed()       # as if it hadn't happened
        else:
            service.request_forecast()

    @app.get(v1 + "/feeder", dependencies=[Depends(admin)])
    def get_feeder(property: int = Query(places.DEFAULT_PROPERTY)):
        r = con().execute("SELECT enabled, since, times, seconds FROM feeders WHERE property_id = ?",
                          (property,)).fetchone()
        if r is None:
            raise HTTPException(404, "no such property")
        return {"property_id": property, "enabled": bool(r["enabled"]), "since": r["since"],
                "times": json.loads(r["times"]), "seconds": r["seconds"]}

    @app.put(v1 + "/feeder", dependencies=[Depends(admin)])
    def put_feeder(body: Feeder, property: int = Query(places.DEFAULT_PROPERTY)):
        with service.writer() as c:
            need_property(c, property)
            now = db.now_local(s.zone)
            events.log_feeder(c, property, now, before=True)          # what it was, for one set before changes were kept
            c.execute("INSERT INTO feeders (property_id, enabled, since, times, seconds) VALUES (?, ?, ?, ?, ?) "
                      "ON CONFLICT(property_id) DO UPDATE SET enabled = excluded.enabled, since = excluded.since, "
                      "times = excluded.times, seconds = excluded.seconds",
                      (property, int(body.enabled), body.since, json.dumps(body.times), body.seconds))
            events.log_feeder(c, property, now)
        service.setup_changed()             # the forecast assumes feed is always out once a feeder is in
        return {"property_id": property, **body.model_dump()}

    # ---------------------------------------------------------------- share keys (admin only)
    def share_out(row: dict, token: str | None = None) -> dict:
        out = dict(row)
        if token:   # only when the key is made: it isn't stored, so it can't be shown again
            try:    # no pairing (QR code) without a usable PUBLIC_URL; the key itself still works
                p = pairing.payload(s, token=token, role="share")
            except pairing.PairingError as e:
                out.update(token=token, pairing=None, qr_svg=None, pairing_error=str(e), pairing_warning=None)
            else:   # plain http still pairs, with a warning (the app asks before using http)
                out.update(token=token, pairing=p, qr_svg=web.qr_svg(json.dumps(p, separators=(",", ":"))),
                           pairing_error=None, pairing_warning=pairing.url_warning(s.public_url))
        return out

    @app.get(v1 + "/share-keys", dependencies=[Depends(admin)])
    def list_share_keys():
        c = con()
        return {"scopes": access.SCOPES, "keys": access.list_keys(c), "activity_notice": access.ACTIVITY_NOTICE,
                "tiers": access.describe_tiers(), "people_notice": access.PEOPLE_NOTICE, "relations": access.RELATIONS,
                "privileged_note": access.PRIVILEGED_NOTE, "privileged_accepted": access.privileged_ack(c),
                "photos_disclaimer": access.PHOTOS_DISCLAIMER, "photos_accepted": access.photos_ack(c)}

    @app.post(v1 + "/share-keys/sharing-note", dependencies=[Depends(admin)])
    def accept_photos(body: PhotosAck):
        """The owner accepts the photos note once for this server: photos become a plain checkbox on every key."""
        if not access.accepted(body.model_dump()):
            raise HTTPException(422, access.NOT_ACCEPTED)
        with service.writer() as c:
            ack = access.photos_ack(c) or access.accept_photos(c, db.now_local(s.zone), body.version)
        return {"photos_accepted": ack}

    def ack(body) -> dict:
        return {k: v.model_dump() if (v := getattr(body, k)) else None for k in ("photos_ack", "privileged_ack")}

    @app.post(v1 + "/share-keys", dependencies=[Depends(admin)], status_code=201)
    def create_share_key(body: ShareKeyNew):
        try:
            with service.writer() as c:
                access.check_places_said(c, body.tier, bool({"properties", "cameras"} & body.model_fields_set))
                row, token = access.create(c, body.label, body.scopes, db.now_local(s.zone), body.properties,
                                           body.cameras, tier=body.tier, relation=body.relation, **ack(body))
        except ValueError as e:
            raise HTTPException(422, str(e))
        return share_out(row, token)

    @app.patch(v1 + "/share-keys/{key_id}", dependencies=[Depends(admin)])
    def patch_share_key(key_id: int, body: ShareKeyPatch):
        kw = {"label": body.label, "relation": body.relation, "tier": body.tier, "scopes": body.scopes, **ack(body), "now": db.now_local(s.zone)}
        for k in ("properties", "cameras"):
            if k in body.model_fields_set:
                kw[k] = getattr(body, k)
        try:
            with service.writer() as c:
                row = access.update(c, key_id, **kw)
        except ValueError as e:
            raise HTTPException(422, str(e))
        if row is None:
            raise HTTPException(404, "no such share key")
        return share_out(row)

    @app.delete(v1 + "/share-keys/{key_id}", dependencies=[Depends(admin)], status_code=204)
    def delete_share_key(key_id: int):
        with service.writer() as c:
            if not access.delete(c, key_id):
                raise HTTPException(404, "no such share key")

    @app.post(v1 + "/share-keys/{key_id}/revoke", dependencies=[Depends(admin)])
    def revoke_share_key(key_id: int):
        with service.writer() as c:
            row = access.revoke(c, key_id, db.now_local(s.zone))
        if row is None:
            raise HTTPException(404, "no such share key")
        return share_out(row)

    @app.post(v1 + "/share-keys/{key_id}/restore", dependencies=[Depends(admin)])
    def restore_share_key(key_id: int):
        with service.writer() as c:
            row = access.restore(c, key_id)
        if row is None:
            raise HTTPException(404, "no such share key")
        return share_out(row)

    @app.post(v1 + "/share-keys/{key_id}/rotate", dependencies=[Depends(admin)])
    def rotate_share_key(key_id: int):
        try:
            with service.writer() as c:
                got = access.rotate(c, key_id)
        except access.Revoked as e:
            raise HTTPException(409, str(e))
        if got is None:
            raise HTTPException(404, "no such share key")
        return share_out(*got)

    # The CheapHunter app's Server settings screen (appsignin.py): a one-time code for its web view, never the token
    @app.post(v1 + "/admin/web-signin", dependencies=[Depends(admin)])
    def web_signin(request: Request):
        """A one-time code (60 s, single use) that signs the app's web view in to Settings: POST it as `code` to
        /app-signin. Admin token only, sent in a header (not the web app's cookie, not an app session)."""
        if not web.header_token(request):
            raise HTTPException(403, "send the admin token in the Authorization header")
        try:
            code = signins.mint(caller(request).device)
        except appsignin.RateLimited as e:
            raise HTTPException(429, str(e), headers={"Retry-After": str(int(e.wait) + 1)})
        return JSONResponse({"code": code, "expires_in": appsignin.CODE_TTL, "path": "/app-signin"},
                            headers={"Cache-Control": "no-store"})

    @app.delete(v1 + "/admin/web-signin", dependencies=[Depends(admin)])
    def web_signout():
        """End every app session and any unused code (the app closing its screen, unpairing, pairing again)."""
        return {"ended": signins.end_all()}

    # Check for new versions (updates.py), for the CheapHunter app's switch: the setting update_check, as in the web
    # app's Settings → Status → Updates. Admin only. Nothing is contacted while it's off.
    @app.get(v1 + "/admin/update-check", dependencies=[Depends(admin)])
    def get_update_check():
        return {"version": __version__, **service.updates.status()}

    @app.put(v1 + "/admin/update-check", dependencies=[Depends(admin)])
    def put_update_check(body: UpdateCheck):
        service.update_settings({"update_check": body.enabled})
        return {"version": __version__, **service.updates.status()}

    # Add another device (devices.py): the new device swaps the owner's one-time pairing code for its own device key
    @app.post(v1 + "/pair/redeem")
    def pair_redeem(body: Redeem, request: Request):
        """Swap a pairing code (Settings → Connect your phone → Connect a phone or tablet; once, within 10 minutes) for this
        device's own admin key. No token needed. Wrong codes are limited for the whole server (429 past that)."""
        no_store = {"Cache-Control": "no-store"}
        try:
            with db.transaction(service.reader()) as c:   # the lock first: a busy database never uses up the code
                try:
                    ok = codes.redeem(body.code)
                except devices.RateLimited as e:
                    raise HTTPException(429, str(e), headers={"Retry-After": str(int(e.wait) + 1), **no_store})
                if not ok:
                    raise HTTPException(400, devices.BAD_CODE, headers=no_store)
                dev, token = devices.create(c, devices.device_label(body.name or "CheapHunter app",
                                                                    request.headers.get("user-agent", "")),
                                            db.now_local(s.zone))
        except devices.TooMany as e:
            raise HTTPException(409, str(e), headers=no_store)
        return JSONResponse({"token": token, "role": "admin", "device_id": dev}, headers=no_store)

    @app.delete(v1 + "/pair")
    def pair_forget(who: access.Principal = Depends(admin)):
        """A device added with a pairing code forgets itself (the app disconnecting): its key stops working. The
        admin key itself is left alone (204 either way)."""
        if who.device is not None:
            with service.writer() as c:
                devices.remove(c, who.device)
        return Response(status_code=204)

    @app.post("/app-signin", include_in_schema=False)
    async def app_signin(request: Request):
        # the code comes in the body of a form POST (WebView.postUrl), so it is never in a web address or a log
        raw = (await request.body())[:1024].decode("latin-1")
        form = parse_qs(raw)
        code = (form.get("code") or [""])[0]
        # the Settings section to open (the app's "Set the location": location); a plain word only, else the start
        section = (form.get("section") or [""])[0]
        section = section if re.fullmatch(r"[a-z]{1,20}", section) else ""
        sid = signins.exchange(code)
        no_store = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
        if sid is None:
            return HTMLResponse(appsignin.EXPIRED_HTML, 400, headers=no_store)
        r = RedirectResponse("./#settings" + ("/" + section if section else ""), 303, headers=no_store)
        r.set_cookie(appsignin.COOKIE, sid, max_age=appsignin.SESSION_TTL, httponly=True, samesite="strict",
                     secure=request.url.scheme == "https", path="/")
        return r

    app.include_router(web.router(service, admin, resolve, scope("photos"), principal, signins))
    app.include_router(admin_web.router(service, admin))
    app.add_exception_handler(admin_web.RequestValidationError, admin_web.validation_handler)
    app.add_exception_handler(OverflowError, admin_web.overflow_handler)

    async def database_busy(request: Request, exc: sqlite3.OperationalError):
        if not db.is_busy(exc):
            raise exc
        log.warning("%s %s: the database was busy, answered try again", request.method, request.url.path)
        return busy_answer(service, request)
    app.add_exception_handler(sqlite3.OperationalError, database_busy)
    app.include_router(teach_web.router(service, admin))
    app.include_router(corrections_web.router(service, admin))
    app.include_router(statics_web.router(service, admin))
    app.include_router(gallery_web.router(service, scope("gallery"), scope("save")))
    app.include_router(recheck_web.router(service, admin))
    app.include_router(storage_web.router(service, admin))
    app.include_router(upload_web.router(service, admin))
    app.include_router(setup_web.router(service, admin, fr))

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon(request: Request):
        return web_file(request, web.WEB_DIR / "favicon.ico", "public, max-age=86400", "image/x-icon")

    @app.get("/static/howto/{name}", include_in_schema=False)
    def howto_picture(name: str, request: Request):
        f = web.WEB_DIR / "howto" / name
        if "/" in name or name.startswith(".") or not name.endswith(".webp") or not f.is_file():
            raise HTTPException(404)
        return web_file(request, f, "public, max-age=86400", "image/webp")

    @app.get("/static/{name}", include_in_schema=False)
    def static(name: str, request: Request):
        f = web.WEB_DIR / name
        if "/" in name or name.startswith(".") or not f.is_file():
            raise HTTPException(404)
        return web_file(request, f, "no-cache")

    pages.register(app, web_file)      # the web pages, at / (the CheapHunter app, served from here)
    return app
