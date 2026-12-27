"""First-run setup: the unclaimed gate, the three ways to claim, the lockout, home-network detection (and its traps),
the time zone setting, and that installs from before first-run setup aren't affected."""
import ipaddress
import json
import logging
import os
import re
import stat
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import cli, db, firstrun, pairing
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from tests.conftest import FakeClassifier, FakeDetector, api_routes

# what a container on a Docker bridge network sees: its own network, and the host as gateway
DOCKER = firstrun.NetInfo(hops=[ipaddress.ip_network("172.18.0.0/16")], gateways={ipaddress.ip_address("172.18.0.1")})
LAN = ("192.168.50.20", 50000)
OPEN = {("GET", "/api/v1/health"), ("GET", "/setup"), ("GET", "/web/api/setup/status"),
        ("POST", "/web/api/setup/claim"), ("GET", "/static/{name}"),
        ("GET", "/favicon.ico"),          # a plain icon, no data
        ("GET", "/howto"), ("GET", "/static/howto/{name}"),   # the How-to help pages: no data
        # the new pages (nextui.py): static files that open /setup themselves
        ("GET", "/next"), ("GET", "/next/"), ("GET", "/next/assets/{name}"), ("GET", "/next/{path:path}")}


@pytest.fixture
def fresh(tmp_path):
    """A new server: no API_TOKEN, nothing in DATA_DIR."""
    return Settings(data_dir=tmp_path, source="local:" + str(tmp_path / "photos"), tz="America/Denver",
                    weather_enabled=False)


