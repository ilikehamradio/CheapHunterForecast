"""Which cameras watch the same land ("same view" groups).

Each camera with a location and a facing sees a cone on the ground: `fov` degrees wide (TYPICAL_FOV when not set),
centered on its facing and reaching `range_m` meters (DEFAULT_RANGE_M when not set: about what a trail camera's
trigger and flash cover). Two cameras watch the same spot when their cones share at least MIN_OVERLAP of the
smaller cone's ground. Cameras that share a spot with a shared neighbor are one group too.

The owner can always say otherwise by hand (cameras.view_group): NULL works it out from the map, OWN keeps the
camera on its own, and any other number puts it with the other cameras that have that number. A camera set by hand
is never grouped from the map. Camera locations are the owner's: nothing here is ever shown to a share key.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

DEFAULT_RANGE_M = 30          # the CheapHunter app draws a trail camera's cone 30 m long too
MIN_RANGE_M, MAX_RANGE_M = 3, 150
TYPICAL_FOV = 50              # a typical trail camera's field of view (the web app and the app use it too)
MIN_OVERLAP = 0.2             # the share of the smaller cone both cameras see, for "the same spot"
OWN = 0                       # view_group: on its own, set by hand

_RINGS, _STEP_DEG = 12, 5     # the sample grid over a cone: equal-area rings, a point every 5 degrees


@dataclass
class Cam:
    camera: str
    lat: float | None = None
    lon: float | None = None
    facing: int | None = None
    fov: int | None = None
    range_m: int | None = None
    view_group: int | None = None

    @property
    def placed(self) -> bool:
        """Where it is and which way it faces are both known (the map can say what it sees)."""
        return self.lat is not None and self.lon is not None and self.facing is not None

    @property
    def reach(self) -> float:
        return float(self.range_m or DEFAULT_RANGE_M)

    @property
    def width(self) -> float:
        return float(self.fov or TYPICAL_FOV)


@dataclass
class Group:
    cameras: list[str]
    how: str                  # "map": worked out from the locations and facings; "hand": set by the owner
    overlap: float | None = None   # map groups: the smallest overlap that links them (0-1)
    names: list[str] = field(default_factory=list)


def _xy(lat0: float, lon0: float, lat: float, lon: float) -> tuple[float, float]:
    """Meters east and north of (lat0, lon0): flat-earth, fine for the few hundred meters that matter here."""
    return ((lon - lon0) * 111_320.0 * math.cos(math.radians(lat0)), (lat - lat0) * 110_540.0)


def _inside(px: float, py: float, cx: float, cy: float, facing: float, fov: float, reach: float) -> bool:
    dx, dy = px - cx, py - cy
    d = math.hypot(dx, dy)
    if d > reach:
        return False
    if fov >= 360 or d < 1e-9:
        return True
    bearing = math.degrees(math.atan2(dx, dy)) % 360
    off = abs((bearing - facing + 180) % 360 - 180)
    return off <= fov / 2 + 1e-9


def _samples(fov: float, reach: float):
    """Points spread evenly (by area) over a cone pointing north from (0, 0)."""
    steps = max(4, math.ceil(fov / _STEP_DEG))
    for i in range(_RINGS):
        r = reach * math.sqrt((i + 0.5) / _RINGS)
        for j in range(steps):
            a = math.radians(-fov / 2 + fov * (j + 0.5) / steps)
            yield r * math.sin(a), r * math.cos(a)


def overlap(a: Cam, b: Cam) -> float:
    """How much of the smaller cone the other camera sees too, 0-1. 0 when either isn't placed."""
    if not (a.placed and b.placed):
        return 0.0
    bx, by = _xy(a.lat, a.lon, b.lat, b.lon)
    if math.hypot(bx, by) > a.reach + b.reach:
        return 0.0
    area = lambda c: c.width / 360 * c.reach ** 2          # noqa: E731 (proportional to the cone's area)
    small, big, (sx, sy), (gx, gy) = (a, b, (0.0, 0.0), (bx, by)) if area(a) <= area(b) else (b, a, (bx, by), (0.0, 0.0))
    turn = math.radians(small.facing)
    cos, sin = math.cos(turn), math.sin(turn)
    pts = list(_samples(small.width, small.reach))
    hit = 0
    for x, y in pts:   # turned clockwise to the small cone's facing, then moved to where it is
        px, py = sx + x * cos + y * sin, sy - x * sin + y * cos
        hit += _inside(px, py, gx, gy, big.facing, big.width, big.reach)
    return hit / len(pts)


# view_group as it counts: a camera left alone in its hand group (the others were deleted) is back on the map
VIEW_SQL = ("(CASE WHEN view_group > 0 AND NOT EXISTS (SELECT 1 FROM cameras o WHERE o.view_group = cameras.view_group "
            "AND o.camera != cameras.camera) THEN NULL ELSE view_group END) AS view_group")


