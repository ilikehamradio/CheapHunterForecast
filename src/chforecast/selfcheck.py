"""The forecast's self-check: a rolling backtest on the server's own photos, in the background at a low priority.

Train on every week before a date, predict the week after it, step a week, and so on (rolling origin): every
prediction it scores was made without seeing what it predicts. From those out-of-sample predictions it learns the
calibration (Platt scaling, so "30%" comes true about 30% of the time), says how often the forecast was right, and
picks the model version per animal: the current one stays unless a challenger (the default model, the default
with the owner's season dates, or with the moon's phase) scores better by a clear margin. Saved in the meta table (MODEL_META); the forecast
reads it (forecast.build). Formulas and the scores' meaning: docs/forecast-math.md.

Nothing leaves the server, and it reads only what the forecast reads.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
from collections import Counter
from datetime import datetime, timedelta, timezone

import numpy as np

from . import clock, db, fcmodel as M, places, views, weather

log = logging.getLogger(__name__)

MODEL_META = "forecast_model"
MODEL_VERSION = 8               # the model's code version: a stored check from another version is ignored, and a new
                                # one runs within seconds of start. Bump it whenever the check or the calibration changes
                                # (3: v0.1.40's slope pull, chance bound and waiting cameras; 4: the latest weeks' guard;
                                # 6: the camera's thermometer is out of the model, no % without a location, the fit's damped steps;
                                # 7: where the moon is in the hour, and its phase where it helps;
                                # 8: a long silence isn't running hours, linked hours capped at 100%, AUC with ties)
WARM_DAYS, STEP_DAYS, HORIZON_DAYS = 28, 7, 7
MAX_FOLDS = 26                  # the last half year of weeks is enough, and keeps a check to minutes
MARGIN = 0.005                  # a challenger must cut the Brier score by 0.5% (and not raise the log loss)
# a percentage is shown only once the calibration rests on this much checked data (FM15)
MIN_CAL_HOURS, MIN_CAL_VISITS, MIN_CAL_FOLDS = 300, 30, 2
MIN_SHOWN_WEEKS = 2             # ... and once it has been right on at least 2 later weeks (see run())
CAL_BINS = (0, .05, .1, .2, .3, .5, 1.01)
# ... and only if, on the checked weeks, the percentages came within this of what happened (calibration error), or
# within what chance alone gives a forecast that is exactly right on that few hours or sits (chance_ece): a small
# season's test set can't come closer than that, however good the forecast is
MAX_HOUR_ECE, MAX_SIT_ECE = 0.06, 0.08
SIT_BINS = (0, .1, .2, .3, .4, .6, 1.01)
CHANCE_DRAWS, CHANCE_Q = 400, 95
# ... and only if each of the latest RECENT_WEEKS checked weeks came close too: the sits' average said chance within
# MAX_SIT_ECE of what happened, or within 2 standard errors of that week's average if that's wider. Pooled over a season, a burst of visits
# (the rut) and the quiet weeks after it can average out; the coming week is like the latest weeks, not the average
RECENT_WEEKS = 2
# When the latest weeks were off, a range instead of one %: the sit's chance plus or minus the largest miss of any
# checked week (its sits' average said vs what happened), so a week like the worst one so far still lands inside.
# Narrower quantile ranges missed the rut on a real season (2-3 of 5 weeks inside); this one held 4 of 5. It needs
# RANGE_MIN_WEEKS weeks with RANGE_MIN_SITS sits each; at least +-RANGE_FLOOR; wider than RANGE_CAP in all: no
# range, the comparison words only
RANGE_MIN_WEEKS, RANGE_MIN_SITS = 4, 10
RANGE_FLOOR, RANGE_CAP = 0.05, 0.40   # wider than 40 points in all is too wide to help a sit
RANGE_MIN_COVER = 0.75          # ... and only if, week by week, it held about 80% of the time (3 of 4 weeks at least)
RATIO_POWER = (0.7, 1.0)        # bounds of the "times better" shrink (ratio_power)
CAL_HALF_FOLDS = 4              # "recent" calibration: a week's predictions count half after 4 more weeks
CAL_PRIOR = 0.02                # "shrunk" calibration: L2 strength 1 / (2 * 0.02) = 25 on (b - 1)
# the server's calibration: Platt with its slope pulled toward 1, so a few odd weeks (a burst of visits, a quiet
# stretch) can't stretch or squash every percentage; on a real season it came closer on later weeks than plain Platt
CAL_MODE = "shrunk"
EVERY = timedelta(days=1)
GROW_MIN = 200                  # new photos since the check that make it out of date by themselves (grown)


# ------------------------------------------------------------------ the backtest
def flatten(props: list[M.Prop], groups: dict, gap: timedelta):
    """Every running hour of every property, in time order: times, property ids, rows, shooting light, and y per
    group (1 if a visit of the group started in that hour)."""
    order = sorted(((h, i, j) for i, p in enumerate(props) for j, h in enumerate(p.act)
                    if p.until is None or h <= p.until), key=lambda x: (x[0], x[1]))
    T = [h for h, _, _ in order]
    P = [props[i].pl.property_id for _, i, _ in order]
    R = [props[i].rows[j] for _, i, j in order]
    S = [props[i].shoot[j] for _, i, j in order]
    Y = {}
    for g, (_name, labs) in groups.items():
        starts = [Counter(t.replace(minute=0, second=0) for t in
                          M.group_visits([t for t, lab in p.sightings if lab in labs], gap)) for p in props]
        Y[g] = np.array([1.0 if starts[i].get(h) else 0.0 for h, i, _ in order])
    return T, P, R, S, Y, {p.pl.property_id: p for p in props}


def folds(T, warm_days=WARM_DAYS, step_days=STEP_DAYS, max_folds=MAX_FOLDS) -> list[datetime]:
    if not T:
        return []
    cut = T[0].replace(hour=0) + timedelta(days=warm_days)
    out = []
    while cut <= T[-1]:
        out.append(cut)
        cut += timedelta(days=step_days)
    return out[-max_folds:]




def sit_pairs(T, P, S, idx) -> tuple[np.ndarray, np.ndarray]:
    """The 2-hour sits among the rows idx (global indexes): back-to-back shooting-light hours at one property, the
    first on an even hour (the even-hour sits don't overlap). Positions in idx of the first and second hours."""
    at = {(T[i], P[i]): n for n, i in enumerate(idx)}
    a, b = [], []
    for n, i in enumerate(idx):
        m = at.get((T[i] + timedelta(hours=1), P[i]))
        if m is not None and S[i] and S[idx[m]] and T[i].hour % 2 == 0:
            a.append(n)
            b.append(m)
    return np.array(a, int), np.array(b, int)


def backtest(flat, g: str, cfg: dict, cuts: list[datetime], min_visits: int, horizon_days=HORIZON_DAYS,
             scenario="forecast", train_rows=None, test_rows=None) -> list[dict]:
    """Out-of-sample predictions for group g under model cfg: for each cutoff, fit on the hours before it (recent
    weeks weighted from the cutoff) and predict the next horizon_days. Per fold, also what the forecast works out
    from the training hours: the linked-hours factor k, the fitted chance of each past sit (for the usual sit) and
    the flat base rate.

    scenario "forecast" predicts each week as the forecast would have at the cutoff: "since people" as
    fcmodel.future_since() guesses it (the hunter's own sit in shooting light), and the usual hour and sit worked out
    the same way, so "times better" compares like with like. "known" uses the real "since" of the week (for
    comparison only: the forecast can't know it). train_rows, test_rows: other rows to fit on, and a function
    (cutoff, indexes) giving the rows to predict, for the backtest of the model before v0.1.38."""
    T, P, R, S, Y, PR = flat
    y = Y[g]
    Ta = np.array(T, dtype="datetime64[s]")
    cols = M.columns(cfg, set(P))
    X = M.encode(train_rows or R, cols)
    Sa = np.array(S, bool)
    pa, pb = M.pairs(T, S, P)
    out = []
    for cut in cuts:
        c64 = np.datetime64(cut, "s")
        ntr = int((Ta < c64).sum())                 # T is sorted: the training rows are 0 .. ntr-1
        te = np.where((Ta >= c64) & (Ta < np.datetime64(cut + timedelta(days=horizon_days), "s")))[0]
        ytr = y[:ntr]
        if ytr.sum() < min_visits or not len(te) or ytr.sum() == ntr:
            continue
        wt = M.recency(T[:ntr], cut, cfg.get("half_life_days"))
        w, b0 = M.fit(X[:ntr], ytr, cfg.get("c", 0.5), wt)
        p_tr = M.sigmoid(X[:ntr] @ w + b0)
        if test_rows is not None:
            Xte = M.encode(test_rows(cut, te), cols)
        elif scenario == "forecast":
            Xte = M.encode([M.as_forecast(R[i], PR[P[i]], T[i], S[i], cut) for i in te], cols)
            # the usual hour and sit with the hunter there too (shooting light: since = the sit itself)
            p_tr = M.sigmoid(M.encode([dict(R[i], since=M.SIT) if S[i] else R[i] for i in range(ntr)], cols) @ w + b0)
        else:
            Xte = X[te]
        ta, tb = sit_pairs(T, P, S, np.arange(ntr))
        trp = pb < ntr
        sh = Sa[:ntr]
        out.append({"cut": cut, "te": te, "p": M.sigmoid(Xte @ w + b0),
                    "k": M.sit_k(y, pa[trp], pb[trp])[0], "base": float(ytr.mean()),
                    "obs_hour": M.wmean(ytr[sh], None if wt is None else wt[sh]) if sh.any() else float(ytr.mean()),
                    "obs_sit": M.wmean(np.maximum(ytr[ta], ytr[tb]), None if wt is None else wt[ta]) if len(ta) else None,
                    "tr_sh": p_tr[sh] if sh.any() else p_tr,
                    "tr_sh_w": None if wt is None else (wt[sh] if sh.any() else wt),
                    "tr_a": p_tr[ta], "tr_b": p_tr[tb], "tr_w": None if wt is None else wt[ta]})
    return out


def _enough(p, y, hours=MIN_CAL_HOURS // 2, visits=MIN_CAL_VISITS // 2) -> bool:
    return len(p) >= hours and np.sum(y) >= visits


def fold_platt(ps, ys, mode="platt"):
    """A Platt fit on earlier folds' predictions ps and outcomes ys (lists, oldest first). mode: "platt" plain;
    "recent" weights the folds by recency (half-life CAL_HALF_FOLDS); "shrunk" pulls the slope toward 1;
    "recent+shrunk" both."""
    p, y = np.concatenate(ps), np.concatenate(ys)
    wt = None
    if "recent" in mode:
        wt = np.concatenate([np.full(len(x), 0.5 ** ((len(ps) - 1 - n) / CAL_HALF_FOLDS)) for n, x in enumerate(ps)])
    return M.platt(p, y, wt=wt, prior=CAL_PRIOR if "shrunk" in mode else None)


def ece(p, y, edges=CAL_BINS) -> float:
    """Expected calibration error: the mean gap between said and seen, over the bins, weighted by their size."""
    t = calib_table(p, y, edges)
    n = sum(r["n"] for r in t)
    return round(sum(r["n"] * abs(r["said"] - r["seen"]) for r in t) / max(1, n), 4)


def chance_ece(p, edges=CAL_BINS, draws=CHANCE_DRAWS, q=CHANCE_Q) -> float:
    """The calibration error a forecast that is exactly right would still get by chance on these predictions p: the
    q-th percentile over draws of outcomes drawn from p itself (fixed seed, so a check is repeatable). 0 for none."""
    p = np.asarray(p, np.float64)
    if not len(p):
        return 0.0
    rng = np.random.default_rng(0)
    return round(float(np.percentile([ece(p, (rng.random(len(p)) < p).astype(float), edges)
                                      for _ in range(draws)], q)), 4)


def limit(fixed: float, p, edges=CAL_BINS) -> float:
    """The calibration error allowed on predictions p: fixed, or the chance bound if that is higher."""
    return max(fixed, chance_ece(p, edges))


def recent_check(fl, weeks=RECENT_WEEKS) -> dict | None:
    """The latest checked weeks' sits (out of sample, calibrated from earlier weeks only), week by week: said and seen
    on average, the tolerance (MAX_SIT_ECE, or 2 standard errors of that week's average if wider) and whether every
    one of them came close. Over the whole run they're the said and seen of the weeks together."""
    last = [f for f in fl if len(f["pw"])][-weeks:]
    if not last:
        return None
    each = []
    for f in last:
        said, seen = float(f["pw"].mean()), float(f["yw"].mean())
        tol = max(MAX_SIT_ECE, 2 * math.sqrt(float(np.sum(f["pw"] * (1 - f["pw"])))) / len(f["pw"]))
        each.append({"week": f["cut"].strftime("%Y-%m-%d"), "sits": int(len(f["pw"])), "said": round(said, 4),
                     "seen": round(seen, 4), "tol": round(tol, 4), "ok": abs(said - seen) <= tol})
    pw = np.concatenate([f["pw"] for f in last])
    yw = np.concatenate([f["yw"] for f in last])
    return {"weeks": len(last), "sits": int(len(pw)), "said": round(float(pw.mean()), 4),
            "seen": round(float(yw.mean()), 4), "each": each, "ok": all(x["ok"] for x in each)}


def week_errors(fl) -> list[float]:
    """Each checked week's sits, out of sample: how far what happened was from what was said (seen - said, on
    average over the week's sits), oldest first. Weeks with fewer than RANGE_MIN_SITS sits are left out."""
    return [float(f["yw"].mean() - f["pw"].mean()) for f in fl if len(f["pw"]) >= RANGE_MIN_SITS]


def spread(errs) -> float | None:
    """The range's half-width from the week errors errs: the largest miss, at least RANGE_FLOOR. None with fewer
    than RANGE_MIN_WEEKS weeks."""
    if len(errs) < RANGE_MIN_WEEKS:
        return None
    return max(RANGE_FLOOR, max(abs(e) for e in errs))


def range_check(fl) -> dict | None:
    """The range for the coming weeks (from every checked week) and how honest it was, rolling: each week's range
    from the weeks before it only, and whether that week landed inside (coverage)."""
    errs = week_errors(fl)
    d = spread(errs)
    if d is None:
        return None
    hits = [abs(e) <= w for n, e in enumerate(errs) if (w := spread(errs[:n])) is not None]
    cover = sum(hits) / len(hits) if hits else None
    return {"half": round(d, 4), "weeks": len(errs), "tested_weeks": len(hits), "held": int(sum(hits)),
            "coverage": None if cover is None else round(cover, 3),
            "ok": 2 * d <= RANGE_CAP and len(hits) >= 3 and cover >= RANGE_MIN_COVER}


def evaluate(flat, g: str, cfg: dict, cuts, min_visits: int, calibrated=True, linked=True, sit_cal=False,
             top=3, cal_mode="platt", usual_mode="observed", **kw) -> dict | None:
    """One model on one animal, everything out-of-sample: each fold's hourly chances calibrated by a Platt fit on
    the earlier folds only (calibrated), its sits with the two hours linked by k (linked) or independent, and,
    with sit_cal, the sits calibrated too (a Platt fit on the earlier folds' sits). Scores the hours, the sits,
    the top sits a week and the "times better" ratio (each sit over the fold's usual sit)."""
    T, P, _R, S, Y, _PR = flat
    y = Y[g]
    fl = backtest(flat, g, cfg, cuts, min_visits, **kw)
    if not fl:
        return None
    Sa = np.array(S, bool)
    for f in fl:          # the hours a percentage is shown for: shooting light ("shoot" calibrates on them only)
        f["m"] = Sa[f["te"]] if "shoot" in cal_mode else np.ones(len(f["te"]), bool)
    for n, f in enumerate(fl):
        ps = [x["p"][x["m"]] for x in fl[:n]]
        ys = [y[x["te"]][x["m"]] for x in fl[:n]]
        past_p = np.concatenate(ps) if n else np.zeros(0)
        past_y = np.concatenate(ys) if n else np.zeros(0)
        f["cal"] = fold_platt(ps, ys, cal_mode) if calibrated and _enough(past_p, past_y) else None
        f["shown"] = (n >= MIN_CAL_FOLDS and len(past_p) >= MIN_CAL_HOURS and past_y.sum() >= MIN_CAL_VISITS
                      and (f["cal"] is not None or not calibrated))
        f["pc"] = M.calibrate(f["p"], f["cal"])
        k = f["k"] if linked else 1.0
        a, b = sit_pairs(T, P, S, f["te"])
        yt = y[f["te"]]
        f["pw"], f["yw"] = M.sit_p(f["pc"][a], f["pc"][b], k), np.maximum(yt[a], yt[b])
        f["wprop"] = np.array([P[f["te"][i]] for i in a], int)
        f["tr_pw"] = M.sit_p(M.calibrate(f["tr_a"], f["cal"]), M.calibrate(f["tr_b"], f["cal"]), k)
        f["usual"] = M.wmean(M.calibrate(f["tr_sh"], f["cal"]), f["tr_sh_w"])
    if sit_cal:
        for n, f in enumerate(fl):
            past_p = np.concatenate([x["pw"] for x in fl[:n]]) if n else np.zeros(0)
            past_y = np.concatenate([x["yw"] for x in fl[:n]]) if n else np.zeros(0)
            f["scal"] = M.platt(past_p, past_y) if _enough(past_p, past_y, 100, 15) else None
        for f in fl:
            f["pw"], f["tr_pw"] = M.calibrate(f["pw"], f["scal"]), M.calibrate(f["tr_pw"], f["scal"])
    for f in fl:
        if usual_mode == "observed" and f["obs_sit"] is not None:
            f["usual"], f["usual_sit"] = f["obs_hour"], f["obs_sit"]
        else:
            f["usual_sit"] = (M.wmean(f["tr_pw"], f["tr_w"]) if len(f["tr_pw"])
                              else float(M.sit_p(f["usual"], f["usual"])))
    yy = np.concatenate([y[f["te"]] for f in fl])
    pc = np.concatenate([f["pc"] for f in fl])
    base = np.concatenate([np.full(len(f["te"]), f["base"]) for f in fl])
    out = {"hourly": scores(pc, yy, base), "calibration": calib_table(pc, yy), "folds": len(fl), "fl": fl,
           "raw_p": np.concatenate([f["p"] for f in fl]), "y": yy, "ece": ece(pc, yy)}
    shown = [f for f in fl if f.get("shown")]
    if shown:      # the weeks a percentage would have been shown (enough checked data before them), shooting light
        sp = np.concatenate([f["pc"][Sa[f["te"]]] for f in shown])
        sy = np.concatenate([y[f["te"]][Sa[f["te"]]] for f in shown])
        sb = np.concatenate([np.full(int(Sa[f["te"]].sum()), f["base"]) for f in shown])
        swp = np.concatenate([f["pw"] for f in shown])
        swy = np.concatenate([f["yw"] for f in shown])
        out["shown"] = {"weeks": len(shown), "hourly": scores(sp, sy, sb), "ece": ece(sp, sy),
                        "max_ece": limit(MAX_HOUR_ECE, sp),
                        "calibration": calib_table(sp, sy),
                        "sits": {"n": int(len(swy)), "said": round(float(swp.mean()), 4) if len(swp) else None,
                                 "seen": round(float(swy.mean()), 4) if len(swy) else None,
                                 "ece": ece(swp, swy, SIT_BINS) if len(swp) else None,
                                 "max_ece": limit(MAX_SIT_ECE, swp, SIT_BINS),
                                 "calibration": calib_table(swp, swy, (0, .1, .2, .3, .4, .6, 1.01))}}
    pw = np.concatenate([f["pw"] for f in fl])
    if len(pw):
        yw = np.concatenate([f["yw"] for f in fl])
        us = np.concatenate([np.full(len(f["pw"]), f["usual_sit"]) for f in fl])
        hits = n_top = 0
        for f in fl:
            for pid in set(f["wprop"]):
                m = np.where(f["wprop"] == pid)[0]
                best = m[np.argsort(-f["pw"][m], kind="mergesort")][:top]
                hits += f["yw"][best].sum()
                n_top += len(best)
        q = pw >= np.quantile(pw, 0.8) if len(pw) >= 5 else np.ones(len(pw), bool)
        out["sits"] = {"n": int(len(yw)), "top20": round(float(yw[q].mean()), 4), "said": round(float(pw.mean()), 4), "seen": round(float(yw.mean()), 4),
                       "brier": round(float(np.mean((pw - yw) ** 2)), 5),
                       "auc": None if auc(pw, yw) is None else round(auc(pw, yw), 3),
                       "top": {"n": int(n_top), "hit": round(float(hits / max(1, n_top)), 4)},
                       "usual_said": round(float(us.mean()), 4),
                       "calibration": calib_table(pw, yw, (0, .1, .2, .3, .4, .6, 1.01))}
        out["ratio"] = ratio_check(pw, yw, us)
        out["ratio_power"] = ratio_power(pw, yw, us)
    return out


def ratio_power(pw, yw, usual_sit, min_n=20) -> float:
    """How much to shrink "times better" so it matches what was seen: the sits are binned by their ratio
    r = P / usual sit, and beta is fitted so that r ** beta is close to the seen ratio (the bin's visit rate over
    every sit's), weighted by the bins' sizes, in log terms through 1 (r = 1 stays 1). The sits ranked best are
    the ones most likely to have been overrated (regression to the mean), so beta < 1 is common. Clamped to
    RATIO_POWER; 1 without enough bins."""
    r = pw / np.maximum(usual_sit, 1e-6)
    seen_all = float(yw.mean()) if len(yw) else 0.0
    num = den = 0.0
    for lo, hi in [(0, .6), (.6, .87), (1.15, 1.75), (1.75, 2.5), (2.5, 99)]:
        k = (r >= lo) & (r < hi)
        if k.sum() >= min_n and seen_all > 0 and yw[k].mean() > 0:
            lr, ls = math.log(float(r[k].mean())), math.log(float(yw[k].mean()) / seen_all)
            num += k.sum() * lr * ls
            den += k.sum() * lr * lr
    if den <= 0:
        return 1.0
    return round(min(RATIO_POWER[1], max(RATIO_POWER[0], num / den)), 3)


def auc(p, y) -> float | None:
    """How well p ranks the hours (0.5: guessing). Equal chances share their average rank, so they count half: the
    order the hours happen to be in never helps or hurts."""
    _, at, n = np.unique(np.asarray(p, np.float64), return_inverse=True, return_counts=True)
    r = (np.cumsum(n) - (n - 1) / 2)[at.reshape(-1)]
    n1 = y.sum()
    n0 = len(y) - n1
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)) if n1 and n0 else None


