"""PUBLIC_URL and pairing: https is quiet; plain http still pairs (the app asks before using it) but warns, more
strongly when the host isn't a private/local IP. Unset or not a web address: no pairing."""
import pytest
from fastapi.testclient import TestClient

from chforecast import cli, pairing
from chforecast.api import create_app

H = {"X-API-Token": "test-token"}
HTTPS = "https://forecast.example.com"
PUBLIC_HTTP = "http://forecast.example.com"

QUIET = [HTTPS, "HTTPS://Forecast.example.com", "https://forecast.example.com:8443/", "https://203.0.113.7",
         "https://192.168.50.5", "https://deercam.local"]
LAN = ["http://10.1.2.3:8080", "http://172.16.0.9", "http://172.31.255.1:8080", "http://192.168.50.5:8080",
       "http://169.254.10.1", "http://[fe80::1%25eth0]:8080", "http://[fd12:3456::1]", "http://[fc00::5]",
       "http://[::ffff:192.168.50.5]", "HTTP://192.168.50.5"]
PUBLIC = [PUBLIC_HTTP, "http://203.0.113.7:8080", "http://8.8.8.8", "http://172.32.0.1", "http://172.15.0.1",
          "http://100.64.0.1", "http://100.100.1.2:8080", "http://deercam.local:8080", "http://myserver",
          "http://192.168.50.1.example.com", "http://[2001:db8::1]", "http://[fe00::1]", "http://0.0.0.0:8080",
          "http://192.168.50.300"]
INVALID = ["ftp://192.168.50.5", "forecast.example.com", "192.168.50.5", "https://", "http://",
           "http://192.168.50.5:99999", "http://192.168.50.1@forecast.example.com", "http://user:pw@192.168.50.5"]


@pytest.mark.parametrize("url", QUIET)
def test_https_is_quiet(url):
    assert pairing.url_problem(url) is None and pairing.url_warning(url) is None


@pytest.mark.parametrize("url", LAN)
def test_http_to_a_private_or_local_ip_gets_the_mild_warning(url):
    assert pairing.url_problem(url) is None and pairing.url_warning(url) == pairing.WARN_LAN


LOOPBACK = ["http://127.0.0.1:8080", "http://localhost:8080", "http://LOCALHOST", "http://[::1]:8080",
            "https://localhost", "http://127.0.0.2", "http://forecast.localhost"]


@pytest.mark.parametrize("url", LOOPBACK)
def test_localhost_warns_that_a_phone_cant_reach_it(url, monkeypatch):
    # a phone can't use the server's own name, https or not; the warning suggests a home-network address with the
    # same port. Made-up addresses: nothing is contacted.
    monkeypatch.setattr(pairing, "lan_addresses", lambda: ["10.0.0.7"])
    w = pairing.url_warning(url)
    assert pairing.url_problem(url) is None and w.startswith("PUBLIC_URL is this server's own name (")
    assert ("http://10.0.0.7:8080" if ":8080" in url else "http://10.0.0.7.") in w + "."
    monkeypatch.setattr(pairing, "lan_addresses", lambda: [])
    assert "your router's list of devices" in pairing.url_warning(url)


def test_lan_addresses_are_private_and_left_out_in_docker(monkeypatch):
    import socket as so
    class U:
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def connect(self, addr): assert addr[0] == "192.0.2.1"    # documentation-only: never routed
        def getsockname(self): return ("192.168.7.20", 5000)
    monkeypatch.setattr(pairing.socket, "socket", U)
    monkeypatch.setattr(pairing.socket, "getaddrinfo", lambda *a: [(0, 0, 0, "", ("127.0.1.1", 0)), (0, 0, 0, "", ("203.0.113.9", 0)), (0, 0, 0, "", ("10.1.1.1", 0))])
    monkeypatch.setattr(pairing.Path, "exists", lambda self: False)
    assert pairing.lan_addresses() == ["192.168.7.20", "10.1.1.1"]
    monkeypatch.setattr(pairing.Path, "exists", lambda self: str(self) == "/.dockerenv")
    assert pairing.lan_addresses() == []


@pytest.mark.parametrize("url", PUBLIC)
def test_other_http_gets_the_strong_warning(url):
    # lookalikes such as 192.168.50.1.example.com are names, not private IPs
    assert pairing.url_problem(url) is None and pairing.url_warning(url) == pairing.WARN_PUBLIC


@pytest.mark.parametrize("url", INVALID)
def test_not_a_web_address(url):
    assert pairing.url_problem(url) == pairing.INVALID and pairing.url_warning(url) is None


def test_warnings_point_to_the_docs():
    for m in (pairing.WARN_LAN, pairing.WARN_PUBLIC, pairing.NOT_SET, pairing.INVALID):
        assert "docs/reverse-proxy.md" in m
    assert pairing.url_problem("") == pairing.NOT_SET and pairing.url_warning("") is None


def test_payload_and_qr_for_http_and_https(settings):
    for url in (HTTPS, "http://192.168.50.5:8080", PUBLIC_HTTP):     # http still pairs
        settings.public_url = url
        assert pairing.payload(settings)["url"] == url and pairing.qr_text(settings)
    settings.public_url = ""
    with pytest.raises(pairing.PairingError, match="not set"):
        pairing.payload(settings)