def _rows(con) -> list[Cam]:
    return [Cam(r[0], r[1], r[2], r[3], r[4], r[5], r[6]) for r in con.execute(
        f"SELECT camera, lat, lon, facing, fov, range_m, {VIEW_SQL} FROM cameras ORDER BY camera")]


def groups_of(cams: list[Cam], names: dict[str, str] | None = None) -> list[Group]:
    """The groups of two or more cameras: the owner's by hand, then the map's (linked by overlapping cones)."""
    names = names or {}
    out: list[Group] = []
    hand: dict[int, list[str]] = {}
    for c in cams:
        if c.view_group is not None and c.view_group != OWN:
            hand.setdefault(c.view_group, []).append(c.camera)
    for g in sorted(hand):
        if len(hand[g]) > 1:
            out.append(Group(sorted(hand[g]), "hand"))
    auto = [c for c in cams if c.view_group is None and c.placed]
    parent = {c.camera: c.camera for c in auto}
    link: dict[str, float] = {}

    def root(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i, a in enumerate(auto):
        for b in auto[i + 1:]:
            ov = overlap(a, b)
            if ov >= MIN_OVERLAP:
                ra, rb = root(a.camera), root(b.camera)
                lo = min(ov, link.get(ra, 1.0), link.get(rb, 1.0))
                parent[rb] = ra
                link[ra] = lo
    comps: dict[str, list[str]] = {}
    for c in auto:
        comps.setdefault(root(c.camera), []).append(c.camera)
    for r, members in sorted(comps.items(), key=lambda kv: sorted(kv[1])):
        if len(members) > 1:
            out.append(Group(sorted(members), "map", round(link.get(r, 1.0), 2)))
    for g in out:
        g.names = [names.get(c, c) for c in g.cameras]
    out.sort(key=lambda g: [n.lower() for n in g.names])
    return out


def groups(con) -> list[Group]:
    names = {r[0]: r[1] for r in con.execute("SELECT camera, name FROM cameras")}
    return groups_of(_rows(con), names)


def camera_groups(con) -> dict[str, str]:
    """Every camera's view group, for counting: cameras with the same value watch the same land. A camera on its own
    gets its own id as the value."""
    out = {c.camera: c.camera for c in _rows(con)}
    for g in groups(con):
        key = "view:" + g.cameras[0]
        for c in g.cameras:
            out[c] = key
    return out


def view_of(c: Cam) -> str:
    """How the camera's view is set: auto (from the map), own (on its own, by hand) or hand (with others, by hand)."""
    return "auto" if c.view_group is None else "own" if c.view_group == OWN else "hand"


def summary(con) -> dict:
    """What Settings shows: the groups in words, each camera's setting and which cameras the map can't place yet."""
    cams = _rows(con)
    names = {r[0]: r[1] for r in con.execute("SELECT camera, name FROM cameras")}
    gs = groups_of(cams, names)
    member = {c: i for i, g in enumerate(gs) for c in g.cameras}
    return {
        "default_range_m": DEFAULT_RANGE_M, "min_overlap": MIN_OVERLAP,
        "groups": [{"cameras": g.cameras, "names": g.names, "how": g.how, "overlap": g.overlap,
                    "text": sentence(g.names)} for g in gs],
        "cameras": {c.camera: {"view": view_of(c), "group": member.get(c.camera), "placed": c.placed,
                               "range_m": c.range_m} for c in cams},
    }


def sentence(names: list[str]) -> str:
    """["Creek camera", "Ridge cam"] -> "Creek camera and Ridge cam watch the same spot"."""
    ns = list(names)
    both = ns[0] if len(ns) == 1 else ", ".join(ns[:-1]) + " and " + ns[-1]
    return both + " watch the same spot"


def _next_group(con) -> int:
    return (con.execute("SELECT max(view_group) FROM cameras").fetchone()[0] or 0) + 1


def set_group(con, camera: str, others: list[str]) -> None:
    """The owner's "These cameras": camera and the others watch the same spot, all of them set by hand in one write.
    One of them that's in another group brings its whole group along. A camera of this camera's group that isn't
    among them leaves, back to the map; the rest stay together, however they were linked. Raises LookupError for a
    camera that isn't there, ValueError for a list that isn't another camera."""
    cams = _rows(con)
    known = {c.camera for c in cams}
    for c in (camera, *others):
        if c not in known:
            raise LookupError(c)
    if not set(others) - {camera} or camera in others:
        raise ValueError("pick one or more other cameras")
    member = {c: g.cameras for g in groups_of(cams) for c in g.cameras}
    mine = set(member.get(camera, [camera]))
    want = {camera}
    for c in others:
        want.update([c] if c in mine else member.get(c, [c]))
    gid = _next_group(con)
    con.executemany("UPDATE cameras SET view_group = ? WHERE camera = ?", [(gid, c) for c in sorted(want)])
    con.executemany("UPDATE cameras SET view_group = NULL WHERE camera = ?", [(c,) for c in sorted(mine - want)])


def set_view(con, camera: str, view: str, with_camera: str | None = None) -> None:
    """The owner's "Same view as…": view 'auto' (from the map), 'own' (on its own) or 'same' (with with_camera, and
    whatever that camera is grouped with now). A hand group left with one camera goes back to the map. Raises
    LookupError for a camera that isn't there and ValueError for a bad choice."""
    cams = {c.camera: c for c in _rows(con)}
    if camera not in cams:
        raise LookupError(camera)
    old = cams[camera].view_group
    mates = next((g.cameras for g in groups_of(list(cams.values())) if camera in g.cameras), [])
    rest = [c for c in mates if c != camera]
    if view == "auto":
        con.execute("UPDATE cameras SET view_group = NULL WHERE camera = ?", (camera,))
    elif view == "own":
        con.execute("UPDATE cameras SET view_group = ? WHERE camera = ?", (OWN, camera))
        # it linked the others on the map (a chain): they stay the one group they were
        if old is None and len(rest) > 1 and not any(set(rest) <= set(g.cameras) for g in groups(con)):
            gid = _next_group(con)
            con.executemany("UPDATE cameras SET view_group = ? WHERE camera = ?", [(gid, c) for c in rest])
    elif view == "same":
        if not with_camera or with_camera not in cams:
            raise LookupError(with_camera or "")
        if with_camera == camera:
            raise ValueError("pick another camera")
        other = cams[with_camera]
        if other.view_group not in (None, OWN):
            gid = other.view_group
        else:
            gid = _next_group(con)
            # whatever the other camera watches with now, from the map, comes along: what Settings showed stays
            mates = next((g.cameras for g in groups_of(list(cams.values())) if with_camera in g.cameras
                          and g.how == "map"), [with_camera])
            con.executemany("UPDATE cameras SET view_group = ? WHERE camera = ?", [(gid, m) for m in mates])
        con.execute("UPDATE cameras SET view_group = ? WHERE camera = ?", (gid, camera))
    else:
        raise ValueError("view is auto, own or same")
    if old not in (None, OWN):   # the hand group it left: one camera alone in it goes back to the map
        left = [r[0] for r in con.execute("SELECT camera FROM cameras WHERE view_group = ?", (old,))]
        if len(left) == 1:
            con.execute("UPDATE cameras SET view_group = NULL WHERE camera = ?", (left[0],))


def shared(con, sel=None) -> dict[str, tuple[str, int]]:
    """Cameras of groups that span properties (only the selected cameras, sel None: every camera): camera ->
    (group key, home property). The home is the property whose cameras in the group took the most photos (the lowest
    property id on a tie). Every property keeps its own visits and forecast; only the combined numbers of a view
    with several properties drop the copies the other properties' cameras of a group make of the home's visits."""
    from . import places
    cp = places.camera_props(con)
    members: dict[str, list[str]] = {}
    for cam, key in camera_groups(con).items():
        if cam in cp and (sel is None or cam in sel):
            members.setdefault(key, []).append(cam)
    multi = {k: cs for k, cs in members.items() if len({cp[c] for c in cs}) > 1}
    if not multi:
        return {}
    shots = dict(con.execute("SELECT camera, count(*) FROM photos WHERE status = 'done' GROUP BY camera").fetchall())
    out = {}
    for key, cs in multi.items():
        per: dict[int, int] = {}
        for c in cs:
            per[cp[c]] = per.get(cp[c], 0) + shots.get(c, 0)
        home = min(per, key=lambda q: (-per[q], q))
        for c in cs:
            out[c] = (key, home)
    return out


def copies(visits, prop_of_visit, sh: dict, gap) -> set[int]:
    """Which visits (indexes) are copies: away from home, made only by cameras of groups that span properties, and
    within gap of a visit at the group's home property that one of the same group's cameras is in. visits: [(start,
    end, cameras)] with datetimes; prop_of_visit: each one's property."""
    home_runs: dict[str, list[tuple]] = {}
    for (s, e, cams), q in zip(visits, prop_of_visit):
        for c in cams:
            if c in sh and sh[c][1] == q:
                home_runs.setdefault(sh[c][0], []).append((s, e))
    out = set()
    for i, ((s, e, cams), q) in enumerate(zip(visits, prop_of_visit)):
        if not cams or not all(c in sh and sh[c][1] != q for c in cams):
            continue
        if all(any(s <= e2 + gap and s2 <= e + gap for s2, e2 in home_runs.get(sh[c][0], [])) for c in cams):
            out.add(i)
    return out


def counting_keys(con, sel=None) -> dict[str, str]:
    """Each camera's running-hours key: cameras watching the same spot share one, so their hours count once."""
    out = {}
    for cam, key in camera_groups(con).items():
        out[cam] = key if sel is None or cam in sel else cam
    return out
