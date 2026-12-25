"""Downloading the detector and embedder from this project's own GitHub release (models_manifest.json).

Only when the admin asks: the setup wizard's or Settings' "Download models" button (admin-only API, after the
server is claimed) or `chforecast models download` (the installer runs it if you say yes). Never on its own.

What is contacted: https://github.com/ilikehamradio/CheapHunterForecast/releases/download/models-vN/<file> (each
file names its release: the detector is still models-v1's, BioCLIP 2 is models-v2's), which
redirects to GitHub's release-asset storage (release-assets.githubusercontent.com, formerly
objects.githubusercontent.com). A redirect anywhere else is refused. What is sent: an ordinary HTTPS GET with a
User-Agent naming this server and its version, and a Range header when resuming. No token, no cookies, nothing
about the user, their location or photos.

How: each file streams to MODELS_DIR/<name>.part, resuming a partial one with a Range request; when it's complete
its size and SHA-256 must match the pinned manifest, then it's renamed into place in one step (os.replace), so the
server never sees half a model. A file whose hash doesn't match is deleted. Free disk space is checked first.
One download at a time: a lock in this process and a lock file in MODELS_DIR, so the server and the CLI don't both
download. CHF_MODELS_URL replaces the base URL (a mirror, or a local copy for an offline server, or tests); the
hashes are still checked.
"""
from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import __version__

log = logging.getLogger(__name__)
MANIFEST_PATH = Path(__file__).with_name("models_manifest.json")
USER_AGENT = (f"CheapHunterForecast/{__version__} (model download; "
              "+https://github.com/ilikehamradio/CheapHunterForecast)")
CHUNK = 1 << 20
RESERVE = 64 * 1024 * 1024          # free space left over after the download
LOCK_NAME = ".download.lock"
VERIFIED_NAME = ".verified.json"    # size + mtime + sha256 of files already hashed, so status stays cheap


class DownloadError(Exception):
    pass


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    return json.loads(Path(path).read_text())


def _ver(v: str) -> tuple:
    out = []
    for x in v.split("-", 1)[0].split("."):
        out.append(int(x) if x.isdigit() else 0)
    return tuple(out)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def visible(models_dir: Path) -> list[str]:
    """The files in the models folder, without the downloader's own (.part, lock and checksum files)."""
    if not Path(models_dir).is_dir():
        return []
    return sorted(p.name for p in Path(models_dir).iterdir() if not p.name.startswith(".")
                  and not p.name.endswith(".part"))


