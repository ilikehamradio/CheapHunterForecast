"""First-run setup: a new server starts unclaimed, and the first person to prove it's theirs becomes its admin.

While unclaimed the server serves only the setup page and its API, /api/v1/health and the static files (api.py's
SetupGate). There are three ways to claim it:

- the setup link with a one-time code, `<PUBLIC_URL>/setup?code=XXX-XXX-XXX`. The code is printed to the
  server log at startup and by `chforecast setup-link` (which the installer runs), and kept in DATA_DIR/setup_code
  (0600). It is not the admin token, works once, and wrong guesses lock the code out for a while (Lockout).
- from the home network without a code: the visitor's real address must be a private one (lan_verdict, below).
- a shell on the server: `chforecast pair --rotate` there makes the admin token, as before.

Claiming makes the admin token (pairing.rotate_token), marks the database, deletes the code and signs the browser
in. Installs from before this feature count as claimed already (is_claimed): an API_TOKEN, an api_token file, or a
database that holds data.
"""
from __future__ import annotations

import functools
import ipaddress
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import available_timezones

from . import db, pairing

log = logging.getLogger(__name__)

# Crockford's base32: no I, L, O or U, so nothing is easily misread. 9 characters = 45 bits.
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LEN = 9
MISREAD = str.maketrans({"O": "0", "I": "1", "L": "1"})
SETUP_PATH = "/setup"
CLAIM_META = "setup_claimed"           # meta key: JSON {"how": ..., "at": ...}
DONE_META = "setup_finished"           # the wizard was finished (or skipped)
PLACEHOLDER_BASE = "http://YOUR-SERVER-ADDRESS"


# --------------------------------------------------------------------------- access log
# The setup link carries the one-time code in its query string, and uvicorn's access log writes every request's
# path and query. RedactQuery (on the "uvicorn.access" logger, cli.serve) blanks the values of these parameters, so
# the code is never in the log except the one deliberate line that shows the owner the link (link_text). A cloud
# sign-in's code= and state= are blanked the same way.
SECRET_PARAMS = ("code", "state", "token", "key", "access_token")
_SECRET_RE = re.compile(r"([?&](?:%s)=)[^&#\s\"]*" % "|".join(SECRET_PARAMS), re.IGNORECASE)
REDACTED = "[hidden]"


def redact(text: str) -> str:
    return _SECRET_RE.sub(lambda m: m.group(1) + REDACTED, text)