def scores(p, y, base) -> dict:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    b = float(np.mean((p - y) ** 2))
    b0 = float(np.mean((np.clip(base, 1e-6, 1 - 1e-6) - y) ** 2))
    ll = float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
    a = auc(p, y)
    return {"brier": round(b, 5), "bss": round(1 - b / b0, 4) if b0 else 0.0, "log_loss": round(ll, 5),
            "auc": None if a is None else round(a, 3), "n": int(len(y)), "visits": int(y.sum()),
            "mean_p": round(float(p.mean()), 4), "seen": round(float(y.mean()), 4)}


def calib_table(p, y, edges=CAL_BINS) -> list[dict]:
    out = []
    for lo, hi in zip(edges, edges[1:]):
        k = (p >= lo) & (p < hi)
        if k.sum():
            out.append({"from": lo, "to": min(hi, 1.0), "n": int(k.sum()), "said": round(float(p[k].mean()), 4),
                        "seen": round(float(y[k].mean()), 4)})
    return out


def ratio_check(pw, yw, usual_sit) -> list[dict]:
    """'Times better': each sit's chance over its fold's usual sit, binned, against what was seen (the bin's visit
    rate over the rate of every sit in the backtest)."""
    r = pw / np.maximum(usual_sit, 1e-6)
    seen_all = max(1e-9, float(yw.mean()))
    out = []
    for lo, hi in [(0, .6), (.6, .87), (.87, 1.15), (1.15, 1.75), (1.75, 2.5), (2.5, 99)]:
        k = (r >= lo) & (r < hi)
        if k.sum():
            out.append({"from": lo, "to": hi, "n": int(k.sum()), "said": round(float(r[k].mean()), 2),
                        "seen": round(float(yw[k].mean() / seen_all), 2)})
    return out


