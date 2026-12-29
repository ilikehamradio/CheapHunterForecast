"""How often an animal came by the moon and the weather, for the card of that name (docs/forecast-math.md, "Moon and
weather").

Plain counts of the owner's own photos: of the hours a camera ran with, say, the moon overhead, in how many a visit
started. Deer keep to the clock, and a warm hour is mostly a midday one, so each count is set against what the same
clock hours at the same property usually had: ratio 1.3 is 30% more often than those hours' usual. clear: more than luck
explains, taking whole days (for the moon's phase, whole moon cycles) as the unit, since a busy day is one busy day and
not 24 pieces of evidence. It looks back only; the forecast's own weights are the model's (fcmodel.py).
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np

from . import astro, fcmodel as M, odds

MIN_HOURS = 24            # a condition with fewer hours of a camera running isn't listed
MIN_EXPECTED = 5          # ... and with fewer usual visits than this it's never called clear
MIN_DAYS, MIN_CYCLES = 10, 4   # nor on fewer days, or (the phase) moon cycles
SIGMAS = 2.6              # about 1 in 100 by luck: some 20 conditions are looked at together
MIN_CHANGE = 0.2          # a clear one is at least this far from usual
WINDS = [(0, 5, "Under 5 mph"), (5, 10, "5–10 mph"), (10, 999, "Over 10 mph")]
LEVELS = {"moonpos": astro.MOON_SPOTS, "moon": astro.MOON_BUCKETS, "temp": M.VALUES["temp"],
          "sky": ["Clear", "Partly cloudy", "Mostly cloudy", "Cloudy", "Rain", "Snow"], "wind": [w[2] for w in WINDS]}


def _facts(row: dict, wx: dict | None) -> dict:
    wx = wx or {}
    return {"moonpos": row["moonpos"], "moon": row["moon"], "temp": row["temp"],
            "sky": odds.sky(wx.get("cloud_pct"), wx.get("precip_in"), wx.get("temp_f")),
            "wind": M.band(WINDS, wx["wind_mph"]) if wx.get("wind_mph") is not None else None}


class Hours:
    """The selection's camera hours, looked up once for every animal. An hour copied from another property's camera on
    the same spot counts once."""

    def __init__(self, blocks):
        got = [(b, h, r, sh) for b in blocks for h, r, sh in zip(b.act, b.rows, b.shoot)]
        self.use = np.array([h not in b.dup_hours for b, h, _, _ in got], bool)
        got = [x for x, ok in zip(got, self.use) if ok]
        self.first, self.last = (min(h for _, h, _, _ in got), max(h for _, h, _, _ in got)) if got else (None, None)
        facts = [_facts(r, b.rec.get(h)) for b, h, r, _ in got]
        self.at = {(f, v): np.array([x[f] == v for x in facts], bool) for f, vs in LEVELS.items() for v in vs}
        cells: dict = defaultdict(lambda: len(cells))
        self.cell = np.array([cells[b.pl.property_id, h.hour] for b, h, _, _ in got], int)
        days = [h.date() for _, h, _, _ in got]
        self.day = np.unique([d.toordinal() for d in days], return_inverse=True)[1] if got else np.zeros(0, int)
        # which moon cycle: cut where the "New" days start, so no phase's days are split between two
        cycle = [round((d.toordinal() - astro.moon_age(d)) / astro.SYNODIC) + (astro.moon_age(d) >= 25.8) for d in days]
        self.cycle = np.unique(cycle, return_inverse=True)[1] if got else np.zeros(0, int)
        self.lit = np.array([sh for *_, sh in got], bool)

    def examine(self, y) -> dict | None:
        """y: whether a visit started, for every hour of the blocks. None without a visit."""
        y = np.asarray(y, float)[self.use]
        if not len(y) or not y.sum():
            return None
        usual = (np.bincount(self.cell, y) / np.maximum(1, np.bincount(self.cell)))[self.cell]
        factors = []
        for f, vs in LEVELS.items():
            unit, least = (self.cycle, MIN_CYCLES) if f == "moon" else (self.day, MIN_DAYS)
            levels = []
            for v in vs:
                m = self.at[f, v]
                hits, exp = float(y[m].sum()), float(usual[m].sum())
                if m.sum() < MIN_HOURS or exp <= 0:
                    continue
                off = np.bincount(unit[m], (y - usual)[m])
                clear = bool(len(np.unique(unit[m])) >= least and exp >= MIN_EXPECTED and abs(hits / exp - 1) >= MIN_CHANGE
                             and abs(off.sum()) > SIGMAS * float(np.sqrt((off ** 2).sum())))
                levels.append({"value": v, "hits": int(hits), "hours": int(m.sum()), "ratio": round(hits / exp, 2),
                               "clear": clear, "daylight_hits": int(y[m & self.lit].sum())})
            if len(levels) > 1:
                factors.append({"factor": f, "levels": levels})
        return {"from": self.first.date().isoformat(), "through": self.last.date().isoformat(), "hours": int(len(y)),
                "moon_cycles": int(len(np.unique(self.cycle))), "factors": factors} if factors else None
