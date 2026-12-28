"""Who is calling: the admin token, or a share key the admin made.

The admin token (pairing.get_token) can do everything. A share key can only *read* the data its scopes name. It
never reaches settings, pairing, share-key management, the web app's admin routes or any route that changes something.
That boundary is in code (api.py marks every route), not in a per-key setting, so no key can be granted it.

Each key has a tier. Standard: the three SCOPES. Privileged (meant for property owners, one step below the admin): any
of ITEMS, everything the admin can read outside Settings, each one checked or unchecked by the admin and enforced here
on the server. Neither can change anything. A tier or scope this version doesn't know counts for nothing (effective()).

Photos are off for every key unless the owner turns on the "photos" scope for that key, and the owner has accepted
PHOTOS_DISCLAIMER once for this server (versioned, like sharelink.DISCLAIMER; stored in meta, photos_ack()). The
server refuses photos before that, records when and which version, and if the note's version moves past what was
accepted (PHOTOS_ACCEPT_COVERS) every key reads as a key without photos until it's accepted again. A photos key may
fetch only photos from cameras it can see, without people or vehicles in them (unless the owner checked "people" on
that Privileged key), re-encoded with no hidden details (EXIF, GPS): web.py, gallery_web.py, docs/legal-review-shared-photos.md.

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
    "forecast": "Best times to hunt: the forecast",
    "activity": "Which days animals came: the season log, visits and sightings (no photos)",
    "photos": "Trail-camera photos: the photos of the visits it can see (off unless you turn it on; the first time, after the photos note)",
}
STANDARD, PRIVILEGED = "standard", "privileged"
# What a Privileged key can be given, in the order the forms list it: name, one line, checked to begin with. Read-only,
# every one. Settings, and anything that changes something, can't be added here: they're the admin's alone.
ITEMS = {
    "forecast": ("Forecast", "When animals are moving, and the coming days", True),
    "activity": ("Season log and activity", "Which days animals came, and when", True),
    "photos": ("Photos in the season log", "The pictures of those visits", True),
    "gallery": ("Gallery", "Every photo by date, with or without animals", True),
    "save": ("Save and share photos", "Copies from the Gallery, without hidden details (GPS, camera data)", True),
    "patterns": ("Patterns", "The time of day, weather and moon animals come with", True),
    "places": ("Camera places", "Where each camera is, and the way it faces", True),
    "people": ("Photos with people or vehicles", "Off: photos where a person or vehicle was spotted are held back. "
                                                 "On: they see those photos too", False),
}
TIERS = {
    STANDARD: ("Standard", "For a hunting buddy: the forecast, and the season log or its photos if you check them"),
    PRIVILEGED: ("Privileged", "For the property's owner: can look at everything you check below, never change anything "
                               "or open Settings"),
}
# a scope that only makes sense with another one (any of these): the photos and patterns are of the visits a key sees
NEEDS = {"photos": ("activity",), "patterns": ("activity",), "save": ("gallery",), "people": ("photos", "gallery")}
PICTURES = {"photos", "gallery"}    # the scopes that show photos: only with the owner's acceptance of the photos note
NOTED = {"activity", "photos", "gallery", "save", "people"}    # on a Privileged key: only once PRIVILEGED_NOTE is accepted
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
        "Photos where the server spotted a person or a vehicle are never sent to a Standard share key (a Privileged "
        "one asks you separately). The detector can miss things, so don't rely on it alone.",
        "Nothing is pushed to anyone: the shared view loads what's there when it's opened. Whoever has the key can "
        "save what they see and pass the key on. Revoke the key to stop it. The shared view tells them the photos "
        "are for personal viewing and that their state's laws apply to them too.",
        "CheapHunter Forecast is provided as is, without warranty, under the GPL-3.0-or-later license. Its authors "
        "aren't liable for how you share your photos. This is not legal advice.",
    ],
}
# The note for Privileged keys, accepted once for this server, apart from the one above: they can give copies to keep and
# photos with people, which that one doesn't cover. Needed before a Privileged key gets anything in NOTED (the server
# refuses it, and lookup() drops it). It says all the photos note says, so accepting it records that one too when it's
# missing: one box, not two. Same rules for its version as above.
PRIVILEGED_NOTE_VERSION = 1
PRIVILEGED_ACCEPT_COVERS = (1,)
PRIVILEGED_NOTE = {
    "version": PRIVILEGED_NOTE_VERSION,
    "title": "Sharing with a property owner",
    "text": "Some states limit sharing trail-camera photos and recent game sightings for hunting, and this key can also "
            "let someone keep copies. Who you share with, and following your state's rules, is up to you: check your "
            "state's regulations.",
    "accept": "I understand: sharing is my choice and my responsibility.",
    "once": "You accept this once for this server, for Privileged keys.",
    "points": [
        "A Privileged key shows whoever has it everything you check, for the places you pick: it can include the season "
        "log, every photo in the Gallery, and full-size copies to save and share.",
        "A copy someone saved stays with them: revoking the key stops new ones, not the ones they have.",
        "Photos where the server spotted a person or a vehicle are held back unless you check Photos with people or "
        "vehicles. Those people haven't agreed to being shared, and privacy laws may apply. The detector can miss some.",
        *(p for p in PHOTOS_DISCLAIMER["points"][1:3]),
        "Nothing is pushed to anyone: they see what's there when they open it. They're told that their state's laws "
        "apply to them too.",
        PHOTOS_DISCLAIMER["points"][-1],
    ],
}
# under Photos with people or vehicles on the form, whenever it's checked
PEOPLE_NOTICE = ("Other people's privacy: they may not know they're in these photos. Turn this on only for someone with a "
                 "good reason to see them.")
# shown to the guest on the shared view whenever the key includes photos (guest.js, word for word)
PHOTOS_NOTICE = ("Photos are shared with you for personal viewing only. Some states restrict using or sharing "
                 "trail-camera photos for hunting: you're responsible for following your state's laws. Don't "
                 "pass the photos or this key on.")
# the same, for a key that may save and share photos (the Gallery and the season log), and the line by Save and Share
SAVE_NOTICE = ("Photos are shared with you for personal use only. Some states restrict using or sharing trail-camera "
               "photos for hunting: you're responsible for following your state's laws, and for who gets the photos you "
               "save. Don't pass this key on.")
SAVE_LINE = "For personal use. Before you share a photo, check your state's regulations and other people's privacy."

TOUCH_EVERY = timedelta(minutes=10)   # last_used_at is updated at most this often per key

# The central allowlist (api.share_gate runs it before every route): the only routes a request carrying a share key
# may reach, and the scope each needs (None: any valid key). Every other route refuses a share key with 403,
# whatever the route's own guard says, so a route added later without one is still closed (deny by default).
# The per-route guards in api.py stay as a second layer. Add a route here only if it is read-only and filters what
# it returns by Principal.allowed. The routes with a photo's id (PHOTO_ROUTES) are the only ones that serve one photo:
# the photo is checked against the key first (web.share_photo: 403 for any other photo id). The gallery's need scopes
# only a Privileged key can have; its zip is a POST because it takes a list of ids, and changes nothing.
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
    ("GET", "/api/v1/gallery"): "gallery",
    ("GET", "/api/v1/gallery/days"): "gallery",
    ("GET", "/api/v1/gallery/animals"): "gallery",           # counts of the photos it sees; never people or vehicles
    ("GET", "/api/v1/gallery/{pid}/thumb"): "gallery",
    ("GET", "/api/v1/gallery/{pid}/full"): "gallery",
    ("GET", "/api/v1/gallery/{pid}/clean"): "save",
    ("GET", "/api/v1/gallery/{pid}/original"): "save",       # for a share key: the same clean copy, as a download
    ("POST", "/api/v1/gallery/zip"): "save",                 # clean copies too
}
PHOTO_ROUTES = {k for k in SHARE_ROUTES if "{pid}" in k[1]}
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
    tier: str = STANDARD                       # a share key's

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

    @property
    def patterns(self) -> bool:
        """Patterns come with the season log on a Standard key; on a Privileged one they're a choice of their own."""
        return self.can("patterns") or (self.tier != PRIVILEGED and self.can("activity"))

    @property
    def held_back(self) -> bool:
        """Photos with a person or a vehicle are kept from this caller."""
        return not self.can("people")

    def describe(self) -> dict:
        if self.admin:
            return {"role": "admin"}
        # role stays "share" whatever the tier: an older app takes the key for an ordinary share key, never an admin
        return {"role": "share", "tier": self.tier, "key_id": self.key_id, "label": self.label, "scopes": sorted(self.scopes),
                "properties": None if self.properties is None else list(self.properties),
                "cameras": None if self.cameras is None else list(self.cameras)}


