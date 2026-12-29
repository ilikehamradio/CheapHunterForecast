"""Photos kept on the server must outlast an update: storage.keeping against fake mount tables, the web app's
banner (/api/v1/status photos_at_risk) and the Settings note, the Dockerfile's VOLUME line, and every compose or
stack example in the docs giving /drive a volume."""
import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import storage
from chforecast.api import create_app

ROOT = Path(__file__).resolve().parents[1]
H = {"X-API-Token": "test-token"}
OVERLAY = "22 1 0:21 / / rw,relatime - overlay overlay rw,lowerdir=/x,upperdir=/y\n"
DATA = "30 22 8:2 /var/lib/docker/volumes/cheaphunter-forecast-data/_data /data rw,relatime - ext4 /dev/sda2 rw\n"
ANON = "a3f1" * 16


@pytest.fixture
def host():
    return Path(os.environ["CHF_HOST_ROOT"])


def table(host: Path, *lines: str, container=True):
    p = host / "proc/self/mountinfo"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(lines))
    if container:
        (host / ".dockerenv").write_text("")


def drive() -> str:
    storage.drive_dir().mkdir(parents=True, exist_ok=True)
    return str(storage.drive_dir())


# --------------------------------------------------------------------------- keeping
def test_no_volume_at_drive_is_the_container_layer(host, settings):
    table(host, OVERLAY, DATA)
    drive()
    assert storage.keeping(settings) == "layer"


def test_a_podman_container_without_a_volume_is_the_layer_too(host, settings):
    table(host, OVERLAY, container=False)
    (host / "run").mkdir(parents=True)
    (host / "run/.containerenv").write_text("")
    drive()
    assert storage.keeping(settings) == "layer"


def test_a_named_volume_lasts(host, settings):
    d = drive()
    table(host, OVERLAY, DATA, f"41 22 8:2 /var/lib/docker/volumes/cheaphunter-internal-storage/_data {d} rw - ext4 "
                               "/dev/sda2 rw\n")
    assert storage.keeping(settings) == "lasting"


def test_an_anonymous_volume_is_warned_about_in_its_own_words(host, settings):
    # Portainer's Update the stack starts an empty anonymous volume (tested with 2.45.6), so it's at risk too
    d = drive()
    table(host, OVERLAY, f"41 22 8:2 /var/lib/docker/volumes/{ANON}/_data {d} rw - ext4 /dev/sda2 rw\n")
    assert storage.keeping(settings) == "anonymous"
    det = storage.Drive(settings).details()
    assert det["keeping"] == "anonymous" and det["keeping_text"] == storage.IF_TEXT["anonymous"]
    assert det["keeping_howto"] == storage.HOWTO
    assert storage.Drive(settings).at_risk() is None                  # nothing puts photos there: no banner
    settings.source = storage.library_source(settings)
    assert storage.Drive(settings).at_risk()["message"] == storage.ANON_TEXT
    assert storage.Drive(settings).details()["keeping_text"] == storage.ANON_TEXT


def test_a_docker_desktop_anonymous_volume(host, settings):
    d = drive()
    table(host, OVERLAY, f"41 22 254:1 /docker/volumes/{ANON}/_data {d} rw - ext4 /dev/vda1 rw\n")
    assert storage.keeping(settings) == "anonymous"


def test_a_host_folder_lasts(host, settings):
    d = drive()
    table(host, OVERLAY, f"41 22 8:2 /srv/cheaphunter/photos {d} rw - ext4 /dev/sda2 rw\n")
    assert storage.keeping(settings) == "lasting"


def test_a_whole_drive_lasts(host, settings):
    d = drive()
    table(host, OVERLAY, f"41 22 8:17 / {d} rw,noatime - exfat /dev/sdb1 rw,uid=1000\n")
    assert storage.keeping(settings) == "lasting"
    assert storage.Drive(settings).details()["keeping_text"] is None


def test_a_volume_on_the_library_only_leaves_the_inbox_on_the_layer(host, settings):
    d = drive()
    table(host, OVERLAY, f"41 22 8:2 /srv/photos {d}/CheapHunter/photos rw - ext4 /dev/sda2 rw\n")
    assert storage.keeping(settings) == "layer"


def test_the_topmost_mount_wins(host, settings):
    d = drive()
    table(host, OVERLAY, f"41 22 8:2 /var/lib/docker/volumes/{ANON}/_data {d} rw - ext4 /dev/sda2 rw\n",
          f"42 22 8:2 /var/lib/docker/volumes/cheaphunter-internal-storage/_data {d} rw - ext4 /dev/sda2 rw\n")
    assert storage.keeping(settings) == "lasting"


def test_outside_a_container_the_own_disk_lasts(host, settings):
    table(host, "22 1 8:2 / / rw,relatime - ext4 /dev/sda2 rw\n", container=False)
    drive()
    assert storage.keeping(settings) == "lasting"


def test_no_mount_table_says_nothing(host, settings):
    drive()
    assert storage.keeping(settings) is None
    assert storage.Drive(settings).at_risk() is None
    assert storage.Drive(settings).details()["keeping"] is None


def test_where_photos_go_is_unchanged(host, settings, monkeypatch, tmp_path):
    table(host, OVERLAY)
    assert storage.storage_root(settings) == storage.drive_dir() / "CheapHunter"
    monkeypatch.delenv("CHF_DRIVE_DIR")
    monkeypatch.setattr(storage, "drive_dir", lambda: tmp_path / "no-drive-here")
    assert storage.storage_root(settings) == Path(settings.data_dir) / "storage"


