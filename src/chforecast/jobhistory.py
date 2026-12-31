"""Bounded admin activity summaries. Never store paths, job notes or exception text."""
import logging
import sqlite3
from datetime import datetime, timezone

from . import db

LIMIT = 100


def record(con, label, seconds, state, done=None, total=None):
    finished = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        with db.transaction(con):
            con.execute("INSERT INTO job_history(label, finished_at, seconds, state, done, total) VALUES (?,?,?,?,?,?)",
                        (label, finished, max(0, int(seconds)), state, done, total))
            con.execute("DELETE FROM job_history WHERE id <= (SELECT max(id) FROM job_history) - ?", (LIMIT,))
    except sqlite3.Error:
        logging.getLogger(__name__).warning("Could not record job history", exc_info=True)


def recent(con):
    rows = [dict(r) for r in con.execute(
        "SELECT label, finished_at, seconds, state, done, total FROM job_history ORDER BY id DESC LIMIT ?", (LIMIT,))]
    # Imports already persist their own outcomes, including interrupted copies on restart.
    for r in con.execute(
            "SELECT source, state, finished_at, unixepoch(finished_at) - unixepoch(started_at) AS seconds, "
            "files_done, files_total, files_skipped, files_failed FROM imports WHERE finished_at IS NOT NULL "
            "ORDER BY finished_at DESC LIMIT ?", (LIMIT,)):
        label = {"sd": "SD card import", "sftp": "SFTP import", "upload": "Photo upload"}.get(r["source"], "Photo import")
        rows.append(dict(label=label, finished_at=r["finished_at"], seconds=r["seconds"],
                         state="partial" if r["files_failed"] and r["state"] == "done" else r["state"],
                         done=r["files_done"], total=r["files_total"], skipped=r["files_skipped"], failed=r["files_failed"]))
    return sorted(rows, key=lambda r: r["finished_at"], reverse=True)[:LIMIT]