ADMIN = Principal("admin")
ADMIN_APP = Principal("admin", app=True)    # never shown the admin token, can't change it (web.py)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _json(v):
    return None if v is None else json.loads(v)


ACK_KEY = "photos_ack"     # meta: the server's one acceptance of PHOTOS_DISCLAIMER, {"version", "at", "by"}
PRIV_KEY = "privileged_ack"     # meta: the same, of PRIVILEGED_NOTE


def photos_ack(con) -> dict | None:
    """The owner's acceptance of the photos note for this server, if it still counts (PHOTOS_ACCEPT_COVERS)."""
    return _ack(con, ACK_KEY, PHOTOS_ACCEPT_COVERS)


def privileged_ack(con) -> dict | None:
    """The owner's acceptance of PRIVILEGED_NOTE for this server, if it still counts."""
    return _ack(con, PRIV_KEY, PRIVILEGED_ACCEPT_COVERS)


def _ack(con, key: str, covers) -> dict | None:
    raw = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    try:
        ack = json.loads(raw[0]) if raw else None
    except ValueError:
        return None
    if not isinstance(ack, dict) or ack.get("version") not in covers or not ack.get("at"):
        return None
    return {"version": ack["version"], "at": ack["at"], "by": ack.get("by") or "owner"}


def accept_photos(con, now: str, version: int = PHOTOS_DISCLAIMER_VERSION, by: str = "owner") -> dict:
    """Record the owner's acceptance (the version they were shown, and when). Kept while it counts."""
    con.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (ACK_KEY, json.dumps({"version": version, "at": now, "by": by})))
    return photos_ack(con)


