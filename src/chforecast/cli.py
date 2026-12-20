"""Command line: `chforecast serve` runs everything; the other commands are for setup and troubleshooting."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from . import __version__, access, backup, db, forecast, pairing, pipeline, recount, settings_store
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
    print_serve_hint(s)
    uvicorn.run(app, host=a.host, port=a.port, proxy_headers=True, forwarded_allow_ips=s.trusted_proxies,
                log_level="info")


def print_serve_hint(s: Settings) -> None:
    """At startup, say how to pair without printing the token: server output ends up in `docker compose logs`."""
    problem = pairing.url_problem(s.public_url)
    if problem:
        print(f"No pairing QR code: {problem}. The web app still works at this server's address.", file=sys.stderr)
        return
    warning = pairing.url_warning(s.public_url)
    if warning:
        print(f"Warning: {warning}", file=sys.stderr)
    print("To pair CheapHunter, open Settings in the web app, or run `chforecast pair` "
          "(in Docker: docker compose exec forecast chforecast pair).", file=sys.stderr)


def print_pairing(s: Settings) -> bool:
    """Show the pairing QR code (with a warning on stderr for plain http); False if PUBLIC_URL is unset or invalid."""
    problem = pairing.url_problem(s.public_url)
    if problem:
        print(f"No pairing QR code: {problem}. The web app still works at this server's address.", file=sys.stderr)
        return False
    warning = pairing.url_warning(s.public_url)
    if warning:
        print(f"Warning: {warning}", file=sys.stderr)
    print("\nScan this in CheapHunter (Forecast > Pair server):\n")
    print(pairing.qr_text(s))
    p = pairing.payload(s)
    print(f"  URL:   {p['url']}\n  Token: {p['token']}\n")
    return True


def cmd_pair(s: Settings, a):
    if a.rotate:
        pairing.rotate_token(s)
        print("New token generated: the old one no longer works. Pair CheapHunter again.", file=sys.stderr)
    if not print_pairing(s):
        sys.exit(1)


def cmd_share(s: Settings, a):
    """Manage read-only share keys (the web app's Settings > Share read-only access does the same)."""
    con = db.init(s.db_path)
    try:
        if a.action == "create":
            with con:
                row, token = access.create(con, a.label, a.scope or ["forecast"], db.now_local(s.zone),
                                           properties=a.property or None, cameras=a.camera or None)
            print(f"Share key {row['key_id']} for {row['label']!r}: {', '.join(row['scopes'])} on {_limits(con, row)}")
            if "activity" in row["scopes"]:
                print(f"Note: {access.ACTIVITY_NOTICE}")
            print("Copy it now: it isn't stored and can't be shown again.\n")
            problem, warning = pairing.url_problem(s.public_url), pairing.url_warning(s.public_url)
            if problem:
                print(f"No pairing QR code: {problem}. The key works if typed into the app by hand.\n")
            else:
                if warning:
                    print(f"Warning: {warning}\n")
                print(pairing.qr_text(s, token=token, role="share"))
            print(f"  URL: {s.public_url or '(PUBLIC_URL not set)'}\n  Key: {token}\n")
        elif a.action == "revoke":
            with con:
                if not access.revoke(con, a.key_id):
                    sys.exit(f"no share key {a.key_id}")
            print(f"revoked share key {a.key_id}")
        else:
            print(json.dumps(access.list_keys(con), indent=2))
    except ValueError as e:
        sys.exit(str(e))


def _limits(con, row) -> str:
    if row["properties"] is None and row["cameras"] is None:
        return "all cameras"
    names = {r[0]: r[1] for r in con.execute("SELECT property_id, name FROM properties")}
    return ", ".join([f"every camera at {names.get(p, p)}" for p in row["properties"] or []]
                     + [f"camera {c}" for c in row["cameras"] or []])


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
                      "properties": [{**dict(p), "cameras": [dict(c) for c in con.execute(
                          "SELECT camera, name, clock FROM cameras WHERE property_id = ? ORDER BY name",
                          (p["property_id"],))]}
                          for p in con.execute("SELECT property_id, name, lat, lon FROM properties ORDER BY property_id")],
                      "cameras": [dict(r) for r in con.execute("SELECT camera, name, clock, property_id FROM cameras")],
                      "visits": con.execute("SELECT count(*) FROM visits").fetchone()[0],
                      "forecast": None if fc is None else {k: fc.get(k) for k in ("status", "built_at", "data_as_of")}},
                     indent=2))


def cmd_retry(s: Settings, a):
    con = db.init(s.db_path)
    with con:
        n = con.execute("UPDATE photos SET status = 'queued', attempts = 0 WHERE status = 'error'").rowcount
    print(f"requeued {n} photos")


