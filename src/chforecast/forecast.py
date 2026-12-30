"""Hunting forecast: per-animal model of P(a visit starts in a given hour), applied to the weather forecast.

Fitted on every hour the selected cameras were running (visits and misses), per property. Features are kept small on
purpose: backtests on a real season and on made-up data (docs/forecast-math.md) showed that pressure, wind, rain,
cloud, weekday, the number of cameras running and the temperature against the week added noise, not skill.
Features: 2-hour time block, light, air temperature band, where the moon is (overhead, underfoot, rising or setting;
its phase only for an animal whose self-check it helps), time since people were last at the spot (person
detections plus logged visits: card pulls, refills, checks; for the coming week, your own sit counts) and, with
several properties, the property. Recent weeks count more (half-life). The self-check (selfcheck.py) calibrates the
percentages on the server's own photos and decides when they are shown. The model's parts are in fcmodel.py.
"""
from __future__ import annotations

import functools
import json
import math
from collections import Counter
from datetime import date, datetime, timedelta

import numpy as np

from . import astro, clock, conditions, daily, db, events, fcmodel as M, hourly, issued, moments, odds, places, selfcheck, training, views, weather
from .fcmodel import (ACTIVE_GAP_H, PHOTOS_SQL, SINCE, TEMP_BANDS, active_hours, group_visits,  # noqa: F401
                      since_bucket, since_people, temp_band)
from .models import DEER, LABELS, group_key

ISO = "%Y-%m-%dT%H:%M:%S"
MIN_VISITS = 12          # animal groups with fewer visits get no model
RECENT_DAYS = 14
C = 0.5                  # inverse L2 strength (the default model's; fcmodel.DEFAULT)
GROUPS = {"deer_all": ("Any deer", DEER), "doe": ("Doe", ("doe",)), "buck": ("Buck", ("buck",)),
          "fawn": ("Fawn", ("fawn",)), "deer": (LABELS["deer"], ("deer",))}
# the facts the web app's and the app's "What moves the odds" cards know how to word
EFFECT_FEATS = ("block", "light", "temp", "moon", "moonpos", "since")
PCT_NOTE = "No % yet: checking it takes a few more weeks of your photos."
# before the first self-check (a new server, or the first start after an upgrade): it runs in the background soon
PCT_CHECKING = "Checking the forecast against your photos… (about {n} min). A % shows if it passes."
# the same while a part of the cameras is picked: said as "Checking…" too (the old check's verdict isn't this
# setup's), without promising a percentage the part never gets on its own
PCT_CHECKING_PART = ("Checking the forecast against your photos… (about {n} min). A % is only for all the cameras "
                     "together.")
# the check is due because photos came in (an SD card pulled late, a first import) and more are still being read: it
# waits for those first, selfcheck.QUEUE_WAIT_S at most (service._selfcheck_hold), so "about 1 min" would be wrong
PCT_WAITING = ("Checking the forecast against your photos once {photos} still being read {are} in (within about "
               "{n} min). A % shows if it passes.")


def checking_note(eta: int, queued: int = 0) -> str:
    """What the check is waiting for and about how long, in plain words. queued: photos it waits for first (0: none)."""
    if queued <= 0:
        return PCT_CHECKING.format(n=eta)
    return PCT_WAITING.format(photos="1 photo" if queued == 1 else f"{queued:,} photos",
                              are="is" if queued == 1 else "are", n=eta)
# the check passed over the season but its latest weeks were off (a burst of visits, or the quiet after it)
PCT_NOTE_RECENT = ("No % yet: over the last {w} weeks the forecast said about {said}% for a sit and {seen}% happened, "
                   "too far off.")
# a camera or property picked on its own: the check scores every camera together, not this part alone
PCT_NOTE_PART = "No % for this selection alone: it’s checked on all your cameras together. Pick All cameras to see it."
# no location for a property in the selection (none of its own, no default, no camera spot): sun times fall back to a
# fixed 6 am to 6 pm and there's no weather, so the percentages can't pass the self-check. Said plainly, not
# "not reliable": the fix is one setting away (the web app and the app link to it; a shared view words it for guests)
PCT_NOTE_PART_LOC = ("No % for this selection alone: it’s checked on your cameras together, and another property has "
                     "no location yet. Set it in Settings → Location & time.")
PCT_NO_LOCATION = ("No % yet: set your cameras’ location in Settings → Location & time for sunrise, sunset and "
                   "weather.")
# what a share key gets instead of the owner's to-dos (for_guest): it can't open Settings, and isn't told about
# properties outside its view
GUEST_NO_LOCATION = "No % yet: the owner hasn’t set the cameras’ location."
GUEST_WEATHER_OFF = "The owner turned the weather forecast off, so there are no odds for the coming week."
GUEST_PART = "No % for this selection alone: it’s checked on all the owner’s cameras together."
# no hours for the coming week at a property that has a location: the weather forecast is turned off (the owner's
# setting, named with where to turn it on), or it's on and nothing could be fetched
NO_WEATHER_OFF = ("The weather forecast is turned off, so there are no odds for the coming week: turn on Use the "
                  "weather forecast in Settings → Location & time.")
NO_WEATHER = ("No weather forecast available, so no odds for the coming week: the server couldn’t fetch it and "
              "tries again by itself.")
WEATHER_FAILED_META = "weather_fetch_failed"     # when the last weather fetch failed ("": it worked)
# the owner's own to-do notes: left out of what a share key gets (for_guest)
RUT_NOTE = "no rut date, so the forecast leaves the rut out"
RUT_NOTE_OLD = "no peak of the rut set"          # its words through v0.1.42, in a stored forecast
PCT_NOTE_OFF = "No % yet: on your photos, the forecast’s percentages were too far off."


def group_defs(labels_present) -> dict[str, tuple[str, tuple[str, ...]]]:
    """Every animal group a forecast is tried for: the deer groups, one per other label seen, and "any". The web
    app's animal selector offers a subset of these keys (web.group_defs), so each option has a forecast or a note."""
    labels_present = set(labels_present)
    groups = dict(GROUPS)
    for lab in sorted(labels_present - set(DEER) - {"none"}):
        # a label named like a built-in group ("deer_all", "any") never takes its place: models.group_key
        groups[group_key(lab)] = (LABELS.get(lab, lab), (lab,))
    groups["any"] = ("Any animal", tuple(sorted(labels_present - {"none"})))
    return groups


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def recent_note(recent: dict) -> str:
    """Why there's no % when the check's latest weeks were off, with what it said and what happened."""
    return PCT_NOTE_RECENT.format(w=recent.get("weeks", 2), said=round(100 * recent["said"]),
                                  seen=round(100 * recent["seen"]))


def range_note(name: str, rg: dict) -> str:
    """Why a sit shows a range: activity swings, and how often a range this wide held."""
    what = name.lower().removeprefix("any ")
    return (f"A range, not one %: {what} activity swings a lot week to week. A range this wide held in "
            f"{rg['held']} of the last {rg['tested_weeks']} checked weeks.")


RECORD_MIN_SITS = 3        # a record (the season's) takes this many countable days
RECORD_DAYS = 28           # the card's big number counts the last 4 weeks ...
RECORD_MIN_RECENT = 7      # ... when at least this many of those days can be counted; else the season's count leads


