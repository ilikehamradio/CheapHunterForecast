"""Model download (model_download.py) against a local HTTP server serving fake files: good and bad hashes, an
interrupted transfer that resumes, not enough disk, redirects, the lock; then the admin API, the setup gate, the
CLI and the server loading the files without a restart. Nothing here reaches github.com."""
import hashlib
import http.server
import json
import os
import re
import threading
from collections import namedtuple

import pytest
from fastapi.testclient import TestClient

from chforecast import cli, firstrun, model_download, models
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.model_download import DownloadError, ModelDownloader
from chforecast.service import Service
from tests.conftest import FakeClassifier, FakeDetector

ADMIN = {"X-API-Token": "test-token"}
DET = os.urandom(300_000)
EMB = os.urandom(500_000)


def manifest(files=None, base="https://github.com/ilikehamradio/CheapHunterForecast/releases/download/models-v1"):
    files = files or {"megadetector.onnx": DET, "embedder.onnx": EMB}
    return {"release": "models-test", "title": "Test models", "base_url": base, "min_server": "0.0.1",
            "hosts": ["github.com", "release-assets.githubusercontent.com"],
            "files": [{"name": n, "size": len(b), "sha256": hashlib.sha256(b).hexdigest(), "what": n}
                      for n, b in files.items()]}


