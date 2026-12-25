"""Take a test database back to an older schema by dropping columns, on every SQLite version.

ALTER TABLE ... DROP COLUMN on older SQLite (3.40, Debian bookworm's, the Docker base image's; and 3.46, the CI
runner's) finds the comma before the dropped column by scanning the CREATE text without skipping -- comments. When
the last column is dropped and the column before it has a comma in its comment (detections.label_model: "...,
...") it cuts there and leaves the comment swallowing the closing parenthesis: "error in table detections after
drop column: incomplete input". So drop_columns first rewrites the stored CREATE statement without its comments
(the documented writable_schema steps for a change that leaves the table's content as it is), then drops.

Use drop_columns, never a bare DROP COLUMN, in tests (test_db_compat.py checks).
"""
import sqlite3


def strip_comments(sql: str) -> str:
    """sql without its -- and /* */ comments (quoted strings and names are kept as they are)."""
    out, i, n = [], 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch in "'\"`[":
            close = "]" if ch == "[" else ch
            j = i + 1
            while j < n:
                if sql[j] == close:
                    if close != "]" and j + 1 < n and sql[j + 1] == close:   # doubled quote inside the string
                        j += 2
                        continue
                    break
                j += 1
            out.append(sql[i:j + 1])
            i = j + 1
        elif sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j                     # keep the newline
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            out.append(" ")
            i = n if j < 0 else j + 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def drop_columns(con: sqlite3.Connection, table: str, *cols: str) -> None:
    """Drop cols from table, inside the caller's transaction if one is open."""
    sql = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()[0]
    clean = strip_comments(sql)
    if clean != sql:
        version = con.execute("PRAGMA schema_version").fetchone()[0]
        con.execute("PRAGMA writable_schema = ON")
        try:
            con.execute("UPDATE sqlite_master SET sql = ? WHERE type = 'table' AND name = ?", (clean, table))
            con.execute(f"PRAGMA schema_version = {version + 1}")
        finally:
            con.execute("PRAGMA writable_schema = OFF")
    for c in cols:
        con.execute(f'ALTER TABLE "{table}" DROP COLUMN "{c}"')