def _clock(h0: datetime, width: int) -> str:
    """The sit's clock hours in words: 6–8 AM, 11 AM–1 PM."""
    a, b = h0, h0 + timedelta(hours=width)
    return f"{a:%-I}–{b:%-I %p}" if a.strftime("%p") == b.strftime("%p") else f"{a:%-I %p}–{b:%-I %p}"


def past_record(b, starts: set, h0: datetime, width: int = 2, since: date | None = None) -> dict:
    """The sit's past record at its property, from photos only. A past day counts when the selection's cameras ran
    through all of the sit's clock hours and none of them is after a waiting camera's last photo (Prop.until: a
    card not pulled yet adds no "no deer" days). On how many of those days did a visit start in those hours?

    Two counts. The headline (record_hits of record_sits) is the last 4 weeks: the RECORD_DAYS days ending at the
    last day that counts (so it ends where the photos end, at an unpulled card's last photo or the day the cameras
    stopped, not at today). It leads only with RECORD_MIN_RECENT such days and when that
    last day is within RECORD_DAYS of the sit; otherwise the season's count leads (record_period says which, so a
    card never calls a season count "the last 4 weeks"). The season's count (season_hits of season_sits) is every
    such day this season (from since, fcmodel.season_start; None: every day), with or without a peak of the rut."""
    on = set(b.act)
    hrs = [h0.hour + i for i in range(width)]
    days = []                                           # (day, a visit started in the hours)
    for d in sorted({h.date() for h in on}):
        if d >= h0.date():
            continue
        hs = [datetime.combine(d, datetime.min.time()).replace(hour=x) for x in hrs if x < 24]
        if len(hs) < width or not all(h in on for h in hs) or (b.until is not None and hs[-1] > b.until):
            continue
        days.append((d, any(h in starts for h in hs)))
    clock_words = _clock(h0, width)
    season = [hit for d, hit in days if since is None or d >= since]
    s_sits, s_hits = len(season), sum(season)
    last = days[-1][0] if days else None
    recent = [(d, hit) for d, hit in days if (last - d).days < RECORD_DAYS] if last else []
    out = {"record_hits": None, "record_sits": None, "record_basis": None, "record_reason": None,
           "record_period": None, "record_through": None, "season_hits": None, "season_sits": None,
           "season_basis": None}
    if s_sits >= RECORD_MIN_SITS:
        out.update(season_hits=s_hits, season_sits=s_sits,
                   season_basis=f"This season: {s_hits} of {s_sits} days.")
    if len(recent) >= RECORD_MIN_RECENT and (h0.date() - last).days <= RECORD_DAYS:
        hits = sum(hit for _, hit in recent)
        out.update(record_hits=hits, record_sits=len(recent), record_period="recent",
                   record_through=last.isoformat(),
                   record_basis=f"Seen on {hits} of the {len(recent)} days your cameras ran {clock_words} in the "
                                f"4 weeks through {last:%b} {last.day}.")
    elif s_sits >= RECORD_MIN_SITS:
        out.update(record_hits=s_hits, record_sits=s_sits, record_period="season",
                   record_through=last.isoformat(),
                   record_basis=f"Seen on {s_hits} of the {s_sits} past days your cameras ran {clock_words} this season, "
                                f"through {last:%b} {last.day}.")
    else:
        out["record_reason"] = (f"Only {s_sits} past {'day' if s_sits == 1 else 'days'} with your cameras running "
                                f"{clock_words} this season: a record takes {RECORD_MIN_SITS}.")
    return out


def skip_note(name: str, n: int, reason: str) -> str:
    """Why an animal group got no forecast, in plain words (shown in place of the week's odds)."""
    what = name.lower().removeprefix("any ")
    if reason == "every_hour":
        return (f"No forecast for {what}: a visit started in every hour the cameras were running, so there are no "
                "quiet hours to compare against. The season log still shows every one.")
    return (f"Not enough {what} visits to forecast yet ({n} so far; it takes about {MIN_VISITS}). "
            "The season log still shows every one.")


def heat(ratio):
    """The grid's band in a word, for older apps (fcmodel.heat): cut points shared with the web app's colors."""
    return M.heat(ratio)


def fit_logistic(X, y, c=C, iters=50):
    """L2-regularized logistic regression (intercept not penalized), Newton's method (fcmodel.fit, unweighted)."""
    return M.fit(X, y, c, iters=iters)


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
    today = clock.now(s.zone).date()
    ok = True
    for pt, ts in first.items():
        ok = weather.update_recorded(con, s, pt, datetime.fromisoformat(ts).date(), today) and ok
        ok = weather.update_forecast(con, s, pt) and ok
    # a fetch that failed: remembered, so the server tries again in minutes, not at the next hourly rebuild
    # (service.WEATHER_RETRY); cleared by the next one that works
    with con:
        db.set_meta(con, WEATHER_FAILED_META, "" if ok else db.now_local(s.zone))
    return ok


