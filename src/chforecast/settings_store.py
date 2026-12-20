"""Server settings changed in the web app. They are kept in the database and override .env, which only supplies the
starting values. Applied to the running Settings object in place, so every reader sees the new value at once.
DATA_DIR, models and API_TOKEN stay .env-only.
"""
from __future__ import annotations

import json
from dataclasses import replace

from .config import Settings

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
    "repeat_filter": "REPEAT_FILTER",
    "camera_clock": "CAMERA_CLOCK",
    "weather_enabled": "WEATHER_ENABLED",
}


def load(con) -> dict:
    return {r[0]: json.loads(r[1]) for r in con.execute("SELECT key, value FROM settings")
            if r[0] in EDITABLE}


def apply(s: Settings, overrides: dict) -> None:
    for k, v in overrides.items():
        if k in EDITABLE:
            setattr(s, k, v)


def save(con, changes: dict) -> None:
    for k, v in changes.items():
        if k not in EDITABLE:
            raise KeyError(k)
        con.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                    (k, json.dumps(v)))


def reset(con, key: str) -> None:
    con.execute("DELETE FROM settings WHERE key = ?", (key,))


def snapshot(s: Settings) -> dict:
    return {k: getattr(s, k) for k in EDITABLE}


def env_copy(s: Settings) -> Settings:
    """A copy of the settings as they were before any database override (kept by the service for 'reset')."""
    return replace(s)