class Files(http.server.BaseHTTPRequestHandler):
    """Serves server.files by name, with Range. server.cut_once: name -> bytes to send before dropping the
    connection (once). server.redirect: name -> URL. Records requests in server.log."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        srv = self.server
        name = self.path.rsplit("/", 1)[-1]
        srv.log.append((name, self.headers.get("Range"), self.headers.get("User-Agent")))
        if name in srv.redirect:
            self.send_response(302)
            self.send_header("Location", srv.redirect[name])
            self.end_headers()
            return
        body = srv.files.get(name)
        if body is None:
            self.send_error(404)
            return
        start = 0
        m = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range") or "")
        if m and srv.ranges:
            start = int(m.group(1))
            if start >= len(body):
                self.send_error(416)
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
        else:
            self.send_response(200)
        chunk = body[start:]
        self.send_header("Content-Length", str(len(chunk)))
        self.end_headers()
        cut = srv.cut_once.pop(name, None)
        if cut is not None:
            self.wfile.write(chunk[:cut])
            self.wfile.flush()
            self.close_connection = True
            self.connection.shutdown(2)
            return
        self.wfile.write(chunk)


@pytest.fixture
def server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Files)
    srv.files = {"megadetector.onnx": DET, "embedder.onnx": EMB}
    srv.cut_once, srv.redirect, srv.log, srv.ranges = {}, {}, [], True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    srv.url = f"http://127.0.0.1:{srv.server_address[1]}/dl"
    yield srv
    srv.shutdown()
    srv.server_close()


def dl(tmp_path, server, **kw):
    return ModelDownloader(tmp_path / "models", manifest=kw.pop("manifest", None) or manifest(),
                           base_url=server.url, backoff=0.01, **kw)


def test_downloads_checks_and_installs(tmp_path, server):
    d = dl(tmp_path, server)
    assert [f["state"] for f in d.status()["files"]] == ["missing", "missing"]
    seen = []
    got = d.run(progress=lambda n, done, total: seen.append((n, done, total)))
    assert got == ["megadetector.onnx", "embedder.onnx"]
    assert (tmp_path / "models/megadetector.onnx").read_bytes() == DET
    assert (tmp_path / "models/embedder.onnx").read_bytes() == EMB
    assert not list((tmp_path / "models").glob("*.part"))
    st = d.status()
    assert [f["state"] for f in st["files"]] == ["ok", "ok"] and st["installed"] and st["job"]["state"] == "done"
    assert seen[-1] == ("embedder.onnx", len(EMB), len(EMB))
    ua = {x[2] for x in server.log}
    assert len(ua) == 1 and ua.pop().startswith("CheapHunterForecast/")
    assert model_download.visible(tmp_path / "models") == ["embedder.onnx", "megadetector.onnx"]
    server.log.clear()
    assert d.run() == [] and server.log == []          # a second run downloads nothing


def test_bad_hash_is_deleted_and_reported(tmp_path, server):
    server.files["embedder.onnx"] = bytes(len(EMB))          # right size, wrong bytes
    d = dl(tmp_path, server)
    with pytest.raises(DownloadError, match="embedder.onnx.*SHA-256"):
        d.run()
    assert not (tmp_path / "models/embedder.onnx").exists() and not (tmp_path / "models/embedder.onnx.part").exists()
    assert (tmp_path / "models/megadetector.onnx").read_bytes() == DET      # the good one stays
    assert d.job["state"] == "error" and "SHA-256" in d.job["error"]


def test_wrong_size_is_refused(tmp_path, server):
    server.files["megadetector.onnx"] = DET + b"extra"
    with pytest.raises(DownloadError, match="more data than expected"):
        dl(tmp_path, server).run()
    assert not (tmp_path / "models/megadetector.onnx").exists()


def test_interrupted_download_resumes_with_range(tmp_path, server):
    server.cut_once["embedder.onnx"] = 123_456
    dl(tmp_path, server).run()
    assert (tmp_path / "models/embedder.onnx").read_bytes() == EMB
    assert [r for n, r, _ in server.log if n == "embedder.onnx"] == [None, "bytes=123456-"]


def test_partial_file_from_an_earlier_run_resumes(tmp_path, server):
    (tmp_path / "models").mkdir()
    (tmp_path / "models/megadetector.onnx.part").write_bytes(DET[:1000])
    d = dl(tmp_path, server)
    assert d.status()["files"][0]["partial"] == 1000
    d.run()
    assert (tmp_path / "models/megadetector.onnx").read_bytes() == DET
    assert ("megadetector.onnx", "bytes=1000-") in [(n, r) for n, r, _ in server.log]


def test_server_without_range_support_starts_over(tmp_path, server):
    server.ranges = False
    (tmp_path / "models").mkdir()
    (tmp_path / "models/megadetector.onnx.part").write_bytes(b"x" * 1000)    # not even the right bytes
    dl(tmp_path, server).run()
    assert (tmp_path / "models/megadetector.onnx").read_bytes() == DET


def test_not_enough_disk_stops_before_downloading(tmp_path, server):
    Usage = namedtuple("Usage", "total used free")
    d = dl(tmp_path, server, disk_usage=lambda p: Usage(10**9, 10**9, 100_000))
    with pytest.raises(DownloadError, match="not enough free disk space"):
        d.run()
    assert server.log == [] and not (tmp_path / "models/megadetector.onnx").exists()


def test_404_and_unreachable(tmp_path, server):
    del server.files["embedder.onnx"]
    with pytest.raises(DownloadError, match="404"):
        dl(tmp_path, server).run()
    d = ModelDownloader(tmp_path / "m2", manifest=manifest(), base_url="http://127.0.0.1:9/x", retries=1,
                        backoff=0.01, timeout=2)
    with pytest.raises(DownloadError, match="after 2 tries"):
        d.run()


def test_redirect_to_another_host_is_refused(tmp_path, server):
    server.redirect["megadetector.onnx"] = "http://example.com/evil.onnx"
    with pytest.raises(DownloadError, match="refused a redirect"):
        dl(tmp_path, server).run()


def test_redirect_on_the_same_host_is_followed(tmp_path, server):
    server.files["real-det"] = DET
    server.redirect["megadetector.onnx"] = server.url + "/real-det"
    dl(tmp_path, server).run()
    assert (tmp_path / "models/megadetector.onnx").read_bytes() == DET


def test_default_source_is_the_github_release_over_https(monkeypatch, tmp_path):
    monkeypatch.delenv("CHF_MODELS_URL")
    d = ModelDownloader(tmp_path, manifest=model_download.load_manifest())
    assert d.base_url == "https://github.com/ilikehamradio/CheapHunterForecast/releases/download/models-v2"
    assert d.hosts() == ["github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"]
    assert not d.custom_base
    # each file from its own release: the detector stays in models-v1 (never uploaded twice), BioCLIP 2 is v2's
    files = {f["name"]: f for f in d.manifest["files"]}
    assert d.base_for(files["megadetector.onnx"]).endswith("/releases/download/models-v1")
    assert d.base_for(files["embedder-bioclip2.onnx"]).endswith("/releases/download/models-v2")
    # the status says where each file comes from (the web page's Details show it)
    urls = {f["name"]: f["url"] for f in d.status()["files"]}
    assert urls["megadetector.onnx"].endswith("/releases/download/models-v1/megadetector.onnx")
    assert urls["embedder-bioclip2.onnx"].endswith("/releases/download/models-v2/embedder-bioclip2.onnx")


def test_a_mirror_serves_every_file_from_one_place(monkeypatch, tmp_path):
    monkeypatch.setenv("CHF_MODELS_URL", "https://mirror.example/models")
    d = ModelDownloader(tmp_path, manifest=model_download.load_manifest())
    assert {d.base_for(f) for f in d.manifest["files"]} == {"https://mirror.example/models"}
    assert [f["url"] for f in d.status()["files"]] == ["https://mirror.example/models/megadetector.onnx",
                                                       "https://mirror.example/models/embedder-bioclip2.onnx"]


def test_shipped_manifest_pins_the_files():
    m = model_download.load_manifest()
    assert m["release"] == "models-v2"
    # new servers get BioCLIP 2 only; a server with BioCLIP (embedder.onnx) keeps using it until it downloads this
    assert [f["name"] for f in m["files"]] == ["megadetector.onnx", "embedder-bioclip2.onnx"]
    assert [f["release"] for f in m["files"]] == ["models-v1", "models-v2"]
    for f in m["files"]:
        assert re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) and f["size"] > 10**7
    assert "classifier.json" not in json.dumps(m)       # the user's own classifier is never published
    assert m["base_url"].startswith("https://github.com/")


def test_own_copy_is_kept_unless_replace(tmp_path, server):
    (tmp_path / "models").mkdir()
    (tmp_path / "models/megadetector.onnx").write_bytes(b"my own export")
    d = dl(tmp_path, server)
    assert d.status()["files"][0]["state"] == "other"
    d.run()
    assert (tmp_path / "models/megadetector.onnx").read_bytes() == b"my own export"
    d.run(replace=True)
    assert (tmp_path / "models/megadetector.onnx").read_bytes() == DET


def test_manual_copy_of_the_right_size_is_unchecked_until_verified(tmp_path, server):
    (tmp_path / "models").mkdir()
    (tmp_path / "models/megadetector.onnx").write_bytes(DET)
    d = dl(tmp_path, server)
    assert d.status()["files"][0]["state"] == "unchecked"
    assert d.status(verify=True)["files"][0]["state"] == "ok"
    assert d.status()["files"][0]["state"] == "ok"          # remembered


def test_one_download_at_a_time(tmp_path, server):
    d = dl(tmp_path, server)
    (tmp_path / "models").mkdir()
    other = model_download._FileLock(tmp_path / "models" / model_download.LOCK_NAME)
    assert other.acquire()                               # another process is downloading
    try:
        with pytest.raises(DownloadError, match="already running"):
            d.run()
    finally:
        other.release()
    d.job = {"state": "running"}
    assert d.start() is False
    with pytest.raises(DownloadError, match="already running"):
        d.run()


def test_newer_manifest_than_the_server_is_refused(tmp_path, server):
    m = manifest()
    m["min_server"] = "99.0.0"
    with pytest.raises(DownloadError, match="99.0.0"):
        dl(tmp_path, server, manifest=m).run()


# --------------------------------------------------------------------------- the server: API, gate, reload
@pytest.fixture
def fake_load(monkeypatch):
    """models.load without ONNX: a detector when megadetector.onnx exists, a classifier with embedder.onnx."""
    def load(models_dir, data_dir=None, species_off=()):
        det = FakeDetector() if (models_dir / "megadetector.onnx").exists() else None
        return det, FakeClassifier() if (models_dir / "embedder.onnx").exists() else models.Unclassified()
    monkeypatch.setattr(models, "load", load)


def own_service(settings, source, server):
    sv = Service(settings, source=source)          # loads (fake) models from MODELS_DIR itself
    sv.downloader = ModelDownloader(settings.models_dir, manifest=manifest(), base_url=server.url, backoff=0.01,
                                    on_done=lambda n: sv.wake())
    return sv


def test_admin_downloads_and_the_server_loads_them_without_restart(settings, source, server, fake_load):
    sv = own_service(settings, source, server)
    assert sv.detector is None
    c = TestClient(create_app(sv))
    r = c.get("/web/api/admin/models", headers=ADMIN)
    assert r.status_code == 200 and not r.json()["installed"] and r.json()["detector_installed"] is False
    r = c.post("/web/api/admin/models/download", headers=ADMIN, json={})
    assert r.status_code == 200 and r.json()["job"]["state"] in ("running", "done")
    sv.downloader.wait(30)
    d = c.get("/web/api/admin/models", headers=ADMIN).json()
    assert d["job"]["state"] == "done" and d["installed"]
    assert d["detector_installed"] is True and d["classifier"] == "FakeClassifier"
    assert isinstance(sv.detector, FakeDetector)
    assert c.get("/api/v1/status", headers=ADMIN).json()["detector_installed"] is True
    r = c.post("/web/api/admin/models/check", headers=ADMIN, json={})
    assert [f["state"] for f in r.json()["files"]] == ["ok", "ok"]
    assert c.get("/web/api/config", headers=ADMIN).json()["models"] == ["embedder.onnx", "megadetector.onnx"]


def test_download_twice_at_once_is_409(settings, source, server, fake_load):
    sv = own_service(settings, source, server)
    c = TestClient(create_app(sv))
    sv.downloader.job = {"state": "running", "files": {}}
    assert c.post("/web/api/admin/models/download", headers=ADMIN, json={}).status_code == 409
    assert c.post("/web/api/admin/models/check", headers=ADMIN, json={}).status_code == 409


def test_manual_copy_is_picked_up(settings, source, server, fake_load):
    sv = own_service(settings, source, server)
    settings.models_dir.mkdir(parents=True)
    (settings.models_dir / "megadetector.onnx").write_bytes(b"copied by hand")
    assert sv.maybe_reload_models() is True and sv.detector is not None
    assert sv.maybe_reload_models() is False            # nothing changed since
    c = TestClient(create_app(sv))
    assert c.get("/web/api/setup/info", headers=ADMIN).json()["detector_installed"] is True


def test_reload_failure_keeps_the_old_models(settings, source, server, fake_load, monkeypatch):
    sv = own_service(settings, source, server)
    settings.models_dir.mkdir(parents=True)
    (settings.models_dir / "megadetector.onnx").write_bytes(b"half copied")

    def broken(*a, **k):
        raise RuntimeError("truncated")
    monkeypatch.setattr(models, "load", broken)
    assert sv.maybe_reload_models() is False and sv.detector is None


def test_services_with_fake_models_never_reload(service, settings):
    settings.models_dir.mkdir(parents=True)
    (settings.models_dir / "megadetector.onnx").write_bytes(b"x")
    assert service.maybe_reload_models() is False and isinstance(service.detector, FakeDetector)


def test_share_key_gets_403_on_every_models_route(service):
    c = TestClient(create_app(service))
    r = c.post("/api/v1/share-keys", headers=ADMIN, json={"label": "N", "scopes": ["forecast", "activity"]})
    h = {"Authorization": "Bearer " + r.json()["token"]}
    for method, path in (("GET", "/web/api/admin/models"), ("POST", "/web/api/admin/models/download"),
                         ("POST", "/web/api/admin/models/check"), ("POST", "/web/api/admin/models/cancel")):
        assert c.request(method, path, headers=h, json={}).status_code == 403, path
        assert c.request(method, path, json={}).status_code == 401, path
    assert service.downloader.job["state"] == "idle"


def test_unclaimed_server_cant_download_until_claimed(tmp_path, source, server, fake_load):
    fresh = Settings(data_dir=tmp_path, source="local:" + str(tmp_path / "photos"), tz="America/Denver",
                     weather_enabled=False)
    sv = own_service(fresh, source, server)
    sv.firstrun = firstrun.FirstRun(fresh, net=firstrun.NetInfo())
    c = TestClient(create_app(sv), client=("192.168.50.20", 50000))
    r = c.post("/web/api/admin/models/download", json={})
    assert r.status_code == 503 and r.json().get("setup_required")
    assert sv.downloader.job["state"] == "idle" and server.log == []
    assert c.post("/web/api/setup/claim", json={}).status_code == 200     # home network: the wizard's cookie
    assert c.post("/web/api/admin/models/download", json={}).status_code == 200
    sv.downloader.wait(30)
    assert sv.downloader.job["state"] == "done"


# --------------------------------------------------------------------------- CLI
@pytest.fixture
def cli_env(tmp_path, server, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CHF_MODELS_URL", server.url)
    monkeypatch.setattr(model_download, "load_manifest", lambda path=None: manifest())
    return tmp_path


def test_cli_status_download_check(cli_env, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["models", "status"])
    assert e.value.code == 2 and "missing" in capsys.readouterr().out
    cli.main(["models", "download"])
    assert "Installed: megadetector.onnx, embedder.onnx" in capsys.readouterr().err
    assert (cli_env / "models/embedder.onnx").read_bytes() == EMB
    cli.main(["models", "status"])                   # exit 0 now
    assert "matches the release" in capsys.readouterr().out
    cli.main(["models", "check", "--json"])
    j = json.loads(capsys.readouterr().out)
    assert j["installed"] and [f["state"] for f in j["files"]] == ["ok", "ok"]


def test_cli_download_failure_exits_nonzero(cli_env, server):
    server.files["embedder.onnx"] = bytes(len(EMB))
    with pytest.raises(SystemExit) as e:
        cli.main(["models", "download"])
    assert "SHA-256" in str(e.value.code)
