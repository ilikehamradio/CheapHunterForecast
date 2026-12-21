"""One long-lived connection to an rclone photo source, reused for every photo read.

Without it every photo read started its own `rclone cat`: a new process, and a new SSH, SFTP, SMB or HTTP session
to the source. On a slow NAS (an old ARM box with a slow SSH handshake) a page of thumbnails then took minutes.

Now an rclone source starts ONE `rclone serve http <remote>:<folder> --read-only` on 127.0.0.1, when the first
photo is read. rclone keeps its connection to the source open between requests, and this server fetches photos
from it over loopback HTTP with a small pool of keep-alive connections (http.client, standard library).

- Read-only: rclone's --read-only refuses every write. (`rclone rcd --rc-serve` was the other choice: it sees new
  files at once, but it also answers delete and copy calls, so it isn't read-only.)
- Private: it listens on 127.0.0.1 only, on a free port, and wants a user name and password made up at each start
  (32 random bytes). They're given to rclone in its environment (RCLONE_USER, RCLONE_PASS), so they never show in
  the process list, and they're never logged or sent anywhere else.
- New photos: rclone remembers a folder's listing for DIR_CACHE; a photo newer than that answers 404 there, and is
  read once the old way (`rclone cat`), as is anything else the server can't answer.
- Lifecycle: started lazily; started again if it stops (crash, killed); stopped after IDLE_SECONDS without reads,
  when the photo source changes, and when the server stops. On Linux rclone also gets SIGTERM if this process dies.

Gate limits how many photos are read from the source at once (Settings: "Photos read at once", default 4) and
queues the rest: page requests first, then the detector, then background thumbnails, in order within each.
"""
from __future__ import annotations

import atexit
import base64
import contextvars
import http.client
import logging
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import weakref
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

log = logging.getLogger(__name__)

INTERACTIVE, DETECT, WARM = 0, 1, 2       # who's reading: a page, the detector, background thumbnails
DEFAULT_READS = 4                          # photos read at once from a connected source...
SFTP_READS = 2                             # ...and from an SFTP one (a small NAS runs one SSH process per session)
ONE_SESSION = ("--checkers", "1", "--transfers", "1", "--sftp-connections", "1")   # listings and one-off reads
DIR_CACHE = "5m"                           # rclone's folder listing memory (new photos fall back to rclone cat)
IDLE_SECONDS = 15 * 60                     # stopped after this long without a read (started again when needed)
START_SECONDS = 120                        # a slow NAS can take a while to log in
READ_SECONDS = 300                         # one photo, at most
POOL_MAX = 8                               # idle keep-alive connections kept
BACKEND_IDLE = "15m"                       # rclone's own pooled SFTP connections stay open this long when idle

def default_reads(backend: str) -> int:
    return SFTP_READS if backend == "sftp" else DEFAULT_READS


priority: contextvars.ContextVar[int] = contextvars.ContextVar("chf_read_priority", default=INTERACTIVE)
cancel: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar("chf_read_cancel", default=None)


class Cancelled(Exception):
    """The read was dropped before it started (the browser went away)."""


@contextmanager
def reading_as(level: int, cancel_event: threading.Event | None = None):
    """Reads in this block queue at `level` (and are dropped if cancel_event is set before they start)."""
    t1 = priority.set(level)
    t2 = cancel.set(cancel_event)
    try:
        yield
    finally:
        priority.reset(t1)
        cancel.reset(t2)


