"""Add another device: a short pairing code that signs a second phone, tablet or browser in, without the admin key.

The owner, signed in anywhere as the admin (a browser, or the CheapHunter app's Server settings), presses "Add another
device" in Settings → Connect your phone. The server makes a pairing code:

- 12 characters of Crockford's base32 (60 bits), shown as XXXX-XXXX-XXXX and in a QR code. Dashes, spaces and case
  don't matter; O reads as 0, I and L as 1. It works once, for CODE_TTL seconds. Only its SHA-256 hash is kept, in
  memory (a restart forgets it), and a new code replaces any code not used yet. Making codes is admin-only and
  rate-limited (MINT_LIMIT). Codes are never logged.
- Wrong codes are limited for the whole server (FAIL_LIMIT): past it the code waiting to be used stops working and
  every try waits a few minutes. With 60 bits and at most 10 guesses a code, guessing one is hopeless.

The new device redeems it (the app: POST /api/v1/pair/redeem; a browser: the sign-in box) and gets its own device
key: "chd_" and 256 random bits, shown to that device only, stored here only as a SHA-256 hash. A device key is the
admin, but like the app's Server settings session it is never shown the admin key and can't change it (web.py). Each
device is listed under Connect your phone and removed with one tap there; that ends it at once. A new admin key
leaves device keys alone.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta

PREFIX = "chd_"
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"      # Crockford's base32: no I, L, O or U
CODE_LEN = 12
CODE_TTL = 600                  # seconds a pairing code works
MINT_LIMIT = (10, 600)          # at most 10 codes in 10 minutes
FAIL_LIMIT = (10, 600)          # at most 10 wrong codes in 10 minutes, for the whole server
DEVICE_MAX = 20                 # devices at once
LABEL_MAX = 60
TOUCH_EVERY = timedelta(minutes=10)


BAD_CODE = ("That pairing code didn't work: it's used already, ran out (codes last 10 minutes) or was mistyped. "
            "Make a new one under Connect your phone.")


class RateLimited(Exception):
    def __init__(self, wait: float, what: str):
        super().__init__(what)
        self.wait = wait


class TooMany(Exception):
    pass


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def normalize(raw: str) -> str | None:
    """A pairing code in its canonical form (no dashes), or None if it can't be one."""
    s = re.sub(r"[-\s]", "", str(raw or "")).upper().replace("O", "0").replace("I", "1").replace("L", "1")
    if len(s) != CODE_LEN or any(c not in ALPHABET for c in s):
        return None
    return s


def looks_like_code(raw: str) -> bool:
    return len(str(raw or "")) <= 40 and normalize(raw) is not None


def pretty(code: str) -> str:
    return "-".join(code[i:i + 4] for i in range(0, CODE_LEN, 4))


class PairCodes:
    """The one pairing code waiting to be used, as a hash, in memory."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._code: tuple[str, float] | None = None        # (hash, expires at)
        self._mints: deque[float] = deque()
        self._fails: deque[float] = deque()

    @staticmethod
    def _trim(q: deque, now: float, per: float) -> None:
        while q and q[0] <= now - per:
            q.popleft()

    def mint(self) -> str:
        """A new code, XXXX-XXXX-XXXX (returned once, never stored). Any older code stops working."""
        now = self._clock()
        n, per = MINT_LIMIT
        with self._lock:
            self._trim(self._mints, now, per)
            if len(self._mints) >= n:
                raise RateLimited(self._mints[0] + per - now, "Too many pairing codes: wait a few minutes")
            self._mints.append(now)
            code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
            self._code = (_hash(code), now + CODE_TTL)
        return pretty(code)

    def redeem(self, raw: str) -> bool:
        """True once for the waiting code within CODE_TTL (it's used up). Raises RateLimited after too many wrong
        codes; that also ends the waiting code."""
        now = self._clock()
        n, per = FAIL_LIMIT
        code = normalize(raw) if looks_like_code(raw) else None
        with self._lock:
            self._trim(self._fails, now, per)
            if len(self._fails) >= n:
                self._code = None
                raise RateLimited(self._fails[0] + per - now, "Too many wrong pairing codes: wait a few minutes, "
                                                              "then make a new one")
            got = self._code
            if code and got and got[1] > now and secrets.compare_digest(got[0], _hash(code)):
                self._code = None
                return True
            self._fails.append(now)
            if len(self._fails) >= n:
                self._code = None
            return False

    def waiting(self) -> float:
        """Seconds the waiting code still works; 0: none (used, run out or replaced)."""
        with self._lock:
            if self._code is None:
                return 0.0
            left = self._code[1] - self._clock()
            if left <= 0:
                self._code = None
                return 0.0
            return left

    def cancel(self) -> None:
        with self._lock:
            self._code = None


# --------------------------------------------------------------------------- device keys (the devices table)
def device_label(name: str, user_agent: str) -> str:
    """What the owner sees in the list: the kind of device ("CheapHunter app", "Browser") and its system, read from
    the User-Agent. Only that word is kept, never the User-Agent itself."""
    name = re.sub(r"\s+", " ", str(name or "")).strip()[:30] or "Browser"
    ua = str(user_agent or "")
    for word, system in (("iPad", "iPad"), ("iPhone", "iPhone"), ("Android", "Android"), ("CrOS", "Chromebook"),
                         ("Windows", "Windows"), ("Macintosh", "Mac"), ("Linux", "Linux")):
        if word in ua:
            return f"{name} on {system}"[:LABEL_MAX]
    return name[:LABEL_MAX]


def create(con, label: str, now: str) -> tuple[int, str]:
    """A new device key: (device id, key). The key is returned once, kept only as a hash."""
    if con.execute("SELECT count(*) FROM devices").fetchone()[0] >= DEVICE_MAX:
        raise TooMany(f"{DEVICE_MAX} devices are added already: remove one under Connect your phone first")
    token = PREFIX + secrets.token_urlsafe(32)
    cur = con.execute("INSERT INTO devices (label, token_hash, created_at) VALUES (?, ?, ?)",
                      (label[:LABEL_MAX], _hash(token), now))
    return cur.lastrowid, token


def lookup(con, token: str) -> int | None:
    """The device id of a device key, or None."""
    if not token or not token.startswith(PREFIX) or len(token) > 200:
        return None
    r = con.execute("SELECT device_id FROM devices WHERE token_hash = ?", (_hash(token),)).fetchone()
    return None if r is None else r[0]


def exists(con, device_id: int) -> bool:
    return con.execute("SELECT 1 FROM devices WHERE device_id = ?", (device_id,)).fetchone() is not None


def list_devices(con) -> list[dict]:
    """Every device, newest first: never the key or its hash."""
    return [dict(r) for r in con.execute("SELECT device_id, label, created_at, last_used_at FROM devices "
                                         "ORDER BY created_at DESC, device_id DESC")]


def remove(con, device_id: int) -> bool:
    return con.execute("DELETE FROM devices WHERE device_id = ?", (device_id,)).rowcount > 0


def needs_touch(last_used_at: str | None, now: str) -> bool:
    return last_used_at is None or datetime.fromisoformat(now) - datetime.fromisoformat(last_used_at) >= TOUCH_EVERY
