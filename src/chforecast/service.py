"""The running server: a poller thread (lists the source every POLL_MINUTES), a worker thread (drains the queue
one photo at a time, then rebuilds the forecast) and per-thread SQLite connections for the API.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import (astro, clock, copies, corrections, statics, db, folders, forecast, forward, gallery, hashfill, imports, jobhistory, merge, model_download, models, photocache, photocheck, photosync, places, rut,
               pipeline, progress, recheck, recount, reroot, sdcard, selfcheck, settings_store, sftp, sharelink, storage, storages,
               switch, teach,
               tidy,
               updates, uploads, warmup)
from .config import Settings
from .connect import link_name, source_problem, source_text
from .sources import open_source, pool, root_relation

log = logging.getLogger(__name__)
FORECAST_EVERY = timedelta(hours=1)
WEATHER_RETRY = timedelta(minutes=10)     # the next rebuild after a weather fetch that failed (forecast.update_weather)
SELFCHECK_DELAY = 120          # s after start before the forecast's self-check first looks (selfcheck.py)
SELFCHECK_WAKE = 600           # s between its looks; it runs once a day (selfcheck.EVERY) or when asked, and it's
                               # woken whenever the forecast is built again (new photos, a setting)
SELFCHECK_QUEUE_LOOK = 20      # s between its looks while it waits for photos that are being read
WORK_RETRY = 60                # s after the worker stopped on an unexpected error before it goes on
SPECIES_META = "species_off_applied"          # the species mask the stored labels were made with
CLOCK_META = "clock_changes_exact"             # photo times around the clock changes were looked at (_retime_clock_changes)
RETIME_META = "retime_pending"                 # cameras whose photo times wait to be worked out again (JSON)


class Service:
    def __init__(self, settings: Settings, detector=None, classifier=None, source=None):
        self.settings = settings
        self.env_settings = settings_store.env_copy(settings)     # before web-app overrides, for "reset"
        con = db.init(settings.db_path)
        settings_store.apply_saved(settings, con)
        with con:
            storages.seed(con, settings.source)
            storages.settle(con, lambda spec: None)
            fixed = photosync.follow_folders(con, settings)     # a copy read as a camera of its own before
            if fixed["moved"]:
                log.info("folders: %d photos of a folder copy joined its camera (cameras removed: %s)",
                         fixed["moved"], ", ".join(fixed["cameras_removed"]) or "none")
            # each property's typical rut date for where it is (rut.py): after an upgrade or a newer table. The
            # first self-check scores the new dates.
            rut.apply_all(con)
        dsid = storages.default_id(con)
        if dsid is not None:                          # the default storage is "the photo source" (storages.py)
            settings.source = storages.get(con, dsid)["spec"]
        con.close()
        self._local = threading.local()
        self.storages = storages.Open()
        self.storage_state: dict[int, dict] = {}      # per storage: last good listing, last error (Folders & cameras)
        self._all_specs: dict[int, str] = {}
        self._open_all(given=source)
        self._settings_lock = threading.Lock()
        self._source_lock = threading.Lock()          # a poll, or a source change that re-maps paths (reroot.py)
        self._keep_queue = False                      # change_source with remap: the queue moved, keep it
        self._poll_now = threading.Event()
        # with no models given, the server loads them from MODELS_DIR, and again whenever they change there (a
        # download, or files copied in by hand: maybe_reload_models). Tests pass fakes, which stay.
        self._own_models = detector is None and classifier is None
        self._models_stamp = self._model_files_stamp() if self._own_models else None
        self._reload_lock = threading.Lock()
        self.model_load_error: str | None = None      # the last time MODELS_DIR changed and couldn't be loaded
        if self._own_models:
            detector, classifier = models.load(settings.models_dir, settings.data_dir)
        self.detector, self.classifier = detector, classifier or models.Unclassified()
        self.downloader = model_download.ModelDownloader(settings.models_dir, on_done=lambda names: self.wake())
        if hasattr(self.classifier, "set_species_off"):
            self.classifier.set_species_off(settings.species_off)
        self._remember_heads()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._forecast_wanted = threading.Event()
        self._recount_wanted = threading.Event()
        self._odd = None                              # (what it was looked up for, odd_notice)
        self._reclassify_wanted = threading.Event()
        self._retime_wanted = threading.Event()
        self._learn_wanted = threading.Event()        # a correction came in: learn from it (_recheck_loop)
        self._recheck_wake = threading.Event()
        self._objects_wanted = threading.Event()      # the remembered objects changed (statics.py, _objects_loop)
        self.offers = statics.Offers(settings)        # more photos of what the owner just said is no animal
        self._selfcheck_wanted = threading.Event()    # check the forecast again now (selfcheck.py): season dates changed
        self._selfcheck_wake = threading.Event()
        self._selfcheck_urgent = threading.Event()    # a setup change (location, time zone…): don't wait for the queue
        self._selfcheck_waiting = {"since": None, "queued": None, "ran": None}   # _selfcheck_hold's own notes
        self.last_learn: dict | None = None
        # the next poll also tries again the photos that failed: at start, after the source changes and when it
        # answers again (they may have failed only because it couldn't be read)
        self._retry_failed = threading.Event()
        self._retry_failed.set()
        self._backfill_failed: set[int] = set()
        self.last_reclassify: dict | None = None
        self._threads: list[threading.Thread] = []
        self._last_poll: datetime | None = None      # the moment itself: last_poll says it in today's time zone setting
        self.last_poll_error: str | None = None

        def record_job(*args):
            jobhistory.record(self.reader(), *args)

        self.activity = progress.Tracker(record=record_job)           # what the loops are doing, for the Photo source card
        self.photo_trouble = photocache.PhotoTrouble()   # the web app's last failed photo read (its banner)
        self.jobs = progress.Jobs(record=record_job)                      # background jobs for the banner (progress.active_jobs)
        self.photo_check = photocheck.Checker(jobs=self.jobs)   # "Sync photos with storage"
        self.gallery_cache = gallery.Cache(settings.data_dir)     # the Gallery's small pictures (gallery.py)
        self.warmer = warmup.Warmer(self)                # background thumbnails (warmup.py)
        self.hasher = hashfill.Hasher(self)              # fingerprints of older photos (hashfill.py)
        self._on_clear = lambda d: self.warmer.kick() if d == Path(self.settings.data_dir) else None
        photocache.on_clear.append(self._on_clear)
        self.last_forecast_at: datetime | None = None
        self._forecast_stamp: str | None = None        # last_forecast_at in the server's time zone, as stored
        # storage on the server itself: the drive, the SFTP inbox and SD-card import (imports.py)
        self.started = False
        self.hub = imports.Hub(self.reader)
        self.hub.on_done = self._import_done
        self.drive = storage.Drive(settings)
        self.inbox = sftp.Inbox(settings, self.hub, port=int(os.environ.get("SFTP_LISTEN_PORT") or sftp.LISTEN_PORT))
        self.inbox.mode = settings.sftp_mode
        self.sd = sdcard.SdClient(self.hub, self.sd_config)
        self.uploads = uploads.Uploads(self)              # photos uploaded from the web app or the app
        self.forward = forward.Forwarder(self)            # imports on their way to the default storage
        self.folders = folders.Overview(self)             # Settings → Photos & storage → Folders & cameras
        self.tidy = tidy.Tidy(self)                       # loose photos at the top moved into a folder (tidy.py)
        self.copies = copies.Copies(self)                 # exact copies of photos, deleted when the owner asks
        # Check for new versions (opt-in, updates.py): nothing is contacted while the setting is off
        self.updates = updates.UpdateChecker(lambda: self.settings.update_check, self.reader, self.writer,
                                              lambda: self.settings.zone)

    # ------------------------------------------------------------------ storage
    def sd_config(self) -> dict:
        """What the SD-card helper needs: on or off, where photos go, and the cameras of known cards."""
        cams = {r[0]: r[1] for r in self.reader().execute("SELECT card_key, camera FROM card_cameras")}
        return {"enabled": bool(self.settings.sd_import), "library": str(storage.import_dir(self.settings)),
                "cameras": cams}

    def _import_done(self, imp):
        if imp.files_done:
            self._poll_now.set()                       # look for the new photos now, not in POLL_MINUTES

    def _apply_storage(self, changed: set):
        if not self.started:
            return
        if {"sftp_enabled", "sftp_mode"} & changed:
            self.inbox.mode = self.settings.sftp_mode
            if self.settings.sftp_enabled:
                if "sftp_mode" in changed:
                    self.inbox.stop()
                self.inbox.start()
            else:
                self.inbox.stop()
        if "sd_import" in changed:
            self.sd.push_config()

    # ------------------------------------------------------------------ models
    MODEL_FILES = ("megadetector.onnx", *models.EMBEDDER_FILES, "classifier.json")

    def _model_files_stamp(self) -> tuple:
        out = []
        for name in self.MODEL_FILES:
            try:
                st = (self.settings.models_dir / name).stat()
                out.append((name, st.st_size, st.st_mtime_ns))
            except OSError:
                out.append((name, None, None))
        return tuple(out)

    def maybe_reload_models(self) -> bool:
        """Load the models again if the files in MODELS_DIR changed since they were loaded (downloaded, or copied
        in by hand), without a restart. True if they were reloaded. A file that can't be loaded yet (still being
        copied) is tried again next time; the models in use stay."""
        if not self._own_models or self.downloader.running:
            return False
        with self._reload_lock:
            stamp = self._model_files_stamp()
            if stamp == self._models_stamp:
                return False
            try:
                det, cls = models.load(self.settings.models_dir, self.settings.data_dir, self.settings.species_off)
            except Exception as e:
                log.warning("models changed in %s but couldn't be loaded yet: %s", self.settings.models_dir, e)
                self.model_load_error = str(e)[:300]      # shown on the Detection models card (labels_status)
                return False
            self.model_load_error = None
            self._remember_heads()                    # the heads the stored labels may come from
            self.detector, self.classifier = det, cls
            self._models_stamp = stamp
            self.ensure_embedder()
            self._refresh_examples()
            log.info("models loaded: detector %s, classifier %s", "installed" if det is not None else "missing",
                     type(cls).__name__)
        try:
            self.check_species_mask(self.reader())
        except Exception:
            log.exception("species mask check after loading the models")
        self.wake()
        return True

    def reload_head(self):
        """Load the species head again from MODELS_DIR (a classifier.json installed from the web app), keeping the
        embedder, then bring the stored labels up to date with it on the worker thread."""
        with self._reload_lock:
            self._remember_heads()
            if hasattr(self.classifier, "set_head"):
                head, kind = models.head_for(self.settings.models_dir, self.settings.data_dir,
                                             models.embedder_of(self.classifier))
                self.classifier.set_head(*head, kind=kind)
                log.info("species classifier: %s (%d classes)", kind, len(head[0]))
            if self._own_models:
                self._models_stamp = self._model_files_stamp()
        self._remember_heads()
        self.check_species_mask(self.reader())
        self.wake()

    def ensure_embedder(self) -> dict | None:
        """The stored embeddings and Teach correction follow the embedder in use (switch.py): after a switch
        (BioCLIP 2 downloaded, or removed), the old model's are put aside, the head is loaded again for the new one,
        and the re-check reads the photos the old model was unsure of again. Returns the switch, or None."""
        clf = self.classifier
        if not teach.has_embedder(clf):
            return None
        try:
            res = switch.ensure(self.reader(), self.settings, clf, self.settings.recheck_below)
        except Exception:
            log.exception("switching the species embedder")
            return None
        if res:
            head, kind = models.head_for(self.settings.models_dir, self.settings.data_dir, models.embedder_of(clf))
            clf.set_head(*head, kind=kind)
            self._refresh_examples()
            self._recheck_wake.set()
        return res

    def recheck_pause(self, on: bool) -> dict | None:
        """Pause or resume the re-check (the web page's and the app's Pause / Resume)."""
        job = recheck.pause(self.reader(), on)
        self._recheck_wake.set()
        return job

    def _retrain_after_switch(self, con):
        """The photos with the owner's labels have been read with the new embedder: train what the owner taught
        again on the new embeddings (if there are enough labels of two kinds), and update the lookalikes."""
        clf = self.classifier
        self._refresh_examples()
        res = {"trained": False, "why": "not enough labels of two kinds yet"}
        try:
            if teach.progress(con, clf, self.settings)["can_train"]:
                info = teach.train(con, clf, self.settings)
                n = con.execute("SELECT count(*) FROM user_labels WHERE label != 'skip' AND length(vec) > 0").fetchone()[0]
                with con:
                    db.set_meta(con, corrections.LEARN_META, n)
                res = {"trained": True, "why": info.get("summary", ""), "after_switch": True}
                self._remember_heads()
        except ValueError as e:
            res = {"trained": False, "why": str(e)}
        self.last_learn = {"at": db.now_local(self.settings.zone), **res}
        log.info("after the embedder switch: %s", res)

    def _remember_heads(self) -> list[str]:
        """Every head the classifier has labeled with, added to DATA_DIR/label_heads.json (teach.KNOWN_FILE).
        The first start of a version that stores label_head takes the labels its own database had (db.PRE7) as
        its own; after that, labels from a restored or merged database are another model's."""
        seen = sorted(getattr(self.classifier, "seen", ()))
        if teach.known_heads(self.settings) is None:
            con = db.connect(self.settings.db_path)
            try:
                pre = con.execute("SELECT 1 FROM detections WHERE label_head = ? LIMIT 1", (db.PRE7,)).fetchone()
            finally:
                con.close()
            return teach.remember_heads(self.settings, ([db.PRE7] if pre else []) + seen)
        return teach.remember_heads(self.settings, seen)

    def request_relabel_other_model(self) -> bool:
        """The admin's "Relabel with this server's model": labels from another model are replaced too, with the
        current head (until the head changes again). False without a species model."""
        if not teach.has_embedder(self.classifier):
            return False
        with self.writer() as con:
            db.set_meta(con, teach.RELABEL_META, self.classifier.fingerprint)
        self.request_reclassify()
        return True

    def labels_status(self) -> dict:
        """Which species model labels the photos, and how many photos have labels from another one."""
        con = self.reader()
        own = self.settings.models_dir / models.OWN_HEAD
        clf = self.classifier
        other = teach.foreign_counts(con, teach.known_heads(self.settings)) if teach.has_embedder(clf) \
            else {"boxes": 0, "photos": 0}
        return {"head": getattr(clf, "kind", None), "classified": teach.has_embedder(clf),
                "own_model": own.exists(), "own_model_error": self.model_load_error,
                "own_model_backup": own.with_name(own.name + ".bak").exists(),
                "other_model": other, "relabel_pending": self.reclassify_pending,
                "relabel_chosen": teach.has_embedder(clf) and db.get_meta(con, teach.RELABEL_META) == clf.fingerprint,
                "max_bytes": models.MAX_HEAD_BYTES, "last_reclassify": self.last_reclassify}

    # ------------------------------------------------------------------ connections
    def reader(self):
        con = getattr(self._local, "con", None)
        if con is None:
            con = self._local.con = db.connect(self.settings.db_path)
        con.wait_for(db.REQUEST_WAIT if db.IN_REQUEST.get() else db.BACKGROUND_WAIT)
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

    def request_selfcheck(self, urgent: bool = False):
        """Check the forecast against the stored photos again (selfcheck.py) on its own thread, soon. urgent: a
        setup change that makes the stored check wrong (a location, the time zone, the visit gap, a camera moved):
        it runs at once, without waiting for queued photos first."""
        if urgent:
            self._selfcheck_urgent.set()
        self._selfcheck_wanted.set()
        self._selfcheck_wake.set()

    def setup_changed(self):
        """Something sun times or hour buckets depend on changed: build the forecast again now, and check it
        against the photos again at once (it rebuilds the forecast with what it finds)."""
        self.request_forecast()
        self.request_selfcheck(urgent=True)

    def relight_moved(self, con, before: dict) -> bool:
        """After a location change: work out dawn/day/dusk/night again for the cameras of every property whose
        location as used moved (places.locations, taken before the change). True if any moved."""
        after = places.locations(con, self.settings)
        moved = {pid for pid in after if after[pid] != before.get(pid)}
        if moved:
            cams = [c for c, pid in places.camera_props(con).items() if pid in moved]
            pipeline.relight(con, self.settings, cams)
        return bool(moved)

    def _selfcheck_hold(self, con, now: float) -> bool:
        """A check that's wanted waits for photos still being read, so a card that's coming in is checked once, not
        after every photo. Only while that's worth it, and never longer than the forecast says
        (selfcheck.QUEUE_WAIT_S, forecast.PCT_WAITING): the queue must be getting shorter (photos that stay
        queued, with no detection models or a storage that's away, aren't waited for), for QUEUE_WAIT_S at most; and
        while photos are queued, a check runs QUEUE_WAIT_S after the one before at the earliest, so a slow import
        isn't checked again after every few photos. now: time.monotonic()."""
        queued = pipeline.queue_counts(con).get("queued") or 0
        w = self._selfcheck_waiting
        if not queued:
            w.update(since=None, queued=None)
            return False
        if w["since"] is None:                         # the first look with photos queued: see if they move
            w.update(since=now, queued=queued)
            return True
        moving, w["queued"] = queued < w["queued"], queued
        if now - w["since"] >= selfcheck.QUEUE_WAIT_S:
            return False
        return moving or (w["ran"] is not None and now - w["ran"] < selfcheck.QUEUE_WAIT_S)

    def _selfcheck_loop(self):
        """The forecast's self-check (selfcheck.py), at low priority: once a day, when asked, and when the photos or
        the setup it checked changed (selfcheck.due). It backtests the forecast on the stored photos, keeps a new
        model setup only if it scores better, and decides whether percentages are reliable enough to show; then
        the forecast is built again with what it found. While photos are being read it waits for them, but never
        longer than the forecast says (_selfcheck_hold); the first check and one after a setup change don't wait."""
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)     # this thread only (Linux)
        except (AttributeError, OSError):
            pass
        # the first check (a new server, or the first start after an upgrade: no model of this version yet) runs
        # within seconds and doesn't wait for queued photos, so the percentages come back within minutes. So does
        # one that's already due at start (the forecast says "Checking…" for it). Others let the server start up
        # first; a setup change in that time is served at once, not after the wait
        try:
            soon = selfcheck.due(self.reader(), s=self.settings)
        except Exception:
            soon = True
        deadline = time.monotonic() + (selfcheck.FIRST_DELAY_S if soon else SELFCHECK_DELAY)
        while not self._stop.is_set() and not self._selfcheck_urgent.is_set():
            left = deadline - time.monotonic()
            if left <= 0:
                break
            self._selfcheck_wake.wait(timeout=left)
            self._selfcheck_wake.clear()
        while not self._stop.is_set():
            timeout = SELFCHECK_WAKE
            try:
                con = self.reader()
                if self._selfcheck_wanted.is_set() or selfcheck.due(con, s=self.settings):
                    m = selfcheck.load(con)
                    # no check yet, a request that can't wait, or a setup the stored check isn't about (also after
                    # a restart, when the request itself is gone): now, whatever is queued
                    now = m is None or self._selfcheck_urgent.is_set() \
                        or m.get("setup") != selfcheck.setup_mark(con, self.settings)
                    if not now and self._selfcheck_hold(con, time.monotonic()):
                        timeout = SELFCHECK_QUEUE_LOOK
                    else:
                        self._selfcheck_wanted.clear()
                        self._selfcheck_urgent.clear()
                        job = self.jobs.begin("selfcheck", "Checking forecast accuracy")
                        try:
                            selfcheck.save(con, selfcheck.run(con, self.settings))
                        finally:
                            job.end()
                        self._selfcheck_waiting.update(since=None, queued=None, ran=time.monotonic())
                        self.request_forecast()
                else:
                    self._selfcheck_waiting.update(since=None, queued=None)
            except Exception:
                log.exception("forecast self-check failed")
            self._selfcheck_wake.wait(timeout=timeout)
            self._selfcheck_wake.clear()

    def request_recount(self):
        """Recount every photo from its stored detections (recount.py) on the worker thread, soon."""
        self._recount_wanted.set()
        self._wake.set()

    def _refresh_examples(self):
        try:
            corrections.refresh_examples(self.reader(), self.classifier)
        except Exception:
            log.exception("lookalike examples")

    def request_learning(self):
        """After the owner's labels changed ("Wrong animal?", Undo, the Teach page): update the lookalikes, train
        again when it's due, and re-check the stored photos, on the re-check thread (_recheck_loop), soon. The
        counts of the photos fixed are already up to date (corrections.apply)."""
        self._learn_wanted.set()                 # the lookalikes too (_learn): the answer to a fix waits for nothing
        self._recheck_wake.set()
        self.request_forecast()
        self.objects_soon()

    def objects_soon(self):
        """The owner marked something as no animal, or changed the remembered objects (statics.py): work out what counts
        again on a thread of its own, soon."""
        self._objects_wanted.set()

    def objects_now(self) -> int:
        """What _objects_loop does, here and now. Returns how many photos were counted again."""
        con = self.reader()
        statics.remember(con, self.settings)
        n = statics.settle(con, self.settings, stop=self._stop.is_set)
        if n:
            self.request_forecast()
        return n

    def _objects_loop(self):
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)   # this thread only (Linux)
        except (AttributeError, OSError):
            pass
        while not self._stop.is_set():
            self._objects_wanted.clear()
            try:
                self.objects_now()
            except Exception:                         # what's left is kept in the database: again at the next change
                log.exception("remembered objects")
            self._objects_wanted.wait(timeout=600)

    def recheck_status(self) -> dict | None:
        return recheck.state(self.reader())

    def _learn(self, con):
        clf = self.classifier
        self._refresh_examples()
        res = {"trained": False, "why": "no species model"}
        if teach.has_embedder(clf):
            try:
                res = corrections.learn(con, clf, self.settings)
            except ValueError as e:
                res = {"trained": False, "why": str(e)}
        self.last_learn = {"at": db.now_local(self.settings.zone), **res}
        if res["trained"]:
            self._remember_heads()
            with con:
                db.set_meta(con, recheck.TRAINED_META, clf.fingerprint)
            self.request_reclassify()                 # a new head: the worker relabels every box (_apply_head)
        elif teach.has_embedder(clf):
            recheck.request(con, recheck.EVERY, "Checking your photos again with what you taught it",
                            self.settings.zone)

    def learn_now(self) -> dict | None:
        """What _recheck_loop does after a correction, here and now on this thread (tests, the CLI): learn, then run
        the whole re-check job. Returns the finished job, if there was one."""
        con = self.reader()
        self._learn_wanted.clear()
        self._learn(con)
        return self.recheck_now()

    def recheck_now(self, max_steps: int | None = None) -> dict | None:
        """Run the re-check job here and now on this thread (tests, the CLI), as _recheck_loop does: until it's
        done, paused, or max_steps. Returns the last state of the job."""
        con = self.reader()
        job, n = None, 0
        while recheck.state(con) is not None and (max_steps is None or n < max_steps):
            job = recheck.step(con, self.classifier, self.settings, known=self._remember_heads(), source=self.storages)
            n += 1
            if job is None or job.get("paused"):
                break
            if job.pop("retrain", False):
                self._retrain_after_switch(con)
                cur = recheck.state(con)
                if cur is not None and cur.get("id") == job.get("id"):
                    cur.pop("retrain", None)
                    with con:
                        recheck._save(con, cur)
        return job

    def _recheck_loop(self):
        """The re-check job (recheck.py) on a thread of its own, at a low priority: after a correction, and at
        start if one was cut short. Waits while new photos are queued (they come first)."""
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)   # this thread only (Linux)
        except (AttributeError, OSError):
            pass
        con = self.reader()
        self._refresh_examples()
        while not self._stop.is_set():
            if self._learn_wanted.is_set():
                self._learn_wanted.clear()
                try:
                    self._learn(con)
                except Exception:
                    log.exception("learning from a correction failed")
            job, tracker = recheck.state(con), None
            outcome = "stopped"
            try:
                while job is not None and not self._stop.is_set() and not self._learn_wanted.is_set():
                    if not teach.has_embedder(self.classifier):
                        break
                    if pipeline.queue_counts(con).get("queued"):
                        self._stop.wait(20)
                        continue
                    if tracker is None:
                        tracker = self.jobs.begin("recheck", job.get("reason") or "Checking photos again",
                                                  job.get("total"))
                    job = recheck.step(con, self.classifier, self.settings, known=self._remember_heads(),
                                       source=self.storages)
                    if job is not None and job.get("paused"):
                        break
                    if job is not None and job.pop("retrain", False):
                        self._retrain_after_switch(con)
                        cur = recheck.state(con)
                        if cur is not None and cur.get("id") == job.get("id"):
                            cur.pop("retrain", None)
                            with con:
                                recheck._save(con, cur)
                    if job is None or job.get("finished"):
                        if job:
                            tracker.update(job.get("done"), job.get("total"))
                            outcome = "done"
                        if job and job.get("photos"):
                            self.request_forecast()
                        break
                    tracker.update(job["done"], job["total"])
                    self._stop.wait(0.05)
            except Exception:
                outcome = "failed"
                log.exception("re-check failed")
            finally:
                if tracker is not None:
                    tracker.end(outcome)
            if job is not None and job.get("photos"):
                self.request_forecast()
            self._recheck_wake.wait(timeout=600)
            self._recheck_wake.clear()

    def request_reclassify(self):
        """Relabel every stored embedding with the current head, then recount (after training), soon."""
        self._reclassify_wanted.set()
        self._wake.set()

    @property
    def reclassify_pending(self) -> bool:
        return self._reclassify_wanted.is_set()

    def odd_notice(self) -> dict | None:
        """db.odd_notice, looked up again only when the counts changed (the page asks for the status often)."""
        con = self.reader()
        key = db.get_meta(con, "counts_changed_at"), db.get_meta(con, db.ODD_SEEN_META)
        if self._odd is None or self._odd[0] != key:
            self._odd = key, db.odd_notice(con)
        return self._odd[1]

    @property
    def recount_pending(self) -> bool:
        return self._recount_wanted.is_set()

    def update_settings(self, changes: dict):
        """Save settings from the web app and apply them to the running server."""
        with self._settings_lock:
            old = settings_store.snapshot(self.settings)
            if "thumb_warmup_mb_s" in changes:     # saved together, so a 0 (automatic) is never read as the old "off"
                changes = {"thumb_warmup": self.settings.thumb_warmup, **changes}
            with self.writer() as con:
                settings_store.save(con, changes)
            settings_store.apply(self.settings, changes)
            with db.patient():                   # it's saved: what follows from it is always finished too
                self._after_settings(old)

    def change_source(self, spec: str, remap: bool = False) -> dict | None:
        """Switch the photo source. With remap, the new folder must be one level above or below the current one:
        the photos already known are moved to their new paths first (reroot.py), so none is processed again.
        Polls wait meanwhile, so nothing is queued from the old folder's paths in between."""
        result = None
        with self._source_lock:
            if remap:
                rel = root_relation(self.settings.source, spec)
                if rel is None:
                    raise reroot.RerootError("re-mapping works only for the folder one level above or below the "
                                             "current one")
                listing = {e.path: e.size for e in open_source(spec, self.settings.data_dir).list()}
                with self.writer() as con:
                    result = reroot.apply(con, self.settings, *rel, listing, sid=self.storages.default or 1)
                log.info("photo source moved %s '%s': %d photos re-mapped, cameras added %s, removed %s",
                         "into" if rel[0] == "strip" else "out of", rel[1], result["moved"],
                         result["cameras_added"], result["cameras_removed"])
            self._keep_queue = remap             # re-mapped: the queued photos moved with the rest
            try:
                with db.patient() if remap else nullcontext():    # the photos have moved already
                    self.update_settings({"source": spec})
            finally:
                self._keep_queue = False
        if result and result["moved"]:
            self.request_recount()               # repeat flags are per camera; rebuilds the forecast when done
            self.request_forecast()
        return result

    def reset_setting(self, key: str):
        with self._settings_lock:
            old = settings_store.snapshot(self.settings)
            with self.writer() as con:
                settings_store.reset(con, key)
            setattr(self.settings, key, getattr(self.env_settings, key))
            with db.patient():
                self._after_settings(old)

    def _after_settings(self, old: dict):
        s = self.settings
        changed = {k for k, v in settings_store.snapshot(s).items() if old[k] != v}
        if "source" in changed:
            dsid = self._point_default(s.source)
            if not self._keep_queue and dsid is not None:
                with self.writer() as con:
                    dropped = reroot.drop_queue(con, dsid)
                    # "Process them again from this folder": the photos from before aren't taken for moved ones
                    db.set_meta(con, photosync.moves_key(dsid), db.now_local(s.zone))
                if dropped["dropped"]:
                    log.info("photo source changed: %d photos the old one queued are dropped, cameras removed %s",
                             dropped["dropped"], dropped["cameras_removed"])
            self._swap_source()
            self.last_poll_error = None
            self._source_back()
            self.photo_trouble.ok()
            self._poll_now.set()
            log.info("photo source is now %s", self.source.describe())
            self.warmer.kick()
        if "photo_reads" in changed:
            set_limit = getattr(getattr(self.source, "inner", self.source), "set_limit", None)
            if set_limit is not None:
                set_limit(s.photo_reads or None)      # 0: the default for its kind (sources/pool.py)
        if {"thumb_warmup", "thumb_warmup_mb_s"} & changed and s.thumb_warmup:
            self.warmer.kick()
        if "poll_minutes" in changed:
            self._poll_now.set()
        if {"lat", "lon"} & changed:
            # weather is cached per point, so nothing to drop; properties without their own location moved,
            # so their sightings' dawn/day/dusk/night change
            with self.writer() as con:
                cams = [r[0] for r in con.execute("SELECT c.camera FROM cameras c JOIN properties p "
                                                  "USING (property_id) WHERE p.lat IS NULL OR p.lon IS NULL")]
                pipeline.relight(con, s, cams)
        if "tz" in changed:
            self._after_tz()
        if "visit_gap_minutes" in changed:
            with self.writer() as con:
                pipeline.regroup_all(con, s)
        if "species_off" in changed and hasattr(self.classifier, "set_species_off"):
            # relabel every box with a stored embedding and recount the photos that change (teach.reclassify);
            # boxes without one are classified with the new mask by the backfill
            self.classifier.set_species_off(s.species_off)
            self.request_reclassify()
        if "recheck_below" in changed:
            with self.writer() as con:
                recheck.rethreshold(con, s.recheck_below)
            self._recheck_wake.set()
        if {"min_animal_conf", "repeat_filter"} & changed:
            self.request_recount()           # rebuilds the forecast when done
        if {"lat", "lon", "weather_enabled", "visit_gap_minutes", "tz"} & changed:
            self.request_forecast()
        if {"lat", "lon", "visit_gap_minutes", "tz"} & changed:
            # sun times or hour buckets moved: the stored check is about the old ones (a time zone's photo times
            # are updated first: the check runs again when that's done too, _retime)
            self.request_selfcheck(urgent=True)
        if {"season_opener", "rut_peak"} & changed:
            # the forecast's notes and each sit's past record follow the dates now; the check finds out whether
            # they help the percentages, at once too (not after the queued photos: the owner is looking at it)
            self.setup_changed()
        if "update_check" in changed:
            self.updates.kick()
        if {"sftp_enabled", "sftp_mode", "sd_import", "source"} & changed:
            self._apply_storage(changed | ({"sd_import"} if "source" in changed else set()))

    def _after_tz(self):
        """A new time zone. Stored times are local wall-clock times, so: weather (fetched in the old zone's local
        time) is dropped and fetched again; cameras whose clock mode depends on daylight saving time (always_dst,
        always_std) get their photo times worked out again from the stored camera times, as on a clock change
        (request_retime: no photo is processed again); every other sighting's dawn/day/dusk/night is worked out
        again from the new zone's sun times. Cameras on 'local' keep their times: they show local time."""
        s = self.settings
        with self.writer() as con:
            con.execute("DELETE FROM weather_hourly")
            con.execute("DELETE FROM weather_forecast")
            con.execute("DELETE FROM meta WHERE key LIKE 'forecast_wx_fetched%'")
            cams = [r[0] for r in con.execute("SELECT camera FROM cameras WHERE clock != 'local'")]
            self.request_retime(con, cams)
            pipeline.relight(con, s, [r[0] for r in con.execute("SELECT camera FROM cameras WHERE clock = 'local'")])
        log.info("time zone is now %s", s.tz)
        self.retime_soon()

    # ------------------------------------------------------------------ photo times (time zone, camera clocks)
    def request_retime(self, con, cameras):
        """Work these cameras' photo times out again from the stored camera times, on the worker thread: after a
        time zone or clock change. Written in the caller's transaction (it survives a restart); call
        retime_soon() once that's committed."""
        if not cameras:
            return
        pending = json.loads(db.get_meta(con, RETIME_META) or "{}")
        for cam in cameras:
            pending[cam] = pending.get(cam, 0) + 1    # a request made while one runs is done again
        db.set_meta(con, RETIME_META, json.dumps(pending))

    def _retime_clock_changes(self, con):
        """Once after an upgrade: cameras that never change their clocks (always_dst, always_std) had the hour around
        each clock change an hour off (astro.corrected_time). Only a camera with such a photo is worked out again."""
        if db.get_meta(con, CLOCK_META) is not None:
            return
        z, off = self.settings.zone, []
        for cam in con.execute("SELECT camera, clock, offset_hours FROM cameras WHERE clock != 'local'").fetchall():
            for r in con.execute("SELECT cam_time, ts FROM photos WHERE camera = ? AND status = 'done'", (cam["camera"],)):
                if db.usable_ts(r["cam_time"]) and r["ts"] != astro.corrected_time(
                        db.parse_ts(r["cam_time"]), cam["clock"], cam["offset_hours"], z).strftime("%Y-%m-%dT%H:%M:%S"):
                    off.append(cam["camera"])
                    break
        with self.writer() as w:
            self.request_retime(w, off)
            db.set_meta(w, CLOCK_META, "1")

    def retime_soon(self):
        self._retime_wanted.set()
        self._forecast_wanted.set()                   # rebuilt once the times are updated (work_once)
        self._wake.set()

    @property
    def retime_pending(self) -> bool:
        return self._retime_wanted.is_set()

    def _retime_safely(self, con) -> bool:
        try:
            return self._retime(con)
        except Exception as e:
            log.exception("updating photo times failed")
            if db.is_busy(e):
                self._retime_wanted.set()         # done again from the start at the next look
            return False

    def _retime(self, con) -> bool:
        """Do the pending photo-time updates (request_retime), some of a camera's photos per short transaction (one
        cut short is done again from the start, with the same result), then the repeat flags around them, like after
        new photos. Returns True if anything was done."""
        if not self._retime_wanted.is_set():
            return False
        self._retime_wanted.clear()
        pending = json.loads(db.get_meta(con, RETIME_META) or "{}")
        if not pending:
            return False
        s = self.settings
        q = ",".join("?" * len(pending))
        total = con.execute(f"SELECT count(*) FROM photos WHERE status = 'done' AND camera IN ({q})",
                            list(pending)).fetchone()[0]
        job = self.jobs.begin("retime", "Updating photo times", total)
        done, stats = 0, {"photos": 0, "changed": 0, "requeued": 0}
        try:
            for cam, n in pending.items():
                recount._immediate(con)
                try:
                    st = pipeline.retime_camera(con, cam, s, on_photo=lambda i: job.update(done + i),
                                                between=lambda: recount._immediate(con))
                    now = json.loads(db.get_meta(con, RETIME_META) or "{}")
                    if now.get(cam) == n:              # not asked again meanwhile
                        now.pop(cam)
                    db.set_meta(con, RETIME_META, json.dumps(now))
                    con.commit()
                except Exception:
                    con.rollback()
                    raise
                done += st["photos"]
                job.update(done)
                for k in stats:
                    stats[k] += st[k]
            if s.repeat_filter:                   # repeats are found within hours of each photo: as after new photos
                around = [(r[0], r[1]) for r in con.execute(
                    f"SELECT camera, ts FROM photos WHERE status = 'done' AND {db.TS_OK} AND camera IN ({q})",
                    list(pending))]
                if around:
                    recount.recount(con, s, around=around, requeue=False)
            with con:
                db.set_meta(con, "counts_changed_at", db.now_local(s.zone))
        finally:
            job.end()
        if stats["requeued"]:
            log.warning("photo times: %d photos had no stored camera time and are read again", stats["requeued"])
        log.info("photo times updated for %s: %s", ", ".join(pending), stats)
        if stats["changed"]:
            self.request_selfcheck(urgent=True)   # the hours the check looked at moved
        return True

    def reset_camera(self, con, camera: str):
        pipeline.reset_camera(con, camera, self.settings)

    # ------------------------------------------------------------------ share links
    def link_ack(self, name: str) -> dict | None:
        raw = db.get_meta(self.reader(), "share_link_ack:" + name)
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            return None

    def record_link_ack(self, name: str, kind: str = "", host: str = ""):
        """The user checked the share-link disclaimer: when, which version, and which connection it covers."""
        ack = {"accepted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "version": sharelink.DISCLAIMER_VERSION, "source": f"rclone:{name}:", "kind": kind, "host": host}
        old = self.link_ack(name) or {}
        ack["kind"], ack["host"] = kind or old.get("kind", ""), host or old.get("host", "")
        with db.patient(), self.writer() as con:      # the connection it belongs to is saved already
            db.set_meta(con, "share_link_ack:" + name, json.dumps(ack))
        return ack

    def forget_link(self, name: str):
        with db.patient(), self.writer() as con:
            con.execute("DELETE FROM meta WHERE key = ?", ("share_link_ack:" + name,))

    def link_status(self) -> dict | None:
        """For a share-link photo source: its acceptance, and whether reading is paused until it's accepted."""
        name = link_name(self.settings.source)
        if not name:
            return None
        ack = self.link_ack(name)
        return {"name": name, "accepted_at": (ack or {}).get("accepted_at"), "version": (ack or {}).get("version"),
                "current_version": sharelink.DISCLAIMER_VERSION, "ok": sharelink.ack_ok(ack),
                "paused": bool(getattr(self.source, "paused", False)), "reminder": sharelink.REMINDER}

    # ------------------------------------------------------------------ storages (storages.py)
    def _point_default(self, spec: str) -> int | None:
        """The photo source setting changed (the folder picker's "use", the library, the first upload): the default
        storage now reads there. A place that is a storage already becomes the default instead; one removed before
        comes back with its photos."""
        with self.writer() as con:
            dsid = storages.default_id(con)
            other = storages.by_spec(con, spec)
            if other is not None and other["source_id"] != dsid:
                storages.add(con, spec)
                storages.make_default(con, other["source_id"])
                return other["source_id"]
            if dsid is None:
                dsid, _ = storages.add(con, spec)
                storages.make_default(con, dsid)
            else:
                storages.repoint(con, dsid, spec)
            return dsid

    def _open_all(self, given=None, only: set[int] | None = None):
        """Open every storage read now (and close what's no longer read). given: a source object for the default
        storage (tests). only: open these again, keep the rest as they are."""
        con = self.reader() if hasattr(self, "_local") else db.connect(self.settings.db_path)
        act = storages.active(con)
        dsid = storages.default_id(con)
        self._all_specs = {r["source_id"]: r["spec"] for r in storages.rows(con, removed=True)}
        old = self.storages
        new = {}
        for r in act:
            sid = r["source_id"]
            if given is not None and sid == dsid:
                new[sid] = given
            elif only is not None and sid not in only and sid in old.srcs:
                new[sid] = old.srcs[sid]
            else:
                new[sid] = self._open_source(r["spec"])
        op = storages.Open(new, dsid, {r["source_id"]: r["spec"] for r in act})
        op.down = {x for x in old.down if x in new and (only is None or x not in only)}
        op.last_sid = old.last_sid
        self.storages = op
        for sid, src in old.srcs.items():
            if new.get(sid) is not src:
                close_source(src)
        if dsid is not None and self.settings.source != self._all_specs.get(dsid):
            self.settings.source = self._all_specs[dsid]

    @property
    def source(self):
        """The default storage's photo source (the photo source of old: "the" source wherever one is meant)."""
        return self.storages.for_id(self.storages.default)

    @source.setter
    def source(self, src):
        self.storages.srcs[self.storages.default] = src

    def source_for(self, sid: int | None):
        """The photo source to read a photo of storage sid from (a stopped or removed one reads nothing)."""
        return self.storages.for_id(self.storages.default if sid is None else sid)

    def _gallery_thumb(self, row, data: bytes) -> None:
        """The Gallery's small picture of a photo just read, while its file is at hand (10 to 30 ms). Never a reason for the
        photo to fail: a picture that can't be made now is made when it's looked at."""
        if not self.settings.thumb_warmup or not self.gallery_cache.room():
            return
        try:
            name = gallery.thumb_name(self.spec_for(row["source_id"]), row["path"], row["size"])
            if self.gallery_cache.get(name) is None:
                self.gallery_cache.put(name, gallery.picture(data, gallery.THUMB_PX))
        except Exception as e:
            log.debug("no small picture made for the gallery: %s", type(e).__name__)

    def spec_for(self, sid: int | None) -> str:
        """A storage's spec, also of one removed (thumbnail cache names, photocache.key)."""
        sid = self.storages.default if sid is None else sid
        if sid == self.storages.default:
            return self.settings.source or ""      # the photo source setting is the default storage's spec
        return self._all_specs.get(sid) or self.storages.spec(sid)

    def can_write(self, spec: str) -> str | None:
        """None if imports and uploads could be saved on this storage; else why not, in plain words."""
        t = uploads.target(self.settings, spec=spec)
        if t.kind is None:
            return t.problem or "it can't take writes"
        return "it's a folder this server can only read" if t.becomes_source else None

    def storage_labels(self) -> dict[int, str]:
        con = self.reader()
        return {r["source_id"]: r["short"] for r in storages.labelled(
            storages.rows(con, removed=True), self.settings.data_dir, storage.library_source(self.settings))}

    def storages_changed(self, why: str = "", reopen: set[int] | None = None) -> dict | None:
        """After storages were added, stopped, started, removed or the default picked: settle the default (a
        note when it moved by itself), open what's read now, and look for photos."""
        with db.patient():                       # the change itself is saved
            return self._storages_changed(why, reopen)

    def _storages_changed(self, why: str, reopen: set[int] | None) -> dict | None:
        with self.writer() as con:
            note = storages.settle(con, self.can_write, self.storage_labels(), why)
            dsid = storages.default_id(con)
            spec = storages.get(con, dsid)["spec"] if dsid is not None else None
        with self._settings_lock:
            old_source = self.settings.source
            self._open_all(only=reopen)
            if spec and spec != old_source:          # the default moved: its spec is "the photo source" setting
                with self.writer() as con:
                    settings_store.save(con, {"source": spec})
                self.settings.source = spec
                self._apply_storage({"sd_import"})    # the SD-card helper copies to the new place
        self._retry_failed.set()
        self._poll_now.set()
        self.warmer.kick()
        self.hasher.kick()
        return note

    def add_storage(self, spec: str, make_default: bool = False) -> dict:
        """One more storage read at the same time as the others (or one removed or stopped before, back with its
        photos). Its folders are read right away, as the camera named like each (Folders & cameras changes that)."""
        with self.writer() as con:
            sid, there = storages.add(con, spec)
            if make_default:
                storages.make_default(con, sid)
                storages.clear_note(con)
        note = self.storages_changed(reopen={sid})
        self.folders.forget(sid)
        self.tidy.forget(sid)
        try:
            self.tidy.scan(sid, wait=False)       # a quick look for loose photos at its top (the offer to tidy them)
        except Exception as e:
            log.warning("tidy: couldn't start the quick look at storage %s: %s", sid, e)
        log.info("storage %s added: %s", sid, self.storage_labels().get(sid))
        return {"id": sid, "already": there, "default_note": note}

    def stop_storage(self, sid: int, on: bool = False) -> dict:
        """Stop (or start again) reading a storage. Its photos and results stay either way."""
        with self.writer() as con:
            r = storages.get(con, sid)
            if r is None or r["removed_at"] or not r["spec"]:
                raise LookupError("no such storage")
            if not on and r["enabled"] and len(storages.active(con)) == 1:
                raise ValueError("it's the only storage the server reads: add another one first")
            storages.set_enabled(con, sid, on)
        note = self.storages_changed("was stopped" if not on else "", reopen={sid})
        self.storages.down.discard(sid)
        return {"default_note": note}

    def make_default_storage(self, sid: int) -> dict:
        with self.writer() as con:
            r = storages.get(con, sid)
            if r is None or r["removed_at"] or not r["enabled"] or not r["spec"]:
                raise LookupError("only a storage that's read now can be the default")
            storages.make_default(con, sid)
            storages.clear_note(con)
        self.storages_changed()
        return {"default": sid, "writable": self.can_write(self.spec_for(sid)) is None,
                "problem": self.can_write(self.spec_for(sid))}

    def remove_storage(self, sid: int, drop_photos: bool = False) -> dict:
        with self._source_lock:
            with self.writer() as con:
                r = storages.get(con, sid)
                if r is None or r["removed_at"] or not r["spec"]:
                    raise LookupError("no such storage")
                if r["enabled"] and len(storages.active(con)) == 1:
                    raise ValueError("it's the only storage the server reads: add another one first")
                was_default = bool(r["is_default"])
                out = folders.remove_storage(con, self.settings, sid, drop_photos)
        note = self.storages_changed("was removed" if was_default else "")
        self.storages.down.discard(sid)
        self.storage_state.pop(sid, None)
        self.folders.forget(sid)
        if out["photos_removed"]:
            self.request_recount()
            self.request_forecast()
        return {**out, "default_note": note}

    SAVE_WAIT = 30          # seconds Save in Folders & cameras waits for a sync or a source change to finish

    def save_folders(self, picks: list[dict]) -> dict:
        if not self._source_lock.acquire(timeout=self.SAVE_WAIT):
            raise folders.Busy("the server is busy changing its photos (a sync or a storage change), so nothing was "
                               "saved yet. Your picks are still here: press Save changes again in a minute.")
        try:
            with self.writer() as con:
                out = folders.save(con, self.settings, picks)
        finally:
            self._source_lock.release()
        if out["moved"]:
            self.request_recount()               # repeat flags are per camera; rebuilds the forecast when done
        self.request_forecast()
        if out["read_on"]:
            self._retry_failed.set()
            self._poll_now.set()                 # newly checked folders: read now
        self.warmer.kick(new_photos=True)
        return out

    def storage_status(self) -> list[dict]:
        """Each storage with its words, state and counts, for Folders & cameras and Status. Never a secret."""
        con = self.reader()
        counts = {r[0]: r[1] for r in con.execute("SELECT source_id, count(*) FROM photos GROUP BY source_id")}
        out = []
        for r in storages.labelled(storages.rows(con), self.settings.data_dir, storage.library_source(self.settings)):
            sid = r["source_id"]
            st = self.storage_state.get(sid, {})
            src = self.storages.srcs.get(sid)
            paused = getattr(src, "MESSAGE", "") if getattr(src, "paused", False) else ""
            state = "stopped" if not r["enabled"] else "paused" if paused else "down" if sid in self.storages.down \
                else "ok" if st.get("last_ok") else "waiting"
            out.append({"id": sid, "kind": r["kind"], "short": r["short"], "where": r["where"], "name": r["name"],
                        "detail": r["detail"], "default": bool(r["is_default"]), "enabled": bool(r["enabled"]),
                        "state": state, "last_ok": st.get("last_ok"), "down_since": st.get("down_since"),
                        "error": st.get("error") if state == "down" else (paused.removeprefix("Paused: ") or None),
                        "photos": counts.get(sid, 0), "writable": self.can_write(r["spec"]) is None})
        return out

    def _open_source(self, spec: str | None = None):
        """The photo source; a share link whose disclaimer isn't accepted (or was accepted in an older version)
        stays paused: nothing is listed or read from it until the user accepts it again. A connection this server
        no longer supports (connect.problem: a removed service, or a Google Drive or OneDrive sign-in with more than
        read access) is paused the same way, with its reason, until it's removed or connected again. Photos
        already on the server are kept either way."""
        s = self.settings
        spec = spec if spec is not None else s.source
        src = open_source(spec, s.data_dir, reads=s.photo_reads or None)
        p = source_problem(spec, s.data_dir)
        if p:
            log.warning("photo source isn't used: %s", p["message"])
            return PausedSource(src, "Paused: " + p["message"])
        name = link_name(spec)
        if name and not sharelink.ack_ok(self.link_ack(name)):
            log.warning("photo source is a share link without an accepted warning: paused")
            return PausedSource(src)
        return src

    def _swap_source(self, only: set[int] | None = None):
        """Open the storages again (all, or only these) and stop the old ones' shared connections
        (sources/pool.py)."""
        self._open_all(only=only if only is not None else {self.storages.default})

    def reopen_source(self, name: str | None = None):
        """Open again the storages on this connection (all of them without a name): its sign-in, password or
        share-link acceptance changed."""
        only = {sid for sid, spec in self.storages.specs.items() if name is None or spec.startswith(f"rclone:{name}:")}
        with self._settings_lock:
            self._swap_source(only)
            self.last_poll_error = None
            self.photo_trouble.ok()
            self._poll_now.set()
        self.warmer.kick()

    def status_extra(self) -> dict:
        problem = source_problem(self.settings.source, self.settings.data_dir)
        return {"photos_unavailable": photocache.unavailable(self.source, problem, self.photo_trouble),
                "source": self.source.describe(), "detector_installed": self.detector is not None,
                "source_text": source_text(self.settings.source, self.settings.data_dir),
                "share_link": self.link_status(),
                "source_problem": problem, "storages": self.storage_status(),
                "imports_waiting": self.forward.status() if self.forward.state.get("waiting") else None,
                "default_note": storages.note(self.reader()),
                "photos_at_risk": self.drive.at_risk(),
                "classifier": type(self.classifier).__name__,
                "species_head": getattr(self.classifier, "kind", None), "last_poll": self.last_poll,
                "last_poll_error": self.last_poll_error, "poll_minutes": self.settings.poll_minutes,
                **self.updates.status()}       # update_check, update_available, latest_version, checked_at, release_url

    def activity_status(self, queue: dict) -> dict:
        """What's happening with photos right now (progress.snapshot), for /api/v1/status. Admin only."""
        paused = None
        if getattr(self.source, "paused", False):
            paused = getattr(self.source, "MESSAGE", "") or "the photo source is paused"
            paused = paused.removeprefix("Paused: ")
        imp = self.hub.active()
        copy = self.hub.api(imp) if imp is not None and imp.state in ("copying", "verifying") else None
        out = progress.snapshot(self.activity.facts(), queue, now_local=db.now_local(self.settings.zone),
                                last_poll=self.last_poll, poll_minutes=self.settings.poll_minutes,
                                detector_installed=self.detector is not None, paused_reason=paused,
                                poll_error=self.last_poll_error, copy=copy, copies=self.hub.copying(),
                                jobs=self.jobs.list())
        out["linkcheck"] = self.photo_check.status()     # counts only: the paths come from the admin route
        return out

    # ------------------------------------------------------------------ loops
    def sync_lock(self):
        """Held while Sync photos with storage changes the database (photosync.py): no poll queues photos and the
        photo source doesn't change meanwhile."""
        return self._source_lock

    def after_sync(self, result: dict):
        if result["moved"] or result["removed"]:
            self.request_recount()               # repeat flags are per camera; rebuilds the forecast when done
        self.request_forecast()
        self._wake.set()                         # the photos it queued
        self.warmer.kick(new_photos=True)

    def _source_back(self):
        """The photo source changed or answers again: photos that couldn't be read meanwhile are tried again, the
        ones that failed (next poll) and the processed ones that wait to be processed again (recount: they were
        put back as they were, pipeline.redo_failed)."""
        self._retry_failed.set()
        self.request_recount()

    def poll_once(self):
        """Look for new photos on every storage read now, one after another (never all at once), each inside its own
        read limit. A storage that doesn't answer is noted and skipped: the others are read as usual. Imports
        waiting on this server are sent to the default storage first (forward.py)."""
        self.activity.check_started()
        n = 0
        errors = []
        try:
            self.forward.run_once()
            retry = self._retry_failed.is_set() or self.last_poll_error is not None
            self._retry_failed.clear()
            labels = None
            for sid, src in self.storages.items():
                was_down = sid in self.storages.down
                st = self.storage_state.setdefault(sid, {})
                try:
                    self.copies.recover(sid)         # a copy renamed for its check when the storage went away
                    # the listing (minutes for a big remote storage) is made without the lock, so Save in Folders
                    # & cameras or Sync never waits for it; only queueing what it found holds the lock
                    listed_at, mono = db.now_local(self.settings.zone), time.monotonic()
                    if self.tidy.touched(sid, mono):
                        continue                     # photos are being moved there: looked at when it's done
                    entries = src.list()
                    with self._source_lock:
                        if self.storages.srcs.get(sid) is not src or self.tidy.touched(sid, mono):
                            continue                 # closed meanwhile (a storage changed), or photos moved there
                        stats = {}
                        n += pipeline.ingest(self.reader(), src, self.settings, retry_failed=retry or was_down,
                                             sid=sid, entries=entries, listed_at=listed_at, stats=stats)
                    if stats.get("moved"):
                        self.request_recount()       # repeat flags are per camera; rebuilds the forecast when done
                        self.request_forecast()
                except Exception as e:           # storage offline, rclone misconfigured...
                    labels = labels or self.storage_labels()
                    if sid not in self.storages.down:
                        st["down_since"] = db.now_local(self.settings.zone)
                    self.storages.down.add(sid)
                    st["error"] = str(e)[:500]
                    errors.append((sid, str(e)[:500]))
                    log.warning("poll of %s failed: %s", labels.get(sid, sid), e)
                    continue
                st.update(last_ok=db.now_local(self.settings.zone), error=None, down_since=None)
                if was_down:
                    self.storages.down.discard(sid)
                    self.request_recount()               # processed photos put back while it was down: again
                    self.hasher.kick()                   # older photos to fingerprint there
            if errors and retry:
                self._retry_failed.set()
            was_any_down = self.last_poll_error is not None
            if errors:
                many = len(self.storages.srcs) > 1
                self.last_poll_error = "; ".join((f"{(labels or {}).get(sid, sid)}: " if many else "") + e
                                                 for sid, e in errors)[:500]
            else:
                self.last_poll_error = None
            warm_again = (was_any_down and not errors) or self.photo_trouble.source_down()
            if not errors and self.photo_trouble.source_down():  # the web app may try photos again
                self.photo_trouble.ok()
            if n:
                self._wake.set()
            if warm_again:
                self.warmer.kick(new_photos=True)      # thumbnails it stopped on when the source went away
            self.warmer.kick_if_room()
            if self.forward.state.get("waiting") and self.storages.default not in self.storages.down:
                self.forward.run_once()              # the default storage answers again: send what waits now
        finally:
            self.activity.check_ended(n, bool(errors))
        self._last_poll = clock.now(timezone.utc)

    @property
    def last_poll(self) -> str | None:
        """When the photo source was last checked, in the server's local time. Kept as a moment, not as text: after
        the time zone changed (first-run setup), a check minutes old read "2 h ago"."""
        at = self._last_poll
        return at and at.astimezone(self.settings.zone).replace(tzinfo=None).isoformat(timespec="seconds")

    def work_once(self) -> int:
        """Drain the queue, then recount what needs it. Returns photos processed. Rebuilds the forecast when
        anything changed."""
        n = 0
        self.maybe_reload_models()
        con = self.reader()
        try:
            if merge.recover(self.settings, con):   # a merge cut short by a crash: taken back before anything else
                self.request_recount()
        except Exception:
            log.exception("a merge that was cut short couldn't be taken back yet")
        started = db.now_local(self.settings.zone)
        retimed = self._retime_safely(con)          # before the queue: a time zone or clock change is quick
        if self.detector is not None and any(not getattr(x, "paused", False) for _, x in self.storages.items()):
            self.activity.pass_begin()
            try:
                while not self._stop.is_set() and pipeline.process_one(con, self.storages, self.detector,
                                                                      self.classifier, self.settings, self._gallery_thumb):
                    n += 1
                    self.activity.photo_done()
                    retimed = self._retime_safely(con) or retimed      # asked for while photos are processed
                    if n % 100 == 0:
                        log.info("worker: %d photos processed, %s", n, pipeline.queue_counts(con))
            finally:
                self.activity.pass_end(db.now_local(self.settings.zone), self._stop.is_set())
            if n:
                self.warmer.kick(new_photos=True)      # thumbnails of the new sightings
        recounted = retimed
        try:
            recounted = self._apply_head(con) or recounted
        except Exception:
            log.exception("reclassify failed")
        try:
            if self._recount_wanted.is_set():
                self._recount_wanted.clear()
                job = self.jobs.begin("recount", "Recounting sightings")
                try:
                    recount.recount(con, self.settings)
                finally:
                    job.end()
                recounted = True
                # every count may have changed (min_animal_conf, repeat_filter, a merge, Recount): the stored check
                # scored the old ones, so it runs again on the new ones
                self.request_selfcheck()
            elif n and (self.settings.repeat_filter or statics.any_remembered(con)):
                # new photos can make (or unmake) repeats around them, or show a thing the owner said is no animal
                around = [(r[0], r[1]) for r in con.execute(
                    "SELECT camera, ts FROM photos WHERE status = 'done' AND " + db.TS_OK + " AND processed_at >= ?",
                    (started,))]
                if around:
                    recount.recount(con, self.settings, around=around)
        except Exception as e:
            log.exception("recount failed")
            if db.is_busy(e):
                self._recount_wanted.set()        # some may be counted already: the rest at the next look
        if recounted and pipeline.queue_counts(con).get("queued"):
            self._wake.set()                          # photos that need the models again
        changed_at = db.get_meta(con, "counts_changed_at")     # also set by `chforecast recount` in another process
        stale = changed_at is not None and self._forecast_stamp is not None and changed_at > self._forecast_stamp
        every = WEATHER_RETRY if db.get_meta(con, forecast.WEATHER_FAILED_META) else FORECAST_EVERY
        due = self.last_forecast_at is None or datetime.now() - self.last_forecast_at >= every
        if n or due or stale or recounted or self._forecast_wanted.is_set():
            self._forecast_wanted.clear()
            job = self.jobs.begin("forecast", "Building the forecast")
            try:
                forecast.rebuild(con, self.settings)
            except Exception:
                job.end("failed")
                log.exception("forecast rebuild failed")
            else:
                job.end()
            self.last_forecast_at = datetime.now()
            self._forecast_stamp = db.now_local(self.settings.zone)
            # new photos or a changed setting may have made the stored self-check out of date (the forecast then
            # says "Checking…"): have its loop look now, not at its next look up to 10 minutes away
            self._selfcheck_wake.set()
        return n

    def _apply_head(self, con) -> bool:
        """After the head changed: relabel from stored embeddings. Then embed boxes stored without one (a few photos
        at a time, new photos first). Recounts the photos whose labels changed. Labels from another model are kept
        (teach.py). Returns True if counts may change."""
        clf = self.classifier
        if not teach.has_embedder(clf):
            return False
        known = self._remember_heads()
        fp = clf.fingerprint
        foreign = db.get_meta(con, teach.RELABEL_META) == fp
        changed = False
        if self._reclassify_wanted.is_set():
            self._reclassify_wanted.clear()
            # trained by the server itself after a fix: the photos beside a fix stay as they are (recheck.beside_fixes)
            trained = db.get_meta(con, recheck.TRAINED_META) == fp
            mask = json.dumps(getattr(clf, "species_off", []))
            job = self.jobs.begin("relabel", "Updating animal labels",
                                  con.execute("SELECT count(*) FROM embeddings").fetchone()[0])
            try:
                res = recheck.relabel(con, clf, self.settings, known=known, foreign=foreign, trained=trained,
                                      on_progress=lambda d, n: job.update(d, n))
                with con:
                    db.set_meta(con, SPECIES_META, mask)
                    db.set_meta(con, teach.LABELS_META, fp)
                job.update(note="counting again")
                rc = teach.recount_photos(con, self.settings, res["photos"])
            finally:
                job.end()
            self.last_reclassify = {"at": db.now_local(self.settings.zone), "boxes": res["boxes"],
                                    "changed": res["changed"], "kept": res["kept"],
                                    "photos_recounted": rc["changed"]}
            log.info("reclassify: %s", self.last_reclassify)
            changed = True
            if rc["changed"]:
                self.request_selfcheck()          # new labels (species_off, a new head): checked on them again
        job = None
        try:
            while (not self._stop.is_set() and pipeline.next_queued(con, self.storages.skip()) is None
                   and not self._reclassify_wanted.is_set()):
                done = teach.backfill(con, self.storages, recheck.OnItsOwn(clf), self.settings, failed=self._backfill_failed,
                                      known=known, foreign=foreign)
                if not done:
                    break
                if job is None:
                    job = self.jobs.begin("label-backfill", "Reading older photos for animal labels",
                                          len(done) + teach.missing_count(con, self.settings))
                job.update(job.done + len(done))
                teach.recount_photos(con, self.settings, done)
                changed = True
        finally:
            if job is not None:
                job.end()
        return changed

    def _poll_loop(self):
        pool.priority.set(pool.DETECT)
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception:                    # the loop goes on: photos are looked for again next time
                log.exception("looking for photos failed")
            self._poll_now.wait(self.settings.poll_minutes * 60)   # or sooner, when the source changes
            self._poll_now.clear()

    def _work_loop(self):
        pool.priority.set(pool.DETECT)                # its photo reads queue after the pages' (sources/pool.py)
        while not self._stop.is_set():
            try:
                self.work_once()
            except Exception:                    # the loop goes on: the photos are still queued
                log.exception("processing photos failed, tried again in a minute")
                self._stop.wait(WORK_RETRY)
                continue
            # without a detector, look for model files more often (copied in by hand, or by the CLI)
            self._wake.wait(timeout=300 if self.detector is not None else 20)
            self._wake.clear()

    def check_species_mask(self, con) -> bool:
        """Relabel if the stored labels were made with another head: another species mask (SPECIES_OFF changed in
        .env while the server was stopped), a classifier.json put in MODELS_DIR, a trained correction added or
        removed (teach.needs_reclassify). True if a relabel was asked for."""
        clf = self.classifier
        if not teach.has_embedder(clf):
            return False
        applied = db.get_meta(con, SPECIES_META) or "[]"
        fp = clf.fingerprint
        if (applied != json.dumps(getattr(clf, "species_off", []))
                or teach.needs_reclassify(con, self._remember_heads(), fp, db.get_meta(con, teach.LABELS_META) != fp)):
            self.request_reclassify()
            return True
        return False

    def start(self):
        # a page's request reads and writes in hundreds of tiny database steps, and after each one waits for its turn
        # with the background threads: 0.5 ms at most instead of Python's 5, so a busy server still answers at once
        sys.setswitchinterval(min(sys.getswitchinterval(), 0.0005))
        con = self.reader()
        if db.get_meta(con, "count_rules") != str(recount.RULES_VERSION):
            self.request_recount()                    # first start after an upgrade that changed the rules
        self._retime_clock_changes(con)
        if json.loads(db.get_meta(con, RETIME_META) or "{}"):
            self._retime_wanted.set()                 # photo times still to update from before a restart
        self.check_species_mask(con)
        self.ensure_embedder()
        for name, fn in (("poller", self._poll_loop), ("worker", self._work_loop), ("recheck", self._recheck_loop),
                         ("selfcheck", self._selfcheck_loop), ("objects", self._objects_loop)):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        self.warmer.start()                           # carries on from what's in the thumbnail cache
        self.hasher.start()                           # carries on with the photos not fingerprinted yet
        self.updates.start()                          # waits, and asks nothing, while Check for new versions is off
        self.start_storage()
        self.copies.recover_soon()                    # a copy a restart left under its passing name
        try:
            self.tidy.resume_all()                    # a move of loose photos that a restart cut short goes on
        except Exception:
            log.exception("tidy: couldn't pick up a move that was running")

    def start_storage(self):
        """The SFTP inbox (if turned on) and the link to the SD-card add-on (if it runs)."""
        self.started = True
        try:
            storage.ensure_dirs(self.settings)
        except OSError as e:
            log.warning("couldn't make the photo library folders: %s", e)
        k = self.drive.keeping()
        if k == "layer":
            log.warning("photos kept on this server (%s) are inside the container itself, not on a volume: they're "
                        "lost when the container is replaced (a stack update). Add a photos volume at /drive, e.g. "
                        "`- photos:/drive` (How to: Keep your photos when you update)",
                        storage.storage_root(self.settings))
        elif k == "anonymous":
            log.warning("photos kept on this server are on an anonymous Docker volume: Portainer's Update the stack "
                        "or removing the stack starts an empty one. Name it: `- photos:/drive` (How to: Keep your "
                        "photos when you update)")
        if self.settings.sftp_enabled:
            self.inbox.start()
        self.sd.start()

    def poll_soon(self):
        """Look for photos now, not in POLL_MINUTES."""
        self._poll_now.set()

    def stop(self, timeout: float = 10):
        self._stop.set()
        self.tidy.stop_soon()
        self.downloader.cancel()
        self.updates.stop(0)
        self.inbox.stop()
        self.sd.stop()
        self._wake.set()
        self._poll_now.set()
        self._recheck_wake.set()
        self._objects_wanted.set()
        self.offers.cancel()
        self._selfcheck_wake.set()
        deadline = time.monotonic() + timeout
        self.warmer.stop(max(0.0, deadline - time.monotonic()))
        self.hasher.stop(max(0.0, deadline - time.monotonic()))
        for t in self._threads:
            t.join(max(0.0, deadline - time.monotonic()))
        if self._on_clear in photocache.on_clear:
            photocache.on_clear.remove(self._on_clear)
        for _, src in self.storages.items():          # the shared connections, if any were started
            close_source(src)



class PausedSource:
    """A source that lists and reads nothing: a share link waiting for its disclaimer to be accepted, or a
    connection this server no longer supports (its own message)."""
    paused = True
    MESSAGE = ("Paused: this photo source is a public share link, and its warning needs to be accepted (again) in "
               "Settings → Photos & storage before photos are read from it.")

    def __init__(self, inner, message: str = ""):
        self.inner = inner
        self.MESSAGE = message or self.MESSAGE

    def describe(self) -> str:
        return "paused share link" if self.MESSAGE == PausedSource.MESSAGE else "paused: no longer supported"

    def list(self):
        raise RuntimeError(self.MESSAGE)

    def read(self, path):
        raise RuntimeError(self.MESSAGE)

    def close(self):
        close_source(self.inner)


def close_source(src):
    """Stop a photo source's shared connection (sources/pool.py), if it has one."""
    close = getattr(src, "close", None)
    if close is not None:
        try:
            close()
        except Exception:
            log.exception("couldn't stop the photo source's connection")