def build(con, s, cameras=None, days=7, kept: dict | None = None) -> dict:
    """Forecast for a camera selection (None: every camera). One model per animal is fitted on every running hour
    of every property in the selection (more data, shared effects, a baseline per property); each property then
    gets its own hourly odds from its own weather and sun times. Photos at different properties are never one
    visit. The model version, its calibration and whether percentages are shown come from the self-check. kept: filled in with
    the chances to keep (rows) and how the kept ones did (score), for issued.py."""
    zone = s.zone
    now = clock.now(zone).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    cp = places.camera_props(con)
    sel = set(cp) if cameras is None else set(cameras) & set(cp)
    names = {r[0]: r[1] for r in con.execute("SELECT camera, name FROM cameras")}
    model = selfcheck.load(con)
    base = {"built_at": db.now_local(zone), "api_version": 1, "animals": {}, "skipped": {}, "hours": [], "properties": [],
            "selection": {"all": cameras is None, "cameras": sorted(sel),
                          "properties": sorted({cp[c] for c in sel})},
            "notes": ["Forecast only. Shooting hours shown are approximate (sunrise-30 min to sunset+30 min): "
                      "check your state's regulations."],
            "self_check": selfcheck.summary(model)}
    future = [r for r in db.future_photos(con, zone) if r["camera"] in sel]
    if future:
        base["notes"].append(db.future_note(future))
    last = con.execute("SELECT max(ts) FROM photos WHERE status = 'done' AND " + db.TS_OK + " AND ts <= ? AND camera IN "
                       "(%s)" % ",".join("?" * len(sel)), [db.future_cutoff(zone), *sorted(sel)]).fetchone()[0] \
        if sel else None
    if not last:
        base["status"] = "no_data"
        return base
    base["data_as_of"] = db.parse_ts(last).strftime(ISO)
    # for the owner, beside the counts on This week: the cameras whose newest photos aren't in (their names and days)
    behind = M.behind(con, sel, db.future_cutoff(zone), clock.now(zone).replace(tzinfo=None))
    base.update(cameras_behind=behind, behind_note=M.behind_note(behind))
    blocks = M.gather(con, s, sel)
    # a camera whose photos haven't come in (an SD card not pulled yet): the fit and the self-check stop at its last
    # photo, so the newest photo (data_as_of) isn't what the forecast is checked through. Said in the payload
    # (fit_through, the hours and cameras left out) and in plain words; dates and counts only, never a camera's spot
    waiting = [b for b in blocks if b.until is not None]
    left = {b.pl.property_id: M.left_out(b) for b in blocks}
    base.update(fit_through=min(b.until for b in waiting).strftime(ISO) if waiting else None,
                # like fit_hours: an hour only copied from another property (same-spot cameras) counts once
                fit_hours_left_out=sum(1 for b in waiting for h in b.act if h > b.until and h not in b.dup_hours),
                cameras_left_out=sum(c for _, c in left.values()),
                fit_note=" ".join((f"{b.pl.name}: " if len(blocks) > 1 else "") + M.cutoff_note(b)
                                  for b in waiting) or None)
    # for the owner: what ends a wait that no card pull will (never guessed from a newer camera). The web app and
    # the app put the way there beside it; a share key doesn't get it (for_guest)
    base["fit_hint"] = M.WAIT_HINT if waiting else None
    # a camera moved or put up, or a feeder started, in the last 2 weeks: the counts may not fit yet
    today = clock.now(zone).replace(tzinfo=None)
    changed = M.last_change(blocks, today)
    base["setup_changed"] = changed and {"date": changed[0].date().isoformat(), "kind": changed[1], "text":
                                         f"{M.CHANGE_WORDS[changed[1]]} on {changed[0]:%b} {changed[0].day}. Counts from before then may not match what comes by now."}
    base["recalibrating"] = changed and recalibrating(changed, blocks, today)
    base["event_kinds"] = list(EVENT_KINDS)
    base["freshness"] = [fresh(con, b, today, names) for b in blocks]
    base["notes"] += [f"{b.pl.name}: {M.cutoff_note(b)}" for b in waiting]
    for b in blocks:              # no peak of the rut for this property (or one that isn't a date): no rut stretch
        b.no_rut = b.dates.get("rut") is None
    # a busy camera that stopped and isn't waited for (logged as taken down): what's true for it
    base["notes"] += [f"{b.pl.name}: {M.gone_note(b)}" for b in blocks if b.gone]
    # said once for the selection, not once per property; named only when some properties have a date and others not
    no_rut = [b.pl.name for b in blocks if b.no_rut]
    # What a share key gets in place of a text written for the owner (for_guest), kept by the text itself where it's
    # written: the words to swap in, or None to leave it out. Never worked out from the words afterward (a property
    # can be called "Settings Creek").
    gmap = base["_guest"] = {}

    def own(text, guest=None):
        if text is not None:
            gmap[text] = guest
        return text
    if no_rut:
        base["notes"].append(own((RUT_NOTE[0].upper() + RUT_NOTE[1:] if len(no_rut) == len(blocks)
                                  else f"{', '.join(no_rut)}: {RUT_NOTE}")
                                 + ". Enter one in Settings → Cameras & properties → Properties if you know it."))
    shared = views.shared(con, sel)   # cameras watching the same spot as another property's: count their copies once
    if not blocks:
        base["status"] = "no_data"
        return base
    # properties in the selection with no location to use: no sun times or weather (places.places)
    no_loc = [b.pl.name for b in blocks if not b.pl.has_location]
    # the self-check scores every camera of the properties that have a location together (checked_props; a check
    # stored before that: every camera). A part of them (one camera, one property of several) wasn't checked on
    # its own, so it gets no percentage (its sits are still ranked); neither does a selection with a property the
    # check left out
    checked = (model or {}).get("checked_props")
    if isinstance(checked, list):
        whole = ({b.pl.property_id for b in blocks} == set(checked)
                 and all(c in sel for c, q in cp.items() if q in set(checked)))
    else:
        whole = sel == set(cp)
    # the located properties the check did score, when this selection has more than those: where a % can be seen
    seen_at = [b.pl.name for b in blocks if b.pl.has_location] if isinstance(checked, list) and no_loc and \
        {b.pl.property_id for b in blocks if b.pl.has_location} == set(checked) else []
    no_loc_note = PCT_NO_LOCATION if not no_loc or len(no_loc) == len(blocks) else (
        f"No location for {_names(no_loc)}: set {'it' if len(no_loc) == 1 else 'them'} in Settings → Location & time "
        "to get a %" + (f"; pick {_names(seen_at)} alone to see the percentages checked so far" if seen_at else "") + ".")
    own(no_loc_note, GUEST_NO_LOCATION)
    for t in (PCT_NOTE_PART, PCT_NOTE_PART_LOC):
        own(t, GUEST_PART)
    # a located part of the cameras, while another property (not named here: a shared view may not see it) has no
    # location: "pick All cameras" would only lead to "Location needed"
    part_note = PCT_NOTE_PART_LOC if (model or {}).get("location_missing") and not no_loc else PCT_NOTE_PART
    if not whole and base["self_check"]:      # the check's cutoff belongs to cameras outside this selection too
        base["self_check"] = {**base["self_check"], "checked_through": None, "hours_left_out": 0}
    base["location_missing"] = bool(no_loc)      # which ones: properties[].location_set
    for b in blocks:
        b.fut = sorted(h for h in b.fc if now <= h < now + timedelta(days=days))
        b.fshoot = [astro.shooting_light(h, b.pl.lat, b.pl.lon, zone) for h in b.fut]
        b.frows = [M.attrs(b, h, zone, b.dates, future=True, shoot=sh, known_until=now)
                   for h, sh in zip(b.fut, b.fshoot)]
        b.act_days = sorted({h.date() for h in b.act})

    rows = [r for b in blocks for r in b.rows]
    times = [h for b in blocks for h in b.act]
    props = [b.pl.property_id for b in blocks for _ in b.act]
    shoot = np.array([x for b in blocks for x in b.shoot], bool)
    # the hours the model learns from: not the ones after a waiting camera's last photo (fcmodel.PENDING_DAYS). They're
    # dropped before anything is worked out from them, so the forecast runs on the same hours as the self-check
    use = np.array([b.until is None or h <= b.until for b in blocks for h in b.act], bool)
    fit_times = [h for h, u in zip(times, use) if u]
    fit_rows = [r for r, u in zip(rows, use) if u]
    fit_props, by_id = [q for q, u in zip(props, use) if u], {b.pl.property_id: b for b in blocks}
    # the usual hour and sit, worked out the way the coming week is: with the hunter there in shooting light
    sit_rows = [dict(r, since=M.SIT) if sh else r for r, sh in zip(rows, shoot)]
    pa, pb = M.pairs(times, list(shoot & use), props)
    newest = max(times)
    fit_end = max(fit_times, default=newest)           # recent weeks count more, back from the last hour it learns from
    # visits a day, as the season log counts them: every visit in the selection over the calendar days the cameras
    # ran (one day with two properties' cameras on is one day, not two)
    cal_days = sorted(set().union(*(b.act_days for b in blocks)))
    recent_cal = set(cal_days[-RECENT_DAYS:])
    since = M.season_start(s, newest.date())            # what's called "this season" starts here; the model reads it all
    season_days = [d for d in cal_days if d >= since]

    labels_present = {lab for b in blocks for _, lab in b.sightings}
    groups = group_defs(labels_present)
    # the self-check hasn't run yet (it's on its way: service._selfcheck_loop), or it ran before most of these photos
    # were in (a new server's first import, an SD card pulled late): it runs again soon, so an animal without a %
    # says "Checking…", not "needs more weeks"; a % it already found reliable stays until then
    pending = model is None or selfcheck.outdated(con, model)
    # the check left newer photos out (a card not pulled yet) and ended before the newest photo's day: its note
    # says the day its weeks end. (With several properties it can run to the newest day at another one: then the
    # weeks are still "your last", and fit_note names the property that waits)
    checked_to = (model or {}).get("checked_through") if (model or {}).get("hours_left_out") else None
    if not isinstance(checked_to, str) or checked_to[:10] >= base["data_as_of"][:10]:
        checked_to = None
    if pending:
        eta = selfcheck.eta_minutes(len(rows), len(groups))
        base["self_check"] = {**(base["self_check"] or {"checked_at": None}), "pending": True, "eta_minutes": eta}
    per_prop = [{} for _ in blocks]
    gap = timedelta(minutes=s.visit_gap_minutes)
    # ... or it ran before a setup change (a location, the time zone, a season date, a camera moved or taken down:
    # selfcheck.setup_mark): it runs again at once, so that's "Checking…" too, not the old check's "not reliable"
    late = pending and model is not None
    # Its calibration and its verdict were about the old setup: they aren't used (group_model, stale)
    moved = model is not None and model.get("setup") != selfcheck.setup_mark(con, s)
    if moved and not pending:
        pending = True
        base["self_check"] = {**(base["self_check"] or {"checked_at": None}), "pending": True,
                              "eta_minutes": selfcheck.eta_minutes(len(rows), len(groups))}
    # a check that's due only because photos came in waits for the ones still being read (service._selfcheck_loop;
    # one after a setup change, or the first, doesn't): the note says so, with the most it can take
    waiting = 0
    if late and not moved:
        waiting = con.execute("SELECT count(*) FROM photos WHERE status = 'queued'").fetchone()[0]
    if waiting:
        base["self_check"].update(eta_minutes=selfcheck.wait_minutes(len(rows), len(groups)), waiting_for_photos=waiting)
    checking = checking_note(base["self_check"]["eta_minutes"], waiting) if pending else None
    encoded = {}
    mixed = mixes_up_bucks(s)
    looked = conditions.Hours(blocks)          # the moon and weather of every hour, for each animal's count
    # the odds by time of day (odds.py): from every camera's newest photos, whatever the check says
    local = clock.now(zone).replace(tzinfo=None)
    for b in blocks:
        b.light_of = functools.cache(functools.partial(odds.light, pl=b.pl, zone=zone))
        b.moon_of = functools.partial(odds.moon, pl=b.pl, zone=zone)
    for g, (name, labs) in groups.items():
        unsorted = bool(mixed) and g in ("buck", "doe")            # the sorter mixes them up, or was never tested
        ys, n_all, n_late = [], 0, 0
        runs = []                     # every property's visits, for the combined counts (copies dropped)
        for b in blocks:
            starts = Counter(t.replace(minute=0, second=0)
                             for t in M.visit_starts(b, labs, gap))
            ys += [1.0 if starts.get(h) else 0.0 for h in b.act]
            b.starts = set(starts)
            on = set(b.act)
            runs += [(r, b, on) for r in M.visit_runs(b.csight, set(labs), gap, b.spots, b.moments)]
        hist = [odds.History(b.keyhours, M.visit_starts(b, labs, gap), b.light_of) for b in blocks]
        by_part = [day_odds(b, h, local, g, name) for h, b in zip(hist, blocks)]
        by_day = [daily.build(h, b.pl, local.date(), g, name) for h, b in zip(hist, blocks)]
        day_note = None
        if unsorted:             # as for the hours: the sorter mixes them up
            by_day = [dict.fromkeys(daily.KINDS) for _ in blocks]
            day_note = own(mixed, GUEST_MIXED)
        drop = views.copies([r for r, _, _ in runs], [b.pl.property_id for _, b, _ in runs], shared, gap) if shared else ()
        for i, ((st, _, _), b, on) in enumerate(runs):
            h = st.replace(minute=0, second=0)
            if i not in drop and h in on:
                n_all += h.date() >= since
                n_late += h.date() in recent_cal
        y = np.array(ys)
        n = int(y[use].sum())
        if n < MIN_VISITS or n == use.sum():
            reason = "few_visits" if n < MIN_VISITS else "every_hour"
            base["skipped"][g] = {"name": name, "n_visits": n, "reason": reason, "note": skip_note(name, n, reason),
                                  "day_chance": daily.combine(by_day), "day_note": day_note, **odds.combine(by_part)}
            continue
        gm = selfcheck.group_model(model, g, stale=moved)
        stored = {} if moved else ((model or {}).get("groups") or {}).get(g) or {}
        cfg = gm["config"]
        if any(f in M.DATED_FEATS for f in cfg["feats"]) and not any(v for b in blocks for v in b.dates.values()):
            cfg = M.DEFAULT               # the season dates were cleared since the check
        cols = M.columns(cfg, set(props), fit_rows)
        key = M.config_key(cfg)
        if key not in encoded:
            encoded[key] = (M.encode(fit_rows, cols), M.encode(sit_rows, cols),
                            [M.encode(b.frows, cols) for b in blocks])
        X, Xsit, Xfs = encoded[key]
        fwt = M.weights(fit_times, fit_props, by_id, fit_end, cfg)
        w, b0 = M.fit(X, y[use], cfg.get("c", C), fwt)
        wt = None if fwt is None else np.zeros(len(y))
        if wt is not None:
            wt[use] = fwt
        fsh = shoot & use
        cal = gm["cal"]
        # the hours one was there at all (hourly.py): the same version fitted on that, used only where the check found it better
        # than going by history
        chk, was_there, ph = stored.get("hourly"), [M.seen_hours(b, labs) for b in blocks], None
        if unsorted:
            hour_card, hour_note = [None] * len(blocks), day_note
        else:
            if whole and chk and chk["source"] == "model":
                ys2 = np.array([1.0 if h in seen_at_b else 0.0 for b, seen_at_b in zip(blocks, was_there) for h in b.act])[use]
                w2, b2 = M.fit(X, ys2, cfg.get("c", C), fwt)
                ph = [M.calibrate(M.sigmoid(x @ w2 + b2), (stored.get("presence") or {}).get("cal")) if b.fut else None for x, b in zip(Xfs, blocks)]
            hour_card = [hourly.build(b, hs, b.fut, ph[i] if ph else None, chk if whole else None) for i, (b, hs) in enumerate(zip(blocks, was_there))]
            for b, x in zip(blocks, hour_card):
                if x:
                    late_by = (today - max(b.act)).total_seconds() / 86400
                    x["changed"] = changed is not None
                    x["confidence"], x["confidence_why"] = hourly.confidence(stored, x, changed is not None, late_by, pending)
            hour_note = None if any(hour_card) else own(HOURLY_FEW, HOURLY_FEW)
        p_sit = M.calibrate(M.sigmoid(Xsit @ w + b0), cal)
        k, _n_pairs = M.sit_k(y, pa, pb)
        # "usual": how often a usual hour, and a usual 2-hour sit, in shooting light had a visit (recent weeks
        # weighted the same as the fit); "times better" compares with these (and is shrunk by the self-check's
        # ratio_power so it matches what was seen)
        usual = M.wmean(y[fsh], None if wt is None else wt[fsh]) if fsh.any() else M.wmean(y[use], fwt)
        even = np.array([times[i].hour % 2 == 0 for i in pa], bool) if len(pa) else np.zeros(0, bool)
        ua, ub = pa[even], pb[even]
        usual_sit = (M.wmean(np.maximum(y[ua], y[ub]), None if wt is None else wt[ua]) if len(ua)
                     else float(M.sit_p(usual, usual, k)))
        usual, usual_sit = max(usual, 1e-4), max(usual_sit, 1e-4)
        power = float(gm.get("ratio_power") or 1.0)
        # never with a property that has no location (no sun times or weather): the check can't vouch for it,
        # even one stored before the location was cleared
        show_pct = bool(gm["show_pct"] and cal and whole and not no_loc)
        # tested on the owner's own labels, the sorter mixes up bucks and does: a % for one of them says nothing
        if unsorted:
            show_pct = False
        # the check passed for this animal, and this selection isn't what it checked (a part of the cameras, or
        # with a property the check left out): no % here by design, and the reason says that, not "not reliable"
        # (not with a property that has no location in it: that selection can be every camera, and its cards say
        # "Location needed" or what they'd say without it)
        part_only = bool(gm["show_pct"] and cal and not show_pct and not no_loc and not unsorted)
        # the latest weeks were off but the season passed: a range (the largest weekly miss either side), if it held
        # week by week and isn't uselessly wide (selfcheck.range_check); else the comparison words only
        rg = gm["range"] or {}
        # no single %: the honest range (the largest weekly miss either side), if it held week by week and is at
        # most 40 points wide (selfcheck.range_check); else the past record only
        half = rg["half"] if not show_pct and whole and cal and rg.get("ok") and not no_loc else None
        if unsorted:
            half = None
        seen = {f: Counter(r.get(f) for r in fit_rows) for f in cfg["feats"] if f in EFFECT_FEATS}
        if no_loc:
            # a property in the selection has no location: the card says "set the location", and no range numbers
            # go next to that (a stored check's range, from before the location was cleared, held with sun times
            # and weather the forecast no longer has)
            half = None
        effects = {}
        for f in cfg["feats"]:
            if f not in EFFECT_FEATS:
                continue
            ok = [(v, w[cols.index((f, v))]) for v in M.VALUES[f] if seen[f].get(v, 0) >= 24]
            if len(ok) >= 2:
                m = np.mean([c for _, c in ok])
                effects[f] = [{"value": v, "x": round(math.exp(c - m), 2), "hours": seen[f][v]} for v, c in ok]
        all_windows, day_best, day_sit = [], {}, {}
        for i, b in enumerate(blocks):
            pf = M.calibrate(M.sigmoid(Xfs[i] @ w + b0), cal) if b.fut else np.array([])
            win = windows(b.fut, pf, b.fshoot, k=k, usual_sit=usual_sit, show_pct=show_pct, power=power, half=half)
            for x in win:
                x.update(property_id=b.pl.property_id, property=b.pl.name)
                # why this card has no %: "no_location" only at a property that has none (the others in a mixed
                # selection: the reason they'd have without it)
                x["pct_reason"] = (None if show_pct else "no_location" if not b.pl.has_location else "checking"
                                   if pending else "part" if part_only
                                   else "not_reliable" if unsorted or (cal and gm["checked_hours"]) else "more_weeks")
                x.update(past_record(b, b.starts, datetime.strptime(x["start"], ISO), since=since))
                # what the card's right column leads with: the %, else the past record (with the range under it
                # when there is one), else the plain reason (pct_reason / record_reason)
                x["headline"] = ("pct" if x["pct"] is not None else "record" if x["record_sits"] else "reason")
            all_windows += win
            prop_best, prop_sit = {}, {}   # each day's best sit, for the days' "Best first" order
            for x, j in sit_chances(b.fut, pf, b.fshoot, k=k):
                d = b.fut[j].date().isoformat()
                sit = {"start": b.fut[j], "end": b.fut[j] + timedelta(hours=2), "property_id": b.pl.property_id,
                       "property": b.pl.name}
                for chance, sits in ((prop_best, prop_sit), (day_best, day_sit)):
                    if d not in chance or x > chance[d]:
                        chance[d], sits[d] = x, sit
            win_out = [{k2: v for k2, v in x.items() if k2 != "_p"} for x in win]
            per_prop[i][g] = {"hours": [hour_out(h, float(p), usual, show_pct, power) for h, p in zip(b.fut, pf)],
                              "windows": win_out, "day_chance": by_day[i], "day_note": day_note, "hourly": hour_card[i], "hourly_note": hour_note, **odds.set_ranks(odds.combine([by_part[i]]), prop_best, prop_sit)}
            if kept is not None and b.fut:
                kept.setdefault("rows", []).append({"property_id": b.pl.property_id, "animal": g, "model": f"{selfcheck.MODEL_VERSION}:{key}",
                                                    "day_pct": (by_day[i]["daylight"] or {}).get("pct"),
                                                    "hours": list(zip(b.fut, map(float, pf)))})
        acc = gm.get("accuracy")
        base["animals"][g] = {
            "name": name, "n_visits": n, "usual": round(usual, 4),
            # a usual 2-hour sit in shooting light, and how its two hours are linked (fcmodel.sit_p): a client
            # works a sit out as 1 - (1 - p1)(1 - sit_k p2), and "times better" as that over usual_sit
            "usual_sit": round(usual_sit, 4), "sit_k": round(k, 3), "ratio_power": round(power, 3),
            "calibrated": bool(cal), "show_pct": show_pct,
            # a range instead of one %: windows[].pct_low..pct_high, how wide and how often it held
            "show_range": half is not None,
            "range": ({"half_pts": round(100 * half), "weeks": rg["tested_weeks"], "held": rg["held"]}
                      if half is not None else None),
            # no location comes first: it's the real cause, and the fix is one setting away
            "pct_note": (None if show_pct else no_loc_note if no_loc
                         else range_note(name, rg) if half is not None
                         else own(mixed, GUEST_MIXED) if unsorted and not pending
                         # a part of the cameras never gets a %: not "the percentages show once it's done"
                         # while a check is on its way it's "Checking…" whatever the selection (the stored
                         # verdict isn't this setup's); a part of the cameras isn't promised a %
                         else (checking if sel == set(cp) else
                               PCT_CHECKING_PART.format(n=base["self_check"]["eta_minutes"])) if pending
                         else part_note if not whole and cal and gm["checked_hours"]
                         else recent_note(gm["recent"]) if cal and gm["checked_hours"] and gm["recent"]
                         and not gm["recent"].get("ok", True)
                         else PCT_NOTE_OFF if cal and gm["checked_hours"] else PCT_NOTE),
            # why there's no % in a word, for the cards: no_location (the real cause first: it never passes the
            # check without one), checking, more_weeks or not_reliable (None: it's shown)
            # ... or part: the check passed, and this selection is only a part of what it checked (a camera or a
            # property picked alone, a share key for one property): it gets no % by design, which isn't "not
            # reliable"
            "pct_reason": (None if show_pct else "no_location" if no_loc else "checking" if pending
                           else "part" if part_only
                           else "not_reliable" if unsorted or (cal and gm["checked_hours"]) else "more_weeks"),
            # "how often it was right": only once the self-check found the percentages reliable (enough checked weeks)
            # (with a cutoff said right under it, the weeks aren't "your last": the day is said once, there)
            "accuracy": acc, "accuracy_note": own(selfcheck.accuracy_note(acc, name, checked_to or base["fit_through"]),
                                                  selfcheck.accuracy_note(acc, name, checked_to or base["fit_through"],
                                                                          guest=True)) if show_pct else None,
            "model": {"version": selfcheck.MODEL_VERSION, "feats": [f for f in cfg["feats"] if f != "prop" or
                                                                    len(set(props)) > 1],
                      "half_life_days": cfg.get("half_life_days"), "c": cfg.get("c", C),
                      "checked_at": (model or {}).get("checked_at")},
            "visits": n_all,
            "season_per_day": round(n_all / max(1, len(season_days)), 2),
            "recent_per_day": round(n_late / max(1, len(recent_cal)), 2),
            "effects": effects, "conditions": looked.examine(y), "day_chance": daily.combine(by_day), "day_note": day_note,
            "hourly": hour_card[0], "hourly_note": hour_note,
            # best sits across every property in the selection, each naming its property
            "windows": [{k2: v for k2, v in x.items() if k2 != "_p"}
                        for x in sorted(all_windows, key=lambda x: -x["_p"])[:5]],
            **odds.set_ranks(odds.combine(by_part), day_best, day_sit),
        }
    if kept is not None:
        kept["score"] = issued.score(con, blocks, groups, lambda b, labs: {t.replace(minute=0, second=0) for t in M.visit_starts(b, labs, gap)}, lambda b, labs: dict(daily.days_of(odds.History(
                b.keyhours, M.visit_starts(b, labs, gap), b.light_of), "daylight")))
    for i, b in enumerate(blocks):
        pl, fc = b.pl, b.fc
        notes = []
        if b.auto is not None:
            notes.append(f"Automatic feeder in since {b.auto:%Y-%m-%d}: the forecast assumes feed is always out.")
        if not pl.has_location:
            notes.append(own("No location set, so no sunrise, sunset or weather: set your cameras’ location in "
                             "Settings → Location & time.", "No location set, so no sunrise, sunset or weather."))
        elif not b.fut:
            notes.append(NO_WEATHER if s.weather_enabled else own(NO_WEATHER_OFF, GUEST_WEATHER_OFF))
        base["properties"].append({
            "property_id": pl.property_id, "name": pl.name, "location_set": pl.has_location,
            "cameras": [{"camera": c, "name": names.get(c, c)} for c in b.cams],
            "fit_hours": len(b.act), "fit_days": len(b.act_days),
            "fit_through": b.until.strftime(ISO) if b.until is not None else None,
            "fit_hours_left_out": left[pl.property_id][0], "cameras_left_out": left[pl.property_id][1],
            "weather_hours_used": len(set(b.act) & set(b.rec)), "notes": notes,
            "hours": [{"ts": h.strftime(ISO), "light": r["light"], "shooting_light": sh,
                       "temp_f": fc[h].get("temp_f"), "wind_mph": fc[h].get("wind_mph"),
                       "wind_dir": odds.compass(fc[h].get("wind_dir")),
                       "precip_in": fc[h].get("precip_in"), "cloud_pct": fc[h].get("cloud_pct"),
                       "pressure_inhg": None if fc[h].get("pressure_hpa") is None
                       else round(fc[h]["pressure_hpa"] * 0.02953, 2),
                       "moon": astro.moon_phase(h.date())}
                      for h, r, sh in zip(b.fut, b.frows, b.fshoot)],
            "animals": per_prop[i]})
    # The top-level hours and each animal's hours are for the first property (the only one, usually): older
    # clients keep working. properties[] has every property's.
    first = base["properties"][0]
    base["hours"] = first["hours"]
    for g, a in base["animals"].items():
        a["hours"] = first["animals"][g]["hours"]
    base["notes"] += [n for p in base["properties"] for n in p["notes"]
                      if len(base["properties"]) == 1 or not n.startswith(("No weather", "No location"))]
    # several properties: the located ones with no hours for the coming week (the weather is off, or couldn't be
    # fetched), said once for the selection and named only when it isn't all of them
    dry = [b.pl.name for b in blocks if b.pl.has_location and not b.fut]
    if dry and len(blocks) > 1:
        why = NO_WEATHER if s.weather_enabled else NO_WEATHER_OFF
        located = sum(1 for b in blocks if b.pl.has_location)
        gwhy = why if s.weather_enabled else GUEST_WEATHER_OFF
        own(why, gwhy)
        base["notes"].append(why if len(dry) == located else
                             own(f"{_names(dry)}: {why[0].lower()}{why[1:]}", f"{_names(dry)}: {gwhy[0].lower()}{gwhy[1:]}"))
    base["notes"] = list(dict.fromkeys(base["notes"]))     # the same note from several properties: once
    # the owner turned the weather forecast off (not a failed fetch): the pages word it, with the way to turn it on
    base["weather_off"] = not s.weather_enabled
    if no_loc and len(base["properties"]) > 1:   # once for the selection, without naming them (a shared view reads it)
        head = ("No location set" if len(no_loc) == len(blocks) else "Some properties have no location") \
            + ", so no sunrise, sunset or weather there"
        base["notes"].append(own(head + ": set your cameras’ location in Settings → Location & time.", head + "."))
    base.update(status="ok" if base["animals"] else "not_enough_visits",
                # calendar days with a camera running anywhere: each property's days added up would say "191
                # days" for a 61-day season at three properties (properties[] keeps each one's own)
                # an hour only copied from another property (cameras watching the same spot) counts once
                fit_hours=sum(len(b.act) - len(b.dup_hours) for b in blocks),
                fit_days=len(set().union(*(b.act_days for b in blocks))),
                weather_hours_used=sum(p["weather_hours_used"] for p in base["properties"]))
    return base


