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
                    *" setup-link "*)
                        # FAKE_UNCLAIMED=1: a new server, which prints its setup link; else set up already (exit 3)
                        [[ ${FAKE_UNCLAIMED:-0} == 1 ]] || exit 3
                        echo "FAKE SETUP LINK $*" ;;
                    # FAKE_MODELS=1: the models are installed; else `models status` exits 2
                    *" models status "*) [[ ${FAKE_MODELS:-0} == 1 ]] || exit 2 ;;
                    *" models download "*) echo "FAKE MODELS DOWNLOAD"; [[ ${FAKE_DL_FAIL:-0} != 1 ]] || exit 1 ;;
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


def test_new_server_ends_with_the_setup_link(setup):
    """A server nobody has set up yet: the installer ends with its setup link instead of the pairing code."""
    inst, env = setup
    r = subprocess.run(["bash"], input=INSTALL.read_text(), env={**env, "FAKE_UNCLAIMED": "1"}, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "FAKE SETUP LINK" in r.stdout and "FAKE PAIRING CODE" not in r.stdout
    assert "--base" not in r.stdout          # PUBLIC_URL is set: the server builds the link from it


def test_new_server_without_public_url_gets_a_lan_address(setup):
    inst, env = setup
    env = {**env, "FAKE_UNCLAIMED": "1", "PUBLIC_URL": ""}
    r = subprocess.run(["bash", str(INSTALL)], stdin=subprocess.DEVNULL, env=env, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    line = next(x for x in r.stdout.splitlines() if "FAKE SETUP LINK" in x)
    assert "--base http://" in line, line
    assert ":" + env["HTTP_PORT"] in line


SS_SHIM = r"""#!/usr/bin/env bash
# port 80 is taken (say, by Nginx Proxy Manager); every other port is free
for a in "$@"; do [[ $a == "sport = :80" ]] && { echo "LISTEN 0 4096 0.0.0.0:80 0.0.0.0:*"; exit 0; }; done
exit 0
"""


def test_busy_port_80_without_a_terminal_takes_8080(setup, tmp_path):
    inst, env = setup
    ss = tmp_path / "bin" / "ss"
    ss.write_text(SS_SHIM)
    ss.chmod(0o755)
    env = {k: v for k, v in env.items() if k != "HTTP_PORT"}
    r = subprocess.run(["bash", str(INSTALL)], stdin=subprocess.DEVNULL, env=env, capture_output=True, text=True,
                       timeout=60)
    check_finished(r, inst)
    assert "Port 80 is in use" in r.stdout and env_line(inst, "HTTP_PORT") == "8080"


def test_busy_port_given_without_a_terminal_stops(setup, tmp_path):
    inst, env = setup
    ss = tmp_path / "bin" / "ss"
    ss.write_text(SS_SHIM)
    ss.chmod(0o755)
    r = subprocess.run(["bash", str(INSTALL)], stdin=subprocess.DEVNULL, env={**env, "HTTP_PORT": "80"},
                       capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and "port 80 (HTTP_PORT) is in use" in r.stderr, r.stdout + r.stderr


def test_default_port_is_80(setup):
    inst, env = setup
    env = {k: v for k, v in env.items() if k != "HTTP_PORT"}
    r = subprocess.run(["bash", str(INSTALL)], stdin=subprocess.DEVNULL, env=env, capture_output=True, text=True,
                       timeout=60)
    if "Port 80 is in use" in r.stdout:
        pytest.skip("port 80 is busy on this machine")
    check_finished(r, inst)
    assert env_line(inst, "HTTP_PORT") == "80"


ALL_FREE_SS = "#!/usr/bin/env bash\n# every port is free, whatever this machine is running\nexit 0\n"


def test_update_of_an_old_8080_install_stays_on_8080(setup, tmp_path):
    inst, env = setup
    # hermetic: the real 8080 may be in use (another test run, a dev server), which would move the install
    ss = tmp_path / "bin" / "ss"
    ss.write_text(ALL_FREE_SS)
    ss.chmod(0o755)
    inst.mkdir()
    old = (ROOT / "docker-compose.yml").read_text().replace("${HTTP_PORT:-80${DOMAIN:+80}}:80", "${HTTP_PORT:-8080}:8080")
    assert "HTTP_PORT:-8080" in old
    (inst / "docker-compose.yml").write_text(old)
    (inst / ".env").write_text("PHOTO_SOURCE=local:/photos\nPUBLIC_URL=https://forecast.example.com\nLAT=33.30\n")
    env = {k: v for k, v in env.items() if k != "HTTP_PORT"}
    r = subprocess.run(["bash", str(INSTALL)], stdin=subprocess.DEVNULL, env={**env, "CHF_UPDATE": "1"},
                       capture_output=True, text=True, timeout=60)
    check_finished(r, inst)
    assert env_line(inst, "HTTP_PORT") == "8080" and "stays on port 8080" in r.stdout


# --------------------------------------------------------------------------- the detection models at the end
def run_install(env, **extra):
    return subprocess.run(["bash"], input=INSTALL.read_text(), env={**env, **extra}, capture_output=True, text=True,
                          timeout=60)


def test_models_are_skipped_without_a_terminal_or_answer(setup):
    inst, env = setup
    r = run_install(env)
    check_finished(r, inst)
    assert "FAKE MODELS DOWNLOAD" not in r.stdout and "Models not downloaded" in r.stdout
    assert "chforecast models download" in r.stdout


def test_chf_models_download_downloads(setup):
    inst, env = setup
    r = run_install(env, CHF_MODELS="download")
    check_finished(r, inst)
    assert "FAKE MODELS DOWNLOAD" in r.stdout and "Installed" in r.stdout


def test_chf_models_skip_skips(setup):
    inst, env = setup
    r = run_install(env, CHF_MODELS="skip")
    check_finished(r, inst)
    assert "FAKE MODELS DOWNLOAD" not in r.stdout


def test_failed_model_download_still_finishes_the_install(setup):
    inst, env = setup
    r = run_install(env, CHF_MODELS="download", FAKE_DL_FAIL="1")
    check_finished(r, inst)
    assert "the model download didn't finish" in r.stderr


def test_models_already_installed_asks_nothing(setup):
    inst, env = setup
    r = run_install(env, CHF_MODELS="download", FAKE_MODELS="1")
    check_finished(r, inst)
    assert "FAKE MODELS DOWNLOAD" not in r.stdout and "Models not downloaded" not in r.stdout


@pytest.mark.parametrize("answer, downloads", [("\n", True), ("y\n", True), ("n\n", False)])
def test_interactive_question_defaults_to_yes(setup, tmp_path, answer, downloads):
    inst, env = setup
    tty = tmp_path / "tty"
    tty.write_text(answer)
    env = {k: v for k, v in env.items() if k != "CHF_NONINTERACTIVE"}
    r = run_install(env, CHF_TTY=str(tty), PHOTO_SOURCE="local:/photos", PHOTO_DIR=str(inst / "photos"))
    check_finished(r, inst)
    assert "Download them now? [Y/n]" in r.stderr
    assert ("FAKE MODELS DOWNLOAD" in r.stdout) == downloads
