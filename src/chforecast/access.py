"""Who is calling: the admin token, or a share key the admin made.

The admin token (pairing.get_token) can do everything. A share key can only *read* the data its scopes name. It
never reaches settings, pairing, share-key management, the web app's admin routes or any route that changes something.
That boundary is in code (api.py marks every route), not in a per-key setting, so no key can be granted it.

Photos are off for every key unless the owner turns on the "photos" scope for that key, and the owner has accepted
PHOTOS_DISCLAIMER once for this server (versioned, like sharelink.DISCLAIMER; stored in meta, photos_ack()). The
server refuses photos before that, records when and which version, and if the note's version moves past what was
accepted (PHOTOS_ACCEPT_COVERS) every key reads as a key without photos until it's accepted again. A photos key may
fetch only photos from cameras it can see, without people or vehicles in them, re-encoded with no hidden details
(EXIF, GPS): web.py, docs/legal-review-shared-photos.md.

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
    "photos": "Trail-camera photos: the photos of the visits it can see (off unless you turn it on; the first time, after the photos note)",
}
NEEDS = {"photos": "activity"}      # a scope that only makes sense with another one: the photos are of its visits
# shown (never enforced) when a key gets the activity scope: the web app's share card and chforecast share create
ACTIVITY_NOTICE = ("Some states restrict sharing recent game sightings or trail-camera data during hunting season. "
                   "You're responsible for following your state's laws.")

# The note the owner accepts once for this server before any key gets photos (web app: Settings, share keys, under
# Trail-camera photos; the app's Share with a buddy page; the CLI's --accept-photo-warning). It also covers the season
# log's state-law note (ACTIVITY_NOTICE), so turning photos on asks once, not twice. Bump the version when it changes
# in substance and set PHOTOS_ACCEPT_COVERS to the versions whose acceptance still counts: if the server's
# acceptance isn't one of them, every key loses photos until the new note is accepted (photos_ack()).
PHOTOS_DISCLAIMER_VERSION = 2
PHOTOS_ACCEPT_COVERS = (1, 2)   # 1: the per-key 8-point warning (says at least as much), accepted on older servers
PHOTOS_DISCLAIMER = {
    "version": PHOTOS_DISCLAIMER_VERSION,
    "title": "Sharing trail-camera photos",
    "text": "Some states limit sharing trail-camera photos and recent game sightings for hunting. Who you share "
            "with, and following your state's rules, is up to you: check your state's regulations.",
    "accept": "I understand: sharing is my choice and my responsibility.",
    "once": "You accept this once for this server. After that, photos are a checkbox on each key. New keys start "
            "with photos off.",
    # "More about this" (folded): the details. Older clients show these as the whole warning.
    "points": [
        "A key with photos lets whoever has it see the photos of the visits it can see: small pictures in the "
        "season log, and the full photo when they tap one.",
        "Laws differ by state, season and land type, and they change. Some states ban using or sending trail-camera "
        "photos, or live information about where game is, to help hunt. Check yours each season.",
        "The server removes the photos' hidden details (GPS position, camera make, time stamps saved in the file). "
        "Anything printed on the photo itself (date, temperature, camera name, on some cameras the GPS position) "
        "stays visible.",
        "Photos where the server spotted a person or a vehicle are never sent to a share key. The detector can "
        "miss things, so don't rely on it alone.",
        "Nothing is pushed to anyone: the shared view loads what's there when it's opened. Whoever has the key can "
        "save what they see and pass the key on. Revoke the key to stop it. The shared view tells them the photos "
        "are for personal viewing and that their state's laws apply to them too.",
        "CheapHunter Forecast is provided as is, without warranty, under the GPL-3.0-or-later license. Its authors "
        "aren't liable for how you share your photos. This is not legal advice.",
    ],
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
                 ("GET", "/old"),                   # the older pages when / opens the new ones (same file as /)
                 ("GET", "/setup"), ("POST", "/web/api/login"), ("POST", "/web/api/logout"),
                 ("GET", "/web/api/setup/status"),
                 ("POST", "/app-signin"),           # the app's one-time code in the body (appsignin.py); no token
                 ("POST", "/api/v1/pair/redeem"),   # a one-time pairing code in the body (devices.py); no token
                 # the new pages (nextui.py): the CheapHunter app's static files, no data; what they show comes from
                 # the routes above and SHARE_ROUTES, under the same rules
                 ("GET", "/next"), ("GET", "/next/"), ("GET", "/next/assets/{name}"), ("GET", "/next/{path:path}")}


@dataclass(frozen=True)
class Principal:
    role: str                              # "admin" | "share"
    key_id: int | None = None
    label: str = ""
    scopes: frozenset[str] = frozenset()
    properties: tuple[int, ...] | None = None  # every camera on these properties, including ones added later
    cameras: tuple[str, ...] | None = None     # plus these cameras; both None: every camera
    app: bool = False                          # the admin signed in through the CheapHunter app (appsignin.py)
    device: int | None = None                  # the admin on a device added with a pairing code (devices.py)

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
    def keyless(self) -> bool:
        """The admin, but not with the admin key: never shown it, can't change it (web.py)."""
        return self.admin and (self.app or self.device is not None)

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