def accept_privileged(con, now: str, version: int = PRIVILEGED_NOTE_VERSION) -> dict:
    con.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (PRIV_KEY, json.dumps({"version": version, "at": now, "by": "owner"})))
    if not photos_ack(con):                  # it says all the photos note says
        accept_photos(con, now, by="privileged")
    return privileged_ack(con)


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


def tier_of(r) -> str:
    """The key's tier: anything but the exact word "privileged" is Standard, the smaller one."""
    return PRIVILEGED if r["tier"] == PRIVILEGED else STANDARD


def settle(scopes, tier: str) -> list[str]:
    """Of these scopes, the ones that count on this tier: known, and with what they need (NEEDS). Sorted."""
    known = ITEMS if tier == PRIVILEGED else SCOPES
    out = {s for s in scopes if isinstance(s, str) and s in known} if isinstance(scopes, (list, tuple, set)) else set()
    while drop := {s for s in out if s in NEEDS and not out & set(NEEDS[s])}:
        out -= drop
    return sorted(out)


def _acks(con) -> tuple:
    return photos_ack(con), privileged_ack(con)


def _scopes(r, acks) -> list[str]:
    """The key's scopes as they work now: only what its tier can have, photos only while the server's acceptance of the
    photos note counts, and on a Privileged key what's NOTED only while that note's does. acks: _acks()."""
    try:
        sc = json.loads(r["scopes"])
    except (TypeError, ValueError):
        return []
    tier = tier_of(r)
    gone = (set() if acks[0] else PICTURES) | (set() if acks[1] or tier != PRIVILEGED else NOTED)
    return settle(set(settle(sc, tier)) - gone, tier)


def _row(r, acks) -> dict:
    sc, ack = _scopes(r, acks), acks[0]
    return {"key_id": r["key_id"], "label": r["label"], "relation": r["relation"], "tier": tier_of(r), "hint": r["hint"], "scopes": sc,
            "properties": _json(r["properties"]), "cameras": _json(r["cameras"]),
            "photos_accepted_at": (r["photos_ack_at"] or ack["at"]) if PICTURES & set(sc) else None,
            "created_at": r["created_at"], "last_used_at": r["last_used_at"], "revoked_at": r["revoked_at"]}


class NeedsAcceptance(ValueError):
    """Photos asked for before the server's acceptance of PHOTOS_DISCLAIMER, and the request doesn't accept it."""


