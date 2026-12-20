"""The admin API token and the pairing QR code that CheapHunter scans. Share keys live in access.py."""
from __future__ import annotations

import io
import json
import os
import secrets
from pathlib import Path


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


def payload(s, token: str | None = None, role: str = "admin") -> dict:
    """What the pairing QR code holds. role tells the app which screens to show; the server enforces it anyway
    (GET /api/v1/whoami says the same thing for a key typed in by hand)."""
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
