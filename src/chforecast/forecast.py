"""Hunting forecast: per-animal model of P(a visit starts in a given hour), applied to the weather forecast.

Fitted on every hour the main camera was running (visits and misses). Features are kept small on purpose: a
Nov-to-Dec 2026 backtest on the original archive showed pressure, wind, rain, cloud and weekday added noise,
not skill. Features: 2-hour time block, light, air temperature band, moon, and time since people were last
at the spot (person detections plus logged refills; a stand-in for feed refills).
"""
from __future__ import annotations

import bisect
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import numpy as np

from . import astro, db, weather
from .models import DEER, LABELS

ISO = "%Y-%m-%dT%H:%M:%S"
TEMP_BANDS = [(-99, 30, "Below 30°F"), (30, 40, "30s"), (40, 50, "40s"), (50, 60, "50s"),
              (60, 70, "60s"), (70, 80, "70s"), (80, 199, "80°F+")]
SINCE = [(12, "under 12 h"), (48, "12–48 h"), (120, "2–5 days"), (float("inf"), "5+ days")]
FEATURES = [("block", [f"{h:02d}" for h in range(0, 24, 2)]), ("light", astro.LIGHTS),
            ("temp", [b[2] for b in TEMP_BANDS]), ("moon", astro.MOON_BUCKETS), ("since", [b for _, b in SINCE])]
MIN_VISITS = 12          # animal groups with fewer visits get no model
RECENT_DAYS = 14
ACTIVE_GAP_H = 72        # camera hours count as "running" inside stretches with photos at least every 72 h
C = 0.5                  # inverse L2 strength (same as the original scikit-learn model)
GROUPS = {"deer_all": ("Any deer", DEER), "doe": ("Doe", ("doe",)), "buck": ("Buck", ("buck",)),
          "fawn": ("Fawn", ("fawn",))}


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


