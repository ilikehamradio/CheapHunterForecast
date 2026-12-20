"""Command line: `chforecast serve` runs everything; the other commands are for setup and troubleshooting."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from . import __version__, db, forecast, pairing, pipeline
from .config import Settings


def _service(s: Settings):
    from .service import Service
    return Service(s)


def cmd_serve(s: Settings, a):
    import uvicorn

    from .api import create_app
    svc = _service(s)
    app = create_app(svc)
    app.router.on_startup.append(svc.start)
    app.router.on_shutdown.append(svc.stop)
    print_pairing(s)
    uvicorn.run(app, host=a.host, port=a.port, proxy_headers=True, forwarded_allow_ips=s.trusted_proxies,
                log_level="info")


def print_pairing(s: Settings):
    if not s.public_url:
        print("PUBLIC_URL is not set: set it to the address CheapHunter will use, then run `chforecast pair`.",
              file=sys.stderr)
        return
    print("\nScan this in CheapHunter (Forecast > Pair server):\n")
    print(pairing.qr_text(s))
    p = pairing.payload(s)
    print(f"  URL:   {p['url']}\n  Token: {p['token']}\n")


def cmd_pair(s: Settings, a):
    if a.rotate:
        pairing.rotate_token(s)
        print("New token generated: the old one no longer works. Pair CheapHunter again.", file=sys.stderr)
    print_pairing(s)


def cmd_run_once(s: Settings, a):
    """Poll, drain the queue and rebuild the forecast once, then exit (for cron or testing)."""
    svc = _service(s)
    svc.poll_once()
    n = svc.work_once()
    print(json.dumps({"processed": n, "queue": pipeline.queue_counts(svc.reader())}))


def cmd_status(s: Settings, a):
    con = db.init(s.db_path)
    fc = forecast.latest(con)
    print(json.dumps({"queue": pipeline.queue_counts(con),
                      "cameras": [dict(r) for r in con.execute("SELECT camera, name, clock FROM cameras")],
                      "visits": con.execute("SELECT count(*) FROM visits").fetchone()[0],
                      "forecast": None if fc is None else {k: fc.get(k) for k in ("status", "built_at", "data_as_of")}},
                     indent=2))


def cmd_retry(s: Settings, a):
    con = db.init(s.db_path)
    with con:
        n = con.execute("UPDATE photos SET status = 'queued', attempts = 0 WHERE status = 'error'").rowcount
    print(f"requeued {n} photos")


def drop_root():
    """`docker compose exec` runs commands as root: switch to PUID:PGID (set in the image) so files written to
    /data, like a rotated api_token, stay readable by the server."""
    if os.name != "posix" or os.getuid() != 0 or "PUID" not in os.environ:
        return
    os.setgroups([])
    os.setgid(int(os.environ.get("PGID", os.environ["PUID"])))
    os.setuid(int(os.environ["PUID"]))


def main(argv=None):
    drop_root()
    ap =argparse.ArgumentParser(prog="chforecast", description="CheapHunter Forecast server")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("serve", help="run the API, poller and worker")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8080)
    p = sub.add_parser("pair", help="show the pairing QR code, URL and token")
    p.add_argument("--rotate", action="store_true", help="generate a new token first")
    sub.add_parser("run-once", help="poll, process and forecast once, then exit")
    sub.add_parser("status", help="print queue and forecast status")
    sub.add_parser("retry", help="requeue photos that failed")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = Settings.from_env()
    {"serve": cmd_serve, "pair": cmd_pair, "run-once": cmd_run_once, "status": cmd_status,
     "retry": cmd_retry}[a.cmd](s, a)


if __name__ == "__main__":
    main()
