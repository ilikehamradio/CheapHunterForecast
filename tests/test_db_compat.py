"""Older databases on older SQLite: the tests build them with tests/oldschema.drop_columns, which works on the
Docker image's SQLite (3.40, Debian bookworm) and the CI runner's, not with a bare DROP COLUMN (see oldschema.py).
The ci workflow also runs the whole suite in the Docker base image, so its SQLite is tested on every push."""
import re
import sqlite3
from pathlib import Path

import pytest

from chforecast import db
from tests.oldschema import drop_columns, strip_comments

ROOT = Path(__file__).resolve().parent.parent


def test_strip_comments_keeps_strings_and_names():
    sql = ("CREATE TABLE t (a TEXT DEFAULT '--not, a comment', -- one, two\n"
           " \"b--c\" TEXT /* x, y */ DEFAULT 'it''s', -- 'q\n c TEXT -- last, one\n)")
    assert strip_comments(sql) == ("CREATE TABLE t (a TEXT DEFAULT '--not, a comment', \n"
                                   " \"b--c\" TEXT   DEFAULT 'it''s', \n c TEXT \n)")


def test_a_last_column_after_a_comment_with_a_comma_drops():
    # what broke CI (SQLite 3.46) and the Docker image (3.40) with a bare DROP COLUMN: "incomplete input"
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE t (a TEXT, -- one, two\n b TEXT -- last\n)")
    con.execute("INSERT INTO t VALUES ('x', 'y')")
    drop_columns(con, "t", "b")
    assert con.execute("SELECT * FROM t").fetchall() == [("x",)]
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_the_merge_test_s_schema_2_detections(tmp_path):
    # test_merge.old_backup's steps, on a database as this version makes it, inside a transaction
    path = tmp_path / "x.db"
    db.init(path).close()
    con = sqlite3.connect(path)
    with con:
        drop_columns(con, "detections", "alt_label", "alt_prob", "flag")
        con.execute("UPDATE meta SET value = '2' WHERE key = 'schema_version'")
    con.close()
    con = sqlite3.connect(path)
    assert {"alt_label", "alt_prob", "flag"}.isdisjoint(r[1] for r in con.execute("PRAGMA table_info(detections)"))
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()
    con = db.init(path)                                       # and the upgrade puts them back
    assert {"alt_label", "alt_prob", "flag"} <= db._columns(con, "detections")
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
    con.close()


def _droppable(con, table):
    """The table's last column, unless SQLite refuses to drop it whatever its version (key, unique, index, FK)."""
    info = con.execute(f'PRAGMA table_info("{table}")').fetchall()
    last = info[-1][1]
    if info[-1][5] or len(info) < 2:
        return None
    sql = con.execute("SELECT group_concat(sql, ' ') FROM sqlite_master WHERE tbl_name = ? AND sql IS NOT NULL",
                      (table,)).fetchone()[0]
    defn = re.search(rf"\b{last}\b[^\n]*", strip_comments(sql)).group(0)
    if re.search(r"UNIQUE|REFERENCES|PRIMARY", defn, re.I):
        return None
    if any(last in (r[2] for r in con.execute(f'PRAGMA index_info("{i[1]}")'))
           for i in con.execute(f'PRAGMA index_list("{table}")')):
        return None
    return last


def test_every_table_s_last_column_drops(tmp_path):
    con = db.init(tmp_path / "x.db")
    con.execute("DROP TRIGGER photos_moment")         # it names photos' newest column
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                        "AND name NOT LIKE 'sqlite_%'")]
    dropped = 0
    for t in tables:
        col = _droppable(con, t)
        if col:
            with con:
                drop_columns(con, t, col)
            assert col not in db._columns(con, t)
            dropped += 1
    assert dropped >= 5 and con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()


@pytest.mark.parametrize("folder", ["src", "tests"])
def test_no_bare_drop_column(folder):
    # the server's migrations only add columns; a test that needs an older table uses drop_columns
    bare = re.compile(r"""execute\(\s*f?["'][^"']*DROP\s+COLUMN""", re.I)
    found = [f"{p.relative_to(ROOT)}:{n}" for p in (ROOT / folder).rglob("*.py") if p.name != "oldschema.py"
             for n, line in enumerate(p.read_text().splitlines(), 1) if bare.search(line)]
    assert not found, found
