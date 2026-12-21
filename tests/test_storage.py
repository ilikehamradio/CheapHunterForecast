"""hardware.py and storage.py against fake /proc and /sys trees and fake mount tables."""
import os
from pathlib import Path

import pytest

from chforecast import hardware, storage


def write(p: Path, text: str | bytes):
    p.parent.mkdir(parents=True, exist_ok=True)
    (p.write_bytes if isinstance(text, bytes) else p.write_text)(text)


@pytest.fixture
def root():
    return Path(os.environ["CHF_HOST_ROOT"])


def test_pi_from_the_device_tree(root):
    write(root / "proc/device-tree/model", b"Raspberry Pi 5 Model B Rev 1.0\x00")
    assert hardware.info() == {"model": "Raspberry Pi 5 Model B Rev 1.0", "is_pi": True}


def test_pi_from_cpuinfo_when_docker_hides_the_device_tree(root):
    write(root / "proc/cpuinfo", "processor\t: 0\nHardware\t: BCM2835\nRevision\t: c03114\n"
                                 "Serial\t\t: 10000000deadbeef\nModel\t\t: Raspberry Pi 4 Model B Rev 1.4\n")
    m = hardware.model()
    assert m == "Raspberry Pi 4 Model B Rev 1.4" and hardware.is_pi(m)
    assert "deadbeef" not in str(hardware.info())          # never the serial


def test_pc_from_dmi(root):
    write(root / "sys/class/dmi/id/sys_vendor", "Dell Inc.\n")
    write(root / "sys/class/dmi/id/product_name", "OptiPlex 7050\n")
    assert hardware.info() == {"model": "Dell Inc. OptiPlex 7050", "is_pi": False}


def test_placeholder_dmi_is_no_model(root):
    write(root / "sys/class/dmi/id/sys_vendor", "To Be Filled By O.E.M.\n")
    write(root / "sys/class/dmi/id/product_name", "To Be Filled By O.E.M.\n")
    assert hardware.info() == {"model": None, "is_pi": False}


def test_nothing_known(root):
    assert hardware.info() == {"model": None, "is_pi": False}


MOUNTINFO_DRIVE = ("22 1 0:21 / / rw,relatime - overlay overlay rw\n"
                   "40 22 8:2 /var/lib/docker/volumes/cheaphunter-forecast-data/_data /data rw,relatime - ext4 "
                   "/dev/root rw\n"
                   "41 22 8:17 / {drive} rw,noatime - exfat /dev/sdb1 rw,uid=1000,gid=1000,fmask=0022\n")
MOUNTINFO_VOLUME = ("22 1 0:21 / / rw,relatime - overlay overlay rw\n"
                    "41 22 179:2 /var/lib/docker/volumes/cheaphunter-internal-storage/_data {drive} rw,relatime - "
                    "ext4 /dev/mmcblk0p2 rw\n")


def test_drive_present(root, settings):
    drive = storage.drive_dir()
    drive.mkdir(parents=True)
    write(root / "proc/self/mountinfo", MOUNTINFO_DRIVE.format(drive=drive))
    st = storage.Drive(settings).status()
    assert st["present"] and st["fs"] == "exFAT" and st["label"] == "CHFPHOTOS"
    assert st["total_bytes"] > 0 and st["free_bytes"] >= 0
    assert set(st) == {"present", "label", "fs", "total_bytes", "free_bytes", "low_space"}
    d = storage.Drive(settings).details()
    assert d["health"] == "ok" and d["library"].endswith("CheapHunter/photos")


def test_a_plain_volume_is_not_a_drive(root, settings):
    drive = storage.drive_dir()
    drive.mkdir(parents=True)
    write(root / "proc/self/mountinfo", MOUNTINFO_VOLUME.format(drive=drive))
    assert storage.Drive(settings).status() == {"present": False, "label": None, "fs": None, "total_bytes": None,
                                                "free_bytes": None, "low_space": False}


def test_label_from_env(root, settings, monkeypatch):
    drive = storage.drive_dir()
    drive.mkdir(parents=True)
    write(root / "proc/self/mountinfo", MOUNTINFO_DRIVE.format(drive=drive))
    monkeypatch.setenv("DRIVE_LABEL", "TRAILCAMS")
    assert storage.Drive(settings).status()["label"] == "TRAILCAMS"


def test_read_only_drive_is_reported(root, settings):
    drive = storage.drive_dir()
    drive.mkdir(parents=True)
    write(root / "proc/self/mountinfo", MOUNTINFO_DRIVE.format(drive=drive).replace(" / {} rw,noatime".format(drive),
                                                                                    " / {} ro,noatime".format(drive)))
    d = storage.Drive(settings).details()
    assert d["health"] == "read_only" and "Read-only" in d["health_text"]


def test_unwritable_storage_is_not_healthy(settings, monkeypatch):
    def nope(*a, **k):
        raise OSError(5, "Input/output error")
    monkeypatch.setattr(storage.os, "fsync", nope)
    assert storage.Drive(settings)._probe() == "error"


def test_low_space():
    gb = 1024 ** 3
    assert storage.low_space(1000 * gb, 1 * gb)          # under 2 GB
    assert storage.low_space(1000 * gb, 40 * gb)         # under 5 %
    assert not storage.low_space(1000 * gb, 100 * gb)
    assert not storage.low_space(None, None)


def test_mount_points_with_spaces_are_read(root, tmp_path):
    write(root / "proc/self/mountinfo", "41 22 8:17 / /media/my\\040drive rw - vfat /dev/sdb1 rw\n")
    m = storage.mount_of(Path("/media/my drive"))
    assert m is not None and m.fstype == "vfat"


def test_library_paths_outside_docker(settings, monkeypatch):
    monkeypatch.delenv("CHF_DRIVE_DIR")
    monkeypatch.setattr(storage, "drive_dir", lambda: Path("/nonexistent-drive-for-tests"))
    assert storage.library_dir(settings) == settings.data_dir / "storage" / "photos"
    assert storage.library_source(settings) == "local:" + str(settings.data_dir / "storage" / "photos")