@pytest.fixture
def svc(fresh, source):
    sv = Service(fresh, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    sv.firstrun = firstrun.FirstRun(fresh, net=DOCKER)
    return sv


def app_for(svc):
    return create_app(svc)


def client(app, peer=LAN):
    return TestClient(app, client=peer)


# --------------------------------------------------------------------------- the gate
def test_unclaimed_server_answers_only_setup(svc):
    app = app_for(svc)
    c = client(app)
    routes = api_routes(app)
    assert len(routes) > 40
    for method, path in routes:
        if (method, path) in OPEN:
            continue
        url = re.sub(r"\{[^}]+\}", "1", path)
        r = c.request(method, url, json={}, follow_redirects=False)
        if (method, path) == ("GET", "/"):
            assert r.status_code == 307 and r.headers["location"] == "/setup"
            continue
        assert r.status_code == 503, (method, path, r.status_code)
        assert r.json()["setup_required"] is True and r.json()["setup_url"] == "/setup"
    # a token doesn't help, and docs are closed too
    assert c.get("/api/v1/status", headers={"X-API-Token": "anything"}).status_code == 503
    assert c.get("/api/openapi.json").status_code == 503
    assert c.get("/api/v1/health").status_code == 200
    assert c.get("/setup?old=1").status_code == 200 and "static/setup.js" in c.get("/setup?old=1").text
    assert c.get("/static/setup.js").status_code == 200
    assert c.get("/?code=ABC-DEF-GHJ", follow_redirects=False).headers["location"] == "/setup?code=ABC-DEF-GHJ"
    assert not pairing.token_path(svc.settings.data_dir).exists()


def test_status_says_little(svc):
    st = client(app_for(svc)).get("/web/api/setup/status").json()
    assert st == {"claimed": False, "home_network": True, "why": None, "locked_seconds": 0, "version": st["version"]}


# --------------------------------------------------------------------------- the setup code
def test_code_format_and_file(fresh):
    code = firstrun.ensure_code(fresh.data_dir)
    assert re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{3}-[0-9A-HJKMNP-TV-Z]{3}-[0-9A-HJKMNP-TV-Z]{3}", code)
    assert len(firstrun.ALPHABET) == 32 and firstrun.CODE_LEN * 5 >= 45        # 45 bits
    assert firstrun.ensure_code(fresh.data_dir) == code                       # kept across restarts
    assert stat.S_IMODE(os.stat(firstrun.code_path(fresh.data_dir)).st_mode) == 0o600
    assert len({firstrun.new_code() for _ in range(200)}) == 200
    # read as typed: case, dashes and spaces don't matter; O/I/L read as 0/1
    assert firstrun.normalize("ab0-1c d") == firstrun.normalize("AbO-iCD") == firstrun.normalize("ABOLCD")


def test_claim_with_the_code(svc):
    app = app_for(svc)
    started = []
    svc.firstrun.on_claim.append(lambda: started.append(1))
    code = firstrun.ensure_code(svc.settings.data_dir)
    c = client(app, ("203.0.113.9", 4000))                                   # from the internet: needs the code
    assert c.post("/web/api/setup/claim", json={}).status_code == 403
    assert c.post("/web/api/setup/claim", json={"code": "AAA-AAA-AAA"}).status_code == 403
    r = c.post("/web/api/setup/claim", json={"code": code.lower().replace("-", " ")})
    assert r.status_code == 200 and r.json()["how"] == "code" and started == [1]
    token = pairing.token_path(svc.settings.data_dir).read_text().strip()
    assert r.cookies.get("chf_token") == token and token != code
    # signed in: the wizard's admin routes and the API work; the code is gone and can't be used again
    assert c.get("/web/api/setup/info").status_code == 200
    assert c.get("/api/v1/status").status_code == 200
    assert c.get("/web/api/setup/status").json() == {"claimed": True, "signed_in": True, "owner": True, "finished": False}
    assert not firstrun.code_path(svc.settings.data_dir).exists()
    other = client(app, LAN)
    assert other.post("/web/api/setup/claim", json={"code": code}).status_code == 409
    assert other.post("/web/api/setup/claim", json={}).status_code == 409
    assert other.get("/api/v1/status").status_code == 401                    # claimed: normal auth now
    assert other.get("/web/api/setup/status").json() == {"claimed": True, "signed_in": False, "owner": False, "finished": None}
    meta = json.loads(db.get_meta(svc.reader(), firstrun.CLAIM_META))
    assert meta["how"] == "code"


def test_claim_never_logs_the_token(svc, caplog):
    caplog.set_level(logging.DEBUG)
    code = firstrun.ensure_code(svc.settings.data_dir)
    client(app_for(svc)).post("/web/api/setup/claim", json={"code": code})
    token = pairing.token_path(svc.settings.data_dir).read_text().strip()
    assert token not in caplog.text and "claimed with code" in caplog.text


def test_wrong_codes_lock_out_per_address_and_for_everyone(svc):
    app = app_for(svc)
    code = firstrun.ensure_code(svc.settings.data_dir)
    t = [0.0]
    svc.firstrun.lockout.clock = lambda: t[0]
    a = client(app, ("203.0.113.1", 1))
    for i in range(5):
        r = a.post("/web/api/setup/claim", json={"code": "WRONG-%d" % i})
        assert r.status_code == 403
    r = a.post("/web/api/setup/claim", json={"code": code})                 # even the right code, while locked
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert a.get("/web/api/setup/status").json()["locked_seconds"] > 0
    b = client(app, ("203.0.113.2", 1))
    for i in range(4):
        assert b.post("/web/api/setup/claim", json={"code": "WRONG"}).status_code == 403
    assert b.post("/web/api/setup/claim", json={"code": "WRONG"}).status_code == 403   # the 10th wrong code overall
    c = client(app, ("198.51.100.7", 1))
    assert c.post("/web/api/setup/claim", json={"code": code}).status_code == 429      # global lock
    t[0] += firstrun.Lockout.LOCK + 1
    assert c.post("/web/api/setup/claim", json={"code": code}).status_code == 200


def test_home_network_claim_needs_no_code_and_isnt_locked_out(svc):
    app = app_for(svc)
    svc.firstrun.lockout.clock = lambda: 0.0
    bad = client(app, ("203.0.113.1", 1))
    for _ in range(10):
        bad.post("/web/api/setup/claim", json={"code": "WRONG"})
    r = client(app, LAN).post("/web/api/setup/claim", json={})
    assert r.status_code == 200 and r.json()["how"] == "home network"


def test_lan_claim_can_be_turned_off(fresh, source):
    fresh.setup_allow_lan = False
    sv = Service(fresh, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    app = create_app(sv)
    sv.firstrun.net = DOCKER
    c = client(app, LAN)
    assert c.get("/web/api/setup/status").json()["home_network"] is False
    assert c.post("/web/api/setup/claim", json={}).status_code == 403


def test_another_way_of_claiming_starts_the_server_too(svc):
    """`chforecast pair --rotate` in a shell makes the token: the running server notices, and starts its work."""
    app = app_for(svc)
    started = []
    svc.firstrun.on_claim.append(lambda: started.append(1))
    firstrun.ensure_code(svc.settings.data_dir)
    pairing.rotate_token(svc.settings)
    assert client(app).get("/api/v1/status").status_code == 401 and started == [1]
    assert not firstrun.code_path(svc.settings.data_dir).exists()


# --------------------------------------------------------------------------- home-network detection
def verdict(peer, xff=None, extra=None, trusted=firstrun.DEFAULT_TRUSTED, net=DOCKER):
    """What the app would decide: client is what uvicorn's ProxyHeadersMiddleware makes of X-Forwarded-For."""
    from uvicorn.middleware.proxy_headers import _TrustedHosts
    hosts = _TrustedHosts(trusted)
    client_ip = peer
    if xff and peer in hosts:
        client_ip = hosts.get_trusted_client_address(xff)[0] or peer
    headers = {**({"x-forwarded-for": xff} if xff else {}), **(extra or {})}
    return firstrun.lan_verdict(peer, client_ip, headers, firstrun.trusts(trusted, peer), net)


@pytest.mark.parametrize("peer,xff,extra,ok,why", [
    # a browser on the home network, straight to the published port (Docker keeps its address)
    ("192.168.50.20", None, None, True, "direct"),
    ("10.0.0.5", None, None, True, "direct"),
    ("fd12:3456::20", None, None, True, "direct"),
    ("::ffff:192.168.50.20", None, None, True, "direct"),
    # the internet, straight in
    ("203.0.113.9", None, None, False, "internet"),
    ("2001:db8::1", None, None, False, "internet"),
    # carrier-grade NAT and Tailscale's 100.64.0.0/10 aren't home
    ("100.64.3.4", None, None, False, "cgnat"),
    ("100.101.102.103", None, None, False, "cgnat"),
    # Docker's userland proxy (IPv6 or localhost to a published port) connects from the gateway on anyone's behalf,
    # without X-Forwarded-For: never home, even with a header the visitor may have written themselves
    ("172.18.0.1", None, None, False, "gateway"),
    ("172.18.0.1", "192.168.50.20", None, False, "gateway"),
    # a program on the server itself
    ("127.0.0.1", None, None, False, "local"),
    ("::1", None, None, False, "local"),
    # a reverse proxy in Docker (NPM, Caddy, Traefik) adds X-Forwarded-For: its client decides
    ("172.18.0.5", "192.168.50.20", None, True, "proxied"),
    ("172.18.0.5", "203.0.113.9", None, False, "internet"),
    # a visitor's own forged header ahead of the proxy's: the proxy appends the real address, which wins
    ("172.18.0.5", "192.168.50.20, 203.0.113.9", None, False, "internet"),
    # tunnels (cloudflared, Tailscale Funnel, ngrok) connect from a private address and pass the real client on
    ("172.18.0.7", "198.51.100.23", {"cf-connecting-ip": "198.51.100.23"}, False, "internet"),
    ("127.0.0.1", "198.51.100.23", None, False, "internet"),
    ("172.18.0.7", "192.168.50.20", {"cf-connecting-ip": "198.51.100.23"}, False, "internet"),
    # a tunnel or container that doesn't say who's behind it: not home
    ("172.18.0.7", None, None, False, "hop-no-xff"),
    ("172.18.0.7", None, {"forwarded": "for=192.168.50.20"}, False, "proxy-no-xff"),
    ("172.18.0.7", None, {"x-real-ip": "192.168.50.20"}, False, "proxy-no-xff"),
    # a proxy on the LAN that's in TRUSTED_PROXIES
    ("192.168.50.2", "192.168.50.20", None, True, "proxied"),
    ("192.168.50.2", "203.0.113.9", None, False, "internet"),
    ("172.18.0.5", "100.64.1.1", None, False, "internet"),
    ("garbage", None, None, False, "unknown"),
])
def test_lan_verdicts(peer, xff, extra, ok, why):
    assert verdict(peer, xff, extra) == (ok, why)


def test_untrusted_proxy_headers_dont_count():
    # TRUSTED_PROXIES=127.0.0.1 (an older .env): NPM's container isn't trusted, so its header can't be read
    assert verdict("172.18.0.5", "192.168.50.20", trusted="127.0.0.1") == (False, "untrusted-proxy")
    assert verdict("172.18.0.5", None, trusted="127.0.0.1") == (False, "hop-no-xff")


def test_lan_claim_through_the_whole_app(svc):
    """The app reads X-Forwarded-For itself (ProxyHeadersMiddleware inside it) and keeps the real peer."""
    app = app_for(svc)
    npm = client(app, ("172.18.0.5", 1))
    st = npm.get("/web/api/setup/status", headers={"X-Forwarded-For": "203.0.113.9"}).json()
    assert st["home_network"] is False and "internet" in st["why"]
    gw = client(app, ("172.18.0.1", 1))
    assert gw.post("/web/api/setup/claim", json={}, headers={"X-Forwarded-For": "192.168.50.20"}).status_code == 403
    r = npm.post("/web/api/setup/claim", json={}, headers={"X-Forwarded-For": "192.168.50.20",
                                                           "X-Forwarded-Proto": "https"})
    assert r.status_code == 200 and "secure" in r.headers["set-cookie"].lower()


def test_read_netinfo_bridge_and_host(tmp_path):
    def proc(route, v6=""):
        d = tmp_path / str(len(list(tmp_path.iterdir())))
        d.mkdir()
        (d / "route").write_text("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
                                 + route)
        (d / "ipv6_route").write_text(v6)
        return d
    # a container on two Docker networks: default route via 172.18.0.1
    bridge = proc("eth0\t00000000\t010012AC\t0003\t0\t0\t0\t00000000\t0\t0\t0\n"
                  "eth0\t000012AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n"
                  "eth1\t000014AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n")
    n = firstrun.read_netinfo(bridge, in_container=True)
    assert set(map(str, n.hops)) == {"172.18.0.0/16", "172.20.0.0/16"}
    assert {str(g) for g in n.gateways} == {"172.18.0.1", "172.20.0.1"}
    # host networking: the LAN isn't a hop (its browsers are people), docker0 is; the router is a gateway
    host = proc("wlan0\t00000000\t0132A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
                "docker0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n"
                "wlan0\t0032A8C0\t00000000\t0001\t0\t0\t600\t00FFFFFF\t0\t0\t0\n",
                "fd000000000000000000000000000000 40 00000000000000000000000000000000 00 "
                "00000000000000000000000000000000 00000100 00000002 00000000 00000001    wlan0\n")
    n = firstrun.read_netinfo(host, in_container=True)
    assert set(map(str, n.hops)) == {"172.17.0.0/16"}
    assert ipaddress.ip_address("192.168.50.1") in n.gateways
    assert firstrun.lan_verdict("192.168.50.20", "192.168.50.20", {}, True, n) == (True, "direct")
    assert firstrun.lan_verdict("192.168.50.1", "192.168.50.1", {}, True, n) == (False, "gateway")   # NAT loopback


# --------------------------------------------------------------------------- installs from before setup existed
def test_existing_installs_count_as_claimed(tmp_path, source):
    def s(sub, **kw):
        return Settings(data_dir=tmp_path / sub, source="local:/x", weather_enabled=False, **kw)
    assert not firstrun.is_claimed(s("new"))
    assert firstrun.is_claimed(s("env", api_token="from-env"))
    tok = s("tok")
    tok.data_dir.mkdir()
    pairing.token_path(tok.data_dir).write_text("old-token\n")
    assert firstrun.is_claimed(tok)
    # a database with data but no token file yet (the token was made on first use back then)
    data = s("data")
    con = db.init(data.db_path)
    with con:
        con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('north', 'North', '2026-01-01')")
    con.close()
    assert firstrun.is_claimed(data)
    # an empty database from an earlier unclaimed start isn't
    empty = s("empty")
    db.init(empty.db_path).close()
    assert not firstrun.is_claimed(empty)


def test_existing_install_behaves_as_before(tmp_path, source):
    s = Settings(data_dir=tmp_path, source="local:/x", weather_enabled=False)
    con = db.init(s.db_path)
    with con:
        con.execute("INSERT INTO photos (path, size, status, queued_at) VALUES ('a/1.jpg', 1, 'queued', '2026-01-01')")
    con.close()
    sv = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    c = TestClient(create_app(sv))
    assert c.get("/api/v1/status").status_code == 401                         # normal auth, no setup gate
    assert c.get("/", follow_redirects=False).status_code == 200
    tok = pairing.get_token(s)                                                # made on first use, as before
    assert c.get("/api/v1/status", headers={"X-API-Token": tok}).status_code == 200
    assert c.post("/web/api/setup/claim", json={}).status_code == 409


# --------------------------------------------------------------------------- the command line
@pytest.fixture
def cli_env(fresh, monkeypatch):
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: fresh))
    return fresh