EVENT_KINDS = ("off", "on", "moved", "installed", "removed", "awaiting", "signal", "feeder")      # refills.kind this server takes
HOURLY_FEW = "Too few watched hours with one to say how likely each hour is. It shows after about a week of photos."
SETTLE_NEEDS = events.SETTLE_DAYS


def recalibrating(changed, blocks, now: datetime) -> dict:
    """What the forecast is doing about the newest change: learning what the cameras see now, for the first SETTLE_DAYS days."""
    t, kind = changed
    seen = len({h.date() for b in blocks for h in b.act if h >= t})
    return {"since": t.strftime(ISO), "kind": kind, "days_in": min(seen, SETTLE_NEEDS), "days_needed": SETTLE_NEEDS, "until": (t + timedelta(days=SETTLE_NEEDS)).strftime(ISO),
            "text": f"{M.CHANGE_WORDS[kind]} on {t:%b} {t.day}. The estimates are being recalibrated: until there are {SETTLE_NEEDS} days since then, they lean on what came before."}


def fresh(con, b, now: datetime, names: dict) -> dict:
    """How current one property's photos are, for the owner."""
    last = {}
    for h, cams in b.gear.items():
        for c in cams:
            c = c.rsplit("#", 1)[0]
            last[c] = max(h, last.get(c, h))
    on = sum(now - t <= timedelta(hours=M.ACTIVE_GAP_H) for t in last.values())
    q = ",".join("?" * len(b.cams))
    shot, got = con.execute(f"SELECT max(ts), max(min(coalesce(nullif(queued_at, ''), processed_at), processed_at)) FROM photos WHERE status = 'done' AND {db.TS_OK} AND ts <= ? AND camera IN ({q})",
                            (now.strftime(ISO), *b.cams)).fetchone()
    week = round(100 * sum(h >= now - timedelta(days=7) for h in b.act) / 168)
    when = db.parse_ts(shot) if shot else None
    return {"property_id": b.pl.property_id, "property": b.pl.name, "cameras": len(b.cams), "running": on, "watched_7d_pct": min(100, week), "last_photo": shot, "last_received": got,
            "text": f"{on} of {len(b.cams)} cameras sent photos in the last 3 days. Watched {min(100, week)}% of the last 7 days."
                    + (f" Newest photo: {when:%b} {when.day}." if when else "")}