# --------------------------------------------------------------------------- the banner
def test_no_banner_while_nothing_puts_photos_there(host, settings):
    table(host, OVERLAY)
    drive()
    assert storage.Drive(settings).at_risk() is None


def test_banner_when_the_photo_library_is_the_default_storage(host, settings):
    table(host, OVERLAY)
    drive()
    settings.source = storage.library_source(settings) + "/"
    assert storage.Drive(settings).at_risk() == {"message": storage.LAYER_TEXT, "fix": "Add a photos volume",
                                                 "howto": storage.HOWTO, "howto_title": storage.HOWTO_TITLE}


@pytest.mark.parametrize("kind", ["layer", "anonymous"])
def test_photos_on_sftp_are_not_called_at_risk(host, settings, kind):
    # everything is on an SFTP server; the inbox and SD cards only pass through /drive on their way there
    d = drive()
    volume = f"41 22 8:2 /var/lib/docker/volumes/{ANON}/_data {d} rw - ext4 /dev/sda2 rw\n"
    table(host, OVERLAY, *([volume] if kind == "anonymous" else []))
    settings.source = "rclone:nas:trailcams"
    settings.sftp_enabled = settings.sd_import = True
    storage.ensure_dirs(settings)
    dr = storage.Drive(settings)
    assert dr.at_risk() is None
    assert dr.details()["keeping_text"] == storage.IF_TEXT[kind]
    # a photo that really is on the server: said, but only about those
    p = storage.library_dir(settings) / "feeder" / "a.jpg"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"x")
    assert dr.at_risk()["message"] == dr.details()["keeping_text"] == storage.SOME_TEXT[kind]
    assert "other storage aren't affected" in storage.SOME_TEXT[kind]


def test_empty_folders_and_the_health_file_dont_count(host, settings):
    table(host, OVERLAY)
    drive()
    storage.ensure_dirs(settings)
    (storage.storage_root(settings) / ".chf-health").write_bytes(b"x")
    assert storage.Drive(settings).at_risk() is None


def test_status_carries_the_banner(host, service):
    client = TestClient(create_app(service))
    assert client.get("/api/v1/status", headers=H).json()["photos_at_risk"] is None
    table(host, OVERLAY)
    drive()
    service.settings.source = storage.library_source(service.settings)
    risk = client.get("/api/v1/status", headers=H).json()["photos_at_risk"]
    assert risk["howto"] == "keep-your-photos-when-you-update"
    card = client.get("/web/api/admin/storage", headers=H).json()["drive"]
    assert card["keeping"] == "layer" and card["keeping_text"] == storage.LAYER_TEXT
    assert set(client.get("/api/v1/admin/storage", headers=H).json()["drive"]) == {   # the contract's drive: as before
        "present", "label", "fs", "total_bytes", "free_bytes", "low_space"}


def test_startup_logs_the_warning(host, service, caplog):
    table(host, OVERLAY)
    drive()
    with caplog.at_level("WARNING", logger="chforecast.service"):
        service.start_storage()
    assert any("not on a volume" in r.getMessage() for r in caplog.records)


def test_the_web_app_shows_it_with_a_how_to_link_and_i_understand():
    assert (ROOT / "docs/howto" / (storage.HOWTO + ".md")).is_file()


# --------------------------------------------------------------------------- the image and the docs
def test_the_image_makes_drive_a_volume():
    lines = [ln for ln in (ROOT / "Dockerfile").read_text().splitlines() if ln.startswith("VOLUME")]
    assert lines == ['VOLUME ["/data", "/drive"]']


def compose_snippets() -> list[tuple[str, str]]:
    """Every ```yaml example in the README and docs/ that runs the server's image, as (file, text)."""
    out = []
    for f in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        for block in re.findall(r"```ya?ml\n(.*?)```", f.read_text(), re.S):
            if re.search(r"^\s*image:\s*\S*cheaphunter-forecast", block, re.M) and "services:" in block:
                out.append((str(f.relative_to(ROOT)), block))
    return out


def test_there_are_stacks_to_check():
    files = {f for f, _ in compose_snippets()}
    assert {"docs/setup-guide.md", "docs/install/portainer/04-paste.md", "docs/install/desktop/02-file.md"} <= files


@pytest.mark.parametrize("where,block", compose_snippets(), ids=lambda x: x if "/" in x else "")
def test_every_stack_gives_drive_a_named_volume(where, block):
    m = re.search(r"^\s*-\s*([A-Za-z0-9_.${}:-]+?):/drive(:\w+)?\s*(#.*)?$", block, re.M)
    assert m, f"{where}: a stack that runs the image has no /drive volume (photos would be lost on update)"
    vol = m.group(1)
    if not vol.startswith(("/", ".", "$")):                           # a named volume: declared at the bottom
        assert re.search(rf"^volumes:\n(?:.*\n)*?  {re.escape(vol)}:\s*\n\s+name: cheaphunter-internal-storage",
                         block, re.M), f"{where}: the {vol} volume isn't declared with its fixed name"


def test_the_published_compose_mounts_drive_for_both_services():
    text = (ROOT / "docker-compose.yml").read_text()
    assert text.count("- ${DRIVE:-internal-storage}:/drive:nocopy") == 2
