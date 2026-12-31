"""What the server is doing with photos right now, for the Photo source card (/api/v1/status `activity`).

`Tracker` is told by the poll and work loops when a check starts and ends and when a photo is done; `snapshot`
turns that, the queue counts and any SD-card or SFTP import into one plain answer: the phase, the current pass's
progress, the rate and a rough time left. Admin only, like the rest of /api/v1/status.

`jobs` (the `activity.jobs` list) is every background job running right now, each with its own phase words,
X of Y and a rough time left, so the page banner and the card can show them all as stacked lines: spotting animals
(the worker's pass), copying (each SD-card or SFTP import), and whatever reports into `Jobs` (the photo link check,
rebuilding thumbnails, bringing in results from another server).

Phases, first match wins:
  paused         the source is paused (a share link waiting for its warning, a connection no longer supported)
  copying        an SD-card or SFTP import is copying files into the photo library
  waiting_models photos wait because Animal spotting (the detector) isn't installed yet
  spotting       the worker is running photos through the detector
  starting       photos are waiting and the worker is about to start on them
  looking        the server is listing the source for new photos
  error          the last check failed, nothing else is happening
  idle           up to date
"""
from __future__ import annotations

import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

RATE_WINDOW = 300.0      # seconds of recent photos the rate is measured over
RATE_MIN_PHOTOS = 3      # fewer than this many photos in the window: no rate yet
RATE_MIN_SPAN = 5.0      # nor over less than this many seconds


def rate_per_min(times: list[float] | deque, now: float, window: float = RATE_WINDOW) -> float | None:
    """Photos per minute from the times (monotonic seconds) photos were finished, over the last `window` seconds.
    None while there are too few to say."""
    recent = [t for t in times if now - t <= window]
    if len(recent) < RATE_MIN_PHOTOS:
        return None
    span = max(now, recent[-1]) - recent[0]
    if span < RATE_MIN_SPAN:
        return None
    return round(len(recent) / span * 60, 1)


def eta_seconds(left: int, rate: float | None) -> int | None:
    """Rough seconds until `left` photos are done at `rate` photos a minute; None without a rate."""
    if left <= 0:
        return 0
    if not rate or rate <= 0:
        return None
    return int(round(left / rate * 60))


def percent(done: int, total: int | None) -> int | None:
    if not total:
        return None
    return max(0, min(100, int(done * 100 / total)))


class Tracker:
    """Thread-safe facts the loops report: a check in progress, and the current pass through the queue."""

    def __init__(self, clock=time.monotonic, record=None):
        self.record = record
        self._clock = clock
        self._lock = threading.Lock()
        self.checking_since: float | None = None
        self.pass_started: float | None = None
        self.pass_done = 0
        self.last_pass: dict | None = None
        self._times: deque = deque(maxlen=2000)

    def check_started(self):
        with self._lock:
            self.checking_since = self._clock()

    def check_ended(self, queued=0, failed=False):
        with self._lock:
            start, self.checking_since = self.checking_since, None
        if start is not None and self.record:
            self.record("Looking for new photos", self._clock() - start,
                        "failed" if failed or sys.exc_info()[0] else "done", queued)

    def pass_begin(self):
        with self._lock:
            self.pass_started = self._clock()
            self.pass_done = 0
            self._times.clear()

    def photo_done(self):
        with self._lock:
            self.pass_done += 1
            self._times.append(self._clock())

    def pass_end(self, at: str | None = None, stopped=False):
        with self._lock:
            if self.pass_started is not None and self.pass_done:
                self.last_pass = {"photos": self.pass_done, "seconds": int(self._clock() - self.pass_started),
                                  "finished_at": at}
            start, done = self.pass_started, self.pass_done
            self.pass_started = None
            self.pass_done = 0
        if start is not None and self.record and (done or sys.exc_info()[0]):
            state = "failed" if sys.exc_info()[0] else "stopped" if stopped else "done"
            self.record("Spotting animals", self._clock() - start, state, done)

    def facts(self) -> dict:
        with self._lock:
            now = self._clock()
            elapsed = {}
            if self.pass_started is not None:
                elapsed["pass_seconds"] = int(now - self.pass_started)
            if self.checking_since is not None:
                elapsed["check_seconds"] = int(now - self.checking_since)
            return {**elapsed, "checking": self.checking_since is not None,
                    "in_pass": self.pass_started is not None, "pass_done": self.pass_done,
                    "rate": rate_per_min(self._times, now) if self.pass_started is not None else None,
                    "last_pass": dict(self.last_pass) if self.last_pass else None}


