"""The running server: a poller thread (lists the source every POLL_MINUTES), a worker thread (drains the queue
one photo at a time, then rebuilds the forecast) and per-thread SQLite connections for the API.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import db, forecast, models, pipeline
from .config import Settings
from .sources import open_source

log = logging.getLogger(__name__)
FORECAST_EVERY = timedelta(hours=1)


class Service:
    def __init__(self, settings: Settings, detector=None, classifier=None, source=None):
        self.settings = settings
        db.init(settings.db_path).close()
        self.source = source or open_source(settings.source, settings.data_dir)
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
            self._stop.wait(self.settings.poll_minutes * 60)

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
        deadline = time.monotonic() + timeout
        for t in self._threads:
            t.join(max(0.0, deadline - time.monotonic()))