# ------------------------------------------------------------------ the server's check
def load(con) -> dict | None:
    raw = db.get_meta(con, MODEL_META)
    if not raw:
        return None
    try:
        m = json.loads(raw)
    except ValueError:
        return None
    return m if m.get("version") == MODEL_VERSION else None


def group_model(model: dict | None, g: str, stale=False) -> dict:
    """The model version an animal's forecast runs, and its calibration (None until the self-check has enough). stale:
    the setup changed since the check (setup_mark), so only the model version is kept: its calibration, percentages,
    range and record were measured on other hours. The next check, which runs at once, brings them back."""
    gm = (model or {}).get("groups", {}).get(g) or {}
    if stale:
        gm = {"config": gm.get("config")}
    return {"config": gm.get("config") or M.DEFAULT, "cal": gm.get("cal"), "show_pct": bool(gm.get("show_pct")),
            "ratio_power": gm.get("ratio_power") or 1.0,
            "accuracy": gm.get("accuracy"), "checked_hours": gm.get("checked_hours", 0), "recent": gm.get("recent"),
            "range": _stored_range(gm.get("range")), "pooled_ok": bool(gm.get("pooled_ok"))}


def _stored_range(rg) -> dict | None:
    """A stored range as range_check() writes it, or None: one a hand edit or an old backup left broken (no width,
    words where numbers go) is no range, never a crash or a made-up number on a card."""
    def num(v):
        return type(v) in (int, float) and math.isfinite(v)
    if not (isinstance(rg, dict) and num(rg.get("half")) and 0 < rg["half"] < 1
            and all(type(rg.get(k)) is int and rg[k] >= 0 for k in ("tested_weeks", "held"))):
        return None
    return rg


