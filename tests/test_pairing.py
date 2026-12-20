"""CheapHunter is only ever paired with an https:// PUBLIC_URL; the web app itself still works over http."""
import pytest
from fastapi.testclient import TestClient

from chforecast import cli, pairing
from chforecast.api import create_app

H = {"X-API-Token": "test-token"}
HTTPS = "https://forecast.example.com"


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


ALLOWED = [HTTPS, "HTTPS://Forecast.example.com", "https://forecast.example.com:8443/", "https://203.0.113.7",
           "http://10.1.2.3:8080", "http://172.16.0.9", "http://172.31.255.1:8080", "http://192.168.1.5:8080",
           "http://127.0.0.1:8080", "http://localhost:8080", "http://LOCALHOST", "http://169.254.10.1",
           "http://[::1]:8080", "http://[fe80::1%25eth0]:8080", "http://[fd12:3456::1]", "http://[fc00::5]",
           "http://[::ffff:192.168.1.5]"]
REFUSED = ["http://forecast.example.com", "http://203.0.113.7:8080", "http://8.8.8.8", "http://172.32.0.1",
           "http://172.15.0.1", "http://100.64.0.1", "http://100.100.1.2:8080", "http://deercam.local:8080",
           "http://myserver", "http://192.168.1.1.example.com", "http://192.168.1.1@forecast.example.com",
           "http://user:pw@192.168.1.5", "http://192.168.1.300", "http://[2001:db8::1]", "http://[fe00::1]",
           "http://192.168.1.5:99999", "ftp://192.168.1.5", "forecast.example.com", "192.168.1.5", "https://",
           "http://", "http://0.0.0.0:8080"]


@pytest.mark.parametrize("url", ALLOWED)
def test_url_allowed(url):
    assert pairing.url_problem(url) is None


@pytest.mark.parametrize("url", REFUSED)
def test_url_refused(url):
    assert pairing.url_problem(url) == pairing.HTTPS_ONLY


def test_url_not_set():
    assert pairing.url_problem("") == pairing.NOT_SET and pairing.url_problem(None) == pairing.NOT_SET


def test_payload_and_qr_refuse_http(settings):
    settings.public_url = "http://forecast.example.com"
    with pytest.raises(pairing.PairingError, match="must be an https://"):
        pairing.payload(settings)
    with pytest.raises(pairing.PairingError):
        pairing.qr_text(settings)
    for url in (HTTPS, "http://192.168.1.5:8080"):           # a home server on the LAN pairs over http
        settings.public_url = url
        assert pairing.payload(settings)["url"] == url and pairing.qr_text(settings)


def test_web_pairing_card(client, service):
    service.settings.public_url = "http://forecast.example.com"
    r = client.get("/web/api/pairing", headers=H).json()
    assert r["svg"] is None and "https://" in r["error"] and "kind" not in r
    assert r["token"] == "test-token"                       # still shown: it signs browsers in
    assert client.get("/", headers=H).status_code == 200    # the web app itself works over http
    service.settings.public_url = HTTPS
    r = client.get("/web/api/pairing", headers=H).json()
    assert r["error"] is None and r["url"] == HTTPS and "<svg" in r["svg"]


def test_share_key_without_https_has_no_pairing(client, service):
    r = client.post("/api/v1/share-keys", headers=H, json={"label": "Neighbor", "scopes": ["forecast"]}).json()
    assert r["token"].startswith("chs_") and r["pairing"] is None and r["qr_svg"] is None
    assert r["pairing_error"] == pairing.NOT_SET
    service.settings.public_url = HTTPS
    r = client.post("/api/v1/share-keys", headers=H, json={"label": "Buddy", "scopes": ["forecast"]}).json()
    assert r["pairing"]["url"] == HTTPS and r["pairing"]["role"] == "share" and r["qr_svg"] and r["pairing_error"] is None


def test_admin_settings_refuse_http_public_url(client, service):
    r = client.put("/web/api/admin/settings", headers=H, json={"public_url": "http://forecast.example.com"})
    assert r.status_code == 422 and pairing.HTTPS_ONLY in r.text
    assert service.settings.public_url == ""
    r = client.put("/web/api/admin/settings", headers=H, json={"public_url": HTTPS + "/"})
    assert r.status_code == 200 and service.settings.public_url == HTTPS
    r = client.put("/web/api/admin/settings", headers=H, json={"public_url": "http://192.168.1.5:8080"})
    assert r.status_code == 200 and service.settings.public_url == "http://192.168.1.5:8080"
    for bad in ("http://100.64.0.1", "http://192.168.1.1.example.com"):
        assert client.put("/web/api/admin/settings", headers=H, json={"public_url": bad}).status_code == 422
    assert client.put("/web/api/admin/settings", headers=H, json={"public_url": ""}).status_code == 200


def test_env_public_url_is_flagged_not_fatal(monkeypatch, tmp_path):
    monkeypatch.setenv("PUBLIC_URL", " http://forecast.example.com/ ")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    s = cli.Settings.from_env()                               # loads: the web app keeps working over http
    assert s.public_url == "http://forecast.example.com" and pairing.url_problem(s.public_url) == pairing.HTTPS_ONLY


def test_cli_pair_and_share_refuse_http(settings, monkeypatch, capsys):
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: settings))
    settings.public_url = "http://forecast.example.com"
    with pytest.raises(SystemExit):
        cli.main(["pair"])
    assert pairing.HTTPS_ONLY in capsys.readouterr().err
    assert cli.print_pairing(settings) is False               # serve prints the warning and carries on
    cli.main(["share", "create", "Neighbor"])
    out = capsys.readouterr().out
    assert pairing.HTTPS_ONLY in out and "Key: chs_" in out
    settings.public_url = HTTPS
    cli.main(["pair"])
    assert "Token: test-token" in capsys.readouterr().out
