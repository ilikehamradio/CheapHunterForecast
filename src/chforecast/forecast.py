"""Hunting forecast: per-animal model of P(a visit starts in a given hour), applied to the weather forecast.

Fitted on every hour the selected cameras were running (visits and misses), per property. Features are kept small on purpose: a
Nov-to-Dec 2026 backtest on the original archive showed pressure, wind, rain, cloud and weekday added noise,
not skill. Features: 2-hour time block, light, air temperature band, moon, and time since people were last
at the spot (person detections plus logged visits to the spot: card pulls, refills, checks).
"""
from __future__ import annotations

import bisect
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import numpy as np

from . import astro, db, places, weather
from .models import DEER, LABELS

ISO = "%Y-%m-%dT%H:%M:%S"
TEMP_BANDS = [(-99, 30, "Below 30°F"), (30, 40, "30s"), (40, 50, "40s"), (50, 60, "50s"),
              (60, 70, "60s"), (70, 80, "70s"), (80, 199, "80°F+")]
SINCE = [(12, "under 12 h"), (48, "12–48 h"), (120, "2–5 days"), (float("inf"), "5+ days")]
FEATURES = [("block", [f"{h:02d}" for h in range(0, 24, 2)]), ("light", astro.LIGHTS),
            ("temp", [b[2] for b in TEMP_BANDS]), ("moon", astro.MOON_BUCKETS), ("since", [b for _, b in SINCE])]
# persons: the detector's, or a box the owner said is a person ("Wrong animal?", corrections.py)
PHOTOS_SQL = ("SELECT ts, camera, temp_f, ir, persons + EXISTS (SELECT 1 FROM user_labels u WHERE u.photo_id = "
              "photos.photo_id AND u.counted = 'person') AS persons FROM photos WHERE status = 'done' "
              "AND ts IS NOT NULL ORDER BY ts")
MIN_VISITS = 12          # animal groups with fewer visits get no model
RECENT_DAYS = 14
ACTIVE_GAP_H = 72        # camera hours count as "running" inside stretches with photos at least every 72 h
C = 0.5                  # inverse L2 strength (same as the original scikit-learn model)
GROUPS = {"deer_all": ("Any deer", DEER), "doe": ("Doe", ("doe",)), "buck": ("Buck", ("buck",)),
          "fawn": ("Fawn", ("fawn",)), "deer": (LABELS["deer"], ("deer",))}


def group_defs(labels_present) -> dict[str, tuple[str, tuple[str, ...]]]:
    """Every animal group a forecast is tried for: the deer groups, one per other label seen, and "any". The web
    app's animal selector offers a subset of these keys (web.group_defs), so each option has a forecast or a note."""
    labels_present = set(labels_present)
    groups = dict(GROUPS)
    for lab in sorted(labels_present - set(DEER) - {"none"}):
        groups[lab] = (LABELS.get(lab, lab), (lab,))
    groups["any"] = ("Any animal", tuple(sorted(labels_present - {"none"})))
    return groups


def skip_note(name: str, n: int, reason: str) -> str:
    """Why an animal group got no forecast, in plain words (shown in place of the week's odds)."""
    what = name.lower().removeprefix("any ")
    if reason == "every_hour":
        return (f"No forecast for {what}: a visit started in every hour the cameras were running, so there are no "
                "quiet hours to compare against. The season log still shows every one.")
    return (f"Not enough {what} visits to forecast yet ({n} so far; it takes about {MIN_VISITS}). "
            "The season log still shows every one.")


def temp_band(v):
    if v is None:
        return None
    return next((n for lo, hi, n in TEMP_BANDS if lo <= v < hi), None)


def since_bucket(hours):
    return None if hours is None else next(b for lim, b in SINCE if hours < lim)


def since_people(h, people):
    i = bisect.bisect_right(people, h + timedelta(minutes=59))
    return None if i == 0 else (h - people[i - 1].replace(minute=0, second=0)).total_seconds() / 3600