def test_web_pairing_card(client, service):
    r = client.get("/web/api/pairing", headers=H).json()
    assert r["svg"] is None and r["error"] == pairing.NOT_SET and r["token"] == "test-token"
    service.settings.public_url = PUBLIC_HTTP
    r = client.get("/web/api/pairing", headers=H).json()
    assert "<svg" in r["svg"] and r["url"] == PUBLIC_HTTP and r["warning"] == pairing.WARN_PUBLIC
    service.settings.public_url = "http://192.168.50.5:8080"
    assert client.get("/web/api/pairing", headers=H).json()["warning"] == pairing.WARN_LAN
    service.settings.public_url = HTTPS
    r = client.get("/web/api/pairing", headers=H).json()
    assert r["error"] is None and r["warning"] is None and "<svg" in r["svg"]


def test_share_key_pairing_and_warning(client, service):
    r = client.post("/api/v1/share-keys", headers=H, json={"label": "Neighbor", "scopes": ["forecast"]}).json()
    assert r["token"].startswith("chs_") and r["pairing"] is None and r["qr_svg"] is None
    assert r["pairing_error"] == pairing.NOT_SET
    service.settings.public_url = PUBLIC_HTTP
    r = client.post("/api/v1/share-keys", headers=H, json={"label": "Buddy", "scopes": ["forecast"]}).json()
    assert r["pairing"]["url"] == PUBLIC_HTTP and r["qr_svg"] and r["pairing_warning"] == pairing.WARN_PUBLIC
    service.settings.public_url = HTTPS
    r = client.post("/api/v1/share-keys", headers=H, json={"label": "Friend", "scopes": ["forecast"]}).json()
    assert r["pairing"]["role"] == "share" and r["pairing_error"] is None and r["pairing_warning"] is None


def test_admin_settings_accept_http_with_a_warning(client, service):
    r = client.put("/web/api/admin/settings", headers=H, json={"public_url": PUBLIC_HTTP + "/"})
    assert r.status_code == 200 and service.settings.public_url == PUBLIC_HTTP
    assert r.json()["warnings"]["public_url"] == pairing.WARN_PUBLIC
    r = client.put("/web/api/admin/settings", headers=H, json={"public_url": "http://192.168.50.5:8080"})
    assert r.json()["warnings"]["public_url"] == pairing.WARN_LAN
    r = client.put("/web/api/admin/settings", headers=H, json={"public_url": HTTPS})
    assert r.json()["warnings"]["public_url"] is None
    for bad in ("ftp://x.example", "forecast.example.com"):
        r = client.put("/web/api/admin/settings", headers=H, json={"public_url": bad})
        assert r.status_code == 422 and "https://" in r.text
    assert client.put("/web/api/admin/settings", headers=H, json={"public_url": ""}).status_code == 200


def test_env_public_url_loads_and_is_flagged(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBLIC_URL", " http://forecast.example.com/ ")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    s = cli.Settings.from_env()
    assert s.public_url == PUBLIC_HTTP and pairing.url_warning(s.public_url) == pairing.WARN_PUBLIC


def test_cli_pair_and_share_warn_for_http(settings, monkeypatch, capsys):
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: settings))
    cli.main(["pair"])                                         # unset: no QR code, but the token and the steps
    out = capsys.readouterr()
    assert pairing.NOT_SET in out.err and "Token: test-token" in out.out and "This is my server" in out.out
    assert "URL:" not in out.out and "\u2588" not in out.out and "\u2580" not in out.out
    settings.public_url = PUBLIC_HTTP
    cli.main(["pair"])
    out = capsys.readouterr()
    assert pairing.WARN_PUBLIC in out.err and "Token: test-token" in out.out
    cli.main(["share", "create", "Neighbor"])
    out = capsys.readouterr().out
    assert pairing.WARN_PUBLIC in out and "Key: chs_" in out
    settings.public_url = HTTPS
    cli.main(["pair"])
    out = capsys.readouterr()
    assert out.err == "" and "Token: test-token" in out.out


def test_serve_startup_never_prints_the_token(settings, capsys):
    """Server output lands in `docker compose logs`, so startup only says how to pair (CLAUDE.md rule 6)."""
    for url in (HTTPS, PUBLIC_HTTP, ""):
        settings.public_url = url
        cli.print_serve_hint(settings)
        out = capsys.readouterr()
        assert "test-token" not in out.out + out.err
        assert "Token:" not in out.out + out.err
    settings.public_url = HTTPS
    cli.print_serve_hint(settings)
    assert "chforecast pair" in capsys.readouterr().err


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def test_new_token_says_up_front_when_the_token_is_set_in_env(tmp_path):
    # API_TOKEN in .env: the web app grays out New token with the reason, instead of asking and then being refused
    from chforecast.config import Settings
    from chforecast.service import Service
    from tests.conftest import FakeClassifier, FakeDetector
    env = Settings(data_dir=tmp_path / "a", source="local:" + str(tmp_path / "p"), weather_enabled=False, api_token="env-tok",
             public_url="https://forecast.example.com")
    c = TestClient(create_app(Service(env, detector=FakeDetector(), classifier=FakeClassifier())))
    p = c.get("/web/api/pairing", headers={"X-API-Token": "env-tok"}).json()
    assert p["rotate_blocked"] and ".env" in p["rotate_blocked"]
    r = c.post("/web/api/pairing/rotate", headers={"X-API-Token": "env-tok"}, json={})
    assert r.status_code == 409 and r.json()["detail"] == p["rotate_blocked"]
    own = Settings(data_dir=tmp_path / "b", source="local:" + str(tmp_path / "p"), weather_enabled=False,
             public_url="https://forecast.example.com")
    tok = pairing.rotate_token(own)
    c = TestClient(create_app(Service(own, detector=FakeDetector(), classifier=FakeClassifier())))
    assert c.get("/web/api/pairing", headers={"X-API-Token": tok}).json()["rotate_blocked"] is None