def test_setup_link_command(cli_env, capsys):
    cli_env.public_url = "https://forecast.example.com"
    cli.main(["setup-link"])
    out = capsys.readouterr().out
    code = firstrun.read_code(cli_env.data_dir)
    assert f"https://forecast.example.com/setup?code={code}" in out and "scan" in out
    cli.main(["setup-link", "--base", "http://192.168.50.50", "--no-qr"])
    assert f"http://192.168.50.50/setup?code={code}" in capsys.readouterr().out
    cli.main(["setup-link", "--code-only"])
    assert capsys.readouterr().out.strip() == code
    pairing.rotate_token(cli_env)
    with pytest.raises(SystemExit) as e:
        cli.main(["setup-link"])
    assert e.value.code == 3


def test_setup_link_placeholder_without_public_url(cli_env, capsys):
    cli.main(["setup-link"])
    out = capsys.readouterr().out
    assert "http://YOUR-SERVER-ADDRESS/setup?code=" in out and "scan" not in out


def test_pair_and_share_wait_for_setup(cli_env, capsys):
    with pytest.raises(SystemExit, match="isn't set up yet"):
        cli.main(["pair"])
    with pytest.raises(SystemExit, match="isn't set up yet"):
        cli.main(["share", "create", "Buddy"])
    assert not pairing.token_path(cli_env.data_dir).exists()
    cli_env.public_url = "https://forecast.example.com"
    cli.main(["pair", "--rotate"])                    # a shell on the server may skip setup
    assert firstrun.is_claimed(cli_env)