def heat(ratio):
    """Hot/cold scale shared with the DeerCam report: blue = cold, gray = usual, orange to red = hot."""
    if ratio < 0.67:
        return "cold"
    if ratio < 1.5:
        return "usual"
    if ratio < 2.5:
        return "warm"
    return "hot"


def encode(rows):
    cols = [(f, v) for f, vals in FEATURES for v in vals]
    idx = {c: i for i, c in enumerate(cols)}
    X = np.zeros((len(rows), len(cols)), np.float64)
    for i, r in enumerate(rows):
        for f, _ in FEATURES:
            j = idx.get((f, r.get(f)))
            if j is not None:
                X[i, j] = 1
    return X, cols


def fit_logistic(X, y, c=C, iters=50):
    """L2-regularized logistic regression (intercept not penalized), Newton's method.
    Minimizes sum(logloss) + ||w||^2 / (2c), the same objective as scikit-learn's LogisticRegression(C=c)."""
    n, d = X.shape
    A = np.hstack([X, np.ones((n, 1))])
    w = np.zeros(d + 1)
    reg = np.full(d + 1, 1 / c)
    reg[-1] = 0
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(A @ w)))
        g = A.T @ (p - y) + reg * w
        H = (A * (p * (1 - p))[:, None]).T @ A + np.diag(reg) + 1e-9 * np.eye(d + 1)
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return w[:-1], float(w[-1])


def active_hours(times: list[datetime]) -> list[datetime]:
    if not times:
        return []
    times = sorted(times)
    out, j = [], 0
    h = times[0].replace(minute=0, second=0)
    end = times[-1].replace(minute=0, second=0)
    gap = timedelta(hours=ACTIVE_GAP_H)
    while h <= end:
        while j < len(times) and times[j] < h:
            j += 1
        prev = times[j - 1] if j else None
        nxt = times[j] if j < len(times) else None
        if (prev and h - prev <= gap and nxt and nxt - h <= gap) or (nxt and nxt - h < timedelta(hours=1)):
            out.append(h)
        h += timedelta(hours=1)
    return out


def group_visits(times: list[datetime], gap: timedelta) -> list[datetime]:
    """Start times of runs of photos no more than gap apart."""
    starts, last = [], None
    for t in sorted(times):
        if last is None or t - last > gap:
            starts.append(t)
        last = t
    return starts


def update_weather(con, s):
    """Network: recorded and forecast weather for every location that has cameras. Run by rebuild(), never by
    build(), so building a forecast for a new camera selection on request never waits on the network."""
    pls = places.places(con, s)
    first: dict[str, str] = {}
    for pid, ts in con.execute("SELECT c.property_id, min(p.ts) FROM photos p JOIN cameras c USING (camera) "
                               "WHERE p.status = 'done' AND p.ts IS NOT NULL GROUP BY c.property_id"):
        pt = pls[pid].point if pid in pls else None
        if pt and ts:
            first[pt] = min(first.get(pt, ts), ts)
    today = datetime.now(s.zone).date()
    for pt, ts in first.items():
        weather.update_recorded(con, s, pt, datetime.fromisoformat(ts).date(), today)
        weather.update_forecast(con, s, pt)