def day_odds(b, h: odds.History, local: datetime, g: str, name: str) -> dict:
    """The odds by time of day for one property and animal (odds.build)."""
    return odds.build(h, b.pl, b.fc, local, g, name, b.moon_of)


MIX_TESTED, MIX_RIGHT = 10, 0.7
MIXED_NOTE = ("No % for bucks or does alone. The sorter got {right} of {tested} {label} right. "
              "Label more in Teach, or go by Any deer.")
UNTESTED_NOTE = ("No % for bucks or does alone yet. The sorter needs at least 10 bucks and 10 does "
                 "in its test. Label more and retrain in Teach, or go by Any deer.")
GUEST_MIXED = "No % for bucks or does alone: the photo sorter isn’t known to tell them apart well enough here. Go by Any deer."


def mixes_up_bucks(s) -> str | None:
    """Why there's no chance for bucks or does alone: the owner's trained sorter wasn't tested on MIX_TESTED bucks and does it hadn't
    seen (training.py), or got fewer than MIX_RIGHT of them right. None: it was, and did well enough. A chance about "a buck" is
    only as good as what was called one."""
    try:
        t = json.loads((s.data_dir / training.TRAINED_FILE).read_text())["estimate"]["trained"]
        counts = [t["by_sex"][key] for key in ("buck", "doe")]
        for row in counts:
            n, ok = row["tested"], row["right"]
            if type(n) is not int or type(ok) is not int or n < MIX_TESTED or not 0 <= ok <= n:
                return UNTESTED_NOTE
    except (OSError, ValueError, KeyError, TypeError):
        return UNTESTED_NOTE
    for label, row in zip(("bucks", "does"), counts):
        if row["right"] < MIX_RIGHT * row["tested"]:
            return MIXED_NOTE.format(label=label, **row)
    return None


