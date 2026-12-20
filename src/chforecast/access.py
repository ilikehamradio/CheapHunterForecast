"""Who is calling: the admin token, or a share key the admin made.

The admin token (pairing.get_token) can do everything. A share key can only *read* the data its scopes name. It
never reaches settings, pairing, share-key management, the browser web app or any route that changes something.
That boundary is in code (api.py marks every route), not in a per-key setting, so no key can be granted it.

Share keys are stored only as a SHA-256 hash: the key itself is shown once, when it's made. They start with
"chs_" so they can't collide with the admin token.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

PREFIX = "chs_"

# What a share key can be given. Admin-only things (settings, pairing, key management, any write) are not here
# and can't be added per key.
SCOPES = {
    "forecast": "Forecast: hourly odds and best sit windows",
    "activity": "Activity: visit and sighting history (no photos)",
}

TOUCH_EVERY = timedelta(minutes=10)   # last_used_at is updated at most this often per key


@dataclass(frozen=True)
class Principal:
    role: str                              # "admin" | "share"
    key_id: int | None = None
    label: str = ""
    scopes: frozenset[str] = frozenset()
    cameras: tuple[str, ...] | None = None  # None: every camera

    @property
    def admin(self) -> bool:
        return self.role == "admin"

    def can(self, scope: str) -> bool:
        return self.admin or scope in self.scopes

    def describe(self) -> dict:
        if self.admin:
            return {"role": "admin"}
        return {"role": "share", "key_id": self.key_id, "label": self.label, "scopes": sorted(self.scopes),
                "cameras": None if self.cameras is None else list(self.cameras)}


ADMIN = Principal("admin")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _row(r) -> dict:
    return {"key_id": r["key_id"], "label": r["label"], "hint": r["hint"], "scopes": json.loads(r["scopes"]),
            "cameras": None if r["cameras"] is None else json.loads(r["cameras"]),
            "created_at": r["created_at"], "last_used_at": r["last_used_at"]}


def check_scopes(scopes) -> list[str]:
    bad = set(scopes) - SCOPES.keys()
    if bad:
        raise ValueError(f"unknown scope(s) {sorted(bad)}; have {sorted(SCOPES)}")
    if not scopes:
        raise ValueError("give the key at least one scope")
    return sorted(set(scopes))


def check_cameras(cameras) -> list[str] | None:
    if cameras is None:
        return None
    cams = sorted({c for c in cameras if c})
    if not cams:
        raise ValueError("pick at least one camera, or leave cameras empty for all of them")
    return cams


def create(con, label: str, scopes, cameras, now: str) -> tuple[dict, str]:
    """Returns (the key's row, the key itself). The key is not stored and can't be shown again."""
    scopes, cameras = check_scopes(scopes), check_cameras(cameras)
    token = PREFIX + secrets.token_urlsafe(32)
    kid = con.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, cameras, created_at) "
                      "VALUES (?, ?, ?, ?, ?, ?)",
                      (label.strip(), _hash(token), token[-4:], json.dumps(scopes),
                       None if cameras is None else json.dumps(cameras), now)).lastrowid
    return get(con, kid), token


def get(con, key_id: int) -> dict | None:
    r = con.execute("SELECT * FROM share_keys WHERE key_id = ?", (key_id,)).fetchone()
    return None if r is None else _row(r)


def list_keys(con) -> list[dict]:
    return [_row(r) for r in con.execute("SELECT * FROM share_keys ORDER BY key_id")]


_ALL = object()


def update(con, key_id: int, label: str | None = None, scopes=None, cameras=_ALL) -> dict | None:
    """Change a key's label, scopes or cameras; it keeps the same key. cameras=None means every camera."""
    if get(con, key_id) is None:
        return None
    if label is not None:
        con.execute("UPDATE share_keys SET label = ? WHERE key_id = ?", (label.strip(), key_id))
    if scopes is not None:
        con.execute("UPDATE share_keys SET scopes = ? WHERE key_id = ?", (json.dumps(check_scopes(scopes)), key_id))
    if cameras is not _ALL:
        cams = check_cameras(cameras)
        con.execute("UPDATE share_keys SET cameras = ? WHERE key_id = ?",
                    (None if cams is None else json.dumps(cams), key_id))
    return get(con, key_id)


def revoke(con, key_id: int) -> bool:
    return con.execute("DELETE FROM share_keys WHERE key_id = ?", (key_id,)).rowcount > 0


def lookup(con, token: str) -> Principal | None:
    if not token.startswith(PREFIX):
        return None
    r = con.execute("SELECT * FROM share_keys WHERE token_hash = ?", (_hash(token),)).fetchone()
    if r is None:
        return None
    cams = None if r["cameras"] is None else tuple(json.loads(r["cameras"]))
    return Principal("share", r["key_id"], r["label"], frozenset(json.loads(r["scopes"])), cams)


def needs_touch(last_used_at: str | None, now: str) -> bool:
    return last_used_at is None or datetime.fromisoformat(now) - datetime.fromisoformat(last_used_at) >= TOUCH_EVERY
