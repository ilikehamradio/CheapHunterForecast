"""deploy/install.sh end to end against a fake `docker`, run the way the README says: piped into bash.

Under `curl ... | sudo bash` the script arrives on stdin. A command that reads stdin (`docker compose exec -T`
forwards it to the container) must not swallow the rest of the script, or the installer stops silently after
"Waiting for the server", without the pairing QR code.
"""
import os
import platform
import shutil
import socket
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "deploy/install.sh"

pytestmark = pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64", "aarch64", "arm64")
    or not all(shutil.which(t) for t in ("bash", "curl", "realpath")),
    reason="needs Linux (x86_64/arm64), bash, curl and realpath")

# Just enough of docker and docker compose for a fresh install. `compose exec` reads all of stdin, as the real one
# does with -T, so a script still being read from stdin would lose its tail.
FAKE_DOCKER = r"""#!/usr/bin/env bash
case $1 in
    --version) echo "Docker version 29.0.0, build fake" ;;
    info) case "$*" in *OperatingSystem*) echo "Debian GNU/Linux 12" ;; *SecurityOptions*) echo "name=seccomp" ;;
          *) echo 29.0.0 ;; esac ;;
    version) echo 29.0.0 ;;
    compose)
        shift
        case " $* " in
            *" version "*) echo 2.30.0 ;;
            *" config --images "*) echo ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.0 ;;
            *" exec "*)
                cat >/dev/null
                case " $* " in
                    *" pair "*) echo "FAKE PAIRING CODE" ;;
                    *"/data/models/"*) exit 1 ;;
                esac ;;
        esac ;;
esac
exit 0
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def setup(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(docker.stat().st_mode | stat.S_IXUSR)
    rel = tmp_path / "rel" / "vtest"
    rel.mkdir(parents=True)
    shutil.copy(ROOT / "docker-compose.yml", rel / "docker-compose.yml")
    shutil.copy(ROOT / ".env.example", rel / "env.example")
    inst = tmp_path / "inst"
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path),
        "INSTALL_DIR": str(inst), "CHF_RAW_BASE": f"file://{tmp_path / 'rel'}", "CHF_REF": "vtest",
        "CHF_NONINTERACTIVE": "1", "CHF_YES": "1", "CHF_SKIP_PULL": "1", "CHF_WAIT_TRIES": "1",
        "CHF_TTY": str(tmp_path / "no-tty"), "COMPOSE_PROJECT_NAME": "chf-install-test",
        "DOMAIN": "none", "HTTP_PORT": str(free_port()), "PUBLIC_URL": "https://forecast.example.com",
        "TZ": "America/Denver", "LAT": "33.30", "LON": "-108.45",
    }
    return inst, env


def check_finished(r: subprocess.CompletedProcess, inst: Path):
    assert r.returncode == 0, r.stdout + r.stderr
    assert "FAKE PAIRING CODE" in r.stdout, r.stdout + r.stderr
    assert "Dashboard: https://forecast.example.com/" in r.stdout
    env = (inst / ".env").read_text()
    assert "PUBLIC_URL=https://forecast.example.com" in env and "LAT=33.30" in env
    assert (inst / "docker-compose.yml").is_file()


def test_install_piped_into_bash_runs_to_the_end(setup):
    inst, env = setup
    r = subprocess.run(["bash"], input=INSTALL.read_text(), env=env, capture_output=True, text=True, timeout=60)
    check_finished(r, inst)


def test_install_from_a_file(setup):
    inst, env = setup
    r = subprocess.run(["bash", str(INSTALL)], stdin=subprocess.DEVNULL, env=env, capture_output=True, text=True,
                       timeout=60)
    check_finished(r, inst)


def env_line(inst: Path, key: str) -> str | None:
    for line in (inst / ".env").read_text().splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1]
    return None


def test_local_source_gets_an_absolute_photo_folder(setup):
    inst, env = setup
    r = subprocess.run(["bash", str(INSTALL)], stdin=subprocess.DEVNULL, env=env, capture_output=True, text=True,
                       timeout=60)
    check_finished(r, inst)
    assert env_line(inst, "PHOTO_DIR") == str(inst / "photos")
    assert (inst / "photos").is_dir()


def test_local_source_relative_photo_dir_is_made_absolute(setup, tmp_path):
    inst, env = setup
    r = subprocess.run(["bash", str(INSTALL)], stdin=subprocess.DEVNULL, env={**env, "PHOTO_DIR": "trailcam"},
                       cwd=tmp_path, capture_output=True, text=True, timeout=60)
    check_finished(r, inst)
    assert env_line(inst, "PHOTO_DIR") == str(tmp_path / "trailcam")    # never a bare name (a volume name)


def test_rclone_source_creates_no_photo_folder(setup):
    inst, env = setup
    r = subprocess.run(["bash", str(INSTALL)], stdin=subprocess.DEVNULL,
                       env={**env, "PHOTO_SOURCE": "rclone:dropbox:"}, capture_output=True, text=True, timeout=60)
    check_finished(r, inst)
    assert env_line(inst, "PHOTO_SOURCE") == "rclone:dropbox:"
    assert env_line(inst, "PHOTO_DIR") == ""          # docker-compose.yml then mounts the empty placeholder volume
    assert not (inst / "photos").exists()


def test_release_without_files_says_so_and_changes_nothing(setup):
    inst, env = setup
    r = subprocess.run(["bash", str(INSTALL)], stdin=subprocess.DEVNULL, env={**env, "CHF_REF": "v9.9.9"},
                       capture_output=True, text=True, timeout=60)
    assert r.returncode != 0
    assert "couldn't download" in r.stderr and "Is v9.9.9 a published release" in r.stderr, r.stderr
    assert not inst.exists()
