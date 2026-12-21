"""What the server is doing with photos right now, for the Photo source card (/api/v1/status `activity`).

`Tracker` is told by the poll and work loops when a check starts and ends and when a photo is done; `snapshot`
turns that, the queue counts and any SD-card or SFTP import into one plain answer: the phase, the current pass's
progress, the rate and a rough time left. Admin only, like the rest of /api/v1/status.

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

import threading
import time
from collections import deque
from datetime import datetime, timedelta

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

    def __init__(self, clock=time.monotonic):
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

    def check_ended(self):
        with self._lock:
            self.checking_since = None

    def pass_begin(self):
        with self._lock:
            self.pass_started = self._clock()
            self.pass_done = 0
            self._times.clear()

    def photo_done(self):
        with self._lock:
            self.pass_done += 1
            self._times.append(self._clock())

    def pass_end(self, at: str | None = None):
        with self._lock:
            if self.pass_started is not None and self.pass_done:
                self.last_pass = {"photos": self.pass_done, "seconds": int(self._clock() - self.pass_started),
                                  "finished_at": at}
            self.pass_started = None
            self.pass_done = 0

    def facts(self) -> dict:
        with self._lock:
            now = self._clock()
            return {"checking": self.checking_since is not None,
                    "in_pass": self.pass_started is not None, "pass_done": self.pass_done,
                    "rate": rate_per_min(self._times, now) if self.pass_started is not None else None,
                    "last_pass": dict(self.last_pass) if self.last_pass else None}


def _seconds_between(a: str | None, b: str) -> int | None:
    try:
        return int((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()) if a else None
    except ValueError:
        return None


def snapshot(facts: dict, queue: dict, *, now_local: str, last_poll: str | None, poll_minutes: int,
             detector_installed: bool, paused_reason: str | None, poll_error: str | None,
             copy: dict | None = None) -> dict:
    """The `activity` object of /api/v1/status. `queue`: queue_counts (queued, done, error...). `copy`: the active
    import as the imports API shows it, or None. Times are local ISO strings in the server's zone, as stored."""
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
