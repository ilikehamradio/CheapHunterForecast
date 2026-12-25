"""docker-compose.yml as Docker Compose itself reads it (`docker compose config`, no daemon needed).

The photo mount: PHOTO_DIR set binds that host folder read-only at /photos; unset or empty (rclone sources) mounts
the empty placeholder volume, so Compose creates no ./photos folder on the host.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KEYS = {"PHOTO_DIR", "PHOTO_SOURCE", "CHF_IMAGE_TAG", "HTTP_PORT", "BIND_ADDR", "DOMAIN", "DRIVE", "DRIVE_FS", "DRIVE_LABEL",
        "DRIVE_OPTIONS", "SFTP_PORT", "SFTP_BIND_ADDR", "PUID", "PGID"}


def _compose_ok() -> bool:
    if not shutil.which("docker"):
        return False
    r = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True)
    return r.returncode == 0


pytestmark = pytest.mark.skipif(not _compose_ok(), reason="needs docker compose")


def clean_env() -> dict:
    """The caller's environment (docker needs PATH and HOME for its compose plugin), minus what would override .env."""
    return {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_") and k not in KEYS}


def config(tmp_path: Path, env: str) -> dict:
    shutil.copy(ROOT / "docker-compose.yml", tmp_path / "docker-compose.yml")
    (tmp_path / ".env").write_text((ROOT / ".env.example").read_text() + env)
    r = subprocess.run(["docker", "compose", "config", "--format", "json"], cwd=tmp_path, capture_output=True,
                       text=True, timeout=60, env=clean_env())
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def photos_mount(cfg: dict) -> dict:
    return next(v for v in cfg["services"]["forecast"]["volumes"] if v["target"] == "/photos")


def test_rclone_setup_mounts_the_placeholder_volume(tmp_path):
    cfg = config(tmp_path, "\nPHOTO_SOURCE=rclone:dropbox:\nPHOTO_DIR=\n")
    m = photos_mount(cfg)
    assert m["type"] == "volume" and m["source"] == "no-photos" and m["read_only"]
    assert cfg["volumes"]["no-photos"]["name"] == "cheaphunter-no-photos"
    assert not (tmp_path / "photos").exists()


def test_local_folder_is_a_read_only_bind(tmp_path):
    (tmp_path / "cams").mkdir()
    m = photos_mount(config(tmp_path, f"\nPHOTO_DIR={tmp_path / 'cams'}\n"))
    assert m["type"] == "bind" and m["source"] == str(tmp_path / "cams") and m["read_only"]


def test_relative_folder_is_relative_to_the_install_folder(tmp_path):
    m = photos_mount(config(tmp_path, "\nPHOTO_DIR=./photos\n"))
    assert m["type"] == "bind" and m["source"] == str(tmp_path / "photos")


def test_data_dir_comes_from_the_image(tmp_path):
    env = config(tmp_path, "")["services"]["forecast"].get("environment", {})
    assert "DATA_DIR" not in env       # the Dockerfile (ENV DATA_DIR=/data) and config.py both default to /data


def raw_config(tmp_path: Path, env: dict, *args) -> dict:
    shutil.copy(ROOT / "docker-compose.yml", tmp_path / "docker-compose.yml")
    r = subprocess.run(["docker", "compose", *args, "config", "--format", "json"], cwd=tmp_path, capture_output=True,
                       text=True, timeout=60, env={**clean_env(), **env})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_runs_without_any_env_file(tmp_path):
    """Zero settings: no .env at all. Port 80 on the host and in the container, the photo placeholder, no env."""
    cfg = raw_config(tmp_path, {})
    f = cfg["services"]["forecast"]
    assert [(p["host_ip"], p["published"], p["target"]) for p in f["ports"]] == [("0.0.0.0", "80", 80),
                                                                               ("0.0.0.0", "2222", 2222)]
    assert f["sysctls"] == {"net.ipv4.ip_unprivileged_port_start": "0"}
    assert not f.get("environment")
    assert photos_mount(cfg)["source"] == "no-photos"


def test_https_profile_moves_the_server_off_port_80(tmp_path):
    """With DOMAIN set Caddy has host ports 80 and 443; the server's own plain port moves to 8080, and Caddy reaches
    it on the Docker network at forecast:80."""
    cfg = raw_config(tmp_path, {"DOMAIN": "forecast.example.com", "BIND_ADDR": "127.0.0.1"}, "--profile", "https")
    f, c = cfg["services"]["forecast"], cfg["services"]["caddy"]
    assert [(p["host_ip"], p["published"]) for p in f["ports"]] == [("127.0.0.1", "8080"), ("0.0.0.0", "2222")]
    assert sorted(p["published"] for p in c["ports"]) == ["443", "80"]
    assert "reverse_proxy forecast:80" in cfg["configs"]["caddyfile"]["content"]


def test_http_port_still_wins(tmp_path):
    cfg = config(tmp_path, "\nHTTP_PORT=8080\n")      # an older install's .env keeps its port
    assert [(p["published"], p["target"]) for p in cfg["services"]["forecast"]["ports"]][0] == ("8080", 80)


def drive_mount(cfg: dict, service="forecast") -> dict:
    return next(v for v in cfg["services"][service]["volumes"] if v["target"] == "/drive")


def test_no_drive_keeps_photos_in_a_volume(tmp_path):
    cfg = raw_config(tmp_path, {})
    m = drive_mount(cfg)
    assert m["type"] == "volume" and m["source"] == "internal-storage"
    assert cfg["volumes"]["internal-storage"]["name"] == "cheaphunter-internal-storage"
    assert "photo-drive" not in cfg["volumes"]             # not even declared to Docker without DRIVE
    assert "sdcard" not in cfg["services"]                 # the SD-card add-on only with its profile


def test_external_drive_is_a_device_backed_volume(tmp_path):
    cfg = raw_config(tmp_path, {"DRIVE": "photo-drive"})
    assert drive_mount(cfg)["source"] == "photo-drive"
    v = cfg["volumes"]["photo-drive"]
    assert v["name"] == "cheaphunter-photo-drive" and v["driver"] == "local"
    assert v["driver_opts"] == {"type": "exfat", "device": "/dev/disk/by-label/CHFPHOTOS",
                                "o": "uid=1000,gid=1000,umask=0022,noatime"}


def test_ext4_drive_with_its_own_label(tmp_path):
    cfg = raw_config(tmp_path, {"DRIVE": "photo-drive", "DRIVE_FS": "ext4", "DRIVE_OPTIONS": "noatime",
                                "DRIVE_LABEL": "TRAILCAMS", "PUID": "1001"})
    assert cfg["volumes"]["photo-drive"]["driver_opts"] == {"type": "ext4", "device": "/dev/disk/by-label/TRAILCAMS",
                                                            "o": "noatime"}


def test_puid_reaches_the_drive_owner(tmp_path):
    cfg = raw_config(tmp_path, {"DRIVE": "photo-drive", "PUID": "1001", "PGID": "1002"})
    assert cfg["volumes"]["photo-drive"]["driver_opts"]["o"].startswith("uid=1001,gid=1002,")


def test_drive_is_mounted_without_copying_the_image_folder(tmp_path):
    # Docker copies an image folder (and its owner) into an empty volume on first use. On an exFAT or FAT drive the
    # owner can't change, so that copy failed with "lchown ... operation not permitted" and nothing started.
    cfg = raw_config(tmp_path, {"DRIVE": "photo-drive"}, "--profile", "sdcard")
    for service in ("forecast", "sdcard"):
        assert drive_mount(cfg, service).get("volume", {}).get("nocopy") is True, service
    assert drive_mount(raw_config(tmp_path, {}))["volume"]["nocopy"] is True


def test_sftp_port_can_move(tmp_path):
    cfg = raw_config(tmp_path, {"SFTP_PORT": "2200"})
    assert [(p["published"], p["target"]) for p in cfg["services"]["forecast"]["ports"]][1] == ("2200", 2222)


def test_sdcard_profile_is_least_privilege(tmp_path):
    cfg = raw_config(tmp_path, {"DRIVE": "photo-drive"}, "--profile", "sdcard")
    sd = cfg["services"]["sdcard"]
    assert not sd.get("privileged")
    assert sd["network_mode"] == "none" and not sd.get("ports")
    assert sd["cap_drop"] == ["ALL"] and sorted(sd["cap_add"]) == ["MKNOD", "SETGID", "SETUID", "SYS_ADMIN"]
    assert sd["device_cgroup_rules"] == ["b 8:* rm", "b 179:* rm"]        # read and mknod, never write
    assert "no-new-privileges:true" in sd["security_opt"]
    assert sd["command"] == ["chforecast", "sdcard-helper"]
    targets = {v["target"]: v["source"] for v in sd["volumes"]}
    assert targets == {"/drive": "photo-drive", "/run/chf": "run"}        # never the data volume
    assert sd["image"] == cfg["services"]["forecast"]["image"]


def test_the_image_installs_its_dependencies_before_copying_the_code():
    # P2: a change to the server's code reuses the dependency layer (21 s -> 8 s a rebuild here)
    text = (ROOT / "Dockerfile").read_text()
    deps, code, own = text.index("pip install --no-cache-dir -r /tmp/deps.txt"), text.index("COPY src ./src"), text.index("pip install --no-cache-dir --no-deps .")
    assert deps < code < own
    assert text.index("COPY pyproject.toml") < deps