def build(con, s, days=7) -> dict:
    zone = s.zone
    now = datetime.now(zone).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    photos = con.execute("SELECT ts, camera, temp_f, ir, persons FROM photos WHERE status = 'done' AND ts IS NOT NULL "
                         "ORDER BY ts").fetchall()
    base = {"built_at": db.now_local(zone), "api_version": 1, "animals": {}, "hours": [],
            "notes": ["Forecast only. Shooting hours shown are approximate (sunrise-30 min to sunset+30 min): "
                      "check your state's regulations."]}
    if not photos:
        base["status"] = "no_data"
        return base
    P = [(datetime.strptime(r["ts"], ISO), r) for r in photos]
    base["data_as_of"] = P[-1][0].strftime(ISO)

    sightings = con.execute("SELECT ts, camera, label FROM sightings").fetchall()
    by_cam = Counter(r["camera"] for r in sightings)
    main = by_cam.most_common(1)[0][0] if by_cam else Counter(r["camera"] for _, r in P).most_common(1)[0][0]
    act = active_hours([t for t, r in P if r["camera"] == main])
    if not act:
        base["status"] = "no_data"
        return base

    # weather and per-hour conditions
    weather.update_recorded(con, s, act[0].date(), now.date())
    weather.update_forecast(con, s)
    rec, fc = weather.recorded(con), weather.forecast(con)
    cam_temp = defaultdict(list)
    for t, r in P:
        if r["temp_f"] is not None:
            cam_temp[t.replace(minute=0, second=0)].append(r["temp_f"])

    def hour_temp(h, wx):
        w = wx.get(h)
        if w and w.get("temp_f") is not None:
            return w["temp_f"]
        v = cam_temp.get(h)
        return float(np.median(v)) if v else None

    people_trips, last = [], None
    for t, r in P:
        if r["persons"]:
            if last is None or t - last >= timedelta(hours=1):
                people_trips.append(t)
            last = t
    refills = [datetime.fromisoformat(r[0]) for r in con.execute("SELECT ts FROM refills")]
    people = sorted(set(people_trips) | set(refills))

    def row(h, wx):
        return {"block": f"{(h.hour // 2) * 2:02d}",
                "light": astro.light(h + timedelta(minutes=30), s.lat, s.lon, zone, not (6 <= h.hour < 18)),
                "temp": temp_band(hour_temp(h, wx)), "moon": astro.moon_bucket(h.date()),
                "since": since_bucket(since_people(h, people))}

    rows = [row(h, rec) for h in act]
    X, cols = encode(rows)
    fut = sorted(h for h in fc if now <= h < now + timedelta(days=days))
    frows = [row(h, fc) for h in fut]
    Xf, _ = encode(frows)
    # An automatic feeder keeps feed out: from its start date, use the average effect of the fed periods
    # ("since people were there" under 5 days) instead of counting from the last visit. Same rule as DeerCam.
    fr = con.execute("SELECT enabled, since FROM feeder WHERE id = 1").fetchone()
    auto = datetime.fromisoformat(fr["since"]) if fr and fr["enabled"] and fr["since"] else None
    if auto is not None and len(fut):
        since_cols = [cols.index(("since", b)) for _, b in SINCE]
        fed_cols = [cols.index(("since", b)) for _, b in SINCE[:-1]]
        for i, h in enumerate(fut):
            if h >= auto:
                Xf[i, since_cols] = 0
                Xf[i, fed_cols] = 1 / len(fed_cols)
    shoot = np.array([astro.shooting_light(h, s.lat, s.lon, zone) for h in act])
    fshoot = [astro.shooting_light(h, s.lat, s.lon, zone) for h in fut]
    act_days = sorted({h.date() for h in act})
    recent_days = set(act_days[-RECENT_DAYS:])
    recent = np.array([h.date() in recent_days for h in act])
    gap = timedelta(minutes=s.visit_gap_minutes)

    labels_present = {r["label"] for r in sightings}
    groups = dict(GROUPS)
    for lab in sorted(labels_present - set(DEER) - {"none"}):
        groups[lab] = (LABELS.get(lab, lab), (lab,))
    groups["any"] = ("Any animal", tuple(labels_present - {"none"}))
    act_set = set(act)
    for g, (name, labs) in groups.items():
        times = [datetime.strptime(r["ts"], ISO) for r in sightings if r["label"] in labs and r["camera"] == main]
        starts = Counter(t.replace(minute=0, second=0) for t in group_visits(times, gap))
        y = np.array([1.0 if starts.get(h) else 0.0 for h in act])
        n = int(y.sum())
        if n < MIN_VISITS or n == len(y):
            continue
        w, b = fit_logistic(X, y)
        p_hist = 1 / (1 + np.exp(-(X @ w + b)))
        pf = 1 / (1 + np.exp(-(Xf @ w + b))) if len(fut) else np.array([])
        usual = float(p_hist[shoot].mean()) if shoot.any() else float(p_hist.mean())
        seen = {f: Counter(r.get(f) for r in rows) for f, _ in FEATURES}
        effects = {}
        for f, vals in FEATURES:
            ok = [(v, w[cols.index((f, v))]) for v in vals if seen[f].get(v, 0) >= 24]
            if len(ok) >= 2:
                m = np.mean([c for _, c in ok])
                effects[f] = [{"value": v, "x": round(math.exp(c - m), 2), "hours": seen[f][v]} for v, c in ok]
        base["animals"][g] = {
            "name": name, "n_visits": n, "usual": round(usual, 4),
            "season_per_day": round(n / max(1, len(act_days)), 2),
            "recent_per_day": round(float(y[recent].sum()) / max(1, len(recent_days)), 2),
            "effects": effects,
            "hours": [{"ts": h.strftime(ISO), "p": round(float(p), 4),
                       "heat": heat(float(p) / usual if usual else 1.0)} for h, p in zip(fut, pf)],
            "windows": windows(fut, pf, fshoot),
        }
    base["hours"] = [{"ts": h.strftime(ISO), "light": r["light"], "shooting_light": sh,
                      "temp_f": fc[h].get("temp_f"), "wind_mph": fc[h].get("wind_mph"),
                      "precip_in": fc[h].get("precip_in"), "cloud_pct": fc[h].get("cloud_pct"),
                      "pressure_inhg": None if fc[h].get("pressure_hpa") is None
                      else round(fc[h]["pressure_hpa"] * 0.02953, 2),
                      "moon": astro.moon_phase(h.date())}
                     for h, r, sh in zip(fut, frows, fshoot)]
    base.update(status="ok" if base["animals"] else "not_enough_visits", fit_camera=main,
                fit_hours=len(act), fit_days=len(act_days), weather_hours_used=len(act_set & set(rec)))
    if auto is not None:
        base["notes"].append(f"Automatic feeder in since {auto:%Y-%m-%d}: the forecast assumes feed is always out.")
    if not fut:
        base["notes"].append("No weather forecast available (no location set, or the weather fetch failed).")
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


def rebuild(con, s) -> dict:
    payload = build(con, s)
    with con:
        con.execute("INSERT INTO forecasts (built_at, data_as_of, payload) VALUES (?, ?, ?)",
                    (payload["built_at"], payload.get("data_as_of"), json.dumps(payload)))
        con.execute("DELETE FROM forecasts WHERE forecast_id NOT IN "
                    "(SELECT forecast_id FROM forecasts ORDER BY forecast_id DESC LIMIT 5)")
    return payload


def latest(con) -> dict | None:
    r = con.execute("SELECT payload FROM forecasts ORDER BY forecast_id DESC LIMIT 1").fetchone()
    return json.loads(r[0]) if r else None