class Job:
    """One background job reporting into Jobs: update(done, total) as it goes, end() when it stops."""

    def __init__(self, registry: "Jobs", kind: str, label: str, total: int | None, note: str, cancel: str | None):
        self._reg, self.kind, self.label, self.note, self.cancel = registry, kind, label, note, cancel
        self.total, self.done = total, 0
        self.started = registry._clock()
        self._samples: deque = deque(maxlen=400)       # (monotonic time, done)
        self._samples.append((self.started, 0))

    def update(self, done: int | None = None, total: int | None = None, note: str | None = None):
        with self._reg._lock:
            if total is not None:
                self.total = total
            if note is not None:
                self.note = note
            if done is not None:
                self.done = done
                self._samples.append((self._reg._clock(), done))

    def end(self, state=None):
        self._reg._end(self, state or ("failed" if sys.exc_info()[0] else "done"))

    def rate(self, now: float) -> float | None:
        """Units a minute over the last RATE_WINDOW seconds; None while there's too little to say."""
        recent = [(t, d) for t, d in self._samples if now - t <= RATE_WINDOW]
        if len(recent) < 2:
            return None
        (t0, d0), (t1, d1) = recent[0], recent[-1]
        span, n = max(now, t1) - t0, d1 - d0
        if n < RATE_MIN_PHOTOS or span < RATE_MIN_SPAN:
            return None
        return round(n / span * 60, 1)

    def to_api(self, now: float) -> dict:
        r = self.rate(now)
        left = None if self.total is None else max(0, self.total - self.done)
        return {"elapsed_seconds": int(now - self.started), "kind": self.kind, "label": self.label, "note": self.note, "done": self.done, "total": self.total,
                "percent": percent(self.done, self.total), "rate_per_min": r,
                "eta_seconds": None if left is None else eta_seconds(left, r), "cancel": self.cancel}


class Jobs:
    """The background jobs running now, besides the worker's pass and imports (snapshot adds those)."""

    def __init__(self, clock=time.monotonic, record=None):
        self.record = record
        self._clock = clock
        self._lock = threading.Lock()
        self._jobs: list[Job] = []

    def begin(self, kind: str, label: str, total: int | None = None, note: str = "", cancel: str | None = None) -> Job:
        """cancel: the admin route (POST) that stops it, shown as a Cancel button; None: it can't be canceled."""
        j = Job(self, kind, label, total, note, cancel)
        with self._lock:
            self._jobs.append(j)
        return j

    def _end(self, j: Job, state: str):
        with self._lock:
            if j not in self._jobs:
                return
            self._jobs.remove(j)
        if self.record:
            label = "Checking photos again" if j.kind == "recheck" else j.label
            self.record(label, self._clock() - j.started, state, j.done if j.total is not None or j.done else None, j.total)

    def list(self) -> list[dict]:
        with self._lock:
            now = self._clock()
            return [j.to_api(now) for j in self._jobs]