def accuracy_note(acc: dict | None, name: str, through=None, guest=False) -> str | None:
    """'How often it was right', in plain words (proposed wording): the sits the forecast rated best (its top fifth)
    against every sit, over the weeks the self-check checked. through (anything true): newer photos were left out
    (a camera's card not pulled yet), so the weeks aren't "your last" ones and the note doesn't say so. The day
    they end is in the sentence shown right after it (fcmodel.cutoff_note), not here too."""
    if not acc or not acc.get("weeks") or acc.get("best_hit") is None or not acc.get("all_hit"):
        return None
    what = name.lower().removeprefix("any ")
    art = "an" if what[:1] in "aeiou" else "a"
    whose = "the owner’s" if guest else "your"         # a share key reads it too: the photos aren't the guest's
    weeks = (f"{acc['weeks']} weeks of {whose} photos" if through
             else f"{whose} last {acc['weeks']} weeks of photos")
    return (f"Checked against {weeks}: the sits it rated best had {art} {what} "
            f"visit {round(100 * acc['best_hit'])}% of the time, against {round(100 * acc['all_hit'])}% for a "
            "usual sit.")


def final_check(flat, e: dict, g: str, cal: dict | None) -> dict:
    """How close the percentages would have been on the checked weeks with the calibration the forecast will use
    (cal, fitted on all of them): calibration error of the hours and of the 2-hour sits."""
    T, P, _R, S, Y, _PR = flat
    y = Y[g]
    ph, yh, pw, yw = [], [], [], []
    Sa = np.array(S, bool)
    for f in e["fl"]:
        pc = M.calibrate(f["p"], cal)
        yt = y[f["te"]]
        m = Sa[f["te"]]
        ph.append(pc[m])
        yh.append(yt[m])
        a, b = sit_pairs(T, P, S, f["te"])
        pw.append(M.sit_p(pc[a], pc[b], f["k"]))
        yw.append(np.maximum(yt[a], yt[b]))
    ph, yh, pw, yw = (np.concatenate(x) for x in (ph, yh, pw, yw))
    return {"hour_ece": ece(ph, yh), "sit_ece": ece(pw, yw, SIT_BINS) if len(pw) else None,
            "max_hour_ece": limit(MAX_HOUR_ECE, ph), "max_sit_ece": limit(MAX_SIT_ECE, pw, SIT_BINS),
            "sit_said": round(float(pw.mean()), 4) if len(pw) else None,
            "sit_seen": round(float(yw.mean()), 4) if len(yw) else None,
            "sit_calibration": calib_table(pw, yw, (0, .1, .2, .3, .4, .6, 1.01)) if len(pw) else []}