def test_serve_prints_the_setup_link_not_the_token(cli_env, capsys, monkeypatch):
    import uvicorn
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, *a, **kw: None)
    cli_env.public_url = "https://forecast.example.com"
    cli.main(["serve"])
    err = capsys.readouterr().err
    code = firstrun.read_code(cli_env.data_dir)
    assert f"https://forecast.example.com/setup?code={code}" in err
    assert not pairing.token_path(cli_env.data_dir).exists()     # no token until someone claims


# --------------------------------------------------------------------------- the time zone setting
def test_time_zone_is_a_web_setting(svc, source):
    s = svc.settings
    code = firstrun.ensure_code(s.data_dir)
    c = client(app_for(svc))
    c.post("/web/api/setup/claim", json={"code": code})
    assert "America/Chicago" in c.get("/web/api/admin/timezones").json()
    assert c.put("/web/api/admin/settings", json={"tz": "Mars/Base"}).status_code == 422
    # photos: one camera on local time, one on always-DST (its times depend on the zone)
    source.add("north/a.jpg", datetime(2026, 11, 1, 6, 0))
    source.add("east/b.jpg", datetime(2026, 11, 1, 7, 0))
    svc.poll_once()
    svc.work_once()
    with svc.writer() as con:
        con.execute("UPDATE cameras SET clock = 'always_dst' WHERE camera = 'east'")
        con.execute("INSERT INTO weather_hourly (point, ts, temp_f, final) VALUES ('33.3,-108.5', "
                    "'2026-11-01T06:00', 40, 1)")
    r = c.put("/web/api/admin/settings", json={"tz": "America/Chicago"})
    assert r.status_code == 200 and "tz" in r.json()["overridden"] and s.tz == "America/Chicago"
    svc.work_once()
    st = dict(svc.reader().execute("SELECT camera, max(status) FROM photos GROUP BY camera").fetchall())
    assert st == {"north": "done", "east": "done"}           # always-DST camera: times updated, not reprocessed
    ts = dict(svc.reader().execute("SELECT camera, ts FROM photos").fetchall())
    assert ts == {"north": "2026-11-01T06:00:00", "east": "2026-11-01T06:00:00"}
    assert svc.reader().execute("SELECT count(*) FROM weather_hourly").fetchone()[0] == 0   # fetched again
    # a restart keeps the web-app value over the environment's; the reset endpoint (API only) puts the environment's back
    again = Settings(data_dir=s.data_dir, source=s.source, tz="America/Denver", weather_enabled=False)
    assert Service(again, detector=None, classifier=None, source=source).settings.tz == "America/Chicago"
    r = c.delete("/web/api/admin/settings/tz").json()
    assert s.tz == "America/Denver" and "tz" not in r["overridden"]


