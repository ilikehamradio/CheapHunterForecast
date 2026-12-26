"""Properties (hunting locations) and the cameras on them, and camera selections.

Every camera belongs to one property; property 1 always exists and is where new cameras land. A property's
location (lat/lon) drives its weather and sun times; without one it uses the server's LAT/LON, and with neither, the
middle of its cameras' spots (or of every camera's, when none of its own has one), so a server whose owner set camera
spots but never the default location still gets sun times and weather (a spot is set on the map, or filled in from
a photo's GPS tag, pipeline.py: so that middle point, rounded like any other, Place.point, goes to the weather
service without a location ever being typed; the privacy notes and docs/data-sources.md say so). A selection is a set of camera ids: every
forecast and statistic is for one selection, which can span properties. Camera spots are admin-only: nothing here
ever goes into a share key's answer but a property's name and whether it has a location.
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
    own_location: bool                   # False: borrowed from the server's LAT/LON or the cameras' spots
    source: str | None = None            # "own", "default" (the server's LAT/LON), "cameras" or None (no location)
    rut_peak: str = ""                   # this property's peak of the rut ("MM-DD"); "": the server-wide setting

    @property
    def has_location(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def point(self) -> str | None:
        """Weather is fetched and cached per point: the location rounded to 0.1 degree (~10 km)."""
        return f"{round(self.lat, 1)},{round(self.lon, 1)}" if self.has_location else None


def camera_centers(con) -> tuple[dict[int, tuple[float, float]], tuple[float, float] | None]:
    """The middle of the camera spots that are set: per property, and of every camera (None: no camera has one)."""
    per: dict[int, list] = {}
    for pid, lat, lon in con.execute("SELECT property_id, lat, lon FROM cameras WHERE lat IS NOT NULL AND lon IS NOT NULL"):
        per.setdefault(pid, []).append((lat, lon))
    mid = lambda pts: (sum(a for a, _ in pts) / len(pts), sum(b for _, b in pts) / len(pts))
    every = [x for pts in per.values() for x in pts]
    return {pid: mid(pts) for pid, pts in per.items()}, (mid(every) if every else None)


def default_location(con, s) -> tuple[float | None, float | None, str | None]:
    """The location a property without its own uses: the server's LAT/LON ("default"), else the middle of every
    camera spot ("cameras"), else none. For the Location & time card (admin only)."""
    if s.has_location:
        return s.lat, s.lon, "default"
    _, every = camera_centers(con)
    return (*every, "cameras") if every else (None, None, None)


def places(con, s) -> dict[int, Place]:
    out = {}
    centers = None
    for r in con.execute("SELECT property_id, name, lat, lon, rut_peak FROM properties ORDER BY property_id"):
        own = r["lat"] is not None and r["lon"] is not None
        if own:
            lat, lon, src = r["lat"], r["lon"], "own"
        elif s.has_location:
            lat, lon, src = s.lat, s.lon, "default"
        else:
            if centers is None:
                centers = camera_centers(con)
            c = centers[0].get(r["property_id"]) or centers[1]
            lat, lon, src = (*c, "cameras") if c else (None, None, None)
        out[r["property_id"]] = Place(r["property_id"], r["name"], lat, lon, own, src, r["rut_peak"] or "")
    return out


def locations(con, s) -> dict[int, tuple]:
    """Every property's location as used (lat, lon, rounded to ~100 m): to see which ones a change moved."""
    return {pid: (None if p.lat is None else round(p.lat, 3), None if p.lon is None else round(p.lon, 3))
            for pid, p in places(con, s).items()}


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
    """Names of the properties in scope that have no location of their own, no server default and no camera spot to
    fall back on, so no weather or sun times. In scope: the properties with photos from the cameras given (every camera when
    None); with none yet, those with any of the cameras; with none, the default property. Empty: weather works."""
    cp = camera_props(con)
    pids = (set(photo_properties(con, cameras)) or {q for c, q in cp.items() if cameras is None or c in cameras}
            or {DEFAULT_PROPERTY})
    return [p.name for p in places(con, s).values() if p.property_id in pids and not p.has_location]
