"""The running server: a poller thread (lists the source every POLL_MINUTES), a worker thread (drains the queue
one photo at a time, then rebuilds the forecast) and per-thread SQLite connections for the API.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import db, forecast, models, pipeline, settings_store
from .config import Settings
from .sources import open_source

log = logging.getLogger(__name__)
FORECAST_EVERY = timedelta(hours=1)


class Service:
    def __init__(self, settings: Settings, detector=None, classifier=None, source=None):
        self.settings = settings
        self.env_settings = settings_store.env_copy(settings)     # before web-app overrides, for "reset"
        con = db.init(settings.db_path)
        settings_store.apply(settings, settings_store.load(con))
        con.close()
        self.source = source or open_source(settings.source, settings.data_dir)
        self._settings_lock = threading.Lock()
        self._poll_now = threading.Event()
        if detector is None and classifier is None:
            detector, classifier = models.load(settings.models_dir)
        self.detector, self.classifier = detector, classifier or models.Unclassified()
        self._local = threading.local()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._forecast_wanted = threading.Event()
        self._threads: list[threading.Thread] = []
        self.last_poll: str | None = None
        self.last_poll_error: str | None = None
        self.last_forecast_at: datetime | None = None

    # ------------------------------------------------------------------ connections
    def reader(self):
        con = getattr(self._local, "con", None)
        if con is None:
            con = self._local.con = db.connect(self.settings.db_path)
        return con

    @contextmanager
    def writer(self):
        """A transaction on this thread's connection: commits on success, rolls back on any exception."""
        con = self.reader()
        with con:
            yield con

    # ------------------------------------------------------------------ signals from the API
    def wake(self):
        self._wake.set()

    def request_forecast(self):
        self._forecast_wanted.set()
        self._wake.set()

    def update_settings(self, changes: dict):
        """Save settings from the web app and apply them to the running server."""
        with self._settings_lock:
            old = settings_store.snapshot(self.settings)
            with self.writer() as con:
                settings_store.save(con, changes)
            settings_store.apply(self.settings, changes)
            self._after_settings(old)

    def reset_setting(self, key: str):
        with self._settings_lock:
            old = settings_store.snapshot(self.settings)
            with self.writer() as con:
                settings_store.reset(con, key)
            setattr(self.settings, key, getattr(self.env_settings, key))
            self._after_settings(old)

    def _after_settings(self, old: dict):
        s = self.settings
        changed = {k for k, v in settings_store.snapshot(s).items() if old[k] != v}
        if "source" in changed:
            self.source = open_source(s.source, s.data_dir)
            self.last_poll_error = None
            self._poll_now.set()
            log.info("photo source is now %s", self.source.describe())
        if "poll_minutes" in changed:
            self._poll_now.set()
        if {"lat", "lon"} & changed:
            with self.writer() as con:                 # weather was fetched for the old point
                con.execute("DELETE FROM weather_hourly")
                con.execute("DELETE FROM weather_forecast")
        if "visit_gap_minutes" in changed:
            with self.writer() as con:
                regroup_all(con, s)
        if {"lat", "lon", "weather_enabled", "visit_gap_minutes"} & changed:
            self.request_forecast()

    def reset_camera(self, con, camera: str):
        pipeline.reset_camera(con, camera, self.settings)

    def status_extra(self) -> dict:
        return {"source": self.source.describe(), "detector_installed": self.detector is not None,
                "classifier": type(self.classifier).__name__, "last_poll": self.last_poll,
                "last_poll_error": self.last_poll_error, "poll_minutes": self.settings.poll_minutes}

    # ------------------------------------------------------------------ loops
    def poll_once(self):
        try:
            n = pipeline.ingest(self.reader(), self.source, self.settings)
            self.last_poll_error = None
            if n:
                self._wake.set()
        except Exception as e:                       # source offline, rclone misconfigured...
            self.last_poll_error = str(e)[:500]
            log.warning("poll failed: %s", e)
        self.last_poll = db.now_local(self.settings.zone)

    def work_once(self) -> int:
        """Drain the queue. Returns photos processed. Rebuilds the forecast when anything changed."""
        n = 0
        con = self.reader()
        if self.detector is not None:
            while not self._stop.is_set() and pipeline.process_one(con, self.source, self.detector,
                                                                  self.classifier, self.settings):
                n += 1
                if n % 100 == 0:
                    log.info("worker: %d photos processed, %s", n, pipeline.queue_counts(con))
        due = self.last_forecast_at is None or datetime.now() - self.last_forecast_at >= FORECAST_EVERY
        if n or due or self._forecast_wanted.is_set():
            self._forecast_wanted.clear()
            try:
                forecast.rebuild(con, self.settings)
            except Exception:
                log.exception("forecast rebuild failed")
            self.last_forecast_at = datetime.now()
        return n

    def _poll_loop(self):
        while not self._stop.is_set():
            self.poll_once()
            self._poll_now.wait(self.settings.poll_minutes * 60)   # or sooner, when the source changes
            self._poll_now.clear()

    def _work_loop(self):
        while not self._stop.is_set():
            self.work_once()
            self._wake.wait(timeout=300)
            self._wake.clear()

    def start(self):
        for name, fn in (("poller", self._poll_loop), ("worker", self._work_loop)):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout: float = 10):
        self._stop.set()
        self._wake.set()
        self._poll_now.set()
        deadline = time.monotonic() + timeout
        for t in self._threads:
            t.join(max(0.0, deadline - time.monotonic()))


def regroup_all(con, s: Settings):
    """Rebuild every visit (after the visit gap changed)."""
    con.execute("UPDATE sightings SET visit_id = NULL")
    con.execute("DELETE FROM visits")
    for (ts,) in con.execute("SELECT DISTINCT ts FROM sightings ORDER BY ts").fetchall():
        pipeline.assign_visit(con, datetime.fromisoformat(ts), s)
