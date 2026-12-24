"""Who is calling: the admin token, or a share key the admin made.

The admin token (pairing.get_token) can do everything. A share key can only *read* the data its scopes name. It
never reaches settings, pairing, share-key management, the web app's admin routes or any route that changes something.
That boundary is in code (api.py marks every route), not in a per-key setting, so no key can be granted it.

Photos are off for every key unless the owner turns on the "photos" scope for that one key and accepts
PHOTOS_DISCLAIMER (versioned, like sharelink.DISCLAIMER): the server refuses to turn it on without that, records
when and which version, and a key whose acceptance is missing or older than PHOTOS_DISCLAIMER_VERSION reads as a
key without photos (lookup). A photos key may fetch only photos from cameras it can see, without people or
vehicles in them, re-encoded with no hidden details (EXIF, GPS): web.py, docs/legal-review-shared-photos.md.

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
    "forecast": "Best times to hunt: the forecast and best sits",
    "activity": "Which days animals came: the season log, visits and sightings (no photos)",
    "photos": "Trail-camera photos: the photos of the visits it can see (off unless you turn it on and accept the warning)",
}
NEEDS = {"photos": "activity"}      # a scope that only makes sense with another one: the photos are of its visits
# shown (never enforced) when a key gets the activity scope: the web app's share card and chforecast share create
ACTIVITY_NOTICE = ("Some states restrict sharing recent game sightings or trail-camera data during hunting season. "
                   "You're responsible for following your state's laws.")

# The warning the owner must accept before a key gets photos (web app: Settings, share keys; the CLI's
# --scope photos --accept-photo-warning). Bump the version when a point changes in substance: keys accepted under an
# older one lose photos until it's accepted again.
PHOTOS_DISCLAIMER_VERSION = 1
PHOTOS_DISCLAIMER = {
    "version": PHOTOS_DISCLAIMER_VERSION,
    "title": "Read this first: sharing trail-camera photos",
    "points": [
        "This key will let the person who has it see your trail-camera photos of the visits it can see: small "
        "pictures in recent activity, and the full photo when they tap one.",
        "Some states restrict or ban using, sharing or sending trail-camera photos, or live information about "
        "where game is, to help hunt, at least during some seasons. Others limit trail cameras on some land. "
        "Laws change and differ by state, season and land type.",
        "You alone decide to share these photos, and you're solely responsible for who sees them and for "
        "following your state's laws and regulations. Check them before you turn this on, and again each season.",
        "Photos are for personal viewing. The person you share with is responsible for following their state's "
        "laws too. The shared view tells them so.",
        "The server removes the photos' hidden details (GPS position, camera make, time stamps saved in the file) "
        "before sending them. Anything printed on the photo itself (date, temperature, camera name, and on some "
        "cameras the GPS position) stays visible. Look at a few of your photos first.",
        "Photos where the server spotted a person or a vehicle are never sent to a share key. The detector can "
        "miss things, so don't rely on it alone.",
        "Photos aren't pushed to anyone: the shared view loads what's there when it's opened. Anyone who has the "
        "key can still look at any time, save what they see, and pass the key on. Revoke the key to stop it.",
        "CheapHunter Forecast is provided as is, without warranty, under the GPL-3.0-or-later license. Its authors "
        "aren't liable for how you share your photos. This is not legal advice.",
    ],
    "accept": "I've read this. I'm responsible for who sees these photos and for following my state's laws.",
}
# shown to the guest on the shared view whenever the key includes photos (guest.js, word for word)
PHOTOS_NOTICE = ("Photos are shared with you for personal viewing only. Some states restrict using or sharing "
                 "trail-camera photos for hunting: you're responsible for following your state's laws. Don't "
                 "pass the photos or this key on.")

TOUCH_EVERY = timedelta(minutes=10)   # last_used_at is updated at most this often per key

# The central allowlist (api.share_gate runs it before every route): the only routes a request carrying a share key
# may reach, and the scope each needs (None: any valid key). Every other route refuses a share key with 403,
# whatever the route's own guard says, so a route added later without one is still closed (deny by default).
# The per-route guards in api.py stay as a second layer. Add a route here only if it is read-only and filters what
# it returns by Principal.allowed. The two photo routes are the only ones that serve a photo: they need the opt-in
# photos scope, and web.py checks the photo's camera against the key (403 for any other photo id).
SHARE_ROUTES = {
    ("GET", "/api/v1/whoami"): None,           # which key this is: label, scopes, limits (the guest view's tabs)
    ("GET", "/api/v1/properties"): None,       # only what the key can see, no locations or notes
    ("GET", "/api/v1/forecast"): "forecast",
    ("GET", "/api/v1/visits"): "activity",     # text and counts only
    ("GET", "/api/v1/sightings"): "activity",
    # the web app's shared view: the owner's page, read-only. Any key: web.share_season gives only the key's
    # cameras, the history only with activity, a photo id only with photos; never notes, locations or people
    ("GET", "/web/api/season"): None,
    ("GET", "/web/api/photos/{pid}/thumb"): "photos",   # only photos of cameras the key can see; no EXIF or GPS
    ("GET", "/web/api/photos/{pid}"): "photos",
}
PHOTO_ROUTES = {k for k, v in SHARE_ROUTES.items() if v == "photos"}
# Routes that read no data and need no token: a share key passes through them like an anonymous request.
PUBLIC_ROUTES = {("GET", "/api/v1/health"), ("GET", "/"), ("GET", "/static/{name}"), ("GET", "/favicon.ico"),
                 ("GET", "/howto"), ("GET", "/static/howto/{name}"),   # the How-to help pages (no data)
                 ("GET", "/setup"), ("POST", "/web/api/login"), ("POST", "/web/api/logout"),
                 ("GET", "/web/api/setup/status"),
                 ("POST", "/app-signin")}   # the app's one-time code in the body (appsignin.py); no token


@dataclass(frozen=True)
class Principal:
    role: str                              # "admin" | "share"
    key_id: int | None = None
    label: str = ""
    scopes: frozenset[str] = frozenset()
    properties: tuple[int, ...] | None = None  # every camera on these properties, including ones added later
    cameras: tuple[str, ...] | None = None     # plus these cameras; both None: every camera
    app: bool = False                          # the admin signed in through the CheapHunter app (appsignin.py)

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
ADMIN_APP = Principal("admin", app=True)    # never shown the admin token, can't change it (web.py)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _json(v):
    return None if v is None else json.loads(v)


def _ack_ok(version, at) -> bool:
    return version == PHOTOS_DISCLAIMER_VERSION and bool(at)


def _scopes(r) -> list[str]:
    """The key's scopes as they work now: photos only while its warning is accepted, in the current version."""
    sc = json.loads(r["scopes"])
    if "photos" in sc and not _ack_ok(r["photos_ack_version"], r["photos_ack_at"]):
        sc = [x for x in sc if x != "photos"]
    return sc