class Gate:
    """At most `limit` reads at once; the rest wait, the lowest level first and in arrival order within a level."""

    def __init__(self, limit: int = DEFAULT_READS):
        self._cond = threading.Condition()
        self._limit = max(1, int(limit))
        self._active = 0
        self._waiting: list[tuple[int, int]] = []     # (level, ticket), sorted
        self._ticket = 0
        self.peak = 0
        self.last_interactive = 0.0                  # monotonic time of the last page read (start or end)
        self.interactive = 0                         # page reads running or waiting

    @property
    def limit(self) -> int:
        return self._limit

    def set_limit(self, n: int):
        with self._cond:
            self._limit = max(1, int(n))
            self._cond.notify_all()

    @contextmanager
    def slot(self, level: int | None = None, cancel_event: threading.Event | None = None):
        level = priority.get() if level is None else level
        ev = cancel.get() if cancel_event is None else cancel_event
        with self._cond:
            self._ticket += 1
            me = (level, self._ticket)
            self._waiting.append(me)
            self._waiting.sort()
            if level == INTERACTIVE:
                self.interactive += 1
                self.last_interactive = time.monotonic()
            try:
                while self._active >= self._limit or self._waiting[0] != me:
                    if ev is not None and ev.is_set():
                        raise Cancelled()
                    self._cond.wait(0.25 if ev is not None else None)
                if ev is not None and ev.is_set():
                    raise Cancelled()
            except BaseException:
                self._waiting.remove(me)
                if level == INTERACTIVE:
                    self.interactive -= 1
                self._cond.notify_all()
                raise
            self._waiting.remove(me)
            self._active += 1
            self.peak = max(self.peak, self._active)
            self._cond.notify_all()
        try:
            yield
        finally:
            with self._cond:
                self._active -= 1
                if level == INTERACTIVE:
                    self.interactive -= 1
                    self.last_interactive = time.monotonic()
                self._cond.notify_all()

    def pages_busy(self, within: float = 2.0) -> bool:
        """A page is reading photos, or did a moment ago: background work waits."""
        with self._cond:
            return self.interactive > 0 or time.monotonic() - self.last_interactive < within


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _die_with_parent():
    """In the child, before rclone starts (Linux): SIGTERM when this server's process ends, so none is orphaned."""
    try:
        import ctypes
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)    # PR_SET_PDEATHSIG
    except Exception:
        pass


# rclone is started from this one thread, which lives as long as the server: Linux sends the death signal when
# the *thread* that started a process ends, so a short-lived request thread would take rclone down with it
_LAUNCHER = ThreadPoolExecutor(1, thread_name_prefix="rclone-launcher")
_running: "weakref.WeakSet[ServeHttp]" = weakref.WeakSet()


@atexit.register
def _stop_all():
    for s in list(_running):
        s.stop()


class NotServing(Exception):
    """The shared connection couldn't answer this read: it's read the old way instead."""