ACK_KEY = "photos_ack"     # meta: the server's one acceptance of PHOTOS_DISCLAIMER, {"version", "at", "by"}


def photos_ack(con) -> dict | None:
    """The owner's acceptance of the photos note for this server, if it still counts (PHOTOS_ACCEPT_COVERS)."""
    raw = con.execute("SELECT value FROM meta WHERE key = ?", (ACK_KEY,)).fetchone()
    try:
        ack = json.loads(raw[0]) if raw else None
    except ValueError:
        return None
    if not isinstance(ack, dict) or ack.get("version") not in PHOTOS_ACCEPT_COVERS or not ack.get("at"):
        return None
    return {"version": ack["version"], "at": ack["at"], "by": ack.get("by") or "owner"}


def accept_photos(con, now: str, version: int = PHOTOS_DISCLAIMER_VERSION, by: str = "owner") -> dict:
    """Record the owner's acceptance (the version they were shown, and when). Kept while it counts."""
    con.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (ACK_KEY, json.dumps({"version": version, "at": now, "by": by})))
    return photos_ack(con)


def migrate_photos_ack(con) -> None:
    """Keys whose photos were accepted one by one (older servers: share_keys.photos_ack_version 1) count as the
    server's acceptance, so they keep their photos. Runs on every start (db.init); only fills a missing one."""
    if con.execute("SELECT 1 FROM meta WHERE key = ?", (ACK_KEY,)).fetchone():
        return
    ok = ",".join("?" * len(PHOTOS_ACCEPT_COVERS))
    r = con.execute(f"SELECT photos_ack_version, photos_ack_at FROM share_keys WHERE photos_ack_version IN ({ok}) "
                    "AND photos_ack_at IS NOT NULL AND scopes LIKE '%\"photos\"%' ORDER BY photos_ack_at LIMIT 1",
                    PHOTOS_ACCEPT_COVERS).fetchone()
    if r:
        accept_photos(con, r[1], r[0], by="key")


def _scopes(r, ack) -> list[str]:
    """The key's scopes as they work now: photos only while the server's acceptance counts (photos_ack())."""
    sc = json.loads(r["scopes"])
    if "photos" in sc and not ack:
        sc = [x for x in sc if x != "photos"]
    return sc


def _row(r, ack) -> dict:
    sc = _scopes(r, ack)
    return {"key_id": r["key_id"], "label": r["label"], "hint": r["hint"], "scopes": sc,
            "properties": _json(r["properties"]), "cameras": _json(r["cameras"]),
            "photos_accepted_at": (r["photos_ack_at"] or ack["at"]) if "photos" in sc else None,
            "created_at": r["created_at"], "last_used_at": r["last_used_at"], "revoked_at": r["revoked_at"]}


class NeedsAcceptance(ValueError):
    """Photos asked for before the server's acceptance of PHOTOS_DISCLAIMER, and the request doesn't accept it."""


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
    """ack: what the request sent, {"accept": true, "version": n}; n one of PHOTOS_ACCEPT_COVERS (older clients
    send 1, the version they showed)."""
    return (isinstance(ack, dict) and ack.get("accept") is True and type(ack.get("version")) is int
            and ack["version"] in PHOTOS_ACCEPT_COVERS)


