"""Server settings changed in the web app. They are kept in the database and override .env, which only supplies the
starting values. Applied to the running Settings object in place, so every reader sees the new value at once.
DATA_DIR, models and API_TOKEN stay .env-only.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import replace

from .config import Settings

log = logging.getLogger(__name__)
READ_TIMEOUT = 5           # seconds to wait for a locked database before going on with .env only

# field on Settings -> .env name
EDITABLE = {
    "source": "PHOTO_SOURCE",
    "lat": "LAT",
    "lon": "LON",
    "tz": "TZ",
    "public_url": "PUBLIC_URL",
    "poll_minutes": "POLL_MINUTES",
    "visit_gap_minutes": "VISIT_GAP_MINUTES",
    "min_animal_conf": "MIN_ANIMAL_CONF",
    "recheck_below": "RECHECK_BELOW",
    "repeat_filter": "REPEAT_FILTER",
    "camera_clock": "CAMERA_CLOCK",
    "weather_enabled": "WEATHER_ENABLED",
    "species_off": "SPECIES_OFF",
    "sftp_enabled": "SFTP_ENABLED",
    "sftp_mode": "SFTP_MODE",
    "sd_import": "SD_IMPORT",
    "photo_reads": "PHOTO_READS",
    "thumb_warmup": "THUMB_WARMUP",
    "thumb_warmup_mb_s": "THUMB_WARMUP_MB_S",
    "update_check": "UPDATE_CHECK",
    "new_pages": "NEW_PAGES",
    "season_opener": "SEASON_OPENER",
    "rut_peak": "RUT_PEAK",
}


_CHOICES = {"camera_clock": ("local", "always_dst", "always_std"), "sftp_mode": ("upload", "readwrite")}
_RANGES = {"lat": (-90, 90), "lon": (-180, 180), "poll_minutes": (1, 1440), "visit_gap_minutes": (1, 180),
           "min_animal_conf": (0.05, 0.95), "recheck_below": (0.3, 1.0), "photo_reads": (0, 16),
           "thumb_warmup_mb_s": (0, 100)}
_DEFAULTS = Settings()


def problem(k: str, v) -> str | None:
    """Why a saved value can't be used (an older server, a database edited by hand, a bad restore), or None."""
    if k in ("lat", "lon") and v is None:
        return None
    want = type(getattr(_DEFAULTS, k))
    if want is bool:
        ok = isinstance(v, bool)
    elif want in (int, float):
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf") \
            and (want is float or float(v).is_integer())
    elif want is list:
        ok = isinstance(v, list) and all(isinstance(x, str) for x in v)
    elif k in ("lat", "lon"):
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
    else:
        ok = isinstance(v, str)
    if not ok:
        return f"{v!r} isn't a {'list' if want is list else 'yes/no' if want is bool else 'number' if want in (int, float) or k in ('lat', 'lon') else 'text'}"
    if k in _RANGES and not _RANGES[k][0] <= v <= _RANGES[k][1]:
        return f"{v!r} is outside {_RANGES[k][0]} to {_RANGES[k][1]}"
    if k in _CHOICES and v not in _CHOICES[k]:
        return f"{v!r} isn't one of {', '.join(_CHOICES[k])}"
    if k == "tz":
        from .firstrun import zones
        if v not in zones():
            return f"{v!r} isn't a time zone this server knows"
    return None


def load(con) -> dict:
    out = {}
    for k, raw in con.execute("SELECT key, value FROM settings"):
        if k not in EDITABLE:
            continue
        try:
            v = json.loads(raw)
        except (TypeError, ValueError):
            v, why = None, "it isn't readable"
        else:
            why = problem(k, v)
        if why:
            # never crash or run on a value that makes no sense: the .env (or built-in) value is used until it's
            # set again in Settings
            log.warning("the saved setting %s can't be used (%s): using %s's value instead; set it again in "
                        "Settings", k, why, EDITABLE[k])
            continue
        if k in ("poll_minutes", "visit_gap_minutes", "photo_reads"):
            v = int(v)
        out[k] = v
    # on older servers a speed of 0 turned background thumbnails off; now 0 is automatic and the switch is its own
    # (a speed saved since then always comes with the switch, service.update_settings)
    if out.get("thumb_warmup_mb_s") == 0 and "thumb_warmup" not in out:
        out["thumb_warmup"] = False
    return out


def apply(s: Settings, overrides: dict) -> None:
    for k, v in overrides.items():
        if k in EDITABLE:
            if k == "species_off":
                from .models import clean_species_off
                v = clean_species_off(v)
            setattr(s, k, v)


def apply_saved(s: Settings, con=None) -> bool:
    """Apply the settings saved in the web app to s: the one path the server (service.py) and every CLI command use.
    Without a connection the database is opened read-only, and a missing, locked or unreadable database leaves s
    as it is (with a warning), so backup and restore still work. True when the saved settings were read."""
    if con is not None:
        apply(s, load(con))
        return True
    if not s.db_path.exists():
        return False
    try:
        ro = sqlite3.connect(s.db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=READ_TIMEOUT)
        try:
            saved = load(ro)
        finally:
            ro.close()
    except sqlite3.Error as e:
        log.warning("couldn't read the settings saved in the web app (%s): using .env only", e)
        return False
    apply(s, saved)
    return True


def load_settings() -> Settings:
    """Settings from .env, then the web app's saved settings on top, as the server has them."""
    s = Settings.from_env()
    apply_saved(s)
    return s


def save(con, changes: dict) -> None:
    for k, v in changes.items():
        if k not in EDITABLE:
            raise KeyError(k)
        if k == "species_off":
            from .models import clean_species_off
            v = clean_species_off(v)
        con.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                    (k, json.dumps(v)))


def reset(con, key: str) -> None:
    con.execute("DELETE FROM settings WHERE key = ?", (key,))


def snapshot(s: Settings) -> dict:
    return {k: getattr(s, k) for k in EDITABLE}


def env_copy(s: Settings) -> Settings:
    """A copy of the settings as they were before any database override (kept by the service for 'reset')."""
    return replace(s)