def cmd_backup(s: Settings, a):
    """Consistent copy of the database plus the token and cloud sign-ins; see backup.py for what is left out."""
    try:
        out, removed = backup.create(s, a.dest, keep=a.keep, models=a.models)
    except backup.BackupError as e:
        sys.exit(f"backup failed: {e}")
    print(f"backup written: {out} ({out.stat().st_size / 1e6:.1f} MB)")
    for p in removed:
        print(f"removed old backup: {p}")
    print("Not included: photos, models (unless --models), thumbnails, .env. Copy the file off this machine too.",
          file=sys.stderr)


def cmd_restore(s: Settings, a):
    try:
        names = backup.restore(s, a.archive, force=a.force)
    except backup.BackupError as e:
        sys.exit(f"restore failed: {e}")
    print("restored: " + ", ".join(names))
    if s.api_token and "api_token" in names:
        print("Note: API_TOKEN is set in .env, so it is used instead of the restored api_token file.", file=sys.stderr)


def cmd_recount(s: Settings, a):
    """Re-derive sightings and visits from the stored detections at the current settings (no models needed).
    Safe while the server runs: short transactions, and the server rebuilds its forecast when it notices."""
    con = db.init(s.db_path)
    settings_store.apply(s, settings_store.load(con))     # the web app's settings win over .env, as in the server
    st = recount.recount(con, s, requeue=not a.no_requeue)
    print(json.dumps({"min_animal_conf": s.min_animal_conf, "repeat_filter": s.repeat_filter, **st}, indent=2))
    if st["requeued"]:
        print(f"{st['requeued']} photos need the models again (boxes at this threshold that were never classified, or "
              "'none' boxes classified by an older version): they are queued, and the server reprocesses them.", file=sys.stderr)
    elif st["needs_models"]:
        print(f"{st['needs_models']} photos need the models again and were left as they were (--no-requeue).",
              file=sys.stderr)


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
    os.umask(os.umask(0o022) | 0o022)       # `docker compose exec` starts with umask 0: never make files world-writable
    ap = argparse.ArgumentParser(prog="chforecast", description="CheapHunter Forecast server")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("serve", help="run the API, poller and worker")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8080)
    p = sub.add_parser("pair", help="show the pairing QR code, URL and token")
    p.add_argument("--rotate", action="store_true", help="generate a new token first")
    p = sub.add_parser("share", help="list, create or revoke read-only share keys")
    ssub = p.add_subparsers(dest="action")
    ssub.add_parser("list", help="list share keys (the default)")
    q = ssub.add_parser("create", help="make a key and show it once")
    q.add_argument("label", help="who it is for")
    q.add_argument("--scope", action="append", choices=sorted(access.SCOPES), help="repeatable; default forecast")
    q.add_argument("--property", action="append", type=int, metavar="ID",
                   help="limit to every camera on this property, including ones added later; repeatable")
    q.add_argument("--camera", action="append", help="limit to this camera id; repeatable; with neither, all cameras")
    q = ssub.add_parser("revoke", help="stop a key working")
    q.add_argument("key_id", type=int)
    sub.add_parser("run-once", help="poll, process and forecast once, then exit")
    sub.add_parser("status", help="print queue and forecast status")
    sub.add_parser("retry", help="requeue photos that failed")
    p = sub.add_parser("backup", help="back up the database, API token and cloud sign-ins to a .tar.gz",
                       description="Safe while the server runs. Not included: photos, models (unless --models), "
                                   "thumbnails and .env.")
    p.add_argument("dest", nargs="?", help="folder or .tar.gz file; default BACKUP_DIR, else DATA_DIR/backups")
    p.add_argument("--keep", type=int, metavar="N", help="then delete all but the newest N backups in that folder")
    p.add_argument("--models", action="store_true", help="include the models folder (large)")
    p = sub.add_parser("restore", help="put a backup back (stop the server first)")
    p.add_argument("archive", help="a .tar.gz made by chforecast backup")
    p.add_argument("--force", action="store_true", help="replace an existing database")
    p = sub.add_parser("recount", help="recount sightings and visits from stored detections (after changing "
                       "MIN_ANIMAL_CONF or REPEAT_FILTER)")
    p.add_argument("--no-requeue", action="store_true",
                   help="leave photos that would need the models again as they are, instead of queueing them")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = Settings.from_env()
    {"serve": cmd_serve, "pair": cmd_pair, "run-once": cmd_run_once, "status": cmd_status,
     "retry": cmd_retry, "share": cmd_share,
     "backup": cmd_backup, "restore": cmd_restore, "recount": cmd_recount}[a.cmd](s, a)


if __name__ == "__main__":
    main()
