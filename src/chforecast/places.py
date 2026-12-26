"""Properties (hunting locations) and the cameras on them, and camera selections.

Every camera belongs to one property; property 1 always exists and is where new cameras land. A property's
location (lat/lon) drives its weather and sun times; without one it uses the server's LAT/LON. A selection is a
set of camera ids: every forecast and statistic is for one selection, which can span properties.
"""
from __future__ import annotations

from dataclasses import dataclass

DEFAULT_PROPERTY = 1


@dataclass(frozen=True)
class Place:
    property_id: int
    name: str
    lat: float | None
    lon: float | None
    own_location: bool                   # False: borrowed from the server's LAT/LON
    rut_peak: str = ""                   # this property's peak of the rut ("MM-DD"); "": the server-wide setting

    @property
    def has_location(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def point(self) -> str | None:
        """Weather is fetched and cached per point: the location rounded to 0.1 degree (~10 km)."""
        return f"{round(self.lat, 1)},{round(self.lon, 1)}" if self.has_location else None


def places(con, s) -> dict[int, Place]:
    out = {}
    for r in con.execute("SELECT property_id, name, lat, lon, rut_peak FROM properties ORDER BY property_id"):
        own = r["lat"] is not None and r["lon"] is not None
        lat, lon = (r["lat"], r["lon"]) if own else (s.lat, s.lon)
        out[r["property_id"]] = Place(r["property_id"], r["name"], lat, lon, own, r["rut_peak"] or "")
    return out


def place_of(con, s, property_id: int) -> Place:
    return places(con, s).get(property_id) or places(con, s)[DEFAULT_PROPERTY]


def camera_props(con) -> dict[str, int]:
    """camera id -> property_id"""
    return {r[0]: r[1] for r in con.execute("SELECT camera, property_id FROM cameras")}


def property_of_camera(con, camera: str) -> int:
    r = con.execute("SELECT property_id FROM cameras WHERE camera = ?", (camera,)).fetchone()
    return r[0] if r else DEFAULT_PROPERTY


def selection_key(cameras) -> str:
    """'' = every camera; otherwise the sorted ids, comma-separated (the forecasts cache key)."""
    return "" if cameras is None else ",".join(sorted(cameras))


def resolve(con, cameras=None, properties=None, allowed: set[str] | None = None) -> list[str] | None:
    """The cameras a request asks for: the union of the cameras named and every camera on the properties named.
    Neither: every camera the caller may see (None when that's all of them). Raises LookupError for an unknown id
    and PermissionError for one outside `allowed`."""
    cp = camera_props(con)
    if not cameras and not properties:
        return None if allowed is None else sorted(allowed & cp.keys())
    known_props = {r[0] for r in con.execute("SELECT property_id FROM properties")}
    want = set()
    for c in cameras or []:
        if c not in cp:
            raise LookupError(f"no camera {c!r}")
        want.add(c)
    for p in properties or []:
        if p not in known_props:
            raise LookupError(f"no property {p}")
        on = {c for c, q in cp.items() if q == p}
        if allowed is not None:
            on &= allowed            # a key limited to some cameras on a property sees just those
            if not on:
                raise PermissionError(f"this key can't see property {p}")
        want |= on
    if allowed is not None and want - allowed:
        hidden = sorted(want - allowed)
        raise PermissionError(f"this key can't see the camera{'s' if len(hidden) > 1 else ''} {', '.join(hidden)}")
    return None if allowed is None and want == set(cp) else sorted(want)


def photo_properties(con, cameras=None) -> list[int]:
    """The properties with processed photos from the cameras given (None: every camera), in id order: the ones a
    forecast has hours for. A camera that never sent a photo doesn't count."""
    rows = con.execute("SELECT c.property_id, c.camera FROM cameras c WHERE EXISTS "
                       "(SELECT 1 FROM photos p WHERE p.camera = c.camera AND p.status = 'done')")   # photos_camera
    return sorted({pid for pid, cam in rows if cameras is None or cam in cameras})


def missing_locations(con, s, cameras=None) -> list[str]:
    """Names of the properties in scope that have no location of their own and no server default to fall back on,
    so no weather or sun times. In scope: the properties with photos from the cameras given (every camera when
    None); with none yet, those with any of the cameras; with none, the default property. Empty: weather works."""
    cp = camera_props(con)
    pids = (set(photo_properties(con, cameras)) or {q for c, q in cp.items() if cameras is None or c in cameras}
            or {DEFAULT_PROPERTY})
    return [p.name for p in places(con, s).values() if p.property_id in pids and not p.has_location]
