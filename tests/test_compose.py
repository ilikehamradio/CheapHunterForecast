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
KEYS = {"PHOTO_DIR", "PHOTO_SOURCE", "CHF_IMAGE_TAG", "HTTP_PORT", "BIND_ADDR", "DOMAIN"}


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
