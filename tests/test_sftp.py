"""The SFTP inbox (sftp.py), with a real AsyncSSH server on 127.0.0.1 and a real SFTP client: sign-in, lockout,
no shell, no forwarding, staying inside the inbox, upload-only rules, and sorting uploads into the library."""
import asyncio
import os
import socket
import time
from pathlib import Path

import asyncssh
import pytest

from chforecast import imports, sftp, storage


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture
def inbox(service, monkeypatch):
    monkeypatch.setattr(sftp, "FAIL_DELAY", 0.01)
    box = sftp.Inbox(service.settings, service.hub, port=free_port(), host="127.0.0.1")
    service.inbox = box
    box.password = box.login.set_password()
    assert box.start()
    yield box
    box.stop()


def run(coro):
    return asyncio.run(coro)


async def connect(box, password=None, user=sftp.USER, **kw):
    return await asyncssh.connect("127.0.0.1", box.port, username=user,
                                  password=box.password if password is None else password,
                                  known_hosts=None, client_keys=None, agent_path=None, preferred_auth="password",
                                  **kw)


def wait_for(fn, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_password_is_strong_and_only_hashed(inbox, service):
    pw = inbox.password
    assert len(pw) == 24 and pw.count("-") == 4
    raw = (service.settings.data_dir / "sftp" / "login.json").read_text()
    assert pw not in raw and "scrypt$" in raw
    assert oct((service.settings.data_dir / "sftp" / "login.json").stat().st_mode)[-3:] == "600"
    assert oct((service.settings.data_dir / "sftp" / "ssh_host_ed25519_key").stat().st_mode)[-3:] == "600"


def test_host_key_is_kept_and_its_fingerprint_matches(inbox, service):
    fp = sftp.fingerprint(service.settings.data_dir)
    assert fp.startswith("SHA256:")

    async def go():
        async with await connect(inbox) as c:
            return c.get_server_host_key().get_fingerprint("sha256")
    assert run(go()) == fp
    assert sftp.fingerprint(service.settings.data_dir) == fp           # the same after reading it again


def test_upload_lands_in_the_inbox_and_is_sorted_into_the_library(inbox, service, tmp_path):
    photo = tmp_path / "IMAG0001.JPG"
    photo.write_bytes(os.urandom(50_000))

    async def go():
        async with await connect(inbox) as c:
            async with c.start_sftp_client() as s:
                await s.mkdir("north")
                await s.put(str(photo), "north/IMAG0001.JPG")
                await s.put(str(photo), "north/again.jpg")             # same content: skipped later
                names = await s.listdir("north")
                return sorted(names)
    assert "IMAG0001.JPG" in run(go())
    lib = storage.import_dir(service.settings)        # staged for the default storage (forward.py)
    wait_for(lambda: (lib / "north" / "IMAG0001.JPG").exists())
    imp = wait_for(lambda: next((i for i in service.hub.listing()["recent"] if i["state"] == "done"), None))
    assert imp["source"] == "sftp" and imp["camera"] == "north"
    assert (imp["files_total"], imp["files_done"], imp["files_skipped"]) == (2, 1, 1)
    assert (lib / "north" / "IMAG0001.JPG").read_bytes() == photo.read_bytes()
    assert not list(storage.inbox_dir(service.settings).rglob("*.JPG"))


def test_wrong_password_and_lockout(inbox, service, monkeypatch, caplog):
    async def bad():
        try:
            await connect(inbox, password="wrong-password-123")
        except (asyncssh.PermissionDenied, asyncssh.DisconnectError, ConnectionError, OSError):
            return False
        return True
    for _ in range(sftp.MAX_FAILS):
        assert run(bad()) is False
    assert inbox.lockout.wait("127.0.0.1") > 0
    assert run(bad()) is False
    with pytest.raises((asyncssh.Error, ConnectionError, OSError)):     # locked out: even the right password
        run(connect(inbox))
    assert "wrong-password-123" not in caplog.text and inbox.password not in caplog.text
    assert "failed login" in caplog.text


def test_wrong_user_is_refused_and_not_logged(inbox, caplog):
    with pytest.raises((asyncssh.PermissionDenied, asyncssh.DisconnectError)):
        run(connect(inbox, user="root"))
    assert "root" not in caplog.text and "wrong user name" in caplog.text


def test_lockout_doubles_and_expires():
    t = [1000.0]
    lo = sftp.Lockout(clock=lambda: t[0])
    for _ in range(sftp.MAX_FAILS):
        lo.fail("10.0.0.5")
    assert lo.wait("10.0.0.5") == sftp.LOCK_FIRST and lo.wait("10.0.0.6") == 0
    t[0] += sftp.LOCK_FIRST + 1
    assert lo.wait("10.0.0.5") == 0
    for _ in range(sftp.MAX_FAILS):
        lo.fail("10.0.0.5")
    assert lo.wait("10.0.0.5") == 2 * sftp.LOCK_FIRST


def test_many_failures_from_everywhere_pause_all_logins():
    lo = sftp.Lockout(clock=lambda: 50.0)
    for i in range(sftp.GLOBAL_MAX):
        lo.fail(f"10.0.{i}.1")
    assert lo.wait("192.168.1.9") > 0


def test_no_shell_no_commands_no_forwarding(inbox):
    async def go():
        async with await connect(inbox) as c:
            with pytest.raises((asyncssh.ChannelOpenError, asyncssh.ProcessError, asyncssh.Error)):
                r = await c.run("id", check=True)
                assert r.exit_status != 0
            with pytest.raises((asyncssh.ChannelOpenError, asyncssh.Error)):
                await c.open_connection("127.0.0.1", 80)
            with pytest.raises((asyncssh.ChannelListenError, asyncssh.Error)):
                await c.forward_remote_port("127.0.0.1", 0, "127.0.0.1", 22)
    run(go())


def test_stays_inside_the_inbox(inbox, service, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    box = storage.inbox_dir(service.settings)
    os.symlink(tmp_path, box / "escape")                 # a link that got there somehow

    async def go():
        async with await connect(inbox) as c:
            async with c.start_sftp_client() as s:
                assert await s.realpath("/") == "/"
                assert await s.realpath("../../..") == "/"
                for p in ("/etc", "../" * 8 + "etc", "/escape", "escape/secret.txt"):
                    with pytest.raises((asyncssh.SFTPError, OSError)):
                        await s.listdir(p)
                with pytest.raises(asyncssh.SFTPError):
                    await s.symlink("/etc/passwd", "pw")
                with pytest.raises(asyncssh.SFTPError):
                    await s.put(str(outside), "escape/new.jpg")
                listing = await s.listdir("/")
                return listing
    names = run(go())
    assert ".chf-import-index.db" not in names
    assert not (tmp_path / "new.jpg").exists() and outside.read_text() == "secret"


def test_upload_only_rules(inbox, service, tmp_path):
    box = storage.inbox_dir(service.settings)
    (box / "cam").mkdir()
    (box / "cam" / "old.jpg").write_bytes(b"someone else's")
    up = tmp_path / "x.jpg"
    up.write_bytes(os.urandom(1000))

    async def go():
        async with await connect(inbox) as c:
            async with c.start_sftp_client() as s:
                with pytest.raises(asyncssh.SFTPError):
                    await s.get("cam/old.jpg", str(tmp_path / "got.jpg"))          # no reading back
                with pytest.raises(asyncssh.SFTPError):
                    await s.put(str(up), "cam/old.jpg")                            # no overwriting
                with pytest.raises(asyncssh.SFTPError):
                    await s.remove("cam/old.jpg")                                  # no deleting others' files
                with pytest.raises(asyncssh.SFTPError):
                    await s.rename("cam/old.jpg", "cam/new.jpg")
                with pytest.raises(asyncssh.SFTPError):
                    await s.rmdir("cam")
                # a client that uploads to a temporary name and renames it when done
                await s.put(str(up), "cam/x.jpg.filepart")
                await s.rename("cam/x.jpg.filepart", "cam/x.jpg")
                await s.put(str(up), "cam/mine.jpg")
                await s.remove("cam/mine.jpg")                                     # its own upload: fine
    run(go())
    assert (box / "cam" / "old.jpg").read_bytes() == b"someone else's"
    lib = storage.import_dir(service.settings)        # staged for the default storage (forward.py)
    wait_for(lambda: (lib / "cam" / "x.jpg").exists())
    imp = wait_for(lambda: next((i for i in service.hub.listing()["recent"] if i["state"] == "done"), None))
    assert imp["files_done"] == 1


def test_read_write_mode(inbox, service, tmp_path):
    inbox.mode = "readwrite"
    box = storage.inbox_dir(service.settings)
    (box / "notes.txt").write_text("hello")

    async def go():
        async with await connect(inbox) as c:
            async with c.start_sftp_client() as s:
                await s.get("notes.txt", str(tmp_path / "n.txt"))
                await s.rename("notes.txt", "n2.txt")
                await s.remove("n2.txt")
                with pytest.raises(asyncssh.SFTPError):
                    await s.symlink("x", "y")
    run(go())
    assert (tmp_path / "n.txt").read_text() == "hello"


def test_public_key_login(inbox, service, tmp_path):
    key = asyncssh.generate_private_key("ssh-ed25519")
    inbox.login.add_key(key.export_public_key().decode() + " my laptop")
    inbox.login.clear_password()

    async def go():
        async with asyncssh.connect("127.0.0.1", inbox.port, username=sftp.USER, client_keys=[key],
                                    known_hosts=None, agent_path=None) as c:
            async with c.start_sftp_client() as s:
                return await s.listdir("/")
    run(go())
    with pytest.raises((asyncssh.PermissionDenied, asyncssh.DisconnectError)):
        run(connect(inbox))                                              # the password is gone


def test_bad_keys_are_refused(service):
    login = sftp.Login(service.settings.data_dir)
    for bad in ("", "hello", "-----BEGIN OPENSSH PRIVATE KEY-----", "ssh-ed25519 notbase64"):
        with pytest.raises(ValueError):
            login.add_key(bad)


def test_only_home_addresses():
    for ok in ("192.168.1.20", "10.0.0.3", "172.20.0.1", "127.0.0.1", "::1", "fe80::1", "fd00::5",
               "::ffff:192.168.1.4"):
        assert sftp.home_address(ok), ok
    for no in ("8.8.8.8", "100.64.0.1", "100.100.1.1", "2001:4860::8888", "", "nonsense"):
        assert not sftp.home_address(no), no


def test_outside_addresses_are_refused(inbox, monkeypatch):
    monkeypatch.setattr(sftp, "home_address", lambda ip: False)
    with pytest.raises((asyncssh.Error, ConnectionError, OSError)):
        run(connect(inbox))


def test_leftover_files_are_swept_in(service, inbox):
    box = storage.inbox_dir(service.settings)
    (box / "east").mkdir()
    (box / "east" / "a.jpg").write_bytes(b"left behind")
    (box / "east" / "b.jpg.part").write_bytes(b"still coming")
    inbox._sweep(0)
    lib = storage.import_dir(service.settings)        # staged for the default storage (forward.py)
    assert (lib / "east" / "a.jpg").exists() and (box / "east" / "b.jpg.part").exists()


def test_off_by_default_and_toggled_from_settings(service):
    assert service.settings.sftp_enabled is False
    service.inbox.port = free_port()
    service.inbox.host = "127.0.0.1"
    service.start_storage()
    try:
        assert not service.inbox.running
        service.update_settings({"sftp_enabled": True})
        assert service.inbox.running
        service.update_settings({"sftp_enabled": False})
        assert not service.inbox.running
    finally:
        service.inbox.stop()
        service.sd.stop()


def test_a_session_that_uploads_nothing_records_no_import(inbox, service, tmp_path):
    box = storage.inbox_dir(service.settings)
    (box / "cam").mkdir()
    (box / "cam" / "old.jpg").write_bytes(b"there already")
    up = tmp_path / "x.jpg"
    up.write_bytes(b"new")

    async def go():
        async with await connect(inbox) as c:
            async with c.start_sftp_client() as s:
                with pytest.raises(asyncssh.SFTPError):
                    await s.put(str(up), "cam/old.jpg")                            # refused: no import
                with pytest.raises(asyncssh.SFTPError):
                    await s.put(str(up), "nowhere/x.jpg")                          # no such folder
    run(go())
    time.sleep(0.5)
    assert not inbox.sessions
    assert service.hub.listing() == {"active": None, "recent": []}
