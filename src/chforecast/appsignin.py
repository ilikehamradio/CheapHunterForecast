"""Signing the CheapHunter app in to this web app's Settings, without the admin token ever leaving the app.

The app's "Server settings" screen shows this server's own web Settings in a web view on the phone. To sign it in:

1. The app asks for a one-time code: POST /api/v1/admin/web-signin with the admin token in a header (never a
   cookie, never a share key). The code is random (256 bits), works once, for CODE_TTL seconds. Only its SHA-256
   hash is kept, in memory, and a new code replaces any code not used yet. Minting is rate-limited (MINT_LIMIT).
2. The web view sends the code in the body of a POST to /app-signin (never in a web address, so it isn't in any
   history or access log). The server swaps it for an app session: another random secret, kept only as a hash,
   in an httpOnly cookie (COOKIE) that lasts at most SESSION_TTL. Then it redirects to ./#settings: a clean
   address, with no code in it.
3. The app session is the admin, with one difference: the web app never shows or changes the admin token in it
   (web.py's pairing routes), so the token can't end up on the phone's screen or in a screenshot.

The app ends its sessions when the screen closes, when it unpairs and when it pairs again (DELETE
/api/v1/admin/web-signin), and clears the cookie in the web view. A new admin token ends every app session too, and so
does restarting the server (nothing here is written to disk). Codes and session ids are never logged.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import deque

COOKIE = "chf_app"
CODE_TTL = 60                 # seconds a code works
SESSION_TTL = 60 * 60         # an app session lasts at most an hour; the app makes a new one each time it opens
MINT_LIMIT = (10, 600)        # at most 10 codes in 10 minutes
SESSION_MAX = 20              # sessions kept at once; the oldest goes first
CODE_MAX_LEN = 200


class RateLimited(Exception):
    def __init__(self, wait: float):
        super().__init__("too many sign-in codes: wait a few minutes")
        self.wait = wait


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


class AppSignin:
    """token(): the current admin token. A session works only while the admin token is the one it started with."""

    def __init__(self, token, clock=time.monotonic, alive=None):
        # alive(device id): whether a device added with a pairing code (devices.py) still is; its sessions end with it
        self._token, self._clock, self._alive = token, clock, alive or (lambda d: True)
        self._lock = threading.Lock()
        self._codes: dict[str, tuple[float, int | None]] = {}                # code hash -> (expires at, device)
        self._sessions: dict[str, tuple[float, str, int | None]] = {}        # session hash -> (expires, admin token hash, device)
        self._mints: deque[float] = deque()

    def mint(self, device: int | None = None) -> str:
        """A new one-time code (returned once, never stored). Any older code stops working. device: the device key
        that asked (None: the admin key)."""
        now = self._clock()
        n, per = MINT_LIMIT
        with self._lock:
            while self._mints and self._mints[0] <= now - per:
                self._mints.popleft()
            if len(self._mints) >= n:
                raise RateLimited(self._mints[0] + per - now)
            self._mints.append(now)
            code = secrets.token_urlsafe(32)
            self._codes = {_hash(code): (now + CODE_TTL, device)}
        return code

    def exchange(self, code: str) -> str | None:
        """The code, once, within CODE_TTL: a new session id (returned once, stored as a hash). Otherwise None."""
        if not code or len(code) > CODE_MAX_LEN:
            return None
        now = self._clock()
        with self._lock:
            got = self._codes.pop(_hash(code), None)
            if got is None or got[0] <= now:
                return None
            self._sessions = {k: v for k, v in self._sessions.items() if v[0] > now}
            while len(self._sessions) >= SESSION_MAX:
                self._sessions.pop(min(self._sessions, key=lambda k: self._sessions[k][0]))
            sid = secrets.token_urlsafe(32)
            self._sessions[_hash(sid)] = (now + SESSION_TTL, _hash(self._token()), got[1])
        return sid

    def valid(self, sid: str) -> bool:
        if not sid or len(sid) > CODE_MAX_LEN:
            return False
        with self._lock:
            got = self._sessions.get(_hash(sid))
            if got is None:
                return False
            if (got[0] <= self._clock() or not secrets.compare_digest(got[1], _hash(self._token()))
                    or (got[2] is not None and not self._alive(got[2]))):
                self._sessions.pop(_hash(sid), None)
                return False
        return True

    def end(self, sid: str = "") -> None:
        """One session (the web app's Sign out)."""
        with self._lock:
            self._sessions.pop(_hash(sid), None)

    def end_all(self) -> int:
        """Every app session and any unused code (the app closing its screen, unpairing or pairing again)."""
        with self._lock:
            n = len(self._sessions)
            self._sessions.clear()
            self._codes.clear()
        return n

    def counts(self) -> tuple[int, int]:
        """(codes, sessions) held: for tests."""
        with self._lock:
            return len(self._codes), len(self._sessions)


EXPIRED_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign-in expired</title>
<meta name="color-scheme" content="light dark">
<style>body{font:16px/1.5 system-ui,sans-serif;margin:0 auto;padding:32px 16px;max-width:480px}h1{font-size:22px}</style>
</head><body><h1>This sign-in has expired</h1>
<p>Close this screen and open Server settings again in the CheapHunter app.</p></body></html>
"""