def run(con, s) -> dict:
    """Run the check on every camera's photos and return the model to save (save() writes it)."""
    from . import forecast       # group_defs, MIN_VISITS (forecast imports this module)
    started = datetime.now()
    sel = set(r[0] for r in con.execute("SELECT camera FROM cameras"))
    props = M.gather(con, s, sel)
    labels = {r[0] for r in con.execute("SELECT DISTINCT label FROM sightings")}
    groups = forecast.group_defs(labels)
    gap = timedelta(minutes=s.visit_gap_minutes)
    old = load(con) or {}
    dated = any(v is not None for p in props for v in p.dates.values())
    # checked_at: for people (the server's time zone); checked_utc: for due(), which can't trust the process's own
    # clock zone (a Docker container runs in UTC whatever time zone the owner picks in Settings)
    out = {"version": MODEL_VERSION, "checked_at": db.now_local(s.zone),
           "checked_utc": clock.now(timezone.utc).isoformat(timespec="seconds"), "groups": {}, "season_dates": dated}
    out.update(photo_mark(con))
    out["setup"] = setup_mark(con, s)              # locations, time zone, cameras, groups: a change checks again (due)
    if not props:
        return out
    # a property with no location to use has no sun times or weather: its percentages can't be checked. It's left
    # out of the check, so it doesn't take the percentages away from the properties that have one: the check
    # scores those together (checked_props), and the forecast shows a % for exactly that selection. With no
    # located property at all the scores are still worked out, but nothing is shown (forecast.PCT_NO_LOCATION)
    have = [p for p in props if p.pl.has_location]
    located = bool(have)
    out["location_missing"] = len(have) < len(props)
    out["checked_props"] = sorted(p.pl.property_id for p in have)
    props = have or props
    flat = flatten(props, groups, gap)
    # what it checked: the latest hour (a camera whose card hasn't been pulled holds its property's later hours
    # back, Prop.until), and the running hours and cameras left out for now. The forecast says so in plain words
    left = [M.left_out(p) for p in props]
    out.update(checked_through=flat[0][-1].strftime("%Y-%m-%dT%H:%M:%S") if flat[0] else None,
               hours_left_out=int(sum(h for h, _ in left)), cameras_left_out=int(sum(c for _, c in left)))
    cuts = folds(flat[0])
    for g, (_name, _labs) in groups.items():
        if int(flat[4][g].sum()) < forecast.MIN_VISITS:
            continue
        cur = (old.get("groups", {}).get(g) or {}).get("config") or M.DEFAULT
        if not dated and any(f in M.SEASON_FEATS for f in cur["feats"]):
            cur = M.DEFAULT            # the dates were cleared
        cands = [cur] + [c for c in ([M.DEFAULT] + [M.with_phase(M.DEFAULT)]
                                  + ([M.with_season(M.DEFAULT)] if dated else []))
                         if M.config_key(c) != M.config_key(cur)]
        res = {}
        for c in cands:
            e = evaluate(flat, g, c, cuts, forecast.MIN_VISITS, cal_mode=CAL_MODE)
            if e is not None:
                res[M.config_key(c)] = (c, e)
        if not res:
            continue
        # the current version stays unless a challenger beats it clearly (Brier and log loss)
        best_c, best_e = res.get(M.config_key(cur)) or next(iter(res.values()))
        for c, e in res.values():
            if (e["hourly"]["brier"] < best_e["hourly"]["brier"] * (1 - MARGIN)
                    and e["hourly"]["log_loss"] <= best_e["hourly"]["log_loss"]):
                best_c, best_e = c, e
        raw, yy = best_e["raw_p"], best_e["y"]
        enough = len(yy) >= MIN_CAL_HOURS and yy.sum() >= MIN_CAL_VISITS and best_e["folds"] >= MIN_CAL_FOLDS
        cal = M.platt(raw, yy, prior=CAL_PRIOR if "shrunk" in CAL_MODE else None) if enough else None
        check = final_check(flat, best_e, g, cal) if cal else None
        # a percentage is shown once it has proven itself out of sample: on at least MIN_SHOWN_WEEKS weeks whose
        # calibration came from earlier weeks only, the hours' and the sits' percentages came close to what
        # happened (and they still do with the calibration fitted on every checked week)
        sh = best_e.get("shown") or {}
        # and it beat a flat "usual" rate (Brier skill above 0): a percentage that ranks hours worse than saying the
        # same number every hour isn't worth showing
        recent = recent_check(best_e["fl"])
        pooled = bool(cal and sh.get("weeks", 0) >= MIN_SHOWN_WEEKS and (best_e["hourly"].get("bss") or 0) > 0
                      and sh["ece"] <= sh["max_ece"] and (sh["sits"]["ece"] or 0) <= sh["sits"]["max_ece"]
                      and check["hour_ece"] <= check["max_hour_ece"]
                      and (check["sit_ece"] or 0) <= check["max_sit_ece"])
        show = pooled and recent is not None and recent["ok"] and located
        sw = best_e.get("sits") or {}
        out["groups"][g] = {
            "config": best_c, "cal": cal, "show_pct": show, "ratio_power": best_e.get("ratio_power", 1.0),
            "checked_hours": int(len(yy)), "checked_visits": int(yy.sum()),
            "weeks": best_e["folds"],
            "scores": best_e["hourly"], "calibration": best_e["calibration"], "ece": best_e["ece"],
            "sits": sw, "ratio": best_e.get("ratio", []), "check": check, "recent": recent,
            "range": range_check(best_e["fl"]), "pooled_ok": pooled,
            "shown": best_e.get("shown"),
            "accuracy": {"weeks": best_e["folds"], "best_hit": sw.get("top20"), "all_hit": sw.get("seen"),
                         "sits": sw.get("n"), "top_hit": (sw.get("top") or {}).get("hit"),
                         "top_sits": (sw.get("top") or {}).get("n")} if sw else None,
            "tried": {k: e["hourly"] for k, (_, e) in res.items()},
        }
    out["seconds"] = round((datetime.now() - started).total_seconds(), 1)
    return out


