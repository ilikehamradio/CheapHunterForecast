"""The chance of at least one animal on camera in each hour, as a range, for the "Hour by hour" card (docs/forecast-math.md,
"Hour by hour").

Two ways to say it, and the self-check decides which: the forecast's own model, asked whether one was there at all in the hour (not
whether a new visit began), or simply how often that hour of the day had one lately. The model is used only where it did
better on weeks it hadn't seen; else history is, the simpler of the two. The range comes from how much the chance moved from week to week
at the same time of day (luck taken out), and it's never narrower than the few hours the number rests on allow.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np

from . import fcmodel as M, odds

HALF = 21.0                         # days: an hour this old counts half
LEAN = 6.0                          # the whole day's share counts as this many hours
NEAR = 0.5                          # the hour before and the hour after count this much
MIN_HOURS, MIN_HITS, MIN_DAYS = 72, 5, 7        # watched hours, hours with one, and days before there's a number at all
PART = 4                            # hours: a week's misses are taken by stretches of the day this long
MIN_CELL = 10                       # hours in a stretch before its miss counts
MIN_WEEKS = 4                       # past weeks before the range comes from them
Z80 = 1.2816                        # a range that holds 8 times out of 10
RUNS = 2.0                          # hours of one spell aren't separate evidence: so many count as one
OUTCOME = "at least one on camera in the hour"


def by_clock(times, y, now: datetime, half: float | None = HALF) -> tuple[np.ndarray, np.ndarray]:
    """(the share of each clock hour that had one, how many hours' worth of evidence each rests on), recent days counting more."""
    y = np.asarray(y, float)
    wt = M.recency(times, now, half)
    wt = np.ones(len(y)) if wt is None else wt
    h = np.array([t.hour for t in times], int)
    flat = float((wt @ y + 0.5) / (wt.sum() + 1)) if len(y) else 0.0
    p, n = np.zeros(24), np.zeros(24)
    for c in range(24):
        w = wt * np.where(h == c, 1.0, np.where((h - c) % 24 == 1, NEAR, np.where((c - h) % 24 == 1, NEAR, 0.0)))
        p[c] = (w @ y + LEAN * flat) / (w.sum() + LEAN)
        n[c] = (w.sum() ** 2 / (w @ w) if w.any() else 0.0) / RUNS + LEAN / 2
    return p, n


def cells(p, y, hours) -> list[tuple[float, float, float]]:
    """One week by stretches of the day: (hours with one, how many were expected, what luck alone moves that by, as a variance)."""
    out = []
    for a in range(0, 24, PART):
        m = (hours >= a) & (hours < a + PART)
        if m.sum() >= MIN_CELL:
            out.append((float(y[m].sum()), float(p[m].sum()), float(np.sum(p[m] * (1 - p[m])))))
    return out


def between(weeks: list[list[tuple]]) -> float | None:
    """How much the chance itself moves from week to week, as a standard deviation on the log-odds scale: the misses of past weeks less
    what luck alone would do with that few hours (the usual random-effects estimate, a week's stretch of the day as the block)."""
    if len(weeks) < MIN_WEEKS:
        return None
    e = np.array([c for w in weeks for c in w])
    return float(np.sqrt(max(0.0, np.sum((e[:, 0] - e[:, 1]) ** 2 - e[:, 2]) / max(np.sum(e[:, 2] ** 2), 1e-9))))


def inside(cell, sd: float) -> bool:
    """Whether what came fits the range: no further off than the range and the luck of so few hours allow, 8 times out of 10."""
    seen, said, var = cell
    return abs(seen - said) <= Z80 * float(np.sqrt(var + var ** 2 * sd ** 2)) + 0.5


def widen(p, sd):
    z = M.logit(p)
    return M.sigmoid(z - Z80 * sd), M.sigmoid(z + Z80 * sd)


def check(flat, g: str, fl) -> dict | None:
    """Both ways on the same past weeks, each from the hours before it: which did better, the range the misses give, and how
    often a stretch of a week landed inside the range drawn from the weeks before it. g: the group's "was one there" key."""
    from . import selfcheck
    T, P, _R, _S, Y, _PR = flat
    y, pid, at = Y[g], np.array(P), np.array(T, dtype="datetime64[s]")
    history = []
    err, got, held = [], {"model": [], "history": []}, {"model": [0, 0], "history": [0, 0]}
    for f in fl:
        te, old = f["te"], at < np.datetime64(f["cut"], "s")
        hist = np.zeros(len(te))
        for q in set(P):
            k = np.flatnonzero(old & (pid == q))
            hist[pid[te] == q] = by_clock([T[i] for i in k], y[k], f["cut"])[0][[T[i].hour for i in te[pid[te] == q]]]
        yt, hr = y[te], np.array([T[i].hour for i in te])
        history.append(dict(f, pc=hist))
        err.append((np.sum((f["pc"] - yt) ** 2), np.sum((hist - yt) ** 2)))
        for way, p in (("model", f["pc"]), ("history", hist)):
            sd = between(got[way])
            now = cells(p, yt, hr)
            if sd is not None:
                held[way][0] += sum(inside(x, sd) for x in now)
                held[way][1] += len(now)
            if now:
                got[way].append(now)
    if not err:
        return None
    less, low, better = selfcheck.week_cut(err)
    way = "model" if less >= selfcheck.MARGIN and low > 0 else "history"
    sd, n = between(got[way]), sum(len(f["te"]) for f in fl)
    a, b = np.array(err).sum(0) / n
    return {"skill": selfcheck.honest([{"fl": fl if way == "model" else history}], y),
            "source": way, "sd": None if sd is None else round(sd, 4), "held": held[way][0], "of": held[way][1], "weeks": len(fl),
            "model_brier": round(float(a), 5), "history_brier": round(float(b), 5), "better_weeks": better}


def build(b, seen: set, future: list[datetime], p_model, chk: dict | None) -> dict | None:
    """The hours of the coming week at property b (fcmodel.Prop): seen, the hours with one; p_model, the model's chance for each
    future hour (None: no model). None: too little to say anything."""
    hours = [h for h in b.act if b.until is None or h <= b.until]
    y = np.array([h in seen for h in hours], float)
    days = len({h.date() for h in hours})
    if len(hours) < MIN_HOURS or y.sum() < MIN_HITS or days < MIN_DAYS or not future:
        return None
    end = hours[-1]
    lately, n = by_clock(hours, y, end)
    usual, _ = by_clock(hours, y, end, None)
    model = p_model is not None and chk is not None and chk["source"] == "model"
    sd = chk["sd"] if chk else None
    out = []
    for i, h in enumerate(future):
        p = float(p_model[i]) if model else float(lately[h.hour])
        lo, hi = odds.outside(p * n[h.hour], n[h.hour])
        if sd is not None:
            a, z = widen(p, sd)
            lo, hi = min(lo, round(100 * float(a))), max(hi, round(100 * float(z)))
        pct = max(1, min(99, round(100 * p)))
        out.append({"ts": h.strftime("%Y-%m-%dT%H:%M:%S"), "pct": pct, "low": max(0, min(lo, pct)), "high": min(100, max(hi, pct)), "usual": round(100 * float(usual[h.hour]))})
    since = max((t for t, _ in b.changes), default=hours[0])
    return {"current_days": len({h.date() for h in hours if h >= since}), "outcome": OUTCOME, "source": "model" if model else "history",
            "source_text": "From the forecast’s model, which came closer than plain history on past weeks." if model
            else "From your history: how often each hour had one lately. It’s the same for each day.",
            "hours": out, "usual_days": days, "held": {"held": chk["held"], "of": chk["of"]} if chk and chk["of"] else None}


GOOD, FAIR, LIMITED = "good", "fair", "limited"


def confidence(gm: dict, h: dict, changed: bool, stale_days: float, pending: bool) -> tuple[str, list[str]]:
    """How much to trust the hours, in a word, and why. gm: the animal's check (selfcheck); changed: something changed what the
    cameras see lately; stale_days: days since the last hour watched."""
    why = []
    check = gm.get("hourly") or {}
    skill = (check.get("skill") or {}) if check.get("source") == h["source"] else {}
    weeks = skill.get("weeks", 0)
    if changed:
        why.append("Something changed at your cameras in the last 2 weeks.")
    if (gm.get("drift") or {}).get("state") == "drifting":
        why.append(gm["drift"]["text"])
    if stale_days > 7:
        why.append(f"The newest watched hour is {round(stale_days)} days old.")
    if h["usual_days"] < 28:
        why.append(f"Only {h['usual_days']} days of history.")
    if pending:
        why.append("Your photos are being checked again.")
    elif weeks < MIN_WEEKS:
        why.append(f"Checked on {weeks} week{'' if weeks == 1 else 's'} so far." if weeks else "Not checked on past weeks yet.")
    if why:
        return LIMITED, why
    held = h.get("held")
    if skill.get("low") is not None and skill["low"] > 0 and held and held["held"] >= 0.75 * held["of"]:
        return GOOD, [f"It beat the season’s average over {weeks} past weeks. Four-hour blocks landed in the range {held['held']} of {held['of']} times."]
    if skill.get("low") is None or skill["low"] <= 0:
        why.append(f"Over {weeks} past weeks it wasn’t clearly better than the season’s average.")
    if held and held["held"] < 0.75 * held["of"]:
        why.append(f"Four-hour blocks landed in the range only {held['held']} of {held['of']} times.")
    return FAIR, why or [f"Checked on {weeks} past weeks."]