def _row(r) -> dict:
    return {"key_id": r["key_id"], "label": r["label"], "hint": r["hint"], "scopes": _scopes(r),
            "properties": _json(r["properties"]), "cameras": _json(r["cameras"]),
            "photos_accepted_at": r["photos_ack_at"] if "photos" in _scopes(r) else None,
            "created_at": r["created_at"], "last_used_at": r["last_used_at"], "revoked_at": r["revoked_at"]}


class NeedsAcceptance(ValueError):
    """Photos asked for without accepting PHOTOS_DISCLAIMER (this version)."""


def check_scopes(scopes) -> list[str]:
    bad = set(scopes) - SCOPES.keys()
    if bad:
        raise ValueError(f"unknown scope{'s' if len(bad) > 1 else ''} {', '.join(sorted(bad))}: pick from {', '.join(sorted(SCOPES))}")
    if not scopes:
        raise ValueError("give the key at least one scope")
    for s, need in NEEDS.items():
        if s in scopes and need not in scopes:
            raise ValueError(f"{s!r} needs {need!r} too: the photos are of the visits a key can see")
    return sorted(set(scopes))


def accepted(ack) -> bool:
    """ack: what the request sent, {"accept": true, "version": PHOTOS_DISCLAIMER_VERSION}."""
    return isinstance(ack, dict) and ack.get("accept") is True and ack.get("version") == PHOTOS_DISCLAIMER_VERSION