def build(con, s, cameras=None, days=7) -> dict:
    """Forecast for a camera selection (None: every camera). One model per animal is fitted on every running hour
    of every property in the selection (more data, shared effects); each property then gets its own hourly odds
    from its own weather and sun times. Photos at different properties are never one visit."""
    zone = s.zone
    now = datetime.now(zone).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    pls = places.places(con, s)
    cp = places.camera_props(con)
    sel = set(cp) if cameras is None else set(cameras) & set(cp)
    names = {r[0]: r[1] for r in con.execute("SELECT camera, name FROM cameras")}
    base = {"built_at": db.now_local(zone), "api_version": 1, "animals": {}, "skipped": {}, "hours": [], "properties": [],
            "selection": {"all": cameras is None, "cameras": sorted(sel),
                          "properties": sorted({cp[c] for c in sel})},
            "notes": ["Forecast only. Shooting hours shown are approximate (sunrise-30 min to sunset+30 min): "
                      "check your state's regulations."]}
    photos = [r for r in con.execute(PHOTOS_SQL) if r["camera"] in sel]
    if not photos:
        base["status"] = "no_data"
        return base
    P = [(db.parse_ts(r["ts"]), r) for r in photos]
    base["data_as_of"] = P[-1][0].strftime(ISO)
    sightings = [r for r in con.execute("SELECT ts, camera, label FROM sightings") if r["camera"] in sel]
    refills = defaultdict(list)
    for ts, pid in con.execute("SELECT ts, property_id FROM refills"):
        refills[pid].append(datetime.fromisoformat(ts))
    feeders = {r["property_id"]: r for r in con.execute("SELECT property_id, enabled, since FROM feeders")}
    gap = timedelta(minutes=s.visit_gap_minutes)

    blocks = []        # one per property in the selection that has running hours
    for pid in sorted({cp[c] for c in sel}):
        pl = pls[pid]
        Pp = [(t, r) for t, r in P if cp[r["camera"]] == pid]
        cams = sorted({r["camera"] for _, r in Pp})
        act = sorted(set().union(*(active_hours([t for t, r in Pp if r["camera"] == c]) for c in cams)))
        if not act:
            continue
        rec, fc = weather.recorded(con, pl.point), weather.forecast(con, pl.point)
        cam_temp = defaultdict(list)
        for t, r in Pp:
            if r["temp_f"] is not None:
                cam_temp[t.replace(minute=0, second=0)].append(r["temp_f"])
        trips, last = [], None
        for t, r in Pp:
            if r["persons"]:
                if last is None or t - last >= timedelta(hours=1):
                    trips.append(t)
                last = t
        people = sorted(set(trips) | set(refills.get(pid, [])))

        def row(h, wx, pl=pl, cam_temp=cam_temp, people=people):
            w = wx.get(h)
            temp = w["temp_f"] if w and w.get("temp_f") is not None else (
                float(np.median(cam_temp[h])) if cam_temp.get(h) else None)
            return {"block": f"{(h.hour // 2) * 2:02d}",
                    "light": astro.light(h + timedelta(minutes=30), pl.lat, pl.lon, zone, not (6 <= h.hour < 18)),
                    "temp": temp_band(temp), "moon": astro.moon_bucket(h.date()),
                    "since": since_bucket(since_people(h, people))}

        rows = [row(h, rec) for h in act]
        fut = sorted(h for h in fc if now <= h < now + timedelta(days=days))
        frows = [row(h, fc) for h in fut]
        Xf, cols = encode(frows)
        # An automatic feeder keeps feed out: from its start date, use the average effect of the fed periods
        # ("since people were there" under 5 days) instead of counting from the last visit. Same rule as DeerCam.
        fr = feeders.get(pid)
        auto = datetime.fromisoformat(fr["since"]) if fr and fr["enabled"] and fr["since"] else None
        if auto is not None and fut:
            since_cols = [cols.index(("since", b)) for _, b in SINCE]
            fed_cols = [cols.index(("since", b)) for _, b in SINCE[:-1]]
            for i, h in enumerate(fut):
                if h >= auto:
                    Xf[i, since_cols] = 0
                    Xf[i, fed_cols] = 1 / len(fed_cols)
        act_days = sorted({h.date() for h in act})
        blocks.append({"pl": pl, "cams": cams, "act": act, "rows": rows, "rec": rec, "fc": fc, "fut": fut,
                       "frows": frows, "Xf": Xf, "auto": auto, "act_days": act_days,
                       "shoot": [astro.shooting_light(h, pl.lat, pl.lon, zone) for h in act],
                       "fshoot": [astro.shooting_light(h, pl.lat, pl.lon, zone) for h in fut],
                       "sightings": [(db.parse_ts(r["ts"]), r["label"]) for r in sightings if cp[r["camera"]] == pid]})
    if not blocks:
        base["status"] = "no_data"
        return base

    rows = [r for b in blocks for r in b["rows"]]
    X, cols = encode(rows)
    shoot = np.array([x for b in blocks for x in b["shoot"]])
    # visits a day, as the season log counts them: every visit in the selection over the calendar days the cameras
    # ran (one day with two properties' cameras on is one day, not two)
    cal_days = sorted(set().union(*(b["act_days"] for b in blocks)))
    recent_cal = set(cal_days[-RECENT_DAYS:])

    labels_present = {r["label"] for r in sightings}
    groups = group_defs(labels_present)
    per_prop = [{} for _ in blocks]
    for g, (name, labs) in groups.items():
        ys, n_all, n_late = [], 0, 0
        for b in blocks:
            times = [t for t, lab in b["sightings"] if lab in labs]
            starts = Counter(t.replace(minute=0, second=0) for t in group_visits(times, gap))
            ys += [1.0 if starts.get(h) else 0.0 for h in b["act"]]
            on = set(b["act"])
            n_all += sum(c for h, c in starts.items() if h in on)
            n_late += sum(c for h, c in starts.items() if h in on and h.date() in recent_cal)
        y = np.array(ys)
        n = int(y.sum())
        if n < MIN_VISITS or n == len(y):
            reason = "few_visits" if n < MIN_VISITS else "every_hour"
            base["skipped"][g] = {"name": name, "n_visits": n, "reason": reason, "note": skip_note(name, n, reason)}
            continue
        w, b0 = fit_logistic(X, y)
        p_hist = 1 / (1 + np.exp(-(X @ w + b0)))
        usual = float(p_hist[shoot].mean()) if shoot.any() else float(p_hist.mean())
        seen = {f: Counter(r.get(f) for r in rows) for f, _ in FEATURES}
        effects = {}
        for f, vals in FEATURES:
            ok = [(v, w[cols.index((f, v))]) for v in vals if seen[f].get(v, 0) >= 24]
            if len(ok) >= 2:
                m = np.mean([c for _, c in ok])
                effects[f] = [{"value": v, "x": round(math.exp(c - m), 2), "hours": seen[f][v]} for v, c in ok]
        all_windows = []
        for i, b in enumerate(blocks):
            pf = 1 / (1 + np.exp(-(b["Xf"] @ w + b0))) if b["fut"] else np.array([])
            win = windows(b["fut"], pf, b["fshoot"])
            for x in win:
                x.update(property_id=b["pl"].property_id, property=b["pl"].name)
            all_windows += win
            per_prop[i][g] = {"hours": [{"ts": h.strftime(ISO), "p": round(float(p), 4),
                                         "heat": heat(float(p) / usual if usual else 1.0)}
                                        for h, p in zip(b["fut"], pf)],
                              "windows": win}
        base["animals"][g] = {
            "name": name, "n_visits": n, "usual": round(usual, 4),
            "visits": n_all,
            "season_per_day": round(n_all / max(1, len(cal_days)), 2),
            "recent_per_day": round(n_late / max(1, len(recent_cal)), 2),
            "effects": effects,
            # best sits across every property in the selection, each naming its property
            "windows": sorted(all_windows, key=lambda x: -x["p"])[:5],
        }
    for i, b in enumerate(blocks):
        pl, fc = b["pl"], b["fc"]
        notes = []
        if b["auto"] is not None:
            notes.append(f"Automatic feeder in since {b['auto']:%Y-%m-%d}: the forecast assumes feed is always out.")
        if not b["fut"]:
            notes.append("No weather forecast available (no location set, or the weather fetch failed).")
        base["properties"].append({
            "property_id": pl.property_id, "name": pl.name, "location_set": pl.has_location,
            "cameras": [{"camera": c, "name": names.get(c, c)} for c in b["cams"]],
            "fit_hours": len(b["act"]), "fit_days": len(b["act_days"]),
            "weather_hours_used": len(set(b["act"]) & set(b["rec"])), "notes": notes,
            "hours": [{"ts": h.strftime(ISO), "light": r["light"], "shooting_light": sh,
                       "temp_f": fc[h].get("temp_f"), "wind_mph": fc[h].get("wind_mph"),
                       "precip_in": fc[h].get("precip_in"), "cloud_pct": fc[h].get("cloud_pct"),
                       "pressure_inhg": None if fc[h].get("pressure_hpa") is None
                       else round(fc[h]["pressure_hpa"] * 0.02953, 2),
                       "moon": astro.moon_phase(h.date())}
                      for h, r, sh in zip(b["fut"], b["frows"], b["fshoot"])],
            "animals": per_prop[i]})
    # The top-level hours and each animal's hours are for the first property (the only one, usually): older
    # clients keep working. properties[] has every property's.
    first = base["properties"][0]
    base["hours"] = first["hours"]
    for g, a in base["animals"].items():
        a["hours"] = first["animals"][g]["hours"]
    base["notes"] += [n for p in base["properties"] for n in p["notes"]
                      if len(base["properties"]) == 1 or not n.startswith("No weather")]
    base.update(status="ok" if base["animals"] else "not_enough_visits",
                # calendar days with a camera running anywhere: each property's days added up would say "191
                # days" for a 61-day season at three properties (properties[] keeps each one's own)
                fit_hours=sum(p["fit_hours"] for p in base["properties"]),
                fit_days=len(set().union(*(b["act_days"] for b in blocks))),
                weather_hours_used=sum(p["weather_hours_used"] for p in base["properties"]))
    return base


