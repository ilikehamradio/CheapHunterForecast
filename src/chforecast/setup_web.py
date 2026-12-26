"""First-run setup routes (firstrun.py has the rules). The page is the web app's own, at /setup.

Public, and the only API reachable while the server is unclaimed: GET /web/api/setup/status and
POST /web/api/setup/claim. The wizard's other steps run after the claim with the admin cookie it sets, through
these admin routes and the usual /web/api/admin ones.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field

from .body import Body
from . import __version__, appsignin, db, devices, firstrun, hardware, model_download, pairing, settings_store, web
from .connect import source_text

log = logging.getLogger(__name__)

# shown under the claim form: why this visitor needs the code
WHY = {
    "gateway": "Your connection reaches the server through Docker's port forwarding or a router, which can't tell "
               "home from internet.",
    "local": "Your connection comes from a program on the server itself.",
    "hop-no-xff": "Your connection comes through another container (a proxy or tunnel) that doesn't say who you are.",
    "proxy-no-xff": "Your connection comes through a proxy that doesn't send X-Forwarded-For.",
    "untrusted-proxy": "Your connection comes through a proxy that isn't in TRUSTED_PROXIES.",
    "internet": "Your connection comes from the internet, not your home network.",
    "cgnat": "Your address is a shared one (carrier-grade NAT or Tailscale), not your home network.",
    "disabled": "Setup without the code is turned off on this server (SETUP_ALLOW_LAN=false).",
    "unknown": "The server couldn't tell where your connection comes from.",
}


class Claim(Body):
    code: str | None = Field(None, max_length=40)


def router(service, admin, fr: firstrun.FirstRun) -> APIRouter:
    s = service.settings
    r = APIRouter(prefix="/web/api/setup", tags=["first-run setup"])

    def lan(request: Request) -> tuple[bool, str]:
        peer = request.scope.get("chf.peer") or (request.client.host if request.client else None)
        headers = {k.lower(): v for k, v in request.headers.items()}
        return fr.lan(peer, request.client.host if request.client else None, headers,
                      firstrun.trusts(s.trusted_proxies, peer))

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "?"

    def finished() -> bool:
        return db.get_meta(service.reader(), firstrun.DONE_META) is not None

    @r.get("/status")
    def status(request: Request):
        """What the setup page needs to know first. Says nothing about the server beyond whether it has an owner."""
        if fr.claimed():
            tok = web.request_token(request)
            signed_in = bool(tok) and (secrets.compare_digest(tok.encode(), pairing.get_token(s).encode())
                                       or devices.lookup(service.reader(), tok) is not None)
            # owner: this browser opens the owner's page as it is (the admin key, or the CheapHunter app's session):
            # the page asks for nothing it would be refused, and goes straight to sign-in otherwise
            app = getattr(service, "app_signin", None)
            owner = signed_in or (not tok and app is not None and app.valid(request.cookies.get(appsignin.COOKIE, "")))
            return {"claimed": True, "signed_in": signed_in, "owner": owner,
                    "finished": finished() if signed_in else None}
        ok, why = lan(request)
        return {"claimed": False, "home_network": ok, "why": None if ok else WHY.get(why, WHY["unknown"]),
                "locked_seconds": round(fr.lockout.wait(client_ip(request))), "version": __version__}

    @r.post("/claim")
    def claim(body: Claim, request: Request, response: Response):
        if fr.claimed():
            raise HTTPException(409, "This server is already set up. Sign in with its admin access key.")
        who = client_ip(request)
        if body.code and body.code.strip():
            wait = fr.lockout.wait(who)
            if wait:
                raise HTTPException(429, f"Too many wrong codes. Try again in {int(wait // 60) + 1} minutes.",
                                    headers={"Retry-After": str(int(wait) + 1)})
            if not firstrun.code_matches(s.data_dir, body.code):
                fr.lockout.fail(who)
                left = fr.lockout.left(who)
                log.warning("setup: wrong setup code")
                raise HTTPException(403, "That code isn't right. Check it against the setup link in your server's "
                                         "log or installer." + (f" {left} tries left." if 0 < left < 5 else ""))
            how = "code"
        else:
            ok, why = lan(request)
            if not ok:
                raise HTTPException(403, "This browser isn't on the server's home network, so setup needs the code: "
                                         "open the setup link from your server's log or installer. "
                                         + WHY.get(why, WHY["unknown"]))
            how = "home network"
        token = fr.claim(how)
        if token is None:
            raise HTTPException(409, "This server was just set up from another browser.")
        response.set_cookie(web.COOKIE, token, max_age=365 * 86400, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", path="/")
        return {"ok": True, "how": how}

    @r.get("/info", dependencies=[Depends(admin)])
    def info():
        env = service.env_settings
        if hasattr(service, "maybe_reload_models"):
            service.maybe_reload_models()          # model files copied in by hand, or downloaded
        models = model_download.visible(s.models_dir)
        saved = settings_store.load(service.reader())
        return {"tz": s.tz, "tz_env": env.tz if _env_set("TZ") else None, "tz_saved": "tz" in saved,
                "zones": firstrun.zones(),
                "lat": s.lat, "lon": s.lon, "public_url": s.public_url,
                # this computer's home-network addresses (none in Docker): the "Only at home" address when the
                # page is open on the server itself (localhost)
                "home_addresses": pairing.lan_addresses(),
                "source": s.source, "source_text": source_text(s.source, s.data_dir),
                "photos_mounted": Path("/photos").is_dir(),
                "detector_installed": service.detector is not None,
                "classifier": type(service.classifier).__name__, "models": models,
                "models_dir": "/data/models" if str(s.models_dir) == "/data/models" else str(s.models_dir),
                "finished": finished(),
                "hardware": hardware.info(),
                "drive_present": bool(getattr(service, "drive", None) and service.drive.status()["present"])}

    @r.get("/check-url", dependencies=[Depends(admin)])
    def check_url(url: str):
        url = url.strip().rstrip("/")
        return {"problem": pairing.url_problem(url) if url else None, "warning": pairing.url_warning(url)}

    @r.post("/finish", dependencies=[Depends(admin)])
    def finish():
        with service.writer() as c:
            db.set_meta(c, firstrun.DONE_META, json.dumps({"at": db.now_local(s.zone)}))
        return {"ok": True}

    return r


def _env_set(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())
