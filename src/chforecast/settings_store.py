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
    "season_opener": "SEASON_OPENER",
    "rut_peak": "RUT_PEAK",
}


def load(con) -> dict:
    out = {r[0]: json.loads(r[1]) for r in con.execute("SELECT key, value FROM settings") if r[0] in EDITABLE}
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
