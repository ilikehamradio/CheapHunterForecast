"""The admin API token and the pairing QR code that CheapHunter scans. Share keys live in access.py."""
from __future__ import annotations

import io
import ipaddress
import json
import os
import secrets
import socket
from pathlib import Path
from urllib.parse import urlsplit


def token_path(data_dir: Path) -> Path:
    return data_dir / "api_token"


def get_token(s) -> str:
    if s.api_token:
        return s.api_token
    p = token_path(s.data_dir)
    if p.exists():
        return p.read_text().strip()
    return rotate_token(s)


def rotate_token(s) -> str:
    p = token_path(s.data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tok = secrets.token_urlsafe(32)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(tok + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)
    return tok


NOT_SET = "PUBLIC_URL is not set: set it to the https:// address CheapHunter will use; see docs/reverse-proxy.md"
INVALID = ("PUBLIC_URL must be a web address starting with https:// (or http://), e.g. https://forecast.example.com; "
           "see docs/reverse-proxy.md")
# plain http is still paired, with a warning. The app tries https first and asks before using http.
WARN_LAN = ("PUBLIC_URL is plain http:// on your home network: the token travels unencrypted on the LAN, and "
            "CheapHunter will ask before using it. Prefer https://; see docs/reverse-proxy.md")
WARN_PUBLIC = ("PUBLIC_URL is plain http:// to an address that isn't a private or local IP: the token would travel "
               "unencrypted across the internet, where anyone along the way could read it and control this server. "
               "Use https://; see docs/reverse-proxy.md")
# a private or local IP literal (or localhost): the milder warning
LOCAL_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8",
                                                "169.254.0.0/16", "::1/128", "fe80::/10", "fc00::/7")]


class PairingError(ValueError):
    pass


def local_host(host: str | None) -> bool:
    """A private or local IP literal, or localhost. Names (even .local) and other addresses, including
    Tailscale's 100.64.0.0/10, are not."""
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])   # an IPv6 zone (fe80::1%eth0) is fine
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in n for n in LOCAL_NETS if n.version == ip.version)


def _split(url: str):
    """(scheme, host) of a usable address, or None."""
    try:
        u = urlsplit(url.strip())
        u.port                                              # raises on a malformed port
    except ValueError:
        return None
    scheme = u.scheme.lower()
    if scheme not in ("http", "https") or not u.hostname or u.username is not None or u.password is not None:
        return None
    return scheme, u.hostname


def url_problem(url: str | None) -> str | None:
    """Why no pairing can be made from this PUBLIC_URL (unset or not a web address), or None."""
    if not url:
        return NOT_SET
    return None if _split(url) else INVALID


# localhost and 127.0.0.1 only reach the server from the server itself: a phone can't use them (Docker Desktop's
# guide opens the setup page on http://localhost:8080, and the wizard fills in the address the page is open on)
WARN_LOOPBACK = ("PUBLIC_URL is this server's own name ({host}): it only works on the computer running the server, so "
                 "CheapHunter on your phone can't reach it. Use the address other devices on your network reach it on")


def loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() in ("localhost", "localhost.localdomain") or host.lower().endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


HOME_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def lan_addresses() -> list[str]:
    """This computer's home-network (private) IPv4 addresses, best first, found without sending anything: the
    host name's addresses, and the one a UDP socket would use toward a documentation-only address (connecting a
    UDP socket sends no packet). In a Docker container these are the container's own, which a phone can't reach,
    so they're left out there."""
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.connect(("192.0.2.1", 9))                     # TEST-NET-1 (RFC 5737): never routed, nothing is sent
            found.append(u.getsockname()[0])
    except OSError:
        pass
    try:
        found += [a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    docker = Path("/.dockerenv").exists()
    out = []
    for a in found:
        try:
            ip = ipaddress.ip_address(a)
        except ValueError:
            continue
        if not any(ip in n for n in HOME_NETS) or a in out:
            continue
        if docker:                                          # the container's bridge address: no use to a phone
            continue
        out.append(a)
    return out


def loopback_warning(url: str, host: str) -> str:
    try:
        port = urlsplit(url).port
    except ValueError:
        port = None
    scheme = urlsplit(url).scheme.lower() or "http"
    tail = "" if port in (None, 80 if scheme == "http" else 443) else f":{port}"
    lan = [f"http://{a}{tail}" for a in lan_addresses()]
    return (WARN_LOOPBACK.format(host=host) + (", like " + " or ".join(lan[:2]) if lan else
            f", like http://192.168.50.50{tail} (your router's list of devices shows this computer's address)") + ".")


def url_warning(url: str | None) -> str | None:
    """A warning for a usable PUBLIC_URL that a phone can't reach (localhost), or that isn't https (stronger off the
    home network), or None."""
    parts = _split(url) if url else None
    if parts is None:
        return None
    if loopback_host(parts[1]):
        return loopback_warning(url, parts[1])
    if parts[0] == "https":
        return None
    return WARN_LAN if local_host(parts[1]) else WARN_PUBLIC


def payload(s, token: str | None = None, role: str = "admin") -> dict:
    """What the pairing QR code holds. Raises PairingError unless PUBLIC_URL is usable (url_problem). role tells the app which screens to show; the server enforces it anyway
    (GET /api/v1/whoami says the same thing for a key typed in by hand)."""
    problem = url_problem(s.public_url)
    if problem:
        raise PairingError(problem)
    d = {"v": 1, "kind": "cheaphunter-forecast", "url": s.public_url, "token": token or get_token(s), "role": role}
    if s.cert_fingerprint:
        d["fp"] = s.cert_fingerprint
    return d


def qr_text(s, token: str | None = None, role: str = "admin") -> str:
    import qrcode
    q = qrcode.QRCode(border=1)
    q.add_data(json.dumps(payload(s, token, role), separators=(",", ":")))
    out = io.StringIO()
    q.print_ascii(out=out, invert=True)
    return out.getvalue()
