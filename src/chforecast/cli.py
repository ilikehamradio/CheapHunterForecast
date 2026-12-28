"""Command line: `chforecast serve` runs everything; the other commands are for setup and troubleshooting."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from . import __version__, access, backup, db, firstrun, forecast, pairing, pipeline, recount, settings_store
from .config import Settings


def _service(s: Settings):
    from .service import Service
    return Service(s)


def cmd_serve(s: Settings, a):

    from .api import create_app
    backup.apply_pending(s)                         # a restore from the web app, checked before the restart
    svc = _service(s)
    app = create_app(svc)
    fr = app.state.firstrun
    if fr.claimed():
        firstrun.drop_code(s.data_dir)              # a leftover code from before a restore or `pair --rotate`
        app.router.on_startup.append(svc.start)
        print_serve_hint(s)
    else:
        # unclaimed: no polling or processing until the owner has set the server up (time zone first)
        fr.on_claim.append(svc.start)
        print(firstrun.link_text(firstrun.ensure_code(s.data_dir), s.public_url), file=sys.stderr, flush=True)
    app.router.on_shutdown.append(svc.stop)
    # proxy headers are read inside the app (api.py), after the real peer address is noted for the setup check
    server = make_server(app, a.host, a.port)
    restart = []

    def request_restart():
        """After a restore from the web app: stop cleanly (the worker and poller too), then start again in this
        same process, which puts the restored files in place before anything opens the database."""
        restart.append(True)
        server.should_exit = True
    svc.restart_hook = request_restart
    server.run()
    if restart:
        print("Restarting to finish the restore…", file=sys.stderr, flush=True)
        os.execv(sys.executable, [sys.executable, "-m", "chforecast.cli", *_argv()])


def make_server(app, host: str, port: int):
    """The uvicorn server `serve` runs. Its access log never shows the setup code (firstrun.RedactQuery)."""
    import uvicorn
    config = uvicorn.Config(app, host=host, port=port, proxy_headers=False, log_level="info")   # sets up logging
    firstrun.redact_access_log()
    return uvicorn.Server(config)


def _argv() -> list[str]:
    return list(sys.argv[1:])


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
    """Show the admin token, and the pairing QR code when PUBLIC_URL is usable (with a warning on stderr for plain
    http). Without PUBLIC_URL the token and the sign-in steps still print (the lost-token how-to's fallback); returns
    whether a QR code was shown."""
    problem = pairing.url_problem(s.public_url)
    if problem:
        print(f"No pairing QR code: {problem}.", file=sys.stderr)
        print("\nSign in without it: open this server's address in a browser, pick \"This is my server\" and paste the "
              "token below. In the CheapHunter app: Forecast > Type the address, then the server's address and this "
              "token.\n")
        print(f"  Token: {pairing.get_token(s)}\n")
        return False
    warning = pairing.url_warning(s.public_url)
    if warning:
        print(f"Warning: {warning}", file=sys.stderr)
    print("\nScan this in the CheapHunter app (Forecast on the map's toolbar > Scan the code; already connected to another server? Server at the top right, or in the menu there, first):\n")
    print(pairing.qr_text(s))
    p = pairing.payload(s)
    print(f"  URL:   {p['url']}\n  Token: {p['token']}\n")
    return True


def unclaimed_stop(s: Settings) -> None:
    """Commands that hand out access wait until setup has given the server an owner."""
    if not firstrun.is_claimed(s):
        print(firstrun.link_text(firstrun.ensure_code(s.data_dir), s.public_url, qr=False), file=sys.stderr)
        sys.exit("This server isn't set up yet: open the setup link above first. "
                 "(To skip setup from this shell, run `chforecast pair --rotate`.)")


def cmd_setup_link(s: Settings, a):
    """The first-run setup link, for the installer or to find it again. Exit 3 when the server is set up already."""
    if firstrun.is_claimed(s):
        print("This server is already set up. Sign in with its admin token (`chforecast pair` shows it).",
              file=sys.stderr)
        sys.exit(3)
    code = firstrun.ensure_code(s.data_dir)
    if a.code_only:
        print(code)
        return
    print(firstrun.link_text(code, a.base or s.public_url, qr=not a.no_qr))


def cmd_pair(s: Settings, a):
    if not a.rotate:
        unclaimed_stop(s)
    if a.rotate:
        pairing.rotate_token(s)
        print("New token generated: the old one no longer works. Connect the CheapHunter app again.", file=sys.stderr)
    print_pairing(s)          # the token always; the QR code only with PUBLIC_URL


def cmd_share(s: Settings, a):
    """Manage read-only share keys (the web app's Settings > Share read-only access does the same)."""
    if a.action == "create":
        unclaimed_stop(s)
    con = db.init(s.db_path)
    try:
        if a.action == "create":
            priv = a.tier == access.PRIVILEGED
            scopes = a.scope or ([k for k, v in access.ITEMS.items() if v[2]] if priv else ["forecast"])

            def note(d, flag, given, off):
                """The note the web app shows, once per server: printed, and accepted with its own option."""
                print(d["title"] + "\n" + d["text"] + "\n" + "\n".join("  - " + x for x in d["points"])
                      + "\n" + d["once"] + "\n")
                if not given:
                    sys.exit(f"{off}: read the note above, then run this again with {flag} to accept it ({d['accept']})")
            if priv:
                access.check_places_said(con, a.tier, bool(a.property or a.camera or a.all_properties))
                if "people" in scopes:
                    print(access.PEOPLE_NOTICE + "\n")
                if access.NOTED & set(scopes) and not access.privileged_ack(con):
                    note(access.PRIVILEGED_NOTE, "--accept-privileged-warning", a.accept_privileged_warning, "No key was made")
            elif "photos" in scopes and not access.photos_ack(con):
                note(access.PHOTOS_DISCLAIMER, "--accept-photo-warning", a.accept_photo_warning, "Photos stay off")
            with con:
                row, token = access.create(con, a.label, scopes, db.now_local(s.zone),
                                           properties=a.property or None, cameras=a.camera or None,
                                           photos_ack={"accept": True, "version": access.PHOTOS_DISCLAIMER_VERSION}
                                           if a.accept_photo_warning else None, tier=a.tier, relation=a.relation,
                                           privileged_ack={"accept": True, "version": access.PRIVILEGED_NOTE_VERSION}
                                           if a.accept_privileged_warning else None)
            print(f"{access.TIERS[row['tier']][0]} share key {row['key_id']} for {row['label']!r}"
                  f"{' (' + row['relation'] + ')' if row['relation'] else ''}: {', '.join(row['scopes'])} on {_limits(con, row)}")
            if "activity" in row["scopes"]:
                print(f"Note: {access.ACTIVITY_NOTICE}")
            if access.PICTURES & set(row["scopes"]):
                print("Photos: on. You accepted the note about sharing photos for this server; revoke the key to stop it.")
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
                if access.revoke(con, a.key_id, db.now_local(s.zone)) is None:
                    sys.exit(f"no share key {a.key_id}")
            print(f"revoked share key {a.key_id} (it stops working now; `share delete {a.key_id}` removes it)")
        elif a.action == "delete":
            with con:
                if not access.delete(con, a.key_id):
                    sys.exit(f"no share key {a.key_id}")
            print(f"deleted share key {a.key_id}")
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


MIN_PASSWORD = 8


def read_password(a, new: bool) -> str | None:
    """--password-file FILE (its first line; - for stdin), or a prompt with --encrypt. Never an argument: those
    show in `ps` and the shell history."""
    import getpass
    if a.password_file:
        try:
            f = sys.stdin if a.password_file == "-" else open(a.password_file, encoding="utf-8")
            with f:
                pw = f.readline().rstrip("\r\n")
        except OSError as e:
            sys.exit(f"can't read the password file: {e.strerror}")
        if not pw:
            sys.exit("the password file is empty")
    elif getattr(a, "encrypt", False) or not new:
        if not sys.stdin.isatty():
            sys.exit("give the password with --password-file FILE (no terminal to ask in)")
        pw = getpass.getpass("Backup password: ")
        if new and getpass.getpass("Same password again: ") != pw:
            sys.exit("the passwords don't match")
    else:
        return None
    if new and len(pw) < MIN_PASSWORD:
        sys.exit(f"use a password of at least {MIN_PASSWORD} characters")
    return pw


def cmd_backup(s: Settings, a):
    """Consistent copy of the database plus the token and cloud sign-ins; see backup.py for what is left out."""
    pw = read_password(a, new=True)
    try:
        out, removed = backup.create(s, a.dest, keep=a.keep, models=a.models, password=pw)
    except backup.BackupError as e:
        sys.exit(f"backup failed: {e}")
    print(f"backup written: {out} ({out.stat().st_size / 1e6:.1f} MB)" + (", password-protected" if pw else ""))
    for p in removed:
        print(f"removed old backup: {p}")
    print("Not included: photos, models (unless --models), thumbnails, .env. Copy the file off this machine too.",
          file=sys.stderr)
    if not pw:
        print("This file can unlock your server (it holds the admin token and storage sign-ins): keep it somewhere "
              "safe, or add --encrypt or --password-file to protect it with a password.", file=sys.stderr)


def cmd_restore(s: Settings, a):
    from pathlib import Path
    try:
        pw = read_password(a, new=False) if Path(a.archive).is_file() and backup.is_encrypted(Path(a.archive)) \
            else None
        names = backup.restore(s, a.archive, force=a.force, password=pw)
    except backup.BackupError as e:
        sys.exit(f"restore failed: {e}")
    print("restored: " + ", ".join(names))
    if s.api_token and "api_token" in names:
        print("Note: API_TOKEN is set in .env, so it is used instead of the restored api_token file.", file=sys.stderr)


def cmd_recount(s: Settings, a):
    """Re-derive sightings and visits from the stored detections at the current settings (no models needed).
    Safe while the server runs: short transactions, and the server rebuilds its forecast when it notices."""
    con = db.init(s.db_path)
    st = recount.recount(con, s, requeue=not a.no_requeue)
    print(json.dumps({"min_animal_conf": s.min_animal_conf, "repeat_filter": s.repeat_filter, **st}, indent=2))
    if st["requeued"]:
        print(f"{st['requeued']} photos need the models again (boxes at this threshold that were never classified, or "
              "'none' boxes classified by an older version): they are queued, and the server reprocesses them.", file=sys.stderr)
    elif st["needs_models"]:
        print(f"{st['needs_models']} photos need the models again and were left as they were (--no-requeue).",
              file=sys.stderr)


def cmd_merge_results(s: Settings, a):
    """Bring in the photo-processing results of another server's backup (merge.py): only photos this server has
    in its list, at the same path and size, that aren't processed here yet. Its settings, tokens, share keys and
    sign-ins are never used. Safe while the server runs; it rebuilds its forecast when it notices."""
    from pathlib import Path
    from . import merge
    src = Path(a.archive)
    if not src.is_file():
        sys.exit(f"merge failed: no backup at {src}")
    db.init(s.db_path).close()
    try:
        pw = read_password(a, new=False) if backup.is_encrypted(src) else None
        with merge.workdir(s) as tmp:
            staged = Path(tmp) / "incoming.db"
            version = merge.open_file(s, src, pw, staged)
            summary = merge.preview(s, staged, add_unseen=a.add_unseen)
            print(f"The file's database: schema {version}, {summary['photos_in_file']} photos.")
            print(merge.describe(summary))
            if a.dry_run:
                print("Dry run: nothing was changed.")
                return
            res = merge.apply(s, staged, add_unseen=a.add_unseen)
    except backup.BackupError as e:
        sys.exit(f"merge failed: {e}")
    except Exception as e:                  # all or nothing (merge.apply): whatever stopped it, it was rolled back
        logging.getLogger(__name__).exception("merge failed")
        sys.exit(f"merge failed ({type(e).__name__}): {merge.NOTHING_MERGED}.")
    con = db.init(s.db_path)
    try:
        st = recount.recount(con, s) if res["merged"] else None
    except Exception:                       # the results are in for good; only the counting is left
        logging.getLogger(__name__).exception("recount after the merge failed")
        st = None
        print("The results are in, but the visits couldn't be recounted just now. Run `chforecast recount` to "
              "count them.", file=sys.stderr)
    finally:
        con.close()
    print(f"Brought in {res['merged']} photos ({res['boxes']} boxes) and {res['duplicates']} duplicates."
          + (f" {res['needs_models']} need the models here and stay queued." if res["needs_models"] else "")
          + (f" {res['changed_meanwhile']} were processed here meanwhile and kept as they were."
             if res["changed_meanwhile"] else ""))
    if res["cameras_added"]:
        print("Cameras added: " + ", ".join(map(merge.shown, res["cameras_added"])))
    if st:
        print("Visits recounted; the server rebuilds its forecast within a few minutes (or at its next start).")


def cmd_models(s: Settings, a):
    """`chforecast models status|download|check`: the detector and embedder, from the project's GitHub release."""
    from . import model_download
    dl = model_download.ModelDownloader(s.models_dir)
    if a.action == "download":
        st = dl.status()
        print(f"Downloading {st['title']} from {st['source']}/ (only what's missing"
              f"{', and files that differ' if a.replace else ''}). Hosts: {', '.join(st['hosts'])}.", file=sys.stderr)
        tty = sys.stderr.isatty()
        last = {"t": 0.0, "pct": -1}

        def progress(name, done, total):
            import time
            pct = int(done * 100 / total)
            now = time.monotonic()
            if tty and (now - last["t"] > 0.5 or done == total):
                print(f"\r  {name}: {done / 1e6:6.0f} / {total / 1e6:.0f} MB ({pct}%)", end="", file=sys.stderr,
                      flush=True)
                last["t"] = now
            elif not tty and pct // 10 != last["pct"] // 10:
                print(f"  {name}: {pct}%", file=sys.stderr, flush=True)
            last["pct"] = pct if done < total else -1
            if done == total and tty:
                print(file=sys.stderr)
        try:
            got = dl.run(replace=a.replace, progress=progress)
        except model_download.DownloadError as e:
            sys.exit(f"model download failed: {e}")
        print(("Installed: " + ", ".join(got)) if got else "Nothing to download: the models are there already.",
              file=sys.stderr)
        if got:
            print("A running server loads them within a minute, no restart needed.", file=sys.stderr)
    st = dl.status(verify=a.action in ("check", "download"))
    if a.json:
        print(json.dumps({k: st[k] for k in ("release", "installed", "files", "source", "hosts")}, indent=2))
        return
    words = {"ok": "installed (matches the release)", "missing": "missing", "unchecked": "installed (not checked)",
             "other": "installed, but not the release's file (your own export, or damaged: "
                      "`chforecast models download --replace` replaces it)"}
    print(f"Models folder: {s.models_dir}  (release {st['release']})")
    for f in st["files"]:
        extra = f", {f['partial'] / 1e6:.0f} MB partly downloaded" if f["partial"] and f["state"] == "missing" else ""
        print(f"  {f['name']:<18} {words[f['state']]}{extra}")
    if not st["installed"]:
        print("Download them with `chforecast models download` (about "
              f"{st['total_size'] / 1e6:.0f} MB from GitHub).")
        if a.action == "status":
            sys.exit(2)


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
    # the image sets LISTEN_PORT=80; without Docker, 8080 (a normal user can't listen on 80)
    p.add_argument("--port", type=int, default=int(os.environ.get("LISTEN_PORT") or 8080))
    p = sub.add_parser("setup-link", help="show the first-run setup link (exit 3 if the server is set up already)")
    p.add_argument("--base", help="the server's address for the link, e.g. http://192.168.50.50 (default PUBLIC_URL)")
    p.add_argument("--no-qr", action="store_true", help="no QR code")
    p.add_argument("--code-only", action="store_true", help="print just the code")
    p = sub.add_parser("pair", help="show the pairing QR code, URL and token")
    p.add_argument("--rotate", action="store_true", help="generate a new token first")
    p = sub.add_parser("share", help="list, create, revoke or delete read-only share keys")
    ssub = p.add_subparsers(dest="action")
    ssub.add_parser("list", help="list share keys (the default)")
    q = ssub.add_parser("create", help="make a key and show it once")
    q.add_argument("label", help="who it is for")
    q.add_argument("--relation", default="", metavar="TEXT",
                   help="who they are, in your own words (\"Property owner\"); only you see it, and it changes nothing")
    q.add_argument("--tier", choices=sorted(access.TIERS), default=access.STANDARD,
                   help="standard (default), or privileged for a property's owner: can look at everything outside "
                        "Settings that you give it, never change anything")
    q.add_argument("--scope", action="append", choices=list(access.ITEMS),
                   help="repeatable; default forecast, or with --tier privileged everything but people (photos with "
                        "people or vehicles). A standard key can have forecast, activity and photos")
    q.add_argument("--all-properties", action="store_true",
                   help="with --tier privileged and more than one property: yes, all of them")
    q.add_argument("--accept-privileged-warning", action="store_true",
                   help="with --tier privileged: accept the note about sharing with a property owner, once for this "
                        "server (it's printed)")
    q.add_argument("--property", action="append", type=int, metavar="ID",
                   help="limit to every camera on this property, including ones added later; repeatable")
    q.add_argument("--camera", action="append", help="limit to this camera id; repeatable; with neither, all cameras")
    q.add_argument("--accept-photo-warning", action="store_true",
                   help="with --scope photos: accept the note about sharing trail-camera photos, once for this "
                        "server (it's printed)")
    q = ssub.add_parser("revoke", help="stop a key working (kept in the list until deleted)")
    q.add_argument("key_id", type=int)
    q = ssub.add_parser("delete", help="remove a key for good")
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
    p.add_argument("--encrypt", action="store_true", help="protect it with a password, asked for twice")
    p.add_argument("--password-file", metavar="FILE",
                   help="protect it with the password on this file's first line (- reads it from stdin)")
    p = sub.add_parser("restore", help="put a backup back (stop the server first)",
                       description="Reads backups from chforecast backup and from the web app (Settings → Backup "
                                   "and restore). A password-protected one asks for its password, or give "
                                   "--password-file.")
    p.add_argument("archive", help="a .tar.gz (or .tar.gz.enc) made by chforecast backup or the web app")
    p.add_argument("--force", action="store_true", help="replace an existing database")
    p.add_argument("--password-file", metavar="FILE", help="the password, on this file's first line (- for stdin)")
    p = sub.add_parser("merge-results", help="bring in the photo results of another server's backup",
                       description="Bring in what another server worked out for the same photos (boxes, species, "
                                   "times), from a backup file, so they aren't processed again. Only photos this "
                                   "server has in its list at the same path and size get results. Nothing else in "
                                   "the file is used: this server keeps its settings, tokens, share keys and "
                                   "sign-ins.")
    p.add_argument("archive", help="a .tar.gz (or .tar.gz.enc) made by chforecast backup or the web app")
    p.add_argument("--password-file", metavar="FILE", help="the password, on this file's first line (- for stdin)")
    p.add_argument("--dry-run", action="store_true", help="only show what would be brought in")
    p.add_argument("--add-unseen", action="store_true",
                   help="also add photos this server hasn't found yet, as processed (only if the source holds the "
                        "very same files)")
    p = sub.add_parser("recount", help="recount sightings and visits from stored detections (after changing "
                       "MIN_ANIMAL_CONF or REPEAT_FILTER)")
    p.add_argument("--no-requeue", action="store_true",
                   help="leave photos that would need the models again as they are, instead of queueing them")
    p = sub.add_parser("models", help="the detection models: status, download (from GitHub) or check",
                       description="download fetches megadetector.onnx and embedder-bioclip2.onnx (about 390 MB) from the "
                                   "project's GitHub releases (models-v1, models-v2), checks their SHA-256 and puts them in "
                                   "MODELS_DIR. Nothing about you is sent. Exit 2 from status: not installed.")
    p.add_argument("action", choices=["status", "download", "check"], nargs="?", default="status",
                   help="status (default), download what's missing, or check: hash the files against the release")
    p.add_argument("--replace", action="store_true", help="download: also replace files that aren't the release's")
    p.add_argument("--json", action="store_true", help="print the status as JSON")
    p = sub.add_parser("sdcard-helper", help="the SD-card add-on (the sdcard service in docker-compose.yml)",
                       description="Watches for camera SD cards and copies them to the photo library, as the server "
                                   "tells it. Needs the sdcard part of docker-compose.yml (permission to mount).")
    p.add_argument("--demo-cards", metavar="DIR", help=argparse.SUPPRESS)   # folders as cards: tests, screenshots
    a = ap.parse_args(argv)
    if a.cmd == "sdcard-helper":
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        from .sdcard import run_helper
        run_helper(a.demo_cards)
        return
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # the web app's saved settings win over .env, as in the server; serve and run-once apply them in Service
    s = Settings.from_env() if a.cmd in ("serve", "run-once") else settings_store.load_settings()
    {"serve": cmd_serve, "pair": cmd_pair, "setup-link": cmd_setup_link, "run-once": cmd_run_once, "status": cmd_status,
     "retry": cmd_retry, "share": cmd_share,
     "backup": cmd_backup, "restore": cmd_restore, "recount": cmd_recount, "merge-results": cmd_merge_results,
     "models": cmd_models}[a.cmd](s, a)


if __name__ == "__main__":
    main()