def describe_tiers() -> list[dict]:
    """The tiers and what each can be given, for the forms (GET /share-keys): the texts live here once."""
    std = [{"id": s, "name": d.split(":")[0], "text": d.split(":", 1)[1].strip(), "default": s == "forecast",
            "needs": list(NEEDS.get(s, ()))} for s, d in SCOPES.items()]
    priv = [{"id": s, "name": n, "text": t, "default": on, "needs": list(NEEDS.get(s, ()))}
            for s, (n, t, on) in ITEMS.items()]
    return [{"id": t, "name": n, "text": d, "items": priv if t == PRIVILEGED else std} for t, (n, d) in TIERS.items()]


def check_tier(tier) -> str:
    if tier not in TIERS:
        raise ValueError("tier: standard or privileged")
    return tier


def check_scopes(scopes, tier: str = STANDARD) -> list[str]:
    known = ITEMS if tier == PRIVILEGED else SCOPES
    only = set(scopes) & (ITEMS.keys() - known.keys())
    if only:
        raise ValueError(f"{', '.join(sorted(only))}: only a Privileged key can have that")
    bad = set(scopes) - known.keys()
    if bad:
        raise ValueError(f"unknown scope{'s' if len(bad) > 1 else ''} {', '.join(sorted(bad))}: pick from {', '.join(sorted(known))}")
    if not scopes:
        raise ValueError("give the key at least one scope")
    for s, need in NEEDS.items():
        if s in scopes and not set(need) & set(scopes):
            why = ": the photos are of the visits a key can see" if s == "photos" else ""
            raise ValueError(f"{s!r} needs {' or '.join(map(repr, need))} too{why}")
    return sorted(set(scopes))


def accepted(ack, covers=None) -> bool:
    """ack: what the request sent, {"accept": true, "version": n}; n one of PHOTOS_ACCEPT_COVERS (older clients
    send 1, the version they showed)."""
    return (isinstance(ack, dict) and ack.get("accept") is True and type(ack.get("version")) is int
            and ack["version"] in (covers or PHOTOS_ACCEPT_COVERS))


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


NOT_ACCEPTED_PRIVILEGED = ("a Privileged key gets the season log or photos only after you accept the note about sharing "
                           f"with a property owner, once for this server (version {PRIVILEGED_NOTE_VERSION})")


def _privileged_ok(con, tier: str, scopes, sent, now: str | None) -> None:
    """What's being saved on a Privileged key needs PRIVILEGED_NOTE accepted: before, or by this request."""
    if tier != PRIVILEGED or not NOTED & set(scopes) or privileged_ack(con):
        return
    if not accepted(sent, PRIVILEGED_ACCEPT_COVERS):
        raise NeedsAcceptance(NOT_ACCEPTED_PRIVILEGED)
    accept_privileged(con, now or datetime.now().isoformat(timespec="seconds"), sent["version"])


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


def check_places_said(con, tier: str, said: bool) -> None:
    """A Privileged key is for one property's owner: with several on the server, which one is never left unsaid."""
    if tier == PRIVILEGED and not said and con.execute("SELECT count(*) FROM properties").fetchone()[0] > 1:
        raise ValueError("pick the property this Privileged key is for (send properties or cameras; both null: all of them)")


def _dump(v):
    return None if v is None else json.dumps(v)


def check_label(label: str) -> str:
    """The key's label, trimmed: a blank one would show as an empty row in Sharing & access."""
    if not label.strip():
        raise ValueError("label: can't be empty")
    return label.strip()


RELATION_MAX = 80
RELATIONS = ("Property owner", "Hunting buddy", "Family")      # suggestions on the forms; anything can be typed


def check_relation(text) -> str:
    """Who the person is, in the owner's own words ('' for nothing): one line, for the admin's list only. It never changes
    what a key can do, and never leaves in anything a share key gets (Principal has no such field)."""
    text = " ".join("".join(c if c.isprintable() else " " for c in text or "").split())
    if len(text) > RELATION_MAX:
        raise ValueError(f"relation: at most {RELATION_MAX} characters")
    return text