def save(con, model: dict) -> None:
    with con:
        db.set_meta(con, MODEL_META, json.dumps(model, default=_jsonable))


def _jsonable(x):
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    raise TypeError(type(x))


FIRST_DELAY_S = 15            # the server's first check (no model yet) starts this soon after start
QUEUE_WAIT_S = 600            # a check waits this long at most for photos that are being read (service._selfcheck_hold)
SECONDS_PER_ROW_GROUP = 2e-4  # measured: ~33 s for 26k property-hours x 7 animals (85k photos, a year), at nice 10


def eta_minutes(rows: int, groups: int) -> int:
    """About how long the first check takes, in whole minutes (at least 1)."""
    return max(1, math.ceil((FIRST_DELAY_S + SECONDS_PER_ROW_GROUP * rows * max(1, groups)) / 60))


def wait_minutes(rows: int, groups: int) -> int:
    """The most a check that waits for photos being read takes to be done, in whole minutes: the wait, then the
    run."""
    return math.ceil(QUEUE_WAIT_S / 60) + eta_minutes(rows, groups)


def photo_mark(con) -> dict:
    """What the check saw: the newest photo row, the newest photo time and how many photos were done (late_photos
    and grown compare with them). The count catches photos that keep an older row id: queued before the check but
    processed after it (the worker goes by path, not row), queued again, or brought in by a merge. Photos dated in
    the future (a camera clock never set) are left out, so one 2099 photo isn't the newest photo and doesn't make
    the check run again and again."""
    r = con.execute("SELECT max(photo_id), max(ts), count(*) FROM photos WHERE status = 'done' AND ts IS NOT NULL "
                    "AND ts <= ?",
                    (db.future_cutoff(),)).fetchone()
    return {"photo_max_id": r[0], "photo_max_ts": r[1], "photo_count": r[2]}


