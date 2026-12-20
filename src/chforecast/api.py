"""REST API for CheapHunter, plus the browser web app (web.py) at /.

Every /api/v1 route except /health needs `Authorization: Bearer <token>` or `X-API-Token: <token>` (the web app's
cookie works too). No /api/v1 route serves photos: CheapHunter doesn't need them. The web app's photo routes are
under /web/api.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import API_VERSION, __version__, forecast, pairing, web
from .pipeline import queue_counts

ISO_RE = r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?$"


class CameraPatch(BaseModel):
    name: str | None = Field(None, max_length=80)
    note: str | None = Field(None, max_length=500)
    clock: str | None = Field(None, pattern="^(local|always_dst|always_std)$")
    offset_hours: float | None = Field(None, ge=-24, le=24)


class Refill(BaseModel):
    ts: str = Field(..., pattern=ISO_RE)
    note: str = Field("", max_length=200)


class Feeder(BaseModel):
    enabled: bool = False
    since: str | None = Field(None, pattern=ISO_RE)
    times: list[str] = Field(default_factory=list, max_length=12)
    seconds: int | None = Field(None, ge=0, le=600)


def create_app(service) -> FastAPI:
    """service: object with .settings, .reader() -> sqlite connection, .wake(), .status_extra()."""
    s = service.settings
    app = FastAPI(title="CheapHunter Forecast", version=__version__, docs_url="/api/docs", redoc_url=None,
                  openapi_url="/api/openapi.json")

    def auth(request: Request):
        # X-API-Token works alongside a proxy's username/password (e.g. an NPM Access List), which takes over
        # the Authorization header for HTTP Basic auth.
        tok = web.request_token(request)
        if not tok or not secrets.compare_digest(tok, pairing.get_token(s)):
            raise HTTPException(401, "missing or wrong API token", headers={"WWW-Authenticate": "Bearer"})

    def con():
        return service.reader()

    v1 = "/api/v1"

    @app.get(v1 + "/health")
    def health():
        return {"ok": True, "version": __version__, "api_version": API_VERSION}

    @app.get(v1 + "/status", dependencies=[Depends(auth)])
    def status():
        c = con()
        q = queue_counts(c)
        fc = c.execute("SELECT built_at, data_as_of FROM forecasts ORDER BY forecast_id DESC LIMIT 1").fetchone()
        last = c.execute("SELECT max(ts) FROM photos WHERE status = 'done'").fetchone()[0]
        cams = [dict(r) for r in c.execute(
            "SELECT c.camera, c.name, c.clock, c.offset_hours, count(p.photo_id) AS photos, max(p.ts) AS last_photo "
            "FROM cameras c LEFT JOIN photos p ON p.camera = c.camera AND p.status = 'done' GROUP BY c.camera")]
        return {"version": __version__, "api_version": API_VERSION, "data_as_of": last,
                "forecast_built_at": fc["built_at"] if fc else None,
                "queue": {"pending": q.get("queued", 0), "done": q.get("done", 0), "errors": q.get("error", 0),
                          "duplicates": q.get("duplicate", 0)},
                "cameras": cams, "location_set": s.has_location, **service.status_extra()}

    @app.get(v1 + "/forecast", dependencies=[Depends(auth)])
    def get_forecast(animal: str | None = None, days: int = Query(7, ge=1, le=16)):
        fc = forecast.latest(con())
        if fc is None:
            return {"status": "building", "animals": {}, "hours": []}
        if fc.get("hours"):
            first = datetime.fromisoformat(fc["hours"][0]["ts"]).replace(hour=0)
            cut = (first + timedelta(days=days)).isoformat()
            fc["hours"] = [h for h in fc["hours"] if h["ts"] < cut]
            for a in fc["animals"].values():
                a["hours"] = [h for h in a["hours"] if h["ts"] < cut]
                a["windows"] = [w for w in a["windows"] if w["start"] < cut]
        if animal:
            if animal not in fc["animals"]:
                raise HTTPException(404, f"no forecast for {animal!r}; have {sorted(fc['animals'])}")
            fc["animals"] = {animal: fc["animals"][animal]}
        return fc

    @app.get(v1 + "/visits", dependencies=[Depends(auth)])
    def visits(frm: str | None = Query(None, alias="from", pattern=ISO_RE), to: str | None = Query(None, pattern=ISO_RE),
               camera: str | None = None, limit: int = Query(500, ge=1, le=5000)):
        where, args = ["1 = 1"], []
        if frm:
            where.append("start_ts >= ?"); args.append(frm)
        if to:
            where.append("start_ts < ?"); args.append(to)
        if camera:
            where.append("(',' || cameras || ',') LIKE ?"); args.append(f"%,{camera},%")
        rows = con().execute("SELECT visit_id, start_ts, end_ts, photos, animals_max, bucks, does, cameras FROM visits "
                             f"WHERE {' AND '.join(where)} ORDER BY start_ts DESC LIMIT ?", (*args, limit)).fetchall()
        return [{**dict(r), "animals_max": json.loads(r["animals_max"]), "cameras": r["cameras"].split(",")}
                for r in rows]

    @app.get(v1 + "/sightings", dependencies=[Depends(auth)])
    def sightings(frm: str | None = Query(None, alias="from", pattern=ISO_RE),
                  to: str | None = Query(None, pattern=ISO_RE), camera: str | None = None,
                  label: str | None = None, limit: int = Query(1000, ge=1, le=10000)):
        where, args = ["1 = 1"], []
        for cond, val in (("s.ts >= ?", frm), ("s.ts < ?", to), ("s.camera = ?", camera), ("s.label = ?", label)):
            if val:
                where.append(cond); args.append(val)
        rows = con().execute(
            "SELECT s.sighting_id, s.visit_id, s.ts, s.camera, s.label, s.count, s.confidence, s.id_source, "
            "s.light, s.moon, w.temp_f AS air_temp_f, w.pressure_hpa, w.wind_mph, w.precip_in, w.cloud_pct "
            "FROM sightings s LEFT JOIN weather_hourly w ON w.ts = substr(s.ts, 1, 13) || ':00' "
            f"WHERE {' AND '.join(where)} ORDER BY s.ts DESC LIMIT ?", (*args, limit)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            p = d.pop("pressure_hpa")
            d["pressure_inhg"] = None if p is None else round(p * 0.02953, 2)
            out.append(d)
        return out

    @app.get(v1 + "/cameras", dependencies=[Depends(auth)])
    def cameras():
        return [dict(r) for r in con().execute("SELECT camera, name, note, clock, offset_hours FROM cameras")]

    @app.patch(v1 + "/cameras/{camera}", dependencies=[Depends(auth)])
    def patch_camera(camera: str, body: CameraPatch):
        changes = body.model_dump(exclude_none=True)
        with service.writer() as c:
            if not c.execute("SELECT 1 FROM cameras WHERE camera = ?", (camera,)).fetchone():
                raise HTTPException(404, "no such camera")
            for k, v in changes.items():
                c.execute(f"UPDATE cameras SET {k} = ? WHERE camera = ?", (v, camera))
            if {"clock", "offset_hours"} & changes.keys():
                # timestamps depend on the clock setting: reprocess this camera's photos
                c.execute("UPDATE photos SET status = 'queued', attempts = 0 WHERE camera = ? AND status = 'done'",
                          (camera,))
                service.reset_camera(c, camera)
        service.wake()
        return dict(con().execute("SELECT camera, name, note, clock, offset_hours FROM cameras WHERE camera = ?",
                                  (camera,)).fetchone())

    @app.get(v1 + "/refills", dependencies=[Depends(auth)])
    def refills():
        return [dict(r) for r in con().execute("SELECT refill_id, ts, note FROM refills ORDER BY ts DESC")]

    @app.post(v1 + "/refills", dependencies=[Depends(auth)], status_code=201)
    def add_refill(body: Refill):
        with service.writer() as c:
            rid = c.execute("INSERT INTO refills (ts, note) VALUES (?, ?)", (body.ts, body.note)).lastrowid
        service.request_forecast()
        return {"refill_id": rid, "ts": body.ts, "note": body.note}

    @app.delete(v1 + "/refills/{refill_id}", dependencies=[Depends(auth)], status_code=204)
    def del_refill(refill_id: int):
        with service.writer() as c:
            c.execute("DELETE FROM refills WHERE refill_id = ?", (refill_id,))
        service.request_forecast()

    @app.get(v1 + "/feeder", dependencies=[Depends(auth)])
    def get_feeder():
        r = con().execute("SELECT enabled, since, times, seconds FROM feeder WHERE id = 1").fetchone()
        return {"enabled": bool(r["enabled"]), "since": r["since"], "times": json.loads(r["times"]),
                "seconds": r["seconds"]}

    @app.put(v1 + "/feeder", dependencies=[Depends(auth)])
    def put_feeder(body: Feeder):
        with service.writer() as c:
            c.execute("UPDATE feeder SET enabled = ?, since = ?, times = ?, seconds = ? WHERE id = 1",
                      (int(body.enabled), body.since, json.dumps(body.times), body.seconds))
        service.request_forecast()          # the forecast assumes feed is always out once a feeder is in
        return body

    app.include_router(web.router(service, auth))

    @app.get("/", include_in_schema=False)
    def index():
        return web.index_html()

    @app.get("/static/{name}", include_in_schema=False)
    def static(name: str):
        f = web.WEB_DIR / name
        if "/" in name or name.startswith(".") or not f.is_file():
            raise HTTPException(404)
        return FileResponse(f, headers={"Cache-Control": "no-cache"})

    return app