def create(con, label: str, scopes, now: str, properties=None, cameras=None,
           photos_ack=None, tier: str = STANDARD, privileged_ack=None,
           relation: str = "") -> tuple[dict, str]:
    """Returns (the key's row, the key itself). The key is not stored and can't be shown again. With the photos
    scope, the server must have accepted PHOTOS_DISCLAIMER (photos_ack()), or photos_ack must accept it now
    (accepted(): recorded for the server); otherwise NeedsAcceptance. The same for a Privileged key with
    PRIVILEGED_NOTE and privileged_ack."""
    label = check_label(label)
    scopes = check_scopes(scopes, check_tier(tier))
    properties, cameras = check_limits(con, properties, cameras)
    _privileged_ok(con, tier, scopes, privileged_ack, now)
    ack = (None, None)
    if PICTURES & set(scopes):  # the key notes when it got photos and under which acceptance
        ack = (_photos_ok(con, photos_ack, now)["version"], now)
    token = PREFIX + secrets.token_urlsafe(32)
    kid = con.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, properties, cameras, created_at, "
                      "photos_ack_version, photos_ack_at, tier, relation) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (label, _hash(token), token[-4:], json.dumps(scopes), _dump(properties),
                       _dump(cameras), now, *ack, tier, check_relation(relation))).lastrowid
    return get(con, kid), token


def get(con, key_id: int) -> dict | None:
    r = con.execute("SELECT * FROM share_keys WHERE key_id = ?", (key_id,)).fetchone()
    return None if r is None else _row(r, _acks(con))


def list_keys(con) -> list[dict]:
    acks = _acks(con)
    return [_row(r, acks) for r in con.execute("SELECT * FROM share_keys ORDER BY key_id")]


_ALL = object()


def update(con, key_id: int, label: str | None = None, scopes=None, properties=_ALL, cameras=_ALL,
           photos_ack=None, now: str | None = None, tier: str | None = None, privileged_ack=None,
           relation: str | None = None) -> dict | None:
    """Change a key's label, tier, scopes or limits; it keeps the same key. properties and cameras both None: every
    camera. Leave one out to keep it. Turning photos on (a key that doesn't have them working now) needs the
    server's acceptance or photos_ack, like create. Once the server has it, photos are a plain on and off.
    A new tier without scopes keeps what the key has, as far as the tier can have it."""
    cur = get(con, key_id)
    if cur is None:
        return None
    ack = None
    if label is not None:
        label = check_label(label)
    was, tier = cur["tier"], check_tier(tier or cur["tier"])
    if tier != was and scopes is None:
        # Patterns come with the season log on a Standard key: they stay when it becomes Privileged
        scopes = settle([*cur["scopes"], *(["patterns"] if "activity" in cur["scopes"] else [])], tier)
        if not scopes:
            raise ValueError("this key would see nothing as a Standard key: check what it can see")
    if tier != was and cur["properties"] is None and cur["cameras"] is None:
        check_places_said(con, tier, properties is not _ALL or cameras is not _ALL)
    pictures = bool(PICTURES & set(cur["scopes"]))
    if scopes is not None:
        scopes = check_scopes(scopes, tier)
        _privileged_ok(con, tier, scopes, privileged_ack, now)
        if PICTURES & set(scopes) and not pictures:
            ack = _photos_ok(con, photos_ack, now)
    if label is not None:
        con.execute("UPDATE share_keys SET label = ? WHERE key_id = ?", (label, key_id))
    if relation is not None:
        con.execute("UPDATE share_keys SET relation = ? WHERE key_id = ?", (check_relation(relation), key_id))
    if tier != was:
        con.execute("UPDATE share_keys SET tier = ? WHERE key_id = ?", (tier, key_id))
    if scopes is not None:
        con.execute("UPDATE share_keys SET scopes = ? WHERE key_id = ?", (json.dumps(scopes), key_id))
        if not PICTURES & set(scopes):
            con.execute("UPDATE share_keys SET photos_ack_version = NULL, photos_ack_at = NULL WHERE key_id = ?",
                        (key_id,))
        elif not pictures:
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
    return Principal("share", r["key_id"], r["label"], frozenset(_scopes(r, _acks(con))),
                     None if props is None else tuple(props), None if cams is None else tuple(cams), tier=tier_of(r))


def needs_touch(last_used_at: str | None, now: str) -> bool:
    return last_used_at is None or datetime.fromisoformat(now) - datetime.fromisoformat(last_used_at) >= TOUCH_EVERY
