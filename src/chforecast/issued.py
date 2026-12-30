"""The forecasts as they were given, kept to be checked later against the photos (docs/forecast-math.md, "Checked against
what was said").

A backtest predicts days that are already known. This is the honest version: each evening's last forecast for the next day is
kept (table issued), and once a camera has watched that day, it's scored. Kept on this server only, KEEP_DAYS long.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timedelta

import numpy as np

KEEP_DAYS = 400
MIN_DAYS = 7              # scored days before the score is shown as one
BINS = (0, .1, .2, .3, .5, 1.01)


def keep(con, rows: list[dict], today: date, made_at: str) -> None:
    """Keep the forecast for tomorrow: the last one built today wins. In the caller's transaction."""
    day = (today + timedelta(days=1)).isoformat()
    for r in rows:
        con.execute("INSERT INTO issued (property_id, animal, date, made_at, model, day_pct, hours) VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(property_id, animal, date) DO UPDATE SET made_at = excluded.made_at, model = excluded.model, "
                    "day_pct = excluded.day_pct, hours = excluded.hours",
                    (r["property_id"], r["animal"], day, made_at, r["model"], r["day_pct"],
                     json.dumps([[h.hour, round(p, 4)] for h, p in r["hours"] if h.date().isoformat() == day])))
    con.execute("DELETE FROM issued WHERE date < ?", ((today - timedelta(days=KEEP_DAYS)).isoformat(),))


def score(con, blocks, groups: dict, starts_of, days_of) -> dict:
    """animal -> how the kept forecasts did, on the shooting-light hours a camera watched. blocks: fcmodel.gather;
    starts_of(block, labels): the hours a visit started in, as a set; days_of(block, labels): {day: it had a visit in
    shooting light}, the days a camera ran through all of it."""
    by = {b.pl.property_id: b for b in blocks}
    lit = {pid: {h for h, sh in zip(b.act, b.shoot) if sh and (b.until is None or h <= b.until)} for pid, b in by.items()}
    got, cache = defaultdict(lambda: {"p": [], "y": [], "days": set(), "dp": [], "dy": [], "weeks": {}}), {}
    for r in con.execute("SELECT property_id, animal, date, day_pct, hours FROM issued ORDER BY date"):
        pid, g = r["property_id"], r["animal"]
        if pid not in by or g not in groups:
            continue
        try:
            d, hours = date.fromisoformat(r["date"]), [(int(h), float(p)) for h, p in json.loads(r["hours"])]
            day_pct = None if r["day_pct"] is None else float(r["day_pct"]) / 100
        except (ValueError, TypeError, OverflowError):
            continue
        if (pid, g) not in cache:
            cache[pid, g] = starts_of(by[pid], groups[g][1]), days_of(by[pid], groups[g][1])
        (on, hit), x = cache[pid, g], got[g]
        if day_pct is not None and 0 <= day_pct <= 1 and d in hit and (by[pid].until is None or d < by[pid].until.date()):
            x["dp"].append(day_pct)
            x["dy"].append(float(hit[d]))
        at = [(datetime(d.year, d.month, d.day, h), p) for h, p in hours if 0 <= h < 24 and 0 <= p <= 1]
        mine = [(t, p) for t, p in at if t in lit[pid]]
        if not mine:
            continue
        x["days"].add((pid, r["date"]))
        x["p"] += [p for _, p in mine]
        x["y"] += [float(t in on) for t, _ in mine]
        week = x["weeks"].setdefault((d - timedelta(days=d.weekday())).isoformat(), [0.0, 0.0, 0])
        week[0] += sum(p for _, p in mine)
        week[1] += sum(t in on for t, _ in mine)
        week[2] += len(mine)
    return {g: _sum(x) for g, x in got.items() if x["p"]}


def _sum(x) -> dict:
    p, y = np.array(x["p"]), np.array(x["y"])
    base = float(y.mean())
    b, b0 = float(np.mean((p - y) ** 2)), float(np.mean((base - y) ** 2))
    bins = []
    for lo, hi in zip(BINS, BINS[1:]):
        k = (p >= lo) & (p < hi)
        if k.any():
            bins.append({"from": lo, "to": min(hi, 1.0), "n": int(k.sum()), "said": round(float(p[k].mean()), 4), "seen": round(float(y[k].mean()), 4)})
    return {"weekly": [{"start": w, "said": round(a / n, 4), "seen": round(b / n, 4), "hours": n} for w, (a, b, n) in sorted(x["weeks"].items())],
            "days": len(x["days"]), "hours": len(p), "enough": len(x["days"]) >= MIN_DAYS, "said": round(float(p.mean()), 4), "seen": round(base, 4),
            "brier": round(b, 5), "usual_brier": round(b0, 5), "calibration": bins,
            "day": {"n": len(x["dp"]), "said": round(float(np.mean(x["dp"])), 3), "seen": round(float(np.mean(x["dy"])), 3)} if x["dp"] else None}