class RedactQuery(logging.Filter):
    """Blanks secret query parameters in a log record's message and its string arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: redact(v) if isinstance(v, str) else v for k, v in record.args.items()}
        return True


def redact_access_log() -> None:
    """Put RedactQuery on uvicorn's access logger (and its handlers), once. Call after uvicorn.Config, which sets
    up logging."""
    lg = logging.getLogger("uvicorn.access")
    for target in (lg, *lg.handlers):
        if not any(isinstance(f, RedactQuery) for f in target.filters):
            target.addFilter(RedactQuery())


def code_path(data_dir: Path) -> Path:
    return data_dir / "setup_code"


def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
    return "-".join(raw[i:i + 3] for i in range(0, CODE_LEN, 3))


def normalize(code: str) -> str:
    """Upper case, without dashes or spaces, with O read as 0 and I or L as 1."""
    return "".join(c for c in (code or "").upper() if c not in "- \t").translate(MISREAD)


def read_code(data_dir: Path) -> str | None:
    try:
        v = code_path(data_dir).read_text().strip()
    except OSError:
        return None
    return v or None


def ensure_code(data_dir: Path) -> str:
    """The setup code, made on first use. Created with O_EXCL, so the server and `chforecast setup-link` agree."""
    have = read_code(data_dir)
    if have:
        return have
    data_dir.mkdir(parents=True, exist_ok=True)
    code = new_code()
    try:
        fd = os.open(code_path(data_dir), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return read_code(data_dir) or code
    with os.fdopen(fd, "w") as f:
        f.write(code + "\n")
    return code


def drop_code(data_dir: Path) -> None:
    try:
        code_path(data_dir).unlink()
    except FileNotFoundError:
        pass


def code_matches(data_dir: Path, given: str) -> bool:
    have = read_code(data_dir)
    if not have or not given:
        return False
    return secrets.compare_digest(normalize(have).encode(), normalize(given).encode())


DATA_TABLES = ("cameras", "photos", "share_keys", "settings", "refills", "visits")


def is_claimed(s) -> bool:
    """Whether this server has an owner: API_TOKEN is set, the api_token file exists, setup was done, or the
    database already holds data (an install from before first-run setup existed)."""
    if s.api_token or pairing.token_path(s.data_dir).exists():
        return True
    if not s.db_path.exists():
        return False
    try:
        con = sqlite3.connect(f"file:{s.db_path}?mode=ro", uri=True, timeout=30)
    except sqlite3.Error:
        return True             # a database we can't open: never hand it to a stranger
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "meta" in tables and con.execute("SELECT 1 FROM meta WHERE key = ?", (CLAIM_META,)).fetchone():
            return True
        return any(t in tables and con.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in DATA_TABLES)
    except sqlite3.Error:
        return True
    finally:
        con.close()


def setup_link(code: str, base: str | None) -> tuple[str, bool]:
    """(link, real): the setup link, on PUBLIC_URL or the given base; real is False for the placeholder address."""
    real = bool(base) and pairing.url_problem(base) is None
    return f"{base.rstrip('/') if real else PLACEHOLDER_BASE}{SETUP_PATH}?code={code}", real


def link_text(code: str, base: str | None, qr: bool = True) -> str:
    """What the server log and `chforecast setup-link` print: the link, a QR code of it when the address is real."""
    link, real = setup_link(code, base)
    lines = ["", "This server isn't set up yet. To set it up, open this link in a browser (on your phone or computer):",
             "", f"    {link}", ""]
    if not real:
        lines += ["Replace YOUR-SERVER-ADDRESS with the address you reach this server on, e.g. 192.168.50.50 on your "
                  "home network (add :PORT if you changed HTTP_PORT from 80). Set PUBLIC_URL to get the whole link and "
                  "a QR code here.", ""]
    elif qr:
        import io

        import qrcode
        q = qrcode.QRCode(border=1)
        q.add_data(link)
        out = io.StringIO()
        q.print_ascii(out=out, invert=True)
        lines += ["Or scan this with your phone's camera:", "", out.getvalue()]
    lines += [f"Setup code: {code} (works once). From a device on the same home network as the server, the setup "
              "page works without it.", ""]
    return "\n".join(lines)


@functools.cache
def _zones() -> tuple:
    skip = ("Etc/", "SystemV/", "posix", "right")
    return tuple(sorted(z for z in available_timezones() if ("/" in z and not z.startswith(skip)) or z == "UTC"))


def zones() -> list[str]:
    """Time zones the tz setting accepts (IANA names with a region, plus UTC)."""
    return list(_zones())


# --------------------------------------------------------------------------- wrong-code lockout
@dataclass
class Lockout:
    """Wrong setup codes: PER_IP from one address, or GLOBAL from anywhere, within WINDOW seconds lock the code out
    for LOCK seconds (for that address, or for everyone). In memory: a restart clears it, and only the owner can
    restart the server. The home-network claim doesn't use the code and isn't locked."""
    PER_IP: int = 5
    GLOBAL: int = 10
    WINDOW: float = 15 * 60
    LOCK: float = 5 * 60
    clock: callable = time.monotonic
    _fails: dict = field(default_factory=dict)        # ip -> [times]
    _all: list = field(default_factory=list)
    _locked: dict = field(default_factory=dict)       # ip or "*" -> until
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def wait(self, ip: str) -> float:
        """Seconds until ip may try again (0: now)."""
        now = self.clock()
        with self._lock:
            return max(0.0, max(self._locked.get(ip, 0), self._locked.get("*", 0)) - now)

    def fail(self, ip: str) -> None:
        now = self.clock()
        with self._lock:
            mine = [t for t in self._fails.get(ip, []) if now - t < self.WINDOW] + [now]
            self._fails[ip] = mine
            self._all = [t for t in self._all if now - t < self.WINDOW] + [now]
            if len(mine) >= self.PER_IP:
                self._locked[ip] = now + self.LOCK
                self._fails[ip] = []
            if len(self._all) >= self.GLOBAL:
                self._locked["*"] = now + self.LOCK
                self._all = []
            if len(self._fails) > 10000:              # a flood of made-up addresses: forget the oldest
                for k in list(self._fails)[:5000]:
                    del self._fails[k]

    def left(self, ip: str) -> int:
        now = self.clock()
        with self._lock:
            return max(0, self.PER_IP - len([t for t in self._fails.get(ip, []) if now - t < self.WINDOW]))


# --------------------------------------------------------------------------- home network detection
# A home visitor's real address must be in these: private IPv4 and IPv6 unique local addresses. Not loopback (a
# program on the server, or Docker's port forwarding), not link-local, and not 100.64.0.0/10 (carrier-grade NAT and
# Tailscale: shared with strangers).
HOME_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")]
DEFAULT_TRUSTED = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.0/8,fc00::/7,::1"
# a request that carries any of these came through a proxy or tunnel
FWD_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip", "cf-connecting-ip", "true-client-ip", "x-client-ip",
               "fly-client-ip", "fastly-client-ip", "x-cluster-client-ip", "x-original-forwarded-for")
BRIDGE_IFACES = ("docker", "br-", "veth", "cni", "podman", "virbr", "lxc", "lxd", "flannel", "cali", "weave", "kube")


def ip(v) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not v:
        return None
    v = str(v).strip().strip('"')
    if v.startswith("[") and "]" in v:
        v = v[1:v.index("]")]
    elif v.count(":") == 1:               # 1.2.3.4:5678
        v = v.split(":", 1)[0]
    try:
        a = ipaddress.ip_address(v.split("%", 1)[0])
    except ValueError:
        return None
    return a.ipv4_mapped if a.version == 6 and a.ipv4_mapped else a


def is_home(a) -> bool:
    a = a if isinstance(a, (ipaddress.IPv4Address, ipaddress.IPv6Address)) else ip(a)
    return a is not None and any(a in n for n in HOME_NETS if n.version == a.version)


@dataclass
class NetInfo:
    """The server's own view of its network. hops: subnets whose addresses are other containers or the Docker host
    (a proxy, a tunnel, Docker's port forwarding), never a person's browser. gateways: addresses that may relay
    anyone, the internet included (Docker's userland proxy and IPv6-to-IPv4 forwarding, a router's NAT loopback)."""
    hops: list = field(default_factory=list)
    gateways: set = field(default_factory=set)

    def is_hop(self, a) -> bool:
        return a.is_loopback or any(a in n for n in self.hops if n.version == a.version)


def _hex4(h: str) -> ipaddress.IPv4Address:
    return ipaddress.IPv4Address(bytes.fromhex(h)[::-1])


def read_netinfo(proc: Path = Path("/proc/net"), in_container: bool | None = None) -> NetInfo:
    """From the kernel's routing tables. In a container with bridge networking every directly connected subnet is a
    Docker network: all hops. With host networking (or no container) only bridge-like interfaces are."""
    if in_container is None:
        in_container = Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()
    routes = []                    # (iface, network or None for default, gateway or None)
    try:
        for line in (proc / "route").read_text().splitlines()[1:]:
            f = line.split()
            if len(f) < 8:
                continue
            dest, gw, mask = _hex4(f[1]), _hex4(f[2]), _hex4(f[7])
            net = None if int(mask) == 0 else ipaddress.ip_network(f"{dest}/{mask}", strict=False)
            routes.append((f[0], net, gw if int(gw) else None))
    except (OSError, ValueError):
        pass
    try:
        for line in (proc / "ipv6_route").read_text().splitlines():
            f = line.split()
            if len(f) < 10:
                continue
            dest = ipaddress.IPv6Address(bytes.fromhex(f[0]))
            plen, gw = int(f[1], 16), ipaddress.IPv6Address(bytes.fromhex(f[4]))
            if dest.is_link_local or dest.is_multicast or (plen == 128 and not int(gw)):
                continue
            net = None if plen == 0 else ipaddress.ip_network(f"{dest}/{plen}", strict=False)
            if net is None and not int(gw):
                continue
            routes.append((f[9], net, gw if int(gw) else None))
    except (OSError, ValueError):
        pass
    host_mode = any(r[0].startswith("docker") for r in routes)
    info = NetInfo()
    for iface, net, gw in routes:
        if net is None:
            if gw is not None:
                info.gateways.add(gw)
            continue
        if gw is not None or net.is_loopback:
            continue
        bridge = iface.startswith(BRIDGE_IFACES)
        if bridge or (in_container and not host_mode):
            info.hops.append(net)
        if net.num_addresses > 2:          # Docker gives each network's gateway its first address
            info.gateways.add(net.network_address + 1)
    return info


_net_cache: dict = {"at": 0.0, "info": None}


def netinfo() -> NetInfo:
    now = time.monotonic()
    if _net_cache["info"] is None or now - _net_cache["at"] > 60:
        _net_cache.update(at=now, info=read_netinfo())
    return _net_cache["info"]


def lan_verdict(peer: str | None, client: str | None, headers, trusted, net: NetInfo) -> tuple[bool, str]:
    """Whether a request comes from a person on the server's home network. (ok, reason).

    peer: the address that connected to us. client: the address after X-Forwarded-For from a trusted peer (what
    uvicorn's ProxyHeadersMiddleware made of it). headers: lower-case name -> value. trusted: whether peer is in
    TRUSTED_PROXIES. Fails safe: anything we can't be sure of is not the home network.
    """
    p = ip(peer)
    if p is None:
        return False, "unknown"
    if p in net.gateways:
        # Docker's userland proxy (localhost and IPv6 connections to a published port) and a router's NAT loopback
        # connect from here on behalf of anyone, and they don't add X-Forwarded-For: a header that arrives from here
        # may have been written by the visitor. Host-level proxies come from here too, so they use the setup link.
        return False, "gateway"
    fwd = {h: headers.get(h) for h in FWD_HEADERS if headers.get(h)}
    if fwd:
        if not trusted:
            return False, "untrusted-proxy"
        if "x-forwarded-for" not in fwd:
            return False, "proxy-no-xff"         # a proxy we can't read (only Forwarded:, X-Real-IP...)
        c = ip(client)
        if c is None or not is_home(c):
            return False, "internet"
        for h, v in fwd.items():                 # every client address any proxy reported must be home too
            if h in ("x-forwarded-for", "x-original-forwarded-for"):
                vals = v.split(",")
            elif h == "forwarded":
                vals = [kv.split("=", 1)[1] for part in v.split(",") for kv in part.split(";")
                        if kv.strip().lower().startswith("for=")]
            else:
                vals = [v]
            for x in vals:
                a = ip(x)
                if a is not None and not (is_home(a) or a.is_loopback):
                    return False, "internet"
        return True, "proxied"
    if p.is_loopback:
        return False, "local"                    # a program on the server itself, or a tunnel on it
    if net.is_hop(p):
        return False, "hop-no-xff"               # another container (a tunnel?) that didn't say who's behind it
    if not is_home(p):
        return False, "cgnat" if p in ipaddress.ip_network("100.64.0.0/10") else "internet"
    return True, "direct"


# --------------------------------------------------------------------------- claiming
class FirstRun:
    """The claim state of one running server. claimed() is cached once true."""

    def __init__(self, s, allow_lan: bool = True, net=None):
        self.s = s
        self.allow_lan = allow_lan
        self.lockout = Lockout()
        self.net = net                  # a NetInfo for tests; None: read the routing tables
        self._claimed = False
        self._lock = threading.Lock()
        self._claim_lock = threading.Lock()
        self.on_claim: list = []        # callbacks after a claim (the server starts its poller and worker)

    def claimed(self) -> bool:
        if not self._claimed and is_claimed(self.s):
            self._became_claimed()       # by another way: `chforecast pair --rotate`, a restore, API_TOKEN
        return self._claimed

    def _became_claimed(self) -> None:
        with self._lock:
            if self._claimed:
                return
            self._claimed = True
        drop_code(self.s.data_dir)
        for fn in self.on_claim:
            try:
                fn()
            except Exception:
                log.exception("setup: starting after the claim failed")

    def netinfo(self) -> NetInfo:
        return self.net if self.net is not None else netinfo()

    def lan(self, peer, client, headers, trusted) -> tuple[bool, str]:
        if not self.allow_lan:
            return False, "disabled"
        return lan_verdict(peer, client, headers, trusted, self.netinfo())

    def claim(self, how: str) -> str | None:
        """Make the admin token and mark the server claimed. Returns the token, or None if it was claimed already."""
        with self._claim_lock:
            if self.claimed():
                return None
            con = db.init(self.s.db_path)
            try:
                with con:
                    db.set_meta(con, CLAIM_META, json.dumps({"how": how, "at": db.now_local(self.s.zone)}))
            finally:
                con.close()
            token = pairing.rotate_token(self.s)
            log.info("setup: this server now has an owner (claimed with %s)", how)
            self._became_claimed()
        return token


def trusts(trusted_proxies: str, peer: str | None) -> bool:
    """Whether peer is in TRUSTED_PROXIES, read the way uvicorn reads it (IPs, subnets, or *)."""
    items = [x.strip() for x in (trusted_proxies or "").split(",") if x.strip()]
    if "*" in items:
        return True
    a = ip(peer)
    if a is None:
        return peer in items
    for x in items:
        try:
            if a in ipaddress.ip_network(x, strict=False):
                return True
        except ValueError:
            continue
    return False