def ratio_of(p: float, usual: float, power: float = 1.0) -> float:
    """'Times better than usual': p over usual, shrunk by power (selfcheck.ratio_power)."""
    return (p / usual) ** power if usual and p > 0 else 0.0


def hour_out(h: datetime, p: float, usual: float, show_pct: bool = True, power: float = 1.0) -> dict:
    """One hour of the coming week: its chance (p: None when the self-check says a percentage isn't reliable
    yet), how it compares with usual (ratio), the grid's color band (q, 1-5, the web app's cut points) and the same
    band in a word for older apps (heat)."""
    r = ratio_of(p, usual, power)
    return {"ts": h.strftime(ISO), "p": round(p, 4) if show_pct else None, "ratio": round(r, 3),
            "q": M.q_of_ratio(r), "heat": M.heat(r)}


def sit_chances(hours, p, shoot, width=2, k=1.0) -> list:
    """(chance, index of its first hour) of every width-hour sit in shooting light."""
    p = np.asarray(p, np.float64)
    out = []
    for i in range(len(hours) - width + 1):
        if hours[i + width - 1] - hours[i] != timedelta(hours=width - 1) or not all(shoot[i:i + width]):
            continue
        q = 1 - p[i]
        for j in range(i + 1, i + width):
            q *= 1 - min(1.0, k * p[j])
        out.append((1 - float(q), i))
    return out