def test_models_dir_from_env_is_what_the_wizard_and_loader_use(tmp_path, monkeypatch, source):
    """A models folder mounted outside the data volume (advanced: a /models:ro mount with MODELS_DIR=/models)."""
    from chforecast import models
    mdir = tmp_path / "mounted-models"
    mdir.mkdir()
    (mdir / "embedder.onnx").write_bytes(b"x")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MODELS_DIR", str(mdir))
    s = Settings.from_env()
    assert s.models_dir == mdir
    monkeypatch.delenv("MODELS_DIR")
    assert Settings.from_env().models_dir == tmp_path / "data" / "models"
    seen = []
    monkeypatch.setattr(models, "load", lambda d, data_dir=None: (seen.append(d), (None, None))[1])
    s.weather_enabled = False
    sv = Service(s, source=source)
    assert seen == [mdir] and sv.detector is None
    sv.firstrun = firstrun.FirstRun(s, net=DOCKER)
    c = client(app_for(sv))
    assert c.post("/web/api/setup/claim", json={}).status_code == 200        # home network
    info = c.get("/web/api/setup/info").json()
    assert info["models_dir"] == str(mdir) and info["models"] == ["embedder.onnx"]
    assert info["detector_installed"] is False


def test_setup_info_lists_this_computers_home_addresses(svc, monkeypatch):
    """The address step's "Only at home" address when the wizard is open on the server itself (localhost)."""
    from chforecast import pairing
    monkeypatch.setattr(pairing, "lan_addresses", lambda: ["192.168.50.50"])
    c = client(app_for(svc))
    assert c.post("/web/api/setup/claim", json={}).status_code == 200        # home network
    assert c.get("/web/api/setup/info").json()["home_addresses"] == ["192.168.50.50"]


