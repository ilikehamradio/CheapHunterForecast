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
# shown (never enforced) when a key gets the activity scope: the web app's share card and chforecast share create
ACTIVITY_NOTICE = ("Some states restrict sharing recent game sightings or trail-camera data during hunting season. "
                   "You're responsible for following your state's laws.")

TOUCH_EVERY = timedelta(minutes=10)   # last_used_at is updated at most this often per key

# The central allowlist (api.share_gate runs it before every route): the only routes a request carrying a share key
# may reach, and the scope each needs (None: any valid key). Every other route refuses a share key with 403,
# whatever the route's own guard says, so a route added later without one is still closed (deny by default).
# The per-route guards in api.py stay as a second layer. Add a route here only if it is read-only, serves no
# photo, and filters what it returns by Principal.allowed.
SHARE_ROUTES = {
    ("GET", "/api/v1/whoami"): None,           # which key this is: label, scopes, limits (the guest view's tabs)
    ("GET", "/api/v1/properties"): None,       # only what the key can see, no locations or notes
    ("GET", "/api/v1/forecast"): "forecast",
    ("GET", "/api/v1/visits"): "activity",     # text and counts only
    ("GET", "/api/v1/sightings"): "activity",
}
# Routes that read no data and need no token: a share key passes through them like an anonymous request.
PUBLIC_ROUTES = {("GET", "/api/v1/health"), ("GET", "/"), ("GET", "/static/{name}"), ("GET", "/favicon.ico"),
                 ("GET", "/setup"), ("POST", "/web/api/login"), ("POST", "/web/api/logout"),
                 ("GET", "/web/api/setup/status")}


@dataclass(frozen=True)
class Principal:
    role: str                              # "admin" | "share"
    key_id: int | None = None
    label: str = ""
    scopes: frozenset[str] = frozenset()
    properties: tuple[int, ...] | None = None  # every camera on these properties, including ones added later
    cameras: tuple[str, ...] | None = None     # plus these cameras; both None: every camera

    @property
    def limited(self) -> bool:
        return not self.admin and (self.properties is not None or self.cameras is not None)

    def allowed(self, con) -> set[str] | None:
        """The camera ids this key may see; None: all of them."""
        if not self.limited:
            return None
        props = set(self.properties or ())
        return {r[0] for r in con.execute("SELECT camera, property_id FROM cameras")
                if r[1] in props or r[0] in (self.cameras or ())}

    @property
    def admin(self) -> bool:
        return self.role == "admin"

    def can(self, scope: str) -> bool:
        return self.admin or scope in self.scopes

    def describe(self) -> dict:
        if self.admin:
            return {"role": "admin"}
        return {"role": "share", "key_id": self.key_id, "label": self.label, "scopes": sorted(self.scopes),
                "properties": None if self.properties is None else list(self.properties),
                "cameras": None if self.cameras is None else list(self.cameras)}


ADMIN = Principal("admin")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _json(v):
    return None if v is None else json.loads(v)


def _row(r) -> dict:
    return {"key_id": r["key_id"], "label": r["label"], "hint": r["hint"], "scopes": json.loads(r["scopes"]),
            "properties": _json(r["properties"]), "cameras": _json(r["cameras"]),
            "created_at": r["created_at"], "last_used_at": r["last_used_at"], "revoked_at": r["revoked_at"]}


def check_scopes(scopes) -> list[str]:
    bad = set(scopes) - SCOPES.keys()
    if bad:
        raise ValueError(f"unknown scope(s) {sorted(bad)}; have {sorted(SCOPES)}")
    if not scopes:
        raise ValueError("give the key at least one scope")
    return sorted(set(scopes))


def check_limits(con, properties, cameras) -> tuple[list[int] | None, list[str] | None]:
    """None for both: every camera. Otherwise at least one property or camera, all of them existing."""
    if properties is None and cameras is None:
        return None, None
    props = sorted(set(properties or ()))
    cams = sorted({c for c in cameras or () if c})
    if not props and not cams:
        raise ValueError("pick at least one property or camera, or leave both empty for every camera")
    known = {r[0] for r in con.execute("SELECT property_id FROM properties")}
    if set(props) - known:
        raise ValueError(f"no property {sorted(set(props) - known)}")
    known = {r[0] for r in con.execute("SELECT camera FROM cameras")}
    if set(cams) - known:
        raise ValueError(f"no camera {sorted(set(cams) - known)}")
    return (props or None), (cams or None)