def windows(hours, p, shoot, width=2, top=5, k=1.0, usual_sit=None, show_pct=True, power=1.0, half=None):
    """Best non-overlapping width-hour windows in shooting light, by P(at least one visit), the hours linked by k
    (fcmodel.sit_p, for 2 hours). Each has its chance p (None, like pct, when the self-check says a percentage
    isn't reliable yet: older apps then drop the window), and with usual_sit its "times better" ratio."""
    cands = sorted(sit_chances(hours, p, shoot, width, k), reverse=True)
    used, out = set(), []
    for pw, i in cands:
        if any(j in used for j in range(i, i + width)):         # they share an hour; back to back is fine
            continue
        used.update(range(i, i + width))
        x = {"start": hours[i].strftime(ISO), "end": (hours[i] + timedelta(hours=width)).strftime(ISO),
             "p": round(pw, 4) if show_pct else None, "_p": pw}
        if usual_sit:
            x["ratio"] = round(ratio_of(pw, usual_sit, power), 3)
        x["pct"] = max(1, min(99, round(100 * pw))) if show_pct else None
        # with half (no single % shown): the honest range around it, whole percents 1..99
        x["pct_low"] = max(1, min(99, round(100 * (pw - half)))) if half is not None else None
        x["pct_high"] = max(1, min(99, round(100 * (pw + half)))) if half is not None else None
        out.append(x)
        if len(out) >= top:
            break
    return out


ISSUED_META = "issued_score"


def check_report(con) -> dict:
    """How good the forecast is, for the owner's "Cameras and accuracy" screen: the self-check's scores next to plain guesses, and
    how the forecasts kept as they were given did (issued.py)."""
    model = selfcheck.load(con) or {}
    try:
        kept = json.loads(db.get_meta(con, ISSUED_META) or "{}")
    except ValueError:
        kept = {}
    f = latest(con) or {}
    out = {}
    for g, a in (f.get("animals") or {}).items():
        gm = (model.get("groups") or {}).get(g) or {}
        cfg = gm.get("config") or M.DEFAULT
        out[g] = {"name": a.get("name"), "show_pct": bool(a.get("show_pct")), "pct_note": a.get("pct_note"),
                  "model": {"feats": cfg["feats"], "half_life_days": cfg.get("half_life_days")}, "weeks": gm.get("weeks", 0),
                  **{k: gm.get(k) for k in ("scores", "honest", "baselines", "calibration", "recent", "checked_hours", "factors", "weekly", "drift",
                                            "by_camera", "by_spot", "weather_tested", "adapted", "hourly")},
                  "presence": {k: v for k, v in gm["presence"].items() if k != "cal"} if gm.get("presence") else None,
                  "issued_weekly": (kept.get(g) or {}).get("weekly", []),
                  "issued": kept.get(g), "day": {k: (x or {}).get("check") for k, x in (a.get("day_chance") or {}).items()}}
    return {"checked_at": model.get("checked_at"), "checked_through": model.get("checked_through"), "hours_left_out": model.get("hours_left_out", 0),
            "keep_days": issued.KEEP_DAYS, "issued_min_days": issued.MIN_DAYS, "animals": out}