def _counts(con, m: dict) -> tuple[int, int]:
    """Photos done now (not those dated in the future), and those of them taken no later than the check's newest
    photo."""
    r = con.execute("SELECT count(*), coalesce(sum(ts <= ?), 0) FROM photos WHERE status = 'done' AND ts IS NOT NULL "
                    "AND ts <= ?", (m.get("photo_max_ts") or "", db.future_cutoff())).fetchone()
    return r[0], r[1]


def _count_of(m: dict) -> int | None:
    n = m.get("photo_count")
    return n if type(n) is int and n >= 0 else None       # absent (a check before v0.1.43) or junk: by row id


def late_photos(con, m: dict) -> bool:
    """Photos added since the check that were taken before its newest photo: an SD card pulled late (or any import
    of older photos). They change the hours already checked, so the check runs again."""
    if not m.get("photo_max_ts"):
        return False
    n = _count_of(m)
    if n is not None and _counts(con, m)[1] > n:
        return True
    # by row too: the count alone misses a late card after anything took counted photos away since the check (a
    # duplicate found, a camera reset, photos queued again), when fewer are left than it saw
    mx = m.get("photo_max_id")
    if type(mx) is not int or mx <= 0:
        return False
    return con.execute("SELECT 1 FROM photos WHERE status = 'done' AND photo_id > ? AND ts IS NOT NULL AND ts < ? "
                       "LIMIT 1", (mx, m["photo_max_ts"])).fetchone() is not None