NOT_ACCEPTED = ("photos are turned on only after you accept the note about sharing trail-camera photos, once for "
                f"this server (version {PHOTOS_DISCLAIMER_VERSION})")


def _photos_ok(con, sent, now: str | None) -> dict:
    """Photos are being turned on: the server's acceptance, or the one this request carries (then recorded)."""
    ack = photos_ack(con)
    if ack:
        return ack
    if not accepted(sent):
        raise NeedsAcceptance(NOT_ACCEPTED)
    return accept_photos(con, now or datetime.now().isoformat(timespec="seconds"), sent["version"])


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


def check_label(label: str) -> str:
    """The key's label, trimmed: a blank one would show as an empty row in Sharing & access."""
    if not label.strip():
        raise ValueError("label: can't be empty")
    return label.strip()


def create(con, label: str, scopes, now: str, properties=None, cameras=None,
           photos_ack=None) -> tuple[dict, str]:
    """Returns (the key's row, the key itself). The key is not stored and can't be shown again. With the photos
    scope, the server must have accepted PHOTOS_DISCLAIMER (photos_ack()), or photos_ack must accept it now
    (accepted(): recorded for the server); otherwise NeedsAcceptance."""
    label = check_label(label)
    scopes = check_scopes(scopes)
    properties, cameras = check_limits(con, properties, cameras)
    ack = (None, None)
    if "photos" in scopes:      # the key notes when it got photos and under which acceptance
        ack = (_photos_ok(con, photos_ack, now)["version"], now)
    token = PREFIX + secrets.token_urlsafe(32)
    kid = con.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, properties, cameras, created_at, "
                      "photos_ack_version, photos_ack_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (label, _hash(token), token[-4:], json.dumps(scopes), _dump(properties),
                       _dump(cameras), now, *ack)).lastrowid
    return get(con, kid), token


def get(con, key_id: int) -> dict | None:
    r = con.execute("SELECT * FROM share_keys WHERE key_id = ?", (key_id,)).fetchone()
    return None if r is None else _row(r, photos_ack(con))


def list_keys(con) -> list[dict]:
    ack = photos_ack(con)
    return [_row(r, ack) for r in con.execute("SELECT * FROM share_keys ORDER BY key_id")]


_ALL = object()


def update(con, key_id: int, label: str | None = None, scopes=None, properties=_ALL, cameras=_ALL,
           photos_ack=None, now: str | None = None) -> dict | None:
    """Change a key's label, scopes or limits; it keeps the same key. properties and cameras both None: every
    camera. Leave one out to keep it. Turning photos on (a key that doesn't have them working now) needs the
    server's acceptance or photos_ack, like create. Once the server has it, photos are a plain on and off."""
    cur = get(con, key_id)
    if cur is None:
        return None
    ack = None
    if label is not None:
        label = check_label(label)
    if scopes is not None:
        scopes = check_scopes(scopes)
        if "photos" in scopes and "photos" not in cur["scopes"]:
            ack = _photos_ok(con, photos_ack, now)
    if label is not None:
        con.execute("UPDATE share_keys SET label = ? WHERE key_id = ?", (label, key_id))
    if scopes is not None:
        con.execute("UPDATE share_keys SET scopes = ? WHERE key_id = ?", (json.dumps(scopes), key_id))
        if "photos" not in scopes:
            con.execute("UPDATE share_keys SET photos_ack_version = NULL, photos_ack_at = NULL WHERE key_id = ?",
                        (key_id,))
        elif "photos" not in cur["scopes"]:
            con.execute("UPDATE share_keys SET photos_ack_version = ?, photos_ack_at = ? WHERE key_id = ?",
                        (ack["version"], now or datetime.now().isoformat(timespec="seconds"), key_id))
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
    return Principal("share", r["key_id"], r["label"], frozenset(_scopes(r, photos_ack(con) if '"photos"' in r["scopes"] else None)),
                     None if props is None else tuple(props), None if cams is None else tuple(cams))


def needs_touch(last_used_at: str | None, now: str) -> bool:
    return last_used_at is None or datetime.fromisoformat(now) - datetime.fromisoformat(last_used_at) >= TOUCH_EVERY
