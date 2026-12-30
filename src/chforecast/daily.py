"""The chance of at least one visit in a day: in shooting light, and in all 24 hours (docs/forecast-math.md, "The chance for
a day").

It can't be worked out from the hourly chances: visits come in runs, so multiplying hours as if each were separate says
far too much. It's its own small model: the share of watched days with a visit, recent days counting more (a day HALF
days ago counts half), leaning on the whole season's share while there are few. Every day after the first WARM ones is
predicted from the days before it only, and set against what happened; where the plain season share did better, that's
what is used (method). Only days a camera ran through all of the hours count.
"""
from __future__ import annotations

import numpy as np

from . import odds

HALF, LEAN = 14.0, 3.0         # days; the season's share counts as this many days
WARM, MIN_DAYS = 21, 14        # days before the first prediction; days before there's a number at all
MIN_TESTED = 14                # predictions before the check decides anything
STALE_DAYS = odds.STALE_DAYS
KINDS = ("daylight", "all_day")
WORDS = {"daylight": "in shooting light", "all_day": "at any hour"}


def days_of(h: odds.History, kind: str) -> list[tuple]:
    """[(day, a visit started in it)] for every day a camera ran through all its hours of that kind."""
    out = []
    for d in sorted(h.hours):
        lit = (0.0, 1440.0) if kind == "all_day" else h.light_of(d)
        if lit is None:
            continue
        a, b = lit
        if set(range(int(a // 60), min(24, int(-(-b // 60))))) <= set().union(*h.hours[d].values()):
            out.append((d, any(a <= t.hour * 60 + t.minute + t.second / 60 < b for t in h.starts.get(d, ()))))
    return out


def chance(age, y, recent: bool = True) -> tuple[float, float]:
    """(the chance, how many days' worth of evidence it rests on) from days age old and whether each had a visit."""
    y = np.asarray(y, float)
    if not recent:
        return float((y.sum() + 0.5) / (len(y) + 1)), float(len(y))
    w = 0.5 ** (np.asarray(age, float) / HALF)
    base = (y.sum() + 0.5) / (len(y) + 1)
    return float((w @ y + LEAN * base) / (w.sum() + LEAN)), float(w.sum() ** 2 / (w @ w) + LEAN)


def check(days: list[tuple]) -> dict:
    """Each day after the first WARM predicted from the ones before it: the Brier score of both ways, said and seen."""
    said, flat, seen = [], [], []
    for i, (d, hit) in enumerate(days):
        if i < WARM:
            continue
        age, y = [(d - x).days for x, _ in days[:i]], [v for _, v in days[:i]]
        said.append(chance(age, y)[0])
        flat.append(chance(age, y, False)[0])
        seen.append(float(hit))
    n = len(seen)
    if not n:
        return {"tested_days": 0, "method": "recent", "brier": None, "season_brier": None, "said": None, "seen": None}
    p, q, t = map(np.array, (said, flat, seen))
    a, b = float(np.mean((p - t) ** 2)), float(np.mean((q - t) ** 2))
    way = "season" if n >= MIN_TESTED and b < a else "recent"
    return {"tested_days": n, "method": way, "brier": round(a, 4), "season_brier": round(b, 4),
            "said": round(float((q if way == "season" else p).mean()), 3), "seen": round(float(t.mean()), 3)}


def one(h: odds.History, kind: str, today, g: str, name: str) -> dict | None:
    days = days_of(h, kind)
    if len(days) < MIN_DAYS or h.through is None or (today - h.through).days > STALE_DAYS:
        return None
    c = check(days)
    p, n = chance([(today - d).days for d, _ in days], [v for _, v in days], c["method"] == "recent")
    low, high = odds.outside(p * n, n)
    last = days[-odds.STRETCH:]
    hits = sum(v for _, v in last)
    return {"pct": max(1, min(99, round(100 * p))), "low": low, "high": high, "hits": hits, "days": len(last), "season_hits": sum(v for _, v in days),
            "season_days": len(days), "check": c,
            "basis": f"{odds.who(g, name)} came {WORDS[kind]} on {hits} of the last {len(last)} days a camera ran all of it."}


def build(h: odds.History, pl, today, g: str, name: str) -> dict:
    out = {}
    for k in KINDS:
        x = one(h, k, today, g, name)
        out[k] = x and {**x, "property_id": pl.property_id, "property": pl.name}
    return out


def combine(lists: list[dict]) -> dict:
    """Several properties: each kind at the property where it's likeliest (named)."""
    return {k: max((x[k] for x in lists if x[k]), key=lambda x: x["pct"], default=None) for k in KINDS}