def grown(con, m: dict) -> bool:
    """At least as many photos done since the check as it saw (and GROW_MIN or more): the first import on a new
    server (its first check ran on no photos at all), or a big batch of newer photos. The check is out of date."""
    n = _count_of(m)
    if n is not None:
        return _counts(con, m)[0] - n >= max(GROW_MIN, n)
    mx = m.get("photo_max_id") or 0
    before, after = con.execute("SELECT coalesce(sum(photo_id <= ?), 0), coalesce(sum(photo_id > ?), 0) FROM photos "
                                "WHERE status = 'done' AND ts IS NOT NULL", (mx, mx)).fetchone()
    return after >= max(GROW_MIN, before)


def outdated(con, m: dict) -> bool:
    """The stored check no longer fits the photos: an SD card pulled late (late_photos) or many new ones (grown).
    The forecast then says it's checking, not "needs more weeks", and the check runs again soon (due)."""
    return late_photos(con, m) or grown(con, m)


def setup_mark(con, s) -> str:
    """A short hash of the settings the check's results depend on: every property's location as used (places), the
    time zone, the visit gap, which property each camera is on, which cameras watch the same spot, which cameras
    the owner logged as taken down (fcmodel.taken_down), each camera's clock setting, the feeders, whether the stored
    weather has the right hours yet (weather.HOURS_META) and the season dates (the opener, the peak of the rut and each
    property's own; a date that isn't one counts as none). When it differs from the stored check's, the check
    runs again (due) and the forecast says it's checking (forecast.build). A hash, so no location is kept with the check."""
    dates = (M.md_text(getattr(s, "season_opener", None)), M.md_text(getattr(s, "rut_peak", None)),
             sorted((pid, M.md_text(pl.rut_peak)) for pid, pl in places.places(con, s).items()))
    down = sorted(tuple(r) for r in con.execute("SELECT camera, ts FROM refills WHERE kind = ? AND camera IS NOT NULL",
                                                (M.TAKEN_DOWN,)))
    clocks = sorted((r[0], r[1], r[2] or 0) for r in con.execute("SELECT camera, clock, offset_hours FROM cameras"))
    fed = sorted((r[0], r[1]) for r in con.execute("SELECT property_id, since FROM feeders WHERE enabled = 1"))
    wx = sorted(r[0] for r in con.execute("SELECT key FROM meta WHERE key LIKE ?", (weather.HOURS_META + "%",)))
    raw = repr((sorted(places.locations(con, s).items()), s.tz, s.visit_gap_minutes,
                sorted(places.camera_props(con).items()), sorted(views.camera_groups(con).items()), down, dates,
                clocks, fed, wx))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def last_run(m: dict, s=None) -> datetime:
    """When the stored check ran, as a UTC time. checked_utc if it has one (a time without a zone there is UTC).
    A check stored before checked_utc existed has only checked_at, the wall clock in the owner's time zone (s.zone):
    read in that zone, not the process's (a Docker container runs in UTC whatever zone is picked in Settings, so a
    Chicago check looked 6 hours older than it was, and one east of UTC looked like the future). Without settings:
    the process's zone. Raises ValueError, TypeError or KeyError for junk."""
    if m.get("checked_utc"):
        t = datetime.fromisoformat(m["checked_utc"])
        return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)
    t = datetime.fromisoformat(m["checked_at"])
    if t.tzinfo is None and s is not None:
        t = t.replace(tzinfo=s.zone)
    return t.astimezone(timezone.utc)          # no zone still: the process's own


def due(con, now: datetime | None = None, s=None) -> bool:
    """The check should run again: none yet, an SD card pulled late, a changed setup since it ran (with s: a new
    location, time zone, visit gap, camera move or view group, setup_mark), or a day since it ran. The day is
    counted in UTC on both sides (last_run), so neither the process's zone, the owner's, nor a clock change
    stretches or shrinks it. now: a UTC or zoned time to count from (default: the clock); a time without a zone is
    a test's own clock, on the same wall clock as checked_at."""
    m = load(con)
    if m is None:
        return True
    if outdated(con, m):
        return True
    if s is not None and m.get("setup") != setup_mark(con, s):
        return True
    try:
        if now is not None and now.tzinfo is None:
            last = datetime.fromisoformat(m["checked_at"])
        else:
            last, now = last_run(m, s), now or clock.now(timezone.utc)
        return now - last >= EVERY or now < last
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        return True


def summary(model: dict | None) -> dict | None:
    """For the status page and the API: when it last ran, and per animal what's needed for a note."""
    if not model:
        return None
    return {"checked_at": model.get("checked_at"),
            # the latest hour it checked, and the running hours after a waiting camera's last photo it left out
            "checked_through": model.get("checked_through"), "hours_left_out": model.get("hours_left_out") or 0,
            "groups": {g: {"show_pct": v.get("show_pct"), "checked_hours": v.get("checked_hours"),
                           "accuracy": v.get("accuracy"), "bss": (v.get("scores") or {}).get("bss")}
                       for g, v in model.get("groups", {}).items()}}


def is_finite(x) -> bool:
    return x is not None and math.isfinite(x)
