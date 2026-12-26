"""The time, read in one place by the forecast, the self-check and the season views.

Normally it's the computer's clock. The demo builder (tools/demo_db.py --now) and the tests can pin it to a given
moment, so made-up data dated "the last 90 days" and a forecast for "the coming week" don't depend on the day they
run. Nothing in a running server pins it: there's no setting or environment variable for it.
"""
from __future__ import annotations

from datetime import datetime, timezone

_pinned: datetime | None = None


def pin(moment: datetime | None) -> None:
    """Pin the clock to moment (an aware datetime), or let it run again with None."""
    global _pinned
    if moment is not None and moment.tzinfo is None:
        raise ValueError("pin() needs a time with its zone")
    _pinned = moment.astimezone(timezone.utc) if moment is not None else None


def pinned() -> datetime | None:
    return _pinned


def now(zone=None) -> datetime:
    """As datetime.now(zone): aware in zone, or (zone None) the computer's local time with no zone."""
    if _pinned is None:
        return datetime.now(zone)
    return _pinned.astimezone(zone) if zone is not None else _pinned.astimezone().replace(tzinfo=None)