def _seconds_between(a: str | None, b: str) -> int | None:
    try:
        return int((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()) if a else None
    except (ValueError, TypeError):
        return None


def snapshot(facts: dict, queue: dict, *, now_local: str, last_poll: str | None, poll_minutes: int,
             detector_installed: bool, paused_reason: str | None, poll_error: str | None,
             copy: dict | None = None, copies: list[dict] | None = None, jobs: list[dict] | None = None) -> dict:
    """The `activity` object of /api/v1/status. `queue`: queue_counts (queued, done, error...). `copy`: the active
    import as the imports API shows it, or None; `copies`: every import that's copying (default: just `copy`).
    `jobs`: Jobs.list(). Times are local ISO strings in the server's zone, as stored."""
    queued = queue.get("queued", 0)
    ago = _seconds_between(last_poll, now_local)
    next_in = None
    if last_poll is not None and not facts["checking"]:
        nxt = datetime.fromisoformat(last_poll) + timedelta(minutes=poll_minutes)
        next_in = max(0, int((nxt - datetime.fromisoformat(now_local)).total_seconds()))
    out = {"phase": "idle", "paused_reason": None, "error": poll_error, "pass": None, "copy": None,
           "rate_per_min": None, "eta_seconds": None,
           "counts": {"done": queue.get("done", 0), "waiting": queued, "failed": queue.get("error", 0),
                      "duplicates": queue.get("duplicate", 0)},
           "last_check": last_poll, "last_check_ago_s": ago, "next_check_in_s": next_in,
           "checking": facts["checking"], "last_pass": facts["last_pass"]}
    if facts["in_pass"] and detector_installed:
        done = facts["pass_done"]
        total = done + queued
        out["pass"] = {"done": done, "total": total, "percent": percent(done, total)}
        out["rate_per_min"] = facts["rate"]
        out["eta_seconds"] = eta_seconds(queued, facts["rate"])
    if copy:
        out["copy"] = {"done": copy.get("files_done", 0) + copy.get("files_skipped", 0),
                       "total": copy.get("files_total"), "eta_seconds": copy.get("eta_s"),
                       "percent": percent(copy.get("files_done", 0) + copy.get("files_skipped", 0),
                                          copy.get("files_total")),
                       "source": copy.get("source"), "state": copy.get("state")}
    out["jobs"] = active_jobs(out, copies if copies is not None else ([copy] if copy else []), jobs or [])
    if out["jobs"] and out["jobs"][0]["kind"] == "spotting":
        out["jobs"][0]["elapsed_seconds"] = facts.get("pass_seconds")
    if facts["checking"]:
        out["jobs"].append({"kind": "scan", "label": "Looking for new photos",
                            "elapsed_seconds": facts.get("check_seconds"), "done": 0, "total": None,
                            "percent": None, "eta_seconds": None, "rate_per_min": None, "note": "", "cancel": None})
    if paused_reason:
        out["phase"], out["paused_reason"] = "paused", paused_reason
    elif copy:
        out["phase"] = "copying"
    elif queued and not detector_installed:
        out["phase"] = "waiting_models"
    elif out["pass"] and queued:
        out["phase"] = "spotting"
    elif queued:
        out["phase"] = "starting"
    elif facts["checking"]:
        out["phase"] = "looking"
    elif poll_error:
        out["phase"] = "error"
    return out


COPY_LABEL = {"sd": "Copying from SD card", "sftp": "Copying from the SFTP inbox"}


def active_jobs(out: dict, copies: list[dict], jobs: list[dict]) -> list[dict]:
    """Every job running now, in one shape (Job.to_api): spotting, each import's copy, then the reported jobs."""
    lst = []
    p = out["pass"]
    if p and out["counts"]["waiting"]:
        lst.append({"kind": "spotting", "label": "Spotting animals", "note": "", "done": p["done"],
                    "total": p["total"], "percent": p["percent"], "rate_per_min": out["rate_per_min"],
                    "eta_seconds": out["eta_seconds"], "cancel": None})
    for c in copies:
        if c.get("state") not in ("copying", "verifying"):
            continue
        done = c.get("files_done", 0) + c.get("files_skipped", 0)
        elapsed = _seconds_between(c.get("started_at"), datetime.now(timezone.utc).isoformat()) if c.get("started_at") else None
        lst.append({"elapsed_seconds": elapsed, "kind": "copying", "label": COPY_LABEL.get(c.get("source"), "Copying photos"),
                    "note": "checking the copies" if c.get("state") == "verifying" else "", "done": done,
                    "total": c.get("files_total"), "percent": percent(done, c.get("files_total")),
                    "rate_per_min": None, "eta_seconds": c.get("eta_s"), "cancel": None})
    return lst + list(jobs)