class ServeHttp:
    """One `rclone serve http --read-only` for one remote folder, and a keep-alive pool to it."""

    def __init__(self, remote: str, env: dict, idle_seconds: float = IDLE_SECONDS, scrub=lambda s: s,
                 limit: int = DEFAULT_READS):
        self.remote = remote
        self.limit = limit                           # rclone's own cap on connections to the source
        self._env = env
        self._idle = idle_seconds
        self._scrub = scrub
        self._lock = threading.Lock()                # start and stop
        self._proc: subprocess.Popen | None = None
        self._errf = None
        self._port = 0
        self._auth = ""
        self._pool: list[http.client.HTTPConnection] = []
        self._pool_lock = threading.Lock()
        self._last_used = 0.0
        self._closed = False
        self.starts = 0                              # how many times rclone serve was started (tests, status)
        self._reaper: threading.Thread | None = None

    # ---------------------------------------------------------------- process
    def running(self) -> bool:
        p = self._proc
        return p is not None and p.poll() is None

    def pid(self) -> int | None:
        return self._proc.pid if self.running() else None

    def _ensure(self):
        if self.running():
            return
        with self._lock:
            if self.running():
                return
            if self._closed:
                raise NotServing("closed")
            if self._proc is not None:             # it stopped on its own: start it again
                log.warning("the connection to the photo source stopped (%s): starting it again",
                            self._why_stopped())
                self._cleanup()
            last = None
            for _ in range(3):                    # a port someone took in between: try another
                try:
                    self._start()
                    break
                except NotServing as e:
                    last = e
                    if "address already in use" not in str(e).lower():
                        break
            if not self.running():
                raise last or NotServing("couldn't start")

    def _start(self):
        user, pw = "chf-" + secrets.token_hex(8), secrets.token_urlsafe(32)
        port = _free_port()
        env = dict(self._env, RCLONE_USER=user, RCLONE_PASS=pw)
        self._errf = tempfile.TemporaryFile()      # a file, not a pipe: a chatty rclone can't block
        args = ["rclone", "serve", "http", self.remote, "--read-only", "--addr", f"127.0.0.1:{port}",
                "--dir-cache-time", DIR_CACHE, "--vfs-cache-mode", "off", "--no-modtime", "--no-checksum",
                "--sftp-idle-timeout", BACKEND_IDLE, "--sftp-connections", str(self.limit),
                "--checkers", str(self.limit), "--transfers", str(self.limit)]
        kw = {"preexec_fn": _die_with_parent} if sys.platform.startswith("linux") else {}
        p = _LAUNCHER.submit(subprocess.Popen, args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=self._errf, **kw).result()
        self._proc, self._port = p, port
        self._auth = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
        end = time.monotonic() + START_SECONDS
        while time.monotonic() < end:
            if p.poll() is not None:
                why = self._why_stopped()
                self._cleanup()
                raise NotServing(why)
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.05)
        else:
            self._cleanup()
            raise NotServing("it didn't answer in time")
        self.starts += 1
        self._last_used = time.monotonic()
        _running.add(self)
        log.info("photo source: one shared connection started (rclone serve on 127.0.0.1)")
        if self._idle and (self._reaper is None or not self._reaper.is_alive()):
            self._reaper = threading.Thread(target=self._reap, name="source-idle", daemon=True)
            self._reaper.start()

    def _why_stopped(self) -> str:
        if self._errf is None:
            return "unknown"
        try:
            self._errf.seek(0)
            lines = self._errf.read().decode(errors="replace").strip().splitlines()
        except (OSError, ValueError):
            return "unknown"
        return self._scrub(lines[-1] if lines else f"exit code {self._proc.returncode if self._proc else '?'}")[:300]

    def _cleanup(self):
        with self._pool_lock:
            for c in self._pool:
                c.close()
            self._pool.clear()
        p, self._proc = self._proc, None
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        if self._errf is not None:
            self._errf.close()
            self._errf = None
        self._auth = ""
        _running.discard(self)

    def stop(self, final: bool = True):
        """Stop rclone. final: for good (the source changed, the server stops); else it starts again when needed."""
        with self._lock:
            if final:
                self._closed = True
            was = self._proc is not None
            self._cleanup()
        if was:
            log.info("photo source: shared connection stopped")

    def _reap(self):
        while not self._closed and self._proc is not None:
            time.sleep(min(30.0, max(0.05, self._idle / 4)))
            if self.running() and time.monotonic() - self._last_used > self._idle:
                with self._lock:
                    if time.monotonic() - self._last_used > self._idle:
                        log.info("photo source: shared connection idle, stopped until the next photo")
                        self._cleanup()
                return

    # ---------------------------------------------------------------- reads
    def _conn(self) -> tuple[http.client.HTTPConnection, bool]:
        with self._pool_lock:
            if self._pool:
                return self._pool.pop(), True
        return http.client.HTTPConnection("127.0.0.1", self._port, timeout=READ_SECONDS), False

    def _give_back(self, c):
        with self._pool_lock:
            if len(self._pool) < POOL_MAX and self.running():
                self._pool.append(c)
                return
        c.close()

    def get(self, path: str) -> bytes:
        """The file at path (relative to the remote folder). FileNotFoundError on 404; NotServing when the shared
        connection can't answer (it's then read the old way)."""
        self._ensure()
        self._last_used = time.monotonic()
        url = quote("/" + path.lstrip("/"), safe="/")
        for attempt in range(3):
            c, reused = self._conn()
            try:
                c.request("GET", url, headers={"Authorization": self._auth})
                r = c.getresponse()
                body = r.read()
            except (http.client.HTTPException, OSError) as e:
                c.close()
                if reused and attempt == 0:          # a kept-alive connection rclone had closed: once more
                    continue
                if not self.running():               # rclone stopped: start it again, once
                    if attempt < 2:
                        self._ensure()
                        continue
                raise NotServing(type(e).__name__) from None
            finally:
                self._last_used = time.monotonic()
            if r.will_close:
                c.close()
            else:
                self._give_back(c)
            if r.status == 200:
                return body
            if r.status == 404:
                raise FileNotFoundError(path)
            raise NotServing(f"HTTP {r.status}")
        raise NotServing("no answer")
