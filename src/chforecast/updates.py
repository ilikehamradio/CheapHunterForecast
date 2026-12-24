"""Check for new versions: an opt-in, off by default (Settings → Status → Updates, or UPDATE_CHECK=true).

When it's on, the server asks GitHub's public releases API which release is the newest, once shortly after it
starts and then once a day:

    GET https://api.github.com/repos/ilikehamradio/CheapHunterForecast/releases/latest

No token, no cookies, no install id, no counts: only the request itself, with a User-Agent naming this server and
its version (GitHub asks every API client for one) and, after the first answer, If-None-Match with that answer's
ETag (GitHub then answers a short 304 "nothing new"; one request a day is far below its limit of 60 an hour per IP
address for requests without a token). GitHub sees the
server's IP address, as with any web request. A 403 or 429 (rate limited) waits for as long as GitHub says, or
longer each time; a timeout or any other failure is logged at debug level only and tried again later. Nothing is
installed or changed: the admin's web app and the CheapHunter app show a notice with the steps for updating.

When it's off, nothing here contacts anything (tests/test_updates.py checks this).

What's kept, in the database (meta "update_check"): the newest version seen, its release-notes address, when it
was checked, the ETag and the backoff. docs/data-sources.md ("GitHub releases API") has the terms and limits.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from email.utils import parsedate_to_datetime

from . import __version__, db

log = logging.getLogger(__name__)

REPO = "ilikehamradio/CheapHunterForecast"
URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases"
USER_AGENT = f"CheapHunterForecast/{__version__} (update check; +https://github.com/{REPO})"
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
META = "update_check"
TIMEOUT = 10                    # seconds: a slow or blocked network never holds anything up
FIRST_DELAY = 90                # seconds after the server starts (or the setting is turned on) before the first check
EVERY = 24 * 3600               # then once a day
MIN_GAP = 3600                  # a restart soon after a check doesn't check again
RETRY = 3600                    # after a failure: 1 h, then 2 h, 4 h ... up to a day
MAX_BACKOFF = 7 * 24 * 3600     # the longest wait after a 403/429
MAX_BODY = 1 << 20              # the release's JSON is a few kB; never read more than this

_VERSION = re.compile(r"^v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


def parse(v) -> tuple | None:
    """'v1.2.3' or '1.2.3' -> (1, 2, 3, None); '1.3.0-rc.1' -> (1, 3, 0, 'rc.1'); anything else -> None."""
    m = _VERSION.match(str(v or "").strip())
    if not m:
        return None
    return int(m[1]), int(m[2]), int(m[3]), m[4]


def newer(latest, current) -> bool:
    """True if latest is a release (no -pre part) newer than current. A pre-release of the same version (current
    1.3.0-rc.1, latest 1.3.0) counts as older. Anything that isn't a version is never newer."""
    a, b = parse(latest), parse(current)
    if a is None or b is None or a[3] is not None:
        return False
    return a[:3] > b[:3] or (a[:3] == b[:3] and b[3] is not None)