def test_setup_wizard_points_cloud_users_to_the_guide():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "src/chforecast/webapp/setup.js").read_text()
    assert "Photos from cloud storage" in js and "docs/setup-guide.md" in js and "Settings → Photos → Photo source" in js
    guide = (Path(__file__).resolve().parents[1] / "docs/setup-guide.md").read_text()
    assert "### Photos from cloud storage" in guide        # the heading the wizard names


# --------------------------------------------------------------------------- the access log
def test_access_log_never_shows_the_setup_code(svc):
    """The setup link carries the code in its query string. A real uvicorn server (built the way `serve` builds it)
    logs the requests, with the code blanked; the deliberate log line with the link still shows it to the owner."""
    import socket
    import threading
    import time
    import urllib.request

    code = firstrun.ensure_code(svc.settings.data_dir)
    assert code in firstrun.link_text(code, None, qr=False)
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    server = cli.make_server(app_for(svc), "127.0.0.1", port)
    seen = []

    class Grab(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())
    grab = Grab()
    access = logging.getLogger("uvicorn.access")
    access.addHandler(grab)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        bare = code.replace("-", "").lower()
        for path in (f"/setup?code={code}", f"/?code={code}", f"/setup?x=1&code={bare}",
                     f"/web/api/setup/status?CODE={code}"):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5).read()
            except urllib.error.HTTPError:
                pass
    finally:
        server.should_exit = True
        t.join(10)
        access.removeHandler(grab)
    assert not t.is_alive()
    assert len(seen) >= 4 and all(firstrun.REDACTED in m for m in seen), seen
    joined = "\n".join(seen)
    assert code not in joined and code.replace("-", "") not in joined.upper()


def test_redact_blanks_secret_query_values_only():
    r = firstrun.redact
    assert r('1.2.3.4:5 - "GET /setup?code=7KQ-M3X-9TD HTTP/1.1" 200') == \
        '1.2.3.4:5 - "GET /setup?code=[hidden] HTTP/1.1" 200'
    assert r("/cb?state=abc&code=xyz&zone=UTC") == "/cb?state=[hidden]&code=[hidden]&zone=UTC"
    assert r("/web/api/season?zcode=1&barcode=2") == "/web/api/season?zcode=1&barcode=2"
    rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s"', ("peer", "GET", "/?code=A"), None)
    firstrun.RedactQuery().filter(rec)
    assert rec.getMessage() == 'peer - "GET /?code=[hidden]"'