def _store(con, key: str, payload: dict):
    con.execute("INSERT INTO forecasts (selection, built_at, data_as_of, payload) VALUES (?, ?, ?, ?)",
                (key, payload["built_at"], payload.get("data_as_of"), json.dumps(payload)))


def rebuild(con, s) -> dict:
    """Fetch weather, then build the every-camera forecast and one per property. Other selections are built when
    first asked for (get) and kept until the next rebuild."""
    update_weather(con, s)
    moments.fill(con, s.zone)
    kept: dict = {}
    payload = build(con, s, kept=kept)
    props = {}
    for cam, pid in places.camera_props(con).items():
        props.setdefault(pid, []).append(cam)
    extra = [build(con, s, cams) for cams in props.values()] if len(props) > 1 else []
    with con:
        con.execute("DELETE FROM forecasts")
        _store(con, "", payload)
        issued.keep(con, kept.get("rows", []), clock.now(s.zone).date(), payload["built_at"])
        for point in {pl.point for pl in places.places(con, s).values() if pl.point}:
            weather.keep_issued(con, point, clock.now(s.zone).date())
        db.set_meta(con, ISSUED_META, json.dumps(kept.get("score", {})))
        for p in extra:
            _store(con, places.selection_key(p["selection"]["cameras"]), p)
    return payload


def get(con, s, cameras=None) -> dict | None:
    """The forecast for a camera selection (None: every camera). None until the first rebuild has run."""
    key = places.selection_key(cameras)
    r = con.execute("SELECT payload FROM forecasts WHERE selection = ? ORDER BY forecast_id DESC LIMIT 1",
                    (key,)).fetchone()
    if r:
        return without_old_pct(json.loads(r[0]))
    if latest(con) is None:
        return None
    payload = build(con, s, cameras)
    with db.no_wait(con):                    # only kept to answer faster next time: never waits, never fails a read
        _store(con, key, payload)
    return payload


def latest(con) -> dict | None:
    r = con.execute("SELECT payload FROM forecasts WHERE selection = '' ORDER BY forecast_id DESC LIMIT 1").fetchone()
    return without_old_pct(json.loads(r[0])) if r else None


def for_owner(f: dict) -> dict:
    """The forecast as the owner gets it: as built, without the share keys' wording (_guest)."""
    f.pop("_guest", None)
    return f


GUEST_HOURLY = ("From the owner’s photos: how often each hour had one lately. It’s the same for each day.",
                "From the forecast’s model, which came closer than plain history on past weeks.")


def for_guest(f: dict, activity: bool = False) -> dict:
    """The forecast as a share key gets it: guest_words(), and the times of visits only with the activity scope, whose
    season log has the same ones."""
    for blk in [f, *(f.get("properties") or []), {"animals": f.get("skipped")}] if not activity else ():
        for a in ((blk.get("animals") if isinstance(blk, dict) else None) or {}).values():
            if isinstance(a, dict):
                odds.hide_visits(a)
    return guest_words(f)


def guest_words(f: dict) -> dict:
    """The forecast as a share key gets it: without the owner's own to-dos and which cameras are behind. A guest can't open Settings and isn't
    told what's outside its view, so: no rut note, no "log it" hint, no "set it in Settings" (what's wrong stays,
    in words for someone who can't fix it), nothing about "another property", and "the owner's photos", not
    "your". Which texts those are was written down where they were made (build's _guest: the text itself, and what
    to say instead), never guessed from the words: a property may be called "Settings Creek"."""
    # nor when someone was at a camera (moving it, putting it up), or how it's running
    for k in ("cameras_behind", "behind_note", "setup_changed", "recalibrating", "freshness", "event_kinds"):
        f.pop(k, None)
    for blk in [f, *(f.get("properties") or [])]:
        for a in ((blk.get("animals") if isinstance(blk, dict) else None) or {}).values():
            if isinstance(a, dict) and isinstance(a.get("hourly"), dict):
                for k in ("changed", "current_days"):          # they'd date the last change at a camera
                    a["hourly"].pop(k, None)
                a["hourly"].update(confidence_why=[], source_text=GUEST_HOURLY[a["hourly"].get("source") == "model"])
    gmap = f.pop("_guest", None)
    if not isinstance(gmap, dict):
        return _for_guest_old(f)       # a forecast stored by an older version (rebuilt soon after the upgrade)

    def swap(notes):
        return [gmap.get(n, n) for n in notes or [] if not (n in gmap and gmap[n] is None)]

    def animal(a):
        if isinstance(a, dict):
            for k in ("pct_note", "accuracy_note", "day_note", "hourly_note"):
                if isinstance(a.get(k), str) and a[k] in gmap:
                    a[k] = gmap[a[k]]
    for a in [*(f.get("animals") or {}).values(), *(f.get("skipped") or {}).values()]:
        animal(a)
    for pr in f.get("properties") or []:
        for a in (pr.get("animals") or {}).values():
            animal(a)
        pr["notes"] = swap(pr.get("notes"))
    if f.get("notes"):
        f["notes"] = swap(f["notes"])
    if "fit_hint" in f:
        f["fit_hint"] = None
    return f


def _for_guest_old(f: dict) -> dict:
    """for_guest for a forecast stored before texts were marked where they're written (no _guest): by the words,
    the only way left. It's served only until the first rebuild after the upgrade."""
    def cut(n):
        if not isinstance(n, str) or "Settings" not in n:
            return n
        head = n[:n.index("Settings")]
        return head[:head.rindex(":")].rstrip() + "." if ":" in head else None

    def notes(ns):
        return [c for c in (cut(n) for n in ns or [] if not (isinstance(n, str)
                                                  and (RUT_NOTE in n.lower() or RUT_NOTE_OLD in n.lower())))
                if c is not None]

    def animal(a):
        n = a.get("pct_note") if isinstance(a, dict) else None
        if isinstance(n, str) and ("Settings" in n or "another property" in n or "pick " in n.lower()):
            a["pct_note"] = GUEST_NO_LOCATION if a.get("pct_reason") == "no_location" else GUEST_PART
    for a in (f.get("animals") or {}).values():
        animal(a)
    for pr in f.get("properties") or []:
        for a in (pr.get("animals") or {}).values():
            animal(a)
        pr["notes"] = notes(pr.get("notes"))
    if f.get("notes"):
        f["notes"] = notes(f["notes"])
    if "fit_hint" in f:
        f["fit_hint"] = None
    return f


def without_old_pct(f: dict) -> dict:
    """A forecast stored by an older version (before the self-check: no "self_check" key) has uncalibrated
    percentages. Until it's rebuilt (soon after the upgrade), it's sent without them: p and pct null, as before the
    first check, so a too-high old percentage is never shown."""
    if "self_check" in f:
        return f
    note = PCT_CHECKING.format(n=1)
    for blk in [f] + list(f.get("properties") or []):
        for a in (blk.get("animals") or {}).values():
            for x in (a.get("hours") or []) + (a.get("windows") or []):
                x["p"] = None
                x["pct"] = None
            if blk is f:
                a.update(show_pct=False, pct_note=note, pct_reason="checking")
    f["self_check"] = {"checked_at": None, "pending": True, "eta_minutes": 1}
    return f