NOT_ACCEPTED = ("photos are turned on only after you accept the warning about sharing trail-camera photos "
                f"(version {PHOTOS_DISCLAIMER_VERSION})")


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


def create(con, label: str, scopes, now: str, properties=None, cameras=None,
           photos_ack=None) -> tuple[dict, str]:
    """Returns (the key's row, the key itself). The key is not stored and can't be shown again. With the photos
    scope, photos_ack must accept PHOTOS_DISCLAIMER (accepted()), or NeedsAcceptance."""
    scopes = check_scopes(scopes)
    properties, cameras = check_limits(con, properties, cameras)
    ack = (PHOTOS_DISCLAIMER_VERSION, now) if "photos" in scopes else (None, None)
    if "photos" in scopes and not accepted(photos_ack):
        raise NeedsAcceptance(NOT_ACCEPTED)
    token = PREFIX + secrets.token_urlsafe(32)
    kid = con.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, properties, cameras, created_at, "
                      "photos_ack_version, photos_ack_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (label.strip(), _hash(token), token[-4:], json.dumps(scopes), _dump(properties),
                       _dump(cameras), now, *ack)).lastrowid
    return get(con, kid), token


def get(con, key_id: int) -> dict | None:
    r = con.execute("SELECT * FROM share_keys WHERE key_id = ?", (key_id,)).fetchone()
    return None if r is None else _row(r)


def list_keys(con) -> list[dict]:
    return [_row(r) for r in con.execute("SELECT * FROM share_keys ORDER BY key_id")]


_ALL = object()


def update(con, key_id: int, label: str | None = None, scopes=None, properties=_ALL, cameras=_ALL,
           photos_ack=None, now: str | None = None) -> dict | None:
    """Change a key's label, scopes or limits; it keeps the same key. properties and cameras both None: every
    camera. Leave one out to keep it. Turning photos on (a key that doesn't have them working now) needs
    photos_ack, like create; turning them off forgets the acceptance, so turning them on again asks again."""
    cur = get(con, key_id)
    if cur is None:
        return None
    if scopes is not None:
        scopes = check_scopes(scopes)
        if "photos" in scopes and "photos" not in cur["scopes"] and not accepted(photos_ack):
            raise NeedsAcceptance(NOT_ACCEPTED)
    if label is not None:
        con.execute("UPDATE share_keys SET label = ? WHERE key_id = ?", (label.strip(), key_id))
    if scopes is not None:
        con.execute("UPDATE share_keys SET scopes = ? WHERE key_id = ?", (json.dumps(scopes), key_id))
        if "photos" not in scopes:
            con.execute("UPDATE share_keys SET photos_ack_version = NULL, photos_ack_at = NULL WHERE key_id = ?",
                        (key_id,))
        elif "photos" not in cur["scopes"]:
            con.execute("UPDATE share_keys SET photos_ack_version = ?, photos_ack_at = ? WHERE key_id = ?",
                        (PHOTOS_DISCLAIMER_VERSION, now or datetime.now().isoformat(timespec="seconds"), key_id))
    if properties is not _ALL or cameras is not _ALL:
        props, cams = check_limits(con, cur["properties"] if properties is _ALL else properties,
                                   cur["cameras"] if cameras is _ALL else cameras)
        con.execute("UPDATE share_keys SET properties = ?, cameras = ? WHERE key_id = ?",
                    (_dump(props), _dump(cams), key_id))
    return get(con, key_id)


def revoke(con, key_id: int, now: str) -> dict | None:
    """Cut a key off at once, keeping its row (grayed in the web app) so it can be restored or deleted."""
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
    return Principal("share", r["key_id"], r["label"], frozenset(_scopes(r)),
                     None if props is None else tuple(props), None if cams is None else tuple(cams))


def needs_touch(last_used_at: str | None, now: str) -> bool:
    return last_used_at is None or datetime.fromisoformat(now) - datetime.fromisoformat(last_used_at) >= TOUCH_EVERY