def windows(hours, p, shoot, width=2, top=5):
    """Best non-overlapping width-hour windows in shooting light, by P(at least one visit)."""
    cands = []
    for i in range(len(hours) - width + 1):
        if hours[i + width - 1] - hours[i] != timedelta(hours=width - 1) or not all(shoot[i:i + width]):
            continue
        cands.append((1 - float(np.prod(1 - p[i:i + width])), i))
    cands.sort(reverse=True)
    used, out = set(), []
    for pw, i in cands:
        if any(j in used for j in range(i - width + 1, i + width)):
            continue
        used.update(range(i, i + width))
        out.append({"start": hours[i].strftime(ISO), "end": (hours[i] + timedelta(hours=width)).strftime(ISO),
                    "p": round(pw, 4)})
        if len(out) >= top:
            break
    return out




def _store(con, key: str, payload: dict):
    con.execute("INSERT INTO forecasts (selection, built_at, data_as_of, payload) VALUES (?, ?, ?, ?)",
                (key, payload["built_at"], payload.get("data_as_of"), json.dumps(payload)))


def rebuild(con, s) -> dict:
    """Fetch weather, then build the every-camera forecast and one per property. Other selections are built when
    first asked for (get) and kept until the next rebuild."""
    update_weather(con, s)
    payload = build(con, s)
    props = {}
    for cam, pid in places.camera_props(con).items():
        props.setdefault(pid, []).append(cam)
    extra = [build(con, s, cams) for cams in props.values()] if len(props) > 1 else []
    with con:
        con.execute("DELETE FROM forecasts")
        _store(con, "", payload)
        for p in extra:
            _store(con, places.selection_key(p["selection"]["cameras"]), p)
    return payload


def get(con, s, cameras=None) -> dict | None:
    """The forecast for a camera selection (None: every camera). None until the first rebuild has run."""
    key = places.selection_key(cameras)
    r = con.execute("SELECT payload FROM forecasts WHERE selection = ? ORDER BY forecast_id DESC LIMIT 1",
                    (key,)).fetchone()
    if r:
        return json.loads(r[0])
    if latest(con) is None:
        return None
    payload = build(con, s, cameras)
    with con:
        _store(con, key, payload)
    return payload


def latest(con) -> dict | None:
    r = con.execute("SELECT payload FROM forecasts WHERE selection = '' ORDER BY forecast_id DESC LIMIT 1").fetchone()
    return json.loads(r[0]) if r else None