def mb(n: int) -> str:
    return f"{n / 1e6:.0f} MB"


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to the allowed hosts (and only over https unless the base URL itself is http)."""

    def __init__(self, hosts: set[str], schemes: set[str]):
        self.hosts, self.schemes = hosts, schemes

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlsplit(newurl)
        if u.scheme not in self.schemes or (u.hostname or "").lower() not in self.hosts:
            raise DownloadError(f"refused a redirect to {u.scheme}://{u.hostname}: not a host this download uses")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _FileLock:
    """An exclusive, non-blocking lock file (fcntl where there is one)."""

    def __init__(self, path: Path):
        self.path, self.fd = path, None

    def acquire(self) -> bool:
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            import fcntl
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:
            pass
        except OSError:
            os.close(self.fd)
            self.fd = None
            return False
        return True

    def release(self):
        if self.fd is not None:
            os.close(self.fd)          # closing drops the flock
            self.fd = None


class ModelDownloader:
    """Status, download and check of the pinned model files in models_dir. Thread-safe; one job at a time."""

    def __init__(self, models_dir: Path, manifest: dict | None = None, base_url: str | None = None,
                 timeout: float = 30, retries: int = 4, backoff: float = 2.0, reserve: int = RESERVE,
                 on_done=None, disk_usage=shutil.disk_usage):
        self.models_dir = Path(models_dir)
        self.manifest = manifest or load_manifest()
        env = os.environ.get("CHF_MODELS_URL", "").strip()
        self.base_url = (base_url or env or self.manifest["base_url"]).rstrip("/")
        self.custom_base = self.base_url != self.manifest["base_url"].rstrip("/")
        self.timeout, self.retries, self.backoff, self.reserve = timeout, retries, backoff, reserve
        self.on_done = on_done            # called after a download that installed files
        self.disk_usage = disk_usage
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.job: dict = {"state": "idle"}

    # ------------------------------------------------------------------ what's there
    def base_for(self, f: dict) -> str:
        """Where a file is downloaded from: its own release of this project (a file the release before already
        had stays there, so it's never uploaded twice), or the base URL set with CHF_MODELS_URL (all in one place)."""
        rel = f.get("release")
        if self.custom_base or not rel or rel == self.manifest["release"]:
            return self.base_url
        return self.base_url.rsplit("/", 1)[0] + "/" + urllib.parse.quote(rel)

    def hosts(self) -> list[str]:
        """The hosts a download contacts."""
        base = (urllib.parse.urlsplit(self.base_url).hostname or "").lower()
        return [base] if self.custom_base else list(self.manifest["hosts"])

    def _verified(self) -> dict:
        try:
            return json.loads((self.models_dir / VERIFIED_NAME).read_text())
        except (OSError, ValueError):
            return {}

    def _remember(self, name: str, path: Path, digest: str):
        v = self._verified()
        st = path.stat()
        v[name] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": digest}
        tmp = self.models_dir / (VERIFIED_NAME + ".tmp")
        tmp.write_text(json.dumps(v))
        os.replace(tmp, self.models_dir / VERIFIED_NAME)

    def file_state(self, f: dict, verify: bool = False) -> dict:
        """missing | ok (the release's file) | other (a file of that name, not the release's: your own export, or
        damaged) | unchecked (right size, not hashed yet; verify=True hashes it)."""
        p = self.models_dir / f["name"]
        part = self.models_dir / (f["name"] + ".part")
        out = {"name": f["name"], "size": f["size"], "what": f.get("what", ""), "sha256": f["sha256"],
               "url": self.base_for(f) + "/" + urllib.parse.quote(f["name"]),
               "partial": part.stat().st_size if part.exists() else 0}
        if not p.is_file():
            return {**out, "state": "missing"}
        st = p.stat()
        known = self._verified().get(f["name"])
        if known and known.get("size") == st.st_size and known.get("mtime_ns") == st.st_mtime_ns:
            digest = known.get("sha256")
        elif verify or st.st_size != f["size"]:
            digest = sha256_file(p) if st.st_size == f["size"] else None
            if digest:
                self._remember(f["name"], p, digest)
        else:
            return {**out, "state": "unchecked", "on_disk": st.st_size}
        return {**out, "state": "ok" if digest == f["sha256"] else "other", "on_disk": st.st_size}

    def status(self, verify: bool = False) -> dict:
        files = [self.file_state(f, verify) for f in self.manifest["files"]]
        return {"release": self.manifest["release"], "title": self.manifest.get("title"),
                "total_size": sum(f["size"] for f in self.manifest["files"]),
                "source": self.base_url, "hosts": self.hosts(), "files": files,
                "installed": all(x["state"] != "missing" for x in files),
                "job": dict(self.job, files=dict(self.job.get("files", {})))}

    # ------------------------------------------------------------------ download
    @property
    def running(self) -> bool:
        return self.job.get("state") == "running"

    def start(self, replace: bool = False) -> bool:
        """Download in a background thread. False if a download is running already (here or in another process:
        then run() reports it)."""
        with self._lock:
            if self.running:
                return False
            self._cancel.clear()
            self.job = {"state": "running", "started": time.time(), "files": {}, "error": None, "replace": replace}
            self._thread = threading.Thread(target=self._run_job, args=(replace,), name="model-download", daemon=True)
            self._thread.start()
        return True

    def _run_job(self, replace):
        try:
            self.run(replace, _job_started=True)
        except Exception as e:        # reported in self.job
            log.warning("model download failed: %s", e)

    def cancel(self):
        self._cancel.set()

    def wait(self, timeout: float | None = None):
        t = self._thread
        if t is not None:
            t.join(timeout)

    def run(self, replace: bool = False, progress=None, _job_started: bool = False) -> list[str]:
        """Download what's missing (replace=True: also files that aren't the release's). Returns the names
        installed. Raises DownloadError. progress(name, done, total) is called as bytes arrive."""
        if not _job_started:
            with self._lock:
                if self.running:
                    raise DownloadError("a model download is already running")
                self._cancel.clear()
                self.job = {"state": "running", "started": time.time(), "files": {}, "error": None,
                            "replace": replace}
        lock = None
        try:
            if _ver(__version__) < _ver(self.manifest.get("min_server", "0")):
                raise DownloadError(f"these models need server version {self.manifest['min_server']} or newer")
            self.models_dir.mkdir(parents=True, exist_ok=True)
            lock = _FileLock(self.models_dir / LOCK_NAME)
            if not lock.acquire():
                lock = None
                raise DownloadError("another model download is already running on this server")
            todo = []
            for f in self.manifest["files"]:
                st = self.file_state(f, verify=replace)
                if st["state"] == "ok" or (st["state"] in ("other", "unchecked") and not replace):
                    self.job["files"][f["name"]] = {"done": f["size"], "total": f["size"], "state": "kept"}
                else:
                    todo.append(f)
                    self.job["files"][f["name"]] = {"done": st["partial"], "total": f["size"], "state": "waiting"}
            self._check_space(todo)
            installed = []
            for f in todo:
                self._fetch(f, progress)
                installed.append(f["name"])
            self.job.update(state="done", finished=time.time(), installed=installed)
            if installed:
                log.info("models downloaded: %s", ", ".join(installed))
                if self.on_done:
                    try:
                        self.on_done(installed)
                    except Exception:
                        log.exception("after the model download")
            return installed
        except DownloadError as e:
            self.job.update(state="cancelled" if self._cancel.is_set() else "error", error=str(e),
                            finished=time.time())
            raise
        except OSError as e:
            msg = "not enough disk space" if e.errno == errno.ENOSPC else f"couldn't write the model files: {e}"
            self.job.update(state="error", error=msg, finished=time.time())
            raise DownloadError(msg) from e
        finally:
            if lock:
                lock.release()

    def _check_space(self, todo):
        if not todo:
            return
        need = sum(f["size"] - self._part_size(f) for f in todo)
        free = self.disk_usage(self.models_dir).free
        if free < need + self.reserve:
            raise DownloadError(f"not enough free disk space for the models: {mb(need)} needed (plus "
                                f"{mb(self.reserve)} to spare), {mb(free)} free where {self.models_dir} is")

    def _part_size(self, f) -> int:
        p = self.models_dir / (f["name"] + ".part")
        return p.stat().st_size if p.exists() else 0

    def _opener(self):
        u = urllib.parse.urlsplit(self.base_url)
        schemes = {"https"} if u.scheme == "https" else {u.scheme, "https"}
        return urllib.request.build_opener(_Redirects(set(self.hosts()), schemes))

    def _fetch(self, f: dict, progress):
        name, size = f["name"], f["size"]
        part = self.models_dir / (name + ".part")
        dest = self.models_dir / name
        url = f"{self.base_for(f)}/{urllib.parse.quote(name)}"
        u = urllib.parse.urlsplit(url)
        if not self.custom_base and (u.scheme != "https" or u.hostname not in self.manifest["hosts"]):
            raise DownloadError(f"refusing to download from {url}")
        rec = self.job["files"][name]
        rec["state"] = "downloading"
        last_err = None
        for attempt in range(self.retries + 1):
            if self._cancel.is_set():
                raise DownloadError("cancelled")
            try:
                self._fetch_once(url, part, size, rec, progress, name)
                break
            except DownloadError:
                raise
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                if isinstance(e, OSError) and e.errno == errno.ENOSPC:
                    raise
                if isinstance(e, urllib.error.HTTPError) and e.code in (403, 404, 410):
                    raise DownloadError(f"{name}: the server answered {e.code} {e.reason}") from e
                last_err = e
                log.info("model download: %s, attempt %d failed (%s); retrying", name, attempt + 1, e)
                if attempt < self.retries:
                    self._cancel.wait(self.backoff * (2 ** attempt))
        else:
            raise DownloadError(f"{name}: download failed after {self.retries + 1} tries: {last_err}")
        rec["state"] = "checking"
        got = part.stat().st_size
        digest = sha256_file(part) if got == size else None
        if digest != f["sha256"]:
            part.unlink(missing_ok=True)
            raise DownloadError(f"{name}: the download doesn't match the expected "
                                + ("SHA-256" if got == size else f"size ({got} bytes, expected {size})")
                                + "; it was deleted. Try again.")
        os.replace(part, dest)
        self._remember(name, dest, digest)
        rec.update(state="installed", done=size)

    def _fetch_once(self, url, part, size, rec, progress, name):
        have = part.stat().st_size if part.exists() else 0
        if have > size:
            part.unlink()
            have = 0
        if have == size:
            rec["done"] = have
            return
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            resp = self._opener().open(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:          # the range is past the end: start over
                part.unlink(missing_ok=True)
            raise
        with resp:
            if have and resp.status == 206:
                cr = resp.headers.get("Content-Range", "")
                if not cr.startswith(f"bytes {have}-"):
                    have = 0
                    mode = "wb"
                else:
                    mode = "ab"
            else:
                have, mode = 0, "wb"            # 200: the whole file
            rec["done"] = have
            with open(part, mode) as out:
                while True:
                    if self._cancel.is_set():
                        raise DownloadError("cancelled")
                    b = resp.read(CHUNK)
                    if not b:
                        break
                    out.write(b)
                    have += len(b)
                    if have > size:
                        raise DownloadError(f"{name}: more data than expected; stopped")
                    rec["done"] = have
                    if progress:
                        progress(name, have, size)
        if have < size:
            raise urllib.error.URLError(f"connection closed after {have} of {size} bytes")
