"""The running server: a poller thread (lists the source every POLL_MINUTES), a worker thread (drains the queue
one photo at a time, then rebuilds the forecast) and per-thread SQLite connections for the API.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import (db, forecast, imports, model_download, models, photocache, photocheck, pipeline, progress, recount,
               reroot, sdcard, settings_store, sftp, sharelink, storage, teach, uploads, warmup)
from .config import Settings
from .connect import link_name, source_problem, source_text
from .sources import open_source, pool, root_relation

log = logging.getLogger(__name__)
FORECAST_EVERY = timedelta(hours=1)
SPECIES_META = "species_off_applied"          # the species mask the stored labels were made with
RETIME_META = "retime_pending"                 # cameras whose photo times wait to be worked out again (JSON)


class Service:
    def __init__(self, settings: Settings, detector=None, classifier=None, source=None):
        self.settings = settings
        self.env_settings = settings_store.env_copy(settings)     # before web-app overrides, for "reset"
        con = db.init(settings.db_path)
        settings_store.apply_saved(settings, con)
        con.close()
        self._local = threading.local()
        self.source = source or self._open_source()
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
        self._reclassify_wanted = threading.Event()
        self._retime_wanted = threading.Event()
        # the next poll also tries again the photos that failed: at start, after the source changes and when it
        # answers again (they may have failed only because it couldn't be read)
        self._retry_failed = threading.Event()
        self._retry_failed.set()
        self._backfill_failed: set[int] = set()
        self.last_reclassify: dict | None = None
        self._threads: list[threading.Thread] = []
        self.last_poll: str | None = None
        self.last_poll_error: str | None = None
        self.activity = progress.Tracker()           # what the loops are doing, for the Photo source card
        self.photo_trouble = photocache.PhotoTrouble()   # the web app's last failed photo read (its banner)
        self.jobs = progress.Jobs()                      # background jobs for the banner (progress.active_jobs)
        self.photo_check = photocheck.Checker(jobs=self.jobs)   # "Sync photos with storage"
        self.warmer = warmup.Warmer(self)                # background thumbnails (warmup.py)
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

    # ------------------------------------------------------------------ storage
    def sd_config(self) -> dict:
        """What the SD-card helper needs: on or off, where photos go, and the cameras of known cards."""
        cams = {r[0]: r[1] for r in self.reader().execute("SELECT card_key, camera FROM card_cameras")}
        return {"enabled": bool(self.settings.sd_import), "library": str(storage.library_dir(self.settings)),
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
    MODEL_FILES = ("megadetector.onnx", "embedder.onnx", "classifier.json")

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
                head, kind = models.head_for(self.settings.models_dir, self.settings.data_dir)
                self.classifier.set_head(*head, kind=kind)
                log.info("species classifier: %s (%d classes)", kind, len(head[0]))
            if self._own_models:
                self._models_stamp = self._model_files_stamp()
        self._remember_heads()
        self.check_species_mask(self.reader())
        self.wake()

    def _remember_heads(self) -> list[str]:
        """Every head the classifier has labelled with, added to DATA_DIR/label_heads.json (teach.KNOWN_FILE).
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

    def request_recount(self):
        """Recount every photo from its stored detections (recount.py) on the worker thread, soon."""
        self._recount_wanted.set()
        self._wake.set()

    def request_reclassify(self):
        """Relabel every stored embedding with the current head, then recount (after training), soon."""
        self._reclassify_wanted.set()
        self._wake.set()

    @property
    def reclassify_pending(self) -> bool:
        return self._reclassify_wanted.is_set()

    @property
    def recount_pending(self) -> bool:
        return self._recount_wanted.is_set()

    def update_settings(self, changes: dict):
        """Save settings from the web app and apply them to the running server."""
        with self._settings_lock:
            old = settings_store.snapshot(self.settings)
            with self.writer() as con:
                settings_store.save(con, changes)
            settings_store.apply(self.settings, changes)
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
                    result = reroot.apply(con, self.settings, *rel, listing)
                log.info("photo source moved %s '%s': %d photos re-mapped, cameras added %s, removed %s",
                         "into" if rel[0] == "strip" else "out of", rel[1], result["moved"],
                         result["cameras_added"], result["cameras_removed"])
            self._keep_queue = remap             # re-mapped: the queued photos moved with the rest
            try:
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
            self._after_settings(old)

    def _after_settings(self, old: dict):
        s = self.settings
        changed = {k for k, v in settings_store.snapshot(s).items() if old[k] != v}
        if "source" in changed:
            if not self._keep_queue:
                with self.writer() as con:
                    dropped = reroot.drop_queue(con)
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
        if "thumb_warmup_mb_s" in changed and s.thumb_warmup_mb_s:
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
        if {"min_animal_conf", "repeat_filter"} & changed:
            self.request_recount()           # rebuilds the forecast when done
        if {"lat", "lon", "weather_enabled", "visit_gap_minutes", "tz"} & changed:
            self.request_forecast()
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
        except Exception:
            log.exception("updating photo times failed")
            return False

    def _retime(self, con) -> bool:
        """Do the pending photo-time updates (request_retime), a camera per short transaction, then the repeat
        flags around them, like after new photos. Returns True if anything was done."""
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
                    st = pipeline.retime_camera(con, cam, s, on_photo=lambda i: job.update(done + i))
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
                    f"SELECT camera, ts FROM photos WHERE status = 'done' AND ts IS NOT NULL AND camera IN ({q})",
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
        """The user ticked the share-link disclaimer: when, which version, and which connection it covers."""
        ack = {"accepted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "version": sharelink.DISCLAIMER_VERSION, "source": f"rclone:{name}:", "kind": kind, "host": host}
        old = self.link_ack(name) or {}
        ack["kind"], ack["host"] = kind or old.get("kind", ""), host or old.get("host", "")
        with self.writer() as con:
            db.set_meta(con, "share_link_ack:" + name, json.dumps(ack))
        return ack

    def forget_link(self, name: str):
        with self.writer() as con:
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

    def _open_source(self):
        """The photo source; a share link whose disclaimer isn't accepted (or was accepted in an older version)
        stays paused: nothing is listed or read from it until the user accepts it again. A connection this server
        no longer supports (connect.problem: a removed service, or a Google Drive or OneDrive sign-in with more than
        read access) is paused the same way, with its reason, until it's removed or connected again. Photos
        already on the server are kept either way."""
        s = self.settings
        src = open_source(s.source, s.data_dir, reads=s.photo_reads or None)
        p = source_problem(s.source, s.data_dir)
        if p:
            log.warning("photo source isn't used: %s", p["message"])
            return PausedSource(src, "Paused: " + p["message"])
        name = link_name(s.source)
        if name and not sharelink.ack_ok(self.link_ack(name)):
            log.warning("photo source is a share link without an accepted warning: paused")
            return PausedSource(src)
        return src

    def _swap_source(self):
        """Open the photo source again and stop the old one's shared connection (sources/pool.py)."""
        old, self.source = self.source, self._open_source()
        close_source(old)

    def reopen_source(self):
        with self._settings_lock:
            self._swap_source()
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
                "source_problem": problem,
                "classifier": type(self.classifier).__name__,
                "species_head": getattr(self.classifier, "kind", None), "last_poll": self.last_poll,
                "last_poll_error": self.last_poll_error, "poll_minutes": self.settings.poll_minutes}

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
        self.activity.check_started()
        try:
            was_down = self.last_poll_error is not None
            retry = self._retry_failed.is_set() or was_down
            self._retry_failed.clear()
            try:
                with self._source_lock:
                    n = pipeline.ingest(self.reader(), self.source, self.settings, retry_failed=retry)
            except Exception:
                if retry:
                    self._retry_failed.set()
                raise
            warm_again = was_down or self.photo_trouble.source_down()
            self.last_poll_error = None
            if was_down:                             # processed photos put back while it was down: again
                self.request_recount()
            if self.photo_trouble.source_down():     # the source answers again: the web app may try photos again
                self.photo_trouble.ok()
            if n:
                self._wake.set()
            if warm_again:
                self.warmer.kick(new_photos=True)      # thumbnails it stopped on when the source went away
        except Exception as e:                       # source offline, rclone misconfigured...
            self.last_poll_error = str(e)[:500]
            log.warning("poll failed: %s", e)
        finally:
            self.activity.check_ended()
        self.last_poll = db.now_local(self.settings.zone)

    def work_once(self) -> int:
        """Drain the queue, then recount what needs it. Returns photos processed. Rebuilds the forecast when
        anything changed."""
        n = 0
        self.maybe_reload_models()
        con = self.reader()
        started = db.now_local(self.settings.zone)
        retimed = self._retime_safely(con)          # before the queue: a time zone or clock change is quick
        if self.detector is not None and not getattr(self.source, "paused", False):
            self.activity.pass_begin()
            try:
                while not self._stop.is_set() and pipeline.process_one(con, self.source, self.detector,
                                                                      self.classifier, self.settings):
                    n += 1
                    self.activity.photo_done()
                    retimed = self._retime_safely(con) or retimed      # asked for while photos are processed
                    if n % 100 == 0:
                        log.info("worker: %d photos processed, %s", n, pipeline.queue_counts(con))
            finally:
                self.activity.pass_end(db.now_local(self.settings.zone))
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
                recount.recount(con, self.settings)
                recounted = True
            elif n and self.settings.repeat_filter:   # new photos can make (or unmake) repeats around them
                around = [(r[0], r[1]) for r in con.execute(
                    "SELECT camera, ts FROM photos WHERE status = 'done' AND ts IS NOT NULL AND processed_at >= ?",
                    (started,))]
                if around:
                    recount.recount(con, self.settings, around=around)
        except Exception:
            log.exception("recount failed")
        if recounted and pipeline.queue_counts(con).get("queued"):
            self._wake.set()                          # photos that need the models again
        changed_at = db.get_meta(con, "counts_changed_at")     # also set by `chforecast recount` in another process
        stale = changed_at is not None and self._forecast_stamp is not None and changed_at > self._forecast_stamp
        due = self.last_forecast_at is None or datetime.now() - self.last_forecast_at >= FORECAST_EVERY
        if n or due or stale or recounted or self._forecast_wanted.is_set():
            self._forecast_wanted.clear()
            try:
                forecast.rebuild(con, self.settings)
            except Exception:
                log.exception("forecast rebuild failed")
            self.last_forecast_at = datetime.now()
            self._forecast_stamp = db.now_local(self.settings.zone)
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
            mask = json.dumps(getattr(clf, "species_off", []))
            job = self.jobs.begin("relabel", "Updating animal labels",
                                  con.execute("SELECT count(*) FROM embeddings").fetchone()[0])
            try:
                res = teach.reclassify(con, clf, known=known, foreign=foreign,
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
        job = None
        try:
            while not self._stop.is_set() and pipeline.next_queued(con) is None and not self._reclassify_wanted.is_set():
                done = teach.backfill(con, self.source, clf, self.settings, failed=self._backfill_failed,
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
            self.poll_once()
            self._poll_now.wait(self.settings.poll_minutes * 60)   # or sooner, when the source changes
            self._poll_now.clear()

    def _work_loop(self):
        pool.priority.set(pool.DETECT)                # its photo reads queue after the pages' (sources/pool.py)
        while not self._stop.is_set():
            self.work_once()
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
        con = self.reader()
        if db.get_meta(con, "count_rules") != str(recount.RULES_VERSION):
            self.request_recount()                    # first start after an upgrade that changed the rules
        if json.loads(db.get_meta(con, RETIME_META) or "{}"):
            self._retime_wanted.set()                 # photo times still to update from before a restart
        self.check_species_mask(con)
        for name, fn in (("poller", self._poll_loop), ("worker", self._work_loop)):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        self.warmer.start()                           # carries on from what's in the thumbnail cache
        self.start_storage()

    def start_storage(self):
        """The SFTP inbox (if turned on) and the link to the SD-card add-on (if it runs)."""
        self.started = True
        try:
            storage.ensure_dirs(self.settings)
        except OSError as e:
            log.warning("couldn't make the photo library folders: %s", e)
        if self.settings.sftp_enabled:
            self.inbox.start()
        self.sd.start()

    def stop(self, timeout: float = 10):
        self._stop.set()
        self.downloader.cancel()
        self.inbox.stop()
        self.sd.stop()
        self._wake.set()
        self._poll_now.set()
        deadline = time.monotonic() + timeout
        self.warmer.stop(max(0.0, deadline - time.monotonic()))
        for t in self._threads:
            t.join(max(0.0, deadline - time.monotonic()))
        if self._on_clear in photocache.on_clear:
            photocache.on_clear.remove(self._on_clear)
        close_source(self.source)                     # the shared connection, if one was started



class PausedSource:
    """A source that lists and reads nothing: a share link waiting for its disclaimer to be accepted, or a
    connection this server no longer supports (its own message)."""
    paused = True
    MESSAGE = ("Paused: this photo source is a public share link, and its warning needs to be accepted (again) in "
               "Settings → Photos → Photo source before photos are read from it.")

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
