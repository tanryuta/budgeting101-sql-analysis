"""Test helpers: tiny hand-built databases so expected values can be worked out by hand."""
from __future__ import annotations

from scripts import common


def new_db():
    """An empty in-memory database with the full schema and reference data."""
    con = common.connect(":memory:")
    common.build_schema(con)
    return con


def add_txn(con, date, amount_cents, merchant="Safeway", account="chequing", balance=None, desc=None, n=[0]):
    """Insert one clean transaction directly into the core table (bypassing the loader)."""
    n[0] += 1
    mid = con.execute("SELECT merchant_id FROM merchants WHERE name = ?", (merchant,)).fetchone()[0]
    aid = con.execute("SELECT account_id FROM accounts WHERE name = ?", (account,)).fetchone()[0]
    desc = desc or merchant.upper()
    con.execute(
        "INSERT INTO transactions (account_id, txn_date, description_raw, amount_cents, balance_cents,"
        " merchant_id, dedupe_key, source_file, source_row) VALUES (?,?,?,?,?,?,?,?,?)",
        (aid, date, desc, amount_cents, balance, mid, f"k{n[0]}", "test.csv", n[0]),
    )


def rows(con, sql, params=()):
    cur = con.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def run_query_file(con, name):
    return rows(con, (common.SQL_DIR / "queries" / f"{name}.sql").read_text(encoding="utf-8"))


def stage_csv_text(con, lines, file_name="chequing.csv"):
    """Load raw CSV text (header + rows) through the real loader code path."""
    import csv, io, tempfile
    from pathlib import Path
    from scripts import load_db
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / file_name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return load_db.load_file(con, path)