def _dump(v):
    return None if v is None else json.dumps(v)


def create(con, label: str, scopes, now: str, properties=None, cameras=None) -> tuple[dict, str]:
    """Returns (the key's row, the key itself). The key is not stored and can't be shown again."""
    scopes = check_scopes(scopes)
    properties, cameras = check_limits(con, properties, cameras)
    token = PREFIX + secrets.token_urlsafe(32)
    kid = con.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, properties, cameras, created_at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (label.strip(), _hash(token), token[-4:], json.dumps(scopes), _dump(properties),
                       _dump(cameras), now)).lastrowid
    return get(con, kid), token


def get(con, key_id: int) -> dict | None:
    r = con.execute("SELECT * FROM share_keys WHERE key_id = ?", (key_id,)).fetchone()
    return None if r is None else _row(r)


def list_keys(con) -> list[dict]:
    return [_row(r) for r in con.execute("SELECT * FROM share_keys ORDER BY key_id")]


_ALL = object()


def update(con, key_id: int, label: str | None = None, scopes=None, properties=_ALL, cameras=_ALL) -> dict | None:
    """Change a key's label, scopes or limits; it keeps the same key. properties and cameras both None: every
    camera. Leave one out to keep it."""
    cur = get(con, key_id)
    if cur is None:
        return None
    if label is not None:
        con.execute("UPDATE share_keys SET label = ? WHERE key_id = ?", (label.strip(), key_id))
    if scopes is not None:
        con.execute("UPDATE share_keys SET scopes = ? WHERE key_id = ?", (json.dumps(check_scopes(scopes)), key_id))
    if properties is not _ALL or cameras is not _ALL:
        props, cams = check_limits(con, cur["properties"] if properties is _ALL else properties,
                                   cur["cameras"] if cameras is _ALL else cameras)
        con.execute("UPDATE share_keys SET properties = ?, cameras = ? WHERE key_id = ?",
                    (_dump(props), _dump(cams), key_id))
    return get(con, key_id)


def revoke(con, key_id: int, now: str) -> dict | None:
    """Cut a key off at once, keeping its row (greyed in the web app) so it can be restored or deleted."""
    con.execute("UPDATE share_keys SET revoked_at = ? WHERE key_id = ? AND revoked_at IS NULL", (now, key_id))
    return get(con, key_id)


def restore(con, key_id: int) -> dict | None:
    """Let a revoked key work again: the same key the person already has."""
    con.execute("UPDATE share_keys SET revoked_at = NULL WHERE key_id = ?", (key_id,))
    return get(con, key_id)


def delete(con, key_id: int) -> bool:
    """Remove a key for good (it stops working too)."""
    return con.execute("DELETE FROM share_keys WHERE key_id = ?", (key_id,)).rowcount > 0


class Revoked(ValueError):
    pass


def rotate(con, key_id: int) -> tuple[dict, str] | None:
    """A new key for the same person, label and access; the old key stops working at once. Like create, the new
    key is returned once and only its hash is stored. None: no such key. A revoked key must be restored first."""
    cur = get(con, key_id)
    if cur is None:
        return None
    if cur["revoked_at"]:
        raise Revoked("this key is revoked: restore it first")
    token = PREFIX + secrets.token_urlsafe(32)
    con.execute("UPDATE share_keys SET token_hash = ?, hint = ?, last_used_at = NULL WHERE key_id = ?",
                (_hash(token), token[-4:], key_id))
    return get(con, key_id), token


def lookup(con, token: str) -> Principal | None:
    if not token.startswith(PREFIX):
        return None
    r = con.execute("SELECT * FROM share_keys WHERE token_hash = ? AND revoked_at IS NULL", (_hash(token),)).fetchone()
    if r is None:
        return None
    props, cams = _json(r["properties"]), _json(r["cameras"])
    return Principal("share", r["key_id"], r["label"], frozenset(json.loads(r["scopes"])),
                     None if props is None else tuple(props), None if cams is None else tuple(cams))


def needs_touch(last_used_at: str | None, now: str) -> bool:
    return last_used_at is None or datetime.fromisoformat(now) - datetime.fromisoformat(last_used_at) >= TOUCH_EVERY