class UpdateChecker:
    """The daily check. enabled() says whether the setting is on; reader and writer are the service's database
    connections, zone() its time zone. opener and clock are for the tests (no test reaches GitHub: tests/conftest.py
    blocks the network too)."""

    def __init__(self, enabled, reader, writer, zone, opener=None, clock=time.time, first_delay=FIRST_DELAY):
        self.enabled = enabled
        self.reader, self.writer, self.zone = reader, writer, zone
        self.opener = opener or urllib.request.build_opener()
        self.clock = clock
        self.first_delay = first_delay
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._next = None       # when the loop checks next (clock seconds), or None for "first_delay from now"

    # ------------------------------------------------------------------ the saved state
    def state(self) -> dict:
        try:
            st = json.loads(db.get_meta(self.reader(), META) or "{}")
        except (ValueError, TypeError):
            st = {}
        return st if isinstance(st, dict) else {}

    def _save(self, st: dict):
        with self.writer() as con:
            db.set_meta(con, META, json.dumps(st))

    def status(self) -> dict:
        """For /api/v1/status and the app (admin only). Off: nothing but enabled=false, whatever was seen before."""
        on = bool(self.enabled())
        st = self.state() if on else {}
        latest = st.get("latest")
        return {"update_check": on,
                "update_available": on and newer(latest, __version__),
                "latest_version": latest if on else None,
                "checked_at": st.get("checked_at") if on else None,
                "release_url": (st.get("url") or RELEASES) if on and latest else None}

    # ------------------------------------------------------------------ one check
    def due(self, now: float | None = None, starting: bool = False) -> float:
        """Seconds until the next check is due (0: now), from the saved state: a day after the last good answer
        (starting: an hour, so a restart checks again soon but a restart loop doesn't), and never before a
        backoff ends."""
        now = self.clock() if now is None else now
        st = self.state()
        wait = 0.0
        last = st.get("last_try")
        if isinstance(last, (int, float)):
            wait = max(wait, last + (EVERY if st.get("ok") and not starting else MIN_GAP) - now)
        until = st.get("backoff_until")
        if isinstance(until, (int, float)):
            wait = max(wait, until - now)
        return max(0.0, wait)

    def check(self) -> dict:
        """Ask GitHub once, now (if the setting is on), and save what it said. Never raises."""
        with self._lock:
            if not self.enabled():
                return self.status()
            st = self.state()
            now = self.clock()
            st["last_try"] = now
            req = urllib.request.Request(URL, headers=dict(HEADERS))
            if st.get("etag") and st.get("latest"):
                req.add_header("If-None-Match", st["etag"])
            try:
                with self.opener.open(req, timeout=TIMEOUT) as r:
                    body = json.loads(r.read(MAX_BODY) or b"{}")
                    etag = r.headers.get("ETag")
                self._took(st, body, etag)
            except urllib.error.HTTPError as e:
                if e.code == 304:                      # not modified: the newest is still the one we have
                    st.update(ok=True, fails=0, backoff_until=None, checked_at=db.now_local(self.zone()))
                elif e.code in (403, 429):
                    self._back_off(st, e, now)
                else:
                    self._failed(st, now, f"HTTP {e.code}")
            except Exception as e:                     # offline, DNS, timeout, a bad answer: quietly, later
                self._failed(st, now, type(e).__name__)
            self._save(st)
            return self.status()

    def _took(self, st: dict, body, etag):
        if not isinstance(body, dict) or body.get("draft") or body.get("prerelease"):
            raise ValueError("not a published release")
        tag = str(body.get("tag_name") or "")
        if parse(tag) is None or parse(tag)[3] is not None:
            raise ValueError("not a version tag")
        url = str(body.get("html_url") or "")
        if not url.startswith(f"https://github.com/{REPO}/releases/"):
            url = f"{RELEASES}/tag/{tag}"
        st.update(latest=tag.lstrip("v"), url=url, etag=str(etag)[:200] if etag else None, ok=True, fails=0,
                  backoff_until=None, checked_at=db.now_local(self.zone()))
        log.debug("update check: newest release %s (this server: %s)", st["latest"], __version__)

    def _failed(self, st: dict, now: float, why: str):
        fails = int(st.get("fails") or 0) + 1
        st.update(ok=False, fails=fails, backoff_until=now + min(EVERY, RETRY * 2 ** (fails - 1)))
        log.debug("update check failed (%s); next try in %d min", why, (st["backoff_until"] - now) // 60)

    def _back_off(self, st: dict, e: urllib.error.HTTPError, now: float):
        """Rate limited: wait as long as GitHub asks (Retry-After, or x-ratelimit-reset when none is left), and at
        least an hour, doubling each time it happens again."""
        fails = int(st.get("fails") or 0) + 1
        wait = RETRY * 2 ** (fails - 1)
        h = e.headers or {}
        ra = h.get("Retry-After")
        if ra:
            try:
                wait = max(wait, float(ra))
            except ValueError:
                try:
                    wait = max(wait, parsedate_to_datetime(ra).timestamp() - now)
                except (TypeError, ValueError):
                    pass
        if h.get("x-ratelimit-remaining") == "0" and h.get("x-ratelimit-reset"):
            try:
                wait = max(wait, float(h["x-ratelimit-reset"]) - now)
            except ValueError:
                pass
        st.update(ok=False, fails=fails, backoff_until=now + min(MAX_BACKOFF, wait))
        log.debug("update check: GitHub said %s; waiting %d min", e.code, min(MAX_BACKOFF, wait) // 60)

    # ------------------------------------------------------------------ the daily loop
    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="update-check", daemon=True)
        self._thread.start()

    def kick(self):
        """The setting changed: turned on, check shortly (first_delay); turned off, the loop just waits."""
        self._next = None
        self._wake.set()

    def stop(self, timeout: float = 5):
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self):
        while not self._stop.is_set():
            self._wake.clear()
            if not self.enabled():
                self._next = None
                self._wake.wait()                  # off: no timer, no request, until the setting changes
                continue
            now = self.clock()
            if self._next is None:                 # just started, or just turned on
                self._next = now + max(self.first_delay, self.due(now, starting=True))
            wait = self._next - now
            if wait > 0:
                self._wake.wait(min(wait, 3600))   # look again at least hourly (a clock change, a long sleep)
                continue
            try:
                self.check()
            except Exception:                      # check() doesn't raise; belt and braces for the loop
                log.debug("update check: unexpected error", exc_info=True)
            self._next = self.clock() + max(MIN_GAP, self.due())

